"""The themes to choose from: each a small ALT lit as the theme lights it, moving as it would,
with its name under it. A click puts it on the keyboard."""

from __future__ import annotations

import time
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QGridLayout, QHBoxLayout, QMenu, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from .. import presets
from .. import state as st
from . import anim, suiteicons, suitesettings as ss
from . import theme

COLUMNS = 4
CASE = QColor('#2a2b30')
PAD = 0.35          # key units between the keys and the small case's edge
GLOW = 0.55         # how far the edge's light reaches past it
NAME_H = 30         # the name's strip under the picture

# Typing, for the theme that lights pressed keys: these keys, one after another, over and over.
TYPED = [st.LAYOUT.index(next(k for k in st.LAYOUT if k[3] == c)) for c in 'KEYGLOW']
TYPE_EVERY = 260    # ms between them


def _typing(ms: int, speed: int) -> dict:
    """LED -> ms since it was pressed, for keys pressed less than a fade ago."""
    turn = TYPE_EVERY * (len(TYPED) + 3)
    out = {}
    for n, led in enumerate(TYPED):
        ago = (ms - n * TYPE_EVERY) % turn
        if ago < st.fade_ms(speed):
            out[led] = ago
    return out


@lru_cache(maxsize=2000)
def _mini_brush(rgb: tuple) -> QBrush:
    """Share the miniature key colours across all visible themes."""
    r, g, b = rgb
    return QBrush(QColor(int(27 * 0.25 + r * 0.75), int(28 * 0.25 + g * 0.75), int(32 * 0.25 + b * 0.75)))


class Mini:
    """A small ALT in the picture of a tile of that size: its shapes, worked out once, then lit
    frame by frame. Tiles of one size share it."""

    def __init__(self, width: int, height: int, dpr: float):
        self.dpr = dpr
        area = QRectF(9, 7, width - 18, height - 2 - NAME_H - 6)
        span_w = st.WIDTH + 2 * PAD + 2 * GLOW
        span_h = st.HEIGHT + 2 * PAD + 2 * GLOW
        u = self.u = min(area.width() / span_w, area.height() / span_h)
        case = QRectF(0, 0, (st.WIDTH + 2 * PAD) * u, (st.HEIGHT + 2 * PAD) * u)
        case.moveCenter(area.center())
        edge = [QPointF(case.left() + x / 224 * case.width(), case.bottom() - y / 64 * case.height())
                for x, y in st.POINTS[st.KEYS:]]
        self.case = QPainterPath()
        self.case.addRoundedRect(case, 0.3 * u, 0.3 * u)
        self.glow = GLOW * u * 1.6
        self.reach = anim.glow_reach(case, self.glow, 2, dpr) & QRect(0, 0, width, height)
        self.spots = anim.glow_spots(edge, self.glow, 2, dpr)
        gap = 0.1
        self.keys = []
        for x, y, w, _ in st.LAYOUT:
            path = QPainterPath()
            path.addRoundedRect(QRectF(case.left() + (PAD + x + gap / 2) * u, case.top() + (PAD + y + gap / 2) * u,
                                       (w - gap) * u, (1 - gap) * u), 0.14 * u, 0.14 * u)
            self.keys.append(path)
        self.keys_area = case.adjusted(0.3 * u, 0.3 * u, -0.3 * u, -0.3 * u).toAlignedRect()

    def paint_under(self, p: QPainter, widget, edge: list) -> None:
        """The edge's glow and the case."""
        p.save()
        if any(max(rgb) >= 8 for rgb in edge):
            anim.paint_glow(p, widget, self.spots, edge, self.glow, 150, 2, [QRectF(widget.rect())])
        p.setBrush(CASE)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawPath(self.case)
        p.restore()

    def paint_keys(self, p: QPainter, lit: list) -> None:
        at = p.deviceTransform()
        plate, corner, boxes = _plate(self, round(at.dx() % 1, 4) % 1, round(at.dy() % 1, 4) % 1)
        if plate is None:
            for path, rgb in zip(self.keys, lit):
                p.fillPath(path, _mini_brush(rgb))
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing, False)       # the boxes are whole pixels
        if lit.count(lit[0]) == len(lit):
            p.fillRect(QRectF(corner, plate.deviceIndependentSize()), _mini_brush(lit[0]))
        else:
            for box, rgb in zip(boxes, lit):
                p.fillRect(box, _mini_brush(rgb))
        p.drawPixmap(corner, plate)
        p.restore()


@lru_cache(maxsize=4)
def _mini(width: int, height: int, dpr: float) -> Mini:
    _plate.cache_clear()        # a new size: the old one's plates would stay, each with all its shapes
    return Mini(width, height, dpr)


