"""PySide6 money calculator using the existing IPSGM fee and payment services."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.fee_calculation_service import FeeCalculationService
from ipsgm.services.payment_service import PaymentService


class QtMoneyCalculatorDialog(QDialog):
    """Shows per-person balances and records full selected-person payments."""

    HEADERS = ("PIN / Staff ID", "Name", "College", "Mobile", "Sports", "Games", "Due (₹)", "Paid (₹)", "Balance (₹)", "Status")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Money Calculator · IPSGM")
        self.resize(1500, 850)
        self.setMinimumSize(1050, 650)
        self.colleges = CollegeService().list_colleges()
        self.college_ids = {
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        }
        self.people: dict[str, dict[str, Any]] = {}
        self._build()
        self.calculate()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = QLabel("Money Calculator")
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)
        root.addWidget(QLabel(
            "Track student and participating-faculty fees by college. "
            "Partial payments remain visible; selected-person collection records only the outstanding balance."
        ))

        toolbar = QHBoxLayout()
        self.college_filter = QComboBox()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.currentIndexChanged.connect(self.calculate)
        toolbar.addWidget(QLabel("College"))
        toolbar.addWidget(self.college_filter, 2)
        self.level_filter = QComboBox()
        self.level_filter.addItems(["Regional", "State"])
        self.level_filter.currentIndexChanged.connect(self.calculate)
        toolbar.addWidget(QLabel("Competition"))
        toolbar.addWidget(self.level_filter)
        refresh = QPushButton("Calculate / Refresh")
        refresh.clicked.connect(self.calculate)
        toolbar.addWidget(refresh)
        root.addLayout(toolbar)

        self.summary = QLabel("Loading fee summary…")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        root.addWidget(self.summary)

        stats = QHBoxLayout()
        self.count_label = QLabel("People: —")
        self.due_label = QLabel("Total due: —")
        self.paid_label = QLabel("Total paid: —")
        self.balance_label = QLabel("Outstanding: —")
        for label in (self.count_label, self.due_label, self.paid_label, self.balance_label):
            label.setObjectName("sectionTitle")
            stats.addWidget(label)
        root.addLayout(stats)

        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

        actions = QHBoxLayout()
        select_all = QPushButton("Select All")
        select_all.clicked.connect(self.table.selectAll)
        actions.addWidget(select_all)
        actions.addStretch(1)
        unpaid = QPushButton("Mark unpaid…")
        unpaid.clicked.connect(self.mark_unpaid)
        actions.addWidget(unpaid)
        mark_paid = QPushButton("Mark Selected as Paid")
        mark_paid.setObjectName("primaryButton")
        mark_paid.clicked.connect(self.mark_selected_paid)
        actions.addWidget(mark_paid)
        root.addLayout(actions)
        root.addWidget(self.table, 1)

    @staticmethod
    def _money(paise: int) -> str:
        return f"₹{paise / 100:,.2f}"

    def calculate(self, *_args) -> None:
        selected_college = self.college_ids.get(self.college_filter.currentText())
        level = self.level_filter.currentText().upper()
        try:
            with get_connection() as connection:
                calculator = FeeCalculationService(connection)
                college_ids = (
                    [selected_college] if selected_college is not None
                    else [int(row["id"]) for row in self.colleges]
                )
                fee_results = [
                    calculator.calculate_college(college_id=college_id, competition_level=level)
                    for college_id in college_ids
                ]
                level_row = connection.execute(
                    "SELECT id FROM competition_levels WHERE code=?", (level,)
                ).fetchone()
                if level_row is None:
                    raise ValueError("Competition level is not configured.")
                level_id = int(level_row["id"])
                student_rate_row = connection.execute(
                    "SELECT amount_paise FROM fee_rules WHERE charge_code=?",
                    (f"STUDENT_{level}",),
                ).fetchone()
                faculty_rate_row = connection.execute(
                    "SELECT amount_paise FROM fee_rules WHERE charge_code='FACULTY_EVENT'"
                ).fetchone()
                if student_rate_row is None or faculty_rate_row is None:
                    raise RuntimeError("Required student or faculty fee rule is missing.")
                student_rate = int(student_rate_row["amount_paise"])
                faculty_rate = int(faculty_rate_row["amount_paise"])

                students = connection.execute(
                    """SELECT s.id, s.college_id, s.pin_number AS person_code,
                              s.participant_name AS person_name, s.mobile,
                              COALESCE(c.name, 'College record unavailable') AS college_name,
                              GROUP_CONCAT(DISTINCT CASE
                                WHEN lower(COALESCE(e.sport_type,''))='athletics'
                                  OR lower(p.source_event_name) LIKE 'sports:%'
                                THEN COALESCE(e.event_name,
                                  trim(substr(p.source_event_name,instr(p.source_event_name,':')+1)))
                              END) AS sports,
                              GROUP_CONCAT(DISTINCT CASE
                                WHEN lower(COALESCE(e.sport_type,''))='games'
                                  OR lower(p.source_event_name) LIKE 'games:%'
                                THEN COALESCE(e.event_name,
                                  trim(substr(p.source_event_name,instr(p.source_event_name,':')+1)))
                              END) AS games
                       FROM students s LEFT JOIN colleges c ON c.id=s.college_id
                       LEFT JOIN participant_event_preferences p ON p.student_id=s.id
                       LEFT JOIN events e ON e.id=p.event_id
                       WHERE (? IS NULL OR s.college_id=?) AND s.is_active=1
                       GROUP BY s.id ORDER BY s.participant_name COLLATE NOCASE""",
                    (selected_college, selected_college),
                ).fetchall()
                staff = connection.execute(
                    """SELECT f.id, f.college_id,
                              COALESCE(f.staff_code,'STAFF-'||f.id) AS person_code,
                              f.full_name AS person_name, f.mobile,
                              COALESCE(c.name,'College record unavailable') AS college_name,
                              COUNT(a.id) AS event_count, GROUP_CONCAT(e.event_name, ', ') AS games
                       FROM staff_members f LEFT JOIN colleges c ON c.id=f.college_id
                       LEFT JOIN staff_event_assignments a
                         ON a.staff_id=f.id AND a.competition_level_id=?
                       LEFT JOIN staff_events e ON e.id=a.staff_event_id
                       WHERE (? IS NULL OR f.college_id=?) AND f.is_active=1
                         AND f.staff_category='PARTICIPATING_FACULTY'
                       GROUP BY f.id ORDER BY f.full_name COLLATE NOCASE""",
                    (level_id, selected_college, selected_college),
                ).fetchall()
                payment_rows = connection.execute(
                    """SELECT notes, COALESCE(SUM(amount_paise),0) AS paid_paise
                       FROM payment_records
                       WHERE is_voided=0 AND (? IS NULL OR college_id=?) AND level_code=?
                         AND notes LIKE 'PERSON_PAYMENT|%'
                       GROUP BY notes""",
                    (selected_college, selected_college, level),
                ).fetchall()

            paid_markers = {row["notes"]: int(row["paid_paise"]) for row in payment_rows}
            people: dict[str, dict[str, Any]] = {}
            for row in students:
                person_id = int(row["id"])
                marker = f"PERSON_PAYMENT|STUDENT|{person_id}|{level}"
                paid = paid_markers.get(marker, 0)
                key = f"STUDENT-{person_id}"
                people[key] = {
                    "college_id": int(row["college_id"]), "charge": f"STUDENT_{level}",
                    "level": level, "marker": marker, "code": row["person_code"],
                    "name": row["person_name"], "college": row["college_name"],
                    "mobile": row["mobile"] or "", "sports": row["sports"] or "—",
                    "games": row["games"] or "—", "due": student_rate, "paid": paid,
                }
            for row in staff:
                person_id = int(row["id"])
                marker = f"PERSON_PAYMENT|STAFF|{person_id}|{level}"
                paid = paid_markers.get(marker, 0)
                due = faculty_rate if int(row["event_count"]) > 0 else 0
                key = f"STAFF-{person_id}"
                people[key] = {
                    "college_id": int(row["college_id"]), "charge": "FACULTY_EVENT",
                    "level": level, "marker": marker, "code": row["person_code"],
                    "name": row["person_name"], "college": row["college_name"],
                    "mobile": row["mobile"] or "", "sports": "—",
                    "games": row["games"] or "—", "due": due, "paid": paid,
                }

            self.people = people
            self.table.setRowCount(0)
            total_due = total_paid = 0
            for key, person in people.items():
                due = int(person["due"])
                paid = int(person["paid"])
                balance = max(due - paid, 0)
                total_due += due
                total_paid += paid
                row_index = self.table.rowCount()
                self.table.insertRow(row_index)
                status = "NO EVENT" if due == 0 else "PAID" if balance == 0 else "PARTIAL" if paid else "UNPAID"
                values = (
                    person["code"], person["name"], person["college"], person["mobile"],
                    person["sports"], person["games"], self._money(due),
                    self._money(paid), self._money(balance), status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column in (0, 6, 7, 8, 9):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if column == 9:
                        item.setForeground(QColor(
                            "#167a43" if status == "PAID" else
                            "#a66a00" if status == "PARTIAL" else
                            "#64748b" if status == "NO EVENT" else "#a33a3a"
                        ))
                    self.table.setItem(row_index, column, item)
                self.table.item(row_index, 0).setData(Qt.ItemDataRole.UserRole, key)

            college_lines = []
            for result in fee_results:
                lines = {line["description"]: line for line in result["lines"]}
                student_due = lines.get("Student participation fee", {}).get("amount") or 0
                faculty_due = lines.get("Participating faculty participation fee", {}).get("amount") or 0
                college_lines.append(
                    f'{result["college_name"]}: students {self._money(int(round(student_due * 100)))}, '
                    f'staff {self._money(int(round(faculty_due * 100)))}'
                )
            self.summary.setText("Per-college dues — " + (" | ".join(college_lines) if college_lines else "No active colleges."))
            self.count_label.setText(f"People: {len(people)}")
            self.due_label.setText(f"Total due: {self._money(total_due)}")
            self.paid_label.setText(f"Total paid: {self._money(total_paid)}")
            self.balance_label.setText(f"Outstanding: {self._money(max(total_due-total_paid, 0))}")
        except Exception as exc:
            QMessageBox.critical(self, "Money calculator failed", str(exc))

    def mark_selected_paid(self) -> None:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            QMessageBox.warning(self, "Select people", "Select one or more students or participating staff first.")
            return
        selected_people = []
        for index in selected_rows:
            key = self.table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
            person = self.people.get(key)
            if person is not None and int(person["due"]) > int(person["paid"]):
                selected_people.append(person)
        if not selected_people:
            QMessageBox.information(self, "Nothing to collect", "All selected people are already paid or have no payable amount.")
            return
        total = sum(int(person["due"]) - int(person["paid"]) for person in selected_people)
        preview = "\n".join(
            f'{person["name"]} ({person["code"]}): {self._money(int(person["due"])-int(person["paid"]))}'
            for person in selected_people[:12]
        )
        if len(selected_people) > 12:
            preview += f"\n…and {len(selected_people)-12} more"
        answer = QMessageBox.question(
            self, "Confirm payment collection",
            f"Record full outstanding payment for {len(selected_people)} selected person(s)?\n"
            f"Total: {self._money(total)}\n\n{preview}\n\nPayment method: UPI",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        recorded = 0
        failures = []
        try:
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in selected_people:
                    amount = int(person["due"]) - int(person["paid"])
                    try:
                        service.record_payment(
                            college_id=int(person["college_id"]),
                            charge_code=person["charge"], level_code=person["level"],
                            amount=amount / 100, payment_method="UPI",
                            notes=person["marker"],
                        )
                        recorded += 1
                    except Exception as exc:
                        failures.append(f'{person["code"]}: {exc}')
            self.calculate()
            message = f"Payments recorded: {recorded}\nCollected: {self._money(total - sum(int(p['due'])-int(p['paid']) for p in selected_people if any(f.startswith(str(p['code'])+':') for f in failures)))}"
            if failures:
                message += "\n\nFailed:\n" + "\n".join(failures[:12])
            QMessageBox.information(self, "Payment result", message)
        except Exception as exc:
            QMessageBox.critical(self, "Payment not recorded", str(exc))

    def mark_unpaid(self):
        people = []
        for index in self.table.selectionModel().selectedRows():
            key = self.table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
            person = self.people.get(key)
            if person and person["paid"]:
                people.append(person)
        if not people:
            QMessageBox.information(self, "Select payments", "Select one or more paid people first.")
            return
        if QMessageBox.warning(
            self, "Void payments",
            f"Mark {len(people)} selected people unpaid? Their receipts will remain in history as voided.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in people:
                    service.mark_person_unpaid(person["college_id"], person["marker"])
        except Exception as exc:
            QMessageBox.critical(self, "Payment update failed", str(exc))
        self.calculate()
