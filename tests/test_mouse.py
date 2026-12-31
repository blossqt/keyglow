"""LAMZU mice: the 64-byte protocol against a stand-in dongle that answers as the real one, the
thread that keeps the mouse in step, and the Mouse page.

Run: <KeyglowBuild venv>\\Scripts\\python.exe tests\\test_mouse.py"""

from __future__ import annotations

import json
import os
import sys
import struct
import tempfile
from concurrent.futures import Future
from unittest.mock import Mock, patch
import time
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-mouse-test-')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402
from PySide6.QtGui import QImage, QVector2D, QVector3D  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from keyglow import atk, hid, lamzu, mousekeys, mouselink, op1, op1rgb, otcapture  # noqa: E402


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def _wait_until(test, seconds: float = 3.0) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
        if test():
            return True
        time.sleep(0.01)
    return test()


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.dongle = lamzu.FakeDongle()
        self.mouse = lamzu.fake_mouse(self.dongle)

    def test_reads_what_the_real_maya_x_held(self):
        # As read off the user's Maya X through its 8K dongle on 2026-11-18.
        settings = self.mouse.read()
        self.assertEqual(settings.profile, 2)
        self.assertEqual([s.dpi for s in settings.stages], [800, 1600])
        self.assertEqual(settings.stages[0].color, (208, 0, 103))
        self.assertEqual((settings.active, settings.polling, settings.lod, settings.sleep), (1, 1000, 2.0, 30))
        self.assertEqual(self.mouse.battery(), lamzu.Battery(22, False))

    def test_requests_are_framed_as_lamzus(self):
        self.mouse.read()
        frames = {bytes(r[2:7]) for r in self.dongle.requests}
        self.assertIn(bytes([2, 1, 0, 0x85, 0]), frames, 'the active profile, no profile named')
        self.assertIn(bytes([2, 10, 1, 0x81, 2]), frames, 'the DPI table of profile 2, size 10')
        self.assertIn(bytes([2, 2, 1, 0x80, 2]), frames, 'the polling rate')
        self.assertIn(bytes([2, 3, 0, 0x87, 2]), frames, 'the sleep time')

    def test_writes_only_what_changed_to_the_active_profile(self):
        before = self.mouse.read()
        self.dongle.requests.clear()
        after = before.with_(polling=4000, switches={**before.switches, 'motion_sync': True})
        self.mouse.apply(before, after)
        self.assertEqual([bytes(r[2:8]) for r in self.dongle.requests],
                         [bytes([2, 2, 1, 0x00, 2, 64]), bytes([2, 2, 1, 0x09, 2, 1])])
        self.assertEqual(self.mouse.read(), after)

    def test_stages_and_colours(self):
        before = self.mouse.read()
        stages = before.stages + (lamzu.Stage(3200, (255, 209, 220)),)
        after = before.with_(stages=stages, active=2, lod=0.7, sleep=60, debounce=4)
        self.mouse.apply(before, after)
        self.assertEqual(self.mouse.read(), after)
        self.assertEqual(self.dongle.dpis, [800, 1600, 3200])
        self.assertEqual(self.dongle.values[(1, 0x08)], 0x87, '0.7 mm as LAMZU writes it')

    def test_codes(self):
        self.assertEqual([lamzu.lod_code(mm) for mm in (0.7, 1.0, 1.3, 2.0)], [0x87, 1, 0x13, 2])
        for code in (0x87, 1, 0x13, 2):
            self.assertEqual(lamzu.lod_code(lamzu.lod_mm(code)), code)
        self.assertEqual(lamzu.lod_mm(3), 0.7)

    def test_out_of_range_is_refused_before_anything_is_sent(self):
        before = self.mouse.read()
        self.dongle.requests.clear()
        for bad in (before.with_(polling=125), before.with_(stages=()),
                    before.with_(stages=(lamzu.Stage(40000),)), before.with_(sleep=45)):
            with self.assertRaises(ValueError):
                self.mouse.apply(before, bad)
        self.assertEqual(self.dongle.requests, [])

    def test_an_older_answer_is_not_taken_for_a_new_one(self):
        self.mouse.read()
        self.dongle.asleep = True
        self.mouse.link.WAIT = 0.2
        self.mouse.link.RESEND_AT = ()
        with self.assertRaises(TimeoutError):
            self.mouse.profile()

    def test_a_refusal_says_so(self):
        with self.assertRaises(lamzu.MouseError):
            self.mouse.link.ask(1, 0x80, bytes([3]))          # a profile not active

    def test_answers_must_match(self):
        answer = bytes([0xA1, 0, 2, 2, 1, 0x80, 2, 1]).ljust(64, b'\0')
        self.assertEqual(lamzu.Link._answers(answer, 2, 1, 0x80, bytes([2])), bytes([2, 1]))
        self.assertIsNone(lamzu.Link._answers(answer, 2, 1, 0x80, bytes([1])), 'another profile')
        self.assertIsNone(lamzu.Link._answers(answer, 2, 1, 0x88, bytes([2])), 'another command')
        self.assertIsNone(lamzu.Link._answers(answer, 2, 0, 0x80, bytes([2])), 'another group')
        self.assertIsNone(lamzu.Link._answers(bytes([0xA1, 0, 2, 90, 1, 0x80]).ljust(64, b'\0'),
                                              2, 1, 0x80, bytes([2])), 'longer than the report')


class MouseLinkTest(unittest.TestCase):
    def setUp(self):
        _app()
        self.dongle = lamzu.FakeDongle()
        self.views = []
        self.link = mouselink.MouseLink(opener=lambda: lamzu.fake_mouse(self.dongle))
        self.link.changed.connect(self.views.append)

    def tearDown(self):
        self.link.stop()

    def test_found_read_and_written(self):
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.link.view.status == mouselink.READY))
        view = self.link.view
        self.assertEqual(view.name, 'LAMZU Maya X')
        self.assertEqual(view.battery, lamzu.Battery(22, False))
        self.link.want(mouselink.Wish(1, view.settings, view.settings.with_(polling=8000)))
        self.assertTrue(_wait_until(lambda: self.dongle.values[(1, 0x00)] == 128))
        self.assertTrue(_wait_until(lambda: self.link.view.settings.polling == 8000))

    def test_absent_then_unplugged(self):
        present = []
        link = mouselink.MouseLink(opener=lambda: lamzu.fake_mouse(self.dongle) if present else None)
        link.start()
        try:
            self.assertTrue(_wait_until(lambda: link.view.status == mouselink.ABSENT))
            present.append(True)
            self.assertTrue(_wait_until(lambda: link.view.status == mouselink.READY, 5))
            self.dongle.closed = True
            link.want(mouselink.Wish(1, link.view.settings, link.view.settings.with_(polling=2000)))
            self.assertTrue(_wait_until(lambda: link.view.status == mouselink.ABSENT))
        finally:
            link.stop()

    def test_asleep(self):
        self.dongle.asleep = True

        def sleepy():
            mouse = lamzu.fake_mouse(self.dongle)
            mouse.link.WAIT, mouse.link.RESEND_AT = 0.2, ()
            return mouse
        link = mouselink.MouseLink(opener=sleepy)
        link.start()
        try:
            self.assertTrue(_wait_until(lambda: link.view.status == mouselink.ASLEEP))
        finally:
            link.stop()


class Op1RgbTest(unittest.TestCase):
    # The six collections from the Windows capture. The other receiver has a
    # mouse collection too, but cannot identify an OP1 RGB.
    ports = [
        hid.Interface('MI_00', 0x3367, 0x1905, 1, 2, 8, 0, 0),
        hid.Interface('MI_01_01', 0x3367, 0x1905, 12, 1, 3, 0, 0),
        hid.Interface('MI_01_02', 0x3367, 0x1905, 1, 0x80, 2, 0, 0),
        hid.Interface('MI_01_03', 0x3367, 0x1905, 1, 6, 21, 0, 0),
        hid.Interface('MI_01_04', 0x3367, 0x1905, 1, 2, 8, 0, 0),
        hid.Interface('MI_02', 0x3367, 0x1905, 0xFFA1, 0xA5, 65, 65, 65),
        hid.Interface('receiver', 0x3554, 0xFA09, 1, 2, 8, 0, 0),
    ]

    def test_descriptor_only(self):
        from dataclasses import replace
        self.assertEqual([p.path for p in self.ports if op1rgb.matches(p)], ['MI_02'])
        for change in (dict(vid=0x3554), dict(pid=0x1906), dict(pid=0x1964),
                       dict(usage_page=0xFF01), dict(usage=2), dict(report_feature=64),
                       dict(report_feature=1041)):
            self.assertFalse(op1rgb.matches(replace(self.ports[5], **change)))

    def test_reconnect_without_device_transactions(self):
        present = list(self.ports)
        seen = []
        link = mouselink.MouseLink()
        link.changed.connect(seen.append)

        def scan(vid, pid):
            return [p for p in present if (p.vid, p.pid) == (vid, pid)]

        with patch.object(hid, 'interfaces', side_effect=scan), patch.object(hid, 'Device') as opened, \
                patch.object(hid._hid, 'HidD_SetFeature') as send, patch.object(hid._hid, 'HidD_GetFeature') as get:
            link._look(True)
            self.assertIsNone(link.mouse)
            self.assertIsNone(link.view.settings)
            settings = lamzu.fake_mouse().read()
            link._write(mouselink.Wish(1, settings, settings))
            link._look(False)
            present.remove(self.ports[5])
            link._look(False)
            present.append(self.ports[5])
            link._look(False)
            self.assertEqual([(v.status, v.wish) for v in seen], [
                (mouselink.UNAVAILABLE, 0), (mouselink.UNAVAILABLE, 1), (mouselink.ABSENT, 1),
                (mouselink.UNAVAILABLE, 1)])
            self.assertEqual(link.view.name, 'Endgame Gear OP1 RGB')
            opened.assert_not_called()
            send.assert_not_called()
            get.assert_not_called()

    def test_existing_routes(self):
        real = lamzu.fake_mouse()
        with patch.object(op1, 'open_first', return_value=None), \
                patch.object(lamzu, 'open_first', return_value=real), patch.object(op1rgb, 'detected') as detect:
            self.assertIs(mouselink.open_first(), real)
            detect.assert_not_called()

    def setUp(self):
        # Synthetic Windows capture, independent of the decoder's block table.
        self.ids = {0: 30, 1: 31, 2: 32, 3: 33, 4: 34, 6: 35}
        self.frames = {}
        for block, seq in self.ids.items():
            frame = bytearray(65)
            frame[:8] = bytes((0, 0, 21, seq, block, 2, 2, 5))
            self.frames[block] = frame
        struct.pack_into('<4HIBB', self.frames[0], 8, 400, 800, 1200, 0, 0x80104028, 1, 2)
        self.frames[0][27:31] = bytes((2, 0, 1, 3))
        struct.pack_into('<4H', self.frames[3], 8, 500, 900, 1300, 0)

    def decode(self):
        return op1rgb.decode_capture(self.frames, profile=2, expected_ids=self.ids)

    def test_offline_capture(self):
        profile = self.decode()
        self.assertEqual(profile.cpi, (400, 800, 1200, 0))
        self.assertEqual(profile.cpi_y, (500, 900, 1300, 0))
        self.assertEqual(profile.flags, 0x80104028)
        self.assertEqual((profile.cpi_index, profile.polling_index), (1, 2))
        self.assertEqual((profile.lod_raw, profile.angle_raw, profile.jitter_raw), (2, 1, 3))

    def test_untrusted_reports(self):
        for bad in (bytes(65), self.frames[3][:-1], self.frames[3] + b'\0', self.frames[1]):
            with patch.dict(self.frames, {3: bad}), self.assertRaises(ValueError):
                self.decode()
        for block, index, value in ((3, 0, 1), (3, 2, 20), (3, 2, 51), (3, 3, 32),
                                    (3, 4, 4), (3, 5, 3), (3, 6, 1), (0, 20, 3),
                                    (0, 20, 4), (0, 21, 4), (0, 9, 255)):
            frame = self.frames[block].copy()
            frame[index] = value
            with patch.dict(self.frames, {block: frame}), self.assertRaises(ValueError):
                self.decode()
        with patch.dict(self.ids, {0: 31}), self.assertRaises(ValueError):
            self.decode()
        del self.frames[6]
        with self.assertRaises(ValueError):
            self.decode()


