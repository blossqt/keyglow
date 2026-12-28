"""The ALT, drawn: its keys lit as the keyboard lights them, the light round its edge glowing out
from under it, and keys to pick for per-key colours (a click, Ctrl or Shift and a click for more,
or a box dragged round them)."""

from __future__ import annotations

import sys
import time
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QStaticText, QTransform
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import state as st
from . import anim, theme

CASE_PAD = 0.42         # key units between the keys and the case's edge
GLOW = 0.9              # how far the edge's light reaches out past the case
GAP = 0.07              # between keycaps

# Windows' scan codes (Qt's nativeScanCode: 0x100 for the extended keys) -> the LED under that key,
# so keys pressed while the window has focus light up in the picture as they would on the board.
SCAN_TO_LED = {1: 0, **{code: code - 1 for code in range(2, 14)}, 14: 13, 0x153: 14,
               15: 15, **{code: code for code in range(16, 28)}, 43: 28, 0x147: 29,
               58: 30, **{code: code + 1 for code in range(30, 41)}, 28: 42, 0x149: 43,
               42: 44, **{code: code + 1 for code in range(44, 54)}, 54: 55, 0x148: 56, 0x151: 57,
               29: 58, 0x15B: 59, 56: 60, 57: 61, 0x138: 62, 0x14B: 64, 0x150: 65, 0x14D: 66}


def caps_lock_on() -> bool:
    """Whether Caps Lock is on (Windows' own state, which the keyboard lights)."""
    if sys.platform != 'win32':
        return False
    import ctypes
    return bool(ctypes.windll.user32.GetKeyState(0x14) & 1)


@lru_cache(maxsize=512)
def _inks(rgb: tuple):
    """The same LED colour recurs across keys and frames. Keep two hue cycles' worth."""
    r, g, b = rgb
    value = max(rgb)
    halo = QBrush(QColor(r, g, b, 110)) if value > 8 else None
    cap = int(27 * 0.58 + r * 0.42), int(28 * 0.58 + g * 0.42), int(32 * 0.58 + b * 0.42)
    top = QColor(*(int(v * 1.08 + 4) for v in cap))
    shine = QColor(*rgb) if value > 24 else QColor(120, 122, 130)
    if shine.lightness() < 150:
        shine = shine.lighter(170)
    return halo, QBrush(QColor(*cap)), QBrush(top), QPen(shine)


@lru_cache(maxsize=512)
def _dot(rgb: tuple) -> QBrush:
    """An edge light's own colour, kept as _inks are."""
    return QBrush(QColor(*rgb, 230))


