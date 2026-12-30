"""The ATK VXE R1 S (NearLink), through its receiver or on its cable.

ATK's 0xFF05 protocol, as mapped by atk-control (github.com/NasirA1991/atk-control, MIT), which
verified this model on both links, and by hw-re-docs (github.com/randalthor17/hw-re-docs) on the
closely related R1 NK.

- Settings travel on the FF05:0001 collection, in 63-byte reports numbered 8. A request is
  [checksum, 72, size, 0, target, command, length, values...]: target 0 is the device on the
  cable, 1 the mouse behind a receiver; size and length are fixed for each command.
- An answer is [72, status, x, 0, command, length, payload...]. Bytes past the payload are left
  over from older answers. [checksum, 73, ...] is the mouse's own news: its DPI button was pressed.
- Several ATK mice share the receiver's USB id, so the mouse is asked what it is before each read
  and each write, and any other model is left alone.
- A write takes effect at once in the active profile, and the mouse keeps it.
- The mouse has no lighting. Its stages carry colours that nothing shows: they are kept as found.
"""

from __future__ import annotations

import threading
import time

from . import hid, lamzu

VID, RECEIVER, CABLE = 0x373B, 0x1216, 0x124D
REPORT = 8
_LIMITS = dict(dpi_max=15000, polling=(125, 250, 500, 1000), lod=(1.0, 2.0),
               sleep=(30, 60, 120, 180, 300, 600, 1200, 1800), hyper=False,
               dpi_min=200, debounce=(1, 20), colours=False)
MODELS = {RECEIVER: lamzu.Model('ATK VXE R1 S', wireless=True, **_LIMITS),
          CABLE: lamzu.Model('ATK VXE R1 S', wireless=False, **_LIMITS)}
IDENTITY = (2, 9)                       # the R1 S: maker's and model's number
UNKNOWN = lamzu.Model('ATK', wireless=True, **_LIMITS)      # behind the receiver, not yet asked

# command: (size, length)
IDENTIFY, BATTERY, CHARGING, CONFIG, MEMORY = 0x4A, 0x07, 0x0F, 0x09, 0x17
RATE, STAGE, LOD, DEBOUNCE, SLEEP = 0x01, 0x02, 0x03, 0x16, 0x15
SWITCHES = {'motion_sync': (0x0D, 6), 'angle_snap': (0x0B, 7), 'ripple': (0x0C, 8)}   # command, place in CONFIG
_SIZES = {IDENTIFY: (8, 6), BATTERY: (2, 1), CHARGING: (2, 1), CONFIG: (20, 18), MEMORY: (10, 13),
          RATE: (3, 1), STAGE: (12, 10), LOD: (4, 2), DEBOUNCE: (3, 1), SLEEP: (5, 2),
          0x0D: (3, 1), 0x0B: (3, 1), 0x0C: (3, 1)}
_CODE_RATE = {0: 1000, 1: 500, 2: 250, 3: 125}
_RATE_CODE = {hz: code for code, hz in _CODE_RATE.items()}
TABLE, SLOTS, CHUNK = 1, 8, 10          # the DPI table's address, its stages, bytes in one read


class Unsupported(lamzu.MouseError):
    """A different ATK mouse answers behind the receiver."""


def frame(command: int, values: bytes, target: int) -> bytes:
    size, length = _SIZES[command]
    body = (bytes([0x72, size, 0, target, command, length]) + values).ljust(62, b'\0')
    return bytes([REPORT, sum(body) & 0xFF]) + body


