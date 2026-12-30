"""An interactive view of the mouse. Only load frames the user actually turns to."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from functools import cache
from math import atan2, cos, degrees, exp, hypot, radians, sin, tau
from pathlib import Path
from time import monotonic, perf_counter

from PySide6.QtCore import QResource, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform, QQuaternion, QRadialGradient, QVector2D, QVector3D
from PySide6.QtWidgets import QWidget

from . import anim, theme
from .solidmouse import Solid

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
LIT = {'op1-rgb'}   # models that also have pictures of their light: grey, black where there is none
DEFAULT_LIGHT = (150, 235, 245)     # the maker's cyan-white, when nothing else is known
BREATH_S = 4.0      # one rise and fall
CYCLE_S = 8.0       # once round the colours


KEPT = 16           # decoded views kept while turning, 1.6 MB each
KEPT_LIT = 8        # the same with the light, 4.9 MB each
BODY = (.22, .42, .14)      # half the mouse's width, length and height, as parts of the picture
FADE_S = .09        # one view melting into the next while turning
FADE_TURN = cos(radians(25))        # a view drawn from further away than this would show as a ghost


@cache
def _decoder() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(1, 'keyglow-mouse-view')


@cache
def _starter() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(1, 'keyglow-mouse-3d')


def _basis(row, col):
    """The camera a view was drawn from: right, up, towards the mouse's middle."""
    a, tilt = col * tau / ROWS[row], radians((row - 9) * 10)
    right = QVector3D(sin(a), cos(a), 0)
    eye = QVector3D(-cos(a) * cos(tilt), sin(a) * cos(tilt), sin(tilt))
    return right, QVector3D.crossProduct(right, eye), eye


def _start_view():
    a = radians(-40)
    right, eye = QVector3D(sin(a), cos(a), 0), QVector3D(-cos(a)**2, sin(a)*cos(a), -sin(a))
    return right, QVector3D.crossProduct(right, eye), eye


