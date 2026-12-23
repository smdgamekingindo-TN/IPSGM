"""PySide6 fee collection workspace."""
from __future__ import annotations

import csv

from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.college_service import CollegeService
from ipsgm.services.payment_service import PaymentService
from ipsgm.ui.qt_dropdown import Dropdown


class QtPaymentManagementDialog(QDialog):
    """Collect college fees using automatically fetched balances."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Fee Collection & Receipts · IPSGM")
        self.resize(980, 500)
        self.setMinimumSize(760, 420)
        self.colleges = CollegeService().list_colleges()
        self.college_ids = {
            f'{row["college_code"]} · {row["name"]}': int(row["id"])
            for row in self.colleges
        }
        self._summary_lines: list[dict] = []
        self._payments: list[dict] = []
        self._build()
        self._update_payment_method()
        self.refresh_summary()

    def _build(self) -> None:
        root = QVBoxLayout(self)
        title = QLabel("Fee Collection & Receipts")
        title.setObjectName("sectionTitle")
        root.addWidget(title)
        root.addWidget(QLabel(
            "Select a college and competition level to automatically fetch the total paid and "
            "remaining amounts."
        ))

        filters = QHBoxLayout()
        self.college = Dropdown()
        self.college.addItems(list(self.college_ids))
        self.level = Dropdown()
        self.level.addItems(["Regional", "State"])
        self.college.currentIndexChanged.connect(self.refresh_summary)
        self.level.currentIndexChanged.connect(self.refresh_summary)
        filters.addWidget(QLabel("College"))
        filters.addWidget(self.college, 2)
        filters.addWidget(QLabel("Competition"))
        filters.addWidget(self.level, 1)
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

        self.form = QFormLayout()
        self.paid_amount = QLineEdit()
        self.paid_amount.setReadOnly(True)
        self.amount = QLineEdit()
        self.amount.setReadOnly(True)
        self.method = Dropdown()
        self.method.addItems(list(PaymentService.METHODS))
        self.method.currentIndexChanged.connect(self._update_payment_method)
        self.transaction_id = QLineEdit()
        self.transaction_id.setPlaceholderText("Enter UPI transaction ID")
        self.form.addRow("Total paid (₹)", self.paid_amount)
        self.form.addRow("Remaining amount (₹)", self.amount)
        self.form.addRow("Payment method", self.method)
        self.form.addRow("Transaction ID", self.transaction_id)
        root.addLayout(self.form)

        record = QPushButton("Record Payment & Generate Receipt")
        record.setObjectName("primaryButton")
        record.clicked.connect(self.record_payment)
        root.addWidget(record)
        root.addStretch(1)

    def _selected_college_id(self) -> int | None:
        return self.college_ids.get(self.college.currentText())

    def _update_payment_method(self, *_args) -> None:
        is_upi = self.method.currentText().strip().upper() == "UPI"
        self.form.setRowVisible(self.transaction_id, is_upi)
        if not is_upi:
            self.transaction_id.clear()

    def refresh_summary(self, *_args) -> None:
        college_id = self._selected_college_id()
        if college_id is None:
            self.summary.setText("No active colleges are available.")
            self._summary_lines = []
            self._payments = []
            self.paid_amount.setText("0.00")
            self.amount.setText("0.00")
            return
        try:
            with get_connection() as connection:
                summary = PaymentService(connection).college_summary(
                    college_id=college_id,
                    competition_level=self.level.currentText(),
                )
            self._summary_lines = summary["lines"]
            self._payments = summary["payments"]
            self.paid_amount.setText(f'{summary["total_paid"]:.2f}')
            self.amount.setText(f'{summary["total_balance"]:.2f}')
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
        except Exception as exc:
            QMessageBox.critical(self, "Payment summary failed", str(exc))

    def record_payment(self) -> None:
        college_id = self._selected_college_id()
        if college_id is None:
            QMessageBox.warning(self, "Select college", "Select a college first.")
            return
        outstanding = [line for line in self._summary_lines if float(line["balance"]) > 0]
        if not outstanding:
            QMessageBox.warning(self, "Nothing to pay", "There is no remaining amount for this college.")
            return
        is_upi = self.method.currentText().strip().upper() == "UPI"
        transaction_id = self.transaction_id.text().strip() if is_upi else ""
        try:
            receipts = []
            total = 0.0
            with get_connection() as connection:
                service = PaymentService(connection)
                for line in outstanding:
                    code = line["charge_code"]
                    receipt = service.record_payment(
                        college_id=college_id,
                        charge_code=code,
                        level_code=None if code == "INSTITUTION_CONTRIBUTION" else self.level.currentText(),
                        amount=f'{line["balance"]:.2f}',
                        payment_method=self.method.currentText(),
                        reference_number=transaction_id,
                    )
                    receipts.append(receipt)
                    total += float(receipt["amount"])
            self.transaction_id.clear()
            self.refresh_summary()
            numbers = ", ".join(r["receipt_number"] for r in receipts)
            QMessageBox.information(
                self, "Payment recorded",
                f'Payment saved successfully.\n\nReceipt(s): {numbers}\n'
                f'Total amount: ₹{total:,.2f}\nDate: {receipts[0]["paid_on"]}',
            )
        except Exception as exc:
            QMessageBox.critical(self, "Payment not recorded", str(exc))

    def export_receipt(self):
        from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService

        if not self._payments:
            QMessageBox.information(self, "No receipts", "No receipts are available for the selected college.")
            return
        number = self._payments[0]["receipt_number"]
        path, _ = QFileDialog.getSaveFileName(self, "Save receipt", f"{number}.pdf", "PDF (*.pdf)")
        if not path:
            return
        try:
            with get_connection() as connection:
                receipt = PaymentService(connection).get_receipt(number)
                if not receipt:
                    raise ValueError("Receipt not found. Refresh and try again.")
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
