"""Qt palette matching the original IPSGM CustomTkinter light/dark appearance."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from ipsgm.app_settings import load_app_settings


def apply_theme(theme: str | None = None) -> str:
    selected = (theme or load_app_settings()["theme"]).lower()
    if selected not in {"light", "dark"}:
        selected = "light"

    app = QApplication.instance()
    if app is None:
        return selected

    app.setStyle("Fusion")
    palette = QPalette()
    if selected == "dark":
        window, surface, alternate = "#111827", "#1F2937", "#263244"
        text, muted, border = "#F3F4F6", "#AAB7CA", "#374151"
        field, selection = "#101827", "#2A3B57"
        button, button_text = "#25344C", "#FFFFFF"
        disabled_text, disabled_bg = "#6B7280", "#1F2937"
        sidebar = "#101827"
    else:
        window, surface, alternate = "#F4F6FA", "#FFFFFF", "#F7F9FC"
        text, muted, border = "#17243A", "#68778D", "#D9E0EA"
        field, selection = "#FFFFFF", "#DCEBFF"
        button, button_text = "#3B8ED0", "#FFFFFF"
        disabled_text, disabled_bg = "#9CA3AF", "#E5E7EB"
        sidebar = "#17243A"

    roles = {
        QPalette.ColorRole.Window: window,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: field,
        QPalette.ColorRole.AlternateBase: alternate,
        QPalette.ColorRole.ToolTipBase: "#17243A" if selected == "light" else "#0B1220",
        QPalette.ColorRole.ToolTipText: "#FFFFFF",
        QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: button,
        QPalette.ColorRole.ButtonText: button_text,
        QPalette.ColorRole.Highlight: selection,
        QPalette.ColorRole.HighlightedText: text,
        QPalette.ColorRole.PlaceholderText: muted,
        QPalette.ColorRole.Mid: border,
        QPalette.ColorRole.Dark: border,
        QPalette.ColorRole.Shadow: "#000000",
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorGroup.Disabled,):
        palette.setColor(role, QPalette.ColorRole.Text, QColor(disabled_text))
        palette.setColor(role, QPalette.ColorRole.ButtonText, QColor(disabled_text))
        palette.setColor(role, QPalette.ColorRole.Button, QColor(disabled_bg))
        palette.setColor(role, QPalette.ColorRole.WindowText, QColor(disabled_text))
    app.setPalette(palette)

    # Avoid a blanket QWidget background rule: it paints every child control
    # with the window colour and was the source of the mismatched Qt colours.
    app.setStyleSheet(f"""
        QMainWindow, QDialog {{ background: {window}; color: {text}; }}
        QFrame#sidebar {{ background: {sidebar}; border: none; }}
        QLabel#brand {{ color: #FFFFFF; }}
        QLabel#sidebarFoot {{ color: {muted}; }}
        QPushButton#navButton {{
            color: #E8EEF7; background: transparent; border: none;
            text-align: left; padding: 9px 8px; border-radius: 8px;
        }}
        QPushButton#navButton:hover {{ background: {'#25344C' if selected == 'dark' else '#2A3B57'}; }}
        QFrame#statCard, QFrame#panel, QFrame#importCard {{
            background: {surface}; border: 1px solid {border}; border-radius: 8px;
        }}
        QLineEdit, QComboBox, QSpinBox, QDateEdit, QTextEdit, QPlainTextEdit {{
            background: {field}; color: {text}; border: 1px solid {border};
            border-radius: 6px; padding: 6px;
        }}
        QTableWidget, QTreeWidget, QListWidget {{
            background: {surface}; alternate-background-color: {alternate};
            color: {text}; border: 1px solid {border}; gridline-color: {border};
        }}
        QHeaderView::section {{
            background: {alternate}; color: {text}; border: none;
            padding: 7px; font-weight: 600;
        }}
        QPushButton {{
            color: {button_text}; background: {button}; border: none;
            border-radius: 8px; padding: 7px 12px;
        }}
        QPushButton#primaryButton {{ background: #3B8ED0; color: #FFFFFF; }}
        QPushButton#dangerButton {{ background: #8F1D2C; color: #FFFFFF; }}
        QToolTip {{ background: #17243A; color: #FFFFFF; border: 1px solid #405775; }}
    """)
    return selected
