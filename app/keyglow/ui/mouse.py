"""The Mouse page: the detected mouse, its DPI stages and its sensor and button settings.
Every change is written to the mouse's active profile at once; the mouse keeps it. A colour is
written once it is accepted: the mouse has no way to show one without writing it to its flash."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QPushButton, QRadioButton,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import lamzu, mouselink, otcapture
from . import icons, suiteicons, theme  # noqa: F401 - icons adds Keyglow's own to suiteicons
from . import suitesettings as ss
from .mousebuttons import ButtonsSection, LightGroup, PickCombo
from .mousepreview import DEFAULT_LIGHT, MousePreview

SUPPORTED = 'No supported mouse detected. Supported: ATK VXE R1 S, Endgame Gear OP1 8K, LAMZU Maya X and Maya X V2.'
SWITCHES = (
    ('motion_sync', 'Motion Sync', 'Aligns sensor data with each USB report. Adds slight latency.'),
    ('angle_snap', 'Angle Snapping', 'Straightens near-horizontal and near-vertical movement.'),
    ('ripple', 'Ripple Control', 'Reduces sensor jitter at high DPI.'),
    ('hyper', 'Competition Mode', 'Raises sensor performance. Shortens battery life.'),
)
NEW_STAGE_COLOUR = (255, 255, 255)


def _sleep_name(seconds: int) -> str:
    return f'{seconds} s' if seconds < 60 else f'{seconds // 60} min'


def _lod_name(mm: float) -> str:
    return f'{mm:g} mm'


class MousePage(QWidget):
    changed = Signal(object)            # a mouselink.Wish: other settings, or another profile

    def __init__(self):
        super().__init__()
        from .window import ColorButton
        self._color_button = ColorButton
        self._op1 = False
        self._filling = False
        self._lights = ()           # the lighting of each captured profile
        self._wishes = 0                # the number of the newest wish
        self._picked_from = None        # the place a colour is being picked for
        self._moving = False            # a move to another profile is not answered yet
        self._edited: set[QSpinBox] = set()     # spin boxes the user has changed since they were filled
        self.view = mouselink.View(mouselink.ABSENT)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(ss.ITEMS)

        # The mouse at the top, large and centred, like the keyboard on its page.
        self.preview = MousePreview()
        column.addWidget(self.preview, 0, Qt.AlignHCenter)
        details = QVBoxLayout()
        details.setSpacing(6)
        self.name = ss.label('', wrap=True)
        self.name.setFont(theme.text('heading'))
        self.where = ss.label('', ss.SMALL, role='dim', wrap=True)
        self.problem = ss.label('', ss.SMALL, role='error', wrap=True)
        for line in (self.name, self.where, self.problem):
            line.setTextFormat(Qt.PlainText)
            line.setAlignment(Qt.AlignCenter)
            details.addWidget(line)
        column.addLayout(details)

        self.capture_frame, items = ss.section('OP1 RGB offline preview')
        self.open_capture = QPushButton('Open capture')
        self.open_capture.clicked.connect(self._open_capture)
        items.addWidget(self.open_capture, 0, Qt.AlignLeft)
        self.capture_info = ss.label('', ss.SMALL, role='dim', wrap=True)
        self.capture_info.setTextFormat(Qt.PlainText)
        items.addWidget(self.capture_info)
        self.profiles = QComboBox()
        self.profiles.setAccessibleName('Captured profile')
        items.addWidget(self.profiles)
        self.capture_values = ss.label('', ss.SMALL, wrap=True)
        self.capture_values.setTextFormat(Qt.PlainText)
        items.addWidget(self.capture_values)
        self.profiles.currentIndexChanged.connect(self._preview)
        self._clear_capture()
        column.addWidget(self.capture_frame)

        self.profile_frame, items = ss.section('Profile')
        self.profile = PickCombo()
        self.profile.setAccessibleName('Mouse profile')
        self.profile.setMinimumWidth(140)
        self.profile.currentIndexChanged.connect(self._profile)
        items.addWidget(self.profile, 0, Qt.AlignLeft)
        column.addWidget(self.profile_frame)

        self.dpi_frame, items = ss.section('DPI')
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(ss.ITEMS)
        items.addLayout(self.grid)
        self.active = QButtonGroup(self)
        self.active.idClicked.connect(self._changed)
        self.rows: list[tuple] = []        # (radio, spin, colour button, remove button) per stage
        add_row = QHBoxLayout()
        self.add = QPushButton('Add stage')
        self.add.setIcon(suiteicons.icon('plus', theme.colors().text))
        self.add.setCursor(Qt.PointingHandCursor)
        self.add.clicked.connect(self._add_stage)
        add_row.addWidget(self.add)
        add_row.addStretch(1)
        items.addLayout(add_row)
        self.light = LightGroup()
        self.light.changed.connect(lambda light: self._set(light=light))
        items.addWidget(self.light.holder)
        column.addWidget(self.dpi_frame)

        self.buttons = ButtonsSection()
        self.buttons.changed.connect(lambda buttons: self._set(buttons=buttons))
        column.addWidget(self.buttons.frame)

        self.sensor_frame, items = ss.section('Performance')
        columns = QHBoxLayout()
        columns.setSpacing(32)
        left, right = ss.form(), ss.form()
        self.extra = right
        self.polling = QComboBox()
        self.lod = QComboBox()
        self.debounce = QSpinBox()
        self.debounce.setRange(0, lamzu.DEBOUNCE_MAX)
        self.debounce.setSuffix(' ms')
        self.sleep = QComboBox()
        left.addRow(ss.label('Polling rate'), self.polling)
        left.addRow(ss.label('Lift-off distance'), self.lod)
        right.addRow(ss.label('Debounce time'), self.debounce)
        right.addRow(ss.label('Sleep after'), self.sleep)
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)
        items.addLayout(columns)
        for combo in (self.polling, self.lod, self.sleep, self.debounce):
            combo.setMinimumWidth(140)
        for combo in (self.polling, self.lod, self.sleep):
            combo.currentIndexChanged.connect(self._changed)
        self.debounce.editingFinished.connect(self._changed)
        self._watch(self.debounce)
        self.switches = {}
        for key, name, about in SWITCHES:
            row, box = ss.switch(name, about, False)
            box.toggled.connect(self._changed)
            items.addWidget(row)
            self.switches[key] = (row, box)
        column.addWidget(self.sensor_frame)
        column.addStretch(1)
        self.show_view(self.view)

    def show_light(self, colour, brightness: float = 1.0, effect: str = 'solid') -> None:
        """Light the picture of the mouse as set (see MousePreview.set_light)."""
        self.preview.set_light(colour, brightness, effect)

    def _clear_capture(self) -> None:
        if self._lights:            # the light came from the capture
            self._lights = ()
            self.show_light(DEFAULT_LIGHT)
        self.profiles.clear()
        self.profiles.hide()
        self.capture_values.clear()
        self.capture_values.hide()
        self.capture_info.setText('Open a saved JSON capture to review settings without changing the mouse.')

    def _open_capture(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, 'Open OP1 RGB capture', '', 'JSON captures (*.json)')
        if not path or self.view.status != mouselink.UNAVAILABLE:
            return
        self._clear_capture()
        try:
            snapshot = otcapture.read_capture(path)
        except (OSError, ValueError, RecursionError):
            self.capture_info.setText('Keyglow could not read the capture. Select a complete OP1 RGB JSON file.')
            return
        self.capture_info.setText(f'Firmware {snapshot.firmware} · Values are estimates from the file. '
                                  'Live settings may differ.')
        self._lights = snapshot.lighting
        for i, summary in enumerate(snapshot.profiles):
            suffix = ' (active)' if i == snapshot.active else ''
            self.profiles.addItem(f'Profile {i + 1}{suffix}', summary)
        self.profiles.setCurrentIndex(snapshot.active)
        self.profiles.setVisible(len(snapshot.profiles) > 1)
        self.capture_values.show()

    def _preview(self, index: int) -> None:
        self.capture_values.setText(self.profiles.itemData(index) or '')
        if 0 <= index < len(self._lights):
            light = self._lights[index]
            if light is None:           # an effect Keyglow does not know
                self.show_light(DEFAULT_LIGHT)
            else:
                self.show_light(light.colour, light.brightness, light.effect)

    # --- from the link ----------------------------------------------------------------------

    def show_view(self, view: mouselink.View) -> None:
        mine = self.view
        # Sent before the newest wish was answered: what the page shows stands, and a profile move stays locked.
        pending = (view.status == mouselink.READY and view.settings is not None and view.wish < self._wishes
                   and mine.status == mouselink.READY and mine.settings is not None and view.model == mine.model)
        if pending:
            view = replace(view, settings=mine.settings)
        self.view = view
        self.capture_frame.setVisible(view.status == mouselink.UNAVAILABLE)
        if view.status != mouselink.UNAVAILABLE and self.profiles.count():
            self._clear_capture()
        name = '' if view.status == mouselink.ABSENT else view.name
        self.name.setText(name or 'Mouse')
        self.preview.show_model(name)
        if view.status == mouselink.ABSENT:
            where = SUPPORTED
        elif view.status == mouselink.UNAVAILABLE:
            where = 'Mouse detected. Live settings are unavailable.'
        elif view.status == mouselink.ASLEEP:
            where = 'Wireless receiver connected. The mouse is not responding. Move the mouse to wake it.'
        else:
            parts = ['Wireless' if view.wireless else 'Wired'] if view.settings is not None else []
            if view.settings is not None and view.settings.profile:
                parts.append(f'Profile {view.settings.profile}')
            if view.battery is not None:
                parts.append(f'Battery {view.battery.percent}%' + (', charging' if view.battery.charging else ''))
            where = ' · '.join(parts)
        self.where.setText(where)
        self.where.setVisible(bool(where))
        self.problem.setText(view.problem)
        self.problem.setVisible(bool(view.problem))
        if pending:
            return
        self._moving = False
        ready = view.status == mouselink.READY and view.settings is not None
        self.buttons.follow((view.settings.profile, view.model) if ready else None)
        if ready:           # before showing, so the cards open at their full height
            self.fill(view.settings, view.model)
        for frame, shown in ((self.profile_frame, ready and view.model.profiles > 0), (self.dpi_frame, ready),
                             (self.buttons.frame, ready and len(view.model.buttons) > 0), (self.sensor_frame, ready)):
            frame.setEnabled(ready)
            frame.setVisible(shown)

    def fill(self, settings: lamzu.Settings, model: lamzu.Model) -> None:
        self._filling = True
        self._edited.clear()
        try:
            from .. import op1
            self._op1 = model == op1.MODEL
            self.extra.setRowVisible(self.debounce, not self._op1)
            self.extra.setRowVisible(self.sleep, not self._op1)
            self._stage_rows(len(settings.stages), model)
            for i, stage in enumerate(settings.stages):
                radio, spin, colour, _ = self.rows[i]
                radio.setChecked(i == settings.active)
                spin.setValue(stage.dpi)
                colour.set_color(stage.color)
            names = [f'Profile {n}' for n in range(1, model.profiles + 1)]
            if [self.profile.itemText(i) for i in range(self.profile.count())] != names:
                self.profile.clear()
                self.profile.addItems(names)
            self.profile.setCurrentIndex(settings.profile - 1)
            self.light.fill(settings.light)
            self.buttons.fill(settings.buttons, model.buttons)
            self._choices(self.polling, model.polling, settings.polling, lambda hz: f'{hz} Hz')
            self._choices(self.lod, model.lod, settings.lod, _lod_name)
            self._choices(self.sleep, model.sleep, settings.sleep, _sleep_name)
            self.debounce.setRange(*model.debounce)
            self.debounce.setEnabled(settings.debounce is not None)
            self.debounce.setValue(settings.debounce or 0)
            for key, (row, box) in self.switches.items():
                row.setVisible(key in settings.switches)
                box.setChecked(settings.switches.get(key, False))
            self.add.setEnabled(len(settings.stages) < self._stage_limit(model))
        finally:
            self._filling = False

    @staticmethod
    def _choices(combo: QComboBox, values, current, name) -> None:
        if [combo.itemData(i) for i in range(combo.count())] != list(values):
            combo.clear()
            for value in values:
                combo.addItem(name(value), value)
        index = combo.findData(current)
        combo.setEnabled(current is None or index >= 0)
        if index >= 0:
            combo.setCurrentIndex(index)
        elif current is None:
            combo.setCurrentIndex(-1)
        else:
            combo.setCurrentIndex(-1)
            combo.setPlaceholderText(name(current))

    def _stage_rows(self, count: int, model: lamzu.Model) -> None:
        while len(self.rows) > count:
            for widget in self.rows.pop():
                self.active.removeButton(widget) if isinstance(widget, QRadioButton) else None
                widget.deleteLater()
        while len(self.rows) < count:
            i = len(self.rows)
            radio = QRadioButton(f'Stage {i + 1}')
            radio.setCursor(Qt.PointingHandCursor)
            self.active.addButton(radio, i)
            spin = QSpinBox()
            spin.setSingleStep(50)
            spin.setSuffix(' DPI')
            spin.setMinimumWidth(140)
            spin.editingFinished.connect(self._changed)
            self._watch(spin)
            colour = self._color_button(lambda rgb, i=i: self._colour(i, rgb), live=False)
            colour.pressed.connect(self._picking)
            remove = QPushButton()
            remove.setIcon(suiteicons.icon('trash', theme.colors().text))
            remove.setToolTip('Remove stage')
            remove.setCursor(Qt.PointingHandCursor)
            remove.clicked.connect(lambda _=False, i=i: self._remove_stage(i))
            for column, widget in enumerate((radio, spin, colour, remove)):
                self.grid.addWidget(widget, i, column)
            self.rows.append((radio, spin, colour, remove))
        self.grid.setColumnStretch(4, 1)
        for radio, spin, colour, remove in self.rows:
            spin.setRange(model.dpi_min, model.dpi_max)
            colour.setVisible(not self._op1 and model.colours)
            remove.setEnabled(count > 1 and (not self._op1 or self.active.id(radio) == count - 1))

    # --- to the link ------------------------------------------------------------------------

    def _watch(self, spin: QSpinBox) -> None:
        def edited(*_):
            if not self._filling:
                self._edited.add(spin)
        spin.valueChanged.connect(edited)
        spin.lineEdit().textEdited.connect(edited)     # typing the number it already shows counts too

    def _number(self, spin: QSpinBox, stored: int) -> int:
        """The spin box's number; a stored one it cannot show stands until the user edits it."""
        kept = spin not in self._edited and not spin.minimum() <= stored <= spin.maximum()
        return stored if kept else spin.value()

    def settings(self) -> lamzu.Settings | None:
        """What the page shows, as settings for the mouse."""
        old = self.view.settings
        if old is None:
            return None
        stages = []
        for i, (radio, spin, colour, _) in enumerate(self.rows):
            held = old.stages[i] if i < len(old.stages) else lamzu.Stage(spin.value(), NEW_STAGE_COLOUR)
            stages.append(lamzu.Stage(self._number(spin, held.dpi), held.color))
        active = max(self.active.checkedId(), 0)
        return old.with_(
            stages=tuple(stages), active=min(active, len(stages) - 1),
            polling=self.polling.currentData() if self.polling.currentIndex() >= 0 else old.polling,
            lod=self.lod.currentData() if self.lod.currentIndex() >= 0 else old.lod,
            sleep=self.sleep.currentData() if self.sleep.currentIndex() >= 0 else old.sleep,
            debounce=self._number(self.debounce, old.debounce) if old.debounce is not None else None,
            switches={key: box.isChecked() for key, (row, box) in self.switches.items() if key in old.switches})

    def _want(self, settings: lamzu.Settings) -> None:
        view = self.view
        if (not self._moving and view.status == mouselink.READY and view.settings is not None
                and settings != view.settings):
            self.view = replace(view, settings=settings)
            self._wishes += 1
            self.changed.emit(mouselink.Wish(self._wishes, view.settings, settings=settings))

    def _changed(self, *_) -> None:
        if not self._filling:
            settings = self.settings()
            if settings is not None:
                self._want(settings)

    def _set(self, **changes) -> None:
        """A change to what no stage row or sensor setting shows."""
        settings = self.settings()
        if settings is not None and not self._filling:
            self._want(settings.with_(**changes))

    def _profile(self, index: int) -> None:
        old = self.view.settings
        if (self._filling or self._moving or self.view.status != mouselink.READY or old is None or index < 0
                or index + 1 == old.profile):
            return
        # What is shown belongs to the old profile: nothing can be changed until the mouse sends the new one's.
        self._moving = True
        for frame in (self.profile_frame, self.dpi_frame, self.buttons.frame, self.sensor_frame):
            frame.setEnabled(False)
        self._wishes += 1
        self.changed.emit(mouselink.Wish(self._wishes, old, profile=index + 1))

    def _stage_limit(self, model: lamzu.Model) -> int:
        return 4 if self._op1 else model.stages

    def _picking(self) -> None:
        self._picked_from = self._place()

    def _place(self) -> tuple:
        """What a colour is picked for: it must still be there when the picker closes."""
        settings = self.view.settings
        return self.view.name, settings and (settings.profile, len(settings.stages))

    def _colour(self, i: int, rgb) -> None:
        settings = self.settings()
        if settings is None or self._filling or self._picked_from not in (None, self._place()):
            return
        stages = list(settings.stages)
        stages[i] = lamzu.Stage(stages[i].dpi, tuple(rgb))
        self.rows[i][2].set_color(rgb)
        self._want(settings.with_(stages=tuple(stages)))

    def _add_stage(self) -> None:
        settings = self.settings()
        if settings is None or len(settings.stages) >= self._stage_limit(self.view.model):
            return
        dpi = min(settings.stages[-1].dpi * 2, self.view.model.dpi_max)
        settings = settings.with_(stages=settings.stages + (lamzu.Stage(dpi, NEW_STAGE_COLOUR),))
        self._want(settings)
        self.fill(settings, self.view.model)

    def _remove_stage(self, i: int) -> None:
        settings = self.settings()
        if settings is None or len(settings.stages) <= 1:
            return
        stages = settings.stages[:i] + settings.stages[i + 1:]
        active = settings.active - (1 if settings.active > i or settings.active == len(stages) else 0)
        settings = settings.with_(stages=stages, active=max(0, min(active, len(stages) - 1)))
        self._want(settings)
        self.fill(settings, self.view.model)
