from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from subscription_monitor.crud import MAX_THRESHOLD_COUNT, normalize_thresholds
from subscription_monitor.database import Base
from subscription_monitor.models import AzureCredential, Customer, UsageAlertRecord, UsageRecord
from subscription_monitor.services.usage_alerts import evaluate_customer_usage_alert


class UsageAlertTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite:///:memory:", future=True)
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            future=True,
        )
        self.session: Session = self.session_factory()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_normalize_thresholds_compresses_empty_values(self) -> None:
        thresholds = normalize_thresholds([20, None, "", 70])
        self.assertEqual(thresholds, [20, 70])

    def test_normalize_thresholds_requires_strictly_increasing_values(self) -> None:
        with self.assertRaisesRegex(ValueError, "严格递增"):
            normalize_thresholds([20, 20])

        with self.assertRaisesRegex(ValueError, "严格递增"):
            normalize_thresholds([20, 10])

    def test_normalize_thresholds_rejects_non_integer_percentage(self) -> None:
        with self.assertRaisesRegex(ValueError, "整数百分比"):
            normalize_thresholds([10.5])

    def test_normalize_thresholds_rejects_more_than_max_count(self) -> None:
        threshold_values = list(range(10, 10 + MAX_THRESHOLD_COUNT + 1))
        with self.assertRaisesRegex(ValueError, "最多只能配置"):
            normalize_thresholds(threshold_values)

    def test_repeated_evaluation_does_not_send_duplicate_threshold_emails(self) -> None:
        credential = AzureCredential(
            config_name="测试抬头",
            tenant_id="tenant",
            client_id="client",
            client_secret="secret",
            default_usage_quota=100.0,
            threshold_1_pct=10,
            threshold_2_pct=30,
            threshold_3_pct=50,
            threshold_4_pct=None,
            secret_id="",
            is_active=True,
        )
        customer = Customer(
            azure_credential_id=1,
            customer_name="测试订阅",
            subscription_id="sub-001",
            usage_quota=100.0,
        )
        self.session.add(credential)
        self.session.flush()
        customer.azure_credential_id = credential.id
        self.session.add(customer)
        self.session.flush()
        self.session.add(
            UsageRecord(
                customer_id=customer.id,
                usage_date=date.today(),
                subscription_guid="sub-001",
                subscription_name="测试订阅",
                charge_type="Usage",
                consumed_service="Fabric",
                billing_currency_code="USD",
                customer_header="测试抬头",
                billing_account_name="账单账户",
                invoice_section_name="默认分区",
                instance_name="实例",
                resource_group="rg-demo",
                resource_location="eastasia",
                meter_category="Compute",
                meter_subcategory="Pool",
                meter_name="Capacity",
                product_name="Fabric",
                publisher_name="Microsoft",
                partner_name="",
                quantity=1.0,
                unit_of_measure="Hour",
                unit_price=50.0,
                cost_amount=50.0,
                data_source="mock",
            )
        )
        self.session.commit()

        with (
            patch(
                "subscription_monitor.services.usage_alerts.is_alert_email_configured",
                return_value=True,
            ),
            patch("subscription_monitor.services.usage_alerts.send_alert_email") as send_mock,
        ):
            first_result = evaluate_customer_usage_alert(
                session=self.session,
                customer=customer,
                credential=credential,
                trigger_source="manual",
            )
            self.session.commit()

            second_result = evaluate_customer_usage_alert(
                session=self.session,
                customer=customer,
                credential=credential,
                trigger_source="manual",
            )
            self.session.commit()

        self.assertEqual(first_result.sent_email_count, 1)
        self.assertEqual(first_result.sent_threshold_count, 3)
        self.assertEqual(second_result.sent_email_count, 0)
        self.assertEqual(second_result.sent_threshold_count, 0)
        self.assertEqual(send_mock.call_count, 1)

        sent_thresholds = self.session.scalars(
            select(UsageAlertRecord.threshold_pct).order_by(UsageAlertRecord.threshold_pct.asc())
        ).all()
        self.assertEqual(sent_thresholds, [10, 30, 50])


if __name__ == "__main__":
    unittest.main()
