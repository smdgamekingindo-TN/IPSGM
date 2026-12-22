"""Settings dialog for the meet year and application appearance."""
from __future__ import annotations
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout
from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.app_settings import load_app_settings, save_app_settings

class QtSettingsDialog(QDialog):
    settings_saved = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("IPSGM Settings")
        self.resize(440, 260)
        self.setMinimumWidth(400)
        settings = load_app_settings()
        layout = QVBoxLayout(self)
        title = QLabel("Application Settings")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("The year sets the season shown on your dashboard."))
        form = QFormLayout()
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(int(settings["meet_year"]))
        form.addRow("IPSGM starting year", self.year)
        self.theme = Dropdown()
        self.theme.addItem("Light", "light")
        self.theme.addItem("Dark", "dark")
        self.theme.setCurrentIndex(max(0, self.theme.findData(settings["theme"])))
        form.addRow("Application theme", self.theme)
        layout.addLayout(form)
        layout.addStretch(1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save Settings")
        save.setObjectName("primaryButton")
        save.clicked.connect(self._save)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)

    def _save(self):
        try:
            settings = save_app_settings(meet_year=self.year.value(), theme=str(self.theme.currentData()))
        except Exception as exc:
            QMessageBox.warning(self, "Settings not saved", str(exc))
            return
        self.settings_saved.emit(settings)
        self.accept()


class StaffEventSettings(QDialog):
    """Edit the roster rules for one event at a time."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from ipsgm.database.connection import get_connection
        from ipsgm.services.staff_service import StaffService

        self.setWindowTitle("Staff event rules")
        self.resize(490, 320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        title = QLabel("Staff event rules")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        help_text = QLabel("Choose an event and set how many people each college may enter. Save changes before choosing another event.")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        with get_connection() as connection:
            self.events = StaffService(connection).list_staff_event_settings()
        form = QFormLayout()
        self.event = Dropdown()
        for row in self.events:
            self.event.addItem(f'{row["event_name"]} · {row["gender_category"]}')
        self.format = Dropdown()
        self.format.addItems(["Individual", "Team"])
        self.players = QSpinBox()
        self.players.setRange(1, 30)
        self.substitutes = QSpinBox()
        self.substitutes.setRange(0, 30)
        form.addRow("Event", self.event)
        form.addRow("Format", self.format)
        form.addRow("Players per college", self.players)
        form.addRow("Substitutes", self.substitutes)
        layout.addLayout(form)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        save = QPushButton("Save event rules")
        save.setObjectName("primaryButton")
        save.setEnabled(bool(self.events))
        save.clicked.connect(self.save_event)
        actions.addWidget(save)
        layout.addLayout(actions)
        self.format.currentIndexChanged.connect(self.update_format)
        self.event.currentIndexChanged.connect(self.load_event)
        if self.events:
            self.load_event(0)

    def load_event(self, index):
        row = self.events[index]
        self.format.setCurrentText(row["event_format"].title())
        self.update_format()
        self.players.setValue(row["max_on_field"])
        self.substitutes.setValue(row["max_substitutes"])

    def update_format(self):
        team = self.format.currentText() == "Team"
        self.players.setMinimum(2 if team else 1)
        self.substitutes.setEnabled(team)
        if not team:
            self.substitutes.setValue(0)

    def save_event(self):
        from ipsgm.database.connection import get_connection
        from ipsgm.services.staff_service import StaffService

        try:
            with get_connection() as connection:
                StaffService(connection).update_staff_event_settings(
                    staff_event_id=self.events[self.event.currentIndex()]["id"],
                    event_format=self.format.currentText(),
                    max_on_field=self.players.value(),
                    max_substitutes=self.substitutes.value(),
                )
        except Exception as exc:
            QMessageBox.warning(self, "Could not save event rules", str(exc))
            return
        self.accept()
