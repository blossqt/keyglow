"""Keyglow's tests: the lighting state and protocol against the firmware's own definitions, the
link that keeps a keyboard in step, and the window, all with FakeAlt standing in for the ALT.

Run: <KeyglowBuild venv>\\Scripts\\python.exe tests\\test_keyglow.py"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-test-')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from keyglow import device, link as linkmod, state as st  # noqa: E402

FIRMWARE = ROOT / 'firmware' / 'keyglow'


def _app() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv)
    return app


def _wait_until(test, seconds: float = 3.0) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
        if test():
            return True
        time.sleep(0.01)
    return test()


def _keyboard(fake: device.FakeAlt) -> device.Keyboard:
    keyboard = device.Keyboard(fake)
    keyboard.hello()
    return keyboard


class FirmwareMatchesTest(unittest.TestCase):
    """The app and the firmware agree on the state's layout and the effects' numbers."""

    def setUp(self):
        self.header = (FIRMWARE / 'keyglow.h').read_text(encoding='utf-8')

    def _define(self, name: str) -> int:
        return int(re.search(rf'#define {name}\s+(\d+)', self.header).group(1))

    def _enum(self, name: str) -> list:
        body = re.search(rf'enum {name} \{{(.*?)\}};', self.header, re.S).group(1)
        return re.findall(r'^\s*(KG_\w+)', body, re.M)

    def test_sizes(self):
        self.assertEqual(self._define('KG_STATE_SIZE'), st.STATE_SIZE)
        self.assertEqual(self._define('KG_STATE_VERSION'), st.STATE_VERSION)
        self.assertEqual(self._define('KG_KEYS'), st.KEYS)
        self.assertEqual(self._define('KG_EDGE'), st.EDGE)
        config = (FIRMWARE / 'config.h').read_text(encoding='utf-8')
        self.assertIn(f'EECONFIG_USER_DATA_SIZE {st.STATE_SIZE}', config)

    def test_effect_numbers(self):
        keys = self._enum('kg_key_mode')
        self.assertEqual(keys.index('KG_KEY_SOLID'), st.KEY_SOLID)
        self.assertEqual(keys.index('KG_KEY_CUSTOM'), st.KEY_CUSTOM)
        self.assertEqual(keys.index('KG_KEY_REACTIVE'), st.KEY_REACTIVE)
        self.assertEqual(keys.index('KG_KEY_MODES'), max(st.KEY_EFFECTS) + 1)
        edge = self._enum('kg_edge_mode')
        self.assertEqual(edge.index('KG_EDGE_RAINBOW'), st.EDGE_RAINBOW)
        self.assertEqual(edge.index('KG_EDGE_CHASE'), st.EDGE_CHASE)
        self.assertEqual(edge.index('KG_EDGE_MODES'), max(st.EDGE_EFFECTS) + 1)

    def test_led_points_match(self):
        source = (Path(os.environ.get('LOCALAPPDATA', '')) / 'KeyglowBuild' / 'qmk' / 'keyboards' / 'massdrop'
                  / 'alt' / 'config_led.c')
        if not source.is_file():
            self.skipTest('QMK is not set up here')
        text = source.read_text(encoding='utf-8')
        block = text.split('\n}, {')[1]          # the matrix, then the points, then the flags
        points = [(int(x), int(y)) for x, y in re.findall(r'\{\s*(\d+),\s*(\d+)\s*\}', block)]
        self.assertEqual(points, st.POINTS)

    def test_firmware_numbers(self):
        self.assertEqual(self._define('KG_FIRMWARE'), st.FIRMWARE)
        self.assertEqual(self._define('KG_STATE_SIZE_1'), st.OLD_SIZE)
        self.assertIn(f"out[9] = KG_FIRMWARE", (FIRMWARE / 'keymap.c').read_text(encoding='utf-8'))

    def test_fn_keys_match_the_keymap(self):
        """The picture's Fn layer lights the keys the firmware does: those not _______ on layer 1,
        and Fn (MO(1) on layer 0)."""
        keymap = (FIRMWARE / 'keymap.c').read_text(encoding='utf-8')
        layers = re.findall(r'\[(\d)\] = LAYOUT_65_ansi_blocker\((.*?)\n    \)', keymap, re.S)
        keys = {int(n): [k.strip() for k in body.replace('\n', ' ').split(',') if k.strip()] for n, body in layers}
        self.assertEqual(len(keys[0]), st.KEYS)
        self.assertEqual(len(keys[1]), st.KEYS)
        lit = {i for i, k in enumerate(keys[1]) if k not in ('_______', 'KC_TRNS', 'KC_NO', 'XXXXXXX')}
        lit |= {i for i, k in enumerate(keys[0]) if k == 'MO(1)'}
        self.assertEqual(lit, set(st.FN_KEYS))
        self.assertEqual(keys[0].index('KC_CAPS'), st.CAPS_KEY)
        self.assertEqual(st.CAPS_KEYS, tuple(keys[0].index(k) for k in ('KC_CAPS', 'KC_A', 'KC_LSFT')))

    def test_drops_caps_lock_flip_is_off(self):
        """Drop's indicator turned Caps Lock's colour inside out (red came out cyan) after Keyglow
        drew it: the keymap's indicator hook returns false, so it never runs."""
        keymap = (FIRMWARE / 'keymap.c').read_text(encoding='utf-8')
        hook = re.search(r'bool rgb_matrix_indicators_advanced_user\([^)]*\) \{(.*?)\n\}', keymap, re.S)
        self.assertIsNotNone(hook)
        self.assertEqual(hook.group(1).strip(), 'return false;')

    def test_hotkeys_page_matches_the_keymap(self):
        """Every Fn hotkey listed does something on layer 1, and every key that does is listed
        (F2-F12 by Fn+1's line)."""
        from keyglow.ui.hotkeys import KEYBOARD
        keymap = (FIRMWARE / 'keymap.c').read_text(encoding='utf-8')
        body = re.search(r'\[1\] = LAYOUT_65_ansi_blocker\((.*?)\n    \)', keymap, re.S).group(1)
        layer = [k.strip() for k in body.replace('\n', ' ').split(',') if k.strip()]
        labels = [k[3] for k in st.LAYOUT]
        listed = set()
        for _, rows in KEYBOARD:
            for keys, _what in rows:
                key = keys.split('+')[-1]
                index = labels.index(key)
                self.assertNotEqual(layer[index], '_______', keys)
                listed.add(index)
        listed |= set(range(2, 13))
        doing = {i for i, k in enumerate(layer) if k != '_______'}
        self.assertEqual(doing, listed)

    def test_old_state_reads(self):
        """Keyglow's first firmware keeps 222 bytes: its lighting reads, with the new settings'
        defaults."""
        state = st.State()
        state.keys.a = (1, 2, 3)
        old = state.pack()[:st.OLD_SIZE]
        again = st.State.unpack(old)
        self.assertEqual(again.keys.a, (1, 2, 3))
        self.assertEqual((again.extras, again.idle), (st.X_CAPS | st.X_FN, 10))

    def test_state_round_trip(self):
        state = st.State()
        state.perkey[5] = (1, 2, 3)
        state.edge.a = (9, 8, 7)
        again = st.State.unpack(state.pack())
        self.assertEqual(again.perkey[5], (1, 2, 3))
        self.assertEqual(again.edge.a, (9, 8, 7))
        self.assertEqual(len(state.pack()), st.STATE_SIZE)
        state.extras, state.caps, state.fn, state.idle, state.dark = st.X_FN, (1, 1, 1), (2, 2, 2), 30, 1
        again = st.State.unpack(state.pack())
        self.assertEqual((again.extras, again.caps, again.fn, again.idle, again.dark),
                         (st.X_FN, (1, 1, 1), (2, 2, 2), 30, 1))


