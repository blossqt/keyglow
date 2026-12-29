"""Wired Endgame Gear OP1 8K, original model. Vendor HID feature reports only.

Report layout reference: qsxcv/UnofficialEGGWebConfig, notes/Endgame_8k_Mice_MultiDevice_Protocol.md.
Use a fresh configuration for each edit. Never reset, flash or alter button mappings.
"""

import struct
import time

from . import hid, lamzu

VID, PID = 0x3367, 0x1964
MODEL = lamzu.Model('Endgame Gear OP1 8K', 26000, (1000, 2000, 4000, 8000), (0.7, 1.0, 2.0), (), False, False)
FLAGS = {'angle_snap': 26, 'ripple': 27, 'motion_sync': 28}
CONFIG, COMMAND = 0xA0, 0xA1
SIZE = 1041


def decode(report):
    if len(report) != SIZE or report[:2] != bytes((CONFIG, 1)):
        raise lamzu.MouseError('unexpected configuration response')
    active, count = report[29:31]
    if not 0 <= active < count <= 4 or report[21] not in (1, 2, 4, 8) or report[25] >= len(MODEL.lod):
        raise lamzu.MouseError('unsupported configuration')
    stages = []
    for i in range(count):
        split, x, y = struct.unpack_from('<BHH', report, 51 + 5*i)
        if split not in (0, 1) or not 50 <= x <= MODEL.dpi_max or x % 50:
            raise lamzu.MouseError('unsupported DPI data')
        stages.append(lamzu.Stage(x))
    switches = {k: bool(report[offset]) for k, offset in FLAGS.items() if report[offset] in (0, 1)}
    return lamzu.Settings(0, tuple(stages), active, 8000 // report[21], MODEL.lod[report[25]],
                          None, None, switches)


def update(report, old, new):
    current = decode(report)
    if current != old:
        raise lamzu.MouseError('settings changed on the mouse, try again')
    if new.polling not in MODEL.polling or new.lod not in MODEL.lod:
        raise ValueError('Invalid polling rate or lift-off distance')
    if not 0 <= new.active < len(new.stages) <= 4:
        raise ValueError('Select one to four DPI stages')
    data = bytearray(SIZE)
    data[:2] = bytes((CONFIG, 0x11))
    data[16:1040] = report[16:1040]
    data[21], data[25] = 8000 // new.polling, MODEL.lod.index(new.lod)
    data[29], data[30] = new.active, len(new.stages)
    for i, stage in enumerate(new.stages):
        if i < len(old.stages) and stage.dpi == old.stages[i].dpi:
            continue
        if not 50 <= stage.dpi <= MODEL.dpi_max or stage.dpi % 50:
            raise ValueError('Choose a DPI value from 50 to 26000 in steps of 50')
        offset = 51 + 5*i
        if data[offset] and i < len(old.stages):
            raise ValueError('Disable separate X and Y sensitivity in the OP1 software first')
        struct.pack_into('<BHH', data, offset, 0, stage.dpi, stage.dpi)
    for name in current.switches:
        data[FLAGS[name]] = int(new.switches.get(name, current.switches[name]))
    return bytes(data)


class Mouse:
    model = MODEL

    def __init__(self, device):
        self.device = device

    def close(self):
        self.device.close()

    def battery(self):
        return None

    def _response(self, report_id, length):
        for _ in range(5):
            report = self.device.get_feature(report_id, length)
            if len(report) != length or report[0] != report_id:
                break
            if report[1] == 1:
                return report
            if report[1] != 3:
                break
            time.sleep(0.04)
        raise lamzu.MouseError('unexpected OP1 response')

    def _load(self):
        self.device.set_feature(bytes((COMMAND, 0x12)), length=64)
        time.sleep(0.08)
        return self._response(CONFIG, SIZE)

    def read(self):
        return decode(self._load())

    def apply(self, old, new):
        packet = update(self._load(), old, new)
        self.device.set_feature(packet)
        time.sleep(0.3)
        self._response(COMMAND, 64)
        if self.read() != new:
            raise lamzu.MouseError('the saved settings could not be verified')


class ConnectionError(OSError):
    """The OP1 is present, but its settings interface is unavailable."""


def open_first():
    interfaces = hid.interfaces(VID, PID)
    failure = None
    for interface in interfaces:
        if (interface.vid, interface.pid, interface.usage_page, interface.usage,
                interface.report_feature) != (VID, PID, 0xFF01, 2, SIZE):
            continue
        try:
            return Mouse(hid.Device(interface, numbered=True))
        except OSError as error:
            failure = error
    if failure is not None:
        raise ConnectionError(f'Windows could not open the mouse (error {failure.errno}). '
                              'Close other mouse configuration software and reconnect the mouse.') from failure
    if interfaces:
        raise ConnectionError('The settings interface is unavailable. Connect the mouse directly to a USB port.')
    return None
