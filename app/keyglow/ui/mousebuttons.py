"""The Mouse page's DPI light and button settings, and the dialogs for a shortcut, rapid fire and a macro.
A mouse offers them or not (lamzu.Settings.light, lamzu.Model.buttons); the page hides the rest."""

from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QListWidget,
                               QPushButton, QSpinBox, QVBoxLayout)

from .. import lamzu, mousekeys
from . import suitesettings as ss
from . import suitetoast, theme

LIGHT_MODES = (('off', 'Off'), ('steady', 'Steady'), ('breathing', 'Breathing'))
BRIGHTNESS = ((0x55, 'Low'), (0xAA, 'Medium'), (0xFF, 'High'))
SPEEDS = ((10, 'Slow'), (15, 'Medium'), (20, 'Fast'))
LIGHT_NOTE = 'The light under the mouse shows the colour of the active stage.'
LEFT_NOTE = 'One button must stay as Left click. To change it, set another button to Left click first.'
DEFAULTS = ('left', 'right', 'middle', 'back', 'forward', 'dpi_cycle')
PICKS = {'keys': 'Keyboard shortcut…', 'fire': 'Rapid fire…', 'macro': 'Macro…'}
MOUSE_STEPS = tuple(('button', code, mousekeys.JOBS[name]) for code, name in
                    enumerate(('left', 'right', 'middle', 'back', 'forward'))) + (
    ('scroll', 1, 'Scroll up'), ('scroll', -1, 'Scroll down'))
DELAY_MAX = 0xFFFF
STEP_DELAY = 30
# Keys that move a closed combo box from entry to entry.
STEPPING = (Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown)


# --- keys ---------------------------------------------------------------------------------------

def _scan_table() -> dict[int, int]:
    """Windows scan code (set 1, 0x100 for an extended key) -> USB keyboard usage."""
    table = {}
    for first, keys in ((0x02, '1234567890'), (0x10, 'QWERTYUIOP'), (0x1E, 'ASDFGHJKL'), (0x2C, 'ZXCVBNM')):
        for i, key in enumerate(keys):
            table[first + i] = 0x1E + '1234567890'.index(key) if key.isdigit() else 0x04 + ord(key) - ord('A')
    table |= {0x01: 0x29, 0x0C: 0x2D, 0x0D: 0x2E, 0x0E: 0x2A, 0x0F: 0x2B, 0x1A: 0x2F, 0x1B: 0x30, 0x1C: 0x28,
              0x1D: 0xE0, 0x27: 0x33, 0x28: 0x34, 0x29: 0x35, 0x2A: 0xE1, 0x2B: 0x31, 0x33: 0x36, 0x34: 0x37,
              0x35: 0x38, 0x36: 0xE5, 0x37: 0x55, 0x38: 0xE2, 0x39: 0x2C, 0x3A: 0x39, 0x45: 0x48, 0x46: 0x47,
              0x47: 0x5F, 0x48: 0x60, 0x49: 0x61, 0x4A: 0x56, 0x4B: 0x5C, 0x4C: 0x5D, 0x4D: 0x5E, 0x4E: 0x57,
              0x4F: 0x59, 0x50: 0x5A, 0x51: 0x5B, 0x52: 0x62, 0x53: 0x63, 0x54: 0x46, 0x56: 0x64, 0x57: 0x44,
              0x58: 0x45, 0x76: 0x73}
    table |= {0x3B + i: 0x3A + i for i in range(10)} | {0x64 + i: 0x68 + i for i in range(11)}
    table |= {0x11C: 0x58, 0x11D: 0xE4, 0x135: 0x54, 0x137: 0x46, 0x138: 0xE6, 0x145: 0x53, 0x146: 0x48,
              0x147: 0x4A, 0x148: 0x52, 0x149: 0x4B, 0x14B: 0x50, 0x14D: 0x4F, 0x14F: 0x4D, 0x150: 0x51,
              0x151: 0x4E, 0x152: 0x49, 0x153: 0x4C, 0x15B: 0xE3, 0x15C: 0xE7, 0x15D: 0x65}
    return table


