"""The PC's lights: following the keyboard's themes or set on their own, what the motherboard's
Polychrome controller and Keyglow Lights are sent, the thread that keeps them in step, the PC tab,
and the service itself (built, run as the user with --console and its stand-in sticks).

Run: <KeyglowBuild venv>\\Scripts\\python.exe tests\\test_pc.py"""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-pc-test-')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from keyglow import __version__, aura, device, pc, pcapply, pclink, polychrome as poly, presets, ram, state as st  # noqa: E402
from keyglow import link as linkmod  # noqa: E402
from keyglow import fusion, hid  # noqa: E402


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


def _theme(name: str) -> st.State:
    return next(t for t in presets.THEMES if t.name == name).apply(st.State())


class FollowTest(unittest.TestCase):
    """A keyboard theme, in the nearest effect each part has."""

    def test_solid_theme(self):
        state = _theme('Blossom')
        memory, board = pc.follow('ram', state), pc.follow('board', state)
        self.assertEqual((memory.effect, memory.a), (pc.RAM_SOLID, pc.PINK))
        self.assertEqual((board.effect, board.a), (pc.BOARD_SOLID, pc.PINK))

    def test_rainbow_and_cycle(self):
        self.assertEqual(pc.follow('ram', _theme('Rainbow')).effect, pc.RAM_RAINBOW_WAVE)
        self.assertEqual(pc.follow('board', _theme('Rainbow')).effect, pc.BOARD_RAINBOW)
        self.assertEqual(pc.follow('ram', _theme('Colour cycle')).effect, pc.RAM_CYCLE)
        self.assertEqual(pc.follow('board', _theme('Colour cycle')).effect, pc.BOARD_CYCLE)

    def test_gradient_runs_along_the_sticks(self):
        state = _theme('Ocean')
        memory = pc.follow('ram', state)
        self.assertEqual((memory.effect, memory.a, memory.b), (pc.RAM_GRADIENT, state.keys.a, state.keys.b))
        request = pc.ram_request(memory)
        self.assertEqual(request.mode, ram.STATIC)
        self.assertEqual((request.leds[0], request.leds[-1]), (state.keys.a, state.keys.b))

    def test_every_theme_maps(self):
        for theme in presets.THEMES:
            state = theme.apply(st.State())
            for part in ('ram', 'board'):
                lighting = pc.follow(part, state)
                self.assertIn(lighting.effect, pc.EFFECTS[part], (theme.name, part))
                pc.ram_request(lighting) if part == 'ram' else pc.board_effect(lighting)

    def test_dark_and_off(self):
        state = _theme('Blossom')
        state.dark = 1
        self.assertFalse(pc.follow('ram', state).on)
        state.dark, state.on = 0, 0
        self.assertFalse(pc.follow('board', state).on)
        self.assertEqual(pc.ram_request(pc.follow('ram', state)).leds, ((0, 0, 0),) * ram.LEDS)
        self.assertEqual(pc.board_effect(pc.follow('board', state))[0], poly.OFF)

    def test_base_light_while_keys_are_off(self):
        state = _theme('Ocean')
        state.on = st.ON_EDGE
        self.assertEqual(pc.follow('ram', state).effect, pc.RAM_VISOR)
        self.assertEqual(pc.follow('board', state).effect, pc.BOARD_SCAN)

    def test_per_key_takes_the_commonest_colour(self):
        state = st.State(keys=st.Zone(mode=st.KEY_CUSTOM))
        state.perkey = [(1, 2, 3)] * 60 + [(9, 9, 9)] * (st.KEYS - 60)
        self.assertEqual(pc.follow('ram', state).a, (1, 2, 3))

    def test_brightness_follows(self):
        state = _theme('Blossom')
        state.master = 128
        self.assertEqual(pc.follow('ram', state).bright, 128)
        self.assertEqual(pc.ram_request(pc.follow('ram', state)).brightness, 128)
        self.assertEqual(pc.board_effect(pc.follow('board', state))[1], tuple(c * 128 // 255 for c in pc.PINK))

    def test_own_lighting_wins_when_not_synced(self):
        own = pc.Part(sync=False, effect=pc.RAM_MARQUEE, a=(1, 2, 3))
        self.assertEqual(pc.resolved('ram', own, _theme('Rainbow')), own)
        self.assertEqual(pc.resolved('ram', pc.Part(sync=True), _theme('Rainbow')).effect, pc.RAM_RAINBOW_WAVE)

    def test_speeds(self):
        self.assertEqual([pc.ram_request(pc.Part(effect=pc.RAM_CYCLE, speed=s)).speed for s in (0, 100, 255)],
                         [0, 1, 2])
        self.assertEqual(pc.board_effect(pc.Part(effect=pc.BOARD_CYCLE, speed=0))[2], 255)      # slowest

    def test_kept(self):
        parts = {'ram': pc.Part(sync=False, effect=pc.RAM_RAIN, a=(1, 2, 3)), 'board': pc.Part()}
        pc.save(parts)
        self.assertEqual(pc.load(), parts)

    def test_a_write_that_stops_half_way_keeps_the_old_file(self):
        parts = {'ram': pc.Part(effect=pc.RAM_RAIN), 'board': pc.Part()}
        pc.save(parts)
        pc.save_kept(['old'])
        replace = os.replace

        def stopped(*_):
            raise OSError('power cut')
        os.replace = stopped
        try:
            pc.save({'ram': pc.Part(), 'board': pc.Part()})
            pc.save_kept(['new'])
        finally:
            os.replace = replace
        self.assertEqual((pc.load(), pc.load_kept()), (parts, ['old']))


class BoardTest(unittest.TestCase):
    """The Polychrome protocol, against a stand-in shaped like this PC's board."""

    def setUp(self):
        self.fake = poly.FakeBoard()
        self.board = poly.Board(self.fake)

    def test_zones(self):
        self.assertEqual([z.number for z in self.board.zones], [0, 2, 3, 6, 7])
        self.assertEqual(self.board.zones[1].leds, 80)

    def test_colours_go_in_each_zones_order(self):
        self.fake.swapped = 0x04          # only addressable header 1 takes red first
        board = poly.Board(self.fake)
        board.set(poly.STATIC, (10, 20, 30), 200)
        self.assertEqual(self.fake.live[2], (poly.STATIC, (10, 20, 30), 200))
        self.assertEqual(self.fake.live[0], (poly.STATIC, (20, 10, 30), 200))
        for zone in board.zones:
            self.assertEqual(board.read(zone), (poly.STATIC, (10, 20, 30), 200))

    def test_lost_write_is_sent_again(self):
        """On this PC's board a write right after opening was once lost: each zone is read back."""
        original, dropped = self.fake.transact, []

        def lossy(packet, about=None):
            if packet[0] == poly.SET_ZONE and not dropped:
                dropped.append(packet)
                return bytes(64)
            return original(packet, about)
        self.fake.transact = lossy
        self.board.set(poly.STATIC, (1, 2, 3), 9)
        self.assertTrue(dropped)
        self.assertTrue(all(self.board.read(z) == (poly.STATIC, (1, 2, 3), 9) for z in self.board.zones))

    def test_late_answer_passed_over(self):
        """A read's answer names its zone: one left over from before is not taken for it."""
        original, late = self.fake.transact, [bytes([0x13, 0, 0, 0x01]).ljust(64, b'\0')]

        class Link:
            def transact(self, packet, about=None):
                answer = late.pop() if late else original(packet, about)
                while about is not None and answer[3] != about:
                    answer = original(packet, about)
                return answer
        board = poly.Board(Link())
        self.assertEqual([z.number for z in board.zones], [0, 2, 3, 6, 7])

    def test_commit_keeps_it(self):
        self.board.set(poly.RAINBOW, (0, 0, 0), 100)
        self.assertEqual(self.fake.saved[0][0], poly.OFF)
        self.board.commit()
        self.assertEqual(self.fake.saved[0][0], poly.RAINBOW)


class AuraTest(unittest.TestCase):
    """The ASUS Aura protocol, against a stand-in made from OpenRGB's description (not a real board)."""

    def test_zones_and_switch_to_gen1(self):
        fake = aura.FakeAura()
        board = aura.Board(fake)
        self.assertTrue(fake.gen1)
        self.assertEqual([(z.name, z.channel, z.first, z.leds) for z in board.zones],
                         [('Onboard and RGB headers', 0, 0, 5), ('ARGB header 1', 1, 5, 1),
                          ('ARGB header 2', 2, 6, 1), ('ARGB header 3', 3, 7, 1)])
        self.assertEqual(board.zones[0].brand, 'ASUS Aura')
        self.assertEqual(board.version, 'AULA3-AR32-0107')

    def test_aura_individual_header_survives_sign_in(self):
        fake = aura.FakeAura()
        board = aura.Board(fake)
        key = pc.zone_key(board.zones[2])
        part = pc.Part(zones={key: pc.Part(on=False)})
        with patch.object(pcapply, 'wanted', return_value=part):
            self.assertEqual(pcapply.run(find=lambda: board, sleep=lambda _: None), 0)
        self.assertEqual(fake.effects[board.zones[2].channel][0], aura.OFF)
        self.assertEqual(fake.effects[board.zones[1].channel][0], aura.STATIC)

    def test_effect_and_colour_reach_every_zone(self):
        fake = aura.FakeAura()
        board = aura.Board(fake)
        board.set(poly.STATIC, (10, 20, 30), 200)
        for zone in board.zones:
            effect, slots = fake.effects[zone.channel]
            self.assertEqual(effect, aura.STATIC)
            self.assertEqual(slots, {zone.first + i: (10, 20, 30) for i in range(zone.leds)})
        board.set(poly.RAINBOW, (0, 0, 0), 0)
        self.assertEqual(fake.effects[0][0], aura.RAINBOW)
        board.set(poly.OFF, (0, 0, 0), 0)
        self.assertTrue(all(e[0] == aura.OFF for e in fake.effects.values()))

    def test_every_effect_pc_offers_maps(self):
        for number, (_, effect, _) in pc.BOARD_EFFECTS.items():
            self.assertIn(effect, aura.FROM_POLYCHROME, number)

    def test_commit_keeps_it_and_sets_shutdown_lights(self):
        fake = aura.FakeAura()
        board = aura.Board(fake)
        board.set(poly.STATIC, (1, 2, 3), 0)
        self.assertEqual(fake.saved, {})
        board.commit()
        self.assertEqual(fake.commits, 1)
        self.assertEqual(fake.saved[1][0], aura.STATIC)
        self.assertEqual(list(fake.shutdown), [0])                 # only the board's own lights

    def test_channels_not_reported_fall_back(self):
        board = aura.Board(aura.FakeAura(version='AULA3-AR32-0107', report_channels=False))
        self.assertEqual([z.channel for z in board.zones], [3, 0, 1, 2])
        board = aura.Board(aura.FakeAura(version='AULA3-0101', report_channels=False))
        self.assertEqual([z.channel for z in board.zones], [0, 1, 2, 3])

    def test_unreadable_config_means_no_board(self):
        fake = aura.FakeAura()
        fake.ask = lambda packet, command=None: None
        with self.assertRaises(OSError):
            aura.Board(fake)

    def test_none_found_is_fine(self):
        from keyglow import hid
        original = hid.interfaces
        hid.interfaces = lambda vid, pid: []
        try:
            self.assertIsNone(aura.find())
        finally:
            hid.interfaces = original


class FusionTest(unittest.TestCase):
    interface = hid.Interface('rgb', 0x048D, 0x5702, 0xFF89, 0xCC, 0, 0, 64)

    def test_model_gate(self):
        self.assertTrue(fusion.supports('Gigabyte Technology Co., Ltd.', 'B650M GAMING PLUS WIFI'))
        self.assertTrue(fusion.supports('GIGABYTE', ' b650m  gaming Plus WiFi '))
        self.assertFalse(fusion.supports('MSI', fusion.MODEL))
        for other in ('B650M GAMING PLUS WIFI6E', 'B650 GAMING PLUS WIFI', 'B650M GAMING WIFI', ''):
            self.assertFalse(fusion.supports('Gigabyte', other))
        with patch.object(fusion, 'supported_board', return_value=False), patch.object(hid, 'interfaces') as scan:
            self.assertIsNone(fusion.find())
            scan.assert_not_called()

    def test_only_one_matching_collection_and_no_discovery_writes(self):
        rgb = self.interface
        other = pc.replace(rgb, usage=0x10)
        with patch.object(fusion, 'supported_board', return_value=True), \
                patch.object(hid, 'interfaces') as scan, patch.object(hid, 'Device') as opened:
            for found in ([], [other], [pc.replace(rgb, usage_page=0)], [pc.replace(rgb, report_feature=63)],
                          [rgb, rgb]):
                scan.return_value = found
                self.assertIsNone(fusion.find())
            opened.assert_not_called()
            scan.return_value = [other, rgb]
            board = pclink.find_board()
            self.assertIsInstance(board, fusion.Board)
            scan.assert_called_with(0x048D, 0x5702)
            opened.assert_called_once_with(rgb, numbered=True)
            self.assertFalse(opened.return_value.mock_calls)
            board.close()
            opened.return_value.close.assert_called_once()

    def test_windows_report_id_and_single_header(self):
        port = object.__new__(hid.Device)
        port.interface, port._handle, port.numbered = self.interface, 1, True
        sent = []
        with patch.object(hid._hid, 'HidD_SetFeature',
                          side_effect=lambda _, buf, size: sent.append(buf.raw[:size]) or True):
            fusion.Board(port).apply(pc.Part(a=(0x12, 0x34, 0x56), bright=190))
            port.numbered = False
            port.set_feature(b'\x12\x34')
        self.assertEqual(sent, [
            bytes.fromhex('cc 21 02 00 00 00 00 00 00 00 00 01 be 00 56 34 12').ljust(64, b'\0'),
            bytes.fromhex('cc 28 02').ljust(64, b'\0'),
            bytes.fromhex('00 12 34').ljust(64, b'\0')])

    def test_off_and_zero_brightness(self):
        for part in (pc.Part(on=False), pc.Part(effect=pc.BOARD_CYCLE, bright=0)):
            self.assertEqual(fusion.report(part)[11:], b'\x01' + bytes(52))

    def test_native_timing(self):
        for effect, mode, offset in ((pc.BOARD_BREATHING, 2, 22), (pc.BOARD_FLASH, 3, 26),
                                     (pc.BOARD_CYCLE, 4, 22)):
            slow, fast = (fusion.report(pc.Part(effect=effect, speed=s)) for s in (0, 255))
            self.assertEqual((slow[11], fast[11]), (mode, mode))
            self.assertGreater(int.from_bytes(slow[offset:offset+2], 'little'),
                               int.from_bytes(fast[offset:offset+2], 'little'))
            self.assertEqual(slow[12], 100 if mode == 2 else 255)

    def test_rgb_sync(self):
        for effect, mode in ((pc.SYNC_SOLID, 1), (pc.SYNC_GRADIENT, 1), (pc.SYNC_BREATHING, 2),
                             (pc.SYNC_RAINBOW, 4), (pc.SYNC_CYCLE, 4)):
            state = pc.sync_lighting(st.State(), effect, (1, 2, 3), (4, 5, 6), 45, 180)
            data = fusion.report(pc.follow('board', state))
            self.assertEqual(data[11], mode)
            self.assertEqual(data[14:17], bytes(3) if mode == 4 else b'\x03\x02\x01')
            if mode == 4:
                self.assertEqual((data[12], data[30]), (180, 7))

    def test_failed_stage_never_applies(self):
        port = Mock()
        port.set_feature.side_effect = OSError
        with self.assertRaises(OSError):
            fusion.Board(port).apply(pc.Part())
        self.assertEqual(port.set_feature.call_count, 1)


class PcApplyTest(unittest.TestCase):
    """The sign-in run: an ASUS board's lighting set again as Windows starts."""

    def setUp(self):
        pc._file().unlink(missing_ok=True)
        self.fake = aura.FakeAura()
        self.board = aura.Board(self.fake)
        self.fake.writes.clear()

    def test_nothing_chosen_nothing_set(self):
        self.assertEqual(pcapply.run(find=lambda: self.board, sleep=lambda s: None), 0)
        self.assertEqual(self.fake.writes, [])

    def test_defaults_nobody_chose_are_not_set(self):
        pc.save({'ram': pc.Part(), 'board': pc.Part()}, unset={'ram', 'board'})
        self.assertEqual(pcapply.run(find=lambda: self.board, sleep=lambda s: None), 0)
        self.assertEqual(self.fake.writes, [])

    def test_saved_lighting_is_set_again(self):
        pc.save({'ram': pc.Part(), 'board': pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0))})
        naps = []
        self.assertEqual(pcapply.run(find=lambda: self.board, sleep=naps.append), 0)
        self.assertEqual(self.fake.effects[0], (aura.STATIC, {i: (255, 0, 0) for i in range(5)}))
        self.assertEqual(self.fake.effects[1], (aura.STATIC, {5: (255, 0, 0)}))
        self.assertEqual(sum(naps), pcapply.AGAIN[-1])          # and again later, for ASUS's own services
        self.assertTrue(self.fake.closed)

    def test_lighting_off_is_set_too(self):
        pc.save({'ram': pc.Part(), 'board': pc.Part(on=False)})
        pcapply.run(find=lambda: self.board, sleep=lambda s: None)
        self.assertEqual(self.fake.effects[0][0], aura.OFF)

    def test_fusion_restores_once_and_closes(self):
        port = Mock()
        with patch.object(fusion, 'find', return_value=fusion.Board(port)) as find:
            self.assertEqual(pcapply.run(), 0)
            find.assert_not_called()
            pc.save({'board': pc.Part(a=(120, 80, 10)), 'ram': pc.Part()}, sign_in=True)
            self.assertEqual(pcapply.run(sleep=self.fail), 0)
        self.assertEqual(port.set_feature.call_count, 2)
        self.assertEqual(port.set_feature.call_args_list[0].args[0][14:17], bytes([10, 80, 120]))
        port.close.assert_called_once()

    def test_waits_for_the_board_and_gives_up(self):
        pc.save({'ram': pc.Part(), 'board': pc.Part()})
        tries = []

        def late():
            tries.append(1)
            return self.board if len(tries) > 2 else None
        self.assertEqual(pcapply.run(find=late, sleep=lambda s: None), 0)
        self.assertEqual(len(tries), 3)
        now = [0.0]

        def clock():
            now[0] += 10
            return now[0]
        self.assertEqual(pcapply.run(find=lambda: None, sleep=lambda s: None, clock=clock), 1)