def capture(count=1):
    records = []

    def add(request, body, code=21):
        req = bytes([0, 0]) + bytes(request)
        reply = bytes([0, 0, code, 0]) + bytes(body)
        records.append(dict(request=req.ljust(65, b'\0').hex(), reads=[reply.ljust(65, b'\0').hex()]))

    add([19], [], 20)
    add([17], [1, 2, 3, 4, 1])
    for i in range(count):
        header = bytes([0, i, count - 1, count])
        main = header + struct.pack('<4HIBB', 401, 801, 1600, 3201, 0x9068, 129, 2)
        for block, body in [(0, main), (1, header), (2, header),
                            (3, header + struct.pack('<4H', 400, 901, 0, 3200)),
                            (4, header), (6, header + bytes([2, 9, 8, 7, 60, 35]))]:
            add([51, 0, block, i], body, 20 if block == 6 else 21)
    return records


class CaptureTest(unittest.TestCase):
    def read(self, trace):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'capture.json'
            path.write_text(json.dumps(trace))
            # The session frame in the fixture is redacted.
            import hashlib
            with patch.object(otcapture, '_SESSION', hashlib.sha256(bytes.fromhex(
                    capture()[0]['request'])).hexdigest()):
                return otcapture.read_capture(path)

    def test_profile_set(self):
        trace = capture(5)
        trace[1]['reads'][:0] = ['00' * 65, trace[0]['reads'][0]]
        result = self.read(trace)
        self.assertEqual((result.firmware, result.active, len(result.profiles)), ('1.2.3', 4, 5))
        for text in ('800 × 900 (active)', '125 Hz', 'Breathing', '#090807', 'Speed: 65', 'Off'):
            self.assertIn(text, result.profiles[4])
        # flags 0x9068 have lighting on: breathing, 9 8 7 at 60
        self.assertEqual(result.lighting, (otcapture.Light((9, 8, 7), 0.6, 'breathing'),) * 5)

    def test_invalid_order_and_replies(self):
        t = capture()
        for bad in (t[:-1], t + t, t[:3] + t[4:5] + t[3:4] + t[5:], capture(2)[:8],
                    [None] * 8, 'x' * otcapture.MAX_BYTES):
            with self.assertRaises(ValueError):
                self.read(bad)
        for reads in ([], ['00' * 65] * 11, t[0]['reads'], ['XX' * 65], [123], ['00' * 64]):
            with patch.dict(t[3], reads=reads), self.assertRaises(ValueError):
                self.read(t)
        for row, pos, value in [(0, 3, 1), (2, 20, 130), (3, 6, 1), (4, 7, 2), (7, 13, 101)]:
            frame = bytearray.fromhex(t[row]['reads'][0])
            frame[pos] = value
            with patch.dict(t[row], reads=[frame.hex()]), self.assertRaises(ValueError):
                self.read(t)


class Op1Device:
    def __init__(self):
        self.data = bytearray(1041)
        self.data[:2] = bytes((0xA0, 1))
        self.data[21], self.data[25] = 8, 1
        self.data[29:31] = bytes((1, 4))
        for i, dpi in enumerate((400, 800, 1600, 3200)):
            struct.pack_into('<BHH', self.data, 51 + 5*i, 0, dpi, dpi)
        self.data[77:126] = bytes(range(49))
        self.data[1039] = 92
        self.writes = 0
        self.busy = 0

    def set_feature(self, data, length=None):
        if data == bytes((0xA1, 0x12)) and length == 64:
            return
        assert data[:2] == bytes((0xA0, 0x11)) and len(data) == 1041
        self.writes += 1
        self.data[16:1040] = data[16:1040]

    def get_feature(self, report_id, length):
        if self.busy:
            self.busy -= 1
            return bytes((report_id, 3)).ljust(length, bytes(1))
        if (report_id, length) == (0xA0, 1041):
            return bytes(self.data)
        assert (report_id, length) == (0xA1, 64)
        return bytes((0xA1, 1)) + bytes(62)


class Op1Test(unittest.TestCase):
    def setUp(self):
        self.device = Op1Device()
        self.mouse = op1.Mouse(self.device)
        self.enterContext(patch.object(op1.time, 'sleep'))

    def test_windows_feature_buffers(self):
        port = object.__new__(hid.Device)
        port.interface = hid.Interface('test', 0x3367, 0x1964, 0xFF01, 2, 8, 0, 1041)
        port.numbered, port._handle = True, 1

        def send(handle, buf, size):
            self.assertEqual(size, 1041)
            if buf.raw[0] == 0xA1:
                self.assertEqual(buf.raw, bytes((0xA1, 0x12)) + bytes(1039))
                self.device.set_feature(buf.raw[:2], length=64)
            else:
                self.device.set_feature(buf.raw)
            return True

        def receive(handle, buf, size):
            self.assertEqual(size, 1041)
            report_id = buf.raw[0]
            payload = self.device.get_feature(report_id, 64 if report_id == 0xA1 else 1041)
            buf.raw = payload.ljust(size, bytes(1))
            return True

        with patch.object(hid._hid, 'HidD_SetFeature', side_effect=send), \
                patch.object(hid._hid, 'HidD_GetFeature', side_effect=receive):
            mouse = op1.Mouse(port)
            settings = mouse.read()
            mouse.apply(settings, settings.with_(polling=4000))
            self.assertEqual(mouse.read().polling, 4000)

    def test_op1_failed_read_is_not_absence(self):
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        with patch.object(self.mouse, 'read', side_effect=hid.HidError(5, 'access denied')), \
                patch.object(self.mouse, 'close'):
            link._look(True)
        self.assertEqual(link.view.name, op1.MODEL.name)
        self.assertIn('5', link.view.problem)
        self.assertIsNone(link.view.settings)
        self.assertIsNone(link.mouse)

    def test_op1_locked_or_missing_config_interface(self):
        iface = hid.Interface('test', 0x3367, 0x1964, 0xFF01, 2, 8, 0, 1041)
        link = mouselink.MouseLink()
        with patch.object(hid, 'interfaces', return_value=[iface]), \
                patch.object(hid, 'Device', side_effect=hid.HidError(32, 'locked')):
            link._look(True)
            self.assertIn('32', link.view.problem)
        with patch.object(hid, 'interfaces', return_value=[hid.Interface('test', 0x3367, 0x1964, 1, 2, 8, 0)]), \
                patch.object(hid, 'Device') as device:
            link._look(False)
            device.assert_not_called()
            self.assertIn('interface', link.view.problem)

    def test_wired_timeout_does_not_suggest_a_wireless_receiver(self):
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        with patch.object(self.mouse, 'close'), patch.object(self.mouse, 'read', side_effect=TimeoutError):
            link._look(True)
            self.assertIn('USB cable', link.view.problem)
        link._look(False)
        with patch.object(self.mouse, 'close'), patch.object(self.mouse, 'apply', side_effect=hid.HidError(31, 'io')):
            link._write(mouselink.Wish(1, link.view.settings, link.view.settings.with_(polling=4000)))
            self.assertIn('31', link.view.problem)
            self.assertIsNone(link.view.settings)

    def test_exact_device_only(self):
        iface = hid.Interface('test', 0x3367, 0x1964, 0xFF01, 2, 8, 0, 1041)
        from dataclasses import replace
        with patch.object(hid, 'interfaces', return_value=[
                replace(iface, pid=0x1978), replace(iface, usage_page=1),
                replace(iface, report_feature=64), iface]), patch.object(hid, 'Device') as device:
            self.assertEqual(mouselink.open_first().model, op1.MODEL)
            device.assert_called_once_with(iface, numbered=True)

    def test_physical_stage_switch(self):
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        seen = []
        link.changed.connect(seen.append)
        link._look(True)
        link._look(False)
        self.device.data[29] = 3
        link._look(False)
        self.assertEqual([v.settings.active for v in seen], [1, 3])
        self.assertEqual(self.device.writes, 0)

    def test_change_and_verify(self):
        self.device.busy = 2
        old = self.mouse.read()
        self.assertEqual((old.polling, old.active, old.stages[1].dpi), (1000, 1, 800))
        self.assertEqual(self.device.writes, 0)
        new = old.with_(polling=8000, lod=0.7, active=0, stages=(lamzu.Stage(1200),),
                        switches=dict(old.switches, motion_sync=True))
        before = bytes(self.device.data)
        self.mouse.apply(old, new)
        self.assertEqual(self.mouse.read(), new)
        self.assertEqual(self.device.writes, 1)
        self.assertEqual({i for i, b in enumerate(before) if b != self.device.data[i]},
                         {21, 25, 28, 29, 30, 52, 53, 54, 55})

    def test_invalid_stale_and_split(self):
        self.device.data[51] = 1
        old = self.mouse.read()
        for dpi in (49, 401, 800, 26050):
            with self.assertRaises(ValueError):
                self.mouse.apply(old, old.with_(stages=(lamzu.Stage(dpi),), active=0))
        self.device.data[29] = 2
        with self.assertRaises(lamzu.MouseError):
            self.mouse.apply(old, old.with_(polling=4000))
        self.device.data[30] = 0
        with self.assertRaises(lamzu.MouseError):
            self.mouse.read()
        self.device.busy = 8
        with self.assertRaises(lamzu.MouseError):
            self.mouse.read()
        self.assertEqual(self.device.writes, 0)