SCAN_USAGES = _scan_table()


def _qt_table() -> dict[int, int]:
    table = {int(Qt.Key_A) + i: 0x04 + i for i in range(26)}
    table |= {ord(c): 0x1E + i for i, c in enumerate('1234567890')}
    table |= {int(Qt.Key_F1) + i: (0x3A + i if i < 12 else 0x68 + i - 12) for i in range(24)}
    named = dict(Return=0x28, Enter=0x58, Escape=0x29, Backspace=0x2A, Tab=0x2B, Backtab=0x2B, Space=0x2C,
                 Minus=0x2D, Equal=0x2E, BracketLeft=0x2F, BracketRight=0x30, Backslash=0x31, Semicolon=0x33,
                 Apostrophe=0x34, QuoteLeft=0x35, Comma=0x36, Period=0x37, Slash=0x38, CapsLock=0x39, Print=0x46,
                 ScrollLock=0x47, Pause=0x48, Insert=0x49, Home=0x4A, PageUp=0x4B, Delete=0x4C, End=0x4D,
                 PageDown=0x4E, Right=0x4F, Left=0x50, Down=0x51, Up=0x52, NumLock=0x53, Menu=0x65,
                 Control=0xE0, Shift=0xE1, Alt=0xE2, Meta=0xE3, AltGr=0xE6)
    return table | {int(getattr(Qt, f'Key_{name}')): usage for name, usage in named.items()}


QT_USAGES = _qt_table()


def usage_for(scan: int, key: int) -> int:
    """The USB usage of a key event, by where the key is (its scan code), else by what Qt calls it; 0 unknown."""
    return SCAN_USAGES.get(scan) or QT_USAGES.get(key, 0)


def modifier_bit(usage: int) -> int:
    return 1 << (usage - 0xE0) if 0xE0 <= usage <= 0xE7 else 0


def with_held(bits: int, held) -> int:
    """bits plus Qt's modifiers, for one held since before the recording began."""
    for i, flag in enumerate((Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier, Qt.MetaModifier)):
        if held & flag and not bits & (0x11 << i):
            bits |= 1 << i
    return bits


# --- what things are called ---------------------------------------------------------------------

def _count(n: int, word: str) -> str:
    return f'{n} {word}' if n == 1 else f'{n} {word}s'


def summary(button: mousekeys.Button) -> str:
    """The details of a detailed job; '' for the others."""
    if button.kind == 'keys':
        return mousekeys.shortcut_name(button.modifiers, button.key)
    if button.kind == 'fire':
        return f'{_count(button.count, "click")}, {button.interval} ms apart'
    if button.kind == 'macro' and button.macro is not None:
        macro = button.macro
        how = mousekeys.REPEATS.get(macro.repeat, macro.repeat).lower()
        if macro.repeat == 'loop':
            how = 'once' if macro.count == 1 else f'{macro.count} times'
        return f'{_count(len(macro.actions), "step")}, {how}'
    return ''


def step_name(action: mousekeys.Action) -> str:
    if action.kind == 'scroll':
        return 'Scroll up' if action.code > 0 else 'Scroll down'
    if action.kind == 'key':
        what = mousekeys.MODIFIER_USAGES.get(action.code) or mousekeys.KEYS.get(action.code, f'Key {action.code:#04x}')
    else:
        what = next((name for kind, code, name in MOUSE_STEPS if (kind, code) == ('button', action.code)), 'Button')
    return f'{"Press" if action.down else "Release"} {what}'


def unreleased(actions) -> list[int]:
    """The steps that press something no later step releases."""
    held: dict[tuple[str, int], list[int]] = {}
    for i, action in enumerate(actions):
        if action.kind == 'scroll':
            continue
        if action.down:
            held.setdefault((action.kind, action.code), []).append(i)
        else:
            held.pop((action.kind, action.code), None)
    return sorted(i for steps in held.values() for i in steps)


def macro_problem(actions) -> str:
    """Why these steps cannot be a macro, or ''."""
    if not actions:
        return 'Add at least one step.'
    if len(actions) > mousekeys.ACTIONS_MAX:
        return f'A macro holds at most {mousekeys.ACTIONS_MAX} steps.'
    left = unreleased(actions)
    if left:
        return f'Step {left[0] + 1} ({step_name(actions[left[0]])}) has no later release.'
    return ''


