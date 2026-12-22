"""Keep workspace actions reachable on small or scaled displays."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QPushButton, QScrollArea, QVBoxLayout, QWidget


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
    back.clicked.connect(dialog.reject)
    layout.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    layout.addWidget(scroll, 1)
    dialog.resize(min(original.width(), int(available.width() * 0.96)),
                  min(original.height(), int(available.height() * 0.92)))
