"""Fit windows to the active monitor and reflow toolbars at logical pixel sizes."""
from PySide6.QtCore import QEvent, QObject, QRect, QSize, Qt, QVariantAnimation, QEasingCurve
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QScrollArea, QTableView, QVBoxLayout, QWidget,
)
from ipsgm.ui.qt_motion import motion_enabled


def fit_window(window):
    screen = window.screen().availableGeometry()
    bounds = screen.adjusted(12, 36, -12, -16)
    size = window.size().boundedTo(bounds.size())
    window.resize(size)
    if not window.testAttribute(Qt.WA_Moved):
        window.move(bounds.center()-window.rect().center())
        return
    window.move(max(screen.left()+5, min(window.x(), bounds.right()-size.width())),
                max(screen.top()+5, min(window.y(), bounds.bottom()-size.height()-24)))


class WrapRow(QHBoxLayout):
    """Lay controls out on additional lines, keeping a field with its caption."""

    def hasHeightForWidth(self):
        return True

    def minimumSize(self):
        size = super().minimumSize()
        return QSize(min(size.width(), 300), size.height())

    def heightForWidth(self, width):
        return self._flow(QRect(0, 0, width, 0), False)

    def minimumHeightForWidth(self, width):
        return self.heightForWidth(width)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._flow(rect, True)

    def _flow(self, rect, place):
        left, top, right, bottom = self.getContentsMargins()
        width = max(1, rect.width()-left-right)
        gap = max(self.spacing(), 6)
        groups = []
        for i in range(self.count()):
            item = self.itemAt(i)
            if item.isEmpty() and not item.spacerItem():
                continue
            widget = item.widget()
            base = item.minimumSize().width()
            if isinstance(widget, (QComboBox, QLineEdit)):
                base = max(base, min(185, item.sizeHint().width()))
            elif isinstance(widget, QLabel) and widget.wordWrap():
                base = max(base, min(230, item.sizeHint().width()))
            part = (item, base, self.stretch(i))
            if (isinstance(widget, QComboBox) and groups
                    and isinstance(groups[-1][-1][0].widget(), QLabel)):
                groups[-1].append(part)
            else:
                groups.append([part])
        lines = []
        line = []
        used = 0
        for group in groups:
            amount = sum(v[1]+gap for v in group)
            if line and used+amount-gap > width:
                lines.append(line)
                line, used = [], 0
            line.extend(group)
            used += amount
        if line:
            lines.append(line)
        y = rect.y()+top
        for line in lines:
            spare = max(0, width-sum(v[1] for v in line)-gap*(len(line)-1))
            weight = sum(v[2] for v in line)
            sizes = [base + int(spare*(stretch/weight if weight else 1/len(line)))
                     for item, base, stretch in line]
            height = max(max(item.minimumSize().height(),
                             item.heightForWidth(w) if item.hasHeightForWidth() else item.sizeHint().height())
                         for (item, _, _), w in zip(line, sizes))
            if place:
                x = rect.x()+left
                for (item, _, _), w in zip(line, sizes):
                    item.setGeometry(QRect(x, y, w, height))
                    x += w+gap
            y += height+gap
        return y-rect.y()+bottom-(gap if lines else 0)


class WheelMotion(QObject):
    """Ease discrete mouse wheel steps; leave native touchpad motion alone."""
    def __init__(self, area):
        super().__init__(area)
        self.step = 84
        if isinstance(area, QTableView):
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            area.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            self.step = area.verticalHeader().defaultSectionSize()*3
        self.bar = area.verticalScrollBar()
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(155)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(lambda value: self.bar.setValue(int(value)))
        self.bar.sliderPressed.connect(self.animation.stop)
        self.bar.rangeChanged.connect(self.animation.stop)
        area.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            self.animation.stop()
        if event.type() != QEvent.Type.Wheel:
            return False
        delta = event.angleDelta().y()
        horizontal = self.parent().horizontalScrollBar()
        if event.modifiers() == Qt.ShiftModifier and delta and horizontal.maximum():
            self.animation.stop()
            horizontal.setValue(horizontal.value() - (event.pixelDelta().y() or delta))
            event.accept()
            return True
        if (not motion_enabled() or event.modifiers() or not event.pixelDelta().isNull()
                or not delta or delta % 120):
            self.animation.stop()
            return False
        current = self.bar.value()
        target = self.animation.endValue() if self.animation.state() == QVariantAnimation.State.Running else current
        self.animation.stop()
        if (target-current)*delta > 0:
            target = current
        target = min(self.bar.maximum(), max(0, target - int(delta/120)*self.step))
        if target == current:
            return False
        self.animation.setStartValue(current)
        self.animation.setEndValue(target)
        self.animation.start()
        event.accept()
        return True


