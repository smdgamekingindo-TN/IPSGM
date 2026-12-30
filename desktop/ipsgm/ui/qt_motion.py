"""Small, non-blocking transitions for the Qt workspace."""
from PySide6.QtCore import QEasingCurve, QPointF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea, QWidget


def motion_enabled():
    return QApplication.instance().property("animations") is not False


class NavigationButton(QPushButton):
    """Draw a sliding lane marker without shifting text or the click target."""

    def __init__(self, icon, label):
        super().__init__(icon, label)
        self.setObjectName("navButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(155)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.valueChanged.connect(lambda _: self.update())

    def highlight(self, target):
        self.motion.stop()
        self.motion.setStartValue(float(self.motion.currentValue() or 0))
        self.motion.setEndValue(float(target))
        self.motion.setDuration(155 if motion_enabled() else 0)
        self.motion.start()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.highlight(1)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.highlight(0)

    def paintEvent(self, event):
        super().paintEvent(event)
        length = float(self.motion.currentValue() or 0) * (self.height() - 14)
        if length > 0:
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor("#56E1CC"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(QPointF(2, (self.height()-length)/2), QPointF(2, (self.height()+length)/2))


class MeetBanner(QWidget):
    """A finish-line motif that sweeps once when the dashboard reloads."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(104)
        self.sweep = QVariantAnimation(self)
        self.sweep.setStartValue(0.0)
        self.sweep.setEndValue(1.0)
        self.sweep.setDuration(720)
        self.sweep.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.sweep.valueChanged.connect(lambda _: self.update())

    def animate(self):
        if motion_enabled():
            self.sweep.stop()
            self.sweep.start()

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            outline = QPainterPath()
            outline.addRoundedRect(0, 0, w, h, 16, 16)
            p.setClipPath(outline)
            sky = QLinearGradient(0, 0, w, h)
            sky.setColorAt(0, "#122D52")
            sky.setColorAt(0.65, "#1756A4")
            sky.setColorAt(1, "#127E91")
            p.fillPath(outline, sky)
            for lane in range(8):
                offset = lane * 17
                path = QPainterPath(QPointF(w*.28+offset, h+15))
                path.cubicTo(w*.51+offset, h-5, w*.42+offset, -12, w*.72+offset, -10)
                p.setPen(QPen(QColor(172, 227, 255, 55), 1.5))
                p.drawPath(path)
                if lane in (1, 4):
                    progress = float(self.sweep.currentValue() or 0)
                    if 0 < progress < 1:
                        p.setPen(QPen(QColor("#8EF4E9"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                        p.drawLine(path.pointAtPercent(max(0, progress-.04)), path.pointAtPercent(progress))


class SlidingEditor(QWidget):
    """Reveal a registration form without rebuilding fields or losing focus."""
    def __init__(self, panel, toolbar, title):
        super().__init__()
        from PySide6.QtWidgets import QVBoxLayout, QSizePolicy
        self.panel = panel
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(panel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.toggle = QPushButton(title)
        self.toggle.setObjectName("statusFilter")
        self.toggle.setCheckable(True)
        self.toggle.setAutoDefault(False)
        toolbar.addWidget(self.toggle)
        self.motion = QVariantAnimation(self)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.setDuration(220)
        self.motion.valueChanged.connect(self.setFixedHeight)
        self.motion.finished.connect(self.finish)
        self.toggle.toggled.connect(self.slide)
        self.setFixedHeight(0)
        self.panel.hide()

    def expanded_height(self):
        return max(self.panel.sizeHint().height(), self.panel.heightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if (event.oldSize().width() != self.width() and self.toggle.isChecked()
                and self.motion.state() == QVariantAnimation.State.Stopped):
            self.setFixedHeight(self.expanded_height())

    def slide(self, opened):
        self.motion.stop()
        self.panel.show()
        self.panel.setEnabled(opened)
        target = self.expanded_height() if opened else 0
        if not motion_enabled() or not self.isVisible():
            self.finish()
            return
        self.motion.setStartValue(self.height())
        self.motion.setEndValue(target)
        self.motion.start()

    def finish(self):
        opened = self.toggle.isChecked()
        self.panel.setVisible(opened)
        self.setFixedHeight(self.expanded_height() if opened else 0)

        if opened and self.isVisible():
            # Let the form's new height propagate to the scroll range first.
            QTimer.singleShot(0, self, self.ensure_visible)

    def ensure_visible(self):
        area = self.parentWidget()
        while area and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area and self.isVisible() and self.toggle.isChecked():
            area.ensureWidgetVisible(self, 0, 6)

    def reveal(self):
        self.toggle.setChecked(True)


class WorkspaceAccent(QWidget):
    """A short entrance accent that leaves the workspace interactive."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(3)
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.setDuration(360)
        self.motion.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.motion.valueChanged.connect(lambda _: self.update())

    def showEvent(self, event):
        super().showEvent(event)
        self.motion.stop()
        if motion_enabled():
            self.motion.start()
        else:
            self.motion.setCurrentTime(self.motion.duration())

    def paintEvent(self, event):
        painter = QPainter(self)
        gradient = QLinearGradient(0, 0, self.width(), 0)
        gradient.setColorAt(0, QColor("#265ee0"))
        gradient.setColorAt(1, QColor("#34cdaa"))
        painter.fillRect(0, 0, int(self.width()*self.motion.currentValue()), self.height(), gradient)
        painter.end()
