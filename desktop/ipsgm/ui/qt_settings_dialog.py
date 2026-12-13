"""Settings dialog for the meet year and application appearance."""
from __future__ import annotations
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout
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
        layout.addWidget(QLabel("The meet year controls the displayed IPSGM edition and the year-based eligibility reference date used by the application."))
        form = QFormLayout()
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(int(settings["meet_year"]))
        form.addRow("IPSGM starting year", self.year)
        self.theme = QComboBox()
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
            QMessageBox.warning(self, "Settings not saved", str(exc), parent=self)
            return
        self.settings_saved.emit(settings)
        self.accept()
