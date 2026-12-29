"""Endgame Gear OP1 RGB (wired, OT). Discovery only touches HID descriptors.

The offline decoder below is for validating captures. No device commands, including
the session handshake, are enabled. See README for the source and validation limits.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import struct

from . import hid
from .otcapture import BLOCKS as _BLOCKS

VID, PID = 0x3367, 0x1905
NAME = 'Endgame Gear OP1 RGB'
WINDOWS_SIZE = 65
_SIGNATURE = (VID, PID, 0xFFA1, 0x00A5, WINDOWS_SIZE)


def matches(port: hid.Interface) -> bool:
    return (port.vid, port.pid, port.usage_page, port.usage, port.report_feature) == _SIGNATURE


def detected() -> bool:
    # hid.interfaces reads descriptors without requesting GENERIC_WRITE or opening
    # a settings channel. An unsolicited GetFeature is not a profile response.
    return any(matches(port) for port in hid.interfaces(VID, PID))


# Legacy captures with independently correlated packet IDs only.
_RESPONSE = 21


@dataclass(frozen=True)
class Profile:
    """Raw observations only. Slots are not necessarily enabled CPI stages."""
    cpi: tuple[int, ...]
    cpi_y: tuple[int, ...]
    flags: int
    cpi_index: int
    polling_index: int
    lod_raw: int
    angle_raw: int
    jitter_raw: int


def decode_capture(replies: Mapping[int, bytes], *, profile: int,
                   expected_ids: Mapping[int, int]) -> Profile:
    """Check a complete, correlated set of Windows reports offline.

    Require independent request IDs for this capture. Anonymous, repeated or
    uncorrelated packets cannot establish freshness. Do not use for live UI.
    """
    if replies.keys() != _BLOCKS.keys() or expected_ids.keys() != _BLOCKS.keys():
        raise ValueError('Incomplete or unexpected OT profile blocks')
    if len(set(expected_ids.values())) != len(_BLOCKS):
        raise ValueError('Ambiguous OT packet IDs')
    data = bytearray(118)
    for block, (offset, count) in _BLOCKS.items():
        report = replies[block]
        # Windows includes the zero report ID. Command, packet ID, payload
        # start at 2, 3, 4. Never strip another byte or pad short captures.
        if (len(report) != WINDOWS_SIZE or report[0] != 0 or report[2] != _RESPONSE
                or report[3] != expected_ids[block] or report[4] != block or report[5] != profile):
            raise ValueError('Unmatched OT profile report')
        if block and report[5:8] != data[1:4]:
            raise ValueError('Inconsistent OT profile headers')
        start = 8 if block else 4
        data[offset:offset + count] = report[start:start + count]

    x = struct.unpack_from('<4H', data, 4)
    y = struct.unpack_from('<4H', data, 103)
    index, polling = data[16] & 0x7f, data[17]
    if index >= 4 or polling >= 4 or not x[index] or any(v > 26000 for v in x + y):
        raise ValueError('Invalid OT profile data')
    return Profile(x, y, struct.unpack_from('<I', data, 12)[0], index, polling,
                   data[23], data[25], data[26])