class AtkDevice:
    """A stand-in VXE R1 S, holding what the real one held, and answering as it does: a memory of
    settings and macros for each of four profiles, and answers whose tail is left over from older ones."""

    def __init__(self, target=1):
        self.target = target
        self.identity = bytes([0, 2, 9, 0, 0, 0])
        self.profiles = []
        for n in range(4):
            memory = bytearray(atk.MACROS + 6 * atk.SLOT)
            memory[0:3] = bytes([n, 2, 8])
            for i, dpi in enumerate((400, 800, 1600, 3200)):
                struct.pack_into('<HH', memory, 3 + 8 * i, dpi, dpi)
                memory[7 + 8 * i + i % 3] = 255
            memory[0x45:0x4B] = bytes([1, 1, 1, 0, 0, 0])
            memory[0x4C:0x52] = bytes([0, 0x1E, 0x14, 30, 0, 8])
            self.profiles.append(memory)
        self.profile = 0
        self.buffer = bytearray(b'\xAA' * 56)
        self.queue = []
        self.writes = []
        self.asleep = self.closed = False
        self.ignore = ()
        self.reads = []                     # the addresses of the memory reads
        self.after = None                   # called after each write, with its command and values
        self.cut = None                     # macro packets taken before the mouse stops answering

    @property
    def memory(self):
        return self.profiles[self.profile]

    def _set_button(self, index, kind, b2, b3, b4):
        entry = [kind, 0, 0, 0, 0]
        if kind == 1:
            entry = [0] * 5 if b3 == index else [1, 0, b3, 0, 0]       # a button's own default
        elif kind == 3:
            entry = [3, b2, 0, b3, b4]
        elif kind == 5:
            entry = [5, 0, b2, b3, b4]
        self.memory[0x52 + 5 * index:0x57 + 5 * index] = bytes(entry)

    def _set_macro(self, index, n, kind, status, code, second, low, high, ident, start, count):
        slot = atk.MACROS + atk.SLOT * index
        if n == 0:
            self.memory[slot + 2:slot + atk.FOOTER] = bytes(atk.FOOTER - 2)
        self.memory[slot] = start
        if start == 4:
            self.memory[slot + 1] = count
        if kind == 1 and status == 1:
            code ^= 0xFF
        self.memory[slot + 2 + 6 * n:slot + 8 + 6 * n] = bytes([kind, status, code, second, low, high])
        if ident:
            self.memory[slot + atk.FOOTER:slot + atk.SLOT] = bytes([0, n + 2, 0, 0, 0, 0, 0, 0])
            self.memory[0x52 + 5 * index:0x57 + 5 * index] = bytes([4, 0, 0, ident, 0])

    def close(self):
        self.closed = True

    def press(self, stage):
        """The DPI button: the mouse moves to another stage and says so."""
        self.memory[1] = stage
        self.queue.append(bytes([8, 0, 0x73, 1, 5]).ljust(64, b'\0'))

    def switch(self, profile, event=True):
        """A button moved the mouse to another profile, and it may say so."""
        self.profile = profile
        if event:
            self.queue.append(bytes([8, 0, 0x73, 2, 2]).ljust(64, b'\0'))

    def read(self, timeout_ms=1000):
        if self.closed:
            raise hid.HidError(1167, 'unplugged')
        if not self.queue:
            raise TimeoutError
        return self.queue.pop(0)

    def write(self, data, timeout_ms=1000):
        if self.closed:
            raise hid.HidError(1167, 'unplugged')
        assert len(data) == 64 and data[0] == 8 and data[1] == sum(data[2:]) & 255 and data[2] == 0x72
        command, length, values = data[6], data[7], data[8:]
        if self.asleep or data[5] != self.target:
            return
        assert (data[3], length) == atk._SIZES[command]
        if command == atk.MACRO and self.cut is not None:
            if not self.cut:
                self.asleep = True
                return
            self.cut -= 1
        payload = values[:length]
        if command == atk.IDENTIFY:
            payload = self.identity
        elif command == atk.BATTERY:
            payload = bytes([70])
        elif command == atk.CHARGING:
            payload = bytes([0])
        elif command == atk.MEMORY:
            at = values[0] | values[1] << 8
            assert 1 <= values[2] <= 10
            self.reads.append(at)
            payload = values[:3] + self.memory[at:at + values[2]]
        else:
            self.writes.append((command, bytes(payload)))
            if command in self.ignore:
                pass
            elif command == atk.STAGE:
                self.memory[3 + 8 * values[0]:11 + 8 * values[0]] = values[1:8] + b'\0'
                if values[9]:
                    self.memory[1] = values[0]
            elif command == atk.BUTTON:
                self._set_button(*values[:5])
                payload += b'\1'
            elif command == atk.MACRO:
                self._set_macro(*values[:11])
            elif command == atk.PROFILE:
                if values[0] < 4:
                    self.profile = values[0]
            else:
                at = {atk.RATE: 0x43, atk.LOD: 0x45, 0x0D: 0x47, 0x0B: 0x48, 0x0C: 0x49, 0x1F: 0x4A,
                      atk.LIGHT: 0x4C, atk.SLEEP: 0x4F, atk.DEBOUNCE: 0x51}[command]
                self.memory[at:at + length] = values[:length]
        if self.after and command not in (atk.IDENTIFY, atk.BATTERY, atk.CHARGING, atk.MEMORY):
            self.after(command, values[:length])
        self.buffer[:len(payload)] = payload
        self.queue.append((bytes([8, 0x72, 0, length + 4, 0, command, length]) + self.buffer).ljust(64, b'\0')[:64])


