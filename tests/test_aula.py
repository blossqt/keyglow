"""F75 lighting, offline. Nothing here opens a physical device."""

import os
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-aula-')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtWidgets import QApplication  # noqa: E402

from keyglow import aula, aulalink, aularadio, device, hid, link  # noqa: E402

USB = hid.Interface('hid#vid_258a&pid_010c&mi_01&col05', 0x258a, 0x010c, 0xff00, 1, 0, 0, 520)


class Port:
    def __init__(self, interface=USB, numbered=True):
        assert numbered
        self.interface = interface
        self.closed = False
        self.identity = bytes.fromhex('03 00 00 00 00 cd')
        page = bytearray(128)
        page[3], page[10], page[11], page[24] = 2, 1, 32, 10
        page[56:58] = b'\xff\xff'
        page[58:96] = bytes([9, 64] + [9, 71] * 18)
        page[126:] = b'\x5a\xa5'
        palette = bytearray(512)
        palette[21:24] = b'\x00\xff\xff'
        palette[506:508] = b'\x5a\xa5'
        keys = bytearray(378)
        for led in (0, 9, 14, 15, 21, 77, 82, 83, 89):
            keys[led] = 255
        self.regions = {4: bytes(page), 6: bytes(keys), 10: bytes(palette)}
        self.sent = []
        self.ignore_save = False

    def set_feature(self, data):
        assert not self.closed and len(data) == 520 and data[0] == 6 and data[3:6] == b'\0\1\0'
        self.sent.append(data)
        command = data[1]
        if command < 128:
            size = int.from_bytes(data[6:8], 'little')
            assert len(self.regions[command]) == size and not any(data[8 + size:])
            if not self.ignore_save:
                self.regions[command] = data[8:8 + size]

    def get_feature(self, report):
        assert report == 6
        header = self.sent[-1][:8]
        data = self.identity if header[1] == 0x82 else self.regions[header[1] - 128]
        return (header + data).ljust(520, b'\0')

    @property
    def writes(self):
        return [data[1] for data in self.sent if data[1] < 128]

    def close(self):
        self.closed = True