# --- the page -----------------------------------------------------------------------------------

class PickCombo(QComboBox):
    """A combo box whose every choice is written to the mouse: closed, no key or wheel passes over its entries."""

    def keyPressEvent(self, event):
        if event.key() in STEPPING:
            self.showPopup()
        elif event.text().strip() and event.text().isprintable():
            event.ignore()              # no type-ahead
        else:
            super().keyPressEvent(event)

    def inputMethodEvent(self, event):
        event.ignore()

    def wheelEvent(self, event):
        event.ignore()                  # the page scrolls


def _combo(name: str, items=(), width: int = 140, kind=QComboBox) -> QComboBox:
    combo = kind()
    combo.setAccessibleName(name)
    combo.setMinimumWidth(width)
    for value, text in items:
        combo.addItem(text, value)
    return combo


def _spin(name: str, low: int, high: int, value: int, suffix: str = '') -> QSpinBox:
    spin = QSpinBox()
    spin.setAccessibleName(name)
    spin.setRange(low, high)
    spin.setValue(value)
    spin.setSuffix(suffix)
    spin.setMinimumWidth(110)
    return spin


def _button(text: str, pressed=None, name: str = '') -> QPushButton:
    button = QPushButton(text)
    button.setAccessibleName(name or text)
    button.setCursor(Qt.PointingHandCursor)
    button.setAutoDefault(False)
    if pressed:
        button.clicked.connect(lambda _=False: pressed())
    return button


class LightGroup(QObject):
    """The DPI light's mode, brightness and speed. A stored value that is none of the choices is named as it
    is and kept until another is picked."""

    changed = Signal(object)            # lamzu.Light

    def __init__(self):
        super().__init__()
        self.value: lamzu.Light | None = None
        self._filling = False
        self.holder, items = ss.group('DPI light')
        rows = ss.form()
        self.mode = _combo('DPI light mode', LIGHT_MODES)
        self.brightness = _combo('DPI light brightness', BRIGHTNESS)
        self.speed = _combo('DPI light breathing speed', SPEEDS)
        for key, text, combo in (('mode', 'Mode', self.mode), ('brightness', 'Brightness', self.brightness),
                                 ('speed', 'Speed', self.speed)):
            rows.addRow(ss.label(text), combo)
            combo.currentIndexChanged.connect(lambda _=0, key=key, combo=combo: self._picked(key, combo))
        items.addLayout(rows)
        items.addWidget(ss.note(LIGHT_NOTE))

    def fill(self, light: lamzu.Light | None) -> None:
        self.value = light
        self.holder.setVisible(light is not None)
        if light is None:
            return
        self._filling = True
        try:
            self.mode.setCurrentIndex(self.mode.findData(light.mode))
            for combo, current, custom in ((self.brightness, light.brightness,
                                            f'Custom ({round(light.brightness * 100 / 255)}%)'),
                                           (self.speed, light.speed, f'Custom ({light.speed})')):
                if combo.count() > 3:       # the last light's own value
                    combo.removeItem(3)
                if combo.findData(current) < 0:
                    combo.addItem(custom, current)
                combo.setCurrentIndex(combo.findData(current))
            self.brightness.setEnabled(light.mode != 'off')
            self.speed.setEnabled(light.mode == 'breathing')
        finally:
            self._filling = False

    def _picked(self, key: str, combo: QComboBox) -> None:
        old = self.value
        if self._filling or old is None:
            return
        light = replace(old, **{key: combo.currentData()})
        if old.mode == 'off' and light.mode != 'off' and light.brightness not in dict(BRIGHTNESS):
            light = replace(light, brightness=BRIGHTNESS[-1][0])
        if light != old:
            self.fill(light)
            self.changed.emit(light)


