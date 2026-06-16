from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from subscription_monitor.crud import (
    create_alert_records,
    format_thresholds,
    get_credential_thresholds,
    get_customer_usage_total,
    list_sent_alert_thresholds,
)
from subscription_monitor.models import AzureCredential, Customer
from subscription_monitor.services.alert_email import is_alert_email_configured, send_alert_email


@dataclass(frozen=True)
class UsageAlertResult:
    sent_email_count: int = 0
    sent_threshold_count: int = 0
    message: str = ""


def _current_period(today: date | None = None) -> tuple[date, date, str]:
    current_day = today or date.today()
    period_start = current_day.replace(day=1)
    return period_start, current_day, current_day.strftime("%Y-%m")


def _build_email_subject(
    customer: Customer,
    credential: AzureCredential,
    highest_threshold: int,
) -> str:
    return (
        f"[订阅用量预警] {credential.config_name} / {customer.customer_name} "
        f"达到 {highest_threshold}%"
    )


def _build_email_body(
    customer: Customer,
    credential: AzureCredential,
    current_usage: float,
    usage_quota: float,
    usage_rate_pct: float,
    triggered_thresholds: list[int],
    highest_threshold: int,
    period_key: str,
    trigger_source: str,
) -> str:
    trigger_source_label = "自动同步" if trigger_source == "auto" else "手动同步"
    lines = [
        "检测到新的订阅用量预警。",
        "",
        f"客户抬头：{credential.config_name}",
        f"订阅名称：{customer.customer_name}",
        f"订阅编号：{customer.subscription_id}",
        f"当前账期：{period_key}",
        f"触发来源：{trigger_source_label}",
        f"当前用量：{current_usage:.2f}",
        f"用量配额：{usage_quota:.2f}",
        f"当前使用率：{usage_rate_pct:.2f}%",
        f"本次新跨过阈值：{format_thresholds(triggered_thresholds)}",
        f"本次邮件对应最高阈值：{highest_threshold}%",
    ]
    return "\n".join(lines)


def evaluate_customer_usage_alert(
    session: Session,
    customer: Customer,
    credential: AzureCredential,
    trigger_source: str,
) -> UsageAlertResult:
    thresholds = get_credential_thresholds(credential)
    if not thresholds:
        return UsageAlertResult()
    if customer.usage_quota <= 0:
        return UsageAlertResult(
            message=(
                f"{credential.config_name} / {customer.customer_name} 未配置有效配额，"
                "已跳过预警判定。"
            )
        )

    period_start, period_end, period_key = _current_period()
    current_usage = get_customer_usage_total(
        session=session,
        customer_id=customer.id,
        start_date=period_start,
        end_date=period_end,
    )
    usage_rate_pct = (current_usage / float(customer.usage_quota)) * 100
    sent_thresholds = list_sent_alert_thresholds(
        session=session,
        customer_id=customer.id,
        period_key=period_key,
    )
    newly_triggered_thresholds = [
        threshold
        for threshold in thresholds
        if usage_rate_pct >= threshold and threshold not in sent_thresholds
    ]
    if not newly_triggered_thresholds:
        return UsageAlertResult()

    highest_threshold = newly_triggered_thresholds[-1]
    if not is_alert_email_configured():
        return UsageAlertResult(
            message=(
                f"{credential.config_name} / {customer.customer_name} 已达到 "
                f"{highest_threshold}% 预警，但未配置邮件发送参数。"
            )
        )

    send_alert_email(
        subject=_build_email_subject(
            customer=customer,
            credential=credential,
            highest_threshold=highest_threshold,
        ),
        body=_build_email_body(
            customer=customer,
            credential=credential,
            current_usage=current_usage,
            usage_quota=float(customer.usage_quota),
            usage_rate_pct=usage_rate_pct,
            triggered_thresholds=newly_triggered_thresholds,
            highest_threshold=highest_threshold,
            period_key=period_key,
            trigger_source=trigger_source,
        ),
    )
    create_alert_records(
        session=session,
        customer_id=customer.id,
        period_key=period_key,
        threshold_pcts=newly_triggered_thresholds,
        trigger_source=trigger_source,
    )
    return UsageAlertResult(
        sent_email_count=1,
        sent_threshold_count=len(newly_triggered_thresholds),
        message=(
            f"{credential.config_name} / {customer.customer_name} 已发送 "
            f"{highest_threshold}% 预警邮件。"
        ),
    )