class Tests(unittest.TestCase):
    def setUp(self):
        sleep = patch.object(aula.time, 'sleep')
        sleep.start()
        self.addCleanup(sleep.stop)
        self.port = Port()
        self.found = [USB]
        self.worker = aulalink.AulaLink(lambda *args: self.found, lambda *args, **kwargs: self.port)
        self.addCleanup(self.worker._close)

    def load(self):
        self.worker._scan()
        return self.worker._snapshot

    def test_interface_filter(self):
        self.assertTrue(aula.candidate(USB))
        for changes in (dict(vid=1), dict(pid=3), dict(usage_page=1), dict(usage=6),
                        dict(report_feature=65), dict(path='hid#x&mi_00'),
                        dict(vid=0x3554, pid=0xfa09, usage_page=0xff02)):
            self.assertFalse(aula.candidate(replace(USB, **changes)))

    def test_identity_required_even_for_same_usb_id(self):
        self.port.identity = bytes.fromhex('03 00 00 00 01 cd')
        self.assertIsNone(self.load())
        self.assertIsNone(self.load())
        self.assertEqual(self.port.sent, [bytes.fromhex('06 82 01 00 01 00 06 00').ljust(520, b'\0')])
        self.assertTrue(self.port.closed)

    def test_known_models(self):
        for identity, model in aula.MODELS.items():
            self.port.identity = identity
            self.assertEqual(aula.identify(self.port), model)
        self.assertEqual(self.port.writes, [])

    def test_load_only_reads(self):
        state = self.load()
        self.assertEqual(state.current, aula.Lighting(1, 9, 4, False, (0, 255, 255)))
        self.assertEqual(self.port.writes, [])
        self.assertEqual([d[1] for d in self.port.sent], [130, 132, 138, 134])
        self.assertTrue(all(not any(d[8:]) for d in self.port.sent))
        self.worker._job(state, None)
        self.assertEqual(self.port.writes, [])

    def test_short_zero_stale_or_bad_reply(self):
        for data in (bytes(520), bytes(10), bytes.fromhex('06 84 00 00 01 00 80 00') + bytes(512)):
            with patch.object(self.port, 'get_feature', return_value=data), self.assertRaises(aula.Invalid):
                aula.identify(self.port)
        for command, offset, value in ((4, 126, 0), (4, 10, 255), (4, 58, 10), (4, 59, 88), (10, 507, 0)):
            data = bytearray(self.port.regions[command])
            data[offset] = value
            with patch.dict(self.port.regions, {command: bytes(data)}), self.assertRaises(aula.Invalid):
                aula.read(self.port, 'AULA F75')
        self.assertEqual(self.port.writes, [])

    def test_preserve_settings_and_change_only_the_chosen_colour(self):
        state = self.load()
        wanted = aula.Lighting(2, 6, 1, False, (7, 17, 27))
        saved = aula.apply(self.port, state, wanted)
        self.assertEqual(saved.current, wanted)
        self.assertEqual(self.port.writes, [10, 4])
        page = bytearray(state.page)
        page[10] = 2
        page[60:62] = b'\x06\x10'
        self.assertEqual(saved.page, page)
        self.assertEqual(saved.palette, state.palette[:42] + bytes(wanted.rgb) + state.palette[45:])
        self.assertEqual(aula.apply(self.port, saved, saved.current), saved)
        self.assertEqual(self.port.writes, [10, 4])

    def test_saved_palette_slot_is_preserved(self):
        data = bytearray(self.port.regions[4])
        data[59] = 0x46
        self.port.regions[4] = bytes(data)
        state = self.load()
        saved = aula.apply(self.port, state, replace(state.current, brightness=3))
        self.assertEqual(saved.page[58:60], b'\x03\x46')
        self.assertEqual(self.port.writes, [4])

    def test_per_key_and_off(self):
        state = self.load()
        keys = bytearray(state.keys)
        keys[14::126] = b'\x55\xaa\xff'
        saved = aula.apply(self.port, state, aula.Lighting(21, keys=bytes(keys)))
        self.assertEqual(saved.page[9:12], b'\x01\x15\x20')
        self.assertEqual(self.port.writes, [6, 4])
        self.assertEqual(self.port.regions[6][14::126], b'\x55\xaa\xff')
        off = aula.apply(self.port, saved, aula.Lighting(0))
        self.assertEqual(off.page[9:12], b'\0\0\x20')

    def test_unusable_custom_layout_is_not_replaced(self):
        self.port.regions[6] = bytes(378)
        state = self.load()
        self.assertIsNone(state.keys)
        with self.assertRaises(ValueError):
            aula.apply(self.port, state, aula.Lighting(21, keys=bytes(378)))
        self.assertEqual(self.port.writes, [])

    def test_never_write_stale_state_or_retry_failed_save(self):
        state = self.load()
        wanted = state.lighting(2)
        with patch.object(self.port, 'identity', bytes(6)), self.assertRaises(aula.Invalid):
            aula.apply(self.port, state, wanted)
        with patch.dict(self.port.regions, {4: b'\x01' + state.page[1:]}), self.assertRaises(aula.Invalid):
            aula.apply(self.port, state, wanted)
        self.assertEqual(self.port.writes, [])
        self.port.ignore_save = True
        self.worker._job(state, wanted)
        self.assertIsNone(self.worker._snapshot)
        self.worker._job(state, wanted)
        self.assertEqual(self.port.writes, [4])

    def test_unplug_and_reconnect_drops_stale_requests(self):
        state = self.load()
        self.found.clear()
        self.worker._scan()
        self.assertTrue(self.port.closed)
        self.port = Port()
        self.found.append(USB)
        self.assertEqual(self.load(), state)
        self.worker._job(state, state.lighting(3))
        self.assertEqual(self.port.writes, [])

    def test_failed_settings_read_can_reload_without_saving(self):
        with patch.dict(self.port.regions, {4: bytes(128)}):
            self.assertIsNone(self.load())
        self.worker._job(None, None)
        self.assertEqual(self.worker._snapshot.current.effect, 1)
        self.assertEqual(self.port.writes, [])

    def test_all_offered_effects_can_be_selected(self):
        state = self.load()
        for effect in aula.EFFECTS:
            wanted = state.lighting(effect)
            state = aula.apply(self.port, state, wanted)
            self.assertEqual(state.current, wanted)
        self.assertEqual(set(self.port.writes), {4})
        for hidden in (9, 14, 18, 99):
            with self.assertRaises(ValueError):
                aula.apply(self.port, state, aula.Lighting(hidden))

    def test_missing_layout_leaves_other_effects_available(self):
        self.port.regions[6] = bytes(378)
        state = self.load()
        saved = aula.apply(self.port, state, state.lighting(3))
        self.assertEqual(saved.current.effect, 3)
        self.assertEqual(self.port.writes, [4])

    def test_worker_serialises_save_and_shutdown(self):
        replies = []
        ready = threading.Event()

        def receive(model, snapshot, message):
            if model:
                replies.append(snapshot)
                ready.set()

        from PySide6.QtCore import Qt
        self.worker.changed.connect(receive, Qt.DirectConnection)
        self.worker.start()
        try:
            self.assertTrue(ready.wait(3))
            state = replies.pop()
            self.assertEqual(self.port.writes, [])
            ready.clear()
            self.worker.request(state, state.lighting(3))
            self.assertTrue(ready.wait(3))
            self.assertEqual(replies.pop().current.effect, 3)
        finally:
            self.worker.stop()
        self.assertTrue(self.port.closed)
        self.assertEqual(self.port.writes, [4])

    def test_keyboard_pages_and_edits_are_independent(self):
        from keyglow.ui import theme
        from keyglow.ui.window import Window
        app = QApplication.instance() or QApplication([])
        theme.install(app)
        alt = link.Link()
        window = Window(alt, aula_link=self.worker)
        self.addCleanup(window.close)
        window.resize(940, 720)
        window.show()
        state = self.load()
        app.processEvents()
        self.assertEqual(window.nav.titles()[0], 'AULA F75')
        self.assertEqual(window.device_pages.currentIndex(), window.AULA_PAGE)
        page = window.aula_page
        self.assertTrue(page.isVisible())
        self.assertFalse(window.setup_button.isVisible())
        self.assertEqual(len(page.board.keys), 80)
        self.assertFalse(page.save.isEnabled())
        self.assertFalse(page.speed.isVisible())
        page.effect.setCurrentIndex(page.effect.findData(2))
        self.assertTrue(page.speed.isVisible())
        page.speed.setValue(3)
        page.brightness.setValue(7)
        page.colours.setCurrentIndex(0)
        page._colour((30, 120, 250))
        self.assertEqual(page.light, aula.Lighting(2, 7, 1, False, (30, 120, 250)))
        page.effect.setCurrentIndex(page.effect.findData(21))
        page._colour((0, 0, 0))
        page.fill.click()
        self.assertFalse(page.save.isEnabled())
        page._colour((255, 209, 220))
        page.board.keys[14][0].click()
        self.assertEqual(page.light.keys[14::126], bytes(page.brush))
        self.assertTrue(page.save.isEnabled())
        self.assertEqual(self.port.writes, [])
        self.assertIsNone(alt._wanted)
        page.save.click()
        self.assertFalse(window.close())
        self.worker._job(*self.worker._jobs.get_nowait())
        self.assertFalse(page.saving)
        self.assertEqual(self.port.writes, [6, 4])
        self.assertFalse(page.save.isEnabled())
        window._status(device.STOCK)
        self.assertEqual(window.nav.titles()[:2], ['Drop ALT', 'AULA F75'])
        self.assertFalse(window.setup_button.isVisible())
        window.show_device(window.MOUSE_PAGE)
        self.worker._close()
        self.assertEqual(window.device_pages.currentIndex(), window.MOUSE_PAGE)
        self.assertNotIn('AULA F75', window.nav.titles())
        self.assertIsNone(page.snapshot)
        self.assertIsNotNone(state)


