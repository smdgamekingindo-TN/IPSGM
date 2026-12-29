"""Keep workspace actions reachable on small or scaled displays."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QPushButton, QScrollArea, QVBoxLayout, QWidget


def show_window(dialog):
    dialog.setWindowFlags(Qt.WindowType.Window)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()


def prepare_workspace(dialog):
    # A scrollable body retains the minimum width of long forms and tables.
    # Keep the return button outside it, even when scrolled to the bottom.
    available = dialog.screen().availableGeometry().size()
    content = QWidget()
    content.setLayout(dialog.layout())
    content.setMinimumSize(dialog.minimumSize().expandedTo(content.minimumSizeHint()))
    original = dialog.size()
    dialog.setMinimumSize(min(640, available.width()), min(440, available.height()))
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
        if dashboard.isMinimized():
            dashboard.showNormal()
        else:
            dashboard.show()
        dashboard.raise_()
        dashboard.activateWindow()

    back.clicked.connect(return_to_dashboard)
    layout.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    layout.addWidget(scroll, 1)
    dialog.resize(min(original.width(), int(available.width() * 0.96)),
                  min(original.height(), int(available.height() * 0.92)))
