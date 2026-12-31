"""Explicit refresh actions for desktop workspaces."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QMessageBox, QPushButton

from ipsgm.services.college_service import CollegeService


def refresh_button(window, callback=None):
    button = QPushButton("Refresh", window)
    button.setAutoDefault(False)
    button.setShortcut("F5")
    button.setToolTip("Reload this window (F5)")

    def reload_window():
        try:
            if hasattr(window, "college_ids"):
                refresh_colleges(window, CollegeService().list_colleges())
            (callback or window.refresh_data)()
        except Exception as exc:
            QMessageBox.critical(window, "Refresh failed", str(exc))

    button.clicked.connect(reload_window)
    return button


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
