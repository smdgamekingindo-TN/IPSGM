"""Qt Quick roster using the existing registration model and selection."""
from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt, QUrl
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication, QTableWidget

from ipsgm.ui.qt_motion import motion_enabled


class QuickRoster(QQuickWidget):
    def __init__(self, dialog, table=None):
        super().__init__(dialog)
        self.table = dialog.table if table is None else table
        self.table.setParent(dialog)
        self.table.hide()
        self.anchor = None
        self.setMinimumHeight(180 if table is None else 147)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("qml") / "Roster.qml")))
        self.scene = self.rootObject()
        if not self.scene:
            raise RuntimeError("\n".join(error.toString() for error in self.errors()))
        self.scene.setProperty("workspace", table is not None)
        self.scene.setProperty("multiple", self.table.selectionMode() != self.table.SelectionMode.SingleSelection)
        self.sync_columns()
        self.scene.setProperty("selection", self.table.selectionModel())
        self.scene.setProperty("sourceModel", self.table.model())
        self.scene.choose.connect(self.choose)
        if isinstance(self.table, QTableWidget):
            self.scene.inspect.connect(self.table.cellDoubleClicked.emit)
        self.table.selectionModel().selectionChanged.connect(self.sync_selection)
        self.table.model().rowsRemoved.connect(self.reset_anchor)
        self.table.model().modelReset.connect(self.reset_anchor)
        QApplication.instance().paletteChanged.connect(self.update_theme)
        self.update_theme()

    def wheelEvent(self, event):
        if event.modifiers() == Qt.ShiftModifier and event.angleDelta().y():
            self.scene.scrollAcross(event.pixelDelta().y() or event.angleDelta().y())
            event.accept()
            return
        super().wheelEvent(event)

    def sync_columns(self):
        model = self.table.model()
        columns = range(model.columnCount())
        self.scene.setProperty("titles", [model.headerData(i, Qt.Horizontal) for i in columns])
        self.scene.setProperty("hiddenColumns", [i for i in columns if self.table.isColumnHidden(i)])
        self.scene.refreshLayout()

    def sync_rows(self):
        # Preserve source row numbers for payment and receipt selection.
        hidden = [self.table.isRowHidden(i) for i in range(self.table.model().rowCount())]
        self.scene.setProperty("hiddenRows", hidden)
        self.scene.resetRows()
        self.reset_anchor()

    def update_theme(self, *_):
        self.scene.setProperty("dark", QApplication.palette().window().color().lightness() < 128)
        self.scene.setProperty("motion", motion_enabled())

    def reset_anchor(self, *_):
        self.anchor = None

    def sync_selection(self, *_):
        if not self.table.selectionModel().hasSelection():
            self.reset_anchor()

    def choose(self, row, column, control, shift):
        if not 0 <= row < self.table.model().rowCount() or self.table.isRowHidden(row):
            return
        if self.table.selectionMode() == self.table.SelectionMode.SingleSelection:
            control = shift = False
        flags = QItemSelectionModel.SelectionFlag
        selection = self.table.selectionModel()
        index = self.table.model().index(row, column)
        start = self.anchor if shift and self.anchor is not None else row
        first = self.table.model().index(min(start, row), 0)
        last = self.table.model().index(max(start, row), 0)
        mode = flags.Toggle if control else flags.ClearAndSelect
        selection.setCurrentIndex(index, flags.NoUpdate)
        selection.select(QItemSelection(first, last), mode | flags.Rows)
        self.anchor = start
        if isinstance(self.table, QTableWidget) and not (control or shift):
            self.table.cellClicked.emit(row, column)