@lru_cache(maxsize=12)      # the moving tiles in sight: at 125% each lies a quarter of a pixel off the next
def _plate(mini: Mini, fx: float, fy: float) -> tuple:
    """The case's top with a hole for each key, where it lies, and the box of whole pixels round each
    hole. Laid over boxes of the keys' colours, it gives what filling each key's shape does, for
    less. fx, fy: how far into a pixel of the screen the tile begins. No plate where the keys are too
    close: two of them would share a pixel."""
    dpr = mini.dpr

    def pixels(rect: QRectF) -> QRect:
        return QRectF(rect.x() * dpr + fx, rect.y() * dpr + fy, rect.width() * dpr, rect.height() * dpr).toAlignedRect()

    def back(rect: QRect) -> QRectF:
        return QRectF((rect.x() - fx) / dpr, (rect.y() - fy) / dpr, rect.width() / dpr, rect.height() / dpr)

    boxes = [pixels(path.boundingRect()) for path in mini.keys]
    if any(a.intersects(b) for n, a in enumerate(boxes) for b in boxes[:n]):
        return None, None, None
    whole = pixels(QRectF(mini.keys_area))
    plate = QPixmap(whole.size())
    plate.setDevicePixelRatio(dpr)
    plate.fill(Qt.transparent)          # so that it has room for the holes
    plate.fill(CASE)
    corner = back(whole).topLeft()
    p = QPainter(plate)
    p.setRenderHint(QPainter.Antialiasing)
    p.setCompositionMode(QPainter.CompositionMode_DestinationOut)
    p.translate(-corner)
    for path in mini.keys:
        p.fillPath(path, Qt.black)
    p.end()
    return plate, corner, [back(box) for box in boxes]


class ThemeTile(QAbstractButton):
    """One theme: its picture and name. Ringed while the keyboard shows it."""

    def __init__(self, choice: presets.Theme, menu=None, parent=None):
        super().__init__(parent)
        self.choice = choice
        self._menu = menu           # for the user's own: called with (tile, global point)
        self.current = False
        self.state = choice.apply(st.State())
        self.setText(choice.name)
        self.setToolTip(choice.name)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(122)
        self.setMinimumWidth(136)       # four in a section fit the narrowest window
        self.setAttribute(Qt.WA_Hover)
        self.clock: anim.Clock | None = None        # its page's
        self._back, self._under, self._keys = anim.Layer(), anim.Layer(), anim.Layer()
        self._settled = False           # all of it in sight shows _back as it is kept: only the lights change
        self._drawn = None              # the colours last painted
        self._ready = None              # (when, colours) the clock worked out for the next paint
        self._rest: list | None = None  # the colours it holds still at

    def moving(self) -> bool:
        return st.moving(self.state)

    def set_current(self, current: bool) -> None:
        if current != self.current:
            self.current = current
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(190, 122)

    def contextMenuEvent(self, event) -> None:
        if self._menu:
            self._menu(self, event.globalPos())

    def resting(self) -> bool:
        """On battery only the theme under the pointer moves."""
        return anim.on_battery() and not self.underMouse()

    def _colours(self) -> list:
        if self.moving() and self.resting():
            if self._rest is None:      # the brightest of a few moments: breathing could rest in the dark
                self._rest = max((self._at(ms) for ms in range(0, 6000, 200)), key=lambda lit: sum(map(sum, lit)))
            return self._rest
        return self._at(int(time.perf_counter() * 1000) & 0xFFFFFF)

    def _at(self, ms: int) -> list:
        pressed = _typing(ms, self.state.keys.speed) if self.state.keys.mode == st.KEY_REACTIVE else None
        return st.colors(self.state, ms, pressed)

    def tick(self) -> None:
        """Redrawn only if the lights have moved on."""
        lit = self._colours()
        if lit != self._drawn:
            self._ready = (time.perf_counter(), lit)
            if self._settled:
                self.update(self._picture().reach)
            else:
                self.update()

    def _picture(self) -> Mini:
        return _mini(self.width(), self.height(), self.devicePixelRatioF())

    def _paint_back(self, p: QPainter, hover: bool, dark: bool) -> None:
        """The tile behind the picture, which holds still."""
        c = theme.colors()
        p.save()
        tile = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fill = QColor(255, 255, 255, 22 if dark else 150) if not hover else QColor(255, 255, 255, 34 if dark else 210)
        p.setBrush(fill)
        if self.current:
            p.setPen(QPen(QColor(theme.ACCENT if dark else theme.ROSE), 2))
        else:
            p.setPen(QPen(c.border, 1))
        p.drawRoundedRect(tile, 12, 12)
        p.restore()

    def paintEvent(self, event) -> None:
        mini = self._picture()
        self._drawn = lit = anim.colours_to_paint(self, mini.reach, event, self._ready, self._drawn, self._colours)
        self._ready = None
        c = theme.colors()
        dark, hover = theme.is_dark(), self.underMouse()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._back.draw(p, self, self.rect(), (hover, dark, self.current, c.border.rgba(), str(theme.ACCENT)),
                        lambda q: self._paint_back(q, hover, dark))
        if self._back.pixmap is None:
            self._settled = False
        elif not self._settled:
            self._settled = self.visibleRegion().subtracted(event.region()).isEmpty()
        edge, keys = lit[st.KEYS:], lit[:st.KEYS]
        self._under.draw(p, self, mini.reach, tuple(edge), lambda q: mini.paint_under(q, self, edge))
        self._keys.draw(p, self, mini.keys_area, tuple(keys), lambda q: mini.paint_keys(q, keys))
        name = QFont(theme.font(theme.TYPE['body']))
        if self.current:
            name.setWeight(QFont.DemiBold)
        p.setFont(name)
        p.setPen(c.text)
        tile = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.drawText(QRectF(tile.left() + 10, tile.bottom() - NAME_H, tile.width() - 20, NAME_H - 6),
                   Qt.AlignCenter, self.text())
        p.end()
        if self.clock is not None and self.moving():
            self.clock.wake()


