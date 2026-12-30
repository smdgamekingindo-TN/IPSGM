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
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.revision = data_revision()
        self.timeout.connect(self.flush)
        self.setSingleShot(True)
        self.start(400)

    def flush(self):
        try:
            revision = data_revision()
            if revision is self.revision:
                return
            if self.app.activeModalWidget() or self.app.activePopupWidget():
                return
            colleges = None
            for window in self.app.topLevelWidgets():
                if not isValid(window) or window.property("retired") or not hasattr(window, "refresh_data"):
                    continue
                if not window.isVisible() and not window.property("workspace"):
                    continue
                try:
                    if hasattr(window, "college_ids"):
                        if colleges is None:
                            colleges = CollegeService().list_colleges()
                        refresh_colleges(window, colleges)
                    window.refresh_data()
                except Exception:
                    logging.exception("Could not refresh %s", type(window).__name__)
            self.revision = revision
        finally:
            if isValid(self):
                self.start(400)


def install_refresh(app):
    if not hasattr(app, "data_refresh"):
        app.data_refresh = DataRefresh(app)