@cache
def _slope(row, col):
    """How much nearer the mouse's surface gets across a view: per x, per y."""
    right, up, eye = _basis(row, col)
    points = []
    for i in range(1, 12):
        for j in range(24):
            z, a = cos(i * tau / 24), j * tau / 24
            ring = sin(i * tau / 24)
            n = QVector3D(ring * cos(a), ring * sin(a), z)
            at = QVector3D(n.x() * BODY[0], n.y() * BODY[1], n.z() * BODY[2])
            out = QVector3D(n.x() / BODY[0], n.y() / BODY[1], n.z() / BODY[2])
            if QVector3D.dotProduct(out, eye) > 0:
                points.append([QVector3D.dotProduct(at, v) for v in (right, up, eye)])
    x, y, d = (sum(p[k] for p in points) / len(points) for k in range(3))
    xx = sum((p[0] - x) ** 2 for p in points)
    yy = sum((p[1] - y) ** 2 for p in points)
    xy = sum((p[0] - x) * (p[1] - y) for p in points)
    xd = sum((p[0] - x) * (p[2] - d) for p in points)
    yd = sum((p[1] - y) * (p[2] - d) for p in points)
    det = xx * yy - xy * xy
    return (xd * yy - yd * xy) / det, (yd * xx - xd * xy) / det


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
        self._old = None                # the view before this one, while it fades: (picture, frame, when)
        self._frame = -1
        self._image = QPixmap()
        self._views = {}                # views decoded or on their way: (row, column) -> Future
        self._base = QImage()           # the mouse unlit
        self._solid = None              # the mouse drawn live, once the graphics card is ready
        self._starting = None           # Future of the above
        self._starter = QTimer(self, interval=30)
        self._starter.timeout.connect(self._started)
        self._live = QPixmap()          # the mouse drawn live, and what for
        self._shown = None
        self._lamp = None               # its light in this view: (grey, the hot middle of it)
        self._colour, self._brightness, self._effect = DEFAULT_LIGHT, 1.0, 'solid'
        self._since = 0.
        self._moved = False             # the picture was made part-way through an effect
        self._last_pos = None
        self._speed = QVector2D()
        self._last = 0.
        self._coast = QTimer(self)
        self._coast.setTimerType(Qt.PreciseTimer)
        self._coast.timeout.connect(self._tick)
        self._fade = QTimer(self, singleShot=True, interval=16, timerType=Qt.PreciseTimer)
        self._fade.timeout.connect(self.update)
        self._clock = anim.Clock(self, self._moving, self._compose_again, active_ms=83, battery_ms=125)
        self.hide()

    def show_model(self, name: str) -> bool:
        model = MODELS.get(name, '')
        if model != self.model:
            self._stop()
            self._flatten()
            self.model = model
            self._frame = -1
            self._image = QPixmap()
            self._base, self._lamp = QImage(), None
            self._forget()
            self.setAccessibleName(f'Rotate {name}' if model else '')
            if model and _register():
                self._reset()
            self.setVisible(not self._image.isNull())
            self._raise()
            self._clock.sync()
        return not self._image.isNull()

    # --- drawn live ---------------------------------------------------------------------------

    def _raise(self):
        """Starts drawing the mouse live. The pictures show until it is ready, and if it cannot start."""
        if self.isVisible() and not self._solid and not self._starting and Solid.has(self.model):
            self._starting = _starter().submit(Solid, self.model, _start_view())
            self._starter.start()

    def _started(self):
        if not self._starting.done():
            return
        self._starter.stop()
        starting, self._starting = self._starting, None
        if starting.exception() is None:
            self._solid = starting.result()
            self._forget()
            self._clock.sync()
            self.update()

    def _flatten(self):
        """Back to the pictures; the graphics card lets go of the mouse."""
        self._starter.stop()
        if self._starting and not self._starting.cancel():
            self._starting.add_done_callback(lambda made: made.exception() or made.result().close())
        self._starting = None
        if self._solid:
            self._solid.close()
            self._frame = -1        # the picture may be from before a turn or a change of light
        self._solid = self._shown = None
        self._live = QPixmap()

    def _draw_live(self) -> bool:
        """Draws the mouse as the camera sees it now. False if the graphics card gave up."""
        size = round(self.width() * self.devicePixelRatioF())
        colour, level = self._shade() if self.model in LIT else (None, 0.)
        wanted = self._right, self._up, self._eye, size, colour or (0, 0, 0), level if colour else 0.
        if wanted != self._shown:
            try:
                picture = self._solid.draw(*wanted)
            except OSError:
                self._flatten()
                self._display()
                return False
            self._live, self._shown = QPixmap.fromImage(picture), wanted
        return True

    def _reset(self):
        self._right, self._up, self._eye = _start_view()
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
        if self._solid:
            return self.update()
        eye = self._eye
        row = 9 + round(degrees(atan2(eye.z(), hypot(eye.x(), eye.y()))) / 10)
        count = ROWS[row]
        azimuth = atan2(eye.y(), -eye.x())
        col = round(azimuth * count / tau) % count
        if (row, col) != self._frame:
            base, lamp = self._view(row, col)
            if not base.isNull():
                turning = self._last_pos is not None or self._coast.isActive()
                near = turning and self._frame != -1 and QVector3D.dotProduct(_basis(*self._frame)[2], eye) > FADE_TURN
                self._old = (self._image, self._frame, perf_counter()) if near and theme.motion_on() else None
                self._base, self._lamp = base, lamp
                self._frame = row, col
                self._compose()
        self.update()

    def _view(self, row, col):
        """A view and its light, decoded beforehand if the mouse was turning its way; and asks for its neighbours."""
        ready = self._views.pop((row, col), None)
        if ready is None or ready.cancel():     # not begun: sooner done here than behind the others
            ready = Future()
            ready.set_result(self._decode(self._load, self.model, row, col))
        view = ready.result()
        if self._last_pos is not None or self._coast.isActive():
            around = [(row, (col + 1) % ROWS[row]), (row, (col - 1) % ROWS[row])]
            for other in (row + 1, row - 1):
                if 0 <= other < len(ROWS):
                    around.append((other, round(col * ROWS[other] / ROWS[row]) % ROWS[other]))
            for key in [k for k, v in self._views.items() if k not in around and v.cancel()]:
                del self._views[key]            # turned past before it was begun
            self._views[row, col] = ready
            for key in around:
                self._views[key] = self._views.pop(key, None) or _decoder().submit(
                    self._decode, self._load, self.model, *key)
            while len(self._views) > (KEPT_LIT if self.model in LIT else KEPT):
                self._views.pop(next(iter(self._views))).cancel()
        return view

    def _forget(self):
        for view in self._views.values():
            view.cancel()
        self._views.clear()
        self._old = None

    def _between(self, frame) -> QTransform:
        """Bends the drawn view the last few degrees to where the camera really is."""
        right, up, eye = _basis(*frame)
        sx, sy = _slope(*frame)
        (a, b), (c, d) = ((QVector3D.dotProduct(axis, right) + QVector3D.dotProduct(axis, eye) * sx,
                           QVector3D.dotProduct(axis, up) + QVector3D.dotProduct(axis, eye) * sy)
                          for axis in (self._right, self._up))
        return QTransform(a, -c, -b, d, 0, 0)       # the screen's y points down

    # --- the light --------------------------------------------------------------------------

    def set_light(self, colour, brightness: float = 1.0, effect: str = 'solid') -> None:
        """How the mouse is lit: colour (r, g, b) or None for off, brightness 0 to 1, and
        'solid', 'breathing', 'cycle' or 'off'. Models without a light ignore it."""
        colour = None if colour is None or effect == 'off' else tuple(colour)
        light = colour, max(0., min(1., float(brightness))), effect
        if light == (self._colour, self._brightness, self._effect):
            return
        if effect != self._effect:
            self._since = monotonic() if effect in ('breathing', 'cycle') else 0.
        self._colour, self._brightness, self._effect = light
        self._compose_again()
        self._clock.sync()

    @staticmethod
    def _load(name: str) -> QImage:
        return QImage(f':/keyglow/mice/{name}.webp')

    @classmethod
    def _decode(cls, load, model, row, col):
        """A view's picture and its light. Runs on either thread, so it touches no widget."""
        base = load(f'{model}-{row}-{col}')
        return base, cls._lamp_for(load, model, row, col, base.size())

    @staticmethod
    def _lamp_for(load, model, row, col, size):
        if model not in LIT:
            return None
        grey = load(f'{model}-light-{row}-{col}')
        if grey.isNull():
            return None
        grey = grey.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        grey = grey.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        core = grey.copy()      # grey to the fourth: only the brightest parts stay, and turn white
        for _ in range(2):
            painter = QPainter(core)
            painter.setCompositionMode(QPainter.CompositionMode_Multiply)
            painter.drawImage(0, 0, core.copy())
            painter.end()
        return grey, core

    def _moving(self) -> bool:
        lit = self.model in LIT if self._solid else self._lamp is not None
        moving = (lit and self._colour is not None and self._brightness > 0
                  and self._effect in ('breathing', 'cycle') and theme.motion_on())
        if self._moved and not moving:      # animations went off: back to the still picture
            self._moved = False
            QTimer.singleShot(0, self, self._compose_again)
        return moving

    def _shade(self):
        """The colour and strength of the light now; a still picture when nothing may move."""
        colour, level = self._colour, self._brightness
        self._moved = colour is not None and level > 0 and self._effect in ('breathing', 'cycle') \
            and theme.motion_on()
        if self._moved:
            turns = monotonic() - self._since
            if self._effect == 'breathing':
                level *= .15 + .85 * (1 + cos(tau * turns / BREATH_S)) / 2
            else:
                colour = QColor.fromHsvF(turns / CYCLE_S % 1, .9, 1).getRgb()[:3]
        return colour, level

    def _compose(self):
        """The picture to paint: made once per view or change of light, never while painting."""
        picture = self._base
        colour, level = self._shade() if self._lamp is not None else (None, 0.)
        if colour is not None and level > 0:
            grey, core = self._lamp
            light = grey.copy()
            painter = QPainter(light)
            painter.setCompositionMode(QPainter.CompositionMode_Multiply)
            painter.fillRect(light.rect(), QColor(*colour))
            painter.setCompositionMode(QPainter.CompositionMode_Screen)
            painter.setOpacity(max(colour) / 255)       # a dark colour has no white middle
            painter.drawImage(0, 0, core)
            painter.end()
            lit = picture.convertToFormat(QImage.Format_RGB32)     # its colours without the alpha
            painter = QPainter(lit)
            painter.setCompositionMode(QPainter.CompositionMode_Screen)
            painter.setOpacity(level)
            painter.drawImage(0, 0, light)
            painter.end()
            lit = lit.convertToFormat(QImage.Format_ARGB32_Premultiplied)
            painter = QPainter(lit)                                # and the alpha of the mouse again
            painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            painter.drawImage(0, 0, self._base)
            painter.end()
            picture = lit
        self._image = QPixmap.fromImage(picture)

    def _compose_again(self):
        if self._solid:
            return self.update()
        if not self._base.isNull():
            self._compose()
            self.update()

    def _stop(self):
        self._coast.stop()
        self._speed = QVector2D()
        self._last_pos = None
        self.setCursor(Qt.OpenHandCursor)

    def showEvent(self, event):
        super().showEvent(event)
        self._clock.sync()
        self._raise()

    def hideEvent(self, event):
        self._stop()
        self._clock.stop()
        self._forget()
        if self._solid:
            self._flatten()
            self._display()         # the picture to show first next time
        self._flatten()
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
            hz = 60 if anim.on_battery() else max(60, min(240, self.screen().refreshRate()))
            self._coast.start(int(1000 / hz))

    def _tick(self):
        now = monotonic()
        decay = exp(-4 * (now - self._last))
        self._last = now
        self._turn(self._speed * (1 - decay) / 4)
        self._speed *= decay
        if self._speed.length() < 3 or not theme.motion_on():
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

    def _draw(self, painter, picture, frame):
        if picture.isNull():
            return
        painter.save()
        painter.translate(self.width()/2, self.height()/2)
        painter.setTransform(self._between(frame), True)
        painter.drawPixmap(-SIZE // 2, -SIZE // 2, SIZE, SIZE, picture)
        painter.restore()

    def paintEvent(self, event):
        self._clock.wake()
        live = self._solid is not None and self._draw_live()     # before the painter opens: it can fail
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        dark = theme.is_dark()
        halo = QRadialGradient(self.rect().center(), self.width() / 2)
        halo.setColorAt(0, QColor(255, 244, 249, 75) if dark else QColor(73, 49, 67, 42))
        halo.setColorAt(1, Qt.transparent)
        painter.fillRect(self.rect(), halo)
        if live:
            painter.drawPixmap(self.rect(), self._live)
        else:
            self._draw(painter, self._image, self._frame)
        if self._old:
            picture, frame, when = self._old
            left = 1 - (perf_counter() - when) / FADE_S
            if left > 0:
                painter.setOpacity(left)
                self._draw(painter, picture, frame)
                painter.setOpacity(1)
                if not self._coast.isActive() and not self._fade.isActive():
                    self._fade.start()
            else:
                self._old = None
        if self.hasFocus() and self._last_pos is None:
            painter.setPen(QPen(theme.colors().edge, 2))
            painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 10, 10)
        painter.end()
