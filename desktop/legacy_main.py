"""Legacy CustomTkinter launcher retained for rollback during transition."""
from ipsgm.core.logging_config import configure_logging
from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.ui.app import IPSGMApplication


def main() -> None:
    configure_logging()
    with get_connection() as connection:
        run_migrations(connection)
    IPSGMApplication().mainloop()


if __name__ == "__main__":
    main()
