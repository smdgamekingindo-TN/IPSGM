"""Task-based directions available offline from the dashboard."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)


class MeetGuide(QDialog):
    def __init__(self, dashboard):
        super().__init__(dashboard)
        self.setWindowTitle("Getting started with IPSGM")
        self.resize(720, 640)
        self.action = None
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        title = QLabel("Run your first meet")
        title.setObjectName("pageTitle")
        root.addWidget(title)
        subtitle = QLabel("Choose a task below. You can return to this guide with F1 on the dashboard.")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        steps = QVBoxLayout(body)
        steps.setContentsMargins(0, 4, 8, 4)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        tasks = (
            ("Register colleges",
             "Enter one college using its code and name. For a spreadsheet, choose Import data and start with Colleges.",
             (("Add college", lambda: dashboard.edit_college(False)), ("Import data", dashboard.open_import_center))),
            ("Add students and staff",
             "Choose the college for each person. To register a group, import a Students or Staff workbook. Check the preview before saving.",
             (("Students", dashboard.open_student_management), ("Staff", dashboard.open_staff_management))),
            ("Review events and eligibility",
             "Match imported event names to official events. In Students, double-click a row to check eligibility. Review entries before approving them.",
             (("Event choices", dashboard.open_event_preferences), ("Students", dashboard.open_student_management))),
            ("Collect fees",
             "Use Fee calculator to mark individual payments. Payments shows the college balance and receipt history. Avoid recording the same collection twice.",
             (("Fee calculator", dashboard.open_money_calculator), ("Payments", dashboard.open_payment_management))),
            ("Prepare for meet day",
             "Assign chest numbers to approved, paid athletics participants. If you provide accommodation, add rooms and allocate beds.",
             (("Chest numbers", dashboard.open_chest_allocator), ("Room allocation", dashboard.open_room_allocation))),
            ("Record results",
             "Choose an event and competition level, check the participant names, then enter results.",
             (("Points & results", dashboard.open_points_entry),)),
            ("Keep a backup",
             "Records stay on this computer. Save a backup to another drive after each session and before a large import.",
             (("Backup & restore", dashboard.open_database_backup),)),
        )
        for number, (name, help_text, actions) in enumerate(tasks, 1):
            card = QFrame()
            card.setObjectName("panel")
            layout = QVBoxLayout(card)
            layout.setContentsMargins(16, 12, 16, 12)
            heading = QLabel(f"{number}.  {name}")
            heading.setObjectName("sectionTitle")
            layout.addWidget(heading)
            detail = QLabel(help_text)
            detail.setWordWrap(True)
            detail.setObjectName("muted")
            layout.addWidget(detail)
            links = QHBoxLayout()
            for label, action in actions:
                button = QPushButton(label)
                button.clicked.connect(lambda checked=False, fn=action: self.choose(fn))
                links.addWidget(button)
            links.addStretch()
            layout.addLayout(links)
            steps.addWidget(card)
        done = QPushButton("Back to dashboard")
        done.clicked.connect(self.reject)
        root.addWidget(done, 0, Qt.AlignmentFlag.AlignRight)

    def choose(self, action):
        self.action = action
        self.accept()
