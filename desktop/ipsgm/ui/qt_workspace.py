"""Keep workspace actions reachable on small or scaled displays."""
from PySide6.QtCore import Qt
from ipsgm.ui.qt_responsive import ScrollBody, fit_window, fit_dialog, prepare_content
from ipsgm.app_settings import load_app_settings
from ipsgm.ui.qt_motion import WorkspaceAccent
from ipsgm.ui.qt_dropdown import Dropdown
from PySide6.QtWidgets import QHBoxLayout, QLabel, QFrame, QPushButton, QScrollArea, QVBoxLayout, QWidget


def show_window(dialog):
    dialog.setWindowFlags(Qt.WindowType.Window)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    if not dialog.property("workspace"):
        fit_dialog(dialog)
    dialog.show()


def prepare_workspace(dialog):
    # A scrollable body retains the minimum width of long forms and tables.
    # Keep the return button outside it, even when scrolled to the bottom.
    dialog.setProperty("workspace", True)
    available = dialog.screen().availableGeometry().size()
    content = QWidget()
    content.setLayout(dialog.layout())
    prepare_content(content)
    original = dialog.size()
    dialog.setMinimumSize(min(470, available.width()-30), min(320, available.height()-65))
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(10, 8, 10, 8)
    back = QPushButton("←  Dashboard")
    back.setAutoDefault(False)

    def return_to_dashboard():
        dashboard = dialog.parentWidget()
        if dashboard is None:
            dialog.close()
            return
        # Hide the workspace while returning to the dashboard. This avoids
        # the stray minimized title-bar window and preserves unsaved form state.
        dialog.hide()
        dashboard.refresh_dashboard()
        if dashboard.isMinimized():
            dashboard.showNormal()
        else:
            dashboard.show()
        dashboard.raise_()
        dashboard.activateWindow()

    back.clicked.connect(return_to_dashboard)
    header = QHBoxLayout()
    header.addWidget(back)
    header.addStretch()
    settings = load_app_settings()
    year = settings["meet_year"]
    season = QLabel(f"IPSGM    /    {settings['meet_level']}    /    {year}–{str(year+1)[-2:]}   ")
    season.setObjectName("muted")
    if hasattr(dialog, "student_heading"):
        # Keep navigation reachable even when the editor fills a short screen.
        heading = dialog.student_heading
        heading.setObjectName("")
        heading.setStyleSheet("font-weight: 700")
        heading.setToolTip(season.text())
        header.insertWidget(1, heading)
        picker = Dropdown()
        picker.setObjectName("studentColumns")
        picker.setAccessibleName("Jump to student column")
        picker.addItems(dialog.HEADERS)
        picker.setPlaceholderText("Columns")
        picker.setCurrentIndex(-1)
        picker.setMinimumWidth(112)
        header.addWidget(picker)
        header.addWidget(dialog.editor.toggle)
        def update_toggle(opened):
            dialog.editor.toggle.setText("Hide form" if opened else "Student form")

        update_toggle(dialog.editor.toggle.isChecked())
        dialog.editor.toggle.toggled.connect(update_toggle)
    else:
        header.addWidget(season)
    layout.addLayout(header)
    layout.addWidget(WorkspaceAccent(dialog))
    scroll = ScrollBody(content)
    layout.addWidget(scroll, 1)
    if hasattr(dialog, "student_heading"):
        def jump_to_column(index):
            picker.setCurrentIndex(-1)
            if hasattr(dialog, "roster"):
                roster = dialog.roster
                roster.scene.jumpToColumn(index)
            else:
                roster = dialog.table
                section = roster.horizontalHeader()
                roster.horizontalScrollBar().setValue(section.sectionPosition(index))
            scroll.ensureWidgetVisible(roster, 0, 6)

        picker.activated.connect(jump_to_column)
        dialog.editor.toggle.toggled.connect(
            lambda opened: None if opened else scroll.verticalScrollBar().setValue(0)
        )
    dialog.resize(min(original.width(), int(available.width() * 0.96)),
                  min(original.height(), int(available.height() * 0.92)))
    fit_window(dialog)
