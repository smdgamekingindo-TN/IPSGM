"""Shared single-choice control for the desktop workspaces."""
from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox, QListView, QStyle, QStyledItemDelegate, QToolTip,
)


def _stroke(painter, color, points):
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(color, 1.9, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))


class _ChoiceDelegate(QStyledItemDelegate):
    """Keep the saved choice marked while navigating other rows."""

    def __init__(self, combo):
        super().__init__(combo.view())
        self.combo = combo

    def sizeHint(self, option, index):
        label = str(index.data() or "")
        return QSize(option.fontMetrics.horizontalAdvance(label) + 46,
                     max(34, option.fontMetrics.height() + 14))

    def paint(self, painter, option, index):
        painter.save()
        try:
            palette = option.palette
            checked = index.row() == self.combo.currentIndex()
            active = option.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
            rect = option.rect.adjusted(1, 1, -1, -1)
            if active or checked:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(palette.highlight() if active else palette.alternateBase())
                painter.drawRoundedRect(rect, 6, 6)
            text_rect = rect.adjusted(10, 0, -28, 0)
            label = option.fontMetrics.elidedText(
                str(index.data() or ""), Qt.TextElideMode.ElideRight, text_rect.width()
            )
            painter.setPen(palette.text().color())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
            if checked:
                x, y = rect.right() - 15, rect.center().y()
                accent = "#93C5FD" if palette.base().color().lightness() < 128 else "#2059CE"
                _stroke(painter, QColor(accent), [(x-5, y), (x-2, y+3), (x+5, y-4)])
        finally:
            painter.restore()

    def helpEvent(self, event, view, option, index):
        if self.sizeHint(option, index).width() > option.rect.width():
            QToolTip.showText(event.globalPos(), str(index.data()), view)
            return True
        return super().helpEvent(event, view, option, index)


class Dropdown(QComboBox):
    """Retain native keyboard navigation, type-to-select and item data."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMaxVisibleItems(9)
        menu = QListView()
        menu.setObjectName("dropdownList")
        menu.setMouseTracking(True)
        menu.setUniformItemSizes(True)
        menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setView(menu)
        self.setItemDelegate(_ChoiceDelegate(self))

    def showPopup(self):
        # Let long college and event names expand independently of the form.
        metrics = self.fontMetrics()
        widest = max((metrics.horizontalAdvance(self.itemText(i)) for i in range(self.count())),
                     default=0)
        limit = max(0, self.screen().availableGeometry().width() - 40)
        self.view().setMinimumWidth(min(limit, max(self.width(), widest + 72)))
        super().showPopup()
        self.update()

    def hidePopup(self):
        super().hidePopup()
        self.update()

    def wheelEvent(self, event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        # Paint in logical pixels so the arrow stays sharp at any display scale.
        painter = QPainter(self)
        try:
            opened = self.view().isVisible()
            accent = "#93C5FD" if self.palette().base().color().lightness() < 128 else "#2059CE"
            color = self.palette().placeholderText().color()
            if self.isEnabled() and (opened or self.hasFocus() or self.underMouse()):
                color = QColor(accent)
            x, y = self.width() - 17, self.height() / 2
            offset = -2.5 if opened else 2.5
            _stroke(painter, color, [(x-5, y-offset), (x, y+offset), (x+5, y-offset)])
        finally:
            painter.end()
