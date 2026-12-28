"""What Keyglow's moving pictures share: a clock that runs only while they can be seen (fast in
front, slow behind another window), layers kept as pixmaps while they hold still, and the edge
lights' glow, drawn small and stretched."""

from __future__ import annotations

import math
import sys
import time
from functools import lru_cache

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRadialGradient, QRegion
from PySide6.QtWidgets import QApplication

from . import theme

ACTIVE_MS = 33          # about 30 frames a second while one of Keyglow's windows is in front
BEHIND_MS = 100         # about 10 while another program's is
WATCH_MS = 1000         # covered, or a full-screen game in front: nothing drawn, only looked again


def covered(window) -> bool:
    """Whether one window of another kind hides all of `window` (Windows only, and only the sure
    case: a plain opaque window above it that holds its whole frame)."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes
    user32, dwm = ctypes.WinDLL('user32'), ctypes.WinDLL('dwmapi')
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    for call in (user32.IsWindowVisible, user32.IsIconic):
        call.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowRgnBox.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    def attribute(hwnd, number) -> int:
        value = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(hwnd, number, ctypes.byref(value), ctypes.sizeof(value))
        return value.value

    def frame(hwnd):
        rect = wintypes.RECT()          # DWMWA_EXTENDED_FRAME_BOUNDS: without the unseen resize border
        if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
            return None
        return rect

    hwnd = int(window.winId())
    if attribute(hwnd, 14):                     # DWMWA_CLOAKED: on another virtual desktop
        return True
    ours = frame(hwnd)
    if ours is None:
        return False
    for _ in range(500):
        hwnd = user32.GetWindow(hwnd, 3)        # GW_HWNDPREV: the next one up
        if not hwnd:
            break
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            continue
        # layered, click-through or composited (WS_EX_LAYERED, _TRANSPARENT, _NOREDIRECTIONBITMAP),
        # on another virtual desktop (cloaked), with a glass backdrop or shaped: what is behind may show
        if user32.GetWindowLongW(hwnd, -20) & (0x00080000 | 0x00000020 | 0x00200000):
            continue
        if attribute(hwnd, 14) or attribute(hwnd, 38) > 1 or user32.GetWindowRgnBox(hwnd, ctypes.byref(wintypes.RECT())):
            continue
        over = frame(hwnd)
        if over is not None and over.left <= ours.left and over.top <= ours.top \
                and over.right >= ours.right and over.bottom >= ours.bottom:
            return True
    return False


class Clock(QObject):
    """A widget's animation timer. tick() runs only while the widget's window is on screen and
    wanted() says something in sight moves. Whatever paints calls wake(), so a picture scrolled
    back into sight goes on."""

    def __init__(self, widget, wanted, tick, active_ms: int = ACTIVE_MS):
        super().__init__(widget)
        self._active_ms = active_ms
        self._widget, self._wanted, self._tick = widget, wanted, tick
        self._watched: list = []
        self._covered = (0.0, False)        # when last looked, and the answer
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._timeout)

    def active(self) -> bool:
        return QApplication.activeWindow() is not None

    def hidden_behind(self) -> bool:
        if self.active():           # first: the look for a game is up to 1.5 s old
            return False
        if theme.quiet_now():
            return True
        at, answer = self._covered
        if time.monotonic() - at >= 0.9:        # under WATCH_MS, or a timer a moment early waits twice
            answer = covered(self._widget.window())
            self._covered = (time.monotonic(), answer)
        return answer

    def interval(self) -> int | None:
        widget = self._widget
        if not widget.isVisible():
            return None
        window = widget.window()
        handle = window.windowHandle()
        if window.isMinimized() or (handle is not None and not handle.isExposed()) or not self._wanted():
            return None
        if self.hidden_behind():
            return WATCH_MS
        return self._active_ms if self.active() else BEHIND_MS

    def sync(self) -> None:
        self._watch()
        ms = self.interval()
        if ms is None:
            self.timer.stop()
        elif not self.timer.isActive() or self.timer.interval() != ms:
            self.timer.start(ms)

    def wake(self) -> None:
        """From a paint event: cheap while the clock already runs at full speed."""
        if not self.timer.isActive() or self.timer.interval() != self._active_ms:
            self.sync()

    def stop(self) -> None:
        self.timer.stop()

    def _timeout(self) -> None:
        self.sync()
        if self.timer.isActive() and self.timer.interval() != WATCH_MS:
            self._tick()

    def _watch(self) -> None:
        """Minimising, coming back and coming to the front are the window's events, not ours."""
        window = self._widget.window()
        for target in (window, window.windowHandle()):
            if target is not None and target is not self._widget and target not in self._watched:
                target.installEventFilter(self)
                self._watched.append(target)

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.WindowStateChange, QEvent.ActivationChange, QEvent.Expose):
            self._covered = (0.0, False)
            was = self.timer.isActive()
            self.sync()
            if not was and self.timer.isActive():
                self._widget.update()
        return False