class ButtonsSection(QObject):
    """One row per button that can be given another job."""

    changed = Signal(object)            # tuple of mousekeys.Button, as Model.buttons

    def __init__(self):
        super().__init__()
        self.value: tuple[mousekeys.Button, ...] = ()
        self.names: tuple[str, ...] = ()
        self._filling = False
        self.context = None             # (profile, model) the buttons are of; None while the mouse is not ready
        self._dialog: QDialog | None = None
        self.frame, items = ss.section('Buttons')
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(ss.ITEMS)
        self.grid.setColumnStretch(2, 1)
        items.addLayout(self.grid)
        self.rows: list[tuple] = []     # (name, combo, summary, edit button) per button
        self.note = ss.note(LEFT_NOTE)
        items.addWidget(self.note)
        self.restore = _button('Restore default buttons', self._restore)
        items.addWidget(self.restore, 0, Qt.AlignLeft)
        self.frame.hide()

    def follow(self, context) -> None:
        """Which profile of which mouse is shown: an open dialog about another one is closed."""
        if context != self.context:
            self.context = context
            if self._dialog is not None:
                self._dialog.reject()
        if context is None:
            self.value = ()

    def fill(self, buttons, names) -> None:
        self.value, self.names = tuple(buttons), tuple(names)
        count = min(len(self.value), len(self.names))
        self._filling = True
        try:
            while len(self.rows) > count:
                for widget in self.rows.pop():
                    widget.hide()
                    widget.deleteLater()
            while len(self.rows) < count:
                self._add_row(len(self.rows))
            lefts = [i for i, button in enumerate(self.value) if button.kind == 'left']
            self.note.setVisible(len(lefts) == 1)
            for i, (name, combo, detail, edit) in enumerate(self.rows):
                button = self.value[i]
                name.setText(self.names[i])
                combo.setAccessibleName(f'{self.names[i]} button')
                edit.setAccessibleName(f'Edit {self.names[i]} button')
                other = combo.findData('other')
                if button.kind == 'other' and other < 0:
                    combo.addItem(mousekeys.DETAILED['other'], 'other')
                elif button.kind != 'other' and other >= 0:
                    combo.removeItem(other)
                combo.setCurrentIndex(combo.findData(button.kind))
                combo.setEnabled(lefts != [i])
                combo.setToolTip(LEFT_NOTE if lefts == [i] else '')
                detail.setText(summary(button))
                edit.setVisible(button.kind in PICKS)
        finally:
            self._filling = False

    def _add_row(self, i: int) -> None:
        name = ss.label('')
        combo = _combo('', (*mousekeys.JOBS.items(), *PICKS.items()), 200, PickCombo)
        combo.currentIndexChanged.connect(lambda _=0, i=i: self._picked(i))
        detail = ss.label('', ss.SMALL, role='dim', wrap=True)
        detail.setTextFormat(Qt.PlainText)
        edit = _button('Edit', lambda i=i: self._open(i, self.value[i].kind) if i < len(self.value) else None)
        for column, widget in enumerate((name, combo, detail, edit)):
            self.grid.addWidget(widget, i, column)
        self.rows.append((name, combo, detail, edit))

    def _picked(self, i: int) -> None:
        kind = self.rows[i][1].currentData()
        if self._filling or i >= len(self.value) or kind is None or kind == self.value[i].kind:
            return
        if kind in PICKS:
            self._open(i, kind)
        else:
            self._set(i, mousekeys.Button(kind))

    def _open(self, i: int, kind: str) -> None:
        # Later: the dialog's event loop may refill or remove the very combo box that asked for it.
        QTimer.singleShot(0, self, lambda context=self.context: self._edit(i, kind, context))

    def _run(self, dialog: QDialog) -> int:
        self._dialog = dialog
        try:
            return dialog.exec()
        finally:
            self._dialog = None
            dialog.deleteLater()

    def _edit(self, i: int, kind: str, context) -> None:
        if self._dialog is not None or context != self.context or i >= len(self.value):
            return
        held = self.value[i]
        dialog = {'keys': ShortcutDialog, 'fire': FireDialog, 'macro': MacroDialog}[kind](held, self.frame.window())
        accepted = self._run(dialog) == QDialog.Accepted
        if context != self.context or i >= len(self.value) or self.value[i] != held:
            return                      # it was about something no longer shown
        if accepted:
            self._set(i, dialog.button())
        else:
            self.fill(self.value, self.names)

    def _set(self, i: int, button: mousekeys.Button) -> None:
        only_left = [n for n, b in enumerate(self.value) if b.kind == 'left'] == [i]
        if button == self.value[i] or (only_left and button.kind != 'left'):
            self.fill(self.value, self.names)
            return
        self._apply(self.value[:i] + (button,) + self.value[i + 1:])

    def _restore(self) -> None:
        lost = [f'{name}: {mousekeys.DETAILED[b.kind]}' + (f' ({summary(b)})' if summary(b) else '')
                for name, b in zip(self.names, self.value) if b.kind in mousekeys.DETAILED]
        if lost:
            QTimer.singleShot(0, self, lambda context=self.context: self._confirm(context, lost))
        else:
            self._defaults()

    def _confirm(self, context, lost: list[str]) -> None:
        if self._dialog is not None or context != self.context:
            return
        held = self.value
        box = suitetoast.Question(self.frame.window(), 'Restore default buttons?',
                                  'These button settings will be lost:\n' + '\n'.join(lost), ['Cancel', 'Restore'])
        self._run(box)
        if box.answer == 1 and context == self.context and self.value == held:
            self._defaults()

    def _defaults(self) -> None:
        kinds = (DEFAULTS + ('off',) * len(self.value))[:len(self.value)]
        self._apply(tuple(map(mousekeys.Button, kinds)))

    def _apply(self, buttons) -> None:
        if buttons != self.value:
            self.fill(buttons, self.names)
            self.changed.emit(buttons)


