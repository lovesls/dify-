from __future__ import annotations

import smtplib
from email.message import EmailMessage

from subscription_monitor.config import SETTINGS


def is_alert_email_configured() -> bool:
    return bool(
        SETTINGS.smtp_host
        and SETTINGS.smtp_from_email
        and SETTINGS.alert_email_recipients
    )


def send_alert_email(subject: str, body: str) -> None:
    if not is_alert_email_configured():
        raise RuntimeError("未配置 SMTP_HOST、SMTP_FROM_EMAIL 或 ALERT_EMAIL_TO，无法发送预警邮件。")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = SETTINGS.smtp_from_email
    message["To"] = ", ".join(SETTINGS.alert_email_recipients)
    message.set_content(body)

    smtp_client_cls = smtplib.SMTP_SSL if SETTINGS.smtp_use_ssl else smtplib.SMTP
    with smtp_client_cls(SETTINGS.smtp_host, SETTINGS.smtp_port, timeout=30) as smtp_client:
        if not SETTINGS.smtp_use_ssl and SETTINGS.smtp_use_tls:
            smtp_client.starttls()
        if SETTINGS.smtp_username or SETTINGS.smtp_password:
            smtp_client.login(SETTINGS.smtp_username, SETTINGS.smtp_password)
        smtp_client.send_message(message)
