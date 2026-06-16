from __future__ import annotations

from subscription_monitor.database import init_db, session_scope
from subscription_monitor.services.bootstrap import ensure_demo_data


def main() -> None:
    init_db()
    with session_scope() as session:
        initialized = ensure_demo_data(session)
    if initialized:
        print("Demo data initialized.")
    else:
        print("Data already exists, skipped.")


if __name__ == "__main__":
    main()

