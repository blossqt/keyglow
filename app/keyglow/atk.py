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
- A write takes effect at once in the active profile, and the mouse keeps it. It holds four
  profiles, each with settings and macros of its own: everything read and written is the active one's.
- A light on the underside shows the colour of the stage in use.
- Everything is read from the mouse's memory: the settings from 0x0000, then a 430-byte macro slot
  for each button from 0x0071.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace

from . import hid, lamzu, mousekeys

VID, RECEIVER, CABLE = 0x373B, 0x1216, 0x124D
REPORT = 8
_LIMITS = dict(dpi_max=15000, polling=(125, 250, 500, 1000), lod=(1.0, 2.0),
               sleep=(30, 60, 120, 180, 300, 600, 1200, 1800), hyper=True,
               dpi_min=200, debounce=(1, 20), colours=True, stages=8, profiles=4,
               buttons=('Left button', 'Right button', 'Wheel button', 'Back button', 'Forward button', 'DPI button'))
MODELS = {RECEIVER: lamzu.Model('ATK VXE R1 S', wireless=True, **_LIMITS),
          CABLE: lamzu.Model('ATK VXE R1 S', wireless=False, **_LIMITS)}
IDENTITY = (2, 9)                       # the R1 S: maker's and model's number
UNKNOWN = lamzu.Model('ATK', wireless=True, **_LIMITS)      # behind the receiver, not yet asked

# command: (size, length)
IDENTIFY, BATTERY, CHARGING, MEMORY = 0x4A, 0x07, 0x0F, 0x17
RATE, STAGE, LOD, DEBOUNCE, SLEEP = 0x01, 0x02, 0x03, 0x16, 0x15
BUTTON, MACRO, PROFILE, LIGHT = 0x05, 0x06, 0x0A, 0x14
# name: (command, address in memory, the value that means on)
SWITCHES = {'motion_sync': (0x0D, 0x47, 1), 'angle_snap': (0x0B, 0x48, 1), 'ripple': (0x0C, 0x49, 1),
            'hyper': (0x1F, 0x4A, 4)}   # Competition Mode: the sensor's mode
_SIZES = {IDENTIFY: (8, 6), BATTERY: (2, 1), CHARGING: (2, 1), MEMORY: (10, 13),
          RATE: (3, 1), STAGE: (12, 10), LOD: (4, 2), DEBOUNCE: (3, 1), SLEEP: (5, 2),
          BUTTON: (8, 5), MACRO: (14, 11), PROFILE: (3, 1), LIGHT: (6, 3),
          0x0D: (3, 1), 0x0B: (3, 1), 0x0C: (3, 1), 0x1F: (3, 1)}
_CODE_RATE = {0: 1000, 1: 500, 2: 250, 3: 125}
_RATE_CODE = {hz: code for code, hz in _CODE_RATE.items()}
_CODE_LIGHT = {0: 'off', 1: 'breathing', 2: 'steady'}
_LIGHT_CODE = {mode: code for code, mode in _CODE_LIGHT.items()}
_LIGHT_SPEEDS = (10, 15, 20)
CHUNK, SETTINGS_SIZE = 10, 0x78         # bytes in one read, and of the settings at the start of memory
BUTTONS = 0x52                          # where the six five-byte button entries start
MACROS, SLOT, FOOTER = 0x71, 430, 422   # the macro slots, the size of one, and its action count's place

_DEFAULTS = ('left', 'right', 'middle', 'back', 'forward', 'dpi_cycle')      # each button's own job
_CLICKS = _DEFAULTS[:5]                 # in the order of the mouse's own numbers for them
_CLASS_JOB = {10: 'dpi_cycle', 11: 'dpi_up', 12: 'dpi_down', 13: 'scroll_up', 14: 'scroll_down',
              15: 'scroll_left', 16: 'scroll_right', 17: 'profile_previous', 18: 'profile_2', 19: 'profile_3',
              20: 'profile_4', 21: 'profile_next', 255: 'off'}