class PcLinkTest(unittest.TestCase):
    def setUp(self):
        _app()
        pc._kept_file().unlink(missing_ok=True)
        self.fake = poly.FakeBoard()
        self.lights = ram.FakeLights()
        pclink.COMMIT_AFTER, self._commit = 0.1, pclink.COMMIT_AFTER
        self.link = pclink.PcLink(find_board=lambda: poly.Board(self.fake), lights=self.lights, icue=lambda: False)
        self.zones, self.answers = [], []
        self.link.board.connect(self.zones.append)
        self.link.memory.connect(self.answers.append)
        self.link.start()

    def tearDown(self):
        self.link.stop()
        pclink.COMMIT_AFTER = self._commit

    def test_found_and_set(self):
        self.assertTrue(_wait_until(lambda: self.zones and self.answers))
        self.assertEqual(len(self.zones[-1]), 5)
        self.assertEqual(self.answers[-1].status, ram.READY)
        self.link.want('board', pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0)))
        self.link.want('ram', pc.Part(effect=pc.RAM_RAIN, a=(0, 255, 0), b=(0, 0, 255)))
        self.assertTrue(_wait_until(lambda: self.fake.commits and self.lights.asked))
        self.assertEqual(self.fake.saved[0], (poly.STATIC, (255, 0, 0), 255 - 96))       # this board: red first
        self.assertEqual(self.lights.asked[-1].mode, ram.RAIN)

    def test_fusion_no_repeated_writes_or_flash(self):
        self.link.stop()
        port = Mock()
        self.link = pclink.PcLink(find_board=lambda: fusion.Board(port), lights=self.lights, icue=lambda: False)
        self.link.start()
        self.link.want('board', pc.Part())
        self.assertTrue(_wait_until(lambda: port.set_feature.call_count == 2))
        self.link.want('board', pc.Part())
        _wait_until(lambda: False, 0.25)
        self.link.stop()
        self.assertEqual(port.set_feature.call_count, 2)
        self.assertFalse(pc._kept_file().exists())
        port.close.assert_called_once()

    def test_aura_board_found_and_set(self):
        self.link.stop()
        self.fake = aura.FakeAura()
        self.link = pclink.PcLink(find_board=lambda: aura.Board(self.fake), lights=self.lights, icue=lambda: False)
        self.zones = []
        self.link.board.connect(self.zones.append)
        self.link.start()
        self.assertTrue(_wait_until(lambda: self.zones))
        self.assertEqual(len(self.zones[-1]), 4)
        self.link.want('board', pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0)))
        self.assertTrue(_wait_until(lambda: self.fake.commits))
        self.assertEqual(self.fake.saved[1], (aura.STATIC, {5: (255, 0, 0)}))

    def _reopen(self, find, wish):
        """Keyglow closed and opened again, wanting wish of the board; returns once it has had it."""
        self.link.stop()
        boards = []

        def found():
            boards.append(find())
            return boards[0]
        self.link = pclink.PcLink(find_board=found, lights=self.lights, icue=lambda: False)
        self.link.want('board', wish)
        self.link.start()
        self.assertTrue(_wait_until(lambda: boards))
        _wait_until(lambda: False, 0.6)
        return boards[0]

    def test_opening_again_leaves_a_board_that_shows_it(self):
        wish = pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0))
        self.link.want('board', wish)
        self.assertTrue(_wait_until(lambda: self.fake.commits == 1))
        written = []
        original = self.fake.transact

        def watched(packet, about=None):
            written.extend(packet[:1] if packet[0] in (poly.SET_ZONE, poly.COMMIT) else b'')
            return original(packet, about)
        self.fake.transact = watched
        self._reopen(lambda: poly.Board(self.fake), wish)
        self.assertEqual((written, self.fake.commits), ([], 1))

    def test_board_changed_by_another_program_is_set_and_kept_again(self):
        wish = pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0))
        self.link.want('board', wish)
        self.assertTrue(_wait_until(lambda: self.fake.commits == 1))
        self.link.stop()
        other = poly.Board(self.fake)
        other.set(poly.RAINBOW, (0, 0, 0), 1)
        other.commit()
        self._reopen(lambda: poly.Board(self.fake), wish)
        self.assertEqual(self.fake.commits, 3)
        self.assertEqual(self.fake.saved[0], (poly.STATIC, (255, 0, 0), 255 - 96))

    def test_aura_board_is_set_each_time_but_kept_only_on_change(self):
        wish = pc.Part(effect=pc.BOARD_SOLID, a=(255, 0, 0))
        self.fake = fake = aura.FakeAura()
        self._reopen(lambda: aura.Board(fake), wish)
        self.assertTrue(_wait_until(lambda: fake.commits == 1))
        fake.effects.clear()                                    # the PC restarted: its rainbow again
        self._reopen(lambda: aura.Board(fake), wish)
        self.assertEqual((fake.effects[1], fake.commits), ((aura.STATIC, {5: (255, 0, 0)}), 1))
        self.link.want('board', pc.replace(wish, a=(0, 255, 0)))
        self.assertTrue(_wait_until(lambda: fake.commits == 2))
        self._reopen(lambda: aura.Board(aura.FakeAura(addressable=2)), wish)      # another board
        self.assertTrue(_wait_until(lambda: self.link.device.link.commits == 1))

    def test_same_wish_goes_once(self):
        self.assertTrue(_wait_until(lambda: self.answers))
        for _ in range(3):
            self.link.want('ram', pc.Part(effect=pc.RAM_SOLID))
            _wait_until(lambda: False, 0.3)
        self.assertEqual(len(self.lights.asked), 1)

    def test_memory_waits_for_its_service(self):
        """Wanted before Keyglow Lights is installed: set once it is."""
        self.lights.status = ram.NOT_INSTALLED
        self.link.want('ram', pc.Part(effect=pc.RAM_SOLID))
        _wait_until(lambda: False, 0.5)
        self.assertEqual(self.lights.asked, [])
        self.lights.status = ram.READY
        self.assertTrue(_wait_until(lambda: self.lights.asked, pclink.LOOK_EVERY + 2))


