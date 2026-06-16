from __future__ import annotations

import threading
import time
from datetime import date, datetime

from subscription_monitor.config import SETTINGS
from subscription_monitor.database import session_scope
from subscription_monitor.services.usage_sync import format_sync_result_message, sync_usage_for_window

_scheduler_lock = threading.Lock()
_scheduler_thread: threading.Thread | None = None
_status_lock = threading.Lock()
_status = {
    "last_success_at": "",
    "last_message": "未开始",
}


def _default_sync_window(today: date) -> tuple[date, date]:
    return today.replace(day=1), today


def _run_sync_loop() -> None:
    while True:
        today = date.today()
        start_date, end_date = _default_sync_window(today)
        try:
            with session_scope() as session:
                sync_result = sync_usage_for_window(
                    session,
                    start_date,
                    end_date,
                    trigger_source="auto",
                )
        except Exception as exc:
            with _status_lock:
                _status["last_message"] = f"失败：{exc}"
        else:
            with _status_lock:
                _status["last_success_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _status["last_message"] = f"成功，{format_sync_result_message(sync_result)}"

        time.sleep(SETTINGS.auto_sync_interval_hours * 3600)


def ensure_scheduler_started() -> None:
    global _scheduler_thread

    with _scheduler_lock:
        if _scheduler_thread and _scheduler_thread.is_alive():
            return

        _scheduler_thread = threading.Thread(
            target=_run_sync_loop,
            name="usage-sync-scheduler",
            daemon=True,
        )
        _scheduler_thread.start()


def get_scheduler_status() -> dict[str, str]:
    with _status_lock:
        return dict(_status)