_JOB_CLASS = {job: code for code, job in _CLASS_JOB.items()}
_START_REPEAT = {1: 'hold', 2: 'any', 3: 'toggle', 4: 'loop'}
_REPEAT_START = {repeat: start for start, repeat in _START_REPEAT.items()}
_USAGES = mousekeys.KEYS.keys() | mousekeys.MODIFIER_USAGES.keys()
_WHEEL = {1: 0x01, -1: 0xFF}


class Unsupported(lamzu.MouseError):
    """A different ATK mouse answers behind the receiver."""


def frame(command: int, values: bytes, target: int) -> bytes:
    size, length = _SIZES[command]
    body = (bytes([0x72, size, 0, target, command, length]) + values).ljust(62, b'\0')
    return bytes([REPORT, sum(body) & 0xFF]) + body


class Mouse:
    WAIT = 0.5              # s for an answer before asking again; a sleeping mouse gives none
    TRIES = 3
    MACRO_GAP = 0.02        # s between the steps of a macro being written

    def __init__(self, device, pid: int):
        self.device = device
        self.pid = pid
        self.model = UNKNOWN if pid == RECEIVER else MODELS[pid]
        self._target = 1 if pid == RECEIVER else 0
        self._lock = threading.Lock()
        self._news = False
        self._switched = False          # the mouse said it moved to another profile
        self._astray = False            # the last load found the mouse on no stage in use
        self._slots: dict[int, tuple] = {}      # button: (profile, entry, footer, macro) as last read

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
            if len(report) > 3 and report[3] == 2:
                self._switched = True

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
        # (A button write's goes on with a 01, past the length: it is not compared.)
        echo = values if command not in (IDENTIFY, BATTERY, CHARGING) else b''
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

    def _memory(self, at: int, size: int) -> bytes:
        data = b''
        while len(data) < size:
            count = min(CHUNK, size - len(data))
            data += self.ask(MEMORY, (at + len(data)).to_bytes(2, 'little') + bytes([count]))[3:3 + count]
        return data

    def _load(self, trust: bool | None = None) -> tuple[lamzu.Settings, bytes]:
        """The settings, with the memory they were read from. Macro slots are slow to read, so one
        read before may stand: if its button and footer are as they were (trust False), or its
        button alone (trust True, for slots nothing has written since)."""
        self.identify()
        memory = self._memory(0, SETTINGS_SIZE)
        stages = []
        for i in range(self.model.stages):      # the stages in use come first; an unused one holds 0 DPI
            slot = _stage(memory, i)
            dpi = int.from_bytes(slot[:2], 'little')
            if not dpi:
                break
            stages.append(lamzu.Stage(dpi, (slot[6], slot[5], slot[4])))
        if not stages or not all(s.dpi <= self.model.dpi_max for s in stages):
            raise lamzu.MouseError('the DPI stages could not be understood')
        if memory[0] >= self.model.profiles:
            raise lamzu.MouseError('the profile could not be understood')
        # A removal cut short can leave the mouse past the last stage: the next write puts it back.
        self._astray = memory[1] >= len(stages)
        lod = float(memory[0x46] + 1)
        mode = _CODE_LIGHT.get(memory[0x4C])
        settings = lamzu.Settings(
            profile=memory[0] + 1, stages=tuple(stages), active=0 if self._astray else memory[1],
            polling=_CODE_RATE.get(memory[0x43]), lod=lod if lod in self.model.lod else None, debounce=memory[0x51],
            sleep=int.from_bytes(memory[0x4F:0x51], 'little') or None,
            switches={name: memory[at] == on for name, (_, at, on) in SWITCHES.items()},
            light=None if mode is None else lamzu.Light(mode, memory[0x4D], memory[0x4E]),
            buttons=tuple(self._button(memory, i, trust) for i in range(len(_DEFAULTS))))
        return settings, memory

    def _button(self, memory: bytes, index: int, trust: bool | None) -> mousekeys.Button:
        entry = _entry(memory[BUTTONS:], index)
        kind, modifiers, value, key, second = entry
        if kind == 0:
            return mousekeys.Button(_DEFAULTS[index])
        if kind == 1 and value < len(_CLICKS):
            return mousekeys.Button(_CLICKS[value])
        if kind == 3 and not second:
            return mousekeys.Button('keys', modifiers=modifiers, key=key)
        if kind == 4 and (macro := self._macro(memory[0], index, entry, trust)):
            return mousekeys.Button('macro', macro=macro)
        if kind == 5:
            return mousekeys.Button('fire', count=value, interval=int.from_bytes(entry[3:], 'little'))
        if kind in _CLASS_JOB:
            return mousekeys.Button(_CLASS_JOB[kind])
        return mousekeys.Button('other', raw=bytes(entry))

    def _macro(self, profile: int, index: int, entry: bytes, trust: bool | None) -> mousekeys.Macro | None:
        """The macro in a button's slot, or None if it cannot be understood."""
        seen = self._slots.get(index)
        if trust is None or seen and seen[:2] != (profile, entry):
            seen = None
        if seen and trust:
            return seen[3]
        at = MACROS + SLOT * index
        footer = self._memory(at + FOOTER, 2)
        if seen and seen[2] == footer:
            return seen[3]
        macro = self._actions(at, footer[1] - 1)
        self._slots[index] = profile, entry, footer, macro
        return macro

    def _actions(self, at: int, count: int) -> mousekeys.Macro | None:
        if not 1 <= count <= mousekeys.ACTIONS_MAX:
            return None
        # One record past the count: anything there is left of a write that was cut off.
        data = self._memory(at, 2 + 6 * min(count + 1, mousekeys.ACTIONS_MAX))
        if any(data[2 + 6 * count:]):
            return None
        repeat = _START_REPEAT.get(data[0])
        times = data[1] if repeat == 'loop' else 1     # otherwise left over from an older macro
        actions = []
        for place in range(2, 2 + 6 * count, 6):
            record = data[place:place + 6]
            if record == bytes(6):
                break
            action = _action(record)
            if action is None:
                return None
            actions.append(action)
        if not (repeat and times and actions):
            return None
        return mousekeys.Macro(tuple(actions), repeat, times)

    def read(self) -> lamzu.Settings:
        return self._load()[0]

    # ------------------------------------------------------------------ writing

    def apply(self, old: lamzu.Settings, new: lamzu.Settings) -> lamzu.Settings:
        """Writes what differs between old (as read) and new, then reads it all back and returns it.
        A change of profile is made alone: the other profile holds settings of its own."""
        self.check(old, new)
        if new.profile != old.profile:
            self.identify()
            self.ask(PROFILE, bytes([new.profile - 1]))
            held = self.read()
            if held.profile != new.profile:
                raise lamzu.MouseError('the profile could not be changed')
            return held
        with self._lock:
            self._drain()
            self._switched = False
        now, memory = self._load(trust=False)
        astray = self._astray
        if now.with_(active=old.active) != old:
            raise lamzu.MouseError('the settings changed on the mouse, try again')
        new = new.with_(buttons=tuple(map(_tidy, new.buttons)))
        # The DPI button may have moved the mouse to another stage since old was read: leave it there
        # unless this change is about the stages in use.
        chosen = new.active != old.active or len(new.stages) != len(old.stages)
        active = new.active if chosen else now.active
        removing = len(new.stages) < len(now.stages)
        todo = []
        for i, stage in enumerate(new.stages):
            changed = i >= len(now.stages) or stage != now.stages[i]
            select = i == active and (active != now.active or astray)
            if (changed or select) and not (removing and i == active):
                todo.append((STAGE, _stage_write(memory, now, i, stage, i == active)))
        if removing:            # the mouse is put on a stage that stays just before the others go
            selection = (STAGE, _stage_write(memory, now, active, new.stages[active], True))
            todo.append(selection)
            todo += [(STAGE, bytes([i]) + bytes(9)) for i in reversed(range(len(new.stages), len(now.stages)))]
        if new.polling != now.polling:
            todo.append((RATE, bytes([_RATE_CODE[new.polling]])))
        if new.lod != now.lod:
            todo.append((LOD, bytes([memory[0x45], int(new.lod) - 1])))  # the first byte as found: its use is unknown
        if new.debounce != now.debounce:
            todo.append((DEBOUNCE, bytes([new.debounce])))
        if new.sleep != now.sleep:
            todo.append((SLEEP, new.sleep.to_bytes(2, 'little')))
        for name, on in new.switches.items():
            if on != now.switches[name]:
                command, _, value = SWITCHES[name]
                todo.append((command, bytes([value if on else 0])))
        if new.light != now.light:
            todo.append((LIGHT, bytes([_LIGHT_CODE[new.light.mode], new.light.brightness, new.light.speed])))
        # Buttons becoming a left click go first, so there is one at every moment.
        for i in sorted(range(len(new.buttons)), key=lambda i: new.buttons[i].kind != 'left'):
            job, before = new.buttons[i], now.buttons[i]
            if job == before:
                continue
            if job.kind == 'macro' and (before.kind == 'macro' or before.raw[:1] == b'\x04'):
                # Off while its slot is rewritten: a write cut short must not leave half a macro bound.
                todo.append((BUTTON, bytes([i, _JOB_CLASS['off'], 0, 0, 0])))
            todo += _button_writes(i, job)
        had_left = any(button.kind == 'left' for button in now.buttons)
        follow = None if chosen or astray else active       # a stage the DPI button may leave meanwhile
        wrote_job = False
        try:
            for n, (command, values) in enumerate(todo):
                job = command == BUTTON or command == MACRO and not values[1]
                selects = command == STAGE and values[0] == follow and values[-1]
                if job and now.buttons[values[0]].kind == 'left' and not _keeps_left(command, values):
                    entries = self._memory(BUTTONS, 5 * len(_DEFAULTS))
                    if not any(_is_left(i, _entry(entries, i)) for i in range(len(_DEFAULTS)) if i != values[0]):
                        self._same_profile(now.profile, self._memory(0, 2))     # that may be the reason
                        raise lamzu.MouseError('no other button is a left click, try again')
                head = self._memory(0, 2) if not n or job or selects else None
                self._same_profile(now.profile, head)
                if selects:
                    values = values[:-1] + bytes([head[1] == follow])
                wrote_job = wrote_job or job
                self.ask(command, values)
                if command == MACRO:
                    time.sleep(self.MACRO_GAP)
            if removing and self._memory(1, 1)[0] >= len(new.stages):    # the DPI button, meanwhile
                self._same_profile(now.profile, self._memory(0, 2))
                self.ask(*selection)
        except lamzu.MouseError:
            if wrote_job and had_left:
                self._restore_left()
            raise
        for i, (job, before) in enumerate(zip(new.buttons, now.buttons)):
            if job != before:
                self._slots.pop(i, None)
        held = self._load(trust=True)[0]
        if had_left and self._restore_left():
            raise lamzu.MouseError('no button was left as a left click, so the left button is one again')
        if held.with_(active=active) != new.with_(active=active):
            raise lamzu.MouseError('the saved settings could not be verified')
        return held

    def _same_profile(self, profile: int, head: bytes | None) -> None:
        """Stops a write if the mouse has left the profile it is meant for."""
        with self._lock:
            self._drain()
        if self._switched or head and head[0] != profile - 1:
            self._news = True           # still to be read again
            raise lamzu.MouseError('the profile changed on the mouse, try again')

    def _restore_left(self) -> bool:
        """Gives the left button its own job back if the active profile has no left click."""
        entries = self._memory(BUTTONS, 5 * len(_DEFAULTS))
        if any(_is_left(i, _entry(entries, i)) for i in range(len(_DEFAULTS))):
            return False
        self.ask(BUTTON, bytes(5))
        return True

    def check(self, old: lamzu.Settings, new: lamzu.Settings) -> None:
        """Refuses a value the mouse does not offer. One it already holds may stay."""
        model = self.model
        if new.profile != old.profile:          # nothing else of new is written
            if not 1 <= new.profile <= model.profiles:
                raise ValueError(f'profiles 1 to {model.profiles}')
            return
        if not 1 <= len(new.stages) <= model.stages or not 0 <= new.active < len(new.stages):
            raise ValueError(f'one to {model.stages} DPI stages')
        kept = {s.dpi for s in old.stages}
        if not all(s.dpi in kept or model.dpi_min <= s.dpi <= model.dpi_max and s.dpi % 50 == 0 for s in new.stages):
            raise ValueError(f'choose a DPI value from {model.dpi_min} to {model.dpi_max} in steps of 50')
        low, high = model.debounce
        for name, fine in (('polling', new.polling in model.polling), ('lod', new.lod in model.lod),
                           ('sleep', new.sleep in model.sleep),
                           ('debounce', new.debounce is not None and low <= new.debounce <= high)):
            if getattr(new, name) != getattr(old, name) and not fine:
                raise ValueError(f'the mouse does not offer this {name} value')
        light = new.light
        if light != old.light and not (
                light and old.light and light.mode in _LIGHT_CODE and 0 <= light.brightness <= 255
                and light.speed in (*_LIGHT_SPEEDS, old.light.speed)):
            raise ValueError('the mouse does not offer this light setting')
        if new.buttons != old.buttons:
            if len(new.buttons) != len(old.buttons):
                raise ValueError('a job for each button')
            if not any(b.kind == 'left' for b in new.buttons) and any(b.kind == 'left' for b in old.buttons):
                raise ValueError('one button has to stay a left click')
            for i, (before, button) in enumerate(zip(old.buttons, new.buttons)):
                if _tidy(button) != _tidy(before):
                    _button_writes(i, _tidy(button))


