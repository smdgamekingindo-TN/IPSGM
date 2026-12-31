"""Settings dialog for the meet year and application appearance."""
from __future__ import annotations
from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.ui.qt_responsive import WrapRow, context_banner
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout
from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.app_settings import load_app_settings, save_app_settings

class QtSettingsDialog(QDialog):
    settings_saved = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("IPSGM Settings")
        self.resize(490, 380)
        self.setMinimumWidth(400)
        settings = load_app_settings()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        self.preview = context_banner(self, layout, "Application settings", "")
        layout.addWidget(QLabel("The selected level applies across all windows."))
        form = QFormLayout()
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(int(settings["meet_year"]))
        form.addRow("IPSGM starting year", self.year)
        self.level = Dropdown()
        self.level.addItems(["Regional", "State"])
        self.level.setCurrentText(settings["meet_level"])
        form.addRow("IPSGM level", self.level)
        self.theme = Dropdown()
        self.theme.addItem("Light", "light")
        self.theme.addItem("Dark", "dark")
        self.theme.setCurrentIndex(max(0, self.theme.findData(settings["theme"])))
        form.addRow("Application theme", self.theme)

        def preview():
            year = self.year.value()
            self.preview(f"IPSGM {year}–{year+1}   ·   {self.level.currentText()}   ·   {self.theme.currentText()} theme")

        self.year.valueChanged.connect(preview)
        self.level.currentTextChanged.connect(preview)
        self.theme.currentTextChanged.connect(preview)
        preview()
        self.animations = QCheckBox("Enable interface animations")
        self.animations.setChecked(settings["animations"])
        form.addRow(self.animations)
        layout.addLayout(form)
        layout.addStretch(1)
        actions = WrapRow()
        actions.addWidget(refresh_button(self))
        actions.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save Settings")
        save.setObjectName("primaryButton")
        save.clicked.connect(self._save)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)

    def refresh_data(self):
        settings = load_app_settings()
        self.year.setValue(int(settings["meet_year"]))
        self.level.setCurrentText(settings["meet_level"])
        self.theme.setCurrentIndex(self.theme.findData(settings["theme"]))
        self.animations.setChecked(settings["animations"])

    def _save(self):
        windows = []
        if self.level.currentText() != load_app_settings()["meet_level"] and self.parentWidget():
            windows = [w for w in self.parentWidget().findChildren(QDialog)
                       if w is not self and w.isWindow() and (w.isVisible() or w.property("workspace"))]
            if windows and QMessageBox.question(
                self, "Switch IPSGM level?",
                "Switching levels closes other open windows. Unsaved edits will be lost. Continue?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            ) != QMessageBox.Yes:
                return
        try:
            settings = save_app_settings(meet_level=self.level.currentText(),
                                         meet_year=self.year.value(), theme=str(self.theme.currentData()),
                                         animations=self.animations.isChecked())
        except Exception as exc:
            QMessageBox.warning(self, "Settings not saved", str(exc))
            return
        for window in reversed(windows):
            window.setProperty("retired", True)
            window.close()
        self.settings_saved.emit(settings)
        self.accept()


class StaffEventSettings(QDialog):
    """Edit the roster rules for one event at a time."""

    def __init__(self, parent=None):
        super().__init__(parent)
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
        form = QFormLayout()
        self.event_combo = Dropdown()
        self.format = Dropdown()
        self.format.addItems(["Individual", "Team"])
        self.players = QSpinBox()
        self.players.setRange(1, 30)
        self.substitutes = QSpinBox()
        self.substitutes.setRange(0, 30)
        form.addRow("Event", self.event_combo)
        form.addRow("Format", self.format)
        form.addRow("Players per college", self.players)
        form.addRow("Substitutes", self.substitutes)
        layout.addLayout(form)
        actions = WrapRow()
        actions.addWidget(refresh_button(self))
        actions.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        save = QPushButton("Save event rules")
        save.setObjectName("primaryButton")
        self.save_button = save
        save.clicked.connect(self.save_event)
        actions.addWidget(save)
        layout.addLayout(actions)
        self.format.currentIndexChanged.connect(self.update_format)
        self.event_combo.currentIndexChanged.connect(self.load_event)
        self.refresh_data()

    def refresh_data(self):
        from PySide6.QtCore import QSignalBlocker
        from ipsgm.database.connection import get_connection
        from ipsgm.services.staff_service import StaffService

        selected = self.event_combo.currentText()
        with get_connection() as connection:
            self.events = StaffService(connection).list_staff_event_settings()
        with QSignalBlocker(self.event_combo):
            self.event_combo.clear()
            for row in self.events:
                self.event_combo.addItem(f'{row["event_name"]} · {row["gender_category"]}')
            self.event_combo.setCurrentIndex(max(0, self.event_combo.findText(selected)))
        self.save_button.setEnabled(bool(self.events))
        if self.events:
            self.load_event(self.event_combo.currentIndex())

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
                    staff_event_id=self.events[self.event_combo.currentIndex()]["id"],
                    event_format=self.format.currentText(),
                    max_on_field=self.players.value(),
                    max_substitutes=self.substitutes.value(),
                )
        except Exception as exc:
            QMessageBox.warning(self, "Could not save event rules", str(exc))
            return
        self.accept()
