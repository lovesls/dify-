from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from subscription_monitor.crud import (
    UsagePoint,
    cleanup_orphan_usage_records,
    list_active_azure_credentials,
    list_customers_by_credential,
    replace_customers_for_credential,
    replace_usage_records,
)
from subscription_monitor.services.azure_consumption import AzureConsumptionClient
from subscription_monitor.services.usage_alerts import evaluate_customer_usage_alert

_sync_lock = threading.Lock()


@dataclass(frozen=True)
class SyncResult:
    synced_total: int
    alert_email_count: int
    alert_threshold_count: int
    alert_messages: tuple[str, ...]


def format_sync_result_message(result: SyncResult) -> str:
    message = (
        f"覆盖写入 {result.synced_total} 条记录，"
        f"发送 {result.alert_email_count} 封预警邮件，"
        f"记录 {result.alert_threshold_count} 个阈值触发。"
    )
    if result.alert_messages:
        return f"{message} {result.alert_messages[-1]}"
    return message


def sync_usage_for_window(
    session: Session,
    start_date: date,
    end_date: date,
    credential_id: int | None = None,
    trigger_source: str = "manual",
) -> SyncResult:
    with _sync_lock:
        cleanup_orphan_usage_records(session)
        credentials = list_active_azure_credentials(session)
        if credential_id is not None:
            credentials = [
                credential for credential in credentials if int(credential.id) == int(credential_id)
            ]
        if not credentials:
            raise RuntimeError("暂无启用的云配置，请先在配置页新增。")

        synced_total = 0
        alert_email_count = 0
        alert_threshold_count = 0
        alert_messages: list[str] = []
        for credential in credentials:
            client = AzureConsumptionClient(
                tenant_id=credential.tenant_id,
                client_id=credential.client_id,
                client_secret=credential.client_secret,
            )

            if client.mode == "mock":
                customers = list_customers_by_credential(session, credential.id)
            else:
                subscriptions = client.list_subscriptions()
                customers = replace_customers_for_credential(
                    session=session,
                    credential_id=credential.id,
                    subscriptions=[
                        {
                            "subscription_id": subscription.subscription_id,
                            "display_name": subscription.display_name,
                        }
                        for subscription in subscriptions
                        if subscription.state.lower() in {"enabled", "warned", ""}
                    ],
                )

            for customer in customers:
                usage_records, source = client.fetch_usage_records(
                    subscription_id=customer.subscription_id,
                    start_date=start_date,
                    end_date=end_date,
                    usage_quota=customer.usage_quota,
                )
                usage_points = [
                    UsagePoint(
                        usage_date=record.usage_date,
                        subscription_guid=record.subscription_guid,
                        subscription_name=record.subscription_name,
                        charge_type=record.charge_type,
                        consumed_service=record.consumed_service,
                        billing_currency_code=record.billing_currency_code,
                        customer_header=record.customer_header,
                        billing_account_name=record.billing_account_name,
                        invoice_section_name=record.invoice_section_name,
                        instance_name=record.instance_name,
                        resource_group=record.resource_group,
                        resource_location=record.resource_location,
                        meter_category=record.meter_category,
                        meter_subcategory=record.meter_subcategory,
                        meter_name=record.meter_name,
                        product_name=record.product_name,
                        publisher_name=record.publisher_name,
                        partner_name=record.partner_name,
                        quantity=record.quantity,
                        unit_of_measure=record.unit_of_measure,
                        unit_price=record.unit_price,
                        cost_amount=record.cost_amount,
                        data_source=source,
                    )
                    for record in usage_records
                ]
                synced_total += replace_usage_records(
                    session=session,
                    customer_id=customer.id,
                    start_date=start_date,
                    end_date=end_date,
                    usage_points=usage_points,
                )
                alert_result = evaluate_customer_usage_alert(
                    session=session,
                    customer=customer,
                    credential=credential,
                    trigger_source=trigger_source,
                )
                alert_email_count += alert_result.sent_email_count
                alert_threshold_count += alert_result.sent_threshold_count
                if alert_result.message:
                    alert_messages.append(alert_result.message)

        return SyncResult(
            synced_total=synced_total,
            alert_email_count=alert_email_count,
            alert_threshold_count=alert_threshold_count,
            alert_messages=tuple(alert_messages),
        )