class ScrollBody(QScrollArea):
    def __init__(self, content):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setWidget(content)
        self.setMinimumSize(130, 90)
        self.wheel_motion = WheelMotion(self)

    def eventFilter(self, obj, event):
        if obj == self.widget() and event.type() == QEvent.Type.LayoutRequest:
            self.update_height()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_height()

    def update_height(self):
        body = self.widget()
        if not body or not body.layout():
            return
        layout = body.layout()
        width = max(self.viewport().width(), layout.minimumSize().width())
        height = max(layout.minimumSize().height(), layout.minimumHeightForWidth(width))
        if body.minimumHeight() != height:
            body.setMinimumHeight(height)


def prepare_content(content):
    for label in content.findChildren(QLabel):
        if len(label.text()) > 64 and not label.textInteractionFlags() & Qt.TextSelectableByMouse:
            label.setWordWrap(True)
    for combo in content.findChildren(QComboBox):
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(min(12, max(6, combo.minimumContentsLength())))
    for form in content.findChildren(QFormLayout):
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    for table in content.findChildren(QTableView):
        if table.isHidden():
            continue
        table.setMinimumHeight(147)
        table.horizontalHeader().setMinimumSectionSize(78)
        table.setShowGrid(False)
        table.verticalHeader().setDefaultSectionSize(36)
        table.setMouseTracking(True)
        table.wheel_motion = WheelMotion(table)


def fit_dialog(dialog):
    if not dialog.property("fitted"):
        dialog.setProperty("fitted", True)
        dialog.ensurePolished()
        original = dialog.size() if dialog.testAttribute(Qt.WA_Resized) else dialog.sizeHint()
        body = QWidget()
        body.setLayout(dialog.layout())
        prepare_content(body)
        dialog.setMinimumSize(240, 150)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(ScrollBody(body))
        dialog.resize(original.expandedTo(body.minimumSizeHint()))
    fit_window(dialog)


def add_workspace_table(owner, layout, table, stretch):
    """Use the dashboard's renderer while retaining each dialog's data model."""
    ancestor = owner
    while ancestor and not getattr(ancestor, "quick_rosters", False):
        ancestor = ancestor.parentWidget()
    if ancestor is None:
        layout.addWidget(table, stretch)
        return
    from ipsgm.ui.quick_roster import QuickRoster
    table.quick_view = QuickRoster(owner, table)
    layout.addWidget(table.quick_view, stretch)


def context_banner(owner, layout, heading, detail):
    """Return a status updater with the same text in either renderer."""
    if not getattr(owner.parentWidget(), "quick_rosters", False):
        title = QLabel(heading)
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        label = QLabel(detail)
        label.setObjectName("muted")
        layout.addWidget(label)
        return label.setText

    from pathlib import Path
    from PySide6.QtCore import QUrl
    from PySide6.QtQuickWidgets import QQuickWidget

    view = QQuickWidget(owner)
    view.setFixedHeight(78)
    view.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
    view.setClearColor(owner.palette().window().color())
    view.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("qml") / "ContextBanner.qml")))
    view.setAccessibleName(heading)
    layout.addWidget(view)
    scene = view.rootObject()
    scene.setProperty("heading", heading)
    scene.setProperty("dark", owner.palette().window().color().lightness() < 128)
    scene.setProperty("motion", motion_enabled())

    def update(text):
        view.setAccessibleDescription(text)
        scene.setProperty("detail", text)

    update(detail)
    return update
