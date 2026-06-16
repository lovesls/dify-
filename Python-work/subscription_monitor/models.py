from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class AzureCredential(Base):
    __tablename__ = "azure_credentials"
    __table_args__ = {"comment": "Azure 凭据配置表"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        comment="主键ID",
    )
    config_name: Mapped[str] = mapped_column(String(120), comment="配置名称")
    tenant_id: Mapped[str] = mapped_column(String(120), comment="租户ID")
    client_id: Mapped[str] = mapped_column(String(120), comment="应用程序ID")
    client_secret: Mapped[str] = mapped_column(String(255), comment="机密值")
    default_usage_quota: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        comment="该配置下新订阅默认总成本",
    )
    threshold_1_pct: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="预警阈值1（百分比）",
    )
    threshold_2_pct: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="预警阈值2（百分比）",
    )
    threshold_3_pct: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="预警阈值3（百分比）",
    )
    threshold_4_pct: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="预警阈值4（百分比）",
    )
    secret_id: Mapped[str] = mapped_column(
        String(120),
        default="",
        server_default="",
        comment="机密ID",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        comment="是否启用",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="创建时间",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = {"comment": "按凭据发现的订阅配置表"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        comment="主键ID",
    )
    azure_credential_id: Mapped[int] = mapped_column(Integer, comment="Azure配置ID")
    customer_name: Mapped[str] = mapped_column(String(160), comment="订阅展示名称")
    subscription_id: Mapped[str] = mapped_column(String(120), comment="Azure 订阅ID")
    usage_quota: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        comment="合同约定用量配额",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="创建时间",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        comment="更新时间",
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"
    __table_args__ = {"comment": "订阅每日用量记录表"}

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        comment="主键ID",
    )
    customer_id: Mapped[int] = mapped_column(Integer, comment="客户ID（逻辑外键）")
    usage_date: Mapped[date] = mapped_column(Date, comment="用量日期")
    subscription_guid: Mapped[str] = mapped_column(
        String(120),
        default="",
        server_default="",
        comment="Azure 订阅GUID",
    )
    subscription_name: Mapped[str] = mapped_column(
        String(160),
        default="",
        server_default="",
        comment="Azure 订阅名称",
    )
    charge_type: Mapped[str] = mapped_column(
        String(60),
        default="",
        server_default="",
        comment="计费类型",
    )
    consumed_service: Mapped[str] = mapped_column(
        String(120),
        default="",
        server_default="",
        comment="消费服务名称",
    )
    billing_currency_code: Mapped[str] = mapped_column(
        String(20),
        default="",
        server_default="",
        comment="账单币种",
    )
    customer_header: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="Azure返回客户抬头",
    )
    billing_account_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="账单账户名称",
    )
    invoice_section_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="发票分区名称",
    )
    instance_name: Mapped[str] = mapped_column(
        String(255),
        default="",
        server_default="",
        comment="实例名称",
    )
    resource_group: Mapped[str] = mapped_column(
        String(160),
        default="",
        server_default="",
        comment="资源组",
    )
    resource_location: Mapped[str] = mapped_column(
        String(80),
        default="",
        server_default="",
        comment="资源地域",
    )
    meter_category: Mapped[str] = mapped_column(
        String(160),
        default="",
        server_default="",
        comment="计量类别",
    )
    meter_subcategory: Mapped[str] = mapped_column(
        String(160),
        default="",
        server_default="",
        comment="计量子类",
    )
    meter_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="计量名称",
    )
    product_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="产品名称",
    )
    publisher_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="发布商名称",
    )
    partner_name: Mapped[str] = mapped_column(
        String(200),
        default="",
        server_default="",
        comment="合作伙伴名称",
    )
    quantity: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        comment="数量",
    )
    unit_of_measure: Mapped[str] = mapped_column(
        String(80),
        default="",
        server_default="",
        comment="单位",
    )
    unit_price: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        comment="单价",
    )
    cost_amount: Mapped[float] = mapped_column(
        Float,
        default=0.0,
        server_default="0",
        comment="账单金额",
    )
    data_source: Mapped[str] = mapped_column(
        String(40),
        default="mock",
        server_default="mock",
        comment="数据来源（mock/azure）",
    )
    pulled_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="拉取时间",
    )


class UsageAlertRecord(Base):
    __tablename__ = "usage_alert_records"
    __table_args__ = (
        UniqueConstraint(
            "customer_id",
            "period_key",
            "threshold_pct",
            name="uq_usage_alert_records_customer_period_threshold",
        ),
        {"comment": "订阅用量预警发送记录表"},
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
        comment="主键ID",
    )
    customer_id: Mapped[int] = mapped_column(Integer, comment="客户ID（逻辑外键）")
    period_key: Mapped[str] = mapped_column(String(20), comment="账期标识，例如 2026-06")
    threshold_pct: Mapped[int] = mapped_column(Integer, comment="已发送阈值（百分比）")
    trigger_source: Mapped[str] = mapped_column(String(20), comment="触发来源（auto/manual）")
    sent_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        comment="发送时间",
    )
