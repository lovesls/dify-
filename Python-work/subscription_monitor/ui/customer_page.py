from __future__ import annotations

import pandas as pd
import streamlit as st
from sqlalchemy.orm import Session

from subscription_monitor.crud import (
    MAX_THRESHOLD_COUNT,
    create_azure_credential,
    delete_azure_credential,
    format_thresholds,
    get_credential_thresholds,
    list_azure_credentials,
    normalize_thresholds,
    update_azure_credential,
)


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}{'*' * (len(value) - 8)}{value[-4:]}"


def _threshold_state_key(key: str) -> str:
    return f"{key}_values"


def _clear_threshold_input_state(key: str) -> None:
    for state_key in list(st.session_state.keys()):
        if state_key.startswith(f"{key}_input_"):
            del st.session_state[state_key]


def _reset_threshold_state(key: str) -> None:
    state_key = _threshold_state_key(key)
    if state_key in st.session_state:
        del st.session_state[state_key]
    _clear_threshold_input_state(key)


def _get_next_threshold_value(thresholds: list[int]) -> int:
    if not thresholds:
        return 10
    return min(int(thresholds[-1]) + 1, 100)


def _threshold_editor(label: str, thresholds: list[int], key: str) -> list[int]:
    st.markdown(label)
    state_key = _threshold_state_key(key)
    if state_key not in st.session_state:
        st.session_state[state_key] = [int(value) for value in thresholds]

    current_values = list(st.session_state[state_key])
    updated_values: list[int] = []
    delete_index: int | None = None

    if not current_values:
        st.caption("当前未配置预警阈值。")

    for index, current_value in enumerate(current_values, start=1):
        value_col, action_col = st.columns([5, 1])
        with value_col:
            value = st.number_input(
                f"百分比阈值 {index}",
                min_value=1,
                max_value=100,
                step=1,
                value=int(current_value),
                key=f"{key}_input_{index - 1}",
            )
            updated_values.append(int(value))
        with action_col:
            st.write("")
            if st.button("删除", key=f"{key}_delete_{index - 1}", use_container_width=True):
                delete_index = index - 1

    if delete_index is not None:
        st.session_state[state_key] = [
            value for row_index, value in enumerate(updated_values) if row_index != delete_index
        ]
        _clear_threshold_input_state(key)
        st.rerun()

    st.session_state[state_key] = updated_values
    reached_count_limit = len(updated_values) >= MAX_THRESHOLD_COUNT
    reached_value_limit = bool(updated_values) and updated_values[-1] >= 100
    add_disabled = reached_count_limit or reached_value_limit

    if st.button("＋ 添加阈值", key=f"{key}_add", disabled=add_disabled):
        st.session_state[state_key] = updated_values + [_get_next_threshold_value(updated_values)]
        _clear_threshold_input_state(key)
        st.rerun()

    if reached_count_limit:
        st.caption(f"最多 {MAX_THRESHOLD_COUNT} 个阈值，已达到上限。")
    elif reached_value_limit:
        st.caption("最后一个阈值已达到 100%，如需继续调整请先修改或删除现有值。")
    else:
        st.caption(f"最多 {MAX_THRESHOLD_COUNT} 个阈值，当前已配置 {len(updated_values)} 个。")

    return updated_values


def _credential_df(session: Session) -> pd.DataFrame:
    credentials = list_azure_credentials(session)
    return pd.DataFrame(
        [
            {
                "ID": credential.id,
                "客户抬头": credential.config_name,
                "租户ID": credential.tenant_id,
                "应用程序ID": credential.client_id,
                "默认总成本": float(credential.default_usage_quota),
                "预警阈值": format_thresholds(get_credential_thresholds(credential)),
                "机密ID": credential.secret_id,
                "机密值": _mask_secret(credential.client_secret),
                "已启用": bool(credential.is_active),
            }
            for credential in credentials
        ]
    )


def _reset_create_state() -> None:
    for key in (
        "create_config_name",
        "create_tenant_id",
        "create_client_id",
        "create_secret_id",
        "create_client_secret",
        "create_default_usage_quota",
        "create_is_active",
    ):
        if key in st.session_state:
            del st.session_state[key]
    _reset_threshold_state("create_threshold_editor")


def _validate_required_fields(
    config_name: str,
    tenant_id: str,
    client_id: str,
    client_secret: str,
) -> None:
    if not config_name.strip():
        raise ValueError("客户抬头不能为空。")
    if not tenant_id.strip() or not client_id.strip() or not client_secret.strip():
        raise ValueError("租户 ID、应用程序 ID、机密值不能为空。")


def _set_customer_page_feedback(message: str) -> None:
    st.session_state.customer_page_feedback = message


