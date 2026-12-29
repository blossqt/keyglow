"""The motherboard's lights: ASUS's Aura controller on USB (vendor 0B05), which drives the board's own
lights and its addressable (ARGB) headers.

Its protocol is as OpenRGB documents it (AsusAuraUSBController / AsusAuraMainboardController):
65-byte reports numbered 0xEC. Each lighting zone ("effect channel") is given one of the
controller's own effects and one colour, and runs it by itself; commit keeps it across restarts.
The controller has no speed to set, so the speed asked of an effect is left out.

NOT YET TRIED ON A REAL ASUS BOARD: written from OpenRGB's source and tested against a stand-in
(FakeAura). Finding no such controller is the usual case and harmless."""

from __future__ import annotations

from dataclasses import dataclass

from . import polychrome as poly

VID = 0x0B05
# The motherboards' controllers (OpenRGB's list). The older addressable-only ones (1867, 1872,
# 18A3, 18A5) speak a different protocol and are left alone.
PIDS = (0x18F3, 0x1939, 0x19AF, 0x1AA6, 0x1BED)
USAGE_PAGE = 0xFF72

REPORT = 65
ID = 0xEC
FIRMWARE, CONFIG, CHANNEL_INFO, EFFECT, EFFECT_COLOUR, COMMIT, SELECT_CHANNEL = 0x82, 0xB0, 0xB1, 0x35, 0x36, 0x3F, 0x31
FIRMWARE_ANSWER, CONFIG_ANSWER = 0x02, 0x30
GEN1 = (ID, 0x52, 0x53, 0x00, 0x01)
MAX_CHANNELS = 16
FIXED, ADDRESSABLE = 0x10, 0x20            # a channel's type, in its high nibble

# The controller's effects, by its numbers
OFF, STATIC, BREATHING, FLASHING, SPECTRUM_CYCLE, RAINBOW, _, CHASE_FADE, _, CHASE, CHASE_RAINBOW, WAVE = range(12)
RANDOM_FLICKER, GENTLE_TRANSITION, WAVE_PROPAGATION = 13, 16, 17
DIRECT = 0xFF

# What a Polychrome effect (the vocabulary pc.py asks a board in) is on this controller. It has
# fewer, so the rest go to the nearest.
FROM_POLYCHROME = {
    poly.OFF: OFF, poly.STATIC: STATIC, poly.BREATHING: BREATHING, poly.STROBE: FLASHING,
    poly.SPECTRUM: SPECTRUM_CYCLE, poly.RAINBOW: RAINBOW, poly.RANDOM: RANDOM_FLICKER, poly.WAVE: WAVE,
    poly.SPRING: WAVE_PROPAGATION, poly.STACK: CHASE, poly.CRAM: CHASE_FADE, poly.SCAN: CHASE,
    poly.NEON: GENTLE_TRANSITION, poly.WATER: CHASE_RAINBOW,
}


@dataclass(frozen=True)
class Zone:
    number: int             # the zone's place in the list, not the controller's channel
    leds: int
    channel: int            # the controller's effect channel
    first: int              # its first colour slot in an effect-colour report
    addressable: bool
    swapped: bool = False   # for the code that shares the Polychrome zone's shape
    brand = 'ASUS Aura'

    @property
    def name(self) -> str:
        return f'ARGB header {self.number}' if self.addressable else 'Onboard and RGB headers'