class ProtocolTest(unittest.TestCase):
    def test_read_and_write(self):
        fake = device.FakeAlt()
        keyboard = _keyboard(fake)
        state = keyboard.read_state()
        self.assertEqual(state.keys.mode, st.KEY_RAINBOW)
        changed = state.copy()
        changed.perkey[66] = (10, 20, 30)
        sent = keyboard.write_changes(state.pack(), changed.pack())
        self.assertEqual(sent, 1)
        self.assertEqual(fake.state.perkey[66], (10, 20, 30))
        self.assertEqual(fake.saves, 0)
        keyboard.save()
        self.assertEqual(st.State.unpack(fake.saved).perkey[66], (10, 20, 30))

    def test_only_changes_go(self):
        fake = device.FakeAlt()
        keyboard = _keyboard(fake)
        before = keyboard.read_state()
        after = before.copy()
        after.keys.bright = 10
        after.perkey[0] = (0, 0, 0)
        after.perkey[60] = (0, 0, 0)
        packets = fake.packets
        keyboard.write_changes(before.pack(), after.pack())
        self.assertLessEqual(fake.packets - packets, 3)
        self.assertEqual(fake.live, bytearray(after.pack()))

    def test_whole_board_painted(self):
        fake = device.FakeAlt()
        keyboard = _keyboard(fake)
        before = keyboard.read_state()
        after = before.copy()
        after.perkey = [(1, 2, 3)] * st.KEYS
        keyboard.write_changes(before.pack(), after.pack())
        self.assertEqual(fake.live, bytearray(after.pack()))

    def test_not_keyglow(self):
        class Stranger:
            def transact(self, packet):
                return bytes([packet[0]]) + b'\0' * 31
        with self.assertRaises(device.DeviceError):
            device.Keyboard(Stranger()).hello()


class EffectsTest(unittest.TestCase):
    def test_parts_off_are_dark(self):
        state = st.State(on=0)
        self.assertTrue(all(c == (0, 0, 0) for c in st.colors(state, 1000)))

    def test_per_key_and_brightness(self):
        state = st.State()
        state.keys.mode = st.KEY_CUSTOM
        state.perkey[3] = (200, 100, 0)
        state.master = 255
        state.keys.bright = 255
        self.assertEqual(st.colors(state, 0)[3], (200, 100, 0))
        state.master = 0
        self.assertEqual(st.colors(state, 0)[3], (0, 0, 0))

    def test_reactive(self):
        state = st.State()
        state.keys.mode = st.KEY_REACTIVE
        state.keys.a, state.keys.b = (255, 0, 0), (0, 0, 0)
        lit = st.colors(state, 0, {7: 0})
        self.assertEqual(lit[7], (255, 0, 0))
        self.assertEqual(lit[8], (0, 0, 0))

    def test_caps_and_fn(self):
        state = st.State()
        state.keys.mode = st.KEY_SOLID
        state.keys.a = (10, 10, 10)
        state.caps, state.fn = (255, 0, 0), (0, 0, 255)
        lit = st.colors(state, 0, caps=True)
        self.assertEqual(lit[st.CAPS_KEY], (255, 0, 0))
        self.assertEqual(lit[31], (255, 0, 0))                 # A, right of it
        self.assertEqual(lit[44], (255, 0, 0))                 # Left Shift, below it
        self.assertEqual(lit[0], (10, 10, 10))
        self.assertEqual(lit[32], (10, 10, 10))                # S
        lit = st.colors(state, 0, fn=True)
        self.assertEqual(lit[63], (0, 0, 255))                 # Fn
        self.assertEqual(lit[16], (0, 0, 0))                   # Q does nothing with Fn
        state.extras = 0
        self.assertEqual(st.colors(state, 0, caps=True, fn=True)[st.CAPS_KEY], (10, 10, 10))

    def test_moving(self):
        state = st.State()
        state.keys.mode, state.edge.mode = st.KEY_SOLID, st.EDGE_SOLID
        self.assertFalse(st.moving(state))
        state.edge.mode = st.EDGE_CHASE
        self.assertTrue(st.moving(state))


