"""The device pages beside the keyboard's - Memory and Motherboard, each with its RGB Sync switch and
a lighting of its own - and the RGB Sync page, which sets the lighting the synced devices share."""

from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QObject, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from .. import fusion, pc, ram
from .. import state as st
from . import suitesettings as ss
from . import theme

SYNC = 'RGB Sync'
SYNC_ABOUT = 'Uses the lighting shared by all synced devices. Set on the RGB Sync page while two or more ' \
             'devices are synced.'
MATCH = 'Match all'
MATCH_ABOUT = 'One lighting for every header on this motherboard. Turn off to give each header its own again.'
NOT_SET = 'Not set yet'
OFF = 0                 # an Effect list's first choice: the device's lighting off


class _Slider(QSlider):
    """A slider that asks for the height of what stands beside it. Asked for each time, not set: a
    style sheet put on again (the wallpaper read, light to dark) sets a height back to its own."""

    _beside: QWidget | None = None

    def stand_beside(self, other: QWidget) -> None:
        self._beside = other
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        size, other = super().sizeHint(), self._beside
        if other is not None:
            size.setHeight(max(size.height(), other.minimumHeight(),
                               min(other.sizeHint().height(), other.maximumHeight())))
        return size


def _slider(changed, least: int = 160) -> _Slider:
    slider = _Slider(Qt.Horizontal)
    slider.setRange(0, 255)
    slider.setMinimumWidth(least)
    slider.valueChanged.connect(changed)
    return slider


class _Lighting(QWidget):
    """An effect, its colours, speed and brightness, in two columns: the effect and its colours,
    then its speed and brightness - or in one, stacked. effects: number -> (name, ..., (first
    colour, second colour, speed)) - the needs last."""

    changed = Signal()

    def __init__(self, effects: dict, stacked: bool = False):
        super().__init__()
        from .window import ColorButton
        self.effects = effects
        self._filling = False
        self._colours = {'a': pc.PINK, 'b': pc.ROSE}
        self.form = ss.form()
        self.form2 = self.form if stacked else ss.form()
        self.effect = QComboBox()
        self._choices(effects, OFF)
        self.effect.currentIndexChanged.connect(self._changed)
        self.form.addRow(ss.label('Effect'), self.effect)
        self.a = ColorButton(lambda rgb: self._colour('a', rgb))
        self.a_name = ss.label('Colour')
        self.form.addRow(self.a_name, self.a)
        self.b = ColorButton(lambda rgb: self._colour('b', rgb))
        self.b_name = ss.label('Second colour')
        self.form.addRow(self.b_name, self.b)
        self.speed = _slider(self._changed)
        self.speed_name = ss.label('Speed')
        self.form2.addRow(self.speed_name, self.speed)
        self.bright = _slider(self._changed)
        self.form2.addRow(ss.label('Brightness'), self.bright)
        columns = QHBoxLayout(self)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(32)
        columns.addLayout(self.form, 1)
        columns.setAlignment(self.form, Qt.AlignTop)
        if not stacked:
            columns.addLayout(self.form2, 1)
            columns.setAlignment(self.form2, Qt.AlignTop)

    def _level(self) -> None:
        """Two columns, the same rows: each slider as tall as what stands beside it, or the names of
        a row would not be on one line. (Stacked, nothing is beside them.)"""
        if self.form2 is self.form:
            return
        beside = [w for w in (self.effect, self.a, self.b) if self.form.isRowVisible(w)]
        sliders = [w for w in (self.speed, self.bright) if self.form2.isRowVisible(w)]
        for i, slider in enumerate(sliders):
            slider.stand_beside(beside[i] if i < len(beside) else self.effect)

    def _choices(self, effects, selected):
        with QSignalBlocker(self.effect):
            self.effect.clear()
            self.effect.addItem('Off', OFF)
            for number, entry in effects.items():
                self.effect.addItem(entry[0], number)
            self.effect.setCurrentIndex(self.effect.findData(selected))

    def board_choices(self, single_rgb: bool) -> None:
        """Changing the available effects on discovery must not count as a user edit."""
        choices = ({n: pc.BOARD_EFFECTS[n] for n in fusion.EFFECTS} if single_rgb else pc.BOARD_EFFECTS)
        selected = self.effect.currentData()
        if single_rgb and selected != OFF:
            selected = fusion.nearest(selected)
        self._choices(choices, selected)
        self._shown()

    @property
    def colours(self) -> tuple:
        return self._colours['a'], self._colours['b']

    def fill(self, effect: int, a, b, speed: int, bright: int) -> None:
        self._filling = True
        try:
            index = self.effect.findData(effect)
            self.effect.setCurrentIndex(index if index >= 0 else 1)
            self._colours = {'a': tuple(a), 'b': tuple(b)}
            self.a.set_color(a)
            self.b.set_color(b)
            self.speed.setValue(speed)
            self.bright.setValue(bright)
        finally:
            self._filling = False
        self._shown()

    def _shown(self) -> None:
        effect = self.effect.currentData()
        first, second, speed = self.effects[effect][-1] if effect in self.effects else (None, None, False)
        on = effect != OFF
        for form, widget, name, show in ((self.form, self.a, self.a_name, first),
                                         (self.form, self.b, self.b_name, second),
                                         (self.form2, self.speed, self.speed_name, speed)):
            form.setRowVisible(widget, bool(show))
            if isinstance(show, str):
                name.setText(show)
        self._level()
        for form in (self.form, self.form2):
            for i in range(form.rowCount()):
                for role in (form.ItemRole.LabelRole, form.ItemRole.FieldRole):
                    item = form.itemAt(i, role)
                    if item and item.widget() and item.widget() is not self.effect:
                        item.widget().setEnabled(on)

    def _changed(self, *_) -> None:
        self._shown()
        if not self._filling:
            self.changed.emit()

    def _colour(self, which: str, rgb) -> None:
        self._colours[which] = tuple(rgb)
        (self.a if which == 'a' else self.b).set_color(rgb)
        if not self._filling:
            self.changed.emit()