def _stage(memory: bytes, i: int) -> bytes:
    return memory[3 + 8 * i:11 + 8 * i]


def _stage_write(memory: bytes, now: lamzu.Settings, i: int, stage: lamzu.Stage, current: bool) -> bytes:
    """The request for stage i. An unchanged DPI keeps X and Y as the mouse has them."""
    slot = _stage(memory, i)
    x, y = slot[:2], slot[2:4]
    if i >= len(now.stages) or stage.dpi != now.stages[i].dpi:
        if i < len(now.stages) and x != y:
            raise ValueError('set the same X and Y DPI in ATK HUB first')
        x = y = stage.dpi.to_bytes(2, 'little')
    return bytes([i]) + x + y + bytes(reversed(stage.color)) + bytes([0, current])


def _entry(entries: bytes, i: int) -> bytes:
    return entries[5 * i:5 * i + 5]


def _is_left(index: int, entry: bytes) -> bool:
    """Whether a stored button entry is a plain left click."""
    return entry[0] == 0 and index == 0 or entry[0] == 1 and entry[2] == 0


def _keeps_left(command: int, values: bytes) -> bool:
    """Whether a button or macro request leaves its button a plain left click."""
    return command == BUTTON and _is_left(values[0], bytes([values[1], 0, values[3], 0, 0]))


