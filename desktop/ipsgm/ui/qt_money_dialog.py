"""PySide6 money calculator using the existing IPSGM fee and payment services."""
from __future__ import annotations

from typing import Any

from ipsgm.ui.qt_refresh import refresh_button
from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow, fit_dialog
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QLineEdit, QFrame,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.ui.qt_receipts import ReceiptHistory
from ipsgm.database.connection import get_connection
from ipsgm.ui.qt_batch import run_batch
from ipsgm.services.college_service import CollegeService
from ipsgm.services.payment_service import PaymentService
from ipsgm.services.fee_calculation_service import FeeCalculationService


class QtMoneyCalculatorDialog(QDialog):
    """Shows per-person balances and records full selected-person payments."""

    HEADERS = ("PIN / Staff ID", "Name", "College", "Sports", "Games", "Due (₹)", "Paid (₹)", "Balance (₹)", "Status")

    def refresh_data(self):
        self.calculate()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fee calculator · IPSGM")
        self.resize(1500, 850)
        self.setMinimumSize(1050, 650)
        self.colleges = CollegeService().list_colleges()
        self.college_ids = {
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        }
        self._missing_count = 0
        self.people: dict[str, dict[str, Any]] = {}
        self._build()
        self.calculate()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        heading = QLabel("Fee calculator")
        heading.setObjectName("pageTitle")
        title = WrapRow()
        title.addWidget(heading, 1)
        title.addWidget(QLabel("Receipt type"))
        self.receipt_type = Dropdown()
        self.receipt_type.addItems(ReceiptHistory.TYPES)
        self.receipt_type.setMinimumWidth(155)
        title.addWidget(self.receipt_type)
        receipts = QPushButton("Generate receipts…")
        receipts.clicked.connect(lambda: self.open_receipts())
        title.addWidget(receipts)
        root.addLayout(title)
        root.addWidget(QLabel(
            "Track student and participating-faculty fees by college. "
            "Partial payments remain visible; selected-person collection records only the outstanding balance."
        ))

        toolbar = WrapRow()
        toolbar.setSpacing(10)
        self.college_filter = Dropdown()
        self.college_filter.addItem("All Colleges")
        self.college_filter.addItems(list(self.college_ids))
        self.college_filter.setMinimumWidth(200)
        self.college_filter.setMaximumWidth(340)
        self.college_filter.currentIndexChanged.connect(self.calculate)
        toolbar.addWidget(QLabel("College"))
        toolbar.addWidget(self.college_filter, 2)
        self.level_filter = Dropdown()
        self.level_filter.addItem(meet_level())
        self.level_filter.setEnabled(False)
        self.level_filter.setMinimumWidth(120)
        self.level_filter.currentIndexChanged.connect(self.calculate)
        toolbar.addWidget(QLabel("Competition"))
        toolbar.addWidget(self.level_filter, 1)
        self.type_filter = Dropdown()
        self.type_filter.addItems(["All participants", "Students", "Staff"])
        self.type_filter.setMinimumWidth(140)
        toolbar.addWidget(QLabel("Participants"))
        toolbar.addWidget(self.type_filter, 1)
        self.payment_filter = Dropdown()
        self.payment_filter.addItems(["All statuses", "Unpaid", "Partial", "Paid", "No event"])
        self.payment_filter.setMinimumWidth(120)
        toolbar.addWidget(QLabel("Status"))
        toolbar.addWidget(self.payment_filter, 1)
        refresh = refresh_button(self)
        toolbar.addWidget(refresh)
        root.addLayout(toolbar)

        stats = WrapRow()
        self.count_label = QLabel()
        self.due_label = QLabel()
        self.paid_label = QLabel()
        self.balance_label = QLabel()
        for caption, value in (("People", self.count_label), ("Individual fees", self.due_label),
                               ("Collected", self.paid_label), ("Outstanding", self.balance_label)):
            card = QFrame()
            card.setObjectName("statCard")
            box = QVBoxLayout(card)
            label = QLabel(caption)
            label.setObjectName("muted")
            box.addWidget(label)
            value.setObjectName("sectionTitle")
            box.addWidget(value)
            stats.addWidget(card, 1)
        root.addLayout(stats)

        filters = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by name, ID or college")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Find a participant")
        filters.addWidget(self.search, 1)
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        filters.addWidget(self.summary)
        root.addLayout(filters)
        self.event_hint = QLabel(
            "Use the No event filter to review students with no fee due. Assign or match an active event "
            "in Student Management, then refresh the calculator."
        )
        self.event_hint.setWordWrap(True)
        root.addWidget(self.event_hint)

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

        actions = WrapRow()
        select_all = QPushButton("Select all")
        select_all.clicked.connect(self.table.selectAll)
        actions.addWidget(select_all)
        self.selection_label = QLabel()
        actions.addWidget(self.selection_label)
        actions.addStretch(1)
        unpaid = QPushButton("Mark as unpaid")
        unpaid.clicked.connect(self.mark_unpaid)
        actions.addWidget(unpaid)
        mark_paid = QPushButton("Mark as paid")
        mark_paid.setObjectName("primaryButton")
        mark_paid.clicked.connect(self.mark_selected_paid)
        actions.addWidget(mark_paid)
        self.collect_button = mark_paid
        self.reverse_button = unpaid
        root.addLayout(actions)
        add_workspace_table(self, root, self.table, 1)
        self.search.textChanged.connect(self.filter_people)
        self.type_filter.currentIndexChanged.connect(self.filter_people)
        self.payment_filter.currentIndexChanged.connect(self.filter_people)
        self.table.itemSelectionChanged.connect(self.selection_changed)

    def filter_people(self):
        self.table.clearSelection()
        term = self.search.text().strip().casefold()
        kind = self.type_filter.currentIndex()
        status = self.payment_filter.currentText().upper()
        count = 0
        for row in range(self.table.rowCount()):
            key = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) or ""
            matches = (
                (kind == 0 or (kind == 1 and key.startswith("STUDENT-")) or (kind == 2 and key.startswith("STAFF-")))
                and (not self.payment_filter.currentIndex() or self.table.item(row, self.HEADERS.index("Status")).text() == status)
            )
            if term and matches:
                matches = any(term in self.table.item(row, col).text().casefold() for col in range(3))
            self.table.setRowHidden(row, not matches)
            count += int(matches)
        if hasattr(self.table, "quick_view"):
            self.table.quick_view.sync_rows()
        missing = self._missing_count
        self.summary.setText(f"{count} shown  ·  {missing} students without an eligible event")
        self.event_hint.setVisible(bool(missing))
        self.selection_changed()

    def selected_people(self):
        for index in self.table.selectionModel().selectedRows():
            if not self.table.isRowHidden(index.row()):
                key = self.table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                yield self.people[key]

    def selection_changed(self):
        selected = list(self.selected_people())
        amount = sum(max(0, person["due"] - person["paid"]) for person in selected)
        self.selection_label.setText(f"{len(selected)} selected  ·  To collect {self._money(amount)}")
        self.collect_button.setEnabled(amount > 0)
        self.reverse_button.setEnabled(any(person["paid"] for person in selected))

    @staticmethod
    def _money(paise: int) -> str:
        return f"₹{paise / 100:,.2f}"

    def calculate(self, *_args) -> None:
        selected_college = self.college_ids.get(self.college_filter.currentText())
        level = self.level_filter.currentText().upper()
        try:
            with get_connection() as connection:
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

                eligible = FeeCalculationService(connection).eligible_student_ids(selected_college, level)
                students = connection.execute(
                    """SELECT s.id, s.college_id, s.pin_number AS person_code,
                              s.participant_name AS person_name,
                              COALESCE(c.name, 'College record unavailable') AS college_name,
                              GROUP_CONCAT(DISTINCT CASE
                                WHEN lower(COALESCE(e.sport_type,''))='athletics'
                                  OR (e.id IS NULL AND lower(p.source_event_name) LIKE 'sports:%')
                                THEN COALESCE(e.event_name,
                                  trim(substr(p.source_event_name,instr(p.source_event_name,':')+1)))
                              END) AS sports,
                              GROUP_CONCAT(DISTINCT CASE
                                WHEN lower(COALESCE(e.sport_type,''))='games'
                                  OR (e.id IS NULL AND lower(p.source_event_name) LIKE 'games:%')
                                THEN COALESCE(e.event_name,
                                  trim(substr(p.source_event_name,instr(p.source_event_name,':')+1)))
                              END) AS games
                       FROM students s LEFT JOIN colleges c ON c.id=s.college_id
                       LEFT JOIN participant_event_preferences p ON p.student_id=s.id
                       LEFT JOIN events e ON e.id=p.event_id
                       WHERE (? IS NULL OR s.college_id=?) AND s.is_active=1
                         AND upper(COALESCE(s.approval_status,''))='APPROVED'
                       GROUP BY s.id ORDER BY s.participant_name COLLATE NOCASE""",
                    (selected_college, selected_college),
                ).fetchall()
                staff = connection.execute(
                    """SELECT f.id, f.college_id,
                              COALESCE(f.staff_code,'STAFF-'||f.id) AS person_code,
                              f.full_name AS person_name,
                              COALESCE(c.name,'College record unavailable') AS college_name,
                              COUNT(a.id) AS event_count, GROUP_CONCAT(e.event_name, ', ') AS games
                       FROM staff_members f LEFT JOIN colleges c ON c.id=f.college_id
                       LEFT JOIN staff_event_assignments a
                         ON a.staff_id=f.id AND a.competition_level_id=?
                       LEFT JOIN staff_events e ON e.id=a.staff_event_id
                       WHERE (? IS NULL OR f.college_id=?) AND f.is_active=1
                         AND upper(COALESCE(f.approval_status,''))='APPROVED'
                         AND f.staff_category='PARTICIPATING_FACULTY'
                       GROUP BY f.id ORDER BY f.full_name COLLATE NOCASE""",
                    (level_id, selected_college, selected_college),
                ).fetchall()
                payment_rows = connection.execute(
                    """SELECT college_id, charge_code, notes, COALESCE(SUM(amount_paise),0) AS paid_paise
                       FROM payment_records
                       WHERE is_voided=0 AND (? IS NULL OR college_id=?) AND level_code=?
                         AND notes LIKE 'PERSON_PAYMENT|%'
                       GROUP BY college_id, charge_code, notes""",
                    (selected_college, selected_college, level),
                ).fetchall()

            paid_markers = {
                (row["college_id"], row["charge_code"], row["notes"]): int(row["paid_paise"])
                for row in payment_rows
            }
            people: dict[str, dict[str, Any]] = {}
            for row in students:
                person_id = int(row["id"])
                marker = f"PERSON_PAYMENT|STUDENT|{person_id}|{level}"
                paid = paid_markers.get((row["college_id"], f"STUDENT_{level}", marker), 0)
                key = f"STUDENT-{person_id}"
                people[key] = {
                    "college_id": int(row["college_id"]), "charge": f"STUDENT_{level}",
                    "level": level, "marker": marker, "code": row["person_code"],
                    "name": row["person_name"], "college": row["college_name"],
                    "sports": row["sports"] or "—",
                    "games": row["games"] or "—", "due": student_rate if person_id in eligible else 0, "paid": paid,
                }
            for row in staff:
                person_id = int(row["id"])
                marker = f"PERSON_PAYMENT|STAFF|{person_id}|{level}"
                paid = paid_markers.get((row["college_id"], "FACULTY_EVENT", marker), 0)
                due = faculty_rate if int(row["event_count"]) > 0 else 0
                key = f"STAFF-{person_id}"
                people[key] = {
                    "college_id": int(row["college_id"]), "charge": "FACULTY_EVENT",
                    "level": level, "marker": marker, "code": row["person_code"],
                    "name": row["person_name"], "college": row["college_name"],
                    "sports": "—",
                    "games": row["games"] or "—", "due": due, "paid": paid,
                }

            if people == self.people and self.table.rowCount() == len(people) and people:
                return
            previous = list(self.people.items())
            self.table.clearSelection()
            self.people = people
            self.table.setUpdatesEnabled(False)
            self.table.setRowCount(len(people))
            self._missing_count = 0
            total_due = total_paid = total_balance = 0
            for row_index, (key, person) in enumerate(people.items()):
                due = int(person["due"])
                paid = int(person["paid"])
                balance = max(due - paid, 0)
                if not due and key.startswith("STUDENT-"):
                    self._missing_count += 1
                total_due += due
                total_paid += paid
                total_balance += balance
                if row_index < len(previous) and previous[row_index] == (key, person):
                    continue
                status = "NO EVENT" if due == 0 else "PAID" if balance == 0 else "PARTIAL" if paid else "UNPAID"
                values = (
                    person["code"], person["name"], person["college"],
                    person["sports"], person["games"], self._money(due),
                    self._money(paid), self._money(balance), status,
                )
                for column, value in enumerate(values):
                    item = QTableWidgetItem(str(value))
                    if column in (0, 5, 6, 7, 8):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if column == self.HEADERS.index("Status"):
                        item.setForeground(QColor(
                            "#167a43" if status == "PAID" else
                            "#a66a00" if status == "PARTIAL" else
                            "#64748b" if status == "NO EVENT" else "#a33a3a"
                        ))
                    self.table.setItem(row_index, column, item)
                self.table.item(row_index, 0).setData(Qt.ItemDataRole.UserRole, key)

            self.count_label.setText(str(len(people)))
            self.due_label.setText(self._money(total_due))
            self.paid_label.setText(self._money(total_paid))
            self.balance_label.setText(self._money(total_balance))
            self.filter_people()
        except Exception as exc:
            self.table.clearSelection()
            self.table.setRowCount(0)
            self.people = {}
            self._missing_count = 0
            self.selection_changed()
            for label in (self.count_label, self.due_label, self.paid_label, self.balance_label):
                label.setText("—")
            self.summary.setText("Refresh to reload balances")
            QMessageBox.critical(self, "Fee calculator failed", str(exc))
        finally:
            self.table.setUpdatesEnabled(True)

    def open_receipts(self, numbers=()):
        history = self.findChild(ReceiptHistory)
        if history is None:
            history = ReceiptHistory(self)
            history.kind.setCurrentText(self.receipt_type.currentText())
            history.kind.currentTextChanged.connect(self.receipt_type.setCurrentText)
            self.receipt_type.currentTextChanged.connect(history.kind.setCurrentText)
        history.level.setCurrentText(self.level_filter.currentText())
        history.reload(numbers, self.college_ids.get(self.college_filter.currentText()))
        fit_dialog(history)
        history.showNormal()
        history.raise_()
        history.activateWindow()

    def mark_selected_paid(self) -> None:
        selected_people = [p for p in self.selected_people() if p["due"] > p["paid"]]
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
            f"Total: {self._money(total)}\n\n{preview}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        def collect():
            numbers = set()
            collected = 0
            failures = []
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in selected_people:
                    amount = int(person["due"]) - int(person["paid"])
                    try:
                        receipt = service.record_payment(
                            college_id=int(person["college_id"]),
                            charge_code=person["charge"], level_code=person["level"],
                            amount=amount / 100, payment_method="CASH",
                            notes=person["marker"],
                        )
                        numbers.add(receipt["receipt_number"])
                        collected += amount
                    except Exception as exc:
                        failures.append(f'{person["code"]}: {exc}')
            return numbers, collected, failures

        try:
            numbers, collected, failures = run_batch(
                self, "Payments", f"Recording {len(selected_people)} payment(s)…", collect)
            self.calculate()
            message = f"Payments recorded: {len(numbers)}\nCollected: {self._money(collected)}"
            if failures:
                message += "\n\nFailed:\n" + "\n".join(failures[:12])
        except Exception as exc:
            QMessageBox.critical(self, "Payment update failed", str(exc))
            return
        if not numbers:
            QMessageBox.information(self, "Payment result", message)
            return
        answer = QMessageBox.question(
            self, "Payment saved", message + "\n\nGenerate receipts now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.open_receipts(numbers)
        else:
            history = self.findChild(ReceiptHistory)
            if history and history.isVisible():
                history.reload(college_id=history.college.currentData())

    def mark_unpaid(self):
        people = [person for person in self.selected_people() if person["paid"]]
        if not people:
            QMessageBox.information(self, "Select payments", "Select one or more paid people first.")
            return
        if QMessageBox.warning(
            self, "Void payments",
            f"Mark {len(people)} selected people unpaid? Their receipts will be removed from the receipt list.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Yes:
            return
        def reverse():
            with get_connection() as connection:
                service = PaymentService(connection)
                for person in people:
                    service.mark_person_unpaid(person["college_id"], person["marker"])

        try:
            run_batch(self, "Payments", f"Updating {len(people)} payment(s)…", reverse)
        except Exception as exc:
            QMessageBox.critical(self, "Payment update failed", str(exc))
        self.calculate()
        history = self.findChild(ReceiptHistory)
        if history and history.isVisible():
            history.reload(college_id=history.college.currentData())
