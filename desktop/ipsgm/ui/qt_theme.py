"""IPSGM desktop theme and navigation icons."""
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

    app.setProperty("animations", load_app_settings()["animations"])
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
        text, muted, border = "#17243A", "#566780", "#D9E0EA"
        field, selection = "#FFFFFF", "#DCEBFF"
        button, button_text = "#2059CE", "#FFFFFF"
        disabled_text, disabled_bg = "#9CA3AF", "#E5E7EB"
        sidebar = "#0D203A"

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
        QLabel#bannerTitle {{ color: white; font-size: 27px; font-weight: 750; }}
        QLabel#bannerSubtitle {{ color: #D9EDFF; font-size: 13px; }}
        QPushButton#bannerAction {{ color: white; background: rgba(6,29,67,95); border: 1px solid rgba(255,255,255,105); }}
        QPushButton#bannerAction:hover {{ background: #245597; }}
        QPushButton#bannerPrimary {{ background: #88F0D9; color: #08374B; font-weight: 700; border: 1px solid #88F0D9; }}
        QPushButton#bannerPrimary:hover {{ background: #C3FFF1; }}
        QMainWindow, QDialog {{ background: {window}; color: {text}; }}
        QFrame#sidebar {{ background: {sidebar}; border: none; }}
        QLabel#brand {{ color: #FFFFFF; font-size: 25px; font-weight: 800; }}
        QLabel#groupLabel {{ color: #86ACCB; font-size: 10px; font-weight: 700;
                            padding: 13px 8px 3px; letter-spacing: 1px; }}
        QLabel#pageTitle, QLabel#metric {{ font-size: 26px; font-weight: 700; }}
        QLabel#sectionTitle {{ font-size: 17px; font-weight: 600; }}
        QLabel#muted {{ color: {muted}; }}
        QLabel#error {{ color: {"#FFA7AD" if selected == "dark" else "#AF233D"}; }}
        QLabel#sidebarFoot {{ color: #ACBFE0; font-size: 12px; padding: 3px; }}
        QPushButton#navButton {{
            color: #E8EEF7; background: transparent; border: none;
            text-align: left; padding: 11px 12px; border-radius: 8px;
        }}
        QPushButton#navButton:hover {{ background: {'#25344C' if selected == 'dark' else '#2A3B57'}; }}
        QFrame#statCard, QFrame#panel, QFrame#importCard {{
            background: {surface}; border: 1px solid {border}; border-radius: 13px;
        }}
        QLineEdit, QSpinBox, QDateEdit, QTextEdit, QPlainTextEdit {{
            background: {field}; color: {text}; border: 1px solid {border};
            border-radius: 6px; padding: 6px;
        }}
        Dropdown {{
            background: {field}; color: {text};
            border: 1px solid {"#50617B" if selected == "dark" else "#C5D1E1"};
            border-radius: 8px; padding: 5px 32px 5px 10px; min-height: 21px;
        }}
        Dropdown:hover {{ background: {alternate}; border-color: #6894DA; }}
        Dropdown:focus, Dropdown:on {{
            background: {field}; border-color: {"#82B6FF" if selected == "dark" else "#2059CE"};
        }}
        Dropdown:disabled {{ color: {muted}; background: {disabled_bg}; border-color: {border}; }}
        Dropdown::drop-down {{ border: none; width: 0px; background: transparent; }}
        Dropdown::down-arrow {{ image: none; width: 0px; height: 0px; }}
        QListView#dropdownList {{
            background: {surface}; color: {text}; border: 1px solid {border};
            padding: 4px; outline: none;
        }}
        QListView#dropdownList QScrollBar:vertical {{
            background: {surface}; width: 10px; margin: 2px;
        }}
        QListView#dropdownList QScrollBar::handle:vertical {{
            background: {"#65768C" if selected == "dark" else "#A5B5C9"};
            min-height: 26px; border-radius: 3px;
        }}
        QListView#dropdownList QScrollBar::add-line:vertical,
        QListView#dropdownList QScrollBar::sub-line:vertical {{ height: 0px; }}
        QTableView, QTreeWidget, QListWidget {{
            background: {surface}; alternate-background-color: {alternate};
            color: {text}; border: 1px solid {border}; gridline-color: {border};
        }}
        QHeaderView::section {{
            background: {alternate}; color: {text}; border: none;
            padding: 7px; font-weight: 600;
        }}
        QPushButton {{
            background: {alternate}; color: {text}; border: 1px solid {border};
            border-radius: 8px; padding: 7px 12px;
        }}
        QPushButton#statusFilter:checked {{ background: #2059CE; color: white; border-color: #2059CE; }}
        QPushButton#primaryButton {{ background: #2059CE; color: #FFFFFF; }}
        QPushButton#dangerButton {{ background: #8F1D2C; color: #FFFFFF; }}
        QPushButton:hover {{ background: {selection}; color: {text}; }}
        QPushButton#primaryButton:hover {{ background: #1545AA; }}
        QPushButton#dangerButton:hover {{ background: #AD293D; }}
        QPushButton:disabled {{ background: {disabled_bg}; color: {disabled_text}; }}
        QPushButton#primaryButton:disabled, QPushButton#dangerButton:disabled {{ background: {disabled_bg}; color: {disabled_text}; }}
        QLineEdit:focus, QPushButton:focus {{ border: 1px solid #4485EE; }}
        QTableView::item {{ padding: 4px; }}
        QTableView::item:selected {{ background: {selection}; color: {text}; }}
        QTableView::item:hover:!selected {{ background: {selection}; }}
        QPushButton:pressed {{ background: {border}; }}
        QScrollBar:vertical {{ width: 11px; background: {alternate}; }}
        QScrollBar:horizontal {{ height: 11px; background: {alternate}; }}
        QScrollBar::handle {{ background: {"#556D88" if selected == "dark" else "#BACADB"}; border-radius: 4px; min-width: 22px; min-height: 22px; }}
        QScrollBar::handle:hover {{ background: #7195B8; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
        QStatusBar {{ color: {muted}; }}
        QToolTip {{ background: #17243A; color: #FFFFFF; border: 1px solid #405775; }}
    """)
    return selected


def nav_icon(name, color="#D3E3FF"):
    from PySide6.QtGui import QIcon, QPainter, QPixmap
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtCore import Qt

    paths = {
        "overview": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
        "menu": "M3 5h18v14H3zM10 5v14",
        "refresh": "M20 10a8 8 0 1 0 0 5M20 4v6h-6",
        "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
        "help": "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 4 3q-1 0-1 2M12 17h.1",
        "college": "M2 9l10-6 10 6H2m3 3v6m5-6v6m4-6v6m5-6v6M2 21h20",
        "trophy": "M6 3h12v6a6 6 0 1 1-12 0zM6 5H2v2a5 5 0 0 0 5 5m11-7h4v2a5 5 0 0 1-5 5m-5 3v5m-5 1h10",
        "import": "M12 3v12m-5-5 5 5 5-5M3 15v5h18v-5",
        "person": "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
        "badge": "M3 5h18v16H3zM12 2v6M7 13h10M7 17h6",
        "list": "M9 6h12M9 12h12M9 18h12M3 6h1M3 12h1M3 18h1",
        "number": "M10 3 6 21M18 3l-4 18M3 8h18M3 16h18",
        "bed": "M3 4v17m0-5h18v5M6 16V9h12q3 0 3 3v4",
        "points": "M3 20v-9h6V4h6v10h6v6zM9 11v9m6-6v6",
        "calculator": "M5 2h14v20H5zM8 6h8M9 11h1m4 0h1M9 15h1m4 0h1M9 18h1m4 0h1",
        "card": "M2 5h20v14H2zM2 10h20M6 15h5",
        "backup": "M3 3h14l4 4v14H3zM7 21v-9h10v9M8 3v5h7V3",
        "settings": "M3 6h4m4 0h10M3 17h10m4 0h4M7 4h4v4H7zM13 15h4v4h-4z",
    }
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{paths[name]}" stroke="{color}" stroke-width="1.8" '
           'stroke-linejoin="round" stroke-linecap="round" fill="none"/></svg>')
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(pixmap)
