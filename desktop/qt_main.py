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
    window = IPSGMQtApplication()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