RADIO = hid.Interface('hid#vid_3554&pid_fa09&mi_01&col03', 0x3554, 0xfa09, 0xff02, 2, 20, 20, 0)


class Receiver:
    """Simulated 20-byte interrupt reports. No wired feature-report API."""

    def __init__(self, interface=RADIO, numbered=True):
        assert numbered
        self.interface = interface
        self.closed = False
        self.sent = []
        self.replies = []
        self.ack_error = self.ignore_save = self.no_palette = self.asleep = False
        initial = Port()
        settings = bytearray(initial.regions[4])
        # Reactive at brightness zero and speed code two.
        settings[10] = 12
        settings[80:82] = b'\x00\x27'
        self.data = {4: bytes(settings), 9: initial.regions[10]}

    def supports_io_report(self, report_id):
        return report_id == 0x13

    def close(self):
        self.closed = True

    def flush(self):
        self.replies.clear()

    def read(self, timeout_ms):
        if not self.replies:
            raise TimeoutError()
        return self.replies.pop(0)

    def write(self, packet, timeout_ms):
        assert not self.closed and len(packet) == 20 and packet[0] == 19
        assert sum(packet[:-1]) % 256 == packet[-1]
        self.sent.append(packet)
        command, count, index, size = packet[1:5]
        if command in (0x44, 0x49):
            assert packet[2:19] == b'\x01' + bytes(16)
            if self.asleep or (command == 0x49 and self.no_palette):
                return
            data = self.data[command - 64]
            for offset in range(0, len(data), 14):
                chunk = data[offset:offset + 14]
                header = bytes([19, command, 10 if command == 68 else 37, offset // 14, len(chunk)])
                # Last fragment includes unused bytes from an earlier packet.
                body = header + chunk.ljust(14, b'\xff')
                self.replies.append(body + bytes([sum(body) % 256]))
        else:
            assert command in (4, 9)
            assert count == (10 if command == 4 else 37)
            if not index:
                self.pending = bytearray()
            assert len(self.pending) == 14 * index
            self.pending.extend(packet[5:5 + size])
            if index == count - 1 and not self.ignore_save:
                assert len(self.pending) == len(self.data[command])
                self.data[command] = bytes(self.pending)
            self.replies.append(packet if not self.ack_error else bytes(20))

    @property
    def writes(self):
        return [p[1] for p in self.sent if p[1] < 64]


class WirelessTests(unittest.TestCase):
    def setUp(self):
        pause = patch.object(aularadio.time, 'sleep')
        pause.start()
        self.addCleanup(pause.stop)
        self.radio = Receiver()
        self.found = [RADIO]
        self.worker = aulalink.AulaLink(lambda *args: self.found,
                                         lambda interface, numbered: self.radio if interface == RADIO else Port())
        self.addCleanup(self.worker._close)

    def test_only_the_verified_receiver_collection_is_queried(self):
        for page, usage, inputs, outputs, features in ((0xff04, 2, 0, 0, 8), (1, 6, 9, 2, 0), (1, 6, 21, 0, 0),
                                                      (12, 1, 3, 0, 0), (1, 128, 2, 0, 0), (1, 2, 8, 0, 0),
                                                      (0xff02, 2, 20, 19, 0), (0xff02, 1, 20, 20, 0)):
            self.assertFalse(aularadio.candidate(hid.Interface('other', 0x3554, 0xfa09, page, usage,
                                                               inputs, outputs, features)))
        self.assertTrue(aularadio.candidate(RADIO))
        self.assertFalse(aularadio.candidate(replace(RADIO, pid=0xfa08)))
        with patch.object(self.radio, 'supports_io_report', return_value=False):
            self.worker._scan()
        self.assertEqual(self.radio.sent, [])
        self.assertTrue(self.radio.closed)

    def test_receiver_matches_the_diagnostic(self):
        self.worker._scan()
        state = self.worker._snapshot
        self.assertTrue(state.wireless)
        self.assertEqual(self.radio.sent[0], bytes.fromhex('13 44 01' + ' 00' * 16 + ' 58'))
        self.assertEqual(state.current.effect, 12)
        self.assertEqual(state.current.brightness, 0)
        self.assertEqual(state.current.speed, 2)
        self.assertEqual(self.radio.writes, [])

    def test_no_palette_preserves_slot_and_unrelated_bytes(self):
        self.radio.no_palette = True
        original = aularadio.read(self.radio)
        self.assertFalse(original.palette)
        wanted = replace(original.current, brightness=6)
        saved = aularadio.apply(self.radio, original, wanted)
        self.assertEqual(self.radio.writes, [4] * 10)
        self.assertEqual(saved.page, original.page[:80] + b'\x06' + original.page[81:])
        self.assertEqual(saved.current, wanted)
        self.assertEqual(self.radio.sent[-2], bytes.fromhex('13 04 0a 09 02 5a a5' + ' 00' * 12 + ' 2b'))

    def test_colour_save_and_readback(self):
        original = aularadio.read(self.radio)
        wanted = replace(original.lighting(1), rgb=(45, 145, 255))
        saved = aularadio.apply(self.radio, original, wanted)
        self.assertEqual(saved.current, wanted)
        self.assertEqual(self.radio.writes, [9] * 37 + [4] * 10)
        self.assertEqual(saved.palette, original.palette[:21] + bytes(wanted.rgb) + original.palette[24:])
        aularadio.apply(self.radio, saved, saved.current)
        self.assertEqual(len(self.radio.writes), 47)

    def test_reject_missing_corrupt_reordered_or_stale_fragments(self):
        get = self.radio.read
        for prefix in (b'', b'\x13\x44', b'\x13\x49\x0a\x00\x0e', b'\x13\x44\x0a\x01\x0e',
                       b'\x13\x44\x0a\x00\x01', b'\x13\x44\x0a\x00\x0e'):
            def invalid(timeout_ms):
                packet = get(timeout_ms)
                if len(prefix) < 5:
                    return prefix
                if prefix == packet[:5]:
                    return packet[:-1] + bytes([packet[-1] ^ 1])
                body = prefix + packet[5:-1]
                return body + bytes([sum(body) % 256])
            with patch.object(self.radio, 'read', invalid), self.assertRaises(aula.Invalid):
                aularadio.read(self.radio)
        self.radio.data[4] = bytes(128)
        with self.assertRaises(aula.Invalid):
            aularadio.read(self.radio)
        self.assertEqual(self.radio.writes, [])

    def test_reject_stale_snapshot_and_unsupported_modes(self):
        self.radio.no_palette = True
        state = aularadio.read(self.radio)
        with self.assertRaises(ValueError):
            aularadio.apply(self.radio, state, aula.Lighting(21, keys=bytes(378)))
        with self.assertRaises(ValueError):
            aularadio.apply(self.radio, state, replace(state.current, rgb=(255, 0, 0)))
        self.radio.data[4] = b'\x01' + state.page[1:]
        with self.assertRaises(aula.Invalid):
            aularadio.apply(self.radio, state, state.lighting(3))
        self.assertEqual(self.radio.writes, [])

    def test_lost_ack_stops_the_transfer(self):
        self.worker._scan()
        state = self.worker._snapshot
        self.radio.ack_error = True
        self.worker._job(state, state.lighting(3))
        self.worker._job(state, state.lighting(3))
        self.assertEqual(self.radio.writes, [4])
        self.assertIsNone(self.worker._snapshot)

    def test_the_receivers_own_reports_are_passed_over(self):
        # Sent by a real receiver about 0.6 s after a save, wherever that falls in what follows.
        notice = bytes.fromhex('13 0a 01 00 04 07' + ' 00' * 13 + ' 29')
        get = self.radio.read
        for every in (1, 2, 5):
            reads = 0

            def interrupted(timeout_ms):
                nonlocal reads
                reads += 1
                return notice if reads % (every + 1) == 0 else get(timeout_ms)
            with patch.object(self.radio, 'read', interrupted):
                original = aularadio.read(self.radio)
                self.assertTrue(original.palette)
                wanted = replace(original.lighting(1), rgb=(every, 145, 255))
                self.assertEqual(aularadio.apply(self.radio, original, wanted).current, wanted)

    def test_only_its_own_reports_does_not_wait_for_ever(self):
        notice = bytes.fromhex('13 0a 01 00 04 07' + ' 00' * 13 + ' 29')
        clock = iter(range(100))
        with patch.object(self.radio, 'read', lambda timeout_ms: notice), \
                patch.object(aularadio.time, 'monotonic', lambda: next(clock) / 10), self.assertRaises(TimeoutError):
            aularadio.read(self.radio)

    def test_missing_readback_is_not_success(self):
        state = aularadio.read(self.radio)
        self.radio.ignore_save = True
        with self.assertRaises(aula.Invalid):
            aularadio.apply(self.radio, state, state.lighting(3))

    def test_sleep_reload_and_cable_priority(self):
        self.radio.asleep = True
        self.worker._scan()
        self.assertIsNone(self.worker._snapshot)
        self.radio.asleep = False
        self.worker._job(None, None)
        state = self.worker._snapshot
        self.assertTrue(state.wireless)
        self.found.append(USB)
        self.worker._scan()
        self.assertTrue(self.radio.closed)
        self.assertFalse(self.worker._snapshot.wireless)
        self.worker._job(state, state.lighting(1))
        self.assertEqual(self.worker._port.writes, [])
        self.assertEqual(self.radio.writes, [])

    def test_two_receivers_are_ambiguous(self):
        self.found.append(replace(RADIO, path='another'))
        self.worker._scan()
        self.assertIsNone(self.worker._port)
        self.assertEqual(self.radio.sent, [])

    def test_confirmation_and_zero_brightness(self):
        from keyglow.ui.aula import AulaPage
        app = QApplication.instance() or QApplication([])
        page = AulaPage(self.worker)
        page.show()
        self.addCleanup(page.close)
        self.radio.no_palette = True
        self.worker.changed.connect(page.show_device)
        self.worker._scan()
        app.processEvents()
        self.assertIn('2.4 GHz', page.model.text())
        self.assertEqual(page.effect.currentText(), 'Reactive')
        self.assertIn('Brightness is zero', page.hint.text())
        self.assertFalse(page.colours.isVisible())
        self.assertEqual(page.effect.findData(21), -1)
        page.brightness.setValue(5)
        with patch('keyglow.ui.aula.ask', return_value=False):
            page.save.click()
        self.assertTrue(self.worker._jobs.empty())
        with patch('keyglow.ui.aula.ask', return_value=True):
            page.save.click()
        self.assertTrue(page.saving)
        self.worker._job(*self.worker._jobs.get_nowait())
        self.assertFalse(page.saving)
        self.assertEqual(page.snapshot.current.brightness, 5)
        self.assertFalse(page.save.isEnabled())


if __name__ == '__main__':
    unittest.main(verbosity=2)