class Board:
    """The protocol, over anything that sends a report and gives back answers (a HID device, or
    FakeAura in tests): link.write(report), link.ask(report, command) -> the answer or None."""

    def __init__(self, link):
        self.link = link
        self.zones: list[Zone] = []
        self.version = ''
        self._last = None
        self._read_zones()
        self.link.write(bytes(GEN1).ljust(REPORT, b"\0"))
        self.link.settle()

    def close(self) -> None:
        close = getattr(self.link, 'close', None)
        if close:
            close()

    def _request(self, command: int, *rest: int, answer: int | None = None) -> bytes | None:
        return self.link.ask(bytes((ID, command, *rest)).ljust(REPORT, b'\0'), answer)

    def _read_zones(self) -> None:
        reply = self._request(FIRMWARE, answer=FIRMWARE_ANSWER)
        if reply:
            self.version = bytes(reply[2:18]).split(b'\0')[0].decode('ascii', 'replace')
        reply = self._request(CONFIG, answer=CONFIG_ANSWER)
        if not reply:
            raise OSError('the Aura controller gave no configuration')
        table = reply[4:64]
        onboard, rgb_headers, addressable = table[0x1B], table[0x1D], table[0x02]
        if onboard < rgb_headers:
            rgb_headers = 0
        channels = self._channels()
        fixed = [c for c, kind in channels if kind & 0xF0 == FIXED]
        argb = {kind & 0x0F: c for c, kind in channels if kind & 0xF0 == ADDRESSABLE}
        reported = bool(channels) and (onboard == 0 or bool(fixed)) and all(i in argb for i in range(addressable))
        from_zero = self.version.startswith('AULA3-AR32')
        zones, first, number = [], 0, 0
        next_channel = 0
        if onboard:
            channel = fixed[0] if reported else (addressable if from_zero else 0)
            next_channel = 0 if from_zero else 1
            zones.append(Zone(0, onboard, channel, first, False))
            first += onboard
        for i in range(addressable):
            channel = argb[i] if reported else next_channel
            next_channel += 1
            number += 1
            zones.append(Zone(number, 1, channel, first, True))
            first += 1
        self.zones = zones

    def _channels(self) -> list[tuple[int, int]]:
        """[(effect channel, its type)] as the controller describes them; empty if it doesn't."""
        found = []
        for channel in range(MAX_CHANNELS):
            self.link.write(bytes((ID, SELECT_CHANNEL, channel)).ljust(REPORT, b'\0'))
            reply = self._request(CHANNEL_INFO, answer=SELECT_CHANNEL)
            if not reply or reply[2] != channel or reply[3] == 0:
                break
            found.append((channel, reply[3]))
        return found

    def _send(self, zone: Zone, effect: int, rgb, shutdown: bool = False) -> None:
        flag = 1 if shutdown else 0
        self.link.write(bytes((ID, EFFECT, zone.channel, 0, flag, effect)).ljust(REPORT, b'\0'))
        mask = ((1 << zone.leds) - 1) << zone.first
        report = bytearray(REPORT)
        report[0:5] = bytes((ID, EFFECT_COLOUR, mask >> 8 & 0xFF, mask & 0xFF, flag))
        for led in range(zone.leds):
            at = 5 + 3 * (zone.first + led)
            report[at:at + 3] = bytes(rgb)
        self.link.write(bytes(report))

    def set(self, mode: int, rgb, speed: int = 0) -> None:
        """Every zone the effect (a Polychrome one, see FROM_POLYCHROME), now; commit keeps it."""
        for zone in self.zones:
            self.set_zone(zone, mode, rgb, speed)

    def set_zone(self, zone: Zone, mode: int, rgb, speed: int = 0) -> None:
        self._send(zone, FROM_POLYCHROME.get(mode, STATIC), tuple(rgb))
        if not zone.addressable:
            self._last = (mode, tuple(rgb))

    def shows(self, mode: int, rgb, speed: int = 0) -> None:
        """Not known: what the controller shows is not read back, so it is always set."""
        return None

    def commit(self) -> None:
        """Keeps what each zone shows across restarts, and what the board's own lights show as the
        PC shuts down."""
        if self._last is not None:
            mode, rgb = self._last
            for zone in self.zones:
                if not zone.addressable:
                    self._send(zone, FROM_POLYCHROME.get(mode, STATIC), rgb, shutdown=True)
        self.link.write(bytes((ID, COMMIT, 0x55)).ljust(REPORT, b'\0'))