class AtkTest(unittest.TestCase):
    def setUp(self):
        self.device = AtkDevice()
        self.mouse = atk.Mouse(self.device, atk.RECEIVER)
        self.mouse.WAIT = 0.01
        self.mouse.MACRO_GAP = 0

    def _buttons(self, settings, changes):
        buttons = list(settings.buttons)
        for index, button in changes.items():
            buttons[index] = button
        return settings.with_(buttons=tuple(buttons))

    def test_reads_what_the_real_r1_s_held(self):
        settings = self.mouse.read()
        self.assertEqual([s.dpi for s in settings.stages], [400, 800, 1600, 3200])
        self.assertEqual((settings.profile, settings.active, settings.polling, settings.lod, settings.debounce,
                          settings.sleep), (1, 2, 1000, 2.0, 8, 30))
        self.assertEqual(settings.switches, dict(motion_sync=True, angle_snap=False, ripple=False, hyper=False))
        self.assertEqual(settings.light, lamzu.Light('off', 0x1E, 0x14))
        self.assertEqual([b.kind for b in settings.buttons],
                         ['left', 'right', 'middle', 'back', 'forward', 'dpi_cycle'])
        self.assertEqual(self.mouse.battery(), lamzu.Battery(70, False))
        self.assertEqual(self.mouse.model.name, 'ATK VXE R1 S')
        self.assertEqual(self.device.writes, [])

    def test_frame(self):
        # From a capture of the same receiver: the DPI table's first read.
        self.assertEqual(atk.frame(atk.MEMORY, bytes([1, 0, 10]), 1)[:11].hex(' '), '08 ac 72 0a 00 01 17 0d 01 00 0a')

    def test_writes_only_what_changed(self):
        old = self.mouse.read()
        for changes, writes in (
                (dict(polling=500), [(1, b'\1')]), (dict(lod=1.0), [(3, b'\1\0')]),
                (dict(debounce=4), [(0x16, b'\4')]), (dict(sleep=300), [(0x15, b'\x2c\1')]),
                (dict(switches=dict(old.switches, ripple=True)), [(0x0C, b'\1')]),
                (dict(active=0), [(2, bytes([0, 0x90, 1, 0x90, 1, 255, 0, 0, 0, 1]))])):
            with self.subTest(changes):
                self.device.writes.clear()
                new = old.with_(**changes)
                self.mouse.apply(old, new)
                self.assertEqual(self.device.writes, writes)
                self.assertEqual(self.mouse.read(), new)
                self.mouse.apply(new, old)
        self.assertEqual(self.mouse.read(), old)

    def test_up_to_eight_stages(self):
        old = self.mouse.read()
        more = tuple(lamzu.Stage(dpi, (1, 2, 3)) for dpi in (4000, 5000, 6000, 7000))
        new = old.with_(stages=old.stages + more, active=7)
        self.assertEqual(self.mouse.apply(old, new), new)
        with self.assertRaises(ValueError):
            self.mouse.apply(new, new.with_(stages=new.stages + (lamzu.Stage(8000),)))

    def test_light(self):
        old = self.mouse.read()
        new = old.with_(light=lamzu.Light('breathing', 0xFF, 10))
        self.assertEqual(self.mouse.apply(old, new), new)
        self.assertEqual(self.device.writes, [(0x14, bytes([1, 0xFF, 10]))])
        self.assertEqual(self.mouse.apply(new, new.with_(light=lamzu.Light('steady', 0x55, 15))).light.mode, 'steady')
        self.device.memory[0x4C] = 9
        unknown = self.mouse.read()
        self.assertIsNone(unknown.light)
        self.device.writes.clear()
        with self.assertRaises(ValueError):
            self.mouse.apply(unknown, unknown.with_(light=new.light))
        self.mouse.apply(unknown, unknown.with_(debounce=4))
        self.assertEqual(self.device.writes, [(0x16, b'\4')])

    def test_competition_mode(self):
        old = self.mouse.read()
        new = old.with_(switches=dict(old.switches, hyper=True))
        self.assertEqual(self.mouse.apply(old, new), new)
        self.assertEqual(self.device.memory[0x4A], 4)
        self.assertEqual(self.mouse.apply(new, old), old)
        self.assertEqual(self.device.writes, [(0x1F, b'\4'), (0x1F, b'\0')])

    def test_another_profile_is_only_switched_to(self):
        other = self.device.profiles[2]
        other[0x51] = 4
        struct.pack_into('<HH', other, 3, 450, 450)
        old = self.mouse.read()
        held = self.mouse.apply(old, old.with_(profile=3, polling=500))
        self.assertEqual((held.profile, held.debounce, held.stages[0].dpi, held.polling), (3, 4, 450, 1000))
        self.assertEqual(self.device.writes, [(0x0A, b'\2')])
        for bad in (0, 5):
            with self.assertRaises(ValueError):
                self.mouse.apply(held, held.with_(profile=bad))
        self.assertEqual(self.mouse.apply(held, held.with_(profile=1)), old)
        self.device.ignore = (atk.PROFILE,)
        with self.assertRaises(lamzu.MouseError):
            self.mouse.apply(old, old.with_(profile=2))

    def test_every_button_job_reads_back(self):
        Button = mousekeys.Button
        old = self.mouse.read()
        jobs = [Button(job) for job in mousekeys.JOBS]
        jobs += [Button('keys', modifiers=3, key=6), Button('keys', modifiers=8), Button('keys', key=0x68),
                 Button('fire', count=3, interval=300)]
        now = old
        for job in jobs:
            for index in (1, 5):
                with self.subTest(job=job, index=index):
                    new = self._buttons(now, {index: job})
                    now = self.mouse.apply(now, new)
                    self.assertEqual(now, new)
        self.assertEqual(self.mouse.apply(now, old), old)
        self.assertEqual(self.device.memory[0x52:0x70], bytes(30), 'a button\'s own job is stored as the default')

    def test_button_bytes(self):
        Button = mousekeys.Button
        old = self.mouse.read()
        for job, sent, stored in (
                (Button('forward'), (1, 0, 4, 0), (1, 0, 4, 0, 0)),
                (Button('keys', modifiers=1, key=6), (3, 1, 6, 0), (3, 1, 0, 6, 0)),
                (Button('fire', count=3, interval=300), (5, 3, 44, 1), (5, 0, 3, 44, 1)),
                (Button('profile_2'), (18, 0, 0, 0), (18, 0, 0, 0, 0)),
                (Button('off'), (255, 0, 0, 0), (255, 0, 0, 0, 0))):
            with self.subTest(job):
                self.device.writes.clear()
                new = self._buttons(old, {3: job})
                self.mouse.apply(old, new)
                self.assertEqual(self.device.writes, [(5, bytes([3, *sent]))])
                self.assertEqual(self.device.memory[0x61:0x66], bytes(stored))
                self.mouse.apply(new, old)
                self.assertEqual(self.device.writes[-1], (5, bytes([3, 0, 0, 0, 0])))

    def test_macros_in_every_repeat_mode(self):
        Action, Macro = mousekeys.Action, mousekeys.Macro
        actions = (Action('key', 0xE0), Action('key', 6, delay=65535), Action('key', 6, False, 0),
                   Action('key', 0xE0, False), Action('button', mousekeys.FORWARD), Action('scroll', 1),
                   Action('button', mousekeys.FORWARD, False), Action('scroll', -1, delay=0))
        old = now = self.mouse.read()
        for repeat, count in (('loop', 5), ('hold', 1), ('toggle', 1), ('any', 1), ('loop', 255)):
            for index in (3, 5):
                with self.subTest(repeat=repeat, index=index):
                    job = mousekeys.Button('macro', macro=Macro(actions, repeat, count))
                    new = self._buttons(now, {index: job})
                    now = self.mouse.apply(now, new)
                    self.assertEqual(now, new)
                    self.assertEqual(self.mouse.read(), new)
        self.assertEqual(self.mouse.apply(now, old), old)

    def test_the_longest_macro_and_its_packets(self):
        Action = mousekeys.Action
        old = self.mouse.read()
        actions = (Action('key', 4), Action('key', 4, False)) * 35
        new = self._buttons(old, {5: mousekeys.Button('macro', macro=mousekeys.Macro(actions, 'hold', 7))})
        held = self.mouse.apply(old, new)
        self.assertEqual(held.buttons[5].macro, mousekeys.Macro(actions, 'hold'), 'a count only a loop uses')
        self.assertEqual(len(self.device.writes), 70)
        self.assertEqual(self.device.writes[0], (6, bytes([5, 0, 0, 0, 4, 0, 30, 0, 0, 1, 1])))
        self.assertEqual(self.device.writes[-1], (6, bytes([5, 69, 0, 1, 4, 0, 30, 0, 1, 1, 1])))

    def test_a_macro_that_cannot_be_understood_is_kept(self):
        slot = atk.MACROS + 3 * atk.SLOT
        self.device.memory[0x61:0x66] = bytes([4, 0, 0, 1, 0])
        for data, footer in ((b'', 0), (bytes([4, 1, 9, 0, 1, 0, 0, 0]), 2), (bytes([7, 1, 0, 0, 4, 0, 0, 0]), 2)):
            self.device.memory[slot:slot + 8] = data.ljust(8, b'\0')
            self.device.memory[slot + atk.FOOTER + 1] = footer
            settings = self.mouse.read()
            self.assertEqual(settings.buttons[3], mousekeys.Button('other', raw=bytes([4, 0, 0, 1, 0])))

    def test_refused_buttons_send_nothing(self):
        Action, Button, Macro = mousekeys.Action, mousekeys.Button, mousekeys.Macro
        old = self.mouse.read()
        press = (Action('key', 4), Action('key', 4, False))
        macros = (Macro(()), Macro(press * 35 + press[:1]), Macro(press, 'loop', 0), Macro(press, 'loop', 256),
                  Macro(press, 'never'), Macro(press[:1]), Macro((press[1], press[0])),
                  Macro((Action('button', mousekeys.LEFT),)), Macro((Action('key', 1), Action('key', 1, False))),
                  Macro((Action('button', 5), Action('button', 5, False))), Macro((Action('scroll', 2),)),
                  Macro((Action('wheel', 1),)), Macro((Action('scroll', 1, delay=65536),)),
                  Macro((Action('scroll', 1, delay=-1),)))
        jobs = [Button('macro', macro=macro) for macro in macros]
        jobs += [Button('macro'), Button('keys'), Button('fire', count=0, interval=10),
                 Button('fire', count=256, interval=10), Button('fire', count=2, interval=0),
                 Button('fire', count=2, interval=65536), Button('other', raw=bytes(5)), Button('dance')]
        for job in jobs:
            with self.subTest(job), self.assertRaises(ValueError):
                # A good change before the bad one is not sent either.
                self.mouse.apply(old, self._buttons(old, {1: Button('off'), 3: job}).with_(polling=500))
        with self.assertRaises(ValueError):
            self.mouse.apply(old, self._buttons(old, {0: Button('right')}))
        self.assertEqual(self.device.writes, [])

    def test_a_moved_left_click_is_written_first(self):
        Button = mousekeys.Button
        old = self.mouse.read()
        new = self._buttons(old, {0: Button('right'), 1: Button('left')})
        self.assertEqual(self.mouse.apply(old, new), new)
        self.assertEqual(self.device.writes, [(5, bytes([1, 1, 0, 0, 0])), (5, bytes([0, 1, 0, 1, 0]))])

    def test_another_job_is_kept_as_found(self):
        self.device.memory[0x57:0x5C] = bytes([2, 0, 0, 0xCD, 0])
        self.device.memory[0x5C:0x61] = bytes([3, 0, 0, 4, 5])
        old = self.mouse.read()
        self.assertEqual(old.buttons[1:3], (mousekeys.Button('other', raw=bytes([2, 0, 0, 0xCD, 0])),
                                            mousekeys.Button('other', raw=bytes([3, 0, 0, 4, 5]))))
        new = self._buttons(old, {3: mousekeys.Button('off')})
        self.assertEqual(self.mouse.apply(old, new), new)
        self.assertEqual(self.device.writes, [(5, bytes([3, 255, 0, 0, 0]))])
        with self.assertRaises(ValueError):
            self.mouse.apply(new, self._buttons(new, {4: new.buttons[1]}))

    def test_a_button_that_did_not_hold_is_reported(self):
        old = self.mouse.read()
        self.device.ignore = (atk.BUTTON,)
        with self.assertRaises(lamzu.MouseError):
            self.mouse.apply(old, self._buttons(old, {3: mousekeys.Button('off')}))

    def _macro(self, settings, index, pairs, code=4):
        actions = (mousekeys.Action('key', code), mousekeys.Action('key', code, False)) * pairs
        return self._buttons(settings, {index: mousekeys.Button('macro', macro=mousekeys.Macro(actions))})

    def _lefts(self, profile):
        memory = self.device.profiles[profile]
        return [i for i in range(6) if atk._is_left(i, atk._entry(memory[atk.BUTTONS:], i))]

    def test_a_macro_write_cut_off_leaves_the_button_off(self):
        old = self.mouse.read()
        first = self.mouse.apply(old, self._macro(old, 3, 1))
        self.device.writes.clear()
        self.device.cut = 5
        with self.assertRaises(TimeoutError):
            self.mouse.apply(first, self._macro(first, 3, 4, code=5))
        self.assertEqual(self.device.writes[0], (atk.BUTTON, bytes([3, 255, 0, 0, 0])))
        self.device.asleep = False
        self.assertEqual(self.mouse.read().buttons[3], mousekeys.Button('off'))

    def test_what_a_cut_off_write_left_in_a_slot_is_not_a_macro(self):
        old = self.mouse.read()
        self.mouse.apply(old, self._macro(old, 3, 2))
        self.device.memory[atk.MACROS + 3 * atk.SLOT + atk.FOOTER + 1] = 3     # the footer of a shorter one
        self.assertEqual(self.mouse.read().buttons[3].kind, 'other')

    def test_a_profile_changed_between_button_writes_stops_them(self):
        Button = mousekeys.Button
        for event in (True, False):
            with self.subTest(event=event):
                self.setUp()
                old = self.mouse.read()
                self.device.after = lambda command, values: self.device.switch(1, event)
                with self.assertRaisesRegex(lamzu.MouseError, 'profile changed'):
                    self.mouse.apply(old, self._buttons(old, {0: Button('right'), 1: Button('left')}))
                self.assertEqual(len(self.device.writes), 1)
                self.assertTrue(self._lefts(0) and self._lefts(1))
                self.assertTrue(self.mouse.moved())

    def test_a_profile_event_alone_stops_the_writes(self):
        old = self.mouse.read()
        self.device.after = lambda command, values: self.device.switch(0)      # away and back
        with self.assertRaisesRegex(lamzu.MouseError, 'profile changed'):
            self.mouse.apply(old, old.with_(polling=500, debounce=4))
        self.assertEqual(len(self.device.writes), 1)
        self.assertTrue(self.mouse.moved())

    def test_the_last_left_click_is_not_written_over(self):
        Button = mousekeys.Button
        old = self.mouse.read()
        self.device.ignore = (atk.BUTTON,)
        with self.assertRaisesRegex(lamzu.MouseError, 'left click'):
            self.mouse.apply(old, self._buttons(old, {0: Button('right'), 1: Button('left')}))
        self.assertEqual(self.device.writes, [(atk.BUTTON, bytes([1, 1, 0, 0, 0]))])

    def test_a_left_click_lost_in_writing_is_restored(self):
        Button = mousekeys.Button
        old = self.mouse.read()

        def lose(command, values):
            if values[:2] == bytes([0, 1]):
                self.device.memory[0x57] = 255
        self.device.after = lose
        with self.assertRaisesRegex(lamzu.MouseError, 'left click'):
            self.mouse.apply(old, self._buttons(old, {0: Button('right'), 1: Button('left')}))
        self.assertEqual(self.device.writes[-1], (atk.BUTTON, bytes(5)))
        self.assertEqual(self._lefts(0), [0])

    def test_a_profile_found_without_a_left_click_can_be_changed(self):
        self.device.memory[0x52] = 255
        old = self.mouse.read()
        new = self._buttons(old, {3: mousekeys.Button('off')})
        self.assertEqual(self.mouse.apply(old, new), new)

    def test_dpi_pressed_while_stages_are_removed(self):
        old = self.mouse.read()

        def press(command, values):
            if command == atk.STAGE and values[1:3] == bytes(2):
                self.device.press(3)
        self.device.after = press
        held = self.mouse.apply(old, old.with_(stages=old.stages[:2], active=1))
        self.assertEqual((held.active, self.device.memory[1], len(held.stages)), (1, 1, 2))

    def test_a_stage_that_stays_is_chosen_before_others_go(self):
        old = self.mouse.read()
        self.mouse.apply(old, old.with_(stages=old.stages[:3]))
        self.assertEqual([(values[0], values[-1]) for _, values in self.device.writes], [(2, 1), (3, 0)])

    def test_a_mouse_past_its_last_stage_is_put_back(self):
        self.device.memory[1] = 6
        old = self.mouse.read()
        self.assertEqual(old.active, 0)
        self.mouse.apply(old, old.with_(debounce=4))
        self.assertEqual((self.device.memory[1], self.device.writes[0][1][-1]), (0, 1))

    def test_a_changed_stage_is_not_chosen_again_once_left(self):
        old = self.mouse.read()
        load = self.mouse._load

        def pressed_after(**how):
            self.mouse._load = load
            result = load(**how)
            self.device.press(0)
            return result
        self.mouse._load = pressed_after
        stages = old.stages[:2] + (lamzu.Stage(1700, old.stages[2].color),) + old.stages[3:]
        held = self.mouse.apply(old, old.with_(stages=stages))
        self.assertEqual((held.active, held.stages[2].dpi, self.device.writes[0][1][-1]), (0, 1700, 0))

    def test_macro_slots_are_not_read_again_for_nothing(self):
        def slot_reads(index):
            start = atk.MACROS + atk.SLOT * index
            return sum(start <= at < start + atk.SLOT for at in self.device.reads)
        old = self.mouse.read()
        old = self.mouse.apply(old, self._macro(old, 3, 20))
        self.device.reads.clear()
        new = self.mouse.apply(old, old.with_(debounce=4))
        self.assertEqual(slot_reads(3), 1, 'the footer, once')
        self.device.reads.clear()
        self.mouse.apply(new, self._macro(new, 4, 1))
        self.assertEqual(slot_reads(3), 1)
        self.assertGreater(slot_reads(4), 1)

    def test_stages_added_changed_and_removed(self):
        old = self.mouse.read()
        for stages, active in ((old.stages + (lamzu.Stage(6400),), 4), (old.stages[1:], 1), (old.stages[:1], 0),
                               ((lamzu.Stage(450, old.stages[0].color),) + old.stages[1:], 2)):
            new = old.with_(stages=stages, active=active)
            self.mouse.apply(old, new)
            self.assertEqual(self.mouse.read(), new)
            self.mouse.apply(new, old)
            self.assertEqual(self.mouse.read(), old)

    def test_refused_before_anything_is_sent(self):
        old = self.mouse.read()
        changed = (lamzu.Stage(500),) + old.stages[1:]
        for bad in (old.with_(polling=8000), old.with_(debounce=0), old.with_(sleep=45), old.with_(lod=0.7),
                    old.with_(stages=()), old.with_(stages=(lamzu.Stage(150),), active=0),
                    old.with_(stages=(lamzu.Stage(815),), active=0), old.with_(stages=(lamzu.Stage(15050),), active=0)):
            with self.assertRaises(ValueError):
                self.mouse.apply(old, bad)
        struct.pack_into('<H', self.device.memory, 13, 850)         # stage 2's Y alone
        with self.assertRaises(ValueError):
            self.mouse.apply(old, old.with_(stages=(changed[0], lamzu.Stage(900)) + old.stages[2:]))
        self.device.memory[0x43] = 1
        with self.assertRaises(lamzu.MouseError):
            self.mouse.apply(old, old.with_(debounce=4))
        self.assertEqual(self.device.writes, [])

    def test_a_write_that_did_not_hold_is_reported(self):
        old = self.mouse.read()
        self.device.ignore = (atk.RATE,)
        with self.assertRaises(lamzu.MouseError):
            self.mouse.apply(old, old.with_(polling=500))

    def test_dpi_button(self):
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        self.addCleanup(link.stop)
        link.start()
        self.assertTrue(_wait_until(lambda: link.view.status == mouselink.READY))
        self.device.press(3)
        self.assertTrue(_wait_until(lambda: link.view.settings.active == 3))
        # A change made on a page that had not caught up leaves the mouse on its stage.
        old = link.view.settings.with_(active=1)
        self.mouse.apply(old, old.with_(debounce=4))
        self.assertEqual((self.device.memory[1], self.device.memory[0x51]), (3, 4))

    def test_another_mouse_behind_the_receiver_is_left_alone(self):
        self.device.identity = bytes([0, 2, 13, 0, 0, 0])
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        link._look(True)
        self.assertIn('not supported', link.view.problem)
        self.assertIsNone(link.view.settings)
        self.assertIsNone(link.mouse)
        self.assertEqual(self.device.writes, [])

    def test_a_mouse_changed_since_is_not_written(self):
        old = self.mouse.read()
        self.device.identity = bytes([0, 2, 8, 0, 0, 0])
        with self.assertRaises(atk.Unsupported):
            self.mouse.apply(old, old.with_(polling=500))
        self.assertEqual(self.device.writes, [])

    def test_asleep_then_awake(self):
        self.device.asleep = True
        link = mouselink.MouseLink(opener=lambda: self.mouse)
        with patch.object(self.mouse, 'close'):
            link._look(True)
            self.assertEqual(link.view.status, mouselink.ASLEEP)
            self.assertIsNone(link.mouse, 'looked for again, on its cable too')
            self.device.asleep = False
            link._look(False)
            self.assertEqual(link.view.status, mouselink.READY)

    def test_cable_first_and_the_settings_collection_only(self):
        def port(pid, page, size=64):
            return hid.Interface(f'{pid:x}-{page:x}', atk.VID, pid, page, 1, size, size)
        ports = [port(atk.RECEIVER, 0xFFB3), port(atk.RECEIVER, 0xFF05), port(atk.CABLE, 0xFF05)]
        with patch.object(hid, 'interfaces', side_effect=lambda v, p: [q for q in ports if q.pid == p]), \
                patch.object(hid, 'Device') as opened:
            self.assertEqual(atk.open_first().pid, atk.CABLE)
            ports.pop()
            self.assertEqual(atk.open_first().pid, atk.RECEIVER)
            self.assertEqual([c.args[0].path for c in opened.call_args_list], ['124d-ff05', '1216-ff05'])

    def test_on_the_cable(self):
        mouse = atk.Mouse(AtkDevice(target=0), atk.CABLE)
        old = mouse.read()
        mouse.apply(old, old.with_(polling=500))
        self.assertEqual(mouse.read().polling, 500)


