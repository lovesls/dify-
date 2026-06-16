from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd
from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from .models import AzureCredential, Customer, UsageAlertRecord, UsageRecord

MAX_THRESHOLD_COUNT = 4


@dataclass(frozen=True)
class UsagePoint:
    usage_date: date
    subscription_guid: str
    subscription_name: str
    charge_type: str
    consumed_service: str
    billing_currency_code: str
    customer_header: str
    billing_account_name: str
    invoice_section_name: str
    instance_name: str
    resource_group: str
    resource_location: str
    meter_category: str
    meter_subcategory: str
    meter_name: str
    product_name: str
    publisher_name: str
    partner_name: str
    quantity: float
    unit_of_measure: str
    unit_price: float
    cost_amount: float
    data_source: str


@dataclass(frozen=True)
class CustomerContext:
    customer_id: int
    customer_name: str
    subscription_id: str
    usage_quota: float
    azure_credential_id: int
    credential_name: str
    tenant_id: str
    client_id: str
    client_secret: str


def normalize_thresholds(threshold_values: list[object] | tuple[object, ...] | None) -> list[int]:
    if not threshold_values:
        return []

    normalized: list[int] = []
    for index, value in enumerate(threshold_values, start=1):
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        elif pd.isna(value):
            continue

        if isinstance(value, float) and not value.is_integer():
            raise ValueError(f"第 {index} 个阈值必须是整数百分比。")

        try:
            threshold = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"第 {index} 个阈值必须是整数百分比。") from exc

        if threshold < 1 or threshold > 100:
            raise ValueError(f"第 {index} 个阈值必须在 1 到 100 之间。")
        if normalized and threshold <= normalized[-1]:
            raise ValueError("预警阈值必须按严格递增顺序填写，且不能重复。")
        normalized.append(threshold)

    if len(normalized) > MAX_THRESHOLD_COUNT:
        raise ValueError(f"最多只能配置 {MAX_THRESHOLD_COUNT} 个预警阈值。")
    return normalized


def get_credential_thresholds(credential: AzureCredential) -> list[int]:
    return [
        int(value)
        for value in (
            credential.threshold_1_pct,
            credential.threshold_2_pct,
            credential.threshold_3_pct,
            credential.threshold_4_pct,
        )
        if value is not None
    ]


def format_thresholds(thresholds: list[int] | tuple[int, ...]) -> str:
    if not thresholds:
        return "未配置"
    return " / ".join(f"{threshold}%" for threshold in thresholds)


def _apply_thresholds(
    credential: AzureCredential,
    threshold_values: list[object] | tuple[object, ...] | None,
) -> list[int]:
    normalized = normalize_thresholds(threshold_values)
    padded_values = normalized + [None] * (MAX_THRESHOLD_COUNT - len(normalized))
    (
        credential.threshold_1_pct,
        credential.threshold_2_pct,
        credential.threshold_3_pct,
        credential.threshold_4_pct,
    ) = padded_values
    return normalized


def list_azure_credentials(session: Session) -> list[AzureCredential]:
    stmt = select(AzureCredential).order_by(
        AzureCredential.created_at.desc(),
        AzureCredential.id.desc(),
    )
    return list(session.scalars(stmt).all())


def list_active_azure_credentials(session: Session) -> list[AzureCredential]:
    stmt = (
        select(AzureCredential)
        .where(AzureCredential.is_active.is_(True))
        .order_by(AzureCredential.id.asc())
    )
    return list(session.scalars(stmt).all())


def create_azure_credential(
    session: Session,
    config_name: str,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    default_usage_quota: float = 0.0,
    threshold_values: list[object] | tuple[object, ...] | None = None,
    secret_id: str = "",
    is_active: bool = True,
) -> AzureCredential:
    credential = AzureCredential(
        config_name=config_name.strip(),
        tenant_id=tenant_id.strip(),
        client_id=client_id.strip(),
        client_secret=client_secret.strip(),
        default_usage_quota=float(default_usage_quota),
        secret_id=secret_id.strip(),
        is_active=bool(is_active),
    )
    _apply_thresholds(credential, threshold_values)
    session.add(credential)
    session.flush()
    return credential


def update_azure_credential(
    session: Session,
    credential_id: int,
    config_name: str,
    tenant_id: str,
    client_id: str,
    client_secret: str,
    default_usage_quota: float = 0.0,
    threshold_values: list[object] | tuple[object, ...] | None = None,
    secret_id: str = "",
    is_active: bool = True,
) -> AzureCredential:
    credential = session.get(AzureCredential, credential_id)
    if not credential:
        raise ValueError("云配置不存在。")

    credential.config_name = config_name.strip()
    credential.tenant_id = tenant_id.strip()
    credential.client_id = client_id.strip()
    credential.client_secret = client_secret.strip()
    credential.default_usage_quota = float(default_usage_quota)
    _apply_thresholds(credential, threshold_values)
    credential.secret_id = secret_id.strip()
    credential.is_active = bool(is_active)
    session.flush()
    return credential


