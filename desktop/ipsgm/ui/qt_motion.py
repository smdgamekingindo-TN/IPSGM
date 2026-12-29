"""Small, non-blocking transitions for the Qt workspace."""
from PySide6.QtCore import QEasingCurve, QPointF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QPushButton, QWidget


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
