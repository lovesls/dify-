from __future__ import annotations

import json
import os
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import requests


@dataclass(frozen=True)
class SubscriptionPayload:
    subscription_id: str
    display_name: str
    tenant_id: str
    state: str


@dataclass(frozen=True)
class UsageRecordPayload:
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


class AzureConsumptionClient:
    """
    Azure 用量数据读取服务。

    AZURE_CONSUMPTION_MODE:
    - mock: 使用本地模拟数据（默认）
    - cost_query: 使用 Cost Management Query API（日粒度聚合，推荐）
    - usage_details: 使用 Consumption Usage Details API（微软已标注将弃用）
    """

    def __init__(
        self,
        *,
        mode: str | None = None,
        api_base: str | None = None,
        tenant_id: str,
        client_id: str,
        client_secret: str,
    ) -> None:
        self.mode = (mode or os.getenv("AZURE_CONSUMPTION_MODE", "mock")).strip().lower()
        self.api_base = (api_base or os.getenv("AZURE_API_BASE", "https://management.azure.com")).rstrip("/")

        self.tenant_id = tenant_id.strip()
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()

        self.cost_query_api_version = os.getenv("AZURE_COST_QUERY_API_VERSION", "2025-03-01")
        self.consumption_api_version = os.getenv("AZURE_CONSUMPTION_API_VERSION", "2024-08-01")
        self.billing_api_version = os.getenv("AZURE_BILLING_API_VERSION", "2018-03-01-preview")

        self.timeout_seconds = int(os.getenv("AZURE_REQUEST_TIMEOUT", "30"))
        self.cost_aggregation_field = os.getenv("AZURE_COST_AGGREGATION_FIELD", "PreTaxCost")
        self.max_pages = int(os.getenv("AZURE_USAGE_DETAILS_MAX_PAGES", "100"))
        self.cost_query_date_field = os.getenv("AZURE_COST_QUERY_DATE_FIELD", "UsageDate")
        self.cost_query_amount_field = os.getenv("AZURE_COST_QUERY_AMOUNT_FIELD", "PreTaxCost")
        self.usage_details_date_field = os.getenv("AZURE_USAGE_DETAILS_DATE_FIELD", "date")
        self.usage_details_amount_field = os.getenv(
            "AZURE_USAGE_DETAILS_AMOUNT_FIELD",
            "costInBillingCurrency",
        )
        self.debug_schema = os.getenv("AZURE_DEBUG_SCHEMA", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

        self._access_token: str | None = None
        self._token_expires_at: datetime | None = None

    def list_subscriptions(self) -> list[SubscriptionPayload]:
        token = self._get_access_token()
        response = requests.get(
            f"{self.api_base}/subscriptions",
            params={"api-version": "2022-12-01"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()

        subscriptions: list[SubscriptionPayload] = []
        for item in payload.get("value", []):
            subscription_id = str(item.get("subscriptionId", "")).strip()
            if not subscription_id:
                continue
            subscriptions.append(
                SubscriptionPayload(
                    subscription_id=subscription_id,
                    display_name=str(item.get("displayName", "")).strip() or subscription_id,
                    tenant_id=str(item.get("tenantId", "")).strip(),
                    state=str(item.get("state", "")).strip(),
                )
            )
        return subscriptions

    def fetch_usage_records(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
        usage_quota: float,
    ) -> tuple[list[UsageRecordPayload], str]:
        if self.mode == "mock":
            records = self._mock_usage(
                subscription_id=subscription_id,
                start_date=start_date,
                end_date=end_date,
                usage_quota=usage_quota,
            )
            return records, "mock"

        if self.mode == "cost_query":
            records = self._fetch_cost_query_usage(
                subscription_id=subscription_id,
                start_date=start_date,
                end_date=end_date,
            )
            return records, "azure-cost-query"

        if self.mode == "usage_details":
            records = self._fetch_usage_details(
                subscription_id=subscription_id,
                start_date=start_date,
                end_date=end_date,
            )
            return records, "azure-usage-details"

        raise ValueError(
            f"Unsupported AZURE_CONSUMPTION_MODE={self.mode!r}. "
            "Allowed: mock, cost_query, usage_details."
        )

    def fetch_usage_detail_rows(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        if self.mode == "usage_details":
            return self._fetch_usage_detail_rows_from_usage_details(
                subscription_id=subscription_id,
                start_date=start_date,
                end_date=end_date,
            )

        records, _ = self.fetch_usage_records(
            subscription_id=subscription_id,
            start_date=start_date,
            end_date=end_date,
            usage_quota=0.0,
        )
        return [
            {
                "使用日期": record.usage_date,
                "订阅名称": record.subscription_name,
                "计费类型": record.charge_type,
                "消费服务": record.consumed_service,
                "资源组": record.resource_group,
                "资源地域": record.resource_location,
                "计量类别": record.meter_category,
                "计量名称": record.meter_name,
                "产品名称": record.product_name,
                "数量": record.quantity,
                "单位": record.unit_of_measure,
                "单价": record.unit_price,
                "金额": record.cost_amount,
                "币种": record.billing_currency_code,
            }
            for record in records
        ]

    def fetch_billing_period_rows(self, subscription_id: str) -> list[dict[str, Any]]:
        token = self._get_access_token()
        url = (
            f"{self.api_base}/subscriptions/{subscription_id}"
            "/providers/Microsoft.Billing/billingPeriods"
        )
        next_link: str | None = url
        params: dict[str, Any] | None = {
            "api-version": self.billing_api_version,
            "$top": 100,
        }
        rows: list[dict[str, Any]] = []

        while next_link:
            response = requests.get(
                url=next_link,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=self.timeout_seconds,
            )
            self._raise_for_status_with_details(response, "Billing Periods 查询")
            payload = response.json()

            for item in payload.get("value", []):
                if isinstance(item, dict):
                    rows.append(self._flatten_api_item(item))

            next_link = payload.get("nextLink")
            params = None

        return rows

    def _fetch_cost_query_usage(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
    ) -> list[UsageRecordPayload]:
        token = self._get_access_token()
        url = (
            f"{self.api_base}/subscriptions/{subscription_id}"
            "/providers/Microsoft.CostManagement/query"
        )
        body = {
            "type": "Usage",
            "timeframe": "Custom",
            "timePeriod": {
                "from": f"{start_date.isoformat()}T00:00:00Z",
                "to": f"{end_date.isoformat()}T23:59:59Z",
            },
            "dataset": {
                "granularity": "Daily",
                "aggregation": {
                    "totalCost": {
                        "name": self.cost_aggregation_field,
                        "function": "Sum",
                    }
                },
            },
        }

        response = requests.post(
            url=url,
            params={"api-version": self.cost_query_api_version},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()

        properties = payload.get("properties", {})
        columns = properties.get("columns", [])
        rows = properties.get("rows", [])
        column_names = [str(column.get("name", "")) for column in columns]
        if self.debug_schema:
            print(
                "[AZURE][cost_query] columns=",
                column_names,
                " first_row=",
                rows[0] if rows else None,
            )

        self._validate_fields_in_columns(
            source_name="Cost Query response",
            available_columns=column_names,
            required_fields=[self.cost_query_date_field, self.cost_query_amount_field],
        )

        records: list[UsageRecordPayload] = []
        for row in rows:
            if not isinstance(row, list):
                continue
            row_data = dict(zip(column_names, row, strict=False))
            usage_day = self._extract_row_date(row_data, self.cost_query_date_field)
            if usage_day is None:
                continue

            records.append(
                UsageRecordPayload(
                    usage_date=usage_day,
                    subscription_guid=subscription_id,
                    subscription_name="",
                    charge_type="Usage",
                    consumed_service="",
                    billing_currency_code=str(
                        self._get_value_case_insensitive(row_data, "Currency") or ""
                    ),
                    customer_header="",
                    billing_account_name="",
                    invoice_section_name="",
                    instance_name="",
                    resource_group="",
                    resource_location="",
                    meter_category="",
                    meter_subcategory="",
                    meter_name="",
                    product_name="",
                    publisher_name="",
                    partner_name="",
                    quantity=0.0,
                    unit_of_measure="",
                    unit_price=0.0,
                    cost_amount=self._extract_row_amount(row_data, self.cost_query_amount_field),
                )
            )
        return records

    def _fetch_usage_details(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
    ) -> list[UsageRecordPayload]:
        records: list[UsageRecordPayload] = []
        for properties in self._iterate_usage_detail_properties(
            subscription_id=subscription_id,
            start_date=start_date,
            end_date=end_date,
        ):
            usage_day = self._extract_usage_details_date(
                properties,
                self.usage_details_date_field,
            )
            if usage_day is None:
                continue

            records.append(
                UsageRecordPayload(
                    usage_date=usage_day,
                    subscription_guid=str(
                        self._get_value_case_insensitive(properties, "subscriptionGuid")
                        or subscription_id
                    ),
                    subscription_name=str(
                        self._get_value_case_insensitive(properties, "subscriptionName") or ""
                    ),
                    charge_type=str(
                        self._get_value_case_insensitive(properties, "chargeType") or ""
                    ),
                    consumed_service=str(
                        self._get_value_case_insensitive(properties, "consumedService") or ""
                    ),
                    billing_currency_code=str(
                        self._get_value_case_insensitive(
                            properties,
                            "billingCurrencyCode",
                        )
                        or ""
                    ),
                    customer_header=str(
                        self._get_value_case_insensitive(properties, "customerName") or ""
                    ),
                    billing_account_name="",
                    invoice_section_name="",
                    instance_name=str(
                        self._get_value_case_insensitive(properties, "instanceName") or ""
                    ),
                    resource_group=str(
                        self._get_value_case_insensitive(properties, "resourceGroup") or ""
                    ),
                    resource_location=str(
                        self._get_value_case_insensitive(properties, "resourceLocation") or ""
                    ),
                    meter_category=str(
                        self._get_value_case_insensitive(properties, "meterCategory") or ""
                    ),
                    meter_subcategory=str(
                        self._get_value_case_insensitive(properties, "meterSubCategory") or ""
                    ),
                    meter_name=str(
                        self._get_value_case_insensitive(properties, "meterName") or ""
                    ),
                    product_name=str(
                        self._get_value_case_insensitive(properties, "product") or ""
                    ),
                    publisher_name=str(
                        self._get_value_case_insensitive(properties, "publisherName") or ""
                    ),
                    partner_name=str(
                        self._get_value_case_insensitive(properties, "partnerName") or ""
                    ),
                    quantity=self._coerce_float(
                        self._get_value_case_insensitive(properties, "quantity")
                    ),
                    unit_of_measure=str(
                        self._get_value_case_insensitive(properties, "unitOfMeasure") or ""
                    ),
                    unit_price=self._coerce_float(
                        self._get_value_case_insensitive(properties, "unitPrice")
                    ),
                    cost_amount=self._extract_usage_details_amount(
                        properties,
                        self.usage_details_amount_field,
                    ),
                )
            )

        return records

    def _fetch_usage_detail_rows_from_usage_details(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for properties in self._iterate_usage_detail_properties(
            subscription_id=subscription_id,
            start_date=start_date,
            end_date=end_date,
        ):
            rows.append(
                {
                    "使用日期": self._extract_usage_details_date(
                        properties,
                        self.usage_details_date_field,
                    ),
                    "客户抬头": str(
                        self._get_value_case_insensitive(properties, "customerName") or ""
                    ),
                    "订阅名称": str(
                        self._get_value_case_insensitive(properties, "subscriptionName") or ""
                    ),
                    "计费类型": str(
                        self._get_value_case_insensitive(properties, "chargeType") or ""
                    ),
                    "消费服务": str(
                        self._get_value_case_insensitive(properties, "consumedService") or ""
                    ),
                    "实例名称": str(
                        self._get_value_case_insensitive(properties, "instanceName") or ""
                    ),
                    "资源组": str(
                        self._get_value_case_insensitive(properties, "resourceGroup") or ""
                    ),
                    "资源地域": str(
                        self._get_value_case_insensitive(properties, "resourceLocation") or ""
                    ),
                    "计量类别": str(
                        self._get_value_case_insensitive(properties, "meterCategory") or ""
                    ),
                    "计量子类": str(
                        self._get_value_case_insensitive(properties, "meterSubCategory") or ""
                    ),
                    "计量名称": str(
                        self._get_value_case_insensitive(properties, "meterName") or ""
                    ),
                    "产品名称": str(
                        self._get_value_case_insensitive(properties, "product") or ""
                    ),
                    "发布商名称": str(
                        self._get_value_case_insensitive(properties, "publisherName") or ""
                    ),
                    "合作伙伴名称": str(
                        self._get_value_case_insensitive(properties, "partnerName") or ""
                    ),
                    "数量": self._coerce_float(
                        self._get_value_case_insensitive(properties, "quantity")
                    ),
                    "单位": str(
                        self._get_value_case_insensitive(properties, "unitOfMeasure") or ""
                    ),
                    "单价": self._coerce_float(
                        self._get_value_case_insensitive(properties, "unitPrice")
                    ),
                    "金额": self._extract_usage_details_amount(
                        properties,
                        self.usage_details_amount_field,
                    ),
                    "币种": str(
                        self._get_value_case_insensitive(properties, "billingCurrencyCode") or ""
                    ),
                }
            )
        return rows

    def _iterate_usage_detail_properties(
        self,
        subscription_id: str,
        start_date: date,
        end_date: date,
    ) -> list[dict[str, Any]]:
        token = self._get_access_token()
        url = (
            f"{self.api_base}/subscriptions/{subscription_id}"
            "/providers/Microsoft.Consumption/usageDetails"
        )
        next_link: str | None = url
        params: dict[str, Any] | None = {
            "api-version": self.consumption_api_version,
            "$top": 1000,
        }
        page_count = 0
        validated_fields = False
        properties_list: list[dict[str, Any]] = []

        while next_link and page_count < self.max_pages:
            response = requests.get(
                url=next_link,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            payload = response.json()

            for item in payload.get("value", []):
                properties = item.get("properties", {})
                if self.debug_schema and properties:
                    print(
                        "[AZURE][usage_details] property_keys=",
                        list(properties.keys()),
                        " sample_date=",
                        properties.get(self.usage_details_date_field),
                        " sample_amount=",
                        properties.get(self.usage_details_amount_field),
                    )
                if properties and not validated_fields:
                    self._validate_fields_in_columns(
                        source_name="Usage Details properties",
                        available_columns=list(properties.keys()),
                        required_fields=[
                            self.usage_details_date_field,
                            self.usage_details_amount_field,
                        ],
                    )
                    validated_fields = True

                usage_day = self._extract_usage_details_date(
                    properties,
                    self.usage_details_date_field,
                )
                if usage_day is None or usage_day < start_date or usage_day > end_date:
                    continue
                properties_list.append(properties)

            next_link = payload.get("nextLink")
            params = None
            page_count += 1

        return properties_list

    def _get_access_token(self) -> str:
        self._validate_credentials()
        now = datetime.utcnow()

        if (
            self._access_token
            and self._token_expires_at
            and now < self._token_expires_at - timedelta(seconds=60)
        ):
            return self._access_token

        token_url = f"https://login.microsoftonline.com/{self.tenant_id}/oauth2/v2.0/token"
        response = requests.post(
            token_url,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": "https://management.azure.com/.default",
                "grant_type": "client_credentials",
            },
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        payload = response.json()

        access_token = payload.get("access_token")
        if not access_token:
            raise RuntimeError("Failed to acquire Azure access token: access_token missing.")

        self._access_token = access_token
        self._token_expires_at = now + timedelta(seconds=int(payload.get("expires_in", 3600)))
        return access_token

    def _validate_credentials(self) -> None:
        if self.mode == "mock":
            return

        missing = []
        if not self.tenant_id:
            missing.append("tenant_id")
        if not self.client_id:
            missing.append("client_id")
        if not self.client_secret:
            missing.append("client_secret")
        if missing:
            raise RuntimeError(
                "数据库中的 Azure 凭据不完整："
                + ", ".join(missing)
                + "."
            )

    @staticmethod
    def _extract_row_date(row_data: dict[str, Any], date_field: str) -> date | None:
        value = AzureConsumptionClient._get_value_case_insensitive(row_data, date_field)
        return AzureConsumptionClient._parse_any_date(value)

    @staticmethod
    def _extract_row_amount(row_data: dict[str, Any], amount_field: str) -> float:
        return AzureConsumptionClient._coerce_float(
            AzureConsumptionClient._get_value_case_insensitive(row_data, amount_field)
        )

    @staticmethod
    def _extract_usage_details_date(properties: dict[str, Any], date_field: str) -> date | None:
        value = AzureConsumptionClient._get_value_case_insensitive(properties, date_field)
        return AzureConsumptionClient._parse_any_date(value)

    @staticmethod
    def _extract_usage_details_amount(properties: dict[str, Any], amount_field: str) -> float:
        return AzureConsumptionClient._coerce_float(
            AzureConsumptionClient._get_value_case_insensitive(properties, amount_field)
        )

    @staticmethod
    def _get_value_case_insensitive(data: dict[str, Any], key: str) -> Any:
        target = key.lower()
        for current_key, value in data.items():
            if str(current_key).lower() == target:
                return value
        return None

    @staticmethod
    def _validate_fields_in_columns(
        source_name: str,
        available_columns: list[str],
        required_fields: list[str],
    ) -> None:
        available_lower = {column.lower() for column in available_columns}
        missing = [field for field in required_fields if field.lower() not in available_lower]
        if missing:
            raise RuntimeError(
                f"{source_name} missing configured fields: {missing}. "
                f"Available fields: {available_columns}"
            )

    @staticmethod
    def _parse_any_date(value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, date):
            return value
        if isinstance(value, int):
            text = str(value)
            if len(text) == 8:
                try:
                    return datetime.strptime(text, "%Y%m%d").date()
                except ValueError:
                    return None
            return None
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            if len(raw) == 8 and raw.isdigit():
                try:
                    return datetime.strptime(raw, "%Y%m%d").date()
                except ValueError:
                    return None
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
            except ValueError:
                return None
        return None

    @staticmethod
    def _mock_usage(
        subscription_id: str,
        start_date: date,
        end_date: date,
        usage_quota: float,
    ) -> list[UsageRecordPayload]:
        seed = sum(ord(char) for char in subscription_id) + int(start_date.strftime("%Y%m%d"))
        rng = random.Random(seed)

        records: list[UsageRecordPayload] = []
        current_date = start_date
        while current_date <= end_date:
            daily_amount = max(
                0.0,
                usage_quota * rng.uniform(0.003, 0.03) + usage_quota * rng.uniform(-0.002, 0.002),
            )
            records.append(
                UsageRecordPayload(
                    usage_date=current_date,
                    subscription_guid=subscription_id,
                    subscription_name=subscription_id,
                    charge_type="Usage",
                    consumed_service="Mock Service",
                    billing_currency_code="CNY",
                    customer_header="",
                    billing_account_name="",
                    invoice_section_name="",
                    instance_name="",
                    resource_group="mock-resource-group",
                    resource_location="chinaeast2",
                    meter_category="Mock Meter",
                    meter_subcategory="",
                    meter_name="Mock Daily Usage",
                    product_name="Mock Product",
                    publisher_name="",
                    partner_name="",
                    quantity=1.0,
                    unit_of_measure="Day",
                    unit_price=round(daily_amount, 2),
                    cost_amount=round(daily_amount, 2),
                )
            )
            current_date += timedelta(days=1)
        return records

    @staticmethod
    def _coerce_float(value: Any) -> float:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return 0.0
        return 0.0

    @staticmethod
    def _flatten_api_item(item: dict[str, Any]) -> dict[str, Any]:
        flattened: dict[str, Any] = {}
        for key, value in item.items():
            if key == "properties" and isinstance(value, dict):
                for prop_key, prop_value in value.items():
                    flattened[prop_key] = AzureConsumptionClient._normalize_display_value(
                        prop_value
                    )
                continue
            flattened[key] = AzureConsumptionClient._normalize_display_value(value)
        return flattened

    @staticmethod
    def _normalize_display_value(value: Any) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False, default=str)
        return value

    @staticmethod
    def _raise_for_status_with_details(response: requests.Response, operation_name: str) -> None:
        if response.ok:
            return

        detail = response.text
        try:
            payload = response.json()
        except ValueError:
            payload = None
        else:
            if isinstance(payload, dict):
                code = str(payload.get("code", "")).strip()
                message = str(payload.get("message", "")).strip()
                detail = " ".join(part for part in (code, message) if part).strip() or detail

        raise RuntimeError(
            f"{operation_name}失败（HTTP {response.status_code}）：{detail}"
        )
