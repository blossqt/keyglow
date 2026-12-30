"""Read saved OP1 RGB exchanges only. This module has no device transport."""
from dataclasses import dataclass
import hashlib
import json
import struct

BLOCKS = {0: (0, 50), 1: (50, 21), 2: (71, 32), 3: (103, 8), 4: (111, 1), 6: (112, 6)}
MAX_BYTES = 128 * 1024
# Match the research session frame without storing or generating a device command.
_SESSION = '4f912b752ef3bb29077a594d9edcf8fad14f7e0aa39d01a1d9f8889687846ffb'


def _require(condition):
    if not condition:
        raise ValueError('Invalid OP1 RGB capture')


def _frame(value):
    _require(isinstance(value, str) and len(value) == 130)
    frame = bytes.fromhex(value)
    _require(len(frame) == 65 and frame[:2] == bytes(2) and frame[3] == 0)
    return frame


def _exchange(records, command, *args):
    record = next(records, None)
    _require(isinstance(record, dict) and set(record) == {'request', 'reads'})
    req = _frame(record['request'])
    if command == 19:
        _require(hashlib.sha256(req).hexdigest() == _SESSION)
    else:
        _require(req[2:] == bytes((command, 0, *args)).ljust(63, b'\0'))
    reads = record['reads']
    _require(isinstance(reads, list) and 1 <= len(reads) <= 10)
    for value in reads[:-1]:
        frame = _frame(value)
        _require(not any(frame) or (command != 19 and frame[2] == 20 and not any(frame[4:])))
    frame = _frame(reads[-1])
    _require(frame[2] in ((17, 21) if command == 17 else (20, 21)))
    _require(command == 19 or any(frame[4:]))
    return frame[4:]


@dataclass(frozen=True)
class Light:
    colour: tuple[int, int, int] | None     # None: off
    brightness: float                       # 0 to 1
    effect: str                             # 'off', 'solid', 'breathing' or 'cycle'


@dataclass(frozen=True)
class Snapshot:
    firmware: str
    active: int
    profiles: tuple[str, ...]
    lighting: tuple[Light | None, ...] = ()     # per profile; None: an unknown effect


def _lighting(data):
    mode, r, g, b, brightness = data[112:117]
    if not int.from_bytes(data[12:16], 'little') & 4096:
        mode = 0
    effect = {0: 'off', 1: 'solid', 2: 'breathing', 4: 'cycle'}.get(mode)
    if effect is None:
        return None
    return Light((r, g, b) if mode else None, min(brightness, 100) / 100, effect)


def _profile(data):
    active = data[16] & 0x7f
    _require(active < 4)
    stages = []
    for i, (x, y) in enumerate(zip(struct.unpack_from('<4H', data, 4),
                                    struct.unpack_from('<4H', data, 103))):
        dx, enabled = divmod(x, 50)
        dy, split = divmod(y, 50)
        _require(not enabled or 1 <= dx <= 520)
        _require(not split or 1 <= dy <= 520)
        _require(i != active or enabled)
        value = f'{dx * 50} × {dy * 50}' if split else str(dx * 50)
        stages.append((value if enabled else 'Off') + (' (active)' if i == active else ''))
    hz = {0: '1000 Hz', 1: '500 Hz', 2: '125 Hz'}.get(data[17], 'Unknown')
    lod = {1: '1 mm', 2: '2 mm'}.get(data[23], 'Unknown')
    flags = int.from_bytes(data[12:16], 'little')
    switches = [(8, 'Angle snapping'), (32, 'Motion Sync Smooth'),
                (64, 'Ripple control'), (32768, 'Slam-click filter')]
    enabled = ', '.join(name for bit, name in switches if flags & bit) or 'None'
    mode, r, g, b, brightness, speed = data[112:]
    _require(speed <= 100)
    effect = {0: 'Off', 1: 'Solid', 2: 'Breathing', 4: 'Cycle'}.get(mode, 'Unknown')
    rgb = 'Enabled' if flags & 4096 else 'Disabled'
    return '\n'.join([f'DPI stages: {", ".join(stages)}', f'Polling rate: {hz}',
                      f'Lift-off distance: {lod}', f'Enabled features: {enabled}',
                      f'RGB: {rgb} · {effect} · #{r:02X}{g:02X}{b:02X}',
                      f'Brightness: {brightness} · Speed: {100 - speed}'])


def read_capture(path):
    """Decode a complete ordered trace. Never infer reply order from packet IDs."""
    with open(path, 'rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    _require(len(raw) <= MAX_BYTES)
    trace = json.loads(raw.decode('utf-8-sig'))
    _require(isinstance(trace, list) and 8 <= len(trace) <= 32)
    records = iter(trace)
    _exchange(records, 19)
    fw = _exchange(records, 17)
    _require(any(fw[:3]) and fw[4] in (0, 1))
    profiles, lighting = [], []
    active = count = None
    for index in range(5):
        data = bytearray(118)
        for block, (offset, size) in BLOCKS.items():
            payload = _exchange(records, 51, block, index)
            if count is None:
                active, count = payload[2:4]
                _require(active < count <= 5)
            _require(payload[1:4] == bytes((index, active, count)))
            start = 4 if block else 0
            data[offset:offset + size] = payload[start:start + size]
        profiles.append(_profile(data))
        lighting.append(_lighting(data))
        if len(profiles) == count:
            break
    _require(len(trace) == 2 + 6 * count)
    return Snapshot('.'.join(map(str, fw[:3])), active, tuple(profiles), tuple(lighting))