def colours_to_paint(widget, lit: QRect, event, ready, drawn, work_out):
    """The colours for this paint. One of only a part (the flower moving behind a corner) keeps those
    the rest shows: new ones there would count as drawn, and the rest would keep the old.
    lit: where the lights show, which is all the clock asks a paint of.
    ready: (when, colours) the clock asked for a paint of; drawn: those last painted, or None."""
    if ready and time.perf_counter() - ready[0] < 0.1:
        return ready[1]
    if drawn is not None and not QRegion(lit if ready else widget.rect()).subtracted(event.region()).isEmpty():
        return ready[1] if ready else drawn
    return work_out()


class Layer:
    """One part of a picture, all of it in `area` of the widget: drawn straight while it changes from
    frame to frame, and kept as a pixmap at the screen's own pixels once it holds still."""

    def __init__(self):
        self._key = None
        self.pixmap: QPixmap | None = None

    def draw(self, p: QPainter, widget, area: QRect, key, render) -> None:
        dpr = widget.devicePixelRatioF()
        at = p.deviceTransform()
        # where the widget falls between the screen's pixels (scales such as 1.5)
        fx, fy = at.dx() - math.floor(at.dx()), at.dy() - math.floor(at.dy())
        key = (key, area.getRect(), widget.size().toTuple(), dpr, fx, fy)
        if key != self._key:
            self._key, self.pixmap = key, None
            render(p)
            return
        x, y = math.floor(area.x() * dpr), math.floor(area.y() * dpr)     # its corner, in whole pixels
        if self.pixmap is None:
            self.pixmap = QPixmap(math.ceil(area.width() * dpr) + 2, math.ceil(area.height() * dpr) + 2)
            self.pixmap.setDevicePixelRatio(dpr)
            self.pixmap.fill(Qt.transparent)
            q = QPainter(self.pixmap)
            q.setRenderHint(QPainter.Antialiasing)
            q.translate((fx - x) / dpr, (fy - y) / dpr)
            render(q)
            q.end()
        p.drawPixmap(QPointF((x - fx) / dpr, (y - fy) / dpr), self.pixmap)


def glow_reach(case: QRectF, radius: float, shrink: int, dpr: float) -> QRect:
    """How far out the glow of lights on the edge of `case` goes: `radius`, and the pixels it is
    rounded and smoothed by."""
    out = radius + 3 * shrink / dpr
    return case.adjusted(-out, -out, out, out).toAlignedRect()


@lru_cache(maxsize=2000)    # the themes' small ones: several saved rainbows, each at its own brightness
def _stamp(rgb: tuple, radius: float, alpha: int) -> QImage:
    """One light's glow, kept: a colour fading from the middle to nothing at `radius` pixels."""
    size = math.ceil(radius) * 2
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    centre = QPointF(size / 2, size / 2)
    glow = QRadialGradient(centre, radius)
    inner, outer = QColor(*rgb), QColor(*rgb)
    inner.setAlpha(alpha)
    outer.setAlpha(0)
    glow.setColorAt(0, inner)
    glow.setColorAt(1, outer)
    q = QPainter(image)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)
    q.setBrush(glow)
    q.drawEllipse(centre, radius, radius)
    q.end()
    return image.copy()         # one painted on keeps its paint engine, 3 to 4 kB: more than a small one's pixels


# the board's, up to four times the bytes: one hue cycle, so few of its old sizes stay after a resize
board_stamp = lru_cache(maxsize=256)(_stamp.__wrapped__)


def glow_spots(lights: list, radius: float, shrink: int, dpr: float) -> list:
    """Where each light's stamp goes in the picture paint_glow draws, for lights with those centres."""
    scale = dpr / shrink
    half = math.ceil(radius * scale)
    return [QPointF(at.x() * scale - half, at.y() * scale - half) for at in lights]


def paint_glow(p: QPainter, widget, spots: list, lit: list, radius: float, alpha: int, shrink: int,
               parts: list, opacity: float = 1.0, stamps=_stamp) -> None:
    """The edge lights' glow: lit with those colours, at glow_spots(), drawn at 1/shrink of the screen's
    pixels and stretched back - it has no edges to lose. parts: the rects of the widget to paint it in
    (stretching is dear: only those it reaches, and where nothing covers it). stamps: whose
    glows, the themes' or the board's."""
    scale = widget.devicePixelRatioF() / shrink
    small = QImage(math.ceil(widget.width() * scale), math.ceil(widget.height() * scale),
                   QImage.Format_ARGB32_Premultiplied)
    small.fill(Qt.transparent)
    q = QPainter(small)
    q.setRenderHint(QPainter.SmoothPixmapTransform)
    q.setOpacity(opacity)
    r = radius * scale
    for spot, rgb in zip(spots, lit):
        if max(rgb) >= 8:
            q.drawImage(spot, stamps(rgb, r, alpha))
    q.end()
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setRenderHint(QPainter.Antialiasing, False)     # each pixel to one part: no seam where they meet
    for part in parts:
        p.drawImage(part, small, QRectF(part.x() * scale, part.y() * scale, part.width() * scale,
                                        part.height() * scale))
    p.restore()