class _Strip(QWidget):
    """A header's lighting at a glance: its colour at its brightness, a rainbow for an effect with
    colours of its own, or an empty strip while it is off."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(72, 12)
        self._part = pc.Part(on=False)

    def show_part(self, part: pc.Part) -> None:
        self._part = part
        self.update()

    def paintEvent(self, event):
        part = self._part
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        edge = QColor(theme.colors().dim)
        edge.setAlpha(110)
        p.setPen(QPen(edge, 1))
        if part.on and part.bright:
            if pc.BOARD_EFFECTS[part.effect][-1][0]:
                p.setBrush(QColor(*(c * part.bright // 255 for c in part.a)))
            else:
                run = QLinearGradient(0, 0, self.width(), 0)
                for i in range(7):
                    run.setColorAt(i / 6, QColor.fromHsv(i * 60 % 360, 190, part.bright))
                p.setBrush(run)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)


class _Header(QWidget):
    """One header's card: its name, what it shows, and its own lighting."""

    changed = Signal(str)               # its key

    def __init__(self, key: str, name: str):
        super().__init__()
        self.key = key
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        frame, items = ss.section('')
        top = QHBoxLayout()
        top.setSpacing(12)
        self.name = ss.label(name, weight=QFont.DemiBold)
        top.addWidget(self.name, 1)
        self.status = ss.label(NOT_SET, ss.SMALL, role='dim')
        top.addWidget(self.status)
        self.strip = _Strip()
        top.addWidget(self.strip)
        items.addLayout(top)
        self.editor = editor = _Lighting(pc.BOARD_EFFECTS, stacked=True)
        for widget, what in ((editor.effect, 'effect'), (editor.a, 'colour'), (editor.speed, 'speed'),
                             (editor.bright, 'brightness')):
            widget.setAccessibleName(f'{name} {what}')
        editor.changed.connect(lambda: self.changed.emit(self.key))
        items.addWidget(editor)
        items.addStretch(1)
        column.addWidget(frame)

    def show_part(self, part: pc.Part, unset: bool) -> None:
        self.status.setVisible(unset)
        self.strip.setVisible(not unset)
        self.strip.show_part(part)
        self.editor.a._live = self.editor.b._live = not unset


def _fill(editor: _Lighting, part: pc.Part) -> None:
    editor.fill(part.effect if part.on else OFF, part.a, part.b, part.speed, part.bright)


