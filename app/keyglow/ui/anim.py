"""What Keyglow's moving pictures share: a clock that runs only while they can be seen (fast in
front, slow behind another window, less on battery), layers kept as pixmaps while they hold still, and the edge
lights' glow, drawn small and stretched."""

from __future__ import annotations

import math
import sys
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap, QRadialGradient, QRegion
from PySide6.QtWidgets import QApplication

from . import suitebloom, theme

ACTIVE_MS = 33          # about 30 frames a second while one of Keyglow's windows is in front
BATTERY_MS = 66         # about 15 in front on battery
BEHIND_MS = 100         # about 10 while another program's is, on mains power
WATCH_MS = 1000         # covered, or a full-screen game in front: nothing drawn, only looked again


def on_battery() -> bool:
    """Asked at most once a second."""
    global _power
    if time.monotonic() - _power[0] >= 1.0:
        _power = (time.monotonic(), suitebloom.on_battery())
    return _power[1]


_power = (-1.0, False)


def left_over(ours: tuple, over: list, screens: list) -> QRegion:
    """What of the rectangle `ours` shows: on one of the screens, and under none of the windows over it.
    All as (left, top, right, bottom)."""
    def region(box) -> QRegion:
        return QRegion(box[0], box[1], max(0, box[2] - box[0]), max(0, box[3] - box[1]))
    shown = region(ours)
    if screens:                                 # none: Windows did not say
        on_screen = QRegion()
        for box in screens:
            on_screen += region(box)
        shown &= on_screen
    for box in over:
        shown -= region(box)
    return shown


def uncovered(window) -> QRegion | None:
    """What other programs' windows leave in sight of `window`, in the screen's pixels from its contents'
    corner. None: all of it, or not known. Only the sure case counts: plain opaque windows, whole
    frames. What lies behind the taskbar is not in sight."""
    if sys.platform != 'win32':
        return None
    import ctypes
    from ctypes import wintypes
    user32, dwm = ctypes.WinDLL('user32'), ctypes.WinDLL('dwmapi')
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    for call in (user32.IsWindowVisible, user32.IsIconic):
        call.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowRgnBox.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
    each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                              wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, each, wintypes.LPARAM]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    class Monitor(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('whole', wintypes.RECT), ('work', wintypes.RECT),
                    ('flags', wintypes.DWORD)]

    def attribute(hwnd, number) -> int:
        value = wintypes.DWORD()
        dwm.DwmGetWindowAttribute(hwnd, number, ctypes.byref(value), ctypes.sizeof(value))
        return value.value

    def box(rect) -> tuple:
        return rect.left, rect.top, rect.right, rect.bottom

    hwnd = int(window.winId())
    if attribute(hwnd, 14):                     # DWMWA_CLOAKED: on another virtual desktop
        return QRegion()
    corner, size = wintypes.POINT(), wintypes.RECT()
    if not user32.ClientToScreen(hwnd, ctypes.byref(corner)) or not user32.GetClientRect(hwnd, ctypes.byref(size)):
        return None
    screens, over = [], []

    def monitor(handle, _dc, _rect, _data) -> bool:
        info = Monitor(size=ctypes.sizeof(Monitor))
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            screens.append(box(info.work))
        return True

    user32.EnumDisplayMonitors(None, None, each(monitor), 0)
    for _ in range(500):
        hwnd = user32.GetWindow(hwnd, 3)        # GW_HWNDPREV: the next one up
        if not hwnd:
            break
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            continue
        # layered, click-through or composited (WS_EX_LAYERED, _TRANSPARENT, _NOREDIRECTIONBITMAP),
        # on another virtual desktop (cloaked), with an acrylic backdrop or shaped: what is behind may show.
        # (Mica, the other backdrop, shows only the wallpaper.)
        if user32.GetWindowLongW(hwnd, -20) & (0x00080000 | 0x00000020 | 0x00200000):
            continue
        if attribute(hwnd, 14) or attribute(hwnd, 38) == 3 or user32.GetWindowRgnBox(hwnd, ctypes.byref(wintypes.RECT())):
            continue
        rect = wintypes.RECT()                  # DWMWA_EXTENDED_FRAME_BOUNDS: without the unseen resize border
        if not dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)):
            over.append(box(rect))
    ours = corner.x, corner.y, corner.x + size.right, corner.y + size.bottom
    return left_over(ours, over, screens).translated(-corner.x, -corner.y)