class OldFirmwareTest(unittest.TestCase):
    def test_keyboard_on_first_firmware(self):
        fake = device.FakeAlt(old=True)
        keyboard = _keyboard(fake)
        self.assertTrue(keyboard.outdated)
        self.assertEqual(keyboard.size, st.OLD_SIZE)
        state = keyboard.read_state()
        changed = state.copy()
        changed.keys.a = (5, 6, 7)
        changed.idle = 30                       # not kept by that firmware: never sent
        keyboard.write_changes(state.pack(), changed.pack())
        self.assertEqual(len(fake.live), st.OLD_SIZE)
        self.assertEqual(fake.state.keys.a, (5, 6, 7))

    def test_answer_meant_for_another_is_passed_over(self):
        """Another program on the channel: its answers reach Keyglow too, ahead of Keyglow's own."""
        fake = device.FakeAlt()

        class Shared:
            def __init__(self):
                self.waiting = []

            def transact(self, packet):
                stray = fake.transact(bytes([device.READ, 0, 4]).ljust(device.PACKET, b'\0'))
                self.waiting.append(fake.transact(packet))
                return stray                # the other program's answer comes first

            def read_again(self):
                return self.waiting.pop(0) if self.waiting else b''

        keyboard = device.Keyboard(Shared())
        keyboard.hello()
        self.assertEqual(keyboard.read_state().pack(), fake.state.pack())

    def test_current_firmware(self):
        keyboard = _keyboard(device.FakeAlt())
        self.assertFalse(keyboard.outdated)
        self.assertEqual(keyboard.size, st.STATE_SIZE)

    def test_update_takes_no_backup(self):
        from keyglow import flasher
        steps = flasher.install_steps(take_backup=False)
        self.assertEqual(len(steps), 1)
        self.assertNotIn('--upload', steps[0][1])


class LinkTest(unittest.TestCase):
    def setUp(self):
        _app()
        self.fake = device.FakeAlt()
        self.link = linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: _keyboard(self.fake))
        self.loaded = []
        self.link.loaded.connect(self.loaded.append)

    def tearDown(self):
        self.link.stop(save=False)

    def test_finds_follows_and_saves(self):
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.loaded))
        self.assertEqual(self.link.current, device.READY)
        state = self.loaded[0].copy()
        for value in range(0, 250, 5):          # a slider dragged: many changes, one save at the end
            state.keys.bright = value
            self.link.want(state.copy())
        self.assertTrue(_wait_until(lambda: self.fake.state.keys.bright == 245))
        self.assertTrue(_wait_until(lambda: self.fake.saves >= 1, 3), self.fake.saves)
        time.sleep(1.2)
        self.assertEqual(self.fake.saves, 1)

    def test_looks_at_once_when_started(self):
        """Not after the wait between looks: the window said "No keyboard detected" until then."""
        with mock.patch.object(linkmod, 'LOOK_EVERY', 60):
            self.link.start()
            self.assertTrue(_wait_until(lambda: self.loaded))

    def test_lost_keyboard(self):
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.loaded))
        statuses = []
        self.link.status.connect(statuses.append)

        def gone(packet):
            raise OSError('unplugged')
        self.fake.transact = gone
        self.link._look = lambda: (device.ABSENT, None)
        state = self.loaded[0].copy()
        state.master = 3
        self.link.want(state)
        self.assertTrue(_wait_until(lambda: device.ABSENT in statuses))

    def test_stock(self):
        link = linkmod.Link(look=lambda: (device.STOCK, None))
        statuses = []
        link.status.connect(statuses.append)
        link.start()
        try:
            self.assertTrue(_wait_until(lambda: device.STOCK in statuses))
        finally:
            link.stop()

    def test_defaults_job(self):
        self.fake.live[3] = st.KEY_SOLID
        self.fake.saved = bytes(self.fake.live)
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.loaded))
        self.link.do('defaults')
        self.assertTrue(_wait_until(lambda: len(self.loaded) == 2))
        self.assertEqual(self.loaded[1].keys.mode, st.KEY_RAINBOW)
        self.assertEqual(st.State.unpack(self.fake.saved).keys.mode, st.KEY_RAINBOW)


