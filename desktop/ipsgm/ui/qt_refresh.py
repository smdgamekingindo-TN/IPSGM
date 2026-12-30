"""Coalesce committed desktop changes on the Qt GUI thread."""
import logging

from PySide6.QtCore import QSignalBlocker, QTimer
from shiboken6 import isValid

from ipsgm.database.connection import data_revision
from ipsgm.services.college_service import CollegeService


def refresh_colleges(window, colleges):
    """Preserve the selected college by ID, including after a rename."""
    previous = window.college_ids
    options = {"All Colleges": None} if "All Colleges" in previous else {}
    options.update({f'{row["college_code"]} · {row["name"]}': int(row["id"])
                    for row in colleges})
    if hasattr(window, "colleges"):
        window.colleges = colleges
    if hasattr(window, "college_rows"):
        window.college_rows = colleges
    if list(previous.items()) == list(options.items()):
        return
    window.college_ids = options
    for name in ("college", "college_filter"):
        combo = getattr(window, name, None)
        if combo is None:
            continue
        selected = previous.get(combo.currentText())
        labels = list(options)
        if name == "college_filter":
            labels.insert(0, "All Colleges")
        index = next((i for i, label in enumerate(labels) if options.get(label) == selected),
                     0 if labels and labels[0] == "All Colleges" else -1)
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItems(labels)
            combo.setCurrentIndex(index)


class DataRefresh(QTimer):
    """Refresh active windows incrementally instead of blocking the UI in one sweep."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.revision = data_revision()
        self._pending = []
        self._scheduled_revision = self.revision
        self._refreshing = False
        self.timeout.connect(self.flush)
        self.setSingleShot(False)
        self.start(400)

    def flush(self):
        revision = data_revision()
        if revision is self.revision and not self._pending:
            return
        if self.app.activeModalWidget() or self.app.activePopupWidget():
            return
        if not self._pending:
            # Only refresh visible windows. Hidden workspaces are refreshed when
            # reopened by their existing workspace-opening handlers.
            self._pending = [
                window for window in self.app.topLevelWidgets()
                if isValid(window) and window.isVisible()
                and not window.property("retired")
                and hasattr(window, "refresh_data")
            ]
            self._scheduled_revision = revision
            if not self._pending:
                self.revision = revision
                return
        if self._refreshing:
            return
        window = self._pending.pop(0)
        if not isValid(window) or not window.isVisible():
            return
        self._refreshing = True
        try:
            if hasattr(window, "college_ids"):
                colleges = CollegeService().list_colleges()
                refresh_colleges(window, colleges)
            window.refresh_data()
        except Exception:
            logging.exception("Could not refresh %s", type(window).__name__)
        finally:
            self._refreshing = False
        if not self._pending:
            self.revision = self._scheduled_revision

def install_refresh(app):
    if not hasattr(app, "data_refresh"):
        app.data_refresh = DataRefresh(app)
