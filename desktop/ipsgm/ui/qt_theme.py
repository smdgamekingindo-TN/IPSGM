"""Application-wide light and dark themes for every Qt window."""
from __future__ import annotations
from PySide6.QtWidgets import QApplication
from ipsgm.app_settings import load_app_settings

LIGHT = """
QWidget { background: #f3f5f9; color: #17243a; font-size: 13px; }
QDialog, QMainWindow { background: #f3f5f9; }
QFrame#sidebar { background: #17243a; color: #e8eef7; }
QLabel#brand { color: #ffffff; font-size: 28px; font-weight: 800; }
QLabel#sidebarFoot { color: #aab7ca; }
QPushButton#navButton { text-align: left; color: #dce5f2; background: transparent; border: 0; padding: 10px 8px; }
QPushButton#navButton:disabled { color: #8290a5; }
QLabel#pageTitle { font-size: 25px; font-weight: 750; }
QLabel#sectionTitle { font-size: 17px; font-weight: 700; }
QLabel#muted { color: #68778d; }
QFrame#statCard, QFrame#panel, QFrame#importCard { background: #ffffff; border: 1px solid #e1e7ef; border-radius: 10px; }
QLabel#statNumber { font-size: 25px; font-weight: 750; color: #17243a; }
QLineEdit, QComboBox, QSpinBox, QDateEdit, QTextEdit, QPlainTextEdit { background: #ffffff; color: #17243a; border: 1px solid #cbd5e1; border-radius: 6px; padding: 7px; min-height: 20px; }
QComboBox QAbstractItemView { background: #ffffff; color: #17243a; selection-background-color: #dbeafe; }
QTableWidget, QTreeWidget, QListWidget { background: #ffffff; alternate-background-color: #f7f9fc; color: #17243a; border: 1px solid #e1e7ef; gridline-color: #edf0f5; }
QHeaderView::section { background: #e9eef5; color: #17243a; padding: 8px; border: 0; font-weight: 650; }
QPushButton { background: #e8edf5; color: #17243a; border: 1px solid #d8e0eb; border-radius: 6px; padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #dce5f1; }
QPushButton:disabled { color: #9aa5b5; background: #edf0f4; }
QPushButton#primaryButton { background: #245db5; color: #ffffff; border: 0; }
QPushButton#primaryButton:hover { background: #1d4f9c; }
QPushButton#dangerButton { background: #8f1d2c; color: #ffffff; border: 0; }
QPushButton#dangerButton:hover { background: #6f1521; }
QCheckBox { spacing: 7px; }
QScrollArea { border: 0; }
QStatusBar { background: #e9eef5; color: #526176; }
QToolTip { background: #17243a; color: #ffffff; border: 1px solid #334155; padding: 5px; }
"""

DARK = """
QWidget { background: #111827; color: #e5e7eb; font-size: 13px; }
QDialog, QMainWindow { background: #111827; }
QFrame#sidebar { background: #080f1d; color: #e5e7eb; }
QLabel#brand { color: #ffffff; font-size: 28px; font-weight: 800; }
QLabel#sidebarFoot { color: #94a3b8; }
QPushButton#navButton { text-align: left; color: #dbeafe; background: transparent; border: 0; padding: 10px 8px; }
QPushButton#navButton:disabled { color: #64748b; }
QLabel#pageTitle { font-size: 25px; font-weight: 750; }
QLabel#sectionTitle { font-size: 17px; font-weight: 700; }
QLabel#muted { color: #9ca3af; }
QFrame#statCard, QFrame#panel, QFrame#importCard { background: #1f2937; border: 1px solid #374151; border-radius: 10px; }
QLabel#statNumber { font-size: 25px; font-weight: 750; color: #f9fafb; }
QLineEdit, QComboBox, QSpinBox, QDateEdit, QTextEdit, QPlainTextEdit { background: #0f172a; color: #e5e7eb; border: 1px solid #475569; border-radius: 6px; padding: 7px; min-height: 20px; }
QComboBox QAbstractItemView { background: #1f2937; color: #e5e7eb; selection-background-color: #334155; }
QTableWidget, QTreeWidget, QListWidget { background: #1f2937; alternate-background-color: #263244; color: #e5e7eb; border: 1px solid #374151; gridline-color: #374151; }
QHeaderView::section { background: #273449; color: #e5e7eb; padding: 8px; border: 0; font-weight: 650; }
QPushButton { background: #334155; color: #e5e7eb; border: 1px solid #475569; border-radius: 6px; padding: 8px 13px; font-weight: 600; }
QPushButton:hover { background: #475569; }
QPushButton:disabled { color: #64748b; background: #1e293b; }
QPushButton#primaryButton { background: #2563eb; color: #ffffff; border: 0; }
QPushButton#primaryButton:hover { background: #1d4ed8; }
QPushButton#dangerButton { background: #991b1b; color: #ffffff; border: 0; }
QPushButton#dangerButton:hover { background: #7f1d1d; }
QCheckBox { spacing: 7px; }
QScrollArea { border: 0; }
QStatusBar { background: #0f172a; color: #cbd5e1; }
QToolTip { background: #0f172a; color: #ffffff; border: 1px solid #475569; padding: 5px; }
"""

def apply_theme(theme: str | None = None) -> str:
    selected = (theme or load_app_settings()["theme"]).lower()
    if selected not in {"light", "dark"}:
        selected = "light"
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(DARK if selected == "dark" else LIGHT)
    return selected