def _action(record: bytes) -> mousekeys.Action | None:
    """One stored step of a macro: kind, status, two code bytes, delay."""
    kind, status, code, second = record[:4]
    delay = int.from_bytes(record[4:], 'little')
    if status > 1:
        return None
    down = status == 0
    if kind == 0 and not second and code in _USAGES:
        return mousekeys.Action('key', code, down, delay)
    if kind == 1 and second in ((0,) if down else (0, 0xFF)):
        mask = code if down else code ^ 0xFF            # a release is stored as the mask's complement
        if mask in (1, 2, 4, 8, 16):
            return mousekeys.Action('button', mask.bit_length() - 1, down, delay)
    if kind == 2 and down and not second and code in _WHEEL.values():
        return mousekeys.Action('scroll', 1 if code == 1 else -1, True, delay)
    return None


def _tidy(button: mousekeys.Button) -> mousekeys.Button:
    """The button as it would read back: without what its kind has no use for."""
    if button.kind == 'keys':
        return mousekeys.Button('keys', modifiers=button.modifiers, key=button.key)
    if button.kind == 'fire':
        return mousekeys.Button('fire', count=button.count, interval=button.interval)
    if button.kind == 'macro' and button.macro:
        macro = button.macro
        actions = tuple(replace(a, down=True) if a.kind == 'scroll' else a for a in macro.actions)
        return mousekeys.Button('macro', macro=mousekeys.Macro(
            actions, macro.repeat, macro.count if macro.repeat == 'loop' else 1))
    if button.kind == 'other':
        return button
    return mousekeys.Button(button.kind)


