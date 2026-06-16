from __future__ import annotations

from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy.orm import Session

from subscription_monitor.config import SETTINGS
from subscription_monitor.crud import list_active_azure_credentials, query_usage_dataframe, query_usage_detail_dataframe
from subscription_monitor.services.sync_scheduler import get_scheduler_status
from subscription_monitor.services.usage_sync import format_sync_result_message, sync_usage_for_window

PERIOD_OPTIONS = [
    "本月",
    "过去7天",
    "过去30天",
    "本季度",
    "本年度",
    "上个月",
    "过去3个月",
    "过去6个月",
    "过去12个月",
    "自定义日期范围",
]


def _month_start(day: date) -> date:
    return day.replace(day=1)


def _quarter_start(day: date) -> date:
    month = ((day.month - 1) // 3) * 3 + 1
    return date(day.year, month, 1)


def _shift_month_start(month_start: date, delta: int) -> date:
    total_month = month_start.year * 12 + month_start.month - 1 + delta
    year = total_month // 12
    month = total_month % 12 + 1
    return date(year, month, 1)


def _resolve_custom_date_range(
    value: object,
    fallback_start: date,
    fallback_end: date,
) -> tuple[date, date]:
    if isinstance(value, tuple) and len(value) == 2:
        start_date = value[0] or fallback_start
        end_date = value[1] or fallback_end
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        return start_date, end_date
    if isinstance(value, date):
        return value, value
    return fallback_start, fallback_end


def _resolve_period_range(period_label: str, custom_value: object) -> tuple[date, date]:
    today = date.today()
    current_month_start = _month_start(today)
    if period_label == "本月":
        return current_month_start, today
    if period_label == "过去7天":
        return today - timedelta(days=6), today
    if period_label == "过去30天":
        return today - timedelta(days=29), today
    if period_label == "本季度":
        return _quarter_start(today), today
    if period_label == "本年度":
        return date(today.year, 1, 1), today
    if period_label == "上个月":
        last_month_end = current_month_start - timedelta(days=1)
        return _month_start(last_month_end), last_month_end
    if period_label == "过去3个月":
        return _shift_month_start(current_month_start, -2), today
    if period_label == "过去6个月":
        return _shift_month_start(current_month_start, -5), today
    if period_label == "过去12个月":
        return _shift_month_start(current_month_start, -11), today
    return _resolve_custom_date_range(custom_value, current_month_start, today)


def _resolve_currency_label(detail_df: pd.DataFrame) -> str:
    if detail_df.empty or "币种" not in detail_df.columns:
        return ""
    currencies = sorted(
        {
            str(value).strip()
            for value in detail_df["币种"].tolist()
            if str(value).strip()
        }
    )
    if not currencies:
        return ""
    if len(currencies) == 1:
        return currencies[0]
    return "多币种未换算"


def _build_subscription_summary_df(usage_df: pd.DataFrame) -> pd.DataFrame:
    if usage_df.empty:
        return pd.DataFrame()

    return (
        usage_df[
            [
                "credential_name",
                "subscription_name",
                "subscription_id",
            ]
        ]
        .drop_duplicates()
        .sort_values(["subscription_name", "subscription_id"], ascending=[True, True])
        .reset_index(drop=True)
    )


def _format_subscription_option(summary_df: pd.DataFrame, subscription_id: str) -> str:
    matched = summary_df[summary_df["subscription_id"] == subscription_id]
    if matched.empty:
        return subscription_id

    row = matched.iloc[0]
    display_name = str(row["subscription_name"]).strip()
    if not display_name:
        display_name = subscription_id
    return display_name


def _resolve_subscription_quota(
    selected_usage_df: pd.DataFrame,
    default_quota_amount: float = 0.0,
) -> float:
    if selected_usage_df.empty or "usage_quota" not in selected_usage_df.columns:
        return round(float(default_quota_amount), 2) if default_quota_amount > 0 else 0.0

    quota_series = selected_usage_df["usage_quota"].dropna()
    if quota_series.empty:
        return round(float(default_quota_amount), 2) if default_quota_amount > 0 else 0.0

    quota_amount = round(float(quota_series.iloc[0]), 2)
    if quota_amount > 0:
        return quota_amount
    return round(float(default_quota_amount), 2) if default_quota_amount > 0 else 0.0


def _render_total_amount_metric(total_amount: float, quota_amount: float, currency_label: str) -> None:
    metric_label = "总金额"
    if currency_label:
        metric_label = f"总金额（{currency_label}）"

    percentage_text = "未设置总金额"
    quota_caption = "配置总金额：未设置"
    if quota_amount > 0:
        usage_pct = round((total_amount / quota_amount) * 100, 2)
        percentage_text = f"{usage_pct:.2f}%"
        quota_caption = f"配置总金额：{quota_amount:,.2f}"

    st.markdown(
        f"""
        <div style="padding-top: 0.1rem;">
            <div style="font-size: 0.95rem; font-weight: 600; color: #4b5563; margin-bottom: 0.55rem;">
                {metric_label}
            </div>
            <div style="display: flex; align-items: baseline; gap: 0.8rem; flex-wrap: wrap;">
                <div style="font-size: 3rem; line-height: 1; font-weight: 700; color: #111827;">
                    {total_amount:,.2f}
                </div>
                <div style="
                    font-size: 1.05rem;
                    font-weight: 700;
                    color: #166534;
                    background: #dcfce7;
                    border: 1px solid #bbf7d0;
                    border-radius: 999px;
                    padding: 0.28rem 0.72rem;
                    line-height: 1.2;
                ">
                    {percentage_text}
                </div>
            </div>
            <div style="font-size: 0.85rem; color: #6b7280; margin-top: 0.5rem;">
                {quota_caption}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _build_amount_chart(
    start_date: date,
    end_date: date,
    usage_df: pd.DataFrame,
) -> alt.Chart:
    date_range = pd.DataFrame({"usage_date": pd.date_range(start=start_date, end=end_date, freq="D")})
    date_range["usage_date"] = date_range["usage_date"].dt.date

    daily_amount_df = (
        usage_df.groupby("usage_date", as_index=False)["daily_cost"]
        .sum()
        .rename(columns={"daily_cost": "daily_amount"})
    )
    chart_df = date_range.merge(daily_amount_df, on="usage_date", how="left")
    chart_df["daily_amount"] = chart_df["daily_amount"].fillna(0.0).round(2)
    chart_df["cumulative_amount"] = chart_df["daily_amount"].cumsum().round(2)
    chart_df["usage_date"] = pd.to_datetime(chart_df["usage_date"])

    base = alt.Chart(chart_df).encode(
        x=alt.X("usage_date:T", title="日期"),
        tooltip=[
            alt.Tooltip("usage_date:T", title="日期"),
            alt.Tooltip("daily_amount:Q", title="当日金额", format=".2f"),
            alt.Tooltip("cumulative_amount:Q", title="累计金额", format=".2f"),
        ],
    )
    area = base.mark_area(color="#A7E0B3", opacity=0.28).encode(
        y=alt.Y(
            "cumulative_amount:Q",
            title="累计金额",
            axis=alt.Axis(titleAngle=270, titlePadding=28),
        ),
    )
    line = base.mark_line(color="#2E9D53", strokeWidth=3).encode(y="cumulative_amount:Q")
    points = base.mark_point(
        color="#2E9D53",
        filled=True,
        size=70,
        stroke="white",
        strokeWidth=1.5,
    ).encode(y="cumulative_amount:Q")
    return (area + line + points).properties(height=360)


def render_dashboard_page(session: Session) -> None:
    st.subheader("用量看板")
    sync_feedback = st.session_state.pop("dashboard_sync_feedback", None)
    if sync_feedback:
        st.success(str(sync_feedback.get("summary", "")))
        for alert_message in sync_feedback.get("messages", []):
            st.info(str(alert_message))

    credentials = list_active_azure_credentials(session)
    if not credentials:
        st.info("暂无启用的客户抬头，请先到配置管理中新增并启用。")
        return

    credential_options = [
        (str(credential.id), str(credential.config_name))
        for credential in credentials
    ]
    valid_credential_keys = [value for value, _ in credential_options]
    selected_credential_key = st.session_state.get("dashboard_credential_selector")
    if selected_credential_key not in valid_credential_keys:
        st.session_state.dashboard_credential_selector = valid_credential_keys[0]

    today = date.today()
    default_range = (_month_start(today), today)
    period_label = st.session_state.get("dashboard_period_preset", PERIOD_OPTIONS[0])
    custom_value: object = st.session_state.get("dashboard_custom_date_range", default_range)
    start_date, end_date = _resolve_period_range(period_label, custom_value)
    top_col1, top_col2 = st.columns([3.2, 1.0])

    with top_col1:
        selected_credential_key = st.selectbox(
            "选择客户抬头",
            options=valid_credential_keys,
            format_func=lambda key: next(label for value, label in credential_options if value == key),
            key="dashboard_credential_selector",
        )

    selected_credential_id = int(selected_credential_key)
    selected_credential = next(
        credential for credential in credentials if int(credential.id) == selected_credential_id
    )

    with top_col2:
        st.markdown(" ")
        if st.button("同步", type="primary", width="stretch"):
            with st.spinner("正在同步 Azure 明细数据，请稍候..."):
                try:
                    sync_result = sync_usage_for_window(
                        session,
                        start_date,
                        end_date,
                        credential_id=selected_credential_id,
                        trigger_source="manual",
                    )
                except Exception as exc:
                    st.error(f"同步失败：{exc}")
                else:
                    session.commit()
                    st.session_state.dashboard_sync_feedback = {
                        "summary": f"同步完成，{format_sync_result_message(sync_result)}",
                        "messages": list(sync_result.alert_messages),
                    }
                    st.rerun()

    metric_col, period_col, custom_col, subscription_col = st.columns([1.1, 0.95, 1.35, 2.6])

    with period_col:
        period_label = st.selectbox(
            "查询范围",
            PERIOD_OPTIONS,
            index=0,
            key="dashboard_period_preset",
        )

    custom_value = default_range
    if period_label == "自定义日期范围":
        with custom_col:
            custom_value = st.date_input(
                "自定义日期范围",
                value=default_range,
                key="dashboard_custom_date_range",
            )

    start_date, end_date = _resolve_period_range(period_label, custom_value)
    customer_header_label = next(
        label for value, label in credential_options if value == selected_credential_key
    )

    scheduler_status = get_scheduler_status()
    status_text = (
        f"当前区间：{start_date.isoformat()} 至 {end_date.isoformat()}。"
        f" 自动同步每 {SETTINGS.auto_sync_interval_hours} 小时一次；"
        f" 最近成功时间：{scheduler_status['last_success_at'] or '暂无'}；"
        f" 最近状态：{scheduler_status['last_message']}"
    )

    usage_df = query_usage_dataframe(
        session=session,
        start_date=start_date,
        end_date=end_date,
        credential_id=selected_credential_id,
    )
    detail_df = query_usage_detail_dataframe(
        session=session,
        start_date=start_date,
        end_date=end_date,
        credential_id=selected_credential_id,
    )

    if usage_df.empty or detail_df.empty:
        st.info("当前条件下暂无已同步明细。选择客户抬头后点击“同步”即可拉取对应数据。")
        return

    subscription_summary_df = _build_subscription_summary_df(usage_df)
    subscription_options = subscription_summary_df["subscription_id"].tolist()
    selected_subscription_id = st.session_state.get("dashboard_subscription_selector")
    if selected_subscription_id not in subscription_options:
        selected_subscription_id = subscription_options[0]
        st.session_state.dashboard_subscription_selector = selected_subscription_id

    with subscription_col:
        selected_subscription_id = st.selectbox(
            "订阅名称",
            options=subscription_options,
            format_func=lambda subscription_id: _format_subscription_option(
                subscription_summary_df,
                subscription_id,
            ),
            key="dashboard_subscription_selector",
        )

    selected_subscription_summary = subscription_summary_df[
        subscription_summary_df["subscription_id"] == selected_subscription_id
    ].iloc[0]
    selected_subscription_name = (
        str(selected_subscription_summary["subscription_name"]).strip() or selected_subscription_id
    )
    selected_usage_df = usage_df[
        usage_df["subscription_id"] == selected_subscription_id
    ].copy()
    selected_detail_df = detail_df[
        detail_df["订阅编号"] == selected_subscription_id
    ].copy()

    total_amount = round(float(selected_usage_df["daily_cost"].sum()), 2)
    quota_amount = _resolve_subscription_quota(
        selected_usage_df,
        default_quota_amount=float(selected_credential.default_usage_quota),
    )
    currency_label = _resolve_currency_label(selected_detail_df)
    with metric_col:
        _render_total_amount_metric(total_amount, quota_amount, currency_label)

    st.markdown(f"### 累计成本趋势（{selected_subscription_name}）")
    st.altair_chart(
        _build_amount_chart(start_date, end_date, selected_usage_df),
        width="stretch",
    )

    detail_title_col, detail_status_col = st.columns([1.2, 4.8])
    with detail_title_col:
        st.markdown("### 云平台用量明细")
    with detail_status_col:
        st.caption(status_text)

    filter_col1, filter_col2, filter_col3 = st.columns([1.45, 1.35, 2.45])
    with filter_col1:
        credential_filter = st.text_input(
            "筛选客户抬头",
            key="dashboard_detail_filter_credential_name",
            placeholder="输入客户抬头",
        ).strip()
    with filter_col2:
        customer_filter = st.text_input(
            "筛选订阅名称",
            key="dashboard_detail_filter_subscription_name",
            placeholder="输入订阅名称",
        ).strip()
    with filter_col3:
        subscription_filter = st.text_input(
            "筛选订阅编号",
            key="dashboard_detail_filter_subscription_id",
            placeholder="输入订阅编号",
        ).strip()

    filtered_summary_df = subscription_summary_df.copy()
    if credential_filter:
        filtered_summary_df = filtered_summary_df[
            filtered_summary_df["credential_name"].astype(str).str.contains(
                credential_filter,
                case=False,
                na=False,
            )
        ]
    if customer_filter:
        filtered_summary_df = filtered_summary_df[
            filtered_summary_df["subscription_name"].astype(str).str.contains(
                customer_filter,
                case=False,
                na=False,
            )
        ]
    if subscription_filter:
        filtered_summary_df = filtered_summary_df[
            filtered_summary_df["subscription_id"].astype(str).str.contains(
                subscription_filter,
                case=False,
                na=False,
            )
        ]

    detail_subscription_id = st.session_state.get(
        "dashboard_detail_subscription_id",
        selected_subscription_id,
    )
    if detail_subscription_id not in subscription_options:
        detail_subscription_id = selected_subscription_id
        st.session_state.dashboard_detail_subscription_id = detail_subscription_id

    header_col1, header_col2, header_col3, header_col4 = st.columns([1.45, 1.35, 2.45, 0.75])
    with header_col1:
        st.markdown("**客户抬头**")
    with header_col2:
        st.markdown("**订阅名称**")
    with header_col3:
        st.markdown("**订阅编号**")
    with header_col4:
        st.markdown("**操作**")

    if filtered_summary_df.empty:
        st.info("当前筛选条件下没有匹配的订阅。")
    else:
        for row in filtered_summary_df.itertuples(index=False):
            row_col1, row_col2, row_col3, row_col4 = st.columns([1.45, 1.35, 2.45, 0.75])
            with row_col1:
                st.write(str(row.credential_name))
            with row_col2:
                st.write(str(row.subscription_name))
            with row_col3:
                st.write(str(row.subscription_id))
            with row_col4:
                if st.button("详情", key=f"detail_{row.subscription_id}", width="stretch"):
                    st.session_state.dashboard_detail_subscription_id = str(row.subscription_id)
                    detail_subscription_id = str(row.subscription_id)

    detail_subscription_df = detail_df[
        detail_df["订阅编号"] == detail_subscription_id
    ].copy()
    detail_subscription_name = _format_subscription_option(
        subscription_summary_df,
        detail_subscription_id,
    )
    st.markdown(f"### 订阅详情（{detail_subscription_name}）")
    st.dataframe(detail_subscription_df, width="stretch", hide_index=True)
