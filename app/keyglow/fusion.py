"""GIGABYTE B650M GAMING PLUS WIFI, RGB Fusion 2 USB (ITE IT5702).

The board manual lists one analogue header, LED_C. OpenRGB's layout 13 assigns it
to LED2. Only stage and apply that output. No raw streaming, flash or calibration.
"""

from __future__ import annotations

import struct
import winreg
from dataclasses import dataclass

from . import hid, pc

MODEL = 'B650M GAMING PLUS WIFI'
VID, PID = 0x048D, 0x5702
PAGE, REPORT_ID, SIZE = 0xFF89, 0xCC, 64
CHANNEL = 1  # LED2, zero-based
MASK = 1 << CHANNEL
EFFECTS = {pc.BOARD_SOLID: 1, pc.BOARD_BREATHING: 2, pc.BOARD_FLASH: 3, pc.BOARD_CYCLE: 4}


@dataclass(frozen=True)
class Zone:
    brand = 'GIGABYTE RGB Fusion'
    name = f'{MODEL} · LED_C (12 V RGB)'


def supports(vendor: str, product: str) -> bool:
    vendor = vendor.strip().casefold().rstrip('.')
    return (vendor in ('gigabyte', 'gigabyte technology co., ltd') and
            ' '.join(product.upper().split()) == MODEL)


def supported_board() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\BIOS') as key:
            return supports(winreg.QueryValueEx(key, 'BaseBoardManufacturer')[0],
                            winreg.QueryValueEx(key, 'BaseBoardProduct')[0])
    except OSError:
        return False


def find() -> Board | None:
    """Match both SMBIOS and the lighting collection. Do not probe a shared PID with writes."""
    if not supported_board():
        return None
    matches = [i for i in hid.interfaces(VID, PID)
               if (i.usage_page, i.usage, i.report_feature) == (PAGE, REPORT_ID, SIZE)]
    if len(matches) != 1:
        return None
    return Board(hid.Device(matches[0], numbered=True))


def nearest(effect: int) -> int:
    # One analogue colour at a time. A synced rainbow can cycle through its colours.
    if effect in (pc.BOARD_RAINBOW, pc.BOARD_RANDOM, pc.BOARD_NEON):
        return pc.BOARD_CYCLE
    return effect if effect in EFFECTS else pc.BOARD_SOLID


def report(part: pc.Part) -> bytes:
    """A numbered HID feature report. The IT5702 supplies the timing and brightness."""
    data = bytearray(SIZE)
    data[:3] = REPORT_ID, 0x20 + CHANNEL, MASK
    level = min(255, max(0, part.bright))
    if not part.on or not level:
        data[11] = 1  # static black
        return bytes(data)
    mode = EFFECTS[nearest(part.effect)]
    data[11] = mode
    # Pulse has a smaller usable brightness range than the other effects.
    data[12] = max(1, round(level * 100 / 255)) if mode == 2 else level
    if mode != 4:
        data[14:17] = bytes(reversed(part.a))  # BGR
    slow = 255 - min(255, max(0, part.speed))
    if mode == 2:
        fade = 400 + slow * 1200 // 255
        struct.pack_into('<3H', data, 22, fade, fade, 200)
    elif mode == 3:
        struct.pack_into('<3H', data, 22, 100, 100, 700 + slow * 1800 // 255)
        data[31:33] = 1, 1
    elif mode == 4:
        period = 460 + slow * 940 // 255
        struct.pack_into('<2H', data, 22, period, period - 100)
        data[30] = 7
    return bytes(data)


class Board:
    zones = (Zone(),)

    def __init__(self, device):
        self.device = device

    def apply(self, part: pc.Part) -> None:
        self.device.set_feature(report(part))
        self.device.set_feature(bytes((REPORT_ID, 0x28, MASK)).ljust(SIZE, b'\0'))

    def close(self) -> None:
        self.device.close()