class WindowTest(unittest.TestCase):
    def setUp(self):
        app = _app()
        from keyglow.ui import theme
        if not getattr(app, '_keyglow_themed', False):
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.window import Window
        self.fake = device.FakeAlt()
        self.link = linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: _keyboard(self.fake))
        self.window = Window(self.link)
        self.window.show()
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.window.status == device.READY))

    def tearDown(self):
        self.link.stop(save=False)
        self.window.close()
        self.window.deleteLater()

    def test_its_words_do_not_make_the_window_taller(self):
        """On Windows Qt grew the restored window at its top, above the screen, to the height its layout would like."""
        from PySide6.QtWidgets import QVBoxLayout, QWidget, QWidgetItem
        self.assertTrue(self.window.layout().hasHeightForWidth(), 'the words on this page wrap')
        host = QWidget()
        QVBoxLayout(host).addWidget(self.window)
        host.show()
        self.assertFalse(QWidgetItem(self.window).hasHeightForWidth(), 'as Qt itself asks')
        self.window.setParent(None)

    def test_the_blossom_lies_under_everything(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        bed = self.window.blossom._bed
        self.assertTrue(bed.testAttribute(Qt.WA_TransparentForMouseEvents))
        parts = self.window.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)
        self.assertIs(parts[0], bed)                # first of the children: painted first, under the rest
        self.assertLess(parts.index(bed), parts.index(self.window.nav))
        self.assertTrue(bed.geometry().intersects(self.window.rect()))

    def test_the_blossom_dims_under_the_list_of_devices(self):
        """With RGB Sync listed too, the list reaches the flower at the window's smallest."""
        from keyglow.ui.suitebloom import words_over
        window = self.window
        window.resize(window.minimumSize())
        window.nav.set_items([window.NAV[p] for p in (window.SYNC_PAGE, *window.DEVICES)], 'Keyboard')
        place = window.blossom.rect()
        self.assertTrue(_wait_until(lambda: window.nav.geometry().intersects(place)))
        found = words_over(window, place, window.blossom._bed)
        self.assertTrue(any(window.nav.geometry().contains(words) for words in found), found)

    def test_effect_choice_reaches_keyboard(self):
        controls = self.window.edge_controls
        controls.effect.setCurrentIndex(controls.effect.findData(st.EDGE_CHASE))
        self.assertTrue(_wait_until(lambda: self.fake.state.edge.mode == st.EDGE_CHASE))
        self.assertTrue(controls.form.isRowVisible(controls.speed))
        controls.effect.setCurrentIndex(controls.effect.findData(st.EDGE_SOLID))
        self.assertFalse(controls.form.isRowVisible(controls.speed))
        self.assertFalse(controls.form.isRowVisible(controls.b))

    def test_switching_the_base_off(self):
        self.window.edge_controls.on.setChecked(False)
        self.assertTrue(_wait_until(lambda: not self.fake.state.on & st.ON_EDGE))
        self.assertTrue(self.fake.state.on & st.ON_KEYS)

    def test_painting_keys(self):
        self.window.keys_tab.setChecked(True)
        controls = self.window.keys_controls
        controls.effect.setCurrentIndex(controls.effect.findData(st.KEY_CUSTOM))
        self.assertTrue(self.window.board.picking)
        self.assertTrue(controls.per_key.isVisibleTo(self.window))
        self.window.board._pick({0, 1, 2})
        self.window.paint_keys((255, 0, 0))
        self.assertTrue(_wait_until(lambda: self.fake.state.perkey[2] == (255, 0, 0)))
        self.assertEqual(self.fake.state.perkey[3], (255, 255, 255))
        self.assertEqual(self.fake.state.keys.mode, st.KEY_CUSTOM)

    def test_click_picks_keys(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        controls = self.window.keys_controls
        controls.effect.setCurrentIndex(controls.effect.findData(st.KEY_CUSTOM))
        board = self.window.board
        QCoreApplication.processEvents()
        center = board.key_rect(16).center().toPoint()      # Q
        QTest.mouseClick(board, Qt.LeftButton, Qt.NoModifier, center)
        self.assertEqual(board.picked_keys, {16})
        QTest.mouseClick(board, Qt.LeftButton, Qt.ControlModifier, board.key_rect(17).center().toPoint())
        self.assertEqual(board.picked_keys, {16, 17})
        self.assertEqual(board.key_at(board.key_rect(61).center()), 61)     # the space bar

    def test_theme_reaches_keyboard(self):
        from keyglow import presets
        self.window.master.setValue(120)
        ocean = next(t for t in presets.THEMES if t.name == 'Ocean')
        tile = next(t for t in self.window.themes.tiles if t.choice is ocean)
        tile.click()
        self.assertTrue(_wait_until(lambda: self.fake.state.edge.mode == st.EDGE_CHASE))
        self.assertEqual(self.fake.state.keys.mode, st.KEY_GRADIENT)
        self.assertEqual(self.fake.state.master, 120)                 # brightness kept
        self.assertTrue(tile.current)
        self.assertEqual(self.window.keys_controls.effect.currentData(), st.KEY_GRADIENT)
        # changing anything after: no longer that theme
        self.window.edge_controls.effect.setCurrentIndex(
            self.window.edge_controls.effect.findData(st.EDGE_SOLID))
        self.assertFalse(tile.current)

    def test_per_key_theme_paints_keys(self):
        from keyglow import presets
        gaming = next(t for t in presets.THEMES if t.name == 'Gaming')
        self.window.use_theme(gaming)
        w = next(i for i, k in enumerate(st.LAYOUT) if k[3] == 'W')
        q = next(i for i, k in enumerate(st.LAYOUT) if k[3] == 'Q')
        self.assertTrue(_wait_until(lambda: self.fake.state.keys.mode == st.KEY_CUSTOM))
        self.assertNotEqual(self.fake.state.perkey[w], self.fake.state.perkey[q])

    def test_themes_all_fit_the_firmware(self):
        from keyglow import presets
        names = set()
        for choice in presets.THEMES:
            state = choice.apply(st.State())
            self.assertEqual(len(state.pack()), st.STATE_SIZE)
            self.assertIn(state.keys.mode, st.KEY_EFFECTS, choice.name)
            self.assertIn(state.edge.mode, st.EDGE_EFFECTS, choice.name)
            self.assertTrue(choice.shown_by(state), choice.name)
            names.add(choice.name)
        self.assertEqual(len(names), len(presets.THEMES))
        # every tile draws (the reactive one with its pretend typing too)
        for tile in self.window.themes.tiles:
            tile.grab()

    def test_tabs_change_with_one_click(self):
        """Back to a tab left a moment ago: once, it took a second click (no exclusive group)."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        tabs = [self.window.themes_tab, self.window.keys_tab, self.window.edge_tab, self.window.keyboard_tab,
                self.window.hotkeys_tab]
        for n in (1, 0, 1, 2, 0, 4, 3, 3, 0):
            QTest.mouseClick(tabs[n], Qt.LeftButton)
            self.assertEqual(self.window.zone_pages.currentIndex(), n)
            self.assertEqual([t.isChecked() for t in tabs], [i == n for i in range(len(tabs))])

    def test_lights_off(self):
        """The switch puts every light out on the keyboard; a theme chosen brings them back."""
        from keyglow import presets
        controls = self.window.keyboard_controls
        self.assertTrue(controls.dark_frame.isEnabled())
        controls.dark_on.setChecked(True)
        self.assertTrue(_wait_until(lambda: self.fake.state.dark == 1))
        self.assertTrue(all(c == (0, 0, 0) for c in st.colors(self.window.state, 0, caps=True, fn=True)))
        self.window.use_theme(presets.THEMES[0])
        self.assertTrue(_wait_until(lambda: self.fake.state.dark == 0))
        self.assertFalse(controls.dark_on.isChecked())

    def test_changes_on_the_keyboard_show(self):
        """Fn+X (or Fn+W, S, Z) on the keyboard: the window follows within a look or two."""
        dark_at = st.OLD_SIZE + 8
        self.fake.live[dark_at] = 1
        self.fake.live[2] = 100                     # master, as Fn+S leaves it
        self.assertTrue(_wait_until(lambda: self.window.keyboard_controls.dark_on.isChecked(), 4))
        self.assertEqual(self.window.master.value(), 100)
        self.assertEqual(self.window.state.dark, 1)

    def test_keyboard_settings_reach_keyboard(self):
        controls = self.window.keyboard_controls
        self.assertTrue(controls.update_frame.isHidden())
        controls.caps_on.setChecked(False)
        controls.idle.setCurrentIndex(controls.idle.findData(30))
        self.assertTrue(_wait_until(lambda: self.fake.state.idle == 30))
        self.assertEqual(self.fake.state.extras, st.X_FN)
        controls.idle_on.setChecked(False)
        self.assertTrue(_wait_until(lambda: self.fake.state.idle == 0))
        controls._colour('fn', (0, 255, 0))
        self.assertTrue(_wait_until(lambda: self.fake.state.fn == (0, 255, 0)))

    def test_saved_themes(self):
        from keyglow import presets
        for t in presets.saved():
            presets.delete(t.name)
        self.window.use_theme(next(t for t in presets.THEMES if t.name == 'Ocean'))
        self.window.state.edge.a = (1, 2, 3)
        self.window.changed()
        self.window.save_theme('Mine')
        page = self.window.themes
        self.assertEqual([t.choice.name for t in page.own_tiles], ['Mine'])
        self.assertTrue(page.own_tiles[0].current)
        self.assertTrue(page.none_note.isHidden())
        self.window.use_theme(presets.THEMES[0])
        self.assertFalse(page.own_tiles[0].current)
        page.own_tiles[0].click()
        self.assertTrue(_wait_until(lambda: self.fake.state.edge.a == (1, 2, 3)))
        presets.rename('Mine', 'Ours')
        self.assertEqual([t.name for t in presets.saved()], ['Ours'])
        presets.delete('Ours')
        page.show_saved(presets.saved())
        self.assertEqual(page.own_tiles, [])
        self.assertFalse(page.none_note.isHidden())

    def test_questions_keep_what_their_answers_do(self):
        from unittest import mock
        from keyglow import flasher, presets
        from keyglow.ui import window as windowmod
        for t in presets.saved():
            presets.delete(t.name)
        self.window.save_theme('Mine')
        self.window.save_theme('Other')
        with mock.patch.object(windowmod, 'ask', return_value=False) as question, \
                mock.patch.object(self.window, '_ask_name', return_value='Other'):
            self.window._delete_theme('Mine')
            self.window._rename_theme('Mine')
            self.window._save_theme()
            self.assertEqual([c.args[3] for c in question.call_args_list], ['Delete', 'Replace', 'Replace'])
            self.assertEqual(sorted(t.name for t in presets.saved()), ['Mine', 'Other'])
            question.return_value = True
            self.window._rename_theme('Mine')
            self.assertEqual([t.name for t in presets.saved()], ['Other'])
            self.window._delete_theme('Other')
            self.assertEqual(presets.saved(), [])
        ran = []
        with mock.patch.object(flasher, 'backup', return_value=Path(__file__)), \
                mock.patch.object(flasher, 'ready', return_value=''), \
                mock.patch.object(flasher, 'restore_steps', return_value=[]), \
                mock.patch.object(self.window, '_run_flash', lambda *a: ran.append(a)), \
                mock.patch.object(windowmod, 'ask', return_value=False) as question:
            self.window._restore()
            self.assertEqual(ran, [])
            self.assertFalse(self.fake.booted)
            self.assertEqual(question.call_args.args[3], 'Put back')
            question.return_value = True
            self.window._restore()
            self.assertEqual(len(ran), 1)
        with mock.patch.object(flasher, 'backup', return_value=Path('no-such-file')), \
                mock.patch.object(windowmod, 'tell') as told:
            self.window._restore()
            self.assertEqual(told.call_args.args[2], 'No saved firmware was found on this PC.')

    def test_loaded_lighting_shown(self):
        self.assertEqual(self.window.keys_controls.effect.currentData(), st.KEY_RAINBOW)
        self.assertEqual(self.window.master.value(), 255)

    def test_render(self):
        """A picture of the window for a person to look at (not checked here)."""
        out = os.environ.get('KEYGLOW_RENDER')
        if not out:
            self.skipTest('KEYGLOW_RENDER not set')
        self.window.resize(1040, 760)
        controls = self.window.keys_controls
        controls.effect.setCurrentIndex(controls.effect.findData(st.KEY_CUSTOM))
        self.window.board._pick({16, 17, 18, 19})
        self.window.paint_keys((255, 209, 220))
        _wait_until(lambda: False, 0.3)
        self.window.grab().save(str(Path(out) / 'keyglow-keys.png'))
        self.window.edge_tab.setChecked(True)
        _wait_until(lambda: False, 0.3)
        self.window.grab().save(str(Path(out) / 'keyglow-base.png'))


class PreviewColoursTest(unittest.TestCase):
    def test_cached_paints_follow_each_led(self):
        from PySide6.QtGui import QColor
        from keyglow.ui import board, themes
        for rgb in [(0, 0, 0), (8, 4, 0), (9, 0, 0), (0, 24, 16), (2, 3, 25), (255, 209, 220)]:
            with self.subTest(rgb=rgb):
                inks = board._inks(rgb)
                self.assertIs(board._inks(rgb), inks)
                halo, cap, top, shine = inks
                self.assertEqual(halo.color() if halo else None, QColor(*rgb, 110) if max(rgb) > 8 else None)
                base = [int(v * 0.58 + led * 0.42) for v, led in zip((27, 28, 32), rgb)]
                self.assertEqual(cap.color(), QColor(*base))
                self.assertEqual(top.color(), QColor(*(int(v * 1.08 + 4) for v in base)))
                label = QColor(*rgb) if max(rgb) > 24 else QColor(120, 122, 130)
                self.assertEqual(shine.color(), label.lighter(170) if label.lightness() < 150 else label)
                mini = themes._mini_brush(rgb)
                self.assertIs(themes._mini_brush(rgb), mini)
                expected = [int(v * 0.25 + led * 0.75) for v, led in zip((27, 28, 32), rgb)]
                self.assertEqual(mini.color(), QColor(*expected))

    def test_glow_reuses_visible_colours_as_old_sizes_expire(self):
        from keyglow.ui.anim import _stamp
        _stamp.cache_clear()
        self.addCleanup(_stamp.cache_clear)
        active = (255, 209, 220), 7.5, 170
        glow = _stamp(*active)
        self.assertNotEqual(glow, _stamp(active[0], 7.5, 150))
        self.assertNotEqual(glow.size(), _stamp(active[0], 8.5, 170).size())
        for size in range(12, 21):
            for hue in range(256):
                _stamp(st.hue(hue), size, 170)
            self.assertIs(_stamp(*active), glow)
        self.assertLess(_stamp.cache_info().currsize, 9 * 256)

    def test_board_keeps_one_hue_cycle_of_its_large_glows(self):
        """All of a rainbow's, and no more after a resize; the themes' small ones are kept apart."""
        from keyglow.ui import anim
        from keyglow.ui.board import Board
        for paint in (anim._stamp, anim.board_stamp):
            paint.cache_clear()
            self.addCleanup(paint.cache_clear)
        for size in (20, 30):
            for _ in range(2):
                missed = anim.board_stamp.cache_info().misses
                for hue in range(256):
                    anim.board_stamp(st.hue(hue), size, 170)
            self.assertEqual(anim.board_stamp.cache_info().misses, missed)
        self.assertLessEqual(anim.board_stamp.cache_info().currsize, 256)
        anim.board_stamp.cache_clear()
        board = Board()
        board.show_state(st.State(edge=st.Zone(st.EDGE_RAINBOW)))
        board.grab()
        self.assertGreater(anim.board_stamp.cache_info().currsize, 0)
        self.assertEqual(anim._stamp.cache_info().currsize, 0)

    def test_several_saved_rainbows_keep_their_paints(self):
        """Each at its own brightness: none pushes out what another needs again."""
        from keyglow.ui import anim, themes
        colours = [st._scale(st.hue(hue), 250 - 14 * n) for n in range(6) for hue in range(256)]
        for paint in (anim._stamp, themes._mini_brush):
            paint.cache_clear()
            self.addCleanup(paint.cache_clear)
        for _ in range(2):
            missed = anim._stamp.cache_info().misses, themes._mini_brush.cache_info().misses
            for rgb in colours:
                anim._stamp(rgb, 5.5, 150)
                themes._mini_brush(rgb)
        self.assertEqual((anim._stamp.cache_info().misses, themes._mini_brush.cache_info().misses), missed)

    def test_kept_glows_hold_only_their_pixels(self):
        """A picture painted on keeps its paint engine, several times a small glow's bytes: a copy is kept."""
        from PySide6.QtGui import QImage
        from keyglow.ui import anim
        painted, copies = [], []

        class Picture(QImage):
            def copy(self, *part):
                painted.append(self)
                copies.append(QImage.copy(self, *part))
                return copies[-1]
        with mock.patch.object(anim, 'QImage', Picture):
            glow = anim._stamp.__wrapped__((255, 209, 220), 5.5, 150)
        self.assertIs(glow, copies[0])
        self.assertEqual(glow, painted[0])

    def test_a_resize_lets_go_of_the_old_plates(self):
        from keyglow import presets
        from keyglow.ui import themes
        self.app = _app()
        self.addCleanup(themes._plate.cache_clear)
        tile = themes.ThemeTile(presets.own('Mine', st.State(keys=st.Zone(st.KEY_RAINBOW))))
        for width in (190, 210, 230):
            tile.resize(width, 122)
            tile.grab()
            self.assertEqual(themes._plate.cache_info().currsize, 1, width)
            missed = themes._plate.cache_info().misses
            tile.grab()
            self.assertEqual(themes._plate.cache_info().misses, missed)


class PreviewTest(unittest.TestCase):
    """The moving pictures: a clock only while they can be seen, and layers kept while they hold
    still."""

    def setUp(self):
        app = _app()
        from keyglow.ui import theme
        if not getattr(app, '_keyglow_themed', False):
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.window import Window
        self.fake = device.FakeAlt()
        self.link = linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: _keyboard(self.fake))
        self.window = Window(self.link)
        self.window.show()
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.window.status == device.READY))
        self.board = self.window.board
        self.themes = self.window.themes
        self.front = True
        for clock in (self.board._clock, self.themes._clock):
            clock.active = lambda: self.front
        self.board.show_state(self.window.state)
        self.themes._clock.sync()

    def tearDown(self):
        self.link.stop(save=False)
        self.window.close()
        self.window.deleteLater()

    def _running(self) -> tuple:
        return self.board._clock.timer.isActive(), self.themes._clock.timer.isActive()

    def test_hidden_stops_and_shown_goes_on(self):
        self.assertTrue(_wait_until(lambda: self._running() == (True, True)))
        self.window.hide()
        self.assertEqual(self._running(), (False, False))
        self.window.show()
        self.assertTrue(_wait_until(lambda: self._running() == (True, True)))

    def test_minimised_stops_and_restored_goes_on(self):
        self.window.showMinimized()
        self.assertTrue(_wait_until(lambda: self._running() == (False, False)))
        self.window.showNormal()
        self.assertTrue(_wait_until(lambda: self._running() == (True, True)))

    def test_another_page_stops(self):
        self.window.show_device(self.window.MOUSE_PAGE)
        self.assertTrue(_wait_until(lambda: self._running() == (False, False)))
        self.window.show_device(self.window.KEYBOARD_PAGE)
        self.assertTrue(_wait_until(lambda: self._running() == (True, True)))
        self.window.hotkeys_tab.setChecked(True)
        self.assertTrue(_wait_until(lambda: self._running() == (True, False)))

    def test_scrolled_out_of_sight_stops(self):
        area = next(a for a in self.window.zone_pages.widget(0).parent().findChildren(type(
            self.window.zone_pages.widget(0))) if a.widget() is self.themes)
        self.window.resize(940, 720)
        for tile in self.themes.tiles:
            tile.state.dark = 0 if tile is self.themes.tiles[1] else 1      # one moving tile, at the top
        self.themes.tiles[1].state = st.State()
        self.themes._clock.sync()
        self.assertTrue(self.themes._clock.timer.isActive())
        bar = area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.assertTrue(_wait_until(lambda: not self.themes._clock.timer.isActive()))
        bar.setValue(0)
        self.assertTrue(_wait_until(lambda: self.themes._clock.timer.isActive()))

    def test_a_still_effect_has_no_clock(self):
        from keyglow.ui import anim
        self._on_battery(False)
        self.assertEqual(self.board._clock.interval(), anim.ACTIVE_MS)
        for change in ({'dark': 1}, {'master': 0}, {'on': 0}):
            state = st.State()
            for name, value in change.items():
                setattr(state, name, value)
            self.board.show_state(state)
            self.assertFalse(self.board._clock.timer.isActive(), change)
        state = st.State()
        state.keys.mode, state.edge.mode = st.KEY_SOLID, st.EDGE_SOLID
        self.board.show_state(state)
        self.assertFalse(self.board._clock.timer.isActive())
        self.board.press(16)                        # a key pressed: its light, then still again
        self.assertTrue(self.board._clock.timer.isActive())
        self.assertTrue(_wait_until(lambda: not self.board._clock.timer.isActive()))

    def test_behind_is_slow_and_covered_draws_nothing(self):
        from keyglow.ui import anim
        clock = self.board._clock
        self._on_battery(False)
        self.front = False
        clock.sync()
        self.assertEqual(clock.timer.interval(), anim.BEHIND_MS)
        drawn = []
        clock.hidden_behind = lambda: True
        clock._tick = lambda: drawn.append(1)
        clock.sync()
        self.assertEqual(clock.timer.interval(), anim.WATCH_MS)
        clock._timeout()
        self.assertEqual(drawn, [])

    def _on_battery(self, on: bool = True) -> None:
        from keyglow.ui import anim
        was = anim.on_battery
        self.addCleanup(setattr, anim, 'on_battery', was)
        anim.on_battery = lambda: on

    def test_a_part_out_of_sight_draws_nothing(self):
        for ratio in (1.0, 1.25, 1.5, 1.75, 2.0):
            with self.subTest(ratio):
                self._part_out_of_sight(ratio)

    def _part_out_of_sight(self, ratio: float) -> None:
        """Another window over the keyboard's picture stops it, and leaves the themes under it moving;
        each theme stops once it is covered itself."""
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtGui import QRegion
        from keyglow.ui import anim
        self.window.resize(1200, 820)
        self._on_battery(False)
        self.front = False
        was = anim.uncovered
        self.addCleanup(setattr, anim, 'uncovered', was)
        self.window.devicePixelRatioF = lambda: ratio

        def leave(rect: QRect) -> None:
            region = QRegion(rect.x() * ratio, rect.y() * ratio, rect.width() * ratio, rect.height() * ratio)
            anim.uncovered = lambda window: region
            for clock in (self.board._clock, self.themes._clock):
                clock._uncovered = (None, None)
                clock.sync()

        def still() -> tuple:
            return self.board._clock._still, self.themes._clock._still

        _wait_until(lambda: False, 0.1)
        whole = self.window.rect()
        leave(whole)
        self.assertEqual(still(), (False, False))
        below = self.board.mapTo(self.window, QPoint(0, self.board.height())).y()
        leave(QRect(0, below, whole.width(), whole.height()))
        self.assertEqual(still(), (True, False))
        self.assertEqual(self.board._clock.timer.interval(), anim.WATCH_MS)
        moving = self.themes._in_sight()
        self.assertGreater(len(moving), 1)
        one = moving[0]
        leave(QRect(one.mapTo(self.window, QPoint(5, 5)), QPoint(one.mapTo(self.window, QPoint(9, 9)))))
        self.assertEqual(still(), (True, False))
        ticked = []
        for tile in moving:
            tile.tick = lambda tile=tile: ticked.append(tile)
        self.themes._tick()
        for tile in moving:
            del tile.tick
        self.assertEqual(ticked, [one])
        leave(QRect(0, whole.height() - 5, whole.width(), 5))   # only the window's foot, with no picture in it
        self.assertEqual(still(), (True, True))
        self.front = True               # in front again: at once, whatever was seen last
        self.board._clock.sync()
        self.assertEqual((self.board._clock._still, self.board._clock.timer.interval()), (False, anim.ACTIVE_MS))

    def test_a_window_event_looks_again(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QRegion
        from keyglow.ui import anim
        self._on_battery(False)
        self.front = False
        was = anim.uncovered
        self.addCleanup(setattr, anim, 'uncovered', was)
        clock = self.board._clock
        clock._uncovered = (time.monotonic() + 60, QRegion())
        clock.sync()
        self.assertTrue(clock._still)
        anim.uncovered = lambda window: None
        clock.eventFilter(self.window, QEvent(QEvent.ActivationChange))
        self.assertFalse(clock._still)

    def test_the_power_is_asked_for_again(self):
        from keyglow.ui import anim, suitebloom
        was = suitebloom.on_battery, anim._power
        try:
            for on in (True, False):
                suitebloom.on_battery = lambda: on
                anim._power = (time.monotonic() - 1.1, not on)
                self.assertEqual(anim.on_battery(), on)
        finally:
            suitebloom.on_battery, anim._power = was

    def test_a_pressed_key_goes_dark_behind_on_battery(self):
        from keyglow.ui import anim
        self._on_battery()
        state = st.State()
        state.keys.mode, state.edge.mode = st.KEY_REACTIVE, st.EDGE_SOLID
        self.board.show_state(state)
        self.board.press(16)
        self.front = False
        self.board._clock.sync()
        self.assertEqual(self.board._clock.timer.interval(), anim.BEHIND_MS)
        self.assertTrue(_wait_until(lambda: self.board._clock._still, 5))
        self.assertEqual(self.board._presses, {})
        self.assertEqual(self.board._drawn, st.colors(state, 0))

    def test_what_is_left_in_sight(self):
        from keyglow.ui import anim
        screen, second = (0, 0, 1920, 1020), (-1920, 0, 0, 1080)       # the first with a taskbar below it
        ours = (100, 40, 1600, 1065)                                   # reaching behind the taskbar
        self.assertTrue(anim.left_over(ours, [screen], [screen]).isEmpty())
        self.assertFalse(anim.left_over(ours, [(0, 0, 1599, 1020)], [screen]).isEmpty())
        self.assertTrue(anim.left_over(ours, [(0, 0, 900, 1020), (900, 0, 1920, 1020)], [screen]).isEmpty())
        self.assertFalse(anim.left_over((-200, 40, 1300, 900), [screen], [screen, second]).isEmpty())
        self.assertTrue(anim.left_over((-200, 40, 1300, 900), [screen], [screen]).isEmpty())
        self.assertFalse(anim.left_over(ours, [], []).isEmpty())        # Windows did not say where its screens are

    def test_on_battery(self):
        """In front the keyboard moves at half the rate and the themes hold still, but the one under
        the pointer; behind another window nothing moves."""
        from keyglow.ui import anim
        self._on_battery()
        board, page = self.board._clock, self.themes._clock
        board.sync(), page.sync()
        self.assertEqual((board.timer.interval(), page.timer.interval()), (anim.BATTERY_MS, anim.WATCH_MS))
        tiles = self.themes._in_sight()
        self.assertGreater(len(tiles), 1)
        tile = tiles[0]
        for each in tiles:
            each.underMouse = lambda: False
            self.assertEqual(each._colours(), each._colours())
            self.assertGreater(max(map(max, each._colours())), 100, each.choice.name)      # not resting in the dark
        tile.underMouse = lambda: True
        page.sync()
        self.assertEqual(page.timer.interval(), anim.BATTERY_MS)
        before = tile._colours()
        self.assertTrue(_wait_until(lambda: tile._colours() != before))
        self.front = False
        drawn = []
        for clock in (board, page):
            clock.sync()
            self.assertEqual(clock.timer.interval(), anim.WATCH_MS)
            clock._tick = lambda: drawn.append(1)
            clock._timeout()
        self.assertEqual(drawn, [])
        self._on_battery(False)         # plugged in: moving again
        board.sync()
        self.assertEqual(board.timer.interval(), anim.BEHIND_MS)

    def test_kept_layers_follow_theme_and_scale(self):
        state = st.State()
        state.keys.mode, state.edge.mode = st.KEY_SOLID, st.EDGE_SOLID
        self.board.show_state(state)
        self.board.grab()
        self.board.grab()
        kept = self.board._keys.pixmap
        self.assertIsNotNone(kept)
        self.board.grab()
        self.assertIs(self.board._keys.pixmap, kept)
        from keyglow.ui import theme
        was = theme.is_dark
        theme.is_dark = lambda: not was()
        try:
            under = self.board._under.pixmap
            self.board.grab()
            self.assertIsNot(self.board._under.pixmap, under)
        finally:
            theme.is_dark = was
        self.board.grab()
        self.board.grab()
        kept = self.board._keys.pixmap
        self.board.devicePixelRatioF = lambda: 2.0
        self.board.grab()
        self.board.grab()
        self.assertIsNot(self.board._keys.pixmap, kept)
        self.assertEqual(self.board._keys.pixmap.devicePixelRatio(), 2.0)

    def test_nothing_new_to_show_is_not_drawn_again(self):
        state = st.State()
        state.keys.mode, state.edge.mode = st.KEY_BREATHING, st.EDGE_SOLID
        real = time.perf_counter
        time.perf_counter = lambda: 100.0           # the clock held still
        try:
            self.board.show_state(state)
            self.board.grab()
            asked = []
            self.board.update = lambda *a: asked.append(a)
            self.board._tick()
            self.assertEqual(asked, [])
        finally:
            time.perf_counter = real

    def test_a_paint_of_one_corner_leaves_no_old_colours_behind(self):
        """The flower moving behind the board repaints a corner of it."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QPixmap, QRegion
        from keyglow.ui.themes import ThemeTile
        for shown in (self.board, self.themes.findChild(ThemeTile)):
            with self.subTest(type(shown).__name__):
                kept = [(200, 0, 0)] * len(shown._colours())
                new = [(0, 0, 200)] * len(kept)
                shown._drawn, shown._ready, shown._colours = kept, None, lambda: new
                shown.render(QPixmap(shown.size()), sourceRegion=QRegion(QRect(0, 0, 20, 20)))
                self.assertEqual(shown._drawn, kept)
                shown.grab()
                self.assertEqual(shown._drawn, new)


class OldFirmwareWindowTest(unittest.TestCase):
    """A keyboard on Keyglow's first firmware: the new settings wait for the update it offers."""

    def setUp(self):
        app = _app()
        from keyglow.ui import theme
        if not getattr(app, '_keyglow_themed', False):
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.window import Window
        self.fake = device.FakeAlt(old=True)
        self.link = linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: _keyboard(self.fake))
        self.window = Window(self.link)
        self.window.show()
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.window.status == device.READY))

    def tearDown(self):
        self.link.stop(save=False)
        self.window.close()
        self.window.deleteLater()

    def test_firmware_2_keeps_its_settings(self):
        """A keyboard on firmware 2 has the Keyboard tab's settings: the update is offered, and
        they stay usable."""
        from keyglow.ui.window import Window
        fake = device.FakeAlt()
        fake.firmware = 2
        link = linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: _keyboard(fake))
        window = Window(link)
        link.start()
        try:
            self.assertTrue(_wait_until(lambda: window.status == device.READY))
            _wait_until(lambda: False, 0.2)
            controls = window.keyboard_controls
            self.assertFalse(controls.update_frame.isHidden())
            self.assertTrue(controls.caps_frame.isEnabled())
            self.assertIn('Caps Lock', controls.update_words.text())
            self.assertIn('Insert', controls.update_words.text())
            controls.set_outdated(True, firmware=5)
            self.assertNotIn('Caps Lock', controls.update_words.text())
        finally:
            link.stop(save=False)
            window.deleteLater()

    def test_update_offered(self):
        controls = self.window.keyboard_controls
        self.assertFalse(controls.update_frame.isHidden())
        self.assertFalse(controls.caps_frame.isEnabled())
        self.assertIn('Firmware update available', self.window.where.text())
        ran = []
        self.window._run_flash = lambda title, steps, words: ran.append(steps)
        os.environ['KEYGLOW_MDLOADER'] = sys.executable          # any file that is there
        try:
            self.window.update_firmware()
        finally:
            del os.environ['KEYGLOW_MDLOADER']
        self.assertTrue(_wait_until(lambda: self.fake.booted))   # asked for its bootloader: no Fn and B
        self.assertEqual(len(ran), 1)
        self.assertNotIn('--upload', ran[0][0][1])               # never Keyglow's firmware as the "original"


if __name__ == '__main__':
    unittest.main(verbosity=1)
