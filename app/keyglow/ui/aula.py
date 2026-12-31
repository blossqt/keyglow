"""The F75's own lighting editor. Only Apply writes to the keyboard."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

from .. import aula, aularadio
from . import suitesettings as ss
from .board import _inks
from .mousebuttons import PickCombo
from .suitetoast import ask


def _layout():
    """ANSI legends, key widths and spacing in key units, in LED row order."""
    rows = ('Esc F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12',
            '~ 1 2 3 4 5 6 7 8 9 0 - = Back Del',
            'Tab Q W E R T Y U I O P [ ] \\ PgUp',
            "Caps A S D F G H J K L ; ' Enter PgDn",
            'Shift Z X C V B N M , . / Shift ↑ End',
            'Ctrl Win Alt Space Fn Ctrl ← ↓ →')
    widths = {79: 2, 2: 1.5, 80: 1.5, 3: 1.75, 81: 2.25, 4: 2.25, 70: 1.75,
              5: 1.25, 11: 1.25, 17: 1.25, 35: 6.25, 53: 1.25, 59: 1.25}
    offsets = {12: 2, 36: 6.5, 60: 11, 85: 15.25, 86: 15.25, 87: 15.25,
               82: 14.1, 88: 15.25, 77: 13.1}
    for row, (legends, leds) in enumerate(zip(rows, aula.ROWS)):
        x = 0
        for name, led in zip(legends.split(), leds, strict=True):
            x = offsets.get(led, x)
            width = widths.get(led, 1)
            yield led, name, QRectF(x, row + (0.25 if row else 0), width, 1)
            x += width


class _Key(QAbstractButton):
    rgb = (0, 0, 0)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        halo, cap, top, _ = _inks(self.rgb)
        rect = QRectF(self.rect())
        p.setPen(Qt.NoPen)
        if halo:
            p.setBrush(halo)
            p.drawRoundedRect(rect, 5, 5)
        p.setBrush(cap)
        p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 4, 4)
        if self.hasFocus():
            p.setPen(QPen(Qt.white, 2))
        p.setBrush(top)
        p.drawRoundedRect(rect.adjusted(3, 2, -3, -4), 3, 3)
        p.setPen(Qt.white if top.color().lightness() < 130 else Qt.black)
        font = self.font()
        font.setPixelSize(max(10, int(self.height() * 0.3)))
        p.setFont(font)
        p.drawText(rect.adjusted(0, 0, 0, -2), Qt.AlignCenter, self.text())
        p.end()


class Board(QWidget):
    painted = Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(260)
        self.keys = {}
        for led, name, rect in _layout():
            key = _Key(self)
            key.setText(name)
            key.clicked.connect(lambda checked=False, led=led: self.painted.emit(led))
            self.keys[led] = key, rect

    def _bounds(self):
        unit = min(self.width() / 17, self.height() / 7)
        return unit, QPointF((self.width() - 16.25 * unit) / 2, (self.height() - 6.25 * unit) / 2)

    def resizeEvent(self, event):
        unit, origin = self._bounds()
        for key, rect in self.keys.values():
            key.setGeometry(QRectF(origin + rect.topLeft() * unit, rect.size() * unit).toRect())

    def paintEvent(self, event):
        unit, origin = self._bounds()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(origin)
        p.scale(unit, unit)
        p.setPen(QPen(QColor('#52555e'), 0.04))
        p.setBrush(QColor('#18191e'))
        p.drawRoundedRect(QRectF(-0.32, -0.32, 16.89, 6.89), 0.32, 0.32)
        p.setBrush(QColor('#35373f'))
        p.drawEllipse(QPointF(15.72, 0.49), 0.49, 0.49)
        p.setPen(QPen(QColor('#d6d7dc'), 0.06))
        p.drawLine(QPointF(15.72, 0.09), QPointF(15.72, 0.26))
        p.end()

    def preview(self, light, model):
        self.keys[59][0].setText('한자' if model.endswith(' KR') else 'Ctrl')
        for led, (key, rect) in self.keys.items():
            if light.keys is not None:
                rgb = tuple(light.keys[led::aula.PLANE])
            elif light.effect in (0, aula.PER_KEY):
                rgb = (0, 0, 0)
            else:
                # A static colour sample. The keyboard runs the animations itself.
                rgb = light.rgb or (175, 175, 175)  # neutral preview if the palette could not be read
                if light.multicolour or light.effect not in aula.COLOUR:
                    hue = int(rect.center().x() * 20 + rect.y() * 12) % 360
                    rgb = QColor.fromHsv(hue, 200, 255).getRgb()[:3]
                rgb = tuple(channel * light.brightness // 9 for channel in rgb)
            key.rgb = rgb
            key.setEnabled(light.keys is not None)
            key.setCursor(Qt.PointingHandCursor if key.isEnabled() else Qt.ArrowCursor)
            key.setAccessibleName(f'{key.text()} {QColor(*rgb).name()}')
            key.update()


class AulaPage(QWidget):
    def __init__(self, link):
        super().__init__()
        from .window import ColorButton
        self.link = link
        self.saving = False
        self.snapshot = self.light = None
        self.brush = (255, 209, 220)
        self._filling = False
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(ss.ITEMS)
        self.model = ss.label('', ss.SMALL, role='dim')
        column.addWidget(self.model)
        self.board = Board()
        self.board.painted.connect(self._paint)
        column.addWidget(self.board)
        self.frame, items = ss.section('Lighting')
        column.addWidget(self.frame)
        rows = ss.form()
        items.addLayout(rows)
        self.effect = PickCombo()
        self.effect.setAccessibleName('Effect')
        self.effect.setMinimumWidth(185)
        rows.addRow('Effect', self.effect)
        self.effect.currentIndexChanged.connect(self._select)
        self.brightness = QSlider(Qt.Horizontal)
        self.brightness.setRange(0, 9)
        self.brightness.setAccessibleName('Brightness')
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(0, 4)
        self.speed.setAccessibleName('Speed')
        for name, slider in (('Brightness', self.brightness), ('Speed', self.speed)):
            rows.addRow(name, slider)
            slider.valueChanged.connect(self._edit)
        self.colours = PickCombo()
        self.colours.addItems(['Single colour', 'Multicolour'])
        self.colours.setAccessibleName('Colour mode')
        self.colours.setMinimumWidth(185)
        self.colours.currentIndexChanged.connect(self._edit)
        rows.addRow('Colour mode', self.colours)
        self.colour = ColorButton(self._colour, live=False)
        self.colour.setAccessibleName('Choose colour')
        self.fill = QPushButton('Fill all keys')
        self.fill.clicked.connect(lambda: self._paint(None))
        self.fill.setCursor(Qt.PointingHandCursor)
        colour_row = QHBoxLayout()
        colour_row.addWidget(self.colour)
        colour_row.addWidget(self.fill)
        colour_row.addStretch()
        rows.addRow('Colour', colour_row)
        self.rows = rows
        self.hint = ss.note('')
        items.addWidget(self.hint)
        self.status = ss.note('')
        column.addWidget(self.status)
        actions = QHBoxLayout()
        self.reload = QPushButton('Reload')
        self.reload.clicked.connect(lambda: self._send(None))
        self.save = QPushButton('Apply lighting')
        self.save.setProperty('role', 'primary')
        self.save.clicked.connect(lambda: self._send(self.light))
        actions.addStretch()
        for button in (self.reload, self.save):
            button.setCursor(Qt.PointingHandCursor)
            actions.addWidget(button)
        column.addLayout(actions)
        column.addStretch(1)

    def show_device(self, model, snapshot, message):
        self.saving = False
        if model == aularadio.NAME:
            self.model.setText('2.4 GHz receiver · F75-compatible lighting')
        else:
            self.model.setText(f'{model} · USB' if model in aula.MODELS.values() else model)
        self.snapshot = snapshot
        self.light = None
        self.reload.setEnabled(True)
        self.frame.setEnabled(True)
        self.board.setEnabled(True)
        self.board.setVisible(snapshot is not None)
        self.frame.setVisible(snapshot is not None)
        self.save.setEnabled(False)
        if snapshot:
            self._filling = True
            self.effect.clear()
            for code, name in aula.EFFECTS.items():
                if code != aula.PER_KEY or not snapshot.wireless or snapshot.current.effect == code:
                    self.effect.addItem(name, code)
            self.effect.setCurrentIndex(self.effect.findData(snapshot.current.effect))
            self._filling = False
            self._select()
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _select(self):
        if self._filling or not self.snapshot:
            return
        self.light = self.snapshot.lighting(self.effect.currentData())
        self._filling = True
        self.brightness.setValue(self.light.brightness)
        self.speed.setValue(4 - self.light.speed)
        self.colours.setCurrentIndex(int(self.light.multicolour))
        self._filling = False
        self._preview()

    def _edit(self):
        if self.light and not self._filling:
            self.light = replace(self.light, brightness=self.brightness.value(), speed=4 - self.speed.value(),
                                 multicolour=bool(self.colours.currentIndex()))
            self._preview()

    def _colour(self, rgb):
        if not self.light:
            return
        if self.light.effect == aula.PER_KEY:
            self.brush = rgb
        else:
            self.light = replace(self.light, rgb=rgb)
        self._preview()

    def _paint(self, led):
        if not self.light or not self.light.keys:
            return
        data = bytearray(self.light.keys)
        for index in aula.LEDS if led is None else (led,):
            data[index::aula.PLANE] = bytes(self.brush)
        self.light = replace(self.light, keys=bytes(data))
        self._preview()

    def _preview(self):
        light = self.light
        custom = light.effect == aula.PER_KEY
        selectable = light.effect in aula.COLOUR and bool(light.rgb)
        available = not custom or light.keys is not None
        self.rows.setRowVisible(self.brightness, light.effect not in (0, aula.PER_KEY))
        self.rows.setRowVisible(self.speed, light.effect not in (0, 1, aula.PER_KEY))
        self.rows.setRowVisible(self.colours, selectable)
        self.rows.setRowVisible(4, (custom and available) or (selectable and not light.multicolour))
        self.fill.setVisible(custom and available)
        if selectable or custom:
            self.colour.set_color(self.brush if custom else light.rgb)
        hints = []
        if custom and self.snapshot.wireless:
            hints.append('Connect by USB to edit per-key colours.')
        elif not available:
            hints.append('Could not read the key colours. Select another effect or reload.')
        elif custom:
            hints.append('Choose a colour and select keys above.' if any(light.keys) else
                         'Select Off to turn off all keys, or add a colour to this layout.')
        else:
            if light.effect and not light.brightness:
                hints.append('Brightness is zero. Move the slider to turn on the lights.')
            if light.effect in aula.COLOUR and not selectable:
                hints.append('Could not read the colours. Connect by USB to edit them.')
        self.hint.setText(' '.join(hints))
        self.hint.setVisible(bool(hints))
        self.board.setVisible(available)
        self.board.preview(light, self.snapshot.model)
        self.status.hide()
        self.save.setEnabled(available and (not custom or any(light.keys)) and light != self.snapshot.current)

    def _send(self, wanted):
        snapshot = self.snapshot
        if wanted is not None:
            if not snapshot or not self.save.isEnabled():
                return
            if snapshot.wireless:
                # Shared receiver IDs cannot establish the paired keyboard model.
                confirmed = ask(self, 'Apply lighting to an AULA F75?',
                                'This receiver does not identify the keyboard. Apply only if an AULA F75 is paired.',
                                'Apply lighting')
                if not confirmed or self.snapshot is not snapshot:
                    return
        self.saving = wanted is not None
        self.save.setEnabled(False)
        self.reload.setEnabled(False)
        self.board.setEnabled(False)
        self.frame.setEnabled(False)
        self.status.setText('Saving lighting…' if wanted else 'Reading lighting…')
        self.status.show()
        self.link.request(snapshot, wanted)