def delete_azure_credential(session: Session, credential_id: int) -> None:
    credential = session.get(AzureCredential, credential_id)
    if not credential:
        raise ValueError("云配置不存在。")

    customer_ids = session.scalars(
        select(Customer.id).where(Customer.azure_credential_id == credential_id)
    ).all()
    if customer_ids:
        session.execute(delete(UsageRecord).where(UsageRecord.customer_id.in_(customer_ids)))
        session.execute(delete(UsageAlertRecord).where(UsageAlertRecord.customer_id.in_(customer_ids)))
    session.execute(delete(Customer).where(Customer.azure_credential_id == credential_id))
    session.delete(credential)
    session.flush()


def list_customers(session: Session) -> list[Customer]:
    stmt = select(Customer).order_by(Customer.customer_name.asc(), Customer.id.asc())
    return list(session.scalars(stmt).all())


def list_customers_by_credential(session: Session, credential_id: int) -> list[Customer]:
    stmt = (
        select(Customer)
        .where(Customer.azure_credential_id == credential_id)
        .order_by(Customer.customer_name.asc(), Customer.id.asc())
    )
    return list(session.scalars(stmt).all())


def create_customer(
    session: Session,
    azure_credential_id: int,
    customer_name: str,
    subscription_id: str,
    usage_quota: float,
) -> Customer:
    customer = Customer(
        azure_credential_id=azure_credential_id,
        customer_name=customer_name.strip(),
        subscription_id=subscription_id.strip(),
        usage_quota=float(usage_quota),
    )
    session.add(customer)
    session.flush()
    return customer


def replace_customers_for_credential(
    session: Session,
    credential_id: int,
    subscriptions: list[dict[str, str]],
) -> list[Customer]:
    credential = session.get(AzureCredential, credential_id)
    default_usage_quota = float(credential.default_usage_quota) if credential else 0.0
    existing_customers = list_customers_by_credential(session, credential_id)
    existing_by_subscription = {
        customer.subscription_id: customer for customer in existing_customers
    }

    desired_customers: list[Customer] = []
    desired_subscription_ids: set[str] = set()

    for subscription in subscriptions:
        subscription_id = str(subscription.get("subscription_id", "")).strip()
        if not subscription_id:
            continue

        desired_subscription_ids.add(subscription_id)
        display_name = (
            str(subscription.get("display_name", "")).strip() or subscription_id
        )
        existing = existing_by_subscription.get(subscription_id)
        if existing:
            existing.customer_name = display_name
            desired_customers.append(existing)
            continue

        customer = Customer(
            azure_credential_id=credential_id,
            customer_name=display_name,
            subscription_id=subscription_id,
            usage_quota=default_usage_quota,
        )
        session.add(customer)
        session.flush()
        desired_customers.append(customer)

    stale_customers = [
        customer
        for customer in existing_customers
        if customer.subscription_id not in desired_subscription_ids
    ]
    for customer in stale_customers:
        session.execute(delete(UsageRecord).where(UsageRecord.customer_id == customer.id))
        session.execute(delete(UsageAlertRecord).where(UsageAlertRecord.customer_id == customer.id))
        session.delete(customer)

    session.flush()
    return sorted(desired_customers, key=lambda customer: (customer.customer_name, customer.id))


def update_customer_quota(session: Session, customer_id: int, usage_quota: float) -> Customer:
    customer = session.get(Customer, customer_id)
    if not customer:
        raise ValueError("客户不存在。")

    customer.usage_quota = float(usage_quota)
    session.flush()
    return customer


def get_customer_context(session: Session, customer_id: int) -> CustomerContext:
    row = session.execute(
        select(
            Customer.id,
            Customer.customer_name,
            Customer.subscription_id,
            Customer.usage_quota,
            Customer.azure_credential_id,
            AzureCredential.config_name,
            AzureCredential.tenant_id,
            AzureCredential.client_id,
            AzureCredential.client_secret,
        )
        .join(AzureCredential, AzureCredential.id == Customer.azure_credential_id)
        .where(Customer.id == customer_id)
    ).first()
    if not row:
        raise ValueError("客户不存在。")

    return CustomerContext(
        customer_id=int(row.id),
        customer_name=str(row.customer_name),
        subscription_id=str(row.subscription_id),
        usage_quota=float(row.usage_quota),
        azure_credential_id=int(row.azure_credential_id),
        credential_name=str(row.config_name),
        tenant_id=str(row.tenant_id),
        client_id=str(row.client_id),
        client_secret=str(row.client_secret),
    )