class Board(QWidget):
    picked = Signal(object)     # the set of keys (LED numbers) picked

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = st.State()
        self.picking = False                # per-key colours: keys can be picked
        self.dim = False                    # not the keyboard's own lighting (it isn't set up yet)
        self.picked_keys: set[int] = set()
        self.showing = ''                   # 'caps' or 'fn': that light shown as if on (its setting hovered)
        self._presses: dict[int, float] = {}
        self._drag_from: QPointF | None = None
        self._drag_to: QPointF | None = None
        self._before_drag: set[int] = set()
        self._clock = anim.Clock(self, self._wanted, self._tick, battery_ms=anim.BATTERY_MS,
                                 ending=lambda: bool(self._presses))
        self._under, self._keys, self._rims = anim.Layer(), anim.Layer(), anim.Layer()
        self._geo = None                    # (size, font) and the shapes worked out for it
        self._drawn = None                  # the colours last painted
        self._ready = None                  # (when, colours) the clock worked out for the next paint
        self._start = time.perf_counter()
        self.setMinimumSize(560, 210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMouseTracking(True)

    # --- what it shows ----------------------------------------------------------------------

    def show_state(self, state: st.State) -> None:
        self.state = state
        self._ready = self._drawn = None
        self._clock.sync()
        self.update()

    def set_dim(self, dim: bool) -> None:
        self.dim = dim
        self.update()

    def show_light(self, which: str) -> None:
        """Shows Caps Lock's light ('caps') or the Fn layer's ('fn') as if on, or neither ('')."""
        if which != self.showing:
            self.showing = which
            self._ready = self._drawn = None
            self.update()

    def set_picking(self, on: bool) -> None:
        self.picking = on
        if not on:
            self._pick(set())
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.update()

    def press(self, scan_code: int) -> bool:
        """A key pressed while the window has focus; True if it is one of the ALT's."""
        led = SCAN_TO_LED.get(scan_code)
        if led is None:
            return False
        self._presses[led] = time.perf_counter()
        self._clock.sync()
        return True

    def _wanted(self) -> bool:
        return (st.moving(self.state) or bool(self._presses)) and not self.visibleRegion().isEmpty()

    def _colours(self) -> list:
        now = time.perf_counter()
        ms = int((now - self._start) * 1000)
        pressed = {led: (now - at) * 1000 for led, at in self._presses.items()}
        return st.colors(self.state, ms, pressed, caps=self.showing == 'caps' or caps_lock_on(),
                         fn=self.showing == 'fn')

    def _tick(self) -> None:
        now = time.perf_counter()
        fade = st.fade_ms(self.state.keys.speed) / 1000
        self._presses = {led: at for led, at in self._presses.items() if now - at < fade}
        lit = self._colours()
        if lit != self._drawn:              # a slow effect often looks the same a frame later
            self._ready = (now, lit)
            if self._geo is not None and self._drawn is not None and lit[st.KEYS:] == self._drawn[st.KEYS:]:
                self.update(self._geo[1]['keys_area'])
            elif self._geo is not None:
                self.update(self._geo[1]['reach'])
            else:
                self.update()
        self._clock.sync()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._clock.sync()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._clock.stop()

    # --- where things are -------------------------------------------------------------------

    def _unit(self) -> float:
        span_w = st.WIDTH + 2 * CASE_PAD + 2 * GLOW
        span_h = st.HEIGHT + 2 * CASE_PAD + 2 * GLOW
        return max(4.0, min(self.width() / span_w, self.height() / span_h))

    def _origin(self) -> QPointF:
        u = self._unit()
        w = (st.WIDTH + 2 * CASE_PAD) * u
        h = (st.HEIGHT + 2 * CASE_PAD) * u
        return QPointF((self.width() - w) / 2, (self.height() - h) / 2)

    def _case(self) -> QRectF:
        u = self._unit()
        o = self._origin()
        return QRectF(o.x(), o.y(), (st.WIDTH + 2 * CASE_PAD) * u, (st.HEIGHT + 2 * CASE_PAD) * u)

    def key_rect(self, i: int) -> QRectF:
        u = self._unit()
        o = self._origin()
        x, y, w, _ = st.LAYOUT[i]
        return QRectF(o.x() + (CASE_PAD + x + GAP / 2) * u, o.y() + (CASE_PAD + y + GAP / 2) * u,
                      (w - GAP) * u, (1 - GAP) * u)

    def _edge_point(self, j: int) -> QPointF:
        case = self._case()
        x, y = st.POINTS[st.KEYS + j]
        return QPointF(case.left() + x / 224 * case.width(), case.bottom() - y / 64 * case.height())

    def key_at(self, point: QPointF) -> int | None:
        for i in range(st.KEYS):
            if self.key_rect(i).contains(point):
                return i
        return None

    # --- picking keys -----------------------------------------------------------------------

    def _pick(self, keys: set[int]) -> None:
        if keys != self.picked_keys:
            self.picked_keys = set(keys)
            self.picked.emit(set(keys))
            self.update()

    def pick_all(self) -> None:
        if self.picking:
            self._pick(set(range(st.KEYS)))

    def mousePressEvent(self, event) -> None:
        if not self.picking or event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        point = event.position()
        adding = bool(event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier))
        key = self.key_at(point)
        self._before_drag = set(self.picked_keys) if adding else set()
        if key is not None:
            keys = set(self._before_drag)
            if adding and key in keys:
                keys.discard(key)
            else:
                keys.add(key)
            self._pick(keys)
        else:
            self._pick(self._before_drag)
        self._drag_from = point
        self._drag_to = None

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is None:
            return super().mouseMoveEvent(event)
        point = event.position()
        if self._drag_to is None and (point - self._drag_from).manhattanLength() < 6:
            return
        self._drag_to = point
        box = QRectF(self._drag_from, point).normalized()
        inside = {i for i in range(st.KEYS) if box.intersects(self.key_rect(i))}
        self._pick(self._before_drag | inside)
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_from = self._drag_to = None
        self.update()
        super().mouseReleaseEvent(event)

    # --- drawing ----------------------------------------------------------------------------

    def _shapes(self) -> dict:
        """What holds from frame to frame: the case, each key's outlines and letter."""
        u = self._unit()
        font = QFont(theme.font(9))
        font.setPixelSize(max(7, int(u * 0.22)))
        size = (self.width(), self.height(), self.devicePixelRatioF(), font.key())
        if self._geo is not None and self._geo[0] == size:
            return self._geo[1]

        def rounded(rect: QRectF, radius: float) -> QPainterPath:
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            return path

        keys, area = [], QRectF()
        for i in range(st.KEYS):
            rect = self.key_rect(i)
            area = area.united(rect)
            top = rect.adjusted(0.08 * u, 0.06 * u, -0.08 * u, -0.16 * u)
            label = None
            if st.LAYOUT[i][3]:
                label = QStaticText(st.LAYOUT[i][3])
                label.setTextFormat(Qt.PlainText)
                label.prepare(QTransform(), font)
            keys.append((rounded(rect.adjusted(-0.04 * u, -0.04 * u, 0.04 * u, 0.04 * u), 0.14 * u),
                         rounded(rect, 0.1 * u), rounded(top, 0.08 * u),
                         top.adjusted(0.08 * u, 0.04 * u, 0, 0).topLeft(), label,
                         rounded(rect.adjusted(-0.02 * u, -0.02 * u, 0.02 * u, 0.02 * u), 0.12 * u)))
        case = self._case()
        radius = 0.32 * u
        reach = anim.glow_reach(case, GLOW * u, 2, self.devicePixelRatioF()) & self.rect()
        # the glow that shows, round the case
        w, left, right = reach.width(), reach.left(), reach.right() + 1
        around = [QRectF(left, 0, w, case.top() + radius),
                  QRectF(left, case.bottom() - radius, w, self.height() - case.bottom() + radius),
                  QRectF(left, case.top() + radius, case.left() + radius - left, case.height() - 2 * radius),
                  QRectF(case.right() - radius, case.top() + radius, right - case.right() + radius,
                         case.height() - 2 * radius)]
        dots = [QPainterPath() for _ in range(st.EDGE)]     # the edge lights themselves
        edge = [self._edge_point(j) for j in range(st.EDGE)]
        for dot, at in zip(dots, edge):
            dot.addEllipse(at, 0.09 * u, 0.09 * u)
        shapes = {'u': u, 'font': font, 'keys': keys, 'case': rounded(case, radius), 'reach': reach,
                  'around': around, 'dots': dots,
                  'spots': anim.glow_spots(edge, GLOW * u, 2, self.devicePixelRatioF()),
                  'keys_area': area.adjusted(-0.2 * u, -0.2 * u, 0.2 * u, 0.2 * u).toAlignedRect()}
        self._geo = (size, shapes)
        return shapes

    def _paint_under(self, p: QPainter, shapes: dict, edge: list, dark: bool) -> None:
        """The edge's light spilling out, the case, and the lights along its rim."""
        u = shapes['u']
        opacity = 0.35 if self.dim else 1.0
        p.save()
        if any(max(rgb) >= 8 for rgb in edge):          # a dimmed case lets the glow under it show through
            anim.paint_glow(p, self, shapes['spots'], edge, GLOW * u, 170, 2,
                            [QRectF(shapes['reach'])] if self.dim else shapes['around'], opacity, anim.board_stamp)
        p.setOpacity(opacity)
        p.setBrush(QColor('#26272c') if dark else QColor('#2f3036'))
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawPath(shapes['case'])
        # the edge lights themselves, a thin line of colour along the case's rim
        for dot, rgb in zip(shapes['dots'], edge):
            if max(rgb) >= 8:
                p.fillPath(dot, _dot(rgb))
        p.restore()

    def _paint_rims(self, p: QPainter, shapes: dict) -> None:
        """Every cap's dark rim. They never change, and stroking them is the dearest part of a key."""
        p.save()
        if self.dim:
            p.setOpacity(0.35)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.setBrush(Qt.NoBrush)
        for key in shapes['keys']:
            p.drawPath(key[1])
        p.restore()

    def _paint_keys(self, p: QPainter, shapes: dict, lit: list) -> None:
        u = shapes['u']
        p.save()
        if self.dim:
            p.setOpacity(0.35)
        inks = [_inks(rgb) for rgb in lit]
        for (halo_path, cap_path, *_), (halo, cap, _, _) in zip(shapes['keys'], inks):
            # the LED sits under the top of the key: its light spills round the cap
            if halo is not None:
                p.fillPath(halo_path, halo)
            p.fillPath(cap_path, cap)
        p.restore()
        self._rims.draw(p, self, shapes['keys_area'], (self.dim, shapes['font'].key()),
                        lambda q: self._paint_rims(q, shapes))
        p.save()
        if self.dim:
            p.setOpacity(0.35)
        p.setFont(shapes['font'])
        for i, (_, _, top_path, text_at, label, ring_path) in enumerate(shapes['keys']):
            _, _, top, shine = inks[i]
            p.fillPath(top_path, top)
            if label is not None:
                p.setPen(shine)
                p.drawStaticText(text_at, label)
            if i in self.picked_keys:
                p.setPen(QPen(QColor(theme.ACCENT), max(2.0, 0.05 * u)))
                p.setBrush(Qt.NoBrush)
                p.drawPath(ring_path)
        p.restore()

    def paintEvent(self, event) -> None:
        shapes = self._shapes()
        self._drawn = lit = anim.colours_to_paint(self, shapes['reach'], event, self._ready, self._drawn,
                                                          self._colours)
        self._ready = None
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = theme.is_dark()
        edge, keys = lit[st.KEYS:], lit[:st.KEYS]
        self._under.draw(p, self, shapes['reach'], (tuple(edge), self.dim, dark, shapes['font'].key()),
                         lambda q: self._paint_under(q, shapes, edge, dark))
        self._keys.draw(p, self, shapes['keys_area'],
                        (tuple(keys), self.dim, frozenset(self.picked_keys), str(theme.ACCENT), shapes['font'].key()),
                        lambda q: self._paint_keys(q, shapes, keys))
        if self._drag_from is not None and self._drag_to is not None:
            if self.dim:
                p.setOpacity(0.35)
            box = QRectF(self._drag_from, self._drag_to).normalized()
            fill = QColor(theme.ACCENT)
            fill.setAlpha(40)
            p.setBrush(fill)
            p.setPen(QPen(QColor(theme.ACCENT), 1))
            p.drawRoundedRect(box, 4, 4)
        p.end()
        self._clock.wake()
