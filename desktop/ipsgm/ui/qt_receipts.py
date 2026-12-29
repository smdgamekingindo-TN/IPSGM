"""Search and reprint persisted fee receipts."""
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ipsgm.database.connection import get_connection
from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService
from ipsgm.services.payment_service import PaymentService


class ReceiptHistory(QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Fee receipts · IPSGM")
        self.resize(1050, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "College receipts include all valid payments across levels. "
            "Search and row selection apply only to individual receipts."
        ))
        college_bar = QHBoxLayout()
        self.college = QComboBox()
        self.college.setMinimumContentsLength(20)
        self.college.currentIndexChanged.connect(lambda: self.filter_rows(self.search.text()))
        college_bar.addWidget(self.college, 1)
        self.single = QPushButton("College receipt PDF")
        self.single.clicked.connect(lambda: self.export_colleges(self.college.currentData()))
        college_bar.addWidget(self.single)
        batch = QPushButton("All colleges PDF")
        batch.clicked.connect(lambda: self.export_colleges(None))
        college_bar.addWidget(batch)
        separate = QPushButton("Separate PDFs for all colleges")
        separate.clicked.connect(self.export_separate)
        college_bar.addWidget(separate)
        layout.addLayout(college_bar)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search receipt number, college, PIN, name or status…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        bar.addWidget(self.search)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda: self.reload())
        bar.addWidget(refresh)
        self.save = QPushButton("Save selected as PDF")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.export)
        bar.addWidget(self.save)
        layout.addLayout(bar)
        headers = ("Receipt", "Date", "Status", "Amount (₹)", "Participant", "College",
                   "Competition", "Method", "Fee")
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(
            lambda: self.save.setEnabled(bool(self.table.selectedItems()))
        )
        layout.addWidget(self.table)

    def reload(self, numbers=(), college_id=None):
        self.search.clear()
        self.table.setRowCount(0)
        try:
            with get_connection() as connection:
                rows = PaymentService(connection).list_all_payments()
            self.college.clear()
            self.college.addItem("All colleges · all levels")
            colleges = {row["college_id"]: f'{row["college_code"]} · {row["college_name"]}' for row in rows}
            for key, name in colleges.items():
                self.college.addItem(name, key)
            if numbers:
                paid_ids = {row["college_id"] for row in rows if row["receipt_number"] in numbers}
                college_id = next(iter(paid_ids)) if len(paid_ids) == 1 else None
            self.college.setCurrentIndex(max(0, self.college.findData(college_id)))
            rows.sort(key=lambda row: row["id"], reverse=True)
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                values = (row["receipt_number"], row["paid_on"],
                          "Void" if row["is_voided"] else "Valid",
                          f'{row["amount_paise"]/100:,.2f}', row["participant"] or "—",
                          f'{row["college_code"]} · {row["college_name"]}',
                          row["level_code"] or "Institution", row["payment_method"],
                          row["charge_description"])
                for column, value in enumerate(values):
                    self.table.setItem(index, column, QTableWidgetItem(str(value)))
                self.table.item(index, 0).setData(Qt.ItemDataRole.UserRole, row["college_id"])
                self.table.setRowHidden(index, self.college.currentData() not in (None, row["college_id"]))
                if row["receipt_number"] in numbers:
                    flags = QItemSelectionModel.SelectionFlag
                    self.table.selectionModel().select(
                        self.table.model().index(index, 0), flags.Select | flags.Rows
                    )
            self.table.resizeColumnsToContents()
            self.table.scrollToTop()
        except Exception as exc:
            QMessageBox.critical(self, "Receipt history unavailable", str(exc))

    def filter_rows(self, text):
        self.table.clearSelection()
        college_id = self.college.currentData()
        self.single.setEnabled(college_id is not None)
        query = text.strip().casefold()
        for row in range(self.table.rowCount()):
            match = any(query in self.table.item(row, col).text().casefold()
                        for col in range(self.table.columnCount()))
            key = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.table.setRowHidden(row, not match or college_id not in (None, key))

    def export_separate(self):
        directory = QFileDialog.getExistingDirectory(self, "Choose where to create the receipts folder")
        if not directory:
            return
        try:
            with get_connection() as connection:
                folder = PaymentReceiptPDFService.export_separate(connection, directory)
            QMessageBox.information(self, "College receipts saved", str(folder))
        except ValueError as exc:
            QMessageBox.information(self, "College receipts", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Receipt export failed", str(exc))

    def export_colleges(self, college_id):
        name = "All-colleges" if college_id is None else f"College-{college_id}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Consolidated receipts for all levels", name + "-receipts.pdf", "PDF (*.pdf)"
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            with get_connection() as connection:
                count = PaymentReceiptPDFService.export_colleges(connection, path, college_id)
            QMessageBox.information(self, "College receipts saved", f"Colleges: {count}\n{path}")
        except ValueError as exc:
            QMessageBox.information(self, "College receipts", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Receipt export failed", str(exc))

    def export(self):
        numbers = [self.table.item(idx.row(), 0).text()
                   for idx in self.table.selectionModel().selectedRows()
                   if not self.table.isRowHidden(idx.row())]
        if not numbers:
            return
        name = numbers[0] if len(numbers) == 1 else "IPSGM-fee-receipts"
        path, _ = QFileDialog.getSaveFileName(self, "Save receipts", name + ".pdf", "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            with get_connection() as connection:
                service = PaymentService(connection)
                records = [service.get_receipt(number) for number in numbers]
                if not all(records):
                    raise ValueError("A receipt is unavailable. Refresh and try again.")
                PaymentReceiptPDFService.export(connection, records, path)
            QMessageBox.information(self, "Receipts saved", path)
        except Exception as exc:
            QMessageBox.critical(self, "Receipt export failed", str(exc))
