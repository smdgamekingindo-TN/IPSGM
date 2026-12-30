"""Opt-in Qt Quick dashboard. Keep workspace actions and SQLite workers shared."""
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtQuick import QQuickImageProvider, QQuickView
from PySide6.QtWidgets import QMessageBox, QWidget

from ipsgm.app_settings import load_app_settings
from ipsgm.ui.directory import COLUMNS, visible_rows
from ipsgm.ui.qt_app import CollegeParticipantsDialog, IPSGMQtApplication
from ipsgm.ui.qt_theme import apply_theme, nav_icon


class _Icons(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Pixmap)

    def requestPixmap(self, name, size, requested_size):
        icon, color = name.split("/")
        size.setWidth(48)
        size.setHeight(48)
        return nav_icon(icon, "#" + color).pixmap(48, 48)


class QuickDashboard(IPSGMQtApplication):
    def _build_ui(self):
        self.quick_rosters = True
        self._refresh_pending = False
        self._records = []
        self._visible = []
        self.view = QQuickView()
        self.view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        self.view.engine().addImageProvider("icons", _Icons())
        self.view.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("qml") / "Dashboard.qml")))
        self.page = self.view.rootObject()
        if self.page is None:
            raise RuntimeError("\n".join(e.toString() for e in self.view.errors()))
        container = QWidget.createWindowContainer(self.view, self)
        container.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCentralWidget(container)
        self.page.setProperty("preferences", load_app_settings())
        self.page.filterRequested.connect(self._filter)
        self.page.actionRequested.connect(self._action)

    def _settings_updated(self, settings):
        apply_theme(settings["theme"])
        self.page.setProperty("preferences", settings)
        self.refresh_dashboard()

    def _loading(self):
        self.page.setProperty("busy", True)

    def dashboard_ready(self):
        return self.page.property("loaded")

    def _apply_dashboard_data(self, data):
        if not self._finish_load():
            return
        self._records = self._college_rows(data)
        self.page.setProperty("totals", list(data["totals"]))
        self.page.refilter()
        self.page.setProperty("loaded", True)
        self.page.setProperty("busy", False)

    def _show_load_error(self, message):
        if self._finish_load():
            self.page.setProperty("busy", False)
            QMessageBox.critical(self, "Database error", message)

    def _filter(self, query, group, column, descending):
        self._visible = visible_rows(self._records, query, group, COLUMNS[column][0], descending)
        self.page.setProperty("rows", [dict(asdict(row), total=row.total) for row in self._visible])

    def reset_directory(self):
        self.page.resetFilters()

    def _selected_id(self):
        return self.page.property("collegeId") or None

    def open_participants(self):
        key = self._selected_id()
        row = next((item for item in self._visible if item.id == key), None)
        if row:
            self._workspace(CollegeParticipantsDialog, key, f"{row.code} · {row.name}")

    def _action(self, name):
        actions = {
            "students": self.open_student_management, "staff": self.open_staff_management,
            "events": self.open_event_selection, "chest": self.open_chest_allocator,
            "rooms": self.open_room_allocation, "results": self.open_points_entry,
            "fees": self.open_money_calculator, "database": self.open_database_backup,
            "settings": self.open_settings, "help": self.open_guide,
            "add": lambda: self.edit_college(False), "edit": lambda: self.edit_college(True),
            "delete": self.delete_selected_college, "participants": self.open_participants,
            "refresh": self.refresh_dashboard,
        }
        actions[name]()
