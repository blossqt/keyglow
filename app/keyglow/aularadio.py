"""AULA F75 2.4 GHz lighting. Receiver IDs are shared, not proof of a keyboard model.

20-byte report layout and acknowledgements checked against Godera3/peripheral-toolkit,
keyboard/wireless/brightness_change.pcapng. The last read packet can have nonzero padding.
No receiver pairing, firmware, macros, key assignments or wireless per-key commands.
"""
from __future__ import annotations

import time

from . import aula

VID, PID = 0x3554, 0xfa09
REPORT = 0x13
NAME = 'F75 receiver'
_LENGTHS = {0x44: 128, 0x49: 512}


def candidate(interface) -> bool:
    return (interface.vid, interface.pid, interface.usage_page, interface.usage, interface.report_in,
            interface.report_out, interface.report_feature) == (VID, PID, 0xff02, 2, 20, 20, 0)


def _check_port(port):
    if not candidate(port.interface) or not port.supports_io_report(REPORT):
        raise aula.Invalid('This receiver does not have the expected lighting channel.')


def _packet(command, count=1, index=0, data=b''):
    body = bytes((REPORT, command, count, index, len(data))) + data.ljust(14, b'\0')
    return body + bytes([sum(body) & 255])


def _reply(port, timeout_ms):
    """The next report about the lighting. The receiver also sends reports of its own, such as one
    about 0.6 s after a save, which can land between the parts of a reply."""
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        left = int((deadline - time.monotonic()) * 1000)
        if left <= 0:
            raise TimeoutError('The receiver did not answer.')
        packet = port.read(timeout_ms=left)
        # Damaged reports and those of the lighting commands (their errors too) are for the caller to judge.
        if (len(packet) == 20 and packet[0] == REPORT and packet[1] & 0x3f not in (4, 9)
                and sum(packet[:19]) & 255 == packet[19]):
            continue
        return packet


def _region(port, command):
    length = _LENGTHS[command]
    count = (length + 13) // 14
    port.flush()
    port.write(_packet(command), timeout_ms=500)
    data = bytearray()
    deadline = time.monotonic() + 2
    for index in range(count):
        left = int((deadline - time.monotonic()) * 1000)
        if left <= 0:
            raise TimeoutError('The receiver did not finish sending its settings.')
        packet = _reply(port, left)
        size = min(14, length - len(data))
        if (len(packet) != 20 or packet[:5] != bytes((REPORT, command, count, index, size))
                or (sum(packet[:19]) & 255) != packet[19]):
            raise aula.Invalid('The receiver returned an invalid reply. Reload the lighting.')
        data.extend(packet[5:5 + size])
    return bytes(data)


def _settings(port):
    page = aula.check_page(_region(port, 0x44))
    snapshot = aula.Snapshot(NAME, page, b'', None, wireless=True)
    for effect in aula.EFFECTS:
        snapshot.lighting(effect)
    return page


def read(port, *, colours=True):
    _check_port(port)
    page = _settings(port)
    palette = b''
    if colours:
        try:
            palette = aula.check_palette(_region(port, 0x49))
        except OSError:
            # Some receivers only answer the settings request. Preserve their colour slots.
            pass
    return aula.Snapshot(NAME, page, palette, None, wireless=True)


def _send(port, command, data):
    if command == 4:
        aula.check_page(data)
    elif command == 9:
        aula.check_palette(data)
    else:
        raise ValueError('Unsupported receiver command.')
    count = (len(data) + 13) // 14
    port.flush()
    for index in range(count):
        chunk = data[index * 14:index * 14 + 14]
        packet = _packet(command, count, index, chunk)
        port.write(packet, timeout_ms=500)
        # The receiver echoes each whole packet. A lost ACK may mean the write succeeded.
        # Never retry or proceed to the next packet in that case.
        if _reply(port, 750) != packet:
            raise aula.Invalid('The receiver did not confirm the change. Reload the lighting.')
        time.sleep(0.01)


def apply(port, original: aula.Snapshot, wanted: aula.Lighting) -> aula.Snapshot:
    """Explicit save only. Use the same receiver handle and reject any stale page."""
    if (not original.wireless or original.model != NAME or original.keys is not None
            or wanted.keys is not None or wanted.effect == aula.PER_KEY):
        raise ValueError('Connect the F75 by USB to edit per-key colours.')
    colours = bool(original.palette)
    if read(port, colours=colours) != original:
        raise aula.Invalid('The keyboard changed. Reload its settings before applying changes.')
    after = aula.edit(original, wanted)
    if after == original:
        return original
    if after.palette != original.palette:
        time.sleep(0.14)
        _send(port, 9, after.palette)
        time.sleep(0.05)
        if _settings(port) != original.page:
            raise aula.Invalid('The keyboard changed during the save. Reload its settings.')
    time.sleep(0.17)
    _send(port, 4, after.page)
    time.sleep(0.5)
    saved = read(port, colours=colours)
    if saved != after:
        raise aula.Invalid('Could not verify the saved lighting. Reload the keyboard.')
    return saved
