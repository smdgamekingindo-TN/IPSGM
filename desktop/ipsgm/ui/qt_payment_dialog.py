"""PySide6 fee collection and receipt-history workspace."""
from __future__ import annotations

import csv

from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QHeaderView,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.services.college_service import CollegeService
from ipsgm.services.payment_service import PaymentService
from ipsgm.database.connection import get_connection


class QtPaymentManagementDialog(QDialog):
    """Collect college fees with partial-payment validation and receipt history."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fee Collection & Receipts · IPSGM")
        self.resize(1320, 850)
        self.setMinimumSize(980, 650)
        self.colleges = CollegeService().list_colleges()
        self.college_ids = {
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        }
        self.charge_codes = {
            "Student participation fee": "STUDENT",
            "Participating faculty participation fee (one-time per staff)": "FACULTY_EVENT",
            "Institution contribution (one-time)": "INSTITUTION_CONTRIBUTION",
        }
        self._build()
        self.refresh_summary()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Fee Collection & Receipts")
        title.setObjectName("sectionTitle")
        root.addWidget(title)
        root.addWidget(QLabel(
            "Record actual collections against calculated college dues. Partial payments are allowed; "
            "the payment service rejects collections above the outstanding balance."
        ))

        filters = QHBoxLayout()
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.level = Dropdown()
        self.level.addItems(["Regional", "State"])
        self.college.currentIndexChanged.connect(self.refresh_summary)
        self.level.currentIndexChanged.connect(self.refresh_summary)
        filters.addWidget(QLabel("College"))
        filters.addWidget(self.college, 3)
        filters.addWidget(QLabel("Competition"))
        filters.addWidget(self.level)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_summary)
        filters.addWidget(refresh)
        pdf = QPushButton("Save receipt PDF")
        pdf.clicked.connect(self.export_receipt)
        filters.addWidget(pdf)
        export = QPushButton("Export CSV")
        export.clicked.connect(self.export_history)
        filters.addWidget(export)
        root.addLayout(filters)

        self.summary = QLabel("Select a college to view fee balances.")
        self.summary.setWordWrap(True)
        self.summary.setObjectName("sectionTitle")
        root.addWidget(self.summary)

        form = QFormLayout()
        self.charge = Dropdown()
        self.charge.addItems(list(self.charge_codes))
        self.amount = QLineEdit()
        self.amount.setPlaceholderText("e.g. 2500.00")
        self.method = Dropdown()
        self.method.addItems(list(PaymentService.METHODS))
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("Transaction / cheque reference (optional)")
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("Notes (optional)")
        form.addRow("Charge", self.charge)
        form.addRow("Amount (₹)", self.amount)
        form.addRow("Payment method", self.method)
        form.addRow("Reference", self.reference)
        form.addRow("Notes", self.notes)
        root.addLayout(form)
        record = QPushButton("Record Payment & Generate Receipt")
        record.setObjectName("primaryButton")
        record.clicked.connect(self.record_payment)
        root.addWidget(record)

        root.addWidget(QLabel("Charge balances"))
        self.balance_table = QTableWidget(0, 4)
        self.balance_table.setHorizontalHeaderLabels(
            ["Charge", "Due (₹)", "Paid (₹)", "Outstanding (₹)"]
        )
        self._configure_table(self.balance_table)
        self.balance_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        root.addWidget(self.balance_table, 1)

        root.addWidget(QLabel("Receipt history"))
        self.receipts_table = QTableWidget(0, 8)
        self.receipts_table.setHorizontalHeaderLabels([
            "Receipt number", "Paid on", "Charge", "Level",
            "Method", "Amount (₹)", "Reference", "Status",
        ])
        self._configure_table(self.receipts_table)
        self.receipts_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.receipts_table.horizontalHeader().setSectionResizeMode(
            6, QHeaderView.ResizeMode.Stretch
        )
        root.addWidget(self.receipts_table, 2)

    @staticmethod
    def _configure_table(table: QTableWidget) -> None:
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)

    def _selected_college_id(self) -> int | None:
        return self.college_ids.get(self.college.currentText())

    def refresh_summary(self, *_args) -> None:
        college_id = self._selected_college_id()
        if college_id is None:
            self.summary.setText("No active colleges are available.")
            self.balance_table.setRowCount(0)
            self.receipts_table.setRowCount(0)
            return
        try:
            with get_connection() as connection:
                summary = PaymentService(connection).college_summary(
                    college_id=college_id,
                    competition_level=self.level.currentText(),
                )
            self.balance_table.setRowCount(len(summary["lines"]))
            for index, line in enumerate(summary["lines"]):
                values = (
                    line["description"], f'{line["due"]:,.2f}',
                    f'{line["paid"]:,.2f}', f'{line["balance"]:,.2f}',
                )
                for column, value in enumerate(values):
                    self.balance_table.setItem(index, column, QTableWidgetItem(str(value)))
            if summary["complete"]:
                self.summary.setText(
                    f'{summary["college_name"]} · {summary["competition_level"]}  |  '
                    f'Due ₹{summary["total_due"]:,.2f}  ·  '
                    f'Paid ₹{summary["total_paid"]:,.2f}  ·  '
                    f'Outstanding ₹{summary["total_balance"]:,.2f}'
                )
            else:
                self.summary.setText(
                    f'{summary["college_name"]} · {summary["competition_level"]}  |  '
                    "Institution contribution cannot be calculated until total student strength is entered."
                )
            payments = summary["payments"]
            self.receipts_table.setRowCount(len(payments))
            for index, row in enumerate(payments):
                values = (
                    row["receipt_number"], row["paid_on"], row["charge_description"],
                    row["level_code"] or "ONE-TIME", row["payment_method"],
                    f'{row["amount_paise"] / 100:,.2f}', row["reference_number"] or "",
                    "Voided" if row.get("is_voided") else "Paid",
                )
                for column, value in enumerate(values):
                    self.receipts_table.setItem(index, column, QTableWidgetItem(str(value)))
        except Exception as exc:
            QMessageBox.critical(self, "Payment summary failed", str(exc))

    def record_payment(self) -> None:
        college_id = self._selected_college_id()
        if college_id is None:
            QMessageBox.warning(self, "Select college", "Select a college first.")
            return
        charge = self.charge_codes[self.charge.currentText()]
        if charge == "STUDENT":
            charge = f"STUDENT_{self.level.currentText().upper()}"
        raw_amount = self.amount.text().strip()
        if not raw_amount:
            QMessageBox.warning(self, "Amount required", "Enter the amount collected.")
            return
        try:
            with get_connection() as connection:
                receipt = PaymentService(connection).record_payment(
                    college_id=college_id,
                    charge_code=charge,
                    level_code=None if charge == "INSTITUTION_CONTRIBUTION" else self.level.currentText(),
                    amount=raw_amount,
                    payment_method=self.method.currentText(),
                    reference_number=self.reference.text(),
                    notes=self.notes.text(),
                )
            self.amount.clear()
            self.reference.clear()
            self.notes.clear()
            self.refresh_summary()
            QMessageBox.information(
                self, "Payment recorded",
                f'Payment saved successfully.\n\nReceipt: {receipt["receipt_number"]}\n'
                f'Amount: ₹{receipt["amount"]:,.2f}\nDate: {receipt["paid_on"]}',
            )
        except Exception as exc:
            QMessageBox.critical(self, "Payment not recorded", str(exc))

    def export_receipt(self):
        from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService

        selected = self.receipts_table.selectionModel().selectedRows()
        if not selected:
            QMessageBox.information(self, "Choose a receipt", "Select a receipt in the history first.")
            return
        number = self.receipts_table.item(selected[0].row(), 0).text()
        path, _ = QFileDialog.getSaveFileName(self, "Save receipt", f"{number}.pdf", "PDF (*.pdf)")
        if not path:
            return
        try:
            with get_connection() as connection:
                receipt = PaymentService(connection).get_receipt(number)
                if not receipt:
                    raise ValueError("Receipt not found. Refresh the history.")
                PaymentReceiptPDFService.export(
                    connection, [receipt], path if path.lower().endswith(".pdf") else path + ".pdf"
                )
        except Exception as exc:
            QMessageBox.critical(self, "Receipt export failed", str(exc))

    def export_history(self) -> None:
        college_id = self._selected_college_id()
        if college_id is None:
            QMessageBox.warning(self, "Select college", "Select a college first.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export payment history",
            f'ipsgm-payments-{self.level.currentText().lower()}.csv',
            "CSV files (*.csv)",
        )
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_payments(
                    college_id=college_id, competition_level=self.level.currentText()
                )
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle)
                writer.writerow([
                    "Receipt Number", "College", "Charge", "Level",
                    "Amount (INR)", "Paid On", "Payment Method",
                    "Reference Number", "Notes", "Status",
                ])
                for row in rows:
                    writer.writerow([
                        row["receipt_number"], row["college_name"],
                        row["charge_description"], row["level_code"] or "ONE-TIME",
                        f'{row["amount_paise"] / 100:.2f}', row["paid_on"],
                        row["payment_method"], row["reference_number"] or "",
                        row["notes"] or "", "Voided" if row["is_voided"] else "Paid",
                    ])
            QMessageBox.information(
                self, "Export complete",
                f"Exported {len(rows)} payment record(s) to:\n{path}",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