def render_customer_page(session: Session) -> None:
    st.subheader("云配置与配额")
    st.caption("同步时会按云配置自动发现订阅，并覆盖订阅表与用量表。")

    feedback = st.session_state.pop("customer_page_feedback", None)
    if feedback:
        st.success(str(feedback))
        st.toast(str(feedback), icon="✅")

    with st.expander("新增云配置", expanded=True):
        config_name = st.text_input("客户抬头", key="create_config_name")
        tenant_id = st.text_input("租户 ID", key="create_tenant_id")
        client_id = st.text_input("应用程序 ID", key="create_client_id")
        secret_id = st.text_input("机密 ID", key="create_secret_id")
        client_secret = st.text_input("机密值", key="create_client_secret", type="password")
        default_usage_quota = st.number_input(
            "总成本",
            min_value=0.0,
            step=100.0,
            key="create_default_usage_quota",
        )
        is_active = st.checkbox("启用", value=True, key="create_is_active")
        create_threshold_editor = _threshold_editor(
            "#### 预警阈值配置",
            thresholds=[],
            key="create_threshold_editor",
        )

        if st.button("创建配置", type="primary", key="create_azure_credential_button"):
            with st.spinner("正在创建配置..."):
                try:
                    _validate_required_fields(
                        config_name=config_name,
                        tenant_id=tenant_id,
                        client_id=client_id,
                        client_secret=client_secret,
                    )
                    threshold_values = normalize_thresholds(create_threshold_editor)
                    create_azure_credential(
                        session=session,
                        config_name=config_name,
                        tenant_id=tenant_id,
                        client_id=client_id,
                        client_secret=client_secret,
                        default_usage_quota=default_usage_quota,
                        threshold_values=threshold_values,
                        secret_id=secret_id,
                        is_active=is_active,
                    )
                except Exception as exc:
                    st.error(str(exc))
                else:
                    session.commit()
                    _reset_create_state()
                    _set_customer_page_feedback("云配置创建成功。")
                    st.rerun()

    credentials = list_azure_credentials(session)
    credentials_df = _credential_df(session)
    if credentials_df.empty:
        st.info("暂无云配置，请先新增。")
        return

    st.markdown("### 客户抬头列表")
    st.dataframe(credentials_df, width="stretch", hide_index=True)

    credential_options = {
        f"{credential.config_name} (ID: {credential.id})": credential.id for credential in credentials
    }
    selected_label = st.selectbox("选择客户抬头进行编辑或删除", list(credential_options.keys()))
    selected_id = credential_options[selected_label]
    selected_credential = next(
        credential for credential in credentials if int(credential.id) == int(selected_id)
    )

    col1, col2 = st.columns([2.2, 1.0])
    with col1:
        st.markdown("### 编辑当前云配置")
        edit_name = st.text_input(
            "客户抬头（编辑）",
            value=selected_credential.config_name,
            key=f"edit_name_{selected_id}",
        )
        edit_tenant = st.text_input(
            "租户 ID（编辑）",
            value=selected_credential.tenant_id,
            key=f"edit_tenant_{selected_id}",
        )
        edit_client = st.text_input(
            "应用程序 ID（编辑）",
            value=selected_credential.client_id,
            key=f"edit_client_{selected_id}",
        )
        edit_secret_id = st.text_input(
            "机密 ID（编辑）",
            value=selected_credential.secret_id,
            key=f"edit_secret_id_{selected_id}",
        )
        edit_secret = st.text_input(
            "机密值（编辑）",
            value=selected_credential.client_secret,
            type="password",
            key=f"edit_secret_{selected_id}",
        )
        edit_default_usage_quota = st.number_input(
            "总成本（编辑）",
            min_value=0.0,
            step=100.0,
            value=float(selected_credential.default_usage_quota),
            key=f"edit_default_usage_quota_{selected_id}",
        )
        edit_active = st.checkbox(
            "启用（编辑）",
            value=bool(selected_credential.is_active),
            key=f"edit_active_{selected_id}",
        )
        edit_threshold_editor = _threshold_editor(
            "#### 预警阈值配置（编辑）",
            thresholds=get_credential_thresholds(selected_credential),
            key=f"edit_threshold_editor_{selected_id}",
        )

        if st.button("保存配置", type="primary", key=f"save_credential_{selected_id}"):
            with st.spinner("正在保存配置..."):
                try:
                    _validate_required_fields(
                        config_name=edit_name,
                        tenant_id=edit_tenant,
                        client_id=edit_client,
                        client_secret=edit_secret,
                    )
                    threshold_values = normalize_thresholds(edit_threshold_editor)
                    update_azure_credential(
                        session=session,
                        credential_id=selected_id,
                        config_name=edit_name,
                        tenant_id=edit_tenant,
                        client_id=edit_client,
                        client_secret=edit_secret,
                        default_usage_quota=edit_default_usage_quota,
                        threshold_values=threshold_values,
                        secret_id=edit_secret_id,
                        is_active=edit_active,
                    )
                except Exception as exc:
                    st.error(str(exc))
                else:
                    session.commit()
                    _set_customer_page_feedback("云配置已更新。")
                    st.rerun()

    with col2:
        st.markdown("### 删除当前云配置")
        st.warning("删除配置会同时删除该配置发现出来的订阅、用量记录和预警发送记录。")
        if st.button("删除当前云配置", type="secondary", key=f"delete_credential_{selected_id}"):
            with st.spinner("正在删除配置..."):
                try:
                    delete_azure_credential(session, selected_id)
                except Exception as exc:
                    st.error(str(exc))
                else:
                    session.commit()
                    _set_customer_page_feedback("云配置已删除。")
                    st.rerun()