class WishTest(unittest.TestCase):
    """The link's answers to the page's wishes, a step at a time."""

    def setUp(self):
        _app()
        self.device = AtkDevice()
        self.views = []

        def opener():
            self.device.closed = False
            mouse = atk.Mouse(self.device, atk.RECEIVER)
            mouse.WAIT, mouse.MACRO_GAP = 0.01, 0
            return mouse
        self.link = mouselink.MouseLink(opener=opener)
        self.link.changed.connect(self.views.append)
        self.addCleanup(self.link.stop)
        self.link._step()
        self.shown = self.link.view.settings

    def _ask(self, number, base=None, profile=None, **changes):
        base = base or self.shown
        self.link.want(mouselink.Wish(number, base, None if profile else base.with_(**changes), profile))

    def test_done_refused_and_needless_are_all_answered(self):
        self._ask(1, polling=500)
        self.link._step()
        self.assertEqual((self.link.view.wish, self.link.view.settings.polling), (1, 500))
        self._ask(2, self.link.view.settings, debounce=0)
        self.link._step()
        self.assertEqual(self.link.view.wish, 2)
        self.assertIn('not applied', self.link.view.problem)
        self.device.writes.clear()
        self._ask(3, profile=1)
        self.link._step()
        self.assertEqual((self.link.view.wish, self.device.writes), (3, []))
        self._ask(4, profile=3)
        self.link._step()
        self.assertEqual((self.link.view.wish, self.link.view.settings.profile), (4, 3))
        count = len(self.views)
        self.link._look(False)
        self.assertEqual(len(self.views), count, 'nothing new to say')

    def test_the_newest_settings_wish_is_written_before_the_profile(self):
        self._ask(1, polling=250)
        self._ask(2, profile=2)
        self._ask(3, polling=500)
        self.link._step()
        self.assertEqual([command for command, _ in self.device.writes], [atk.RATE, atk.PROFILE])
        self.assertEqual(self.device.profiles[0][0x43], 1)
        self.assertEqual((self.link.view.wish, self.link.view.settings.profile), (3, 2))

    def test_a_stage_picked_or_removed_survives_the_next_edit(self):
        picked = self.shown.with_(active=1)
        self._ask(1, active=1)
        self._ask(2, picked, polling=500)
        self.link._step()
        self.assertEqual((self.link.view.settings, self.link.view.wish), (picked.with_(polling=500), 2))
        self.shown = self.link.view.settings
        fewer = self.shown.with_(stages=self.shown.stages[1:], active=0)
        self._ask(3, stages=fewer.stages, active=0)
        self._ask(4, fewer, polling=250)
        self.link._step()
        self.assertEqual(self.link.view.settings, fewer.with_(polling=250))

    def test_a_wish_made_for_another_profile_is_dropped(self):
        self._ask(1, profile=2)
        self._ask(2, self.shown.with_(profile=2), polling=500)
        self.link._step()
        self.assertEqual(self.device.writes, [(atk.PROFILE, b'\1')])
        self.assertEqual((self.link.view.wish, self.link.view.problem), (2, mouselink.PROFILE_CHANGED))
        self._ask(3, polling=500)                   # from a page still showing the first profile
        self.link._step()
        self.assertEqual(len(self.device.writes), 1)
        self.assertEqual((self.link.view.wish, self.link.view.problem), (3, mouselink.PROFILE_CHANGED))

    def test_the_stage_in_use_is_the_mouses_unless_the_wish_is_about_it(self):
        self.device.press(3)
        self.link._step()
        self._ask(1, debounce=4)                    # the page had not caught up with the DPI button
        self.link._step()
        self.assertEqual((self.device.memory[1], self.link.view.settings.active), (3, 3))
        self._ask(2, self.link.view.settings, active=0)
        self.link._step()
        self.assertEqual(self.device.memory[1], 0)

    def test_dropped_while_asleep_or_absent_but_answered(self):
        self.device.asleep = True
        self._ask(1, polling=500)
        self.link._step()
        self.assertEqual((self.link.view.status, self.link.view.wish), (mouselink.ASLEEP, 1))
        self._ask(2, profile=2)
        self.link._step()
        self.assertEqual((self.link.view.status, self.link.view.wish), (mouselink.ASLEEP, 2))
        count = len(self.views)
        self.link._step()
        self.link._look(False)
        self.assertEqual(len(self.views), count)
        self.device.asleep = False
        self.link._look(False)
        self.assertEqual((self.link.view.status, self.link.view.wish), (mouselink.READY, 2))
        self.assertEqual(self.device.writes, [])

    def test_after_a_refused_write_only_what_the_mouse_holds_is_shown(self):
        self.device.ignore = (atk.RATE,)
        for number, failure, status in ((1, None, mouselink.READY), (2, TimeoutError, mouselink.ASLEEP),
                                        (3, hid.HidError(31, 'io'), mouselink.ABSENT),
                                        (4, atk.Unsupported('other'), mouselink.READY)):
            with self.subTest(failure):
                self.link._look(False)
                self._ask(number, self.link.view.settings, polling=500)
                if failure:
                    with patch.object(self.link.mouse, 'apply', side_effect=lamzu.MouseError('refused')), \
                            patch.object(self.link.mouse, 'read', side_effect=failure):
                        self.link._step()
                else:
                    self.link._step()
                self.assertEqual((self.link.view.status, self.link.view.wish), (status, number))
                self.assertEqual(self.link.view.settings is None, failure is not None)
        self.assertEqual(self.link.view.problem, mouselink.UNSUPPORTED)

    def test_a_write_timed_out_is_read_again(self):
        self.device.asleep = True
        self._ask(1, polling=500)
        self.link._step()
        self.assertEqual((self.link.view.status, self.link.view.wish), (mouselink.ASLEEP, 1))
        self.device.asleep = False
        self.link._looked = -mouselink.LOOK_EVERY * 2
        self.link._step()
        self.assertEqual((self.link.view.status, self.link.view.settings.polling), (mouselink.READY, 1000))

    def test_unplugged_with_the_battery_due(self):
        with patch.object(mouselink, 'BATTERY_EVERY', 0.0):
            for unplug in ('device', 'battery'):
                with self.subTest(unplug):
                    self.device = AtkDevice()
                    link = mouselink.MouseLink(opener=lambda: atk.Mouse(self.device, atk.RECEIVER))
                    seen = []
                    link.changed.connect(seen.append)
                    failing = hid.HidError(31, 'io') if unplug == 'battery' else None
                    with patch.object(atk.Mouse, 'battery', side_effect=failing, return_value=None):
                        if failing:
                            link.mouse = atk.Mouse(self.device, atk.RECEIVER)
                            link.view = mouselink.View(mouselink.READY, settings=self.shown)
                        link.start()
                        try:
                            if not failing:
                                self.assertTrue(_wait_until(lambda: link.view.status == mouselink.READY))
                                self.device.closed = True
                            self.assertTrue(_wait_until(lambda: any(v.status == mouselink.ABSENT for v in seen)))
                            self.assertTrue(link._thread.is_alive())
                        finally:
                            link.stop()


