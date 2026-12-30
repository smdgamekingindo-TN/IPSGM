"""Search and reprint persisted fee receipts."""
from ipsgm.app_settings import meet_level
from ipsgm.ui.qt_responsive import add_workspace_table, WrapRow, fit_window
from PySide6.QtCore import Qt, QItemSelectionModel
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ipsgm.ui.qt_dropdown import Dropdown
from ipsgm.database.connection import get_connection
from ipsgm.services.payment_receipt_pdf_service import PaymentReceiptPDFService
from ipsgm.services.payment_service import PaymentService


class ReceiptHistory(QDialog):
    TYPES = ("Students only", "Combined", "Staff only", "Separate")

    def refresh_data(self):
        query = self.search.text()
        selected = {self.table.item(index.row(), 0).text()
                    for index in self.table.selectionModel().selectedRows()}
        self.reload(selected, college_id=self.college.currentData(), preserve_filter=True)
        self.search.setText(query)

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Fee receipts · IPSGM")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        title = QLabel("Payment Receipt")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel("Choose a college and the participants to include."))
        self.college = Dropdown()
        self.college.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.college.setMinimumContentsLength(35)
        self.college.currentIndexChanged.connect(lambda: self.filter_rows(self.search.text()))
        layout.addWidget(self.college)
        options = WrapRow()
        self.level = Dropdown()
        self.level.addItem(meet_level())
        self.level.setEnabled(False)
        self.kind = Dropdown()
        self.kind.addItems(self.TYPES)
        for label, field in [("Competition", self.level), ("Receipt type", self.kind)]:
            options.addWidget(QLabel(label))
            options.addWidget(field, 1)
        layout.addLayout(options)
        self.institution = QCheckBox("Include institution contribution once per college")
        layout.addWidget(self.institution)
        hint = QLabel("Separate creates one page per paid category. Only the first includes the contribution if selected.")
        hint.setWordWrap(True)
        hint.setVisible(False)
        self.kind.currentTextChanged.connect(lambda kind: hint.setVisible(kind == "Separate"))
        layout.addWidget(hint)
        buttons = WrapRow()
        single = QPushButton("Save one PDF")
        single.setObjectName("primaryButton")
        single.clicked.connect(lambda: self.export_colleges(self.college.currentData()))
        buttons.addWidget(single)
        separate = QPushButton("Save separate PDFs")
        separate.clicked.connect(self.export_separate)
        buttons.addWidget(separate)
        layout.addLayout(buttons)
        details = QPushButton("Individual receipts")
        details.setCheckable(True)
        layout.addWidget(details)
        self.panel = QWidget()
        panel_layout = QVBoxLayout(self.panel)
        layout.addWidget(self.panel)
        self.panel.hide()
        details.toggled.connect(self.toggle_details)
        bar = WrapRow()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search receipt number, college, PIN, name or status…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_rows)
        bar.addWidget(self.search)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda: self.reload(college_id=self.college.currentData()))
        bar.addWidget(refresh)
        self.save = QPushButton("Save selected as PDF")
        self.save.setEnabled(False)
        self.save.clicked.connect(self.export)
        bar.addWidget(self.save)
        panel_layout.addLayout(bar)
        headers = ("Receipt", "Date", "Status", "Amount (₹)", "Participant", "College",
                   "Competition", "Fee")
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(
            lambda: self.save.setEnabled(bool(self.table.selectedItems()))
        )
        add_workspace_table(self, panel_layout, self.table, 1)
        layout.addStretch(1)
        layout.setStretch(layout.indexOf(self.panel), 100)

    def toggle_details(self, visible):
        self.panel.setVisible(visible)
        if visible:
            self.resize(1050, 560)
        else:
            self.resize(490, 300)
        fit_window(self)

    def reload(self, numbers=(), college_id=None, *, preserve_filter=False):
        self.search.clear()
        self.table.setRowCount(0)
        try:
            with get_connection() as connection:
                rows = [row for row in PaymentService(connection).list_all_payments()
                        if not row["is_voided"] and row["level_code"] in (None, "", self.level.currentText().upper())]
            self.college.clear()
            self.college.addItem("All colleges")
            colleges = {row["college_id"]: f'{row["college_code"]} · {row["college_name"]}' for row in rows}
            for key, name in colleges.items():
                self.college.addItem(name, key)
            if numbers and not preserve_filter:
                paid_ids = {row["college_id"] for row in rows if row["receipt_number"] in numbers}
                college_id = next(iter(paid_ids)) if len(paid_ids) == 1 else None
            if college_id is not None and college_id not in colleges:
                self.college.addItem("Selected college · no payments", college_id)
            self.college.setCurrentIndex(max(0, self.college.findData(college_id)))
            rows.sort(key=lambda row: row["id"], reverse=True)
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                values = (row["receipt_number"], row["paid_on"],
                          "Void" if row["is_voided"] else "Valid",
                          f'{row["amount_paise"]/100:,.2f}', row["participant"] or "—",
                          f'{row["college_code"]} · {row["college_name"]}',
                          row["level_code"] or "Institution",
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
            if hasattr(self.table, "quick_view"):
                self.table.quick_view.sync_rows()
            self.table.resizeColumnsToContents()
            self.table.scrollToTop()
            if self.panel.isHidden():
                self.resize(490, 300)
            fit_window(self)
        except Exception as exc:
            QMessageBox.critical(self, "Receipt history unavailable", str(exc))

    def filter_rows(self, text):
        self.table.clearSelection()
        college_id = self.college.currentData()
        query = text.strip().casefold()
        for row in range(self.table.rowCount()):
            match = any(query in self.table.item(row, col).text().casefold()
                        for col in range(self.table.columnCount()))
            key = self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            self.table.setRowHidden(row, not match or college_id not in (None, key))

        if hasattr(self.table, "quick_view"):
            self.table.quick_view.sync_rows()

    def options(self):
        return dict(level=self.level.currentText(), kind=self.kind.currentText(),
                    include_institution=self.institution.isChecked())

    def export_separate(self):
        directory = QFileDialog.getExistingDirectory(self, "Choose where to create the receipts folder")
        if not directory:
            return
        try:
            with get_connection() as connection:
                folder = PaymentReceiptPDFService.export_separate(
                    connection, directory, self.college.currentData(), **self.options())
            QMessageBox.information(self, "College receipts saved", str(folder))
        except ValueError as exc:
            QMessageBox.information(self, "College receipts", str(exc))
        except Exception as exc:
            QMessageBox.critical(self, "Receipt export failed", str(exc))

    def export_colleges(self, college_id):
        name = "All-colleges" if college_id is None else f"College-{college_id}"
        name += f"-{self.level.currentText()}-{self.kind.currentText()}"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save fee receipts", name + "-receipts.pdf", "PDF (*.pdf)"
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            with get_connection() as connection:
                count = PaymentReceiptPDFService.export_colleges(
                    connection, path, college_id, **self.options())
            QMessageBox.information(self, "College receipts saved", f"Receipts: {count}\n{path}")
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