def get_customer_usage_total(
    session: Session,
    customer_id: int,
    start_date: date,
    end_date: date,
) -> float:
    total_amount = session.scalar(
        select(func.coalesce(func.sum(UsageRecord.cost_amount), 0.0)).where(
            UsageRecord.customer_id == customer_id,
            UsageRecord.usage_date.between(start_date, end_date),
        )
    )
    return float(total_amount or 0.0)


def list_sent_alert_thresholds(
    session: Session,
    customer_id: int,
    period_key: str,
) -> set[int]:
    rows = session.scalars(
        select(UsageAlertRecord.threshold_pct).where(
            UsageAlertRecord.customer_id == customer_id,
            UsageAlertRecord.period_key == period_key,
        )
    ).all()
    return {int(row) for row in rows}


def create_alert_records(
    session: Session,
    customer_id: int,
    period_key: str,
    threshold_pcts: list[int],
    trigger_source: str,
) -> None:
    for threshold_pct in threshold_pcts:
        session.add(
            UsageAlertRecord(
                customer_id=customer_id,
                period_key=period_key,
                threshold_pct=int(threshold_pct),
                trigger_source=trigger_source,
            )
        )
    session.flush()


def cleanup_orphan_usage_records(session: Session) -> None:
    session.execute(
        delete(UsageRecord).where(
            ~UsageRecord.customer_id.in_(select(Customer.id))
        )
    )
    session.execute(
        delete(UsageAlertRecord).where(
            ~UsageAlertRecord.customer_id.in_(select(Customer.id))
        )
    )
    session.flush()


def replace_usage_records(
    session: Session,
    customer_id: int,
    start_date: date,
    end_date: date,
    usage_points: list[UsagePoint],
) -> int:
    session.execute(
        delete(UsageRecord).where(
            UsageRecord.customer_id == customer_id,
            UsageRecord.usage_date.between(start_date, end_date),
        )
    )

    for point in usage_points:
        session.add(
            UsageRecord(
                customer_id=customer_id,
                usage_date=point.usage_date,
                subscription_guid=point.subscription_guid,
                subscription_name=point.subscription_name,
                charge_type=point.charge_type,
                consumed_service=point.consumed_service,
                billing_currency_code=point.billing_currency_code,
                customer_header=point.customer_header,
                billing_account_name=point.billing_account_name,
                invoice_section_name=point.invoice_section_name,
                instance_name=point.instance_name,
                resource_group=point.resource_group,
                resource_location=point.resource_location,
                meter_category=point.meter_category,
                meter_subcategory=point.meter_subcategory,
                meter_name=point.meter_name,
                product_name=point.product_name,
                publisher_name=point.publisher_name,
                partner_name=point.partner_name,
                quantity=float(point.quantity),
                unit_of_measure=point.unit_of_measure,
                unit_price=float(point.unit_price),
                cost_amount=float(point.cost_amount),
                data_source=point.data_source,
            )
        )

    session.flush()
    return len(usage_points)


def _usage_stmt(start_date: date, end_date: date) -> Select[tuple]:
    return (
        select(
            Customer.id.label("customer_row_id"),
            Customer.customer_name,
            Customer.subscription_id,
            Customer.usage_quota,
            AzureCredential.config_name.label("credential_name"),
            UsageRecord.usage_date,
            UsageRecord.subscription_name,
            UsageRecord.billing_currency_code,
            UsageRecord.cost_amount,
            UsageRecord.data_source,
        )
        .join(UsageRecord, UsageRecord.customer_id == Customer.id)
        .join(AzureCredential, AzureCredential.id == Customer.azure_credential_id)
        .where(UsageRecord.usage_date.between(start_date, end_date))
    )


def query_usage_dataframe(
    session: Session,
    start_date: date,
    end_date: date,
    customer_keyword: str = "",
    subscription_keyword: str = "",
    credential_id: int | None = None,
) -> pd.DataFrame:
    stmt = _usage_stmt(start_date, end_date)

    if customer_keyword.strip():
        stmt = stmt.where(Customer.customer_name.ilike(f"%{customer_keyword.strip()}%"))
    if subscription_keyword.strip():
        stmt = stmt.where(Customer.subscription_id.ilike(f"%{subscription_keyword.strip()}%"))
    if credential_id is not None:
        stmt = stmt.where(AzureCredential.id == credential_id)

    rows = session.execute(stmt.order_by(UsageRecord.usage_date.asc())).all()
    data = [
        {
            "customer_row_id": row.customer_row_id,
            "customer_name": row.customer_name,
            "subscription_id": row.subscription_id,
            "usage_quota": float(row.usage_quota),
            "credential_name": row.credential_name,
            "usage_date": row.usage_date,
            "subscription_name": row.subscription_name,
            "billing_currency_code": row.billing_currency_code,
            "daily_cost": float(row.cost_amount),
            "data_source": row.data_source,
        }
        for row in rows
    ]
    raw_df = pd.DataFrame(data)
    if raw_df.empty:
        return raw_df

    daily_df = (
        raw_df.groupby(
            [
                "customer_row_id",
                "customer_name",
                "subscription_id",
                "usage_quota",
                "credential_name",
                "usage_date",
            ],
            as_index=False,
            dropna=False,
        )
        .agg(
            {
                "subscription_name": "first",
                "billing_currency_code": "first",
                "daily_cost": "sum",
                "data_source": "last",
            }
        )
        .sort_values(["customer_row_id", "usage_date"], ascending=[True, True])
    )
    daily_df["current_usage"] = (
        daily_df.groupby("customer_row_id")["daily_cost"].cumsum().round(2)
    )
    daily_df["customer_label"] = (
        daily_df["credential_name"].astype(str) + " | " + daily_df["customer_name"].astype(str)
    )
    return daily_df.reset_index(drop=True)