def _read(editor: _Lighting, before: pc.Part) -> pc.Part:
    """What an editor is set to; while it is off, the effect it had is kept."""
    effect = editor.effect.currentData()
    a, b = editor.colours
    return pc.replace(before, on=effect != OFF, effect=effect if effect != OFF else before.effect, a=a, b=b,
                      speed=editor.speed.value(), bright=editor.bright.value())


class PartControls(QWidget):
    """A device's page: what was detected, its RGB Sync switch, and its own lighting - shown while
    the device isn't showing the shared lighting. A motherboard with several headers has a card for
    each, all in view, and a switch that matches them all."""

    changed = Signal(str, object)       # the part, its setting (pc.Part)

    def __init__(self, part: str, title: str):
        super().__init__()
        self.part = part
        self._filling = False
        self._own_shown = True
        self._found = False
        self._base = pc.Part()
        self.headers: dict[str, _Header] = {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(ss.ITEMS)

        self.frame, items = ss.section(title)
        self.where = ss.label('', ss.SMALL, role='dim', wrap=True)
        items.addWidget(self.where)
        self.problem = ss.label('', ss.SMALL, role='error', wrap=True)
        self.problem.hide()
        items.addWidget(self.problem)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        self.buttons.addStretch(1)
        items.addLayout(self.buttons)
        self.settings = QWidget()
        rows = QVBoxLayout(self.settings)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(ss.ITEMS)
        row, self.sync = ss.switch(SYNC, SYNC_ABOUT, True)
        self._unset = False
        self.sync.toggled.connect(self._sync_changed)
        rows.addWidget(row)
        items.addWidget(self.settings)
        column.addWidget(self.frame)

        self.own_frame, items = ss.section('Lighting')
        self.match_row, self.match = ss.switch(MATCH, MATCH_ABOUT, False)
        self.match.toggled.connect(self._match_changed)
        self.match_row.hide()
        items.addWidget(self.match_row)
        self.unset_note = ss.note('Not set on this page yet. The lights stay as they are until you change a '
                                  'setting here.')
        self.unset_note.hide()
        items.addWidget(self.unset_note)
        self.own = _Lighting(pc.EFFECTS[part])
        self.own.changed.connect(self._changed)
        items.addWidget(self.own)
        column.addWidget(self.own_frame)
        self.cards = QWidget()
        self.grid = QGridLayout(self.cards)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(ss.ITEMS)
        for side in (0, 1):
            self.grid.setColumnStretch(side, 1)
        column.addWidget(self.cards)
        column.addStretch(1)
        self._place()

    # kept for the tests and the window: the controls inside the lighting section
    @property
    def effect(self):
        return self.own.effect

    def add_button(self, button: QPushButton) -> None:
        button.setCursor(Qt.PointingHandCursor)
        self.buttons.insertWidget(self.buttons.count() - 1, button)

    def found(self, where: str, found: bool, problem: str = '') -> None:
        """What was detected (or why nothing was): the settings show only for a device present."""
        self._found = found
        self.where.setText(where)
        self.where.setVisible(bool(where))
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self._place()

    def show_own(self, shown: bool) -> None:
        """Its own lighting shows while it isn't showing the shared one."""
        self._own_shown = shown
        self._place()

    def show_unset(self, unset: bool) -> None:
        """Says that the lights are not yet what the controls show. Until they are, a colour is sent
        only once accepted: there is none to put back should the picker be cancelled."""
        self._unset = unset
        self._show_state()

    def set_zones(self, zones) -> None:
        """The motherboard's headers, a card for each; one alone needs only the lighting itself."""
        names = {pc.zone_key(zone): zone.name for zone in zones} if len(zones) > 1 else {}
        if list(names) != list(self.headers):
            for card in self.headers.values():
                self.grid.removeWidget(card)
                card.hide()
                card.deleteLater()
            self.headers = {}
            for i, (key, name) in enumerate(names.items()):
                card = self.headers[key] = _Header(key, name)
                card.changed.connect(self._header_changed)
                self.grid.addWidget(card, i // 2, i % 2)
        self._show_lighting()

    def _show_lighting(self) -> None:
        """Every control as the setting has it."""
        with QSignalBlocker(self.match):
            self.match.setChecked(self._base.merged)
        _fill(self.own, self._base)
        for key, card in self.headers.items():
            _fill(card.editor, self._base.zones.get(key, self._base))
        self._show_state()
        self._place()

    def _show_state(self) -> None:
        """Which lights are not yet what the controls show, and what each header shows."""
        self.unset_note.setVisible(self._unset)
        self.own.a._live = self.own.b._live = not self._unset
        for key, card in self.headers.items():
            card.show_part(self._base.zones.get(key, self._base), self._unset or self._base.zone(key) is None)

    def _match_changed(self, on: bool) -> None:
        base = pc.replace(self._base, partial=self._base.partial or self._unset)
        self._base = pc.match_zones(base, self.headers) if on else pc.replace(self._base, merged=False)
        self._show_lighting()
        self.changed.emit(self.part, self._base)

    def _header_changed(self, key: str) -> None:
        base = self._base
        own = _read(self.headers[key].editor, base.zones.get(key, base))
        own = pc.replace(own, zones={}, sync=False, partial=False)
        self._base = pc.replace(base, zones={**base.zones, key: own}, partial=base.partial or self._unset)
        self._show_state()
        self.changed.emit(self.part, self._base)

    def _sync_changed(self, on):
        if not self._filling:
            self._base = pc.replace(self._base, sync=on)
            self.changed.emit(self.part, self._base)

    def _place(self) -> None:
        self.settings.setVisible(self._found)
        shown = self._found and self._own_shown
        self.own_frame.setVisible(shown)
        self.match_row.setVisible(bool(self.headers))
        each = bool(self.headers) and not self._base.merged
        self.own.setVisible(not each)
        self.cards.setVisible(shown and each)

    def fill(self, part: pc.Part) -> None:
        self._filling = True
        try:
            self._base = part
            self.sync.setChecked(part.sync)
            self._show_lighting()
        finally:
            self._filling = False

    def _changed(self) -> None:
        self._base = pc.replace(_read(self.own, self._base), partial=False)
        self.changed.emit(self.part, self._base)


def _sticks(sticks) -> str:
    names = Counter(stick.name for stick in sticks)
    return ', '.join(f'{name} × {count}' for name, count in names.items())


class Devices(QObject):
    """The Memory and Motherboard pages, and what each shows of its device's state."""

    lighting = Signal(str, object)      # the memory's or the motherboard's setting changed
    setup_asked = Signal(str)           # '--install' or '--uninstall'
    sign_in_changed = Signal(bool)      # set the board's lighting again at Windows sign-in

    def __init__(self):
        super().__init__()
        self.memory = PartControls('ram', 'Memory')
        self.install = QPushButton('Install service')
        self.install.clicked.connect(lambda: self._setup('--install'))
        self.memory.add_button(self.install)
        self.board = PartControls('board', 'Motherboard')
        self.sign_row, self.sign_in = ss.switch(
            'Set again when Windows starts',
            'Restore your motherboard lighting when you sign in to Windows.', True)
        self.sign_row.hide()
        self.sign_in.toggled.connect(self.sign_in_changed.emit)
        self.board.settings.layout().addWidget(self.sign_row)
        for part in (self.memory, self.board):
            part.changed.connect(self.lighting.emit)
        self._answer = ram.Answer(ram.STARTING)
        self._icue = False
        self._installing = False
        self.zones = None
        self.show_memory(self._answer)
        self.show_board(None)

    def fill(self, parts: dict) -> None:
        self.memory.fill(parts['ram'])
        self.board.fill(parts['board'])

    def show_unset(self, unset: set) -> None:
        self.memory.show_unset('ram' in unset)
        self.board.show_unset('board' in unset)

    def names(self) -> dict:
        """Each detected device's name, for the RGB Sync page."""
        names = {}
        if self._answer.status == ram.READY:
            names['ram'] = _sticks(self._answer.sticks)
        if self.zones is not None:
            names['board'] = self.zones[0].brand if self.zones else 'Motherboard'
        return names

    def _setup(self, action: str) -> None:
        if not ram.dotnet():
            self.memory.found(self.memory.where.text(), False,
                              'The Keyglow Lights service requires the Microsoft .NET 10 Desktop Runtime, which is '
                              'not installed.')
            return
        self._installing = True
        self.install.setEnabled(False)
        self.memory.found('Waiting for administrator approval.', False)
        self.setup_asked.emit(action)

    def setup_done(self, words: str) -> None:
        self._installing = False
        self.install.setEnabled(True)
        self.show_memory(self._answer, words)

    def show_icue(self, running: bool) -> None:
        self._icue = running
        self.show_memory(self._answer)

    def show_memory(self, answer: ram.Answer, problem: str = '') -> None:
        self._answer = answer
        if self._installing:
            return
        status = answer.status
        found = status == ram.READY
        update = found and ram.outdated()
        self.install.setText('Update service' if update else 'Install service')
        self.install.setVisible(status == ram.NOT_INSTALLED or update)
        if status == ram.READY:
            where = _sticks(answer.sticks)
        elif status == ram.NOT_INSTALLED:
            where = ('Memory lighting requires the Keyglow Lights service. Installation requires administrator '
                     'approval.')
        elif status == ram.NO_PAWNIO:
            where = ''
            problem = problem or 'The Keyglow Lights service requires PawnIO, which is not installed (pawnio.eu).'
        elif status == ram.NO_MEMORY:
            where = 'No supported RGB memory detected. Supported: Corsair Vengeance RGB, Dominator Platinum RGB, ' \
                    'Dominator Titanium RGB.'
        elif status == ram.FAILED:
            where = ''
            problem = problem or f'The Keyglow Lights service could not access the memory: {answer.message}.'
        else:
            where = 'Detecting memory.'
        if found and self._icue and not problem:
            problem = 'Corsair iCUE is running and overrides memory lighting. Close iCUE and disable it at startup.'
        self.memory.found(where, found, problem)

    def show_board(self, zones) -> None:
        self.zones = zones
        self.sign_row.setVisible(can_restore(zones))
        if zones is None:
            self.board.found('No supported motherboard detected. Keyglow supports ASRock Polychrome RGB, '
                             f'ASUS Aura and the GIGABYTE {fusion.MODEL}.', False)
            return
        self.board.set_zones(zones)
        self.board.own.board_choices(bool(zones) and isinstance(zones[0], fusion.Zone))
        self.board.found((zones[0].brand if zones else '') + ': ' + ', '.join(zone.name for zone in zones), True)


class SyncPage(QWidget):
    """RGB Sync: which devices share the lighting, the lighting itself, and themes for it."""

    changed = Signal(object)            # the shared lighting set here (st.State)

    def __init__(self, themes: QWidget):
        super().__init__()
        self._lighting = st.State()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(ss.ITEMS)
        frame, items = ss.section('Synced devices')
        self.members = ss.label('', ss.SMALL, role='dim', wrap=True)
        items.addWidget(self.members)
        column.addWidget(frame)
        frame, items = ss.section('Lighting')
        self.editor = _Lighting(pc.SYNC_EFFECTS)
        self.editor.changed.connect(self._changed)
        items.addWidget(self.editor)
        column.addWidget(frame)
        frame, items = ss.section('Themes')
        items.addWidget(themes)
        column.addWidget(frame)
        column.addStretch(1)

    def show_members(self, names: list) -> None:
        self.members.setText(', '.join(names))

    def fill(self, lighting: st.State) -> None:
        """Shows the shared lighting: the nearest of this page's effects, and its colours."""
        self._lighting = lighting.copy()
        effect = pc.sync_effect(lighting)
        zone = lighting.keys if lighting.on & st.ON_KEYS or not lighting.on & st.ON_EDGE else lighting.edge
        self.editor.fill(effect, zone.a, zone.b, zone.speed, lighting.master * zone.bright // 255)

    def _changed(self) -> None:
        editor = self.editor
        a, b = editor.colours
        self._lighting = pc.sync_lighting(self._lighting, editor.effect.currentData(), a, b, editor.speed.value(),
                                          editor.bright.value())
        self.changed.emit(self._lighting.copy())


def can_restore(zones) -> bool:
    return bool(zones) and zones[0].brand in ('ASUS Aura', fusion.Zone.brand)
