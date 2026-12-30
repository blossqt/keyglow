"""An interactive view of the mouse. Only load frames the user actually turns to."""
from __future__ import annotations

from functools import cache
from math import atan2, cos, degrees, exp, hypot, radians, sin, tau
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QResource, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QQuaternion, QRadialGradient, QVector2D, QVector3D
from PySide6.QtWidgets import QWidget

from . import theme

MODELS = {
    'LAMZU Maya X': 'maya-x',
    'LAMZU Maya X V2': 'maya-x-v2',
    'ATK VXE R1 S': 'r1-s',
    'Endgame Gear OP1 8K': 'op1-8k',
    'Endgame Gear OP1 RGB': 'op1-rgb',
}
# Views per latitude, south to north. Fewer are needed near the poles.
ROWS = (1, 8, 12, 20, 24, 28, 32, 32, 36, 36, 36, 32, 32, 28, 24, 20, 12, 8, 1)
SIZE = 360          # the pictures are 640 px, so they stay sharp on a scaled display


@cache
def _register() -> bool:
    return QResource.registerResource(str(Path(__file__).with_name('mice.rcc')))


class MousePreview(QWidget):
    """Free rotation using pre-rendered views. Never sends any input to the mouse."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(SIZE, SIZE)
        self.setCursor(Qt.OpenHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleDescription('Use the arrow keys to rotate. Press Home to reset.')
        self.model = ''
        self._roll = 0.
        self._frame = -1
        self._image = QPixmap()
        self._last_pos = None
        self._speed = QVector2D()
        self._last = 0.
        self._coast = QTimer(self)
        self._coast.setInterval(16)
        self._coast.timeout.connect(self._tick)
        self.hide()

    def show_model(self, name: str) -> bool:
        model = MODELS.get(name, '')
        if model != self.model:
            self._stop()
            self.model = model
            self._frame = -1
            self._image = QPixmap()
            self.setAccessibleName(f'Rotate {name}' if model else '')
            if model and _register():
                self._reset()
            self.setVisible(not self._image.isNull())
        return not self._image.isNull()

    def _reset(self):
        a = radians(-40)
        self._right = QVector3D(sin(a), cos(a), 0)
        self._eye = QVector3D(-cos(a)**2, sin(a)*cos(a), -sin(a))
        self._up = QVector3D.crossProduct(self._right, self._eye)
        self._display()

    def _turn(self, delta):
        # Move the camera opposite the drag. Keeping the entire basis lets the
        # model roll through either pole without flipping the drag direction.
        axis = self._up * delta.x() + self._right * delta.y()
        turn = QQuaternion.fromAxisAndAngle(axis.normalized(), delta.length())
        self._right = turn.rotatedVector(self._right).normalized()
        self._eye = turn.rotatedVector(self._eye).normalized()
        self._up = QVector3D.crossProduct(self._right, self._eye).normalized()
        self._right = QVector3D.crossProduct(self._eye, self._up)
        self._display()

    def _display(self):
        eye = self._eye
        row = 9 + round(degrees(atan2(eye.z(), hypot(eye.x(), eye.y()))) / 10)
        count = ROWS[row]
        azimuth = atan2(eye.y(), -eye.x())
        col = round(azimuth * count / tau) % count
        # Resolve screen roll relative to the selected camera, including the
        # two poles where a single top or bottom render covers every heading.
        a = col * tau / count
        horizontal = QVector3D(sin(a), cos(a), 0)
        self._roll = degrees(atan2(-QVector3D.dotProduct(horizontal, self._up),
                                   QVector3D.dotProduct(horizontal, self._right)))
        if (row, col) != self._frame:
            image = QPixmap(f':/keyglow/mice/{self.model}-{row}-{col}.webp')
            if not image.isNull():
                self._image = image
                self._frame = row, col
        self.update()

    def _stop(self):
        self._coast.stop()
        self._speed = QVector2D()
        self._last_pos = None
        self.setCursor(Qt.OpenHandCursor)

    def hideEvent(self, event):
        self._stop()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self._stop()
        self.setCursor(Qt.ClosedHandCursor)
        self._last_pos = event.position()
        self._last = monotonic()

    def mouseMoveEvent(self, event):
        if self._last_pos is None:
            return
        now = monotonic()
        movement = QVector2D(event.position() - self._last_pos)
        self._last_pos = event.position()
        delta = movement * (180 / self.width())
        dt = max(.004, now - self._last)
        self._last = now
        speed = delta / dt
        if speed.length() > 680:
            speed = speed.normalized() * 680
        self._speed = self._speed * .4 + speed * .6
        self._turn(delta)

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self._last_pos is None:
            return super().mouseReleaseEvent(event)
        now = monotonic()
        self._last_pos = None
        self.setCursor(Qt.OpenHandCursor)
        if now - self._last < .1 and self._speed.length() > 24 and theme.motion_on():
            self._last = now
            self._coast.start()

    def _tick(self):
        now = monotonic()
        decay = exp(-6 * (now - self._last))
        self._last = now
        self._turn(self._speed * (1 - decay) / 6)
        self._speed *= decay
        if self._speed.length() < 12 or not theme.motion_on():
            self._stop()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._stop()
            self._reset()

    def keyPressEvent(self, event):
        steps = {Qt.Key_Left: (-12, 0), Qt.Key_Right: (12, 0),
                 Qt.Key_Up: (0, -12), Qt.Key_Down: (0, 12)}
        if event.key() == Qt.Key_Home:
            self._stop()
            self._reset()
        elif event.key() in steps:
            self._stop()
            self._turn(QVector2D(*steps[event.key()]))
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        dark = theme.is_dark()
        halo = QRadialGradient(self.rect().center(), self.width() / 2)
        halo.setColorAt(0, QColor(255, 244, 249, 75) if dark else QColor(73, 49, 67, 42))
        halo.setColorAt(1, Qt.transparent)
        painter.fillRect(self.rect(), halo)
        painter.save()
        painter.translate(self.width()/2, self.height()/2)
        painter.rotate(self._roll)
        painter.drawPixmap(-SIZE // 2, -SIZE // 2, SIZE, SIZE, self._image)
        painter.restore()
        if self.hasFocus() and self._last_pos is None:
            painter.setPen(QPen(theme.colors().edge, 2))
            painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 10, 10)