def _button_writes(index: int, button: mousekeys.Button) -> list[tuple[int, bytes]]:
    """The requests that give a button its job. ValueError if the mouse cannot hold it."""
    kind = button.kind
    if kind == 'macro':
        return _macro_writes(index, button.macro)
    if kind == _DEFAULTS[index]:
        values = (0, 0, 0, 0)
    elif kind in _CLICKS:
        values = (1, 0, _CLICKS.index(kind), 0)
    elif kind == 'keys':
        if not (button.modifiers or button.key) or not (0 <= button.modifiers <= 255 and 0 <= button.key <= 255):
            raise ValueError('a keyboard shortcut needs a key or a modifier')
        values = (3, button.modifiers, button.key, 0)
    elif kind == 'fire':
        if not (1 <= button.count <= 255 and 1 <= button.interval <= 65535):
            raise ValueError('rapid fire takes 1 to 255 clicks, 1 to 65535 ms apart')
        values = (5, button.count, *button.interval.to_bytes(2, 'little'))
    elif kind in _JOB_CLASS:
        values = (_JOB_CLASS[kind], 0, 0, 0)
    else:
        raise ValueError('this button job cannot be written')
    return [(BUTTON, bytes([index, *values]))]


def _macro_writes(index: int, macro: mousekeys.Macro | None) -> list[tuple[int, bytes]]:
    """A request for each step of a macro. The last one also binds the button to it."""
    if macro is None or not 1 <= len(macro.actions) <= mousekeys.ACTIONS_MAX:
        raise ValueError(f'a macro has 1 to {mousekeys.ACTIONS_MAX} actions')
    if macro.repeat not in _REPEAT_START or not 1 <= macro.count <= 255:
        raise ValueError('a macro repeats 1 to 255 times, or while a button says so')
    steps, held = [], set()
    for action in macro.actions:
        if action.kind == 'key' and action.code in _USAGES:
            kind, code = 0, action.code
        elif action.kind == 'button' and 0 <= action.code < len(_CLICKS):
            kind, code = 1, 1 << action.code
        elif action.kind == 'scroll' and action.code in _WHEEL:
            kind, code = 2, _WHEEL[action.code]
        else:
            raise ValueError('the macro has an action the mouse does not know')
        if not 0 <= action.delay <= 65535:
            raise ValueError('a macro delay is 0 to 65535 ms')
        down = kind == 2 or action.down
        if kind != 2:
            (held.add if down else held.discard)((kind, code))
        steps.append((kind, not down, code, 0, *action.delay.to_bytes(2, 'little')))
    if held:
        raise ValueError('the macro has to release every key and button it presses')
    start = _REPEAT_START[macro.repeat]
    times = macro.count if macro.repeat == 'loop' else 1
    return [(MACRO, bytes([index, n, *step, n == len(steps) - 1, start, times])) for n, step in enumerate(steps)]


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