class Mouse:
    WAIT = 0.5              # s for an answer before asking again; a sleeping mouse gives none
    TRIES = 3

    def __init__(self, device, pid: int):
        self.device = device
        self.pid = pid
        self.model = UNKNOWN if pid == RECEIVER else MODELS[pid]
        self._target = 1 if pid == RECEIVER else 0
        self._lock = threading.Lock()
        self._news = False

    def close(self) -> None:
        self.device.close()

    # ------------------------------------------------------------------ talking

    def _drain(self) -> None:
        """Takes in what the mouse sent on its own, and answers nobody waited for."""
        while True:
            try:
                self._note(self.device.read(1))
            except TimeoutError:
                return

    def _note(self, report: bytes) -> None:
        if len(report) > 2 and report[0] == REPORT and report[2] == 0x73:
            self._news = True

    def moved(self) -> bool:
        """Whether the mouse changed its own settings (its DPI button) since last asked."""
        with self._lock:
            self._drain()
            news, self._news = self._news, False
        return news

    def ask(self, command: int, values: bytes = b'') -> bytes:
        """The answer's payload. MouseError when refused, TimeoutError when none comes."""
        request = frame(command, values, self._target)
        length = _SIZES[command][1]
        # A memory read's answer starts with the address and size asked for; a write's with its values.
        echo = values if command not in (IDENTIFY, BATTERY, CHARGING, CONFIG) else b''
        with self._lock:
            self._drain()
            for _ in range(self.TRIES):
                self.device.write(request)
                end = time.monotonic() + self.WAIT
                while (left := end - time.monotonic()) > 0:
                    try:
                        report = self.device.read(max(1, int(left * 1000)))
                    except TimeoutError:
                        break
                    self._note(report)
                    if len(report) < 7 + length or report[:2] != bytes([REPORT, 0x72]) or report[5] != command:
                        continue
                    if report[2]:
                        raise lamzu.MouseError(f'request {command:#04x} refused ({report[2]:#04x})')
                    payload = report[7:7 + length]
                    if report[6] == length and payload.startswith(echo):
                        return payload
        raise TimeoutError(f'no answer to {command:#04x}')

    # ------------------------------------------------------------------ reading

    def identify(self) -> None:
        answer = self.ask(IDENTIFY, b'\0')
        if (answer[1], int.from_bytes(answer[2:6], 'little')) != IDENTITY:
            raise Unsupported('the mouse is a different ATK model')
        self.model = MODELS[self.pid]

    def battery(self) -> lamzu.Battery | None:
        try:
            return lamzu.Battery(min(self.ask(BATTERY)[0], 100), self.ask(CHARGING)[0] in (1, 0x3B))
        except (lamzu.MouseError, TimeoutError):
            return None

    def _load(self) -> tuple[lamzu.Settings, bytes, bytes]:
        """The settings, with the settings block and the DPI table they were read from."""
        self.identify()
        config = self.ask(CONFIG)
        table = b''
        while len(table) < 2 + 8 * SLOTS:
            place = (TABLE + len(table)).to_bytes(2, 'little')
            table += self.ask(MEMORY, place + bytes([CHUNK]))[3:]
        stages = []
        for i in range(SLOTS):          # the stages in use come first; an unused one holds 0 DPI
            slot = _slot(table, i)
            dpi = int.from_bytes(slot[:2], 'little')
            if not dpi:
                break
            stages.append(lamzu.Stage(dpi, (slot[6], slot[5], slot[4])))
        if table[0] >= len(stages) or not all(s.dpi <= self.model.dpi_max for s in stages):
            raise lamzu.MouseError('the DPI stages could not be understood')
        lod = float(config[5] + 1)
        settings = lamzu.Settings(
            profile=config[0] + 1, stages=tuple(stages), active=table[0], polling=_CODE_RATE.get(config[2]),
            lod=lod if lod in self.model.lod else None, debounce=config[11],
            sleep=int.from_bytes(config[9:11], 'little') or None,
            switches={name: config[place] == 1 for name, (_, place) in SWITCHES.items()})
        return settings, config, table

    def read(self) -> lamzu.Settings:
        return self._load()[0]

    # ------------------------------------------------------------------ writing

    def apply(self, old: lamzu.Settings, new: lamzu.Settings) -> None:
        """Writes what differs between old (as read) and new, then reads it all back."""
        self.check(old, new)
        now, config, table = self._load()
        if now.with_(active=old.active) != old:
            raise lamzu.MouseError('the settings changed on the mouse, try again')
        # The DPI button may have moved the mouse to another stage since old was read: leave it there
        # unless this change is about the stages in use.
        chosen = new.active != old.active or len(new.stages) != len(old.stages)
        active = new.active if chosen else now.active
        todo = []
        for i, stage in enumerate(new.stages):
            slot = _slot(table, i)
            changed = i >= len(now.stages) or stage != now.stages[i]
            if not changed and (i != active or active == now.active):
                continue
            x, y = slot[:2], slot[2:4]
            if i >= len(now.stages) or stage.dpi != now.stages[i].dpi:
                if i < len(now.stages) and x != y:
                    raise ValueError('set the same X and Y DPI in ATK HUB first')
                x = y = stage.dpi.to_bytes(2, 'little')
            todo.append((STAGE, bytes([i]) + x + y + bytes(reversed(stage.color)) + bytes([0, i == active])))
        for i in reversed(range(len(new.stages), len(now.stages))):
            todo.append((STAGE, bytes([i]) + bytes(9)))
        if new.polling != now.polling:
            todo.append((RATE, bytes([_RATE_CODE[new.polling]])))
        if new.lod != now.lod:
            todo.append((LOD, bytes([config[3], int(new.lod) - 1])))     # the first byte as found: its use is unknown
        if new.debounce != now.debounce:
            todo.append((DEBOUNCE, bytes([new.debounce])))
        if new.sleep != now.sleep:
            todo.append((SLEEP, new.sleep.to_bytes(2, 'little')))
        for name, on in new.switches.items():
            if on != now.switches[name]:
                todo.append((SWITCHES[name][0], bytes([on])))
        for request in todo:
            self.ask(*request)
        held = self.read()
        if held.with_(active=active) != new.with_(active=active):
            raise lamzu.MouseError('the saved settings could not be verified')
        if held.active != new.active:
            self._news = True           # the page shows another stage than the one in use

    def check(self, old: lamzu.Settings, new: lamzu.Settings) -> None:
        """Refuses a value the mouse does not offer. One it already holds may stay."""
        model = self.model
        if not 1 <= len(new.stages) <= max(5, len(old.stages)) or not 0 <= new.active < len(new.stages):
            raise ValueError('one to five DPI stages')
        kept = {s.dpi for s in old.stages}
        if not all(s.dpi in kept or model.dpi_min <= s.dpi <= model.dpi_max and s.dpi % 50 == 0 for s in new.stages):
            raise ValueError(f'choose a DPI value from {model.dpi_min} to {model.dpi_max} in steps of 50')
        low, high = model.debounce
        for name, fine in (('polling', new.polling in model.polling), ('lod', new.lod in model.lod),
                           ('sleep', new.sleep in model.sleep),
                           ('debounce', new.debounce is not None and low <= new.debounce <= high)):
            if getattr(new, name) != getattr(old, name) and not fine:
                raise ValueError(f'the mouse does not offer this {name} value')


def _slot(table: bytes, i: int) -> bytes:
    return table[2 + 8 * i:10 + 8 * i]


def open_first() -> Mouse | None:
    """The mouse on its cable, else its receiver: on the cable, the receiver has nobody to ask."""
    for pid in (CABLE, RECEIVER):
        for interface in hid.interfaces(VID, pid):
            if (interface.usage_page, interface.usage, interface.report_in, interface.report_out) == (0xFF05, 1, 64, 64):
                try:
                    return Mouse(hid.Device(interface, numbered=True), pid)
                except OSError:
                    continue
    return None
