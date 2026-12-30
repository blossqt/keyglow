"""The Mouse page's profile, DPI light and button settings, and their dialogs. Nothing here opens a mouse.

Run: <KeyglowBuild venv>\\Scripts\\python.exe tests\\test_mousebuttons.py"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-mousebuttons-test-')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from keyglow import lamzu, mousekeys, mouselink  # noqa: E402
from keyglow.mousekeys import Action, Button, Macro  # noqa: E402

NAMES = ('Left', 'Right', 'Wheel', 'Back', 'Forward', 'DPI')
MODEL = lamzu.Model('ATK VXE R1 S', 26000, (500, 1000), (1.0, 2.0), (30, 60), True, profiles=4, stages=8,
                    buttons=NAMES)
DEFAULT = tuple(Button(kind) for kind in ('left', 'right', 'middle', 'back', 'forward', 'dpi_cycle'))
SETTINGS = lamzu.Settings(1, (lamzu.Stage(800, (255, 0, 0)), lamzu.Stage(1600, (0, 255, 0))), 0, 1000, 1.0, 4, 30,
                          {}, lamzu.Light('steady', 0xAA, 15), DEFAULT)


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def _page():
    app = _app()
    from keyglow.ui import theme
    if not getattr(app, '_keyglow_themed', False):
        theme.install(app)
        app._keyglow_themed = True
    from keyglow.ui.mouse import MousePage
    return MousePage()


def _view(settings=SETTINGS, model=MODEL, wish=99, **more):
    return mouselink.View(mouselink.READY, model.name, True, settings, model, wish=wish, **more)


def _key(dialog, scan, key=0, down=True, repeat=False, mods=Qt.NoModifier):
    kind = QEvent.KeyPress if down else QEvent.KeyRelease
    QApplication.sendEvent(dialog, QKeyEvent(kind, key, mods, scan, 0, 0, '', repeat))


class PageTest(unittest.TestCase):
    def setUp(self):
        self.page = _page()
        self.wanted = []
        self.page.changed.connect(self.wanted.append)
        self.page.show_view(_view())

    def combo(self, i):
        return self.page.buttons.rows[i][1]

    def pick(self, combo, value):
        combo.setCurrentIndex(combo.findData(value))
        QApplication.processEvents()        # dialogs open a moment later

    def last(self):
        return self.wanted[-1].settings

    def test_showing_changes_nothing(self):
        page = self.page
        page.show_view(_view(SETTINGS.with_(profile=3, light=lamzu.Light('off', 0x1E, 7),
                                            buttons=(Button('left'), Button('other', raw=b'\x09'),
                                                     Button('keys', 1, 6), Button('fire', count=3, interval=50),
                                                     Button('macro', macro=Macro((Action('scroll', 1),))),
                                                     Button('off')))))
        self.assertEqual(self.wanted, [])
        self.assertEqual(page.settings(), page.view.settings)
        for frame in (page.profile_frame, page.buttons.frame, page.light.holder):
            self.assertFalse(frame.isHidden())

    def test_hidden_without_the_feature(self):
        mouse = lamzu.fake_mouse()
        self.page.show_view(_view(mouse.read(), mouse.model))
        page = self.page
        self.assertTrue(page.profile_frame.isHidden() and page.buttons.frame.isHidden())
        self.assertTrue(page.light.holder.isHidden())
        page.show_view(mouselink.View(mouselink.ABSENT))
        self.assertTrue(page.profile_frame.isHidden() and page.buttons.frame.isHidden())
        self.assertEqual(self.wanted, [])

    def test_profile(self):
        page = self.page
        self.assertEqual([page.profile.itemText(i) for i in range(page.profile.count())],
                         ['Profile 1', 'Profile 2', 'Profile 3', 'Profile 4'])
        page.profile.setCurrentIndex(2)
        self.assertEqual(self.wanted, [mouselink.Wish(1, SETTINGS, profile=3)])
        self.assertEqual(page.view.settings, SETTINGS, 'not the new profile until the mouse says so')
        self.assertFalse(page.dpi_frame.isEnabled(), 'the old profile is not edited as the new one')
        other = SETTINGS.with_(profile=3, stages=(lamzu.Stage(400),))
        page.show_view(_view(other))
        self.assertTrue(page.dpi_frame.isEnabled())
        self.assertEqual((page.profile.currentIndex(), page.rows[0][1].value()), (2, 400))
        self.assertEqual(len(self.wanted), 1)

    def test_eight_stages(self):
        for _ in range(8):
            self.page.add.click()
        self.assertEqual(len(self.page.rows), 8)
        self.assertFalse(self.page.add.isEnabled())
        self.assertEqual((self.last().light, self.last().buttons), (SETTINGS.light, DEFAULT))

    def test_light(self):
        light = self.page.light
        self.assertFalse(light.speed.isEnabled())
        self.pick(light.mode, 'breathing')
        self.assertEqual(self.last().light, lamzu.Light('breathing', 0xAA, 15))
        self.assertTrue(light.speed.isEnabled())
        self.pick(light.speed, 20)
        self.pick(light.brightness, 0x55)
        self.assertEqual(self.last().light, lamzu.Light('breathing', 0x55, 20))
        self.pick(light.mode, 'off')
        self.assertFalse(light.brightness.isEnabled() or light.speed.isEnabled())

    def test_odd_light_values_are_kept(self):
        light, odd = self.page.light, lamzu.Light('steady', 0x1E, 7)
        self.page.show_view(_view(SETTINGS.with_(light=odd)))
        self.assertEqual((light.brightness.currentText(), light.speed.currentText()), ('Custom (12%)', 'Custom (7)'))
        self.page.polling.setCurrentIndex(self.page.polling.findData(500))
        self.assertEqual(self.last().light, odd)
        self.pick(light.mode, 'breathing')
        self.assertEqual(self.last().light, lamzu.Light('breathing', 0x1E, 7))
        self.page.show_view(_view(SETTINGS.with_(light=lamzu.Light('off', 0x1E, 7))))
        self.pick(light.mode, 'steady')
        self.assertEqual(self.last().light, lamzu.Light('steady', 0xFF, 7))
        self.assertEqual(light.brightness.count(), 3)

    def test_simple_jobs(self):
        for kind in mousekeys.JOBS:
            before = self.page.view.settings.buttons[1].kind
            self.pick(self.combo(1), kind)
            if kind != before:
                self.assertEqual(self.last(), SETTINGS.with_(buttons=DEFAULT[:1] + (Button(kind),) + DEFAULT[2:]))

    def test_last_left_click_is_kept(self):
        buttons = self.page.buttons
        self.assertFalse(self.combo(0).isEnabled())
        self.assertFalse(buttons.note.isHidden())
        self.pick(self.combo(0), 'right')
        self.assertEqual((self.combo(0).currentData(), self.wanted), ('left', []))
        self.pick(self.combo(1), 'left')
        self.assertTrue(self.combo(0).isEnabled() and buttons.note.isHidden())
        self.pick(self.combo(0), 'right')
        self.assertEqual(self.last().buttons[:2], (Button('right'), Button('left')))
        self.assertFalse(self.combo(1).isEnabled())

    def test_other_is_kept(self):
        other = Button('other', raw=b'\x12\x34')
        self.page.show_view(_view(SETTINGS.with_(buttons=DEFAULT[:5] + (other,))))
        self.assertEqual(self.combo(5).currentText(), 'Other')
        self.pick(self.combo(1), 'off')
        self.assertEqual(self.last().buttons[5], other)
        self.assertLess(self.combo(1).findData('other'), 0)

    def test_dialog_cancelled_and_accepted(self):
        from keyglow.ui import mousebuttons as mb
        for kind, dialog in (('keys', mb.ShortcutDialog), ('fire', mb.FireDialog), ('macro', mb.MacroDialog)):
            with patch.object(dialog, 'exec', lambda self: QDialog.Rejected):
                self.pick(self.combo(3), kind)
            self.assertEqual((self.combo(3).currentData(), self.wanted), ('back', []))
        with patch.object(mb.FireDialog, 'exec', lambda self: QDialog.Accepted):
            self.pick(self.combo(3), 'fire')
        self.assertEqual(self.last().buttons[3], Button('fire', count=3, interval=50))
        name, combo, detail, edit = self.page.buttons.rows[3]
        self.assertEqual((detail.text(), edit.isHidden()), ('3 clicks, 50 ms apart', False))

        def edited(dialog):
            dialog.count.setValue(5)
            return QDialog.Accepted
        with patch.object(mb.FireDialog, 'exec', edited):
            edit.click()
            QApplication.processEvents()
        self.assertEqual(self.last().buttons[3].count, 5)

    def test_restore_defaults(self):
        self.page.buttons.restore.click()
        self.assertEqual(self.wanted, [], 'already the defaults')
        self.page.show_view(_view(SETTINGS.with_(buttons=(Button('off'),) * 6)))     # nothing to lose: no question
        self.page.buttons.restore.click()
        self.assertEqual(self.last().buttons, DEFAULT)

    def test_old_echo_after_a_profile_pick(self):
        page = self.page
        page.profile.setCurrentIndex(2)
        page.show_view(_view(wish=0, battery=lamzu.Battery(50, False)))
        self.assertEqual((page.profile.currentIndex(), page.profile_frame.isEnabled()), (2, False))
        self.assertIn('Battery 50%', page.where.text())
        for index in (2, 0, 2):
            page.profile.setCurrentIndex(index)
        page._changed()
        page.polling.setCurrentIndex(page.polling.findData(500))
        self.assertEqual(self.wanted, [mouselink.Wish(1, SETTINGS, profile=3)])
        page.show_view(_view(SETTINGS.with_(profile=3), wish=1))
        self.assertTrue(page.dpi_frame.isEnabled())
        self.assertEqual(page.profile.currentIndex(), 2)

    def test_old_echo_between_edits_loses_none(self):
        page = self.page
        page.polling.setCurrentIndex(page.polling.findData(500))
        page.lod.setCurrentIndex(page.lod.findData(2.0))
        first = self.wanted[0].settings
        page.show_view(_view(first, wish=1, problem='A note.'))
        self.assertEqual(page.lod.currentData(), 2.0)
        self.assertEqual(page.problem.text(), 'A note.')
        page.sleep.setCurrentIndex(page.sleep.findData(60))
        self.assertEqual(self.last(), SETTINGS.with_(polling=500, lod=2.0, sleep=60))
        self.assertEqual([w.number for w in self.wanted], [1, 2, 3])
        self.assertEqual((self.wanted[0].base, self.wanted[1].base), (SETTINGS, first))
        self.assertEqual(self.wanted[2].base, self.wanted[1].settings)

    def test_views_taken_in_full_despite_the_number(self):
        page = self.page
        other = lamzu.Model('Other mouse', 26000, (500, 1000), (1.0, 2.0), (30, 60), True, profiles=4, buttons=NAMES)
        for view in (mouselink.View(mouselink.ASLEEP, MODEL.name, model=MODEL), mouselink.View(mouselink.ABSENT),
                     _view(SETTINGS.with_(active=1), other, wish=0)):
            page.show_view(_view())
            page.polling.setCurrentIndex(page.polling.findData(500))
            page.show_view(view)
            self.assertIs(page.view, view)
        page.show_view(mouselink.View(mouselink.ASLEEP, MODEL.name, model=MODEL))
        self.assertEqual(page.buttons.value, ())

    def test_stale_dialog_is_closed_and_discarded(self):
        from keyglow.ui import mousebuttons as mb
        page = self.page
        other_model = lamzu.Model('Other mouse', 26000, (500, 1000), (1.0, 2.0), (30, 60), True, buttons=NAMES)
        for view in (_view(SETTINGS.with_(profile=2)), _view(model=other_model),
                     mouselink.View(mouselink.ASLEEP, MODEL.name, model=MODEL),
                     _view(SETTINGS.with_(buttons=DEFAULT[:3] + (Button('off'),) + DEFAULT[4:]))):
            page.show_view(_view())
            seen = []

            def overtaken(dialog):
                page.show_view(view)
                seen.append(dialog)
                return QDialog.Accepted
            with patch.object(mb.FireDialog, 'exec', overtaken):
                self.pick(self.combo(3), 'fire')
            self.assertEqual((len(seen), self.wanted), (1, []))

    def test_dialog_not_opened_for_a_view_already_gone(self):
        from keyglow.ui import mousebuttons as mb
        with patch.object(mb.FireDialog, 'exec') as run:
            self.combo(3).setCurrentIndex(self.combo(3).findData('fire'))
            run.assert_not_called()
            self.page.show_view(_view(SETTINGS.with_(profile=2)))
            QApplication.processEvents()
            run.assert_not_called()

    def test_restore_asks_before_losing_details(self):
        from keyglow.ui import suitetoast
        custom = SETTINGS.with_(buttons=DEFAULT[:3] + (Button('keys', 1, 6), Button('other', raw=b'x'), Button('off')))
        self.page.show_view(_view(custom))
        asked = []

        def answer(index):
            def run(box):
                asked.append(box.accessibleDescription())
                box.answer = index
                return 0
            return run
        for index, count in ((0, 0), (1, 1)):
            with patch.object(suitetoast.Question, 'exec', answer(index)):
                self.page.buttons.restore.click()
                QApplication.processEvents()
            self.assertEqual(len(self.wanted), count)
        self.assertIn('Back: Keyboard shortcut (Ctrl + C)', asked[0])
        self.assertIn('Forward: Other', asked[0])
        self.assertEqual(self.last().buttons, DEFAULT)

    def test_closed_combos_do_not_write_in_passing(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        for combo in (self.combo(1), self.page.profile):
            before = combo.currentIndex()
            for key, text in ((Qt.Key_Down, ''), (Qt.Key_Up, ''), (Qt.Key_Home, ''), (Qt.Key_End, ''),
                              (Qt.Key_PageDown, ''), (Qt.Key_PageUp, ''), (Qt.Key_M, 'm'), (Qt.Key_P, 'p')):
                QApplication.sendEvent(combo, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier, text))
                combo.hidePopup()
            wheel = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                                Qt.NoScrollPhase, False)
            QApplication.sendEvent(combo, wheel)
            self.assertEqual(combo.currentIndex(), before)
        QApplication.processEvents()
        self.assertEqual(self.wanted, [])

    def test_numbers_out_of_range_are_kept(self):
        page = self.page
        odd = SETTINGS.with_(stages=(lamzu.Stage(30000), lamzu.Stage(20)), debounce=20)
        page.show_view(_view(odd))
        page.rows[0][1].editingFinished.emit()
        page.debounce.editingFinished.emit()
        self.assertEqual(self.wanted, [])
        page.polling.setCurrentIndex(page.polling.findData(500))
        self.assertEqual(self.last(), odd.with_(polling=500))
        page.rows[0][1].setValue(400)
        page.rows[0][1].editingFinished.emit()
        self.assertEqual(([s.dpi for s in self.last().stages], self.last().debounce), ([400, 20], 20))
        page.rows[1][1].lineEdit().textEdited.emit('50 DPI')    # typed, though it already showed that
        page.rows[1][1].editingFinished.emit()
        self.assertEqual([s.dpi for s in self.last().stages], [400, 50])
        page.debounce.setValue(3)
        page.debounce.editingFinished.emit()
        self.assertEqual(self.last().debounce, 3)

    def test_words(self):
        from keyglow.ui import mousebuttons as mb
        for bad in ("n't", "'s ", 'Keyglow '):
            self.assertNotIn(bad, mb.LIGHT_NOTE + mb.LEFT_NOTE)


class DialogTest(unittest.TestCase):
    def setUp(self):
        _page()
        from keyglow.ui import mousebuttons
        self.mb = mousebuttons

    def test_leaving_the_window_stops_recording(self):
        dialog = self.mb.ShortcutDialog(Button('back'))
        _key(dialog, 0x1D)
        QApplication.sendEvent(dialog, QEvent(QEvent.WindowDeactivate))
        self.assertEqual((dialog.recording, dialog.button(), dialog._down), (False, Button('keys'), set()))
        self.assertFalse(dialog.ok.isEnabled())
        dialog = self.mb.ShortcutDialog(Button('keys', 1, 6))
        dialog.record(True)
        QApplication.sendEvent(dialog, QEvent(QEvent.WindowDeactivate))
        self.assertEqual(dialog.button(), Button('keys', 1, 6), 'nothing pressed: nothing lost')
        macro = self.mb.MacroDialog(Button('left'))
        macro.record(True)
        _key(macro, 0x1D)
        QApplication.sendEvent(macro, QEvent(QEvent.WindowDeactivate))
        self.assertEqual((macro.recording, [(a.code, a.down) for a in macro.actions]),
                         (False, [(0xE0, True), (0xE0, False)]))

    def test_a_held_key_does_not_close_the_dialog(self):
        for scan, key in ((0x1C, Qt.Key_Return), (0x01, Qt.Key_Escape)):
            dialog = self.mb.ShortcutDialog(Button('back'))
            dialog.show()
            _key(dialog, scan, key)
            for _ in range(3):
                _key(dialog, scan, key, repeat=True)
            self.assertTrue(dialog.isVisible())
            _key(dialog, scan, key, down=False)
            self.assertEqual(dialog.swallow, 0)
            _key(dialog, scan, key)     # pressed again, it does what it always does
            self.assertFalse(dialog.isVisible())

    def test_key_translation(self):
        usage = self.mb.usage_for
        self.assertEqual(usage(0x1E, Qt.Key_Q), 0x04, 'by place, whatever the layout')
        self.assertEqual((usage(0x1C, 0), usage(0x11C, 0), usage(0x1D, 0), usage(0x11D, 0)), (0x28, 0x58, 0xE0, 0xE4))
        self.assertEqual((usage(0x48, 0), usage(0x148, 0), usage(0x35, 0), usage(0x135, 0)), (0x60, 0x52, 0x38, 0x54))
        self.assertEqual((usage(0, Qt.Key_C), usage(0, Qt.Key_F13), usage(0, Qt.Key_Meta)), (0x06, 0x68, 0xE3))
        self.assertEqual(usage(0, 0), 0)
        self.assertEqual(set(self.mb.SCAN_USAGES.values()) - set(mousekeys.KEYS) - set(mousekeys.MODIFIER_USAGES),
                         set())

    def test_shortcut(self):
        dialog = self.mb.ShortcutDialog(Button('back'))
        self.assertFalse(dialog.ok.isEnabled())
        _key(dialog, 0x1D)
        _key(dialog, 0x2E, Qt.Key_C)
        self.assertEqual(dialog.button(), Button('keys', 0x01, 0x06))
        self.assertFalse(dialog.recording)
        self.assertEqual(self.mb.summary(dialog.button()), 'Ctrl + C')
        dialog.record(True)
        _key(dialog, 0x15B)
        _key(dialog, 0x15B, down=False)
        self.assertEqual(dialog.button(), Button('keys', 0x08, 0), 'a modifier alone')
        self.assertTrue(dialog.ok.isEnabled())
        dialog.record(True)
        _key(dialog, 0x0F, Qt.Key_Tab, mods=Qt.AltModifier)
        self.assertEqual(dialog.button(), Button('keys', 0x04, 0x2B))
        dialog.ticks[2].setChecked(False)
        dialog.ticks[1].setChecked(True)
        dialog.keys.setCurrentIndex(dialog.keys.findData(0x46))
        self.assertEqual(dialog.button(), Button('keys', 0x02, 0x46))
        dialog.ticks[1].setChecked(False)
        dialog.keys.setCurrentIndex(0)
        self.assertFalse(dialog.ok.isEnabled())

    def test_right_modifiers_are_kept(self):
        self.assertEqual(self.mb.ShortcutDialog(Button('keys', 0x10, 0x06)).button(), Button('keys', 0x10, 0x06))

    def test_fire(self):
        dialog = self.mb.FireDialog(Button('left'))
        self.assertEqual(dialog.button(), Button('fire', count=3, interval=50))
        self.assertEqual((dialog.count.minimum(), dialog.count.maximum(), dialog.interval.maximum()), (1, 255, 65535))

    def test_recording(self):
        dialog = self.mb.MacroDialog(Button('left'))
        self.assertFalse(dialog.ok.isEnabled())
        with patch.object(self.mb.time, 'monotonic', side_effect=[10.0, 10.12, 10.2]):
            dialog.record(True)
            for scan in (0x0F, 0x1C):
                _key(dialog, scan)
                _key(dialog, scan, repeat=True)
                if scan == 0x0F:
                    _key(dialog, scan, down=False)
            _key(dialog, 0x39, down=False)      # never pressed here
            self.assertFalse(dialog.ok.isEnabled())
            dialog.record(False)
        self.assertEqual(dialog.actions, [Action('key', 0x2B, True, 120), Action('key', 0x2B, False, 80),
                                          Action('key', 0x28, True, 30), Action('key', 0x28, False, 30)])
        self.assertTrue(dialog.ok.isEnabled())

    def test_recording_keys_that_would_close(self):
        dialog = self.mb.MacroDialog(Button('left'))
        dialog.fixed.setChecked(True)
        dialog.fixed_delay.setValue(5)
        dialog.show()
        dialog.record(True)
        for scan, key in ((0x0F, Qt.Key_Tab), (0x1C, Qt.Key_Return), (0x01, Qt.Key_Escape), (0x39, Qt.Key_Space)):
            _key(dialog, scan, key)
            _key(dialog, scan, key, down=False)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(len(dialog.actions), 8)
        self.assertEqual({a.delay for a in dialog.actions}, {5})
        dialog.reject()
        self.assertFalse(dialog.recording)

    def test_recording_stops_at_the_limit_with_everything_released(self):
        dialog = self.mb.MacroDialog(Button('left'))
        dialog.record(True)
        for usage in range(0x04, 0x04 + 60):
            dialog.key(usage, True)
        dialog.record(False)
        self.assertEqual(len(dialog.actions), mousekeys.ACTIONS_MAX)
        self.assertEqual(self.mb.macro_problem(dialog.actions), '')
        self.assertFalse(dialog.add.isEnabled())

    def test_editing_and_validation(self):
        dialog = self.mb.MacroDialog(Button('left'))
        dialog.add_mouse_step()
        dialog.mouse_step.setCurrentIndex(5)
        dialog.add_mouse_step()
        self.assertEqual(dialog.actions, [Action('button', 0, True), Action('button', 0, False),
                                          Action('scroll', 1, True)])
        dialog.move_step(-1)
        self.assertEqual(dialog.actions[1].kind, 'scroll')
        dialog.delay.setValue(65535)
        self.assertEqual(dialog.actions[1].delay, 65535)
        dialog.steps.setCurrentRow(2)
        dialog.remove_step()
        self.assertFalse(dialog.ok.isEnabled())
        self.assertIn('no later release', dialog.reason.text())
        dialog.steps.setCurrentRow(0)
        dialog.remove_step()
        dialog.repeat.setCurrentIndex(dialog.repeat.findData('hold'))
        self.assertFalse(dialog.count.isEnabled())
        self.assertEqual(dialog.button(), Button('macro', macro=Macro((Action('scroll', 1, True, 65535),), 'hold', 1)))

    def test_summaries(self):
        six = (Action('scroll', 1),) * 6
        for button, text in ((Button('macro', macro=Macro(six)), '6 steps, once'),
                             (Button('macro', macro=Macro(six, 'loop', 3)), '6 steps, 3 times'),
                             (Button('macro', macro=Macro(six, 'toggle')), '6 steps, until pressed again'),
                             (Button('fire', count=1, interval=50), '1 click, 50 ms apart'), (Button('off'), '')):
            self.assertEqual(self.mb.summary(button), text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
