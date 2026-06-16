from __future__ import annotations

import os
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from subscription_monitor.config import SETTINGS
from subscription_monitor.crud import create_azure_credential, create_customer
from subscription_monitor.models import Customer
from subscription_monitor.services.usage_sync import sync_usage_for_window

SEED_CUSTOMERS = [
    ("Acme China", "sub-acme-001", 12000.0),
    ("Blue Ocean Tech", "sub-blue-002", 18000.0),
    ("Nova Retail", "sub-nova-003", 9500.0),
    ("River Logistics", "sub-river-004", 22000.0),
]


def ensure_demo_data(session: Session) -> bool:
    mode = os.getenv("AZURE_CONSUMPTION_MODE", "mock").strip().lower()
    if mode == "mock":
        return _ensure_mock_demo_data(session)
    return False


def _ensure_mock_demo_data(session: Session) -> bool:
    has_customer = session.scalars(select(Customer.id).limit(1)).first()
    if has_customer:
        return False

    credential = session.scalars(select(AzureCredential).limit(1)).first()
    if not credential:
        credential = create_azure_credential(
            session=session,
            config_name="Mock 配置",
            tenant_id="mock-tenant",
            client_id="mock-client",
            client_secret="mock-secret",
            secret_id="",
            is_active=True,
        )

    for name, sub_id, quota in SEED_CUSTOMERS:
        create_customer(
            session=session,
            azure_credential_id=credential.id,
            customer_name=name,
            subscription_id=sub_id,
            usage_quota=quota,
        )

    end_date = date.today()
    start_date = end_date - timedelta(days=max(7, SETTINGS.default_seed_days))
    sync_usage_for_window(
        session,
        start_date=start_date,
        end_date=end_date,
        trigger_source="auto",
    )
    return True