class PcTabTest(unittest.TestCase):
    """The device pages and RGB Sync, in the window, with stand-in devices."""

    def setUp(self):
        app = _app()
        from keyglow.ui import theme
        if not getattr(app, '_keyglow_themed', False):
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.window import Window
        pc._file().unlink(missing_ok=True)
        pc._kept_file().unlink(missing_ok=True)
        pc.save({'ram': pc.Part(), 'board': pc.Part()})        # lighting chosen before
        self.fake = device.FakeAlt(_theme('Blossom'))
        self.board = poly.FakeBoard()
        self.lights = ram.FakeLights()
        self.link = linkmod.Link(look=lambda: (device.READY, None),
                                 opener=lambda _: (k := device.Keyboard(self.fake)).hello() or k)
        self.pc_link = pclink.PcLink(find_board=lambda: poly.Board(self.board), lights=self.lights,
                                     icue=lambda: False)
        self.window = Window(self.link, self.pc_link)
        self.window.show()
        self.link.start()
        self.pc_link.start()
        self.assertTrue(_wait_until(lambda: self.window.status == device.READY and self.window._kb_loaded))
        self.assertTrue(_wait_until(lambda: self.lights.asked and self.board.live[0][0] != poly.OFF))

    def tearDown(self):
        self.link.stop(save=False)
        self.pc_link.stop()
        self.window.close()
        self.window.deleteLater()

    def _fresh(self):
        """The window as on a PC where nothing was ever set."""
        self.link.stop(save=False)
        self.pc_link.stop()
        self.window.close()
        self.window.deleteLater()
        pc._file().unlink(missing_ok=True)
        from keyglow.ui.window import Window
        self.board, self.lights = poly.FakeBoard(), ram.FakeLights()
        self.pc_link = pclink.PcLink(find_board=lambda: poly.Board(self.board), lights=self.lights,
                                     icue=lambda: False)
        self.link = linkmod.Link(look=lambda: (device.ABSENT, None), opener=lambda _: None)
        self.window = Window(self.link, self.pc_link)
        self.window.show()
        self.pc_link.start()
        self.assertTrue(_wait_until(lambda: self.window.devices.zones is not None))
        _wait_until(lambda: False, 0.6)

    LIVE = (0, 2, 3, 6, 7)              # the stand-in board's zones

    def _header(self, name):
        return next(card for card in self.window.devices.board.headers.values() if card.name.text() == name)

    def test_no_page_is_wider_than_the_narrowest_window(self):
        from PySide6.QtGui import QFont, QFontMetricsF
        from PySide6.QtWidgets import QScrollArea
        from keyglow.ui import theme
        self.window.resize(self.window.minimumSize())
        _app().processEvents()
        for area in self.window.findChildren(QScrollArea):
            page = area.widget()
            self.assertLessEqual(page.minimumSizeHint().width(), area.viewport().width(), type(page).__name__)
        bold = QFont(theme.font(theme.TYPE['body']))
        bold.setWeight(QFont.DemiBold)
        for tile in self.window.sync_themes.tiles:              # and its tiles still hold their names
            self.assertLessEqual(QFontMetricsF(bold).horizontalAdvance(tile.text()), tile.minimumWidth() - 22)

    def test_names_stay_level_when_the_look_changes(self):
        """The wallpaper read, or light to dark: every style sheet is put on again."""
        from PySide6.QtGui import QColor
        from keyglow.ui import suitesettings, suitetheme
        from keyglow.ui.pc import _Lighting
        app = _app()
        window, devices = self.window, self.window.devices
        self.addCleanup(setattr, suitetheme, '_wall', suitetheme._wall)
        for page in (devices.memory, devices.board):
            page.sync.setChecked(False)
        devices.board.match.setChecked(True)
        pages = {'sync': window.sync_page, 'memory': devices.memory, 'board': devices.board}
        for colour in ('#336699', '#aa5533'):
            for name, page in pages.items():
                window.device_pages.setCurrentWidget(page.parentWidget().parentWidget())
                app.processEvents()
                editors = [e for e in page.findChildren(_Lighting) if e.isVisible()]
                self.assertEqual(len(editors), 1, name)
                self.assertEqual(suitesettings.misaligned(editors[0]), [], name)
                suitetheme._set_wall(suitetheme._wall_asked, QColor(colour))
                app.processEvents()
                app.processEvents()
                self.assertEqual(suitesettings.misaligned(editors[0]), [], f'{name}, the look changed')
                suitetheme._set_wall(suitetheme._wall_asked, QColor('#808080'))

    def test_every_header_is_in_view_and_set_alone(self):
        page = self.window.devices.board
        self.assertEqual(len(page.headers), 5)
        self.assertTrue(all(card.isVisibleTo(page) for card in page.headers.values()))
        self.assertFalse(page.own.isVisibleTo(page))
        second, third = self._header('ARGB header 2'), self._header('ARGB header 3')
        second.editor._colour('a', (12, 34, 56))
        self.assertTrue(_wait_until(lambda: self.board.live[3][1] == (12, 34, 56)))
        third.editor.effect.setCurrentIndex(0)
        self.assertTrue(_wait_until(lambda: self.board.live[7][0] == poly.OFF))
        self.assertEqual(self.board.live[2][1], pc.PINK)
        self.assertFalse(third.strip._part.on)
        self.assertEqual(second.strip._part.a, (12, 34, 56))
        page.sync.setChecked(True)
        page.sync.setChecked(False)
        self.window._save()
        part = pc.load()['board']
        self.assertEqual(part, self.window.pc_parts['board'])
        self.assertEqual(len(part.zones), 2)

    def test_match_all_and_back(self):
        """Matched, every header shows one lighting; parted, each has its own again; and matched
        again, the one they shared."""
        page = self.window.devices.board
        self._header('ARGB header 2').editor._colour('a', (12, 34, 56))
        self._header('ARGB header 3').editor.effect.setCurrentIndex(0)
        self.assertTrue(_wait_until(lambda: self.board.live[7][0] == poly.OFF))
        page.match.setChecked(True)
        self.assertTrue(page.own.isVisibleTo(page))
        self.assertFalse(page.cards.isVisibleTo(page))
        self.assertTrue(_wait_until(lambda: all(self.board.live[i][:2] == (poly.STATIC, pc.PINK) for i in self.LIVE)))
        page.own._colour('a', (77, 88, 99))
        self.assertTrue(_wait_until(lambda: all(self.board.live[i][1] == (77, 88, 99) for i in self.LIVE)))
        self.window._save()
        kept = pc.load()['board']
        self.assertTrue(kept.merged)
        self.window._board_found(poly.Board(poly.FakeBoard()).zones)
        self.assertTrue(page.match.isChecked())
        page.fill(kept)                                                     # as Keyglow opened again
        page.match.setChecked(False)
        self.assertTrue(_wait_until(lambda: self.board.live[3][1] == (12, 34, 56)
                                    and self.board.live[7][0] == poly.OFF and self.board.live[0][1] == pc.PINK))
        self.assertEqual(self._header('ARGB header 2').editor.colours[0], (12, 34, 56))
        page.match.setChecked(True)
        self.assertEqual(page.own.colours[0], (77, 88, 99))

    def test_first_header_edit_preserves_unconfigured_zones(self):
        self._fresh()
        page = self.window.devices.board
        self.assertFalse(self._header('ARGB header 1').status.isHidden())
        self._header('ARGB header 1').editor._colour('a', (20, 30, 40))
        self.assertTrue(_wait_until(lambda: self.board.live[2][1] == (20, 30, 40)))
        self.assertTrue(all(self.board.live[i][0] == poly.OFF for i in (0, 3, 6, 7)))
        self.assertTrue(self._header('ARGB header 1').status.isHidden())
        self.assertFalse(self._header('ARGB header 2').status.isHidden())
        self.window._save()
        restored = pc.load()['board']
        self.assertTrue(restored.partial)
        self.assertEqual(len(list(pc.board_targets(poly.Board(poly.FakeBoard()), restored))), 1)
        page.match.setChecked(True)                     # never matched before: as the one header set
        self.assertTrue(_wait_until(lambda: all(self.board.live[i][1] == (20, 30, 40) for i in self.LIVE)))

    def test_header_cards_are_level(self):
        from keyglow.ui import suitesettings
        self.window.resize(940, 720)
        self.window.show_device(self.window.BOARD_PAGE)
        _wait_until(lambda: False, 0.3)
        self.assertEqual(suitesettings.misaligned(self.window.devices.board), [])

    def test_never_set_is_left_alone(self):
        self._fresh()
        devices = self.window.devices
        self.assertEqual((self.lights.asked, self.board.live[0][0], self.board.commits), ([], poly.OFF, 0))
        self.assertFalse(devices.memory.unset_note.isHidden())
        self.window._save()
        self.assertEqual(pc.load_unset(), {'ram', 'board'})             # saving on open chose nothing
        devices.memory.effect.setCurrentIndex(devices.memory.effect.findData(pc.RAM_MARQUEE))
        self.assertTrue(_wait_until(lambda: self.lights.asked and self.lights.asked[-1].mode == ram.MARQUEE))
        self.assertTrue(devices.memory.unset_note.isHidden())
        self.assertEqual(self.board.live[0][0], poly.OFF)               # only the part that was changed
        self.window._save()
        self.assertEqual(pc.load_unset(), {'board'})

    def test_never_set_still_follows_rgb_sync(self):
        self._fresh()
        self._sync('ram')                                   # the switch alone sends nothing
        _wait_until(lambda: False, 0.4)
        self.assertEqual(self.lights.asked, [])
        self._sync('board')
        self.window.use_sync_theme(self._rainbow())
        self.assertTrue(_wait_until(lambda: self.board.live[0][0] == poly.RAINBOW and self.lights.asked))
        self.window._save()
        self.assertEqual(pc.load_unset(), {'ram', 'board'})
        self.assertIsNotNone(pcapply.wanted())              # shared lighting is set again at sign-in
        self.window.devices.board.sync.setChecked(False)
        self.window._save()
        self.assertIsNone(pcapply.wanted())

    def test_never_set_colour_is_sent_only_once_accepted(self):
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QDialog
        from keyglow.ui import window
        self._fresh()
        original = window.QColorDialog.exec
        self.addCleanup(setattr, window.QColorDialog, 'exec', original)
        button = self._header('RGB header 1').editor.a

        def picked(colour, then):
            def run(dialog):
                if colour:
                    dialog.setCurrentColor(QColor(*colour))
                dialog.done(then)
                return then
            return run
        window.QColorDialog.exec = picked((1, 2, 3), QDialog.Rejected)
        button.click()
        _wait_until(lambda: False, 0.4)
        self.assertEqual((self.board.live[0][0], self.board.commits), (poly.OFF, 0))
        window.QColorDialog.exec = picked(None, QDialog.Accepted)       # OK on the colour shown
        button.click()
        self.assertTrue(_wait_until(lambda: self.board.commits == 1))
        _wait_until(lambda: False, 0.4)
        self.assertEqual((self.board.live[0][0], self.board.commits), (poly.STATIC, 1))
        self.assertTrue(button._live)                                   # set now: previewed again

    def test_shared_wish_is_dropped_with_the_sync(self):
        """Sync left before the memory is ready: what was shared is not sent to it later."""
        self._fresh()
        self.lights.status = ram.NOT_INSTALLED
        self.pc_link.answer = ram.Answer(ram.NOT_INSTALLED)
        self.lights.ask = lambda request, wait=0: ram.Answer(ram.NOT_INSTALLED)
        self._sync('ram', 'board')
        self.window.use_sync_theme(self._rainbow())
        _wait_until(lambda: False, 0.4)
        self.window.devices.memory.sync.setChecked(False)
        _wait_until(lambda: False, 0.4)
        del self.lights.ask
        self.lights.status = ram.READY
        _wait_until(lambda: False, pclink.LOOK_EVERY + 1)
        self.assertEqual(self.lights.asked, [])

    def _rainbow(self):
        return next(t for t in presets.THEMES if t.name == 'Rainbow')

    def _sync(self, *names):
        devices = self.window.devices
        for name in names:
            if name == 'keyboard':
                self.window.keyboard_switch.setChecked(True)
            else:
                (devices.memory if name == 'ram' else devices.board).sync.setChecked(True)

    def test_asus_board_sets_itself_up_at_sign_in(self):
        tasks = []
        self.window._sign_in_task = tasks.append
        pc.save(self.window.pc_parts)
        self.window._board_found(aura.Board(aura.FakeAura()).zones)
        self.assertTrue(pc.load_sign_in())
        self.assertEqual(tasks, [True])
        self.assertFalse(self.window.devices.sign_row.isHidden())
        self.window.devices.sign_in.setChecked(False)
        self.assertEqual((pc.load_sign_in(), tasks), (False, [True, False]))
        self.window._board_found(aura.Board(aura.FakeAura()).zones)         # a choice already made stays
        self.assertEqual((pc.load_sign_in(), tasks), (False, [True, False]))

    def test_fusion_page_and_optional_sign_in(self):
        tasks = []
        self.window._sign_in_task = tasks.append
        devices = self.window.devices
        events = []
        devices.lighting.connect(lambda *args: events.append(args))
        devices.board.fill(pc.Part(effect=pc.BOARD_RAINBOW))
        self.window._board_found(fusion.Board.zones)
        self.assertEqual(events, [])
        self.assertIn(fusion.MODEL, devices.board.where.text())
        self.assertEqual(devices.names()['board'], 'GIGABYTE RGB Fusion')
        box = devices.board.effect
        self.assertEqual([box.itemText(i) for i in range(box.count())],
                         ['Off', 'Solid colour', 'Breathing', 'Flash', 'Colour cycle'])
        self.assertEqual(box.currentData(), pc.BOARD_CYCLE)
        self.assertFalse(devices.sign_row.isHidden())
        self.assertFalse(devices.sign_in.isChecked())
        self.assertEqual(tasks, [])
        devices.sign_in.setChecked(True)
        self.assertEqual((pc.load_sign_in(), tasks), (True, [True]))
        devices.sign_in.setChecked(False)
        self.assertEqual((pc.load_sign_in(), tasks), (False, [True, False]))
        self.window._board_found(poly.Board(poly.FakeBoard()).zones)
        self.assertEqual(box.count(), len(pc.BOARD_EFFECTS) + 1)
        self.assertTrue(devices.sign_row.isHidden())

    def test_asrock_board_needs_no_sign_in(self):
        tasks = []
        self.window._sign_in_task = tasks.append
        self.window._board_found(poly.Board(poly.FakeBoard()).zones)
        self.assertEqual((pc.load_sign_in(), tasks), (None, []))
        self.assertTrue(self.window.devices.sign_row.isHidden())

    def test_sync_page_only_with_two_synced(self):
        nav = self.window.nav
        self.assertEqual(nav.titles(), ['Keyboard', 'Mouse', 'Memory', 'Motherboard'])
        self._sync('keyboard')
        self.assertEqual(nav.titles(), ['Keyboard', 'Mouse', 'Memory', 'Motherboard'])
        self._sync('ram')
        self.assertEqual(nav.titles(), ['RGB Sync', 'Keyboard', 'Mouse', 'Memory', 'Motherboard'])
        self.assertEqual(self.window.sync_page.members.text(), 'Drop ALT, Corsair Vengeance RGB DDR5 × 2')
        self.window.keyboard_switch.setChecked(False)
        self.assertEqual(nav.titles(), ['Keyboard', 'Mouse', 'Memory', 'Motherboard'])

    def test_shared_lighting_reaches_the_synced(self):
        """Memory and motherboard synced, the keyboard not: a theme on the RGB Sync page reaches
        the two, and the keyboard keeps its own lighting."""
        self._sync('ram', 'board')
        self.window.use_sync_theme(self._rainbow())
        self.assertTrue(_wait_until(lambda: self.lights.asked[-1].mode == ram.RAINBOW_WAVE
                                    and self.board.live[0][0] == poly.RAINBOW))
        _wait_until(lambda: False, 0.3)
        self.assertEqual(self.fake.state.keys.mode, st.KEY_SOLID)
        self.assertFalse(self.window.devices.memory.own_frame.isVisibleTo(self.window.devices.memory))

    def test_sync_page_sets_the_lighting(self):
        self._sync('ram', 'board')
        editor = self.window.sync_page.editor
        editor.effect.setCurrentIndex(editor.effect.findData(pc.SYNC_BREATHING))
        self.assertTrue(_wait_until(lambda: self.lights.asked[-1].mode == ram.COLOR_PULSE
                                    and self.board.live[0][0] == poly.BREATHING))
        editor.effect.setCurrentIndex(editor.effect.findData(pc.SYNC_OFF))
        self.assertTrue(_wait_until(lambda: self.lights.asked[-1].brightness == 0
                                    and self.board.live[0][0] == poly.OFF))

    def test_keyboard_joins_and_leaves(self):
        """Synced, the keyboard shows the shared lighting and its lighting tabs make way; leaving,
        it gets its own back."""
        self._sync('keyboard', 'ram')
        self.window.use_sync_theme(self._rainbow())
        self.assertTrue(_wait_until(lambda: self.fake.state.keys.mode == st.KEY_RAINBOW))
        self.assertTrue(self.fake.state.extras & st.X_CAPS)                # its own settings kept
        self.window.keys_tab.setChecked(True)
        self.assertEqual(self.window.zone_pages.currentIndex(), self.window.SYNCED_NOTE)
        self.window.keyboard_tab.setChecked(True)
        self.assertEqual(self.window.zone_pages.currentIndex(), 3)          # its settings stay reachable
        self.window.keyboard_switch.setChecked(False)
        self.assertTrue(_wait_until(lambda: self.fake.state.keys.mode == st.KEY_SOLID))
        self.window.keys_tab.setChecked(True)
        self.assertEqual(self.window.zone_pages.currentIndex(), 1)

    def test_own_lighting(self):
        memory = self.window.devices.memory
        self.assertTrue(memory.own_frame.isVisibleTo(memory))
        memory.effect.setCurrentIndex(memory.effect.findData(pc.RAM_MARQUEE))
        self.assertTrue(_wait_until(lambda: self.lights.asked[-1].mode == ram.MARQUEE))
        memory.effect.setCurrentIndex(memory.effect.findData(0))           # Off
        self.assertTrue(_wait_until(lambda: self.lights.asked[-1].brightness == 0))
        self.window._save()
        self.assertEqual((pc.load()['ram'].on, pc.load()['ram'].effect), (False, pc.RAM_MARQUEE))

    def test_kept(self):
        self._sync('keyboard', 'board')
        self.window.use_sync_theme(self._rainbow())
        self.window._save()
        keyboard_sync, lighting, own = pc.load_sync()
        self.assertTrue(keyboard_sync)
        self.assertEqual(lighting.keys.mode, st.KEY_RAINBOW)
        self.assertEqual(own.keys.mode, st.KEY_SOLID)                       # Blossom, kept aside
        self.assertTrue(pc.load()['board'].sync)

    def test_found_shown(self):
        devices = self.window.devices
        self.assertTrue(_wait_until(lambda: 'Corsair Vengeance RGB DDR5 × 2' in devices.memory.where.text()))
        self.assertTrue(_wait_until(lambda: 'ARGB header 1' in devices.board.where.text()))
        devices.show_memory(ram.Answer(ram.NOT_INSTALLED))
        self.assertFalse(devices.install.isHidden())
        self.assertTrue(devices.memory.settings.isHidden())
        devices.show_board(None)
        self.assertTrue(devices.board.settings.isHidden())

    def test_icue_warned(self):
        devices = self.window.devices
        devices.show_memory(ram.Answer(ram.READY, sticks=self.lights.sticks))
        devices.show_icue(True)
        self.assertIn('iCUE', devices.memory.problem.text())
        self.assertFalse(devices.memory.problem.isHidden())

    def test_words(self):
        devices = self.window.devices
        self.assertEqual(devices.memory.sync.text(), 'RGB Sync')
        self.assertEqual(self.window.keyboard_switch.text(), 'RGB Sync')
        devices.show_memory(ram.Answer(ram.NOT_INSTALLED))
        self.assertEqual(devices.install.text(), 'Install service')

    def test_render(self):
        """Pictures of each page for a person to look at (not checked here)."""
        out = os.environ.get('KEYGLOW_RENDER')
        if not out:
            self.skipTest('KEYGLOW_RENDER not set')
        self.window.resize(1200, 820)
        self._sync('keyboard', 'ram')
        _wait_until(lambda: False, 0.5)
        for page, name in ((self.window.SYNC_PAGE, 'sync'), (self.window.KEYBOARD_PAGE, 'keyboard'),
                           (self.window.MEMORY_PAGE, 'memory'), (self.window.BOARD_PAGE, 'board')):
            self.window.show_device(page)
            _wait_until(lambda: False, 0.5)
            self.window.grab().save(str(Path(out) / f'keyglow-{name}.png'))


