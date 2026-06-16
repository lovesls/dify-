# 客户 Subscription 用量监控看板

基于 Streamlit 的客户订阅用量监控项目。

## 功能

- 客户配置 CRUD：
  - `Customer Name`
  - `Subscription ID`
  - `Usage Quota`
- 用量看板：
  - `Customer Name`
  - `Subscription ID`
  - `Current Usage`
  - `Usage Quota`
  - `Usage Rate` 与告警状态
- 筛选组件：
  - 日期范围（默认当前自然月）
  - 客户名
  - 订阅 ID

## 运行

```bash
pip install -r requirements.txt
streamlit run app.py
```

## 数据库

默认读取 `.env` 中的 `MYSQL_URL`。
未配置时自动回退到本地 SQLite：`subscription_dashboard.db`。

## Azure API 对接

系统支持三种模式，由 `AZURE_CONSUMPTION_MODE` 控制：

- `mock`：模拟数据（默认）
- `cost_query`：使用 Cost Management Query API（日粒度聚合，推荐）
- `usage_details`：使用 Consumption Usage Details API（兼容模式，微软已标注将弃用）

### 1) 配置 `.env`

参考 `.env.example`：

```ini
MYSQL_URL=mysql+pymysql://root:password@127.0.0.1:3306/subscription_dashboard?charset=utf8mb4

AZURE_CONSUMPTION_MODE=cost_query
AZURE_TENANT_ID=<your-tenant-id>
AZURE_CLIENT_ID=<your-client-id>
AZURE_CLIENT_SECRET=<your-client-secret>

AZURE_API_BASE=https://management.azure.com
AZURE_COST_QUERY_API_VERSION=2025-03-01
AZURE_CONSUMPTION_API_VERSION=2024-08-01
AZURE_COST_AGGREGATION_FIELD=PreTaxCost
AZURE_COST_QUERY_DATE_FIELD=UsageDate
AZURE_COST_QUERY_AMOUNT_FIELD=totalCost
AZURE_USAGE_DETAILS_DATE_FIELD=date
AZURE_USAGE_DETAILS_AMOUNT_FIELD=pretaxCost
AZURE_REQUEST_TIMEOUT=30
AZURE_USAGE_DETAILS_MAX_PAGES=100
```

字段映射说明：
- `cost_query` 模式：
  - `AZURE_COST_QUERY_DATE_FIELD`：从 Query 返回列中取日期字段
  - `AZURE_COST_QUERY_AMOUNT_FIELD`：从 Query 返回列中取金额/用量字段
- `usage_details` 模式：
  - `AZURE_USAGE_DETAILS_DATE_FIELD`：从 `properties` 中取日期字段
  - `AZURE_USAGE_DETAILS_AMOUNT_FIELD`：从 `properties` 中取金额/用量字段

如果配置字段和接口返回不一致，系统会直接报错并输出“可用字段列表”，便于你按真实返回值调整。

### 2) 权限要求

给应用（Service Principal）分配查询 scope 的成本读取权限（如 Cost Management Reader 或订阅 Reader + 计费可见性策略）。

### 3) 同步数据

启动系统后，点击侧边栏“同步用量数据”。
如果 Azure 配置或权限不正确，界面会显示具体错误原因。

## 代码结构

```text
app.py
subscription_monitor/
  config.py
  database.py
  models.py
  crud.py
  services/
    azure_consumption.py
    usage_sync.py
    bootstrap.py
  ui/
    customer_page.py
    dashboard_page.py
scripts/
  init_demo_data.py
```

## 代码规范检查

```bash
ruff check .
```
