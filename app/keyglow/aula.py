"""AULA F75 lighting state and wired transport. No Drop protocol, bootloader, keymap or reset commands.

Packet references: github.com/phantranthienan/open-f75 (docs/reverse-engineering/report.md)
and github.com/releasium/f75-studio (docs/protocol/aula-f75.md). Offsets below are relative
to the payload, after the eight-byte header. All writes target onboard storage.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

VID, PID = 0x258A, 0x010C
MODELS = {bytes.fromhex('03 00 00 00 00 CD'): 'AULA F75',
          bytes.fromhex('03 00 00 00 00 E1'): 'AULA F75 Wired',
          bytes.fromhex('03 00 00 00 01 91'): 'AULA F75 KR'}
PER_KEY = 21
# Modes hidden by the vendor (9, 14, 18) have no controls.
EFFECTS = {0: 'Off', 1: 'Solid', 2: 'Breathing', 3: 'Rainbow', 4: 'Flash', 5: 'Raindrops',
           6: 'Rainbow wheel', 7: 'Ripples', 8: 'Twinkle', 10: 'Snake', 11: 'Neon stream',
           12: 'Reactive', 13: 'Sine wave', 15: 'Windmill', 16: 'Waterfall', 17: 'Blossom',
           PER_KEY: 'Per-key colours'}
COLOUR = EFFECTS.keys() - {0, 3, 15, 16, 17, PER_KEY}
PLANE = 126
# LED addresses, not HID keycodes. Column-major with gaps for wide keys.
ROWS = ((0, *range(12, 79, 6)), tuple(range(1, 86, 6)), tuple(range(2, 87, 6)),
        (*range(3, 70, 6), 81, 87), (*range(4, 71, 6), 82, 88),
        (5, 11, 17, 35, 53, 59, 77, 83, 89))
LEDS = frozenset(i for row in ROWS for i in row)
_MARK = b'\x5a\xa5'
_LENGTH = {0x82: 6, 0x84: 128, 0x8a: 512, 0x86: PLANE * 3}


class Invalid(OSError):
    """Unrecognised or inconsistent reply. Do not send a guessed configuration."""


def candidate(interface) -> bool:
    return (interface.vid, interface.pid, interface.usage_page, interface.usage,
            interface.report_feature) == (VID, PID, 0xff00, 1, 520) and '&mi_01' in interface.path.lower()


def _header(command: int) -> bytes:
    length = _LENGTH[command | 0x80]
    return bytes((6, command, int(command == 0x82), 0, 1, 0, length & 255, length >> 8))


def _read(port, command: int) -> bytes:
    length = _LENGTH[command]
    header = _header(command)
    time.sleep(0.020)
    port.set_feature(header.ljust(520, b'\0'))
    time.sleep(0.020)
    reply = port.get_feature(6)
    if len(reply) != 520 or reply[:8] != header:
        raise Invalid('The keyboard returned an unexpected report.')
    return reply[8:8 + length]


def identify(port) -> str | None:
    return MODELS.get(_read(port, 0x82))


def check_page(page: bytes) -> bytes:
    if (len(page) != 128 or page[126:] != _MARK or page[56:58] != b'\xff\xff' or page[10] not in EFFECTS
            or page[9] != int(page[10] == PER_KEY)):
        raise Invalid('The keyboard returned unrecognised lighting settings.')
    return page


def check_palette(palette: bytes) -> bytes:
    if len(palette) != 512 or palette[506:508] != _MARK:
        raise Invalid('The keyboard returned an invalid colour table.')
    return palette


def _write(port, command: int, data: bytes) -> None:
    if command not in (4, 6, 10) or len(data) != _LENGTH[command | 0x80]:
        raise ValueError('Invalid lighting command')
    port.set_feature((_header(command) + data).ljust(520, b'\0'))


@dataclass(frozen=True)
class Lighting:
    effect: int
    brightness: int = 0
    speed: int = 0
    multicolour: bool = False
    rgb: tuple = ()
    keys: bytes | None = None


@dataclass(frozen=True)
class Snapshot:
    model: str
    page: bytes
    palette: bytes
    keys: bytes | None
    wireless: bool = False

    def lighting(self, effect: int) -> Lighting:
        if effect == 0:
            return Lighting(0)
        if effect == PER_KEY:
            return Lighting(effect, keys=self.keys)
        offset = 58 + (effect - 1) * 2
        level, options = self.page[offset:offset + 2]
        speed, slot = divmod(options, 16)
        if level > 9 or speed > 4 or slot > 7:
            raise Invalid('The effect has unsupported settings.')
        start = effect * 21 + (0 if slot == 7 else slot * 3)
        return Lighting(effect, level, speed, slot == 7, tuple(self.palette[start:start + 3]))

    @property
    def current(self) -> Lighting:
        return self.lighting(self.page[10])


def read(port, model: str) -> Snapshot:
    page = check_page(_read(port, 0x84))
    palette = check_palette(_read(port, 0x8a))
    try:
        keys = _read(port, 0x86)
        # Some firmware does not return the custom layout. Never substitute a blank one.
        if not any(keys) or any(value and i % PLANE not in LEDS for i, value in enumerate(keys)):
            keys = None
    except OSError:
        keys = None
    snapshot = Snapshot(model, page, palette, keys)
    for effect in EFFECTS:
        snapshot.lighting(effect)
    return snapshot


def edit(original: Snapshot, wanted: Lighting) -> Snapshot:
    effect = wanted.effect
    if effect not in EFFECTS:
        raise ValueError('Unsupported effect')
    page = bytearray(original.page)
    palette = bytearray(original.palette)
    keys = original.keys
    page[9:11] = bytes([int(effect == PER_KEY), effect])
    if effect == PER_KEY:
        if (keys is None or not wanted.keys or not any(wanted.keys) or len(wanted.keys) != PLANE * 3
                or any(v and i % PLANE not in LEDS for i, v in enumerate(wanted.keys))):
            raise ValueError('Invalid per-key colours')
        keys = wanted.keys
        page[11] = 0x20
    elif effect:
        if not (0 <= wanted.brightness <= 9 and 0 <= wanted.speed <= 4):
            raise ValueError('Invalid effect level')
        offset = 58 + (effect - 1) * 2
        page[offset] = wanted.brightness
        speed, slot = divmod(page[offset + 1], 16)
        if not palette and (wanted.rgb or wanted.multicolour != (slot == 7)):
            raise ValueError('Connect by USB to change colours.')
        if effect in COLOUR and palette:
            if wanted.multicolour:
                slot = 7
            elif slot == 7 or wanted.rgb != original.lighting(effect).rgb:
                if len(wanted.rgb) != 3:
                    raise ValueError('Invalid RGB colour')
                slot = 0
                palette[effect * 21:effect * 21 + 3] = bytes(wanted.rgb)
        page[offset + 1] = ((speed if effect == 1 else wanted.speed) << 4) | slot
    return Snapshot(original.model, bytes(page), bytes(palette), keys, original.wireless)


def apply(port, original: Snapshot, wanted: Lighting) -> Snapshot:
    """One explicit Apply. Recheck identity and state on the same handle, then verify the save."""
    if (original.wireless or original.model not in MODELS.values() or identify(port) != original.model
            or read(port, original.model) != original):
        raise Invalid('The keyboard changed. Reload its settings before applying changes.')
    after = edit(original, wanted)
    if after == original:
        return original
    if after.keys != original.keys:
        time.sleep(0.05)
        _write(port, 6, after.keys)
    if after.palette != original.palette:
        time.sleep(0.14)
        _write(port, 10, after.palette)
    time.sleep(0.03)
    if check_page(_read(port, 0x84)) != original.page:
        raise Invalid('The keyboard changed during the save. Reload its settings.')
    time.sleep(0.12)
    _write(port, 4, after.page)
    time.sleep(0.5)
    saved = read(port, original.model)
    if saved != after:
        raise Invalid('Keyglow could not verify the saved lighting. Reload the keyboard.')
    return saved