def _service_exe() -> Path | None:
    for folder in (ROOT / 'dist' / 'Keyglow' / 'lights', ROOT / '.dev' / 'out' / 'lights'):
        exe = folder / 'service' / 'KeyglowLights.exe'
        if exe.is_file():
            return exe
    return None


class SuiteBarTest(unittest.TestCase):
    def setUp(self):
        app = _app()
        from keyglow.ui.window import Window
        from keyglow.ui import suitebar
        self.app, self.suitebar = app, suitebar
        self.window = Window(linkmod.Link(look=lambda: (device.READY, None), opener=lambda _: None))
        self.addCleanup(self.window.deleteLater)

    def test_a_hanami_that_will_not_start_is_said(self):
        with mock.patch.object(self.suitebar, 'open_hanami', return_value=False), \
                mock.patch.object(self.window.toasts, 'show') as said:
            self.window.bar.hanami_button.click()
        self.assertEqual(said.call_args.args[0], "Hanami couldn't be opened")
        self.assertTrue(said.call_args.kwargs['error'])

    def test_the_logo_has_the_screens_own_pixels(self):
        shown = self.window.bar.logo.pixmap()
        self.assertEqual(shown.width(), round(self.suitebar.LOGO * shown.devicePixelRatio()))
        self.assertEqual(shown.devicePixelRatio(), self.app.primaryScreen().devicePixelRatio())


