"""Launch the production PySide6 desktop application."""
from __future__ import annotations

import sys

from ipsgm.core.logging_config import configure_logging
from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.ui.qt_app import IPSGMQtApplication, create_application


def main() -> int:
    configure_logging()
    with get_connection() as connection:
        run_migrations(connection)

    app = create_application()
    if "--qml" in sys.argv:
        from ipsgm.ui.quick_dashboard import QuickDashboard
        window = QuickDashboard()
    else:
        window = IPSGMQtApplication()
    window.show()
    if "--smoke-test" in sys.argv:
        # Exercise the frozen Qt platform plugin, dashboard worker, and database.
        from PySide6.QtCore import QTimer

        def check_dashboard():
            if window._load_worker is not None:
                QTimer.singleShot(50, check_dashboard)
                return
            if not window.isVisible() or not window.dashboard_ready():
                app.exit(1)
                return
            print("IPSGM dashboard ready", app.platformName(), flush=True)
            app.quit()

        QTimer.singleShot(100, check_dashboard)
        QTimer.singleShot(20000, lambda: app.exit(1))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