class MousePageTest(unittest.TestCase):
    def setUp(self):
        app = _app()
        from keyglow.ui import theme
        if not getattr(app, '_keyglow_themed', False):
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.mouse import MousePage
        self.page = MousePage()
        self.wanted = []
        self.page.changed.connect(lambda wish: self.wanted.append(wish.settings))
        mouse = lamzu.fake_mouse()
        self.model = mouse.model
        self.settings = mouse.read()
        self.page.show_view(mouselink.View(mouselink.READY, 'LAMZU Maya X', True, self.settings, self.model,
                                           lamzu.Battery(22, False)))

    def test_turntable_models(self):
        from keyglow.ui.mousepreview import LIT, ROWS, MODELS
        from PySide6.QtGui import QImage, QVector2D
        page = self.page
        preview = page.preview
        self.assertFalse(preview.isHidden())
        preview._turn(QVector2D(56, 0))
        before = preview._frame
        page.show_view(page.view)
        self.assertEqual(preview._frame, before, 'a battery update must not reset the view')
        seen = set()
        for model in (*lamzu.MODELS.values(), *atk.MODELS.values(), op1.MODEL, None):
            name = model.name if model else op1rgb.NAME
            view = (mouselink.View(mouselink.READY, name, model.wireless, model=model, problem='Read error.')
                    if model else mouselink.View(mouselink.UNAVAILABLE, name))
            page.show_view(view)
            self.assertEqual(preview.model, MODELS[name])
            self.assertFalse(preview.isHidden())
            if name in seen:
                continue
            seen.add(name)
            for index in (f'{r}-{c}' for r, count in enumerate(ROWS) for c in range(count)):
                image = QImage(f':/keyglow/mice/{preview.model}-{index}.webp')
                self.assertFalse(image.isNull(), (name, index))
                self.assertTrue(image.hasAlphaChannel())
                self.assertGreaterEqual(image.width(), preview.width() * 1.75)
                if preview.model in LIT:
                    light = QImage(f':/keyglow/mice/{preview.model}-light-{index}.webp')
                    self.assertFalse(light.isNull(), (name, 'light', index))
                    self.assertEqual(light.width(), 320)
        self.assertEqual(seen, set(MODELS))
        self.assertEqual(preview._frame, (13, 25))
        self.assertFalse(page.capture_frame.isHidden())
        for view in (mouselink.View(mouselink.ASLEEP, atk.UNKNOWN.name, True, model=atk.UNKNOWN),
                     mouselink.View(mouselink.READY, 'Unknown receiver'),
                     mouselink.View(mouselink.ABSENT, op1.MODEL.name)):
            page.show_view(view)
            self.assertTrue(preview.isHidden())
            self.assertTrue(preview._image.isNull())
        self.assertEqual(self.wanted, [])

    def test_free_rotation(self):
        from PySide6.QtGui import QVector2D
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        preview = self.page.preview
        preview._turn(QVector2D(0, 50))
        self.assertEqual(preview._frame[0], 18)
        preview._turn(QVector2D(0, 180))
        self.assertEqual(preview._frame[0], 0)
        preview._turn(QVector2D(0, 130))
        self.assertEqual(preview._frame, (13, 25))
        preview._turn(QVector2D(-50, -80))
        self.assertNotEqual(preview._frame[0], 13)
        self.assertNotEqual(preview._frame[1], 25)
        QTest.keyClick(preview, Qt.Key_Home)
        QTest.keyClick(preview, Qt.Key_Up)
        self.assertLess(preview._frame[0], 13)
        QTest.keyClick(preview, Qt.Key_Down)
        self.assertEqual(preview._frame, (13, 25))
        self.assertEqual(self.wanted, [])

    def test_turns_between_the_drawn_views(self):
        from PySide6.QtGui import QVector2D
        preview = self.page.preview
        preview._turn(QVector2D(1, 0))
        frame, before = preview._frame, preview._between(preview._frame)
        preview._turn(QVector2D(1, 0))
        self.assertEqual(preview._frame, frame)
        self.assertNotEqual(preview._between(frame), before)
        for _ in range(80):                 # never far from the drawn view, whichever way it turns
            preview._turn(QVector2D(7, 5))
            self.assertAlmostEqual(preview._between(preview._frame).determinant(), 1, delta=.3)

    def live(self, solid, name='ATK VXE R1 S'):
        """A preview whose live drawing is ready, with a stand-in for the graphics card."""
        from keyglow.ui import mousepreview
        self.page.show()
        preview = self.page.preview
        done = Future()
        done.set_result(solid)
        with patch.object(mousepreview, '_starter') as starter, patch.object(mousepreview.Solid, 'has', return_value=True):
            starter.return_value.submit.return_value = done
            preview.show_model(name)
            preview._started()
        return preview

    def test_draws_the_mouse_live_only_while_it_shows(self):
        solid = Mock()
        solid.draw.side_effect = lambda right, up, eye, size, colour, level: QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        preview = self.live(solid)
        preview.grab()
        count = solid.draw.call_count
        preview.grab()
        self.assertEqual(solid.draw.call_count, count)      # nothing moved: nothing drawn
        preview._turn(QVector2D(3, 0))
        preview.grab()
        self.assertEqual(solid.draw.call_count, count + 1)
        self.assertEqual(preview._views, {})
        preview.hide()
        solid.close.assert_called_once()
        self.assertIsNone(preview._solid)

    def test_goes_back_to_the_pictures_when_the_graphics_card_gives_up(self):
        from keyglow.ui import mousepreview

        def draw(*_):       # a new error each time: a kept one keeps the painter open, and Qt then aborts
            raise OSError('device removed')

        solid = Mock()
        solid.draw.side_effect = draw
        preview = self.live(solid)
        preview._turn(QVector2D(60, 0))
        preview.grab()
        self.assertIsNone(preview._solid)
        solid.close.assert_called_once()
        eye = preview._eye
        self.assertGreater(QVector3D.dotProduct(mousepreview._basis(*preview._frame)[2], eye), .98)
        self.assertFalse(preview._image.isNull())

    def test_the_pictures_take_a_light_changed_while_live(self):
        solid = Mock()
        solid.draw.side_effect = lambda right, up, eye, size, colour, level: QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        preview = self.live(solid, op1rgb.NAME)
        self.page.show_light((255, 0, 0), 1.0, 'solid')
        preview.hide()
        left = preview._image.toImage()
        preview._compose()
        self.assertEqual(left, preview._image.toImage())

    def test_no_outline_when_focused(self):
        preview = self.page.preview
        with patch.object(preview, 'hasFocus', return_value=False, create=True):
            plain = preview.grab().toImage()
        with patch.object(preview, 'hasFocus', return_value=True, create=True):
            self.assertEqual(preview.grab().toImage(), plain)

    def test_a_light_at_no_brightness_does_not_move(self):
        self.page.show_view(mouselink.View(mouselink.UNAVAILABLE, op1rgb.NAME))
        preview = self.page.preview
        for effect in ('breathing', 'cycle'):
            self.page.show_light((255, 0, 0), 0., effect)
            preview._shade()
            self.assertFalse(preview._moved)

    def test_gives_back_a_live_mouse_nobody_waits_for(self):
        from keyglow.ui import mousepreview
        self.page.show()
        preview = self.page.preview
        started, solid = Future(), Mock()
        started.set_running_or_notify_cancel()
        with patch.object(mousepreview, '_starter') as starter, patch.object(mousepreview.Solid, 'has', return_value=True):
            starter.return_value.submit.return_value = started
            preview.show_model('ATK VXE R1 S')
            preview.show_model('')
        started.set_result(solid)
        solid.close.assert_called_once()
        self.assertIsNone(preview._solid)

    def test_does_not_wait_for_a_view_nobody_has_begun(self):
        from concurrent.futures import Future
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QVector2D
        from keyglow.ui import mousepreview
        preview = self.page.preview
        for model in ('LAMZU Maya X', 'Endgame Gear OP1 RGB'):
            preview.show_model(model)
            preview._last_pos = QPointF()       # held, so it asks for the views around
            with patch.object(mousepreview, '_decoder') as decoder:     # a worker that never gets to anything
                decoder.return_value.submit.side_effect = lambda *_: Future()
                for _ in range(40):
                    preview._turn(QVector2D(9, 4))
                    self.assertFalse(preview._base.isNull())
                    self.assertEqual(preview._lamp is not None, model == 'Endgame Gear OP1 RGB')
                self.assertLessEqual(len(preview._views), mousepreview.KEPT)
                self.assertLessEqual(sum(not view.done() for view in preview._views.values()), 4)
                preview._turn(QVector2D(90, 0))
                self.assertIsNone(preview._old)         # too far to fade from
                asked = list(preview._views.values())
                preview.show_model('')
                self.assertEqual(preview._views, {})
                self.assertTrue(all(view.done() for view in asked))

    def test_turntable_drag(self):
        from PySide6.QtCore import QPointF, QEvent, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtTest import QTest
        from keyglow.ui import mousepreview
        preview = self.page.preview

        def send(kind, x):
            down = kind != QEvent.MouseButtonRelease
            button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
            event = QMouseEvent(kind, QPointF(x, 50), QPointF(x, 50), button,
                                Qt.LeftButton if down else Qt.NoButton, Qt.NoModifier)
            QApplication.sendEvent(preview, event)

        def drag(held=0.):
            with patch.object(mousepreview, 'monotonic', side_effect=[0., .04, .05 + held]):
                send(QEvent.MouseButtonPress, 30)
                send(QEvent.MouseMove, 70)
                send(QEvent.MouseButtonRelease, 70)

        with patch.object(mousepreview.theme, 'motion_on', return_value=True):
            drag()
            initial = preview._eye
            self.assertNotEqual(preview._frame, (13, 25))
            self.assertTrue(preview._coast.isActive())
            with patch.object(mousepreview, 'monotonic', side_effect=[.10, 1.6]):
                preview._tick()
                self.assertNotEqual(preview._eye, initial)
                preview._tick()
            self.assertFalse(preview._coast.isActive())
            QTest.keyClick(preview, Qt.Key_Home)
            self.assertEqual(preview._frame, (13, 25))
            QTest.keyClick(preview, Qt.Key_Right)
            self.assertNotEqual(preview._frame, (13, 25))
            send(QEvent.MouseButtonDblClick, 40)
            self.assertEqual(preview._frame, (13, 25))
            drag(held=.2)
            self.assertFalse(preview._coast.isActive())
            drag()
            self.page.show_view(mouselink.View(mouselink.ABSENT))
            self.assertFalse(preview._coast.isActive())
        with patch.object(mousepreview.theme, 'motion_on', return_value=False):
            self.page.show_view(mouselink.View(mouselink.UNAVAILABLE, op1rgb.NAME))
            drag()
            self.assertNotEqual(preview._frame, (13, 25))
            self.assertFalse(preview._coast.isActive())
        self.assertEqual(self.wanted, [])

    def _lit_preview(self, lamp=True, level=128):
        """The OP1 RGB with small made-up pictures: the left half solid, the right half faint and
        clear; light in the upper half only."""
        from PySide6.QtGui import QColor, QImage, QPainter
        base = QImage(16, 16, QImage.Format_ARGB32)
        base.fill(QColor(40, 40, 40))
        for x in range(8, 16):
            for y in range(16):
                base.setPixelColor(x, y, QColor(40, 40, 40, 90 if x < 12 else 0))
        grey = QImage(8, 8, QImage.Format_RGB32)
        grey.fill(QColor(0, 0, 0))
        painter = QPainter(grey)
        painter.fillRect(0, 0, 8, 4, QColor(level, level, level))
        painter.end()
        preview = self.page.preview
        preview._load = lambda name: (grey if lamp else QImage()) if '-light-' in name else base
        self.page.show_view(mouselink.View(mouselink.UNAVAILABLE, op1rgb.NAME))
        return preview, base

    def _pixel(self, x=3, y=2):
        return self.page.preview._image.toImage().pixelColor(x, y).getRgb()[:3]

    def test_light_takes_the_colour(self):
        preview, base = self._lit_preview()
        r, g, b = self._pixel()                             # the default: cyan-white
        self.assertTrue(b > r + 25 and g > r + 25, (r, g, b))
        self.page.show_light((255, 0, 0))
        r, g, b = self._pixel()
        self.assertTrue(r > 140 and g < 70 and b < 70, (r, g, b))
        self.page.show_light((0, 0, 255), 0.5)
        r, g, b = self._pixel()
        self.assertTrue(60 < b < 140 and r < 60, (r, g, b))
        self.assertEqual(self._pixel(3, 12), (40, 40, 40), 'no light there')
        image = preview._image.toImage()
        for x in range(16):
            for y in range(16):
                self.assertEqual(image.pixelColor(x, y).alpha(), base.pixelColor(x, y).alpha(), (x, y))
        for off in ((None,), ((255, 0, 0), 1.0, 'off'), ((255, 0, 0), 0.0)):
            self.page.show_light(*off)
            self.assertEqual(self._pixel(), (40, 40, 40), off)

    def test_dark_light_stays_dark(self):
        self._lit_preview(level=255)
        for colour in ((0, 0, 0), (9, 8, 7)):
            self.page.show_light(colour)
            self.assertLess(max(self._pixel()), 60, colour)
        self.page.show_light((255, 255, 255))
        self.assertEqual(self._pixel(), (255, 255, 255))

    def test_light_rests_when_animations_go_off(self):
        from keyglow.ui import mousepreview
        preview, _ = self._lit_preview()
        self.page.show_light((255, 0, 0))
        still = self._pixel()
        self.page.show()
        QCoreApplication.processEvents()
        with patch.object(mousepreview.theme, 'motion_on', return_value=True), \
                patch.object(mousepreview, 'monotonic', return_value=10.):
            self.page.show_light((255, 0, 0), 1.0, 'breathing')
            with patch.object(mousepreview, 'monotonic', return_value=12.):
                preview._compose_again()
            self.assertNotEqual(self._pixel(), still)
        with patch.object(mousepreview.theme, 'motion_on', return_value=False):
            preview._clock.sync()
            self.assertTrue(_wait_until(lambda: self._pixel() == still))
        self.page.hide()

    def test_light_without_its_picture(self):
        preview, _ = self._lit_preview(lamp=False)
        self.page.show_light((255, 0, 0), 1.0, 'breathing')
        self.assertEqual(self._pixel(), (40, 40, 40))
        self.assertFalse(preview._clock.timer.isActive())
        self.assertFalse(preview.isHidden())

    def test_light_moves_only_while_seen(self):
        from keyglow.ui import mousepreview
        preview, _ = self._lit_preview()
        with patch.object(mousepreview.theme, 'motion_on', return_value=True):
            self.page.show()
            QCoreApplication.processEvents()
            for effect in ('breathing', 'cycle'):
                with patch.object(mousepreview, 'monotonic', return_value=10.):
                    self.page.show_light((255, 0, 0), 1.0, effect)
                    preview._compose_again()
                    first = self._pixel()
                self.assertTrue(preview._clock.timer.isActive(), effect)
                with patch.object(mousepreview, 'monotonic', return_value=12.):
                    preview._compose_again()
                self.assertNotEqual(self._pixel(), first, effect)
            self.page.hide()
            self.assertFalse(preview._clock.timer.isActive())
            self.page.show()
            self.assertTrue(preview._clock.timer.isActive())
            self.page.show_light((255, 0, 0))
            self.assertFalse(preview._clock.timer.isActive())
        with patch.object(mousepreview.theme, 'motion_on', return_value=False):
            self.page.show_light((255, 0, 0), 1.0, 'cycle')
            self.assertFalse(preview._clock.timer.isActive())
            r, g, b = self._pixel()
            self.assertTrue(r > 140 and g < 70, 'still, in the set colour')
        self.page.hide()

    def test_captured_profile_lights_the_picture(self):
        self._lit_preview()
        default = self._pixel()
        data = otcapture.Snapshot('1.2.3', 1, ('First', 'Second'), (
            otcapture.Light(None, 1.0, 'off'), otcapture.Light((255, 0, 0), 1.0, 'solid')))
        with patch('keyglow.ui.mouse.QFileDialog.getOpenFileName', return_value=('test.json', '')), \
                patch.object(otcapture, 'read_capture', side_effect=[data, ValueError()]):
            self.page._open_capture()
            r, g, b = self._pixel()
            self.assertTrue(r > 140 and g < 70, (r, g, b))
            self.page.profiles.setCurrentIndex(0)
            self.assertEqual(self._pixel(), (40, 40, 40))
            self.page._open_capture()
            self.assertEqual(self._pixel(), default)
        self.assertEqual(self.wanted, [])

    def test_capture_preview(self):
        page = self.page
        page.show_view(mouselink.View(mouselink.UNAVAILABLE, op1rgb.NAME))
        self.assertFalse(page.capture_frame.isHidden())
        data = otcapture.Snapshot('1.2.3', 1, ('First', 'Second'))
        with patch('keyglow.ui.mouse.QFileDialog.getOpenFileName', return_value=('test.json', '')), \
                patch.object(otcapture, 'read_capture', side_effect=[data, ValueError()]):
            page._open_capture()
            self.assertEqual(page.capture_values.text(), 'Second')
            page.profiles.setCurrentIndex(0)
            self.assertEqual(page.capture_values.text(), 'First')
            page._open_capture()
            self.assertEqual(page.capture_values.text(), '')
            self.assertIn('could not read', page.capture_info.text())
        page.show_view(mouselink.View(mouselink.ABSENT))
        self.assertTrue(page.capture_frame.isHidden())
        self.assertEqual(self.wanted, [])

    def test_op1_rgb_read_only(self):
        page = self.page
        link = mouselink.MouseLink()
        link.changed.connect(page.show_view)
        page.changed.connect(link.want)
        with patch.object(hid, 'interfaces', side_effect=lambda v, p: [
                row for row in Op1RgbTest.ports if (v, p) == (row.vid, row.pid)]), \
                patch.object(hid, 'Device') as opened, patch.object(link, '_write') as write:
            link._look(True)
            self.assertEqual(page.name.text(), op1rgb.NAME)
            self.assertIn('Live settings are unavailable.', page.where.text())
            self.assertIsNone(page.settings())
            for frame in (page.dpi_frame, page.sensor_frame):
                self.assertFalse(frame.isEnabled())
                self.assertTrue(frame.isHidden())
            page._changed()
            page._add_stage()
            self.assertIsNone(link._wanted)
            self.assertEqual(self.wanted, [])
            opened.assert_not_called()
            write.assert_not_called()
        page.show_view(mouselink.View(mouselink.READY, self.model.name, True, self.settings, self.model))
        self.assertTrue(page.dpi_frame.isEnabled() and page.sensor_frame.isEnabled())
        self.assertEqual(self.wanted, [])

    def test_wired_op1(self):
        settings = op1.decode(Op1Device().data)
        page = self.page
        page.show_view(mouselink.View(mouselink.READY, op1.MODEL.name, False, settings, op1.MODEL))
        self.assertEqual(self.wanted, [])
        self.assertEqual(page.settings(), settings)
        self.assertTrue(page.sleep.isHidden() and page.debounce.isHidden())
        self.assertTrue(all(row[2].isHidden() for row in page.rows))
        self.assertFalse(page.add.isEnabled())
        page._remove_stage(3)
        self.assertTrue(page.add.isEnabled())
        page._add_stage()
        page.polling.setCurrentIndex(page.polling.findData(8000))
        self.assertEqual(self.wanted[-1], settings.with_(polling=8000))
        page.show_view(mouselink.View(mouselink.READY, self.model.name, True, self.settings, self.model))
        self.assertFalse(page.sleep.isHidden() or page.rows[0][2].isHidden())

    def test_atk(self):
        mouse = atk.Mouse(AtkDevice(), atk.RECEIVER)
        settings, page = mouse.read(), self.page
        page.show_view(mouselink.View(mouselink.READY, mouse.model.name, True, settings, mouse.model, mouse.battery()))
        self.assertEqual(page.name.text(), 'ATK VXE R1 S')
        self.assertEqual(page.where.text(), 'Wireless · Profile 1 · Battery 70%')
        self.assertEqual(page.settings(), settings)
        self.assertFalse(any(row[2].isHidden() for row in page.rows), 'the stages have colours')
        self.assertFalse(page.switches['hyper'][0].isHidden())
        self.assertFalse(page.sleep.isHidden() or page.debounce.isHidden())
        self.assertEqual((page.rows[0][1].minimum(), page.rows[0][1].maximum()), (200, 15000))
        self.assertEqual(self.wanted, [], 'showing is not changing')

    def test_shows_the_mouse(self):
        page = self.page
        self.assertEqual(page.name.text(), 'LAMZU Maya X')
        self.assertEqual(page.where.text(), 'Wireless · Profile 2 · Battery 22%')
        self.assertEqual([row[1].value() for row in page.rows], [800, 1600])
        self.assertTrue(page.rows[1][0].isChecked())
        self.assertEqual(page.polling.currentText(), '1000 Hz')
        self.assertEqual([page.polling.itemText(i) for i in range(page.polling.count())],
                         ['1000 Hz', '2000 Hz', '4000 Hz', '8000 Hz'])
        self.assertEqual(page.lod.currentText(), '2 mm')
        self.assertEqual(page.sleep.currentText(), '30 s')
        self.assertEqual(self.wanted, [], 'showing is not changing')

    def test_changes_are_wanted(self):
        page = self.page
        page.polling.setCurrentIndex(page.polling.findData(4000))
        self.assertEqual(self.wanted[-1].polling, 4000)
        page.rows[0][1].setValue(400)
        page.rows[0][1].editingFinished.emit()
        self.assertEqual([s.dpi for s in self.wanted[-1].stages], [400, 1600])
        page.rows[0][0].click()
        self.assertEqual(self.wanted[-1].active, 0)
        page.switches['ripple'][1].setChecked(True)
        self.assertTrue(self.wanted[-1].switches['ripple'])

    def test_a_colour_is_written_only_once_accepted(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QDialog
        from keyglow.ui import window
        original = window.QColorDialog.exec
        self.addCleanup(setattr, window.QColorDialog, 'exec', original)

        def dragged(then):
            def run(dialog):
                for red in (10, 20, 30):
                    dialog.setCurrentColor(QColor(red, 0, 0))
                dialog.done(then)
                return then
            return run
        button = self.page.rows[0][2]
        window.QColorDialog.exec = dragged(QDialog.Rejected)
        button.click()
        self.assertEqual(self.wanted, [])
        self.assertEqual(button.text(), '#D00067')
        window.QColorDialog.exec = dragged(QDialog.Accepted)
        button.click()
        self.assertEqual([s.stages[0].color for s in self.wanted], [(30, 0, 0)])

    def test_stages_added_and_removed(self):
        page = self.page
        page.add.click()
        self.assertEqual([s.dpi for s in self.wanted[-1].stages], [800, 1600, 3200])
        self.assertEqual(len(page.rows), 3)
        page.rows[0][3].click()
        self.assertEqual([s.dpi for s in self.wanted[-1].stages], [1600, 3200])
        self.assertEqual(self.wanted[-1].active, 0, 'the stage in use stays in use')

    def test_absent_and_asleep(self):
        page = self.page
        page.show_view(mouselink.View(mouselink.ABSENT))
        self.assertIn('No supported mouse detected', page.where.text())
        self.assertFalse(page.dpi_frame.isVisibleTo(page))
        page.show_view(mouselink.View(mouselink.ASLEEP, 'LAMZU Maya X', True, model=self.model))
        self.assertIn('not responding', page.where.text())
        self.assertFalse(page.sensor_frame.isVisibleTo(page))

    def test_words(self):
        # Professional wording: no contractions, no app narrating itself.
        from keyglow.ui import mouse
        words = ' '.join([mouse.SUPPORTED] + [about for _, _, about in mouse.SWITCHES])
        for bad in ("n't", "'s ", 'Keyglow '):
            self.assertNotIn(bad, words)

    def test_in_the_window(self):
        from keyglow import device, link as linkmod
        from keyglow.ui.window import Window
        fake = device.FakeAlt()
        link = linkmod.Link(look=lambda: (device.ABSENT, None), opener=lambda _: None)
        mouse_link = mouselink.MouseLink(opener=lamzu.fake_mouse)
        window = Window(link, None, mouse_link)
        try:
            self.assertIn(window.MOUSE_PAGE, window._nav_pages)
            self.assertEqual(window._nav_pages.index(window.MOUSE_PAGE), 1, 'after the keyboard')
            mouse_link.start()
            self.assertTrue(_wait_until(lambda: window.mouse.view.settings is not None))
            window.show_device(window.MOUSE_PAGE)
            self.assertFalse(window.grab().isNull())
        finally:
            mouse_link.stop()
            window.close()
            window.deleteLater()
        del fake


if __name__ == '__main__':
    unittest.main(verbosity=2)