# --- the dialogs --------------------------------------------------------------------------------

class _Dialog(QDialog):
    """OK and Cancel under its settings. While `recording`, every key is its own: none moves the focus,
    presses a button or closes it."""

    recording = False                   # here too: Qt sends events while the dialog is being built
    swallow = 0                         # a recorded key still held: its repeats are not for the dialog

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setObjectName('settings')  # the settings pages' colours and type
        theme.frost(self)
        theme.restyle(self, ss.style)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(24, 20, 24, 20)
        self.column.setSpacing(ss.ITEMS)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.Ok)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

    def event(self, event):
        kind = event.type()
        if kind == QEvent.WindowDeactivate:     # releases go elsewhere from here on
            self.interrupt()
        elif kind in (QEvent.ShortcutOverride, QEvent.KeyPress, QEvent.KeyRelease):
            usage = usage_for(event.nativeScanCode(), event.key()) if self.recording or self.swallow else 0
            if self.recording:
                event.accept()
                if usage and kind != QEvent.ShortcutOverride and not event.isAutoRepeat():
                    self.key(usage, kind == QEvent.KeyPress, event.modifiers())
                return True
            if usage and usage == self.swallow:
                event.accept()
                if kind == QEvent.KeyRelease and not event.isAutoRepeat():
                    self._let_go()
                    return True
                if kind == QEvent.ShortcutOverride or event.isAutoRepeat():
                    return True
                self._let_go()                  # pressed anew: its release was missed
        return super().event(event)

    def key(self, usage: int, down: bool, held) -> None:
        raise NotImplementedError

    def interrupt(self) -> None:
        self._let_go()
        if self.recording:
            self.record(False)

    def _let_go(self) -> None:
        if self.swallow:
            self.swallow = 0
            if not self.recording and self.isVisible():
                self.releaseKeyboard()

    def record(self, on: bool) -> None:
        self.recording = on
        if on:
            self.swallow = 0
        if self.isVisible():
            if on:
                self.grabKeyboard()
            elif not self.swallow:
                self.releaseKeyboard()

    def showEvent(self, event):
        super().showEvent(event)
        if self.recording:
            self.grabKeyboard()

    def done(self, result):
        self.swallow = 0
        self.record(False)
        super().done(result)


