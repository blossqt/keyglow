"""The mouse kept in step with the window, from a thread of its own: looked for every few seconds,
read once found, and written to as its page asks: the newest settings wish, then the newest profile one."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace

from PySide6.QtCore import QObject, Signal

from . import atk, hid, lamzu, op1, op1rgb

LOOK_EVERY = 3.0        # s between looks for a mouse, or at one that is not answering
BATTERY_EVERY = 60.0    # s between battery readings

ABSENT, ASLEEP, READY, UNAVAILABLE = 'absent', 'asleep', 'ready', 'unavailable'
UNSUPPORTED = 'This ATK mouse is not supported. Supported: ATK VXE R1 S.'
PROFILE_CHANGED = 'The profile changed, so the change was not made.'


@dataclass(frozen=True)
class View:
    """What the Mouse page shows."""
    status: str
    name: str = ''
    wireless: bool = False
    settings: lamzu.Settings | None = None
    model: lamzu.Model | None = None
    battery: lamzu.Battery | None = None
    problem: str = ''
    wish: int = 0                   # the number of the newest Wish this answers


@dataclass(frozen=True)
class Wish:
    """A change asked for on the Mouse page: other settings, or a move to another profile, never both."""
    number: int                     # counts up from 1
    base: lamzu.Settings            # what the page showed when it was asked for
    settings: lamzu.Settings | None = None
    profile: int | None = None      # 1, 2, ...


def open_first():
    # Preserve the existing priority for configurable mice. The OT device is
    # descriptor-only and must never be installed as a writable mouse.
    mouse = op1.open_first() or lamzu.open_first() or atk.open_first()
    if mouse is None and op1rgb.detected():
        return View(UNAVAILABLE, op1rgb.NAME)
    return mouse


class MouseLink(QObject):
    changed = Signal(object)        # View

    def __init__(self, opener=open_first):
        super().__init__()
        self._open = opener
        self._wake = threading.Condition()
        self._wanted: Wish | None = None            # the settings asked for, not yet taken
        self._wanted_profile: Wish | None = None
        self._done = 0                              # the number of the newest wish dealt with
        self._looked = self._battery_at = -LOOK_EVERY
        self._first = True
        self._running = False
        self._thread: threading.Thread | None = None
        self.mouse: lamzu.Mouse | op1.Mouse | atk.Mouse | None = None
        self.view = View(ABSENT)

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, name='keyglow-mouse', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._wake:
            self._running = False
            self._wake.notify_all()
        if self._thread:
            self._thread.join(8)
        self._drop()

    def want(self, wish: Wish) -> None:
        """A change the mouse should take: made once the last ones are."""
        with self._wake:
            if wish.profile is None:
                waiting = self._wanted
                if waiting and waiting.base.profile == wish.base.profile:
                    wish = replace(wish, base=waiting.base)     # it carries that one's changes too
                self._wanted = wish
            else:
                self._wanted_profile = wish
            self._wake.notify_all()

    # --- on the thread ----------------------------------------------------------------------

    def _run(self) -> None:
        while True:
            with self._wake:
                if not self._running:
                    return
                if self._wanted is None and self._wanted_profile is None:
                    self._wake.wait(0.25)
            try:
                self._step()
            except Exception:           # whatever it was, the next look starts afresh
                logging.getLogger(__name__).exception('the mouse thread')
                self._drop()
                self._emit(View(ABSENT))

    def _step(self) -> None:
        with self._wake:
            wishes = [wish for wish in (self._wanted, self._wanted_profile) if wish]
            self._wanted = self._wanted_profile = None
        now = time.monotonic()
        if self.mouse is None or self.view.status != READY:
            if wishes:                  # dropped, and answered all the same
                self._done = max(self._done, *(wish.number for wish in wishes))
                self._emit(self.view)
            if now - self._looked > LOOK_EVERY or self._first:
                self._looked = self._battery_at = now
                self._look(self._first)
                self._first = False
            return
        if wishes:
            problem = ''
            for wish in wishes:
                problem = self._write(wish, problem)
        elif isinstance(self.mouse, op1.Mouse):
            # The wired mouse has a physical DPI selector and no battery query.
            if now - self._looked > LOOK_EVERY:
                self._looked = now
                self._look(False)
        elif isinstance(self.mouse, atk.Mouse) and self._moved():
            self._look(False)
        elif self.mouse is not None and now - self._battery_at > BATTERY_EVERY:
            self._battery_at = now
            self._battery()

    def _battery(self) -> None:
        try:
            battery = self.mouse.battery()
        except TimeoutError:
            return
        except OSError:                 # unplugged
            self._drop()
            self._emit(View(ABSENT))
            return
        self._tell(battery)

    def _moved(self) -> bool:
        try:
            return self.mouse.moved()
        except OSError:                 # unplugged
            self._drop()
            self._emit(View(ABSENT))
            return False

    def _look(self, first: bool) -> None:
        if self.mouse is None:
            try:
                found = self._open()
                if isinstance(found, View):
                    self._show(found)
                    return
                self.mouse = found
            except op1.ConnectionError as error:
                self._op1_problem(str(error))
                return
            except OSError:
                self.mouse = None
            if self.mouse is None:
                if first or self.view.status != ABSENT:
                    self._emit(View(ABSENT))
                return
        mouse = self.mouse
        try:
            settings = mouse.read()
            battery = mouse.battery() if mouse.model.wireless else None
        except TimeoutError:
            if isinstance(mouse, op1.Mouse):
                self._drop()
                self._op1_problem('The mouse did not respond. Reconnect the USB cable.')
                return
            # The dongle is there and the mouse is not answering it: off, asleep or out of range.
            if self.view.status != ASLEEP:
                self._emit(View(ASLEEP, mouse.model.name, mouse.model.wireless, model=mouse.model))
            if isinstance(mouse, atk.Mouse):
                self._drop()            # it may be on its cable now: look again from the start
            return
        except atk.Unsupported:
            self._drop()
            self._show(View(READY, mouse.model.name, model=mouse.model, problem=UNSUPPORTED))
            return
        except lamzu.MouseError as error:
            self._show(View(READY, mouse.model.name, mouse.model.wireless, model=mouse.model,
                            problem=f'The mouse settings could not be read ({error}). Reconnect the mouse.'))
            self._drop()
            return
        except OSError as error:
            self._drop()
            if isinstance(mouse, op1.Mouse):
                self._op1_problem(f'Windows could not read the mouse settings (error {error.errno}). '
                                  'Close other mouse configuration software and reconnect the mouse.')
            else:
                self._emit(View(ABSENT))
            return
        self._show(View(READY, mouse.model.name, mouse.model.wireless, settings, mouse.model, battery))

    def _op1_problem(self, message: str) -> None:
        self._show(View(READY, op1.MODEL.name, model=op1.MODEL, problem=message))

    def _write(self, wish: Wish, problem: str = '') -> str:
        """Makes the change and answers with what the mouse then holds. problem: one from the wish
        just before, to keep showing. Returns the one to keep showing after this wish."""
        self._done = max(self._done, wish.number)
        mouse, view = self.mouse, self.view
        if mouse is None or view.status != READY or view.settings is None:
            self._emit(view)
            return ''
        old = view.settings
        if wish.profile is None:
            if wish.base.profile != old.profile:
                self._emit(replace(view, problem=PROFILE_CHANGED))
                return PROFILE_CHANGED
            new = wish.settings
            if new.active == wish.base.active and len(new.stages) == len(wish.base.stages):
                new = new.with_(active=old.active)          # not about the stage: leave the mouse on its own
        elif wish.profile == old.profile:
            self._emit(replace(view, problem=problem or view.problem))
            return problem
        else:
            new = old.with_(profile=wish.profile)
        try:
            # A mouse that reads its settings back gives them: another profile holds other ones.
            held = mouse.apply(old, new) or new
            self._emit(replace(view, settings=held, problem=problem))
        except ValueError as error:
            self._emit(replace(view, problem=f'Setting not applied: {error}.'))
        except TimeoutError:
            if isinstance(mouse, op1.Mouse):
                self._drop()
                self._op1_problem('The mouse did not respond. Reconnect the USB cable and check the settings.')
            else:
                self._asleep(view)
        except atk.Unsupported:
            self._unsupported(view)
        except lamzu.MouseError as error:
            self._refused(mouse, view, error)
        except OSError as error:
            self._drop()
            if isinstance(mouse, op1.Mouse):
                self._op1_problem(f'Windows could not verify the change (error {error.errno}). '
                                  'Reconnect the mouse and check the settings.')
            else:
                self._emit(View(ABSENT))
        return ''

    def _refused(self, mouse, view: View, error: OSError) -> None:
        """Refused part-way: shows what the mouse really holds now, or nothing."""
        try:
            now = mouse.read()
        except TimeoutError:
            self._asleep(view)
        except atk.Unsupported:
            self._unsupported(view)
        except OSError:
            self._drop()
            self._emit(View(ABSENT))
        else:
            self._emit(replace(view, settings=now, problem=f'The mouse did not accept the change ({error}).'))

    def _asleep(self, view: View) -> None:
        self._emit(View(ASLEEP, view.name, view.wireless, model=view.model))

    def _unsupported(self, view: View) -> None:
        self._drop()
        self._emit(View(READY, view.name, model=view.model, problem=UNSUPPORTED))

    def _tell(self, battery) -> None:
        if battery is not None:
            self._show(replace(self.view, battery=battery))

    def _show(self, view: View) -> None:
        """Emits a view that says something new."""
        if replace(view, wish=self._done) != self.view:
            self._emit(view)

    def _emit(self, view: View) -> None:
        self.view = replace(view, wish=self._done)
        self.changed.emit(self.view)

    def _drop(self) -> None:
        if self.mouse is not None:
            try:
                self.mouse.close()
            except (OSError, hid.HidError):
                pass
        self.mouse = None