def query_usage_detail_dataframe(
    session: Session,
    start_date: date,
    end_date: date,
    customer_keyword: str = "",
    subscription_keyword: str = "",
    customer_id: int | None = None,
    credential_id: int | None = None,
) -> pd.DataFrame:
    stmt = (
        select(
            AzureCredential.config_name,
            Customer.customer_name,
            Customer.subscription_id,
            UsageRecord.usage_date,
            UsageRecord.subscription_name,
            UsageRecord.charge_type,
            UsageRecord.consumed_service,
            UsageRecord.customer_header,
            UsageRecord.instance_name,
            UsageRecord.resource_group,
            UsageRecord.resource_location,
            UsageRecord.meter_category,
            UsageRecord.meter_subcategory,
            UsageRecord.meter_name,
            UsageRecord.product_name,
            UsageRecord.publisher_name,
            UsageRecord.partner_name,
            UsageRecord.quantity,
            UsageRecord.unit_of_measure,
            UsageRecord.unit_price,
            UsageRecord.cost_amount,
            UsageRecord.billing_currency_code,
            UsageRecord.data_source,
            UsageRecord.pulled_at,
        )
        .join(UsageRecord, UsageRecord.customer_id == Customer.id)
        .join(AzureCredential, AzureCredential.id == Customer.azure_credential_id)
        .where(UsageRecord.usage_date.between(start_date, end_date))
    )

    if customer_keyword.strip():
        stmt = stmt.where(Customer.customer_name.ilike(f"%{customer_keyword.strip()}%"))
    if subscription_keyword.strip():
        stmt = stmt.where(Customer.subscription_id.ilike(f"%{subscription_keyword.strip()}%"))
    if customer_id is not None:
        stmt = stmt.where(Customer.id == customer_id)
    if credential_id is not None:
        stmt = stmt.where(AzureCredential.id == credential_id)

    rows = session.execute(
        stmt.order_by(UsageRecord.usage_date.desc(), UsageRecord.cost_amount.desc())
    ).all()
    data = [
        {
            "客户抬头": row.config_name,
            "客户名称": row.customer_name,
            "订阅编号": row.subscription_id,
            "订阅名称": row.subscription_name,
            "使用日期": row.usage_date,
            "Azure客户抬头": row.customer_header,
            "计费类型": row.charge_type,
            "消费服务": row.consumed_service,
            "实例名称": row.instance_name,
            "资源组": row.resource_group,
            "资源地域": row.resource_location,
            "计量类别": row.meter_category,
            "计量子类": row.meter_subcategory,
            "计量名称": row.meter_name,
            "产品名称": row.product_name,
            "发布商名称": row.publisher_name,
            "合作伙伴名称": row.partner_name,
            "数量": float(row.quantity),
            "单位": row.unit_of_measure,
            "单价": float(row.unit_price),
            "金额": float(row.cost_amount),
            "币种": row.billing_currency_code,
            "数据来源": row.data_source,
            "拉取时间": row.pulled_at,
        }
        for row in rows
    ]
    return pd.DataFrame(data)


def query_customer_quota_dataframe(session: Session) -> pd.DataFrame:
    rows = session.execute(
        select(
            Customer.id,
            AzureCredential.config_name,
            Customer.customer_name,
            Customer.subscription_id,
            Customer.usage_quota,
            Customer.updated_at,
            AzureCredential.default_usage_quota,
        )
        .join(AzureCredential, AzureCredential.id == Customer.azure_credential_id)
        .order_by(AzureCredential.config_name.asc(), Customer.customer_name.asc())
    ).all()
    data = [
        {
            "ID": row.id,
            "客户抬头": row.config_name,
            "客户名称": row.customer_name,
            "订阅编号": row.subscription_id,
            "配额": float(row.usage_quota),
            "默认总成本": float(row.default_usage_quota),
            "更新时间": row.updated_at,
        }
        for row in rows
    ]
    return pd.DataFrame(data)