class ShortcutDialog(_Dialog):
    """Press the shortcut, or build it from the boxes: Windows keeps some for itself."""

    def __init__(self, button: mousekeys.Button, parent=None):
        super().__init__('Keyboard shortcut', parent)
        old = button if button.kind == 'keys' else mousekeys.Button('keys')
        self.modifiers, self.usage = old.modifiers, old.key
        self._down: set[int] = set()
        self.shown = ss.label('', ss.BODY, wrap=True)
        self.shown.setFont(theme.text('heading'))
        self.column.addWidget(self.shown)
        self.again = _button('', lambda: self.record(not self.recording), 'Record shortcut')
        self.column.addWidget(self.again, 0, Qt.AlignLeft)
        self.column.addWidget(ss.note('Some shortcuts are taken by Windows before they can be recorded. '
                                      'Build those below.'))
        ticks = QHBoxLayout()
        ticks.setSpacing(16)
        self.ticks = []
        for i, name in enumerate(('Ctrl', 'Shift', 'Alt', 'Win')):
            box = QCheckBox(name)
            box.setAccessibleName(name)
            box.toggled.connect(lambda on, i=i: self._tick(i, on))
            self.ticks.append(box)
            ticks.addWidget(box)
        ticks.addStretch(1)
        self.column.addLayout(ticks)
        self.keys = _combo('Key', [(0, 'No key'), *sorted(mousekeys.KEYS.items())], 180)
        if self.keys.findData(self.usage) < 0:
            self.keys.addItem(f'Key {self.usage:#04x}', self.usage)
        self.keys.currentIndexChanged.connect(self._pick)
        self.column.addWidget(self.keys, 0, Qt.AlignLeft)
        self.column.addWidget(self.buttons)
        self.record(not (self.modifiers or self.usage))
        self._show()
        self.setMinimumWidth(420)

    def button(self) -> mousekeys.Button:
        return mousekeys.Button('keys', modifiers=self.modifiers, key=self.usage)

    def key(self, usage: int, down: bool, held) -> None:
        bit = modifier_bit(usage)
        if not bit:
            if down:
                self.modifiers = 0
                for other in self._down:
                    self.modifiers |= modifier_bit(other)
                self.modifiers, self.usage = with_held(self.modifiers, held), usage
                self.swallow = usage
                self.record(False)
        elif down:
            if not self._down:
                self.modifiers, self.usage = 0, 0
            self._down.add(usage)
            self.modifiers |= bit
        elif usage in self._down:       # modifiers alone, once one is let go
            self.record(False)
        self._show()

    def interrupt(self) -> None:
        if self.recording and self._down:       # half a shortcut is none
            self.modifiers, self.usage = 0, 0
        super().interrupt()

    def record(self, on: bool) -> None:
        super().record(on)
        self._down.clear()
        if hasattr(self, 'keys'):
            self._show()

    def _tick(self, i: int, on: bool) -> None:
        self.modifiers = self.modifiers | (1 << i) if on else self.modifiers & ~(0x11 << i)
        self._show()

    def _pick(self, *_) -> None:
        self.usage = self.keys.currentData()
        self._show()

    def _show(self) -> None:
        for i, box in enumerate(self.ticks):
            box.blockSignals(True)
            box.setChecked(bool(self.modifiers & (0x11 << i)))
            box.blockSignals(False)
        self.keys.blockSignals(True)
        self.keys.setCurrentIndex(self.keys.findData(self.usage))
        self.keys.blockSignals(False)
        some = bool(self.modifiers or self.usage)
        self.shown.setText(mousekeys.shortcut_name(self.modifiers, self.usage) if some else 'No shortcut yet')
        self.again.setText('Press the keys now' if self.recording else 'Record again')
        self.ok.setEnabled(some)


class FireDialog(_Dialog):
    def __init__(self, button: mousekeys.Button, parent=None):
        super().__init__('Rapid fire', parent)
        old = button if button.kind == 'fire' else mousekeys.Button('fire', count=3, interval=50)
        self.column.addWidget(ss.note('One press of the button clicks the left button several times.'))
        rows = ss.form()
        self.count = _spin('Number of clicks', 1, 255, old.count)
        self.interval = _spin('Time between clicks', 1, DELAY_MAX, old.interval, ' ms')
        rows.addRow(ss.label('Clicks'), self.count)
        rows.addRow(ss.label('Interval'), self.interval)
        self.column.addLayout(rows)
        self.column.addWidget(self.buttons)
        self.setMinimumWidth(360)

    def button(self) -> mousekeys.Button:
        return mousekeys.Button('fire', count=self.count.value(), interval=self.interval.value())