class SelfTest(unittest.TestCase):
    """The build's --self-test, on a PC with nothing set."""

    def test_passes_and_leaves_the_settings_alone(self):
        folder = Path(tempfile.mkdtemp(prefix='keyglow-pc-test-'))
        data, loader, answer = folder / 'data', folder / 'mdloader.exe', folder / 'answer.txt'
        data.mkdir()
        loader.write_bytes(b'')
        env = os.environ | {'KEYGLOW_DATA': str(data), 'KEYGLOW_MDLOADER': str(loader),
                            'KEYGLOW_FIRMWARE': str(loader)}
        subprocess.run([sys.executable, str(ROOT / 'app' / 'main.py'), '--self-test', str(answer)], env=env,
                       timeout=60, capture_output=True)
        self.assertEqual(answer.read_text(encoding='utf-8'), __version__)
        self.assertEqual(list(data.iterdir()), [])


class ServiceStartupTest(unittest.TestCase):
    def test_header_alone_does_not_report_ready(self):
        block = ctypes.create_string_buffer(ram.STATUS_SIZE)
        address = ctypes.addressof(block)
        struct.pack_into('<II', block, 0, ram.STATUS_MAGIC, ram.LAYOUT)
        lights = ram.Lights(service=None)
        lights._status = (None, address)
        with patch.object(lights, '_open', return_value=True):
            self.assertEqual(lights.answer().status, ram.STARTING)
            struct.pack_into('<IiqIII', block, 8, 4, ram.READY, 1234, 0, 0, 1)
            struct.pack_into('<BBHB', block, 40, 0, 0x58, 0x0700, 10)
            answer = lights.answer()
            self.assertEqual((answer.status, answer.sticks[0].address), (ram.READY, 0x58))