class ThemesPage(QWidget):
    """Every theme in a grid, and the user's own under them; the moving ones are redrawn while
    the page is in sight."""

    chosen = Signal(object)         # a presets.Theme
    save_asked = Signal()           # save the lighting as it is as a theme
    rename_asked = Signal(str)      # one of the user's own, by name
    delete_asked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clock = anim.Clock(self, lambda: bool(self._in_sight()), self._tick,
                                 active_ms=66,      # small pictures: 15 frames a second will do
                                 battery_ms=self._battery_ms)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(16)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(16)
        self.tiles = []
        for n, choice in enumerate(presets.THEMES):
            tile = self._tile(choice)
            grid.addWidget(tile, n // COLUMNS, n % COLUMNS)
        for n in range(COLUMNS):
            grid.setColumnStretch(n, 1)
        column.addLayout(grid)

        head = QHBoxLayout()
        head.setContentsMargins(0, 8, 0, 0)
        title = theme.Label('Your themes')
        title.setFont(theme.text('heading'))
        head.addWidget(title)
        head.addStretch(1)
        self.save_button = QPushButton('Save current lighting')
        self.save_button.setIcon(suiteicons.icon('plus', theme.colors().text))
        self.save_button.setCursor(Qt.PointingHandCursor)
        self.save_button.clicked.connect(self.save_asked)
        head.addWidget(self.save_button)
        column.addLayout(head)
        self.none_note = ss.note('Saved themes appear here. Right-click a theme to rename or delete it.')
        column.addWidget(self.none_note)
        self.own_grid = QGridLayout()
        self.own_grid.setContentsMargins(0, 0, 0, 0)
        self.own_grid.setSpacing(16)
        for n in range(COLUMNS):
            self.own_grid.setColumnStretch(n, 1)
        column.addLayout(self.own_grid)
        column.addStretch(1)
        self.own_tiles = []
        self._state = st.State()

    def _tile(self, choice: presets.Theme) -> ThemeTile:
        tile = ThemeTile(choice, self._own_menu if choice.own else None)
        tile.clicked.connect(lambda _=False, c=choice: self.chosen.emit(c))
        tile.clock = self._clock
        self.tiles.append(tile)
        return tile

    def show_saved(self, themes: list) -> None:
        """The user's own themes, oldest first."""
        for tile in self.own_tiles:
            self.tiles.remove(tile)
            self.own_grid.removeWidget(tile)
            tile.deleteLater()
        self.own_tiles = []
        for n, choice in enumerate(themes):
            tile = self._tile(choice)
            tile.setToolTip(f'{choice.name}. Right-click to rename or delete it.')
            self.own_grid.addWidget(tile, n // COLUMNS, n % COLUMNS)
            self.own_tiles.append(tile)
        self.none_note.setVisible(not themes)
        self.mark(self._state)

    def _own_menu(self, tile: ThemeTile, at) -> None:
        menu = QMenu(self)
        menu.addAction(suiteicons.icon('edit', theme.colors().text), 'Rename',
                       lambda: self.rename_asked.emit(tile.choice.name))
        menu.addAction(suiteicons.icon('trash', theme.colors().text), 'Delete',
                       lambda: self.delete_asked.emit(tile.choice.name))
        menu.exec(at)

    def mark(self, state: st.State) -> None:
        """Rings the theme the keyboard shows, if any."""
        self._state = state
        for tile in self.tiles:
            tile.set_current(tile.choice.shown_by(state))

    def _in_sight(self) -> list:
        """The moving tiles of which any part shows in the window."""
        return [tile for tile in self.tiles if tile.moving() and not tile.visibleRegion().isEmpty()]

    def _battery_ms(self) -> int:
        """Once a second while they all hold still: only to see whether that still holds."""
        return anim.BATTERY_MS if any(not tile.resting() for tile in self._in_sight()) else anim.WATCH_MS

    def _tick(self) -> None:
        for tile in self._in_sight():
            if self._clock.shows(tile):
                tile.tick()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._clock.sync()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._clock.stop()
