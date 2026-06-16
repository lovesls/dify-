from __future__ import annotations

import streamlit as st

from subscription_monitor.database import init_db, session_scope
from subscription_monitor.services.bootstrap import ensure_demo_data
from subscription_monitor.services.sync_scheduler import ensure_scheduler_started
from subscription_monitor.ui.customer_page import render_customer_page
from subscription_monitor.ui.dashboard_page import render_dashboard_page


def _apply_global_styles() -> None:
    st.markdown(
        """
        <style>
        .vega-embed details {
            display: none !important;
        }
        [data-testid="stSidebar"] button[kind] {
            min-height: 3.25rem;
            border-radius: 0.9rem;
            font-size: 1.1rem;
            font-weight: 600;
            justify-content: flex-start;
            padding-left: 1rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_sidebar_navigation() -> str:
    if "current_page" not in st.session_state:
        st.session_state.current_page = "用量看板"

    st.sidebar.markdown("### 导航")
    pages = ["用量看板", "配置管理"]
    for page_name in pages:
        is_active = st.session_state.current_page == page_name
        if st.sidebar.button(
            page_name,
            key=f"sidebar_nav_{page_name}",
            use_container_width=True,
            type="primary" if is_active else "secondary",
        ):
            st.session_state.current_page = page_name
            st.rerun()

    return str(st.session_state.current_page)


def main() -> None:
    st.set_page_config(page_title="客户订阅用量监控看板", layout="wide")
    _apply_global_styles()
    init_db()

    with session_scope() as session:
        initialized = ensure_demo_data(session)

    ensure_scheduler_started()

    if initialized:
        st.toast("已自动初始化演示数据，可直接查看看板。")

    st.title("客户订阅用量监控看板")

    page = _render_sidebar_navigation()

    with session_scope() as session:
        if page == "配置管理":
            render_customer_page(session)
        else:
            render_dashboard_page(session=session)


if __name__ == "__main__":
    main()