class Clock(QObject):
    """A widget's animation timer. tick() runs only while some of the widget is in sight and wanted()
    says something in it moves. Whatever paints calls wake(), so a picture scrolled back into sight
    goes on. battery_ms: how often in front on battery, a number or a function that says; behind
    another window on battery the picture holds still, once ending() no longer says something is ending
    (a pressed key's light, which would stay lit)."""

    def __init__(self, widget, wanted, tick, active_ms: int = ACTIVE_MS, battery_ms=None, ending=lambda: False):
        super().__init__(widget)
        self._active_ms = active_ms
        self._battery_ms = battery_ms or active_ms
        self._widget, self._wanted, self._tick, self._ending = widget, wanted, tick, ending
        self._watched: list = []
        self._uncovered: tuple = (None, None)       # when last looked, and the answer
        self._still = False                         # it only looks again: nothing is drawn
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._timeout)

    def active(self) -> bool:
        return QApplication.activeWindow() is not None

    def shows(self, widget) -> bool:
        """Whether other programs' windows leave any of that part of the window in sight."""
        if self.active():
            return True
        window = self._widget.window()
        at, region = self._uncovered
        if at is None or time.monotonic() - at >= 0.9:      # under WATCH_MS, or a timer a moment early waits twice
            region = uncovered(window)
            self._uncovered = (time.monotonic(), region)
        if region is None:
            return True
        seen, dpr = widget.visibleRegion().boundingRect(), window.devicePixelRatioF()
        seen.translate(widget.mapTo(window, QPoint(0, 0)))
        return region.intersects(QRectF(seen.x() * dpr, seen.y() * dpr, seen.width() * dpr,
                                        seen.height() * dpr).toAlignedRect())

    def hidden_behind(self) -> bool:
        if self.active():           # first: the look for a game is up to 1.5 s old
            return False
        return theme.quiet_now() or not self.shows(self._widget)

    def interval(self) -> int | None:
        self._still = False
        widget = self._widget
        if not widget.isVisible():
            return None
        window = widget.window()
        handle = window.windowHandle()
        if window.isMinimized() or (handle is not None and not handle.isExposed()) or not self._wanted():
            return None
        if self.active():
            if not on_battery():
                return self._active_ms
            return self._battery_ms() if callable(self._battery_ms) else self._battery_ms
        if (on_battery() and not self._ending()) or self.hidden_behind():
            self._still = True
            return WATCH_MS
        return BEHIND_MS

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
        if self.timer.isActive() and not self._still:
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
            self._uncovered = (None, None)
            was = self.timer.isActive()
            self.sync()
            if not was and self.timer.isActive():
                self._widget.update()
        return False


def colours_to_paint(widget, event, ready, drawn, work_out):
    """The colours for this paint. One of only a part (the flower moving behind a corner) keeps those
    the rest shows: new ones there would count as drawn, and the rest would keep the old.
    ready: (when, colours) the clock asked for a paint of; drawn: those last painted, or None."""
    if ready and time.perf_counter() - ready[0] < 0.1:
        return ready[1]
    if drawn is not None and not QRegion(widget.rect()).subtracted(event.region()).isEmpty():
        return ready[1] if ready else drawn
    return work_out()


class Layer:
    """One part of a picture: drawn straight while it changes from frame to frame, and kept as a
    pixmap at the screen's own pixels once it holds still."""

    def __init__(self):
        self._key = None
        self.pixmap: QPixmap | None = None

    def draw(self, p: QPainter, widget, key, render) -> None:
        dpr = widget.devicePixelRatioF()
        at = p.deviceTransform()
        # where the widget falls between the screen's pixels (scales such as 1.5)
        fx, fy = at.dx() - math.floor(at.dx()), at.dy() - math.floor(at.dy())
        key = (key, widget.width(), widget.height(), dpr, fx, fy)
        if key != self._key:
            self._key, self.pixmap = key, None
            render(p)
            return
        if self.pixmap is None:
            self.pixmap = QPixmap(math.ceil(widget.width() * dpr) + 1, math.ceil(widget.height() * dpr) + 1)
            self.pixmap.setDevicePixelRatio(dpr)
            self.pixmap.fill(Qt.transparent)
            q = QPainter(self.pixmap)
            q.setRenderHint(QPainter.Antialiasing)
            q.translate(fx / dpr, fy / dpr)
            render(q)
            q.end()
        p.drawPixmap(QPointF(-fx / dpr, -fy / dpr), self.pixmap)


_stamps: dict = {}


def _stamp(rgb: tuple, radius: float, alpha: int) -> QImage:
    """One light's glow, kept: a colour fading from the middle to nothing at `radius` pixels."""
    key = (rgb, radius, alpha)
    image = _stamps.get(key)
    if image is None:
        if len(_stamps) >= 2000:
            _stamps.clear()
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
        _stamps[key] = image
    return image


def paint_glow(p: QPainter, widget, lights: list, radius: float, alpha: int, shrink: int,
               opacity: float = 1.0, parts: list | None = None) -> None:
    """The edge lights' glow: lights as (centre, (r, g, b)), drawn at 1/shrink of the screen's
    pixels and stretched back - it has no edges to lose. parts: only these rects of the widget."""
    scale = widget.devicePixelRatioF() / shrink
    small = QImage(math.ceil(widget.width() * scale), math.ceil(widget.height() * scale),
                   QImage.Format_ARGB32_Premultiplied)
    small.fill(Qt.transparent)
    q = QPainter(small)
    q.setRenderHint(QPainter.SmoothPixmapTransform)
    q.setOpacity(opacity)
    r = radius * scale
    for at, rgb in lights:
        stamp = _stamp(rgb, r, alpha)
        q.drawImage(QPointF(at.x() * scale - stamp.width() / 2, at.y() * scale - stamp.height() / 2), stamp)
    q.end()
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setRenderHint(QPainter.Antialiasing, False)     # each pixel to one part: no seam where they meet
    for part in parts or [QRectF(widget.rect())]:
        p.drawImage(part, small, QRectF(part.x() * scale, part.y() * scale, part.width() * scale,
                                        part.height() * scale))
    p.restore()
