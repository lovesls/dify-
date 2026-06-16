from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from pprint import pprint
from typing import Any

import requests
from dotenv import load_dotenv
from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

load_dotenv(PROJECT_ROOT / ".env")

from subscription_monitor.services.azure_consumption import (  # noqa: E402
    AzureConsumptionClient,
)
from subscription_monitor.database import session_scope  # noqa: E402
from subscription_monitor.models import AzureCredential  # noqa: E402


def list_subscriptions(client: AzureConsumptionClient) -> list[dict]:
    token = client._get_access_token()
    response = requests.get(
        f"{client.api_base}/subscriptions",
        params={"api-version": "2022-12-01"},
        headers={"Authorization": f"Bearer {token}"},
        timeout=client.timeout_seconds,
    )
    response.raise_for_status()
    payload = response.json()
    return payload.get("value", [])


def inspect_cost_query(
    client: AzureConsumptionClient,
    subscription_id: str,
    start_date: date,
    end_date: date,
) -> None:
    token = client._get_access_token()
    response = requests.post(
        url=(
            f"{client.api_base}/subscriptions/{subscription_id}"
            "/providers/Microsoft.CostManagement/query"
        ),
        params={"api-version": client.cost_query_api_version},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={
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
                        "name": client.cost_aggregation_field,
                        "function": "Sum",
                    }
                },
            },
        },
        timeout=client.timeout_seconds,
    )
    try:
        response.raise_for_status()
    except requests.HTTPError:
        print("=== Cost Query 请求失败 ===")
        _print_http_error(response)
        return
    payload = response.json()
    properties = payload.get("properties", {})
    columns = properties.get("columns", [])
    rows = properties.get("rows", [])

    print("=== Cost Query 顶层字段 ===")
    print(list(payload.keys()))
    print("=== Cost Query properties 字段 ===")
    print(list(properties.keys()))
    print("=== Cost Query columns ===")
    pprint(columns)
    print("=== Cost Query 首行示例 ===")
    pprint(rows[0] if rows else None)


def inspect_usage_details(
    client: AzureConsumptionClient,
    subscription_id: str,
) -> None:
    token = client._get_access_token()
    response = requests.get(
        url=(
            f"{client.api_base}/subscriptions/{subscription_id}"
            "/providers/Microsoft.Consumption/usageDetails"
        ),
        params={
            "api-version": client.consumption_api_version,
            "$top": 1,
        },
        headers={"Authorization": f"Bearer {token}"},
        timeout=client.timeout_seconds,
    )
    try:
        response.raise_for_status()
    except requests.HTTPError:
        print("=== Usage Details 请求失败 ===")
        _print_http_error(response)
        return
    payload = response.json()
    values = payload.get("value", [])
    first_item = values[0] if values else {}
    first_properties = first_item.get("properties", {})

    print("=== Usage Details 顶层字段 ===")
    print(list(payload.keys()))
    print("=== Usage Details 首条字段 ===")
    print(list(first_item.keys()))
    print("=== Usage Details properties 字段 ===")
    print(list(first_properties.keys()))
    print("=== Usage Details 首条示例 ===")
    print(json.dumps(first_item, ensure_ascii=False, indent=2, default=str))


def _print_http_error(response: requests.Response) -> None:
    retry_after = response.headers.get("Retry-After")
    print(f"status={response.status_code}")
    if retry_after:
        print(f"retry_after={retry_after}")
    try:
        data: Any = response.json()
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except ValueError:
        print(response.text)


def _resolve_credential(credential_id: int | None) -> AzureCredential:
    with session_scope() as session:
        stmt = select(AzureCredential).where(AzureCredential.is_active.is_(True))
        if credential_id is not None:
            stmt = stmt.where(AzureCredential.id == credential_id)
        stmt = stmt.order_by(AzureCredential.id.asc())
        credential = session.scalars(stmt).first()

    if not credential:
        if credential_id is not None:
            raise RuntimeError(f"未找到启用中的云配置，ID={credential_id}。")
        raise RuntimeError("未找到启用中的云配置，请先在数据库中创建 Azure 凭据。")
    return credential


def main() -> None:
    parser = argparse.ArgumentParser(description="探测 Azure 成本接口返回字段")
    parser.add_argument("--credential-id", type=int, help="指定云配置 ID")
    parser.add_argument("--subscription-id", help="指定订阅 ID；不传则自动取第一个可见订阅")
    parser.add_argument("--days", type=int, default=7, help="回溯天数，默认 7 天")
    args = parser.parse_args()

    credential = _resolve_credential(args.credential_id)
    client = AzureConsumptionClient(
        tenant_id=credential.tenant_id,
        client_id=credential.client_id,
        client_secret=credential.client_secret,
    )
    subscriptions = list_subscriptions(client)

    print("=== 当前服务主体可见订阅 ===")
    if not subscriptions:
        print("未查询到任何可见订阅。请检查该应用是否被分配到订阅范围权限。")
        return

    for item in subscriptions:
        print(
            {
                "subscriptionId": item.get("subscriptionId"),
                "displayName": item.get("displayName"),
                "state": item.get("state"),
                "tenantId": item.get("tenantId"),
            }
        )

    subscription_id = args.subscription_id or str(
        subscriptions[0].get("subscriptionId", "")
    ).strip()
    if not subscription_id:
        raise RuntimeError("未能解析订阅 ID。")

    end_date = date.today()
    start_date = end_date - timedelta(days=max(1, args.days))

    print(f"=== 使用订阅 {subscription_id} 探测 {start_date} 到 {end_date} ===")
    inspect_cost_query(client, subscription_id, start_date, end_date)
    inspect_usage_details(client, subscription_id)


if __name__ == "__main__":
    main()