class MacroDialog(_Dialog):
    def __init__(self, button: mousekeys.Button, parent=None):
        super().__init__('Macro', parent)
        old = button.macro if button.kind == 'macro' and button.macro else mousekeys.Macro(())
        self.actions = list(old.actions)
        self._held: list[int] = []      # keys down in this recording, by usage
        self._last = None               # when the last recorded step happened

        top = QHBoxLayout()
        top.setSpacing(16)
        self.record_button = _button('Record', lambda: self.record(not self.recording))
        self.fixed = QCheckBox('Fixed delay')
        self.fixed.setAccessibleName('Record a fixed delay')
        self.fixed_delay = _spin('Fixed delay', 0, DELAY_MAX, STEP_DELAY, ' ms')
        self.fixed_delay.setEnabled(False)
        self.fixed.toggled.connect(self.fixed_delay.setEnabled)
        top.addWidget(self.record_button)
        top.addStretch(1)
        top.addWidget(self.fixed)
        top.addWidget(self.fixed_delay)
        self.column.addLayout(top)

        self.steps = ss.framed(QListWidget())
        self.steps.setAccessibleName('Macro steps')
        self.steps.setMinimumHeight(230)
        self.steps.currentRowChanged.connect(self._selected)
        self.column.addWidget(self.steps, 1)

        edit = QHBoxLayout()
        edit.setSpacing(8)
        self.up = _button('Move up', lambda: self.move_step(-1))
        self.down = _button('Move down', lambda: self.move_step(1))
        self.remove = _button('Remove', self.remove_step)
        self.delay = _spin('Delay after the selected step', 0, DELAY_MAX, STEP_DELAY, ' ms')
        self.delay.valueChanged.connect(self._delayed)
        for widget in (self.up, self.down, self.remove):
            edit.addWidget(widget)
        edit.addStretch(1)
        edit.addWidget(ss.label('Delay after'))
        edit.addWidget(self.delay)
        self.column.addLayout(edit)

        add = QHBoxLayout()
        add.setSpacing(8)
        self.mouse_step = _combo('Mouse step to add', [(i, step[2]) for i, step in enumerate(MOUSE_STEPS)], 160)
        self.add = _button('Add mouse step', self.add_mouse_step)
        add.addWidget(self.mouse_step)
        add.addWidget(self.add)
        add.addStretch(1)
        self.column.addLayout(add)

        rows = ss.form()
        self.repeat = _combo('Repeat mode', mousekeys.REPEATS.items(), 220)
        self.repeat.setCurrentIndex(max(self.repeat.findData(old.repeat), 0))
        self.count = _spin('Number of times', 1, 255, old.count)
        self.repeat.currentIndexChanged.connect(self._state)
        rows.addRow(ss.label('Repeat'), self.repeat)
        rows.addRow(ss.label('Times'), self.count)
        self.column.addLayout(rows)

        self.reason = ss.label('', ss.SMALL, role='error', wrap=True)
        self.column.addWidget(self.reason)
        self.column.addWidget(self.buttons)
        self._list(0)
        self.setMinimumWidth(520)

    def button(self) -> mousekeys.Button:
        return mousekeys.Button('macro', macro=mousekeys.Macro(tuple(self.actions), self.repeat.currentData(),
                                                               self.count.value()))

    # --- recording

    def record(self, on: bool) -> None:
        if on == self.recording:
            return
        super().record(on)
        if on:
            self._held, self._last = [], None
        else:                           # whatever is still down is released
            delay = self._delay()
            self.actions += [mousekeys.Action('key', usage, False, delay) for usage in reversed(self._held)]
            self._held = []
        self._list(len(self.actions) - 1)

    def key(self, usage: int, down: bool, held=None) -> None:
        if down:
            # room for this press, its release and the releases still owed
            if usage in self._held or len(self.actions) + len(self._held) + 2 > mousekeys.ACTIONS_MAX:
                return
            self._held.append(usage)
        elif usage in self._held:
            self._held.remove(usage)
        else:
            return
        now = time.monotonic()
        if self._last is not None:
            waited = min(round((now - self._last) * 1000), DELAY_MAX)
            self.actions[-1] = replace(self.actions[-1], delay=self.fixed_delay.value() if self.fixed.isChecked()
                                       else waited)
        self._last = now
        self.actions.append(mousekeys.Action('key', usage, down, self._delay()))
        self._list(len(self.actions) - 1)

    def _delay(self) -> int:
        return self.fixed_delay.value() if self.fixed.isChecked() else STEP_DELAY

    # --- editing

    def add_mouse_step(self) -> None:
        kind, code, _ = MOUSE_STEPS[self.mouse_step.currentData()]
        new = [mousekeys.Action(kind, code, True, STEP_DELAY)]
        if kind == 'button':
            new.append(mousekeys.Action(kind, code, False, STEP_DELAY))
        if len(self.actions) + len(new) <= mousekeys.ACTIONS_MAX:
            at = self.steps.currentRow() + 1 if self.actions else 0
            self.actions[at:at] = new
            self._list(at + len(new) - 1)

    def remove_step(self) -> None:
        row = self.steps.currentRow()
        if 0 <= row < len(self.actions):
            del self.actions[row]
            self._list(row)

    def move_step(self, by: int) -> None:
        row = self.steps.currentRow()
        if 0 <= row < len(self.actions) and 0 <= row + by < len(self.actions):
            self.actions[row], self.actions[row + by] = self.actions[row + by], self.actions[row]
            self._list(row + by)

    def _delayed(self, value: int) -> None:
        row = self.steps.currentRow()
        if 0 <= row < len(self.actions):
            self.actions[row] = replace(self.actions[row], delay=value)
            self.steps.item(row).setText(self._line(row))

    def _line(self, row: int) -> str:
        action = self.actions[row]
        return f'{row + 1}.  {step_name(action)}, then wait {action.delay} ms'

    def _list(self, select: int) -> None:
        self.steps.blockSignals(True)
        self.steps.clear()
        self.steps.addItems([self._line(i) for i in range(len(self.actions))])
        self.steps.setCurrentRow(max(0, min(select, len(self.actions) - 1)) if self.actions else -1)
        self.steps.blockSignals(False)
        if self.steps.currentItem():
            self.steps.scrollToItem(self.steps.currentItem())
        self._selected(self.steps.currentRow())

    def _selected(self, row: int) -> None:
        self.delay.blockSignals(True)
        if 0 <= row < len(self.actions):
            self.delay.setValue(self.actions[row].delay)
        self.delay.blockSignals(False)
        self._state()

    def _state(self, *_) -> None:
        row, count, idle = self.steps.currentRow(), len(self.actions), not self.recording
        self.record_button.setText('Stop recording' if self.recording else 'Record')
        self.steps.setEnabled(idle)
        self.up.setEnabled(idle and row > 0)
        self.down.setEnabled(idle and 0 <= row < count - 1)
        self.remove.setEnabled(idle and row >= 0)
        self.delay.setEnabled(idle and row >= 0)
        self.mouse_step.setEnabled(idle)
        self.add.setEnabled(idle and count < mousekeys.ACTIONS_MAX)
        self.repeat.setEnabled(idle)
        self.count.setEnabled(idle and self.repeat.currentData() == 'loop')
        why = macro_problem(self.actions)
        self.reason.setText('Recording. Press the keys, then select Stop recording.' if self.recording else why)
        self.reason.setProperty('role', 'dim' if self.recording or not self.actions else 'error')
        self.reason.style().unpolish(self.reason)
        self.reason.style().polish(self.reason)
        self.reason.setVisible(self.recording or bool(why))
        self.ok.setEnabled(idle and not why)
        self.buttons.button(QDialogButtonBox.Cancel).setEnabled(idle)