class _HidLink:
    def __init__(self, device):
        self.device = device

    def write(self, packet: bytes) -> None:
        self.device.write(packet)

    def _read(self, timeout: int):
        try:
            return self.device.read(timeout)
        except TimeoutError:
            return None

    def settle(self) -> None:
        """After the switch to Gen1: its answer, if any, is dropped and the firmware given a moment."""
        import time
        self._read(100)
        time.sleep(0.05)

    def ask(self, packet: bytes, command: int | None = None) -> bytes | None:
        self.device.flush()
        self.device.write(packet)
        for _ in range(4):
            answer = self._read(500)
            if answer is None:
                return None
            if len(answer) > 3 and answer[0] == ID and (command is None or answer[1] == command):
                return answer
        return None

    def close(self) -> None:
        self.device.close()


def find() -> Board | None:
    """The board's Aura controller, if there is one: None if not, or if it doesn't answer."""
    from . import hid
    for pid in PIDS:
        found = hid.interfaces(VID, pid)
        if not found:
            continue
        mine = [i for i in found if i.usage_page == USAGE_PAGE] or [i for i in found if i.report_out >= REPORT]
        if not mine:
            continue
        device = hid.Device(mine[0], numbered=True)
        try:
            return Board(_HidLink(device))
        except Exception:
            device.close()
    return None


class FakeAura:
    """An Aura controller in Python, shaped as OpenRGB reads one: onboard lights with RGB headers,
    and three addressable headers, on effect channels of its own naming."""

    def __init__(self, version='AULA3-AR32-0107', onboard=5, rgb_headers=2, addressable=3, report_channels=True):
        self.version = version
        self.table = bytearray(60)
        self.table[0x1B], self.table[0x1D], self.table[0x02] = onboard, rgb_headers, addressable
        kinds = ([FIXED] if onboard else []) + [ADDRESSABLE | i for i in range(addressable)]
        self.channels = kinds if report_channels else []
        self.writes: list[bytes] = []
        self.effects: dict[int, tuple] = {}         # channel -> (effect, {colour slot: rgb})
        self.shutdown: dict[int, tuple] = {}
        self.saved: dict[int, tuple] = {}
        self.commits = 0
        self.gen1 = False
        self.selected = 0
        self._current: tuple = (0, {})
        self.closed = False
        self._answers: list[bytes] = []

    def write(self, packet: bytes) -> None:
        assert len(packet) == REPORT and packet[0] == ID
        self.writes.append(packet)
        command = packet[1]
        if command == SELECT_CHANNEL:
            self.selected = packet[2]
        elif command == EFFECT:
            kept = self.shutdown if packet[4] else self.effects
            kept[packet[2]] = (packet[5], {})
            self._current = kept[packet[2]]
        elif command == EFFECT_COLOUR:
            mask = packet[2] << 8 | packet[3]
            self._current[1].update({i: tuple(packet[5 + 3 * i:8 + 3 * i]) for i in range(16) if mask >> i & 1})
        elif command == COMMIT:
            self.commits += 1
            self.saved = dict(self.effects)
        elif packet[:5] == bytes(GEN1):
            self.gen1 = True

    def settle(self) -> None:
        pass

    def ask(self, packet: bytes, command: int | None = None) -> bytes | None:
        assert len(packet) == REPORT
        out = bytearray(REPORT)
        out[0] = ID
        if packet[1] == FIRMWARE:
            out[1] = FIRMWARE_ANSWER
            out[2:2 + len(self.version)] = self.version.encode()
        elif packet[1] == CONFIG:
            out[1] = CONFIG_ANSWER
            out[4:64] = self.table
        elif packet[1] == CHANNEL_INFO:
            if self.selected >= len(self.channels):
                return None
            out[1], out[2], out[3] = SELECT_CHANNEL, self.selected, self.channels[self.selected]
        return bytes(out)

    def close(self) -> None:
        self.closed = True