class ServiceTest(unittest.TestCase):
    """Keyglow Lights itself, run as the user with its stand-in sticks: no administrator, no SMBus."""

    def setUp(self):
        exe = _service_exe()
        if exe is None:
            self.skipTest('Keyglow Lights is not built (lights\\build.ps1)')
        self.name = f'kgtest{os.getpid()}'
        self.process = subprocess.Popen([str(exe), '--console', self.name, '--fake', '--idle', '3'],
                                        stdout=subprocess.PIPE, text=True)
        self.lights = ram.Lights(rf'Local\{self.name}', rf'Local\{self.name}Ask', rf'Local\{self.name}Wanted',
                                 service=None)
        end = time.monotonic() + 10
        while time.monotonic() < end and self.lights.answer().status == ram.STARTING:
            time.sleep(0.05)

    def tearDown(self):
        self.lights.close()
        self.process.kill()
        self.process.communicate(timeout=5)

    def _applied(self) -> list:
        self.lights.close()
        out, _ = self.process.communicate(timeout=15)
        return [line.split() for line in out.splitlines() if line.startswith('applied')]

    def test_finds_the_sticks(self):
        answer = self.lights.answer()
        self.assertEqual(answer.status, ram.READY)
        self.assertEqual([(s.address, s.pid, s.leds) for s in answer.sticks], [(0x58, 0x0700, 10), (0x5A, 0x0700, 10)])
        self.assertEqual(answer.sticks[0].name, 'Corsair Vengeance RGB DDR5')

    def test_effect_and_colours(self):
        answer = self.lights.ask(pc.ram_request(pc.Part(effect=pc.RAM_GRADIENT, a=(255, 0, 0), b=(0, 0, 255),
                                                        bright=255)))
        self.assertTrue(answer.took, answer)
        applied = self._applied()
        self.assertEqual([(a, b) for _, a, b, _ in applied], [('58', '1'), ('58', '2'), ('5A', '1'), ('5A', '2')])
        effect, colours = bytes.fromhex(applied[0][3]), bytes.fromhex(applied[1][3])
        self.assertEqual(effect[0], ram.STATIC)
        self.assertEqual(len(colours), 40)                      # 10 lights, RGB and 0xFF each
        self.assertEqual(colours[:4], bytes((255, 0, 0, 255)))
        self.assertGreater(colours[-2], 200)                    # blue at the far end

    def test_refuses_what_the_memory_hasnt(self):
        answer = self.lights.ask(ram.Request(0x42))
        self.assertFalse(answer.took)
        self.assertIn('not one the memory has', answer.message)
        answer = self.lights.ask(ram.Request(ram.RAINBOW, speed=7))
        self.assertFalse(answer.took)
        self.assertEqual([line for line in self._applied()], [])

    def test_stops_when_unasked(self):
        self.lights.close()
        self.assertEqual(self.process.wait(10), 0)


class LightingRowsTest(unittest.TestCase):
    def test_the_names_of_both_columns_stand_on_one_line(self):
        app = _app()
        from keyglow.ui import suitesettings, theme
        if not getattr(app, '_keyglow_themed', False):      # before any window, as the app does
            theme.install(app)
            app._keyglow_themed = True
        from keyglow.ui.pc import _Lighting
        for needs in ((None, None, True), (None, None, False), ('Colour', None, True), ('Colour', None, False),
                      ('First', 'Second', True)):
            box = _Lighting({1: ('Glow', needs)})
            box.resize(700, 200)
            box.show()
            box.effect.setCurrentIndex(1)
            app.processEvents()
            app.processEvents()
            self.assertEqual(suitesettings.misaligned(box), [], needs)
            box.close()


if __name__ == '__main__':
    unittest.main(verbosity=1)
