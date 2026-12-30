"""The mouse kept in step with the window, from a thread of its own: looked for every few seconds,
read once found, and written to as its page changes - the newest wish first."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from . import atk, hid, lamzu, op1, op1rgb

LOOK_EVERY = 3.0        # s between looks for a mouse, or at one that is not answering
BATTERY_EVERY = 60.0    # s between battery readings

ABSENT, ASLEEP, READY, UNAVAILABLE = 'absent', 'asleep', 'ready', 'unavailable'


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
        self._wanted: lamzu.Settings | None = None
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

    def want(self, settings: lamzu.Settings) -> None:
        """The settings the mouse should hold: written once the last ones are."""
        with self._wake:
            self._wanted = settings
            self._wake.notify_all()

    # --- on the thread ----------------------------------------------------------------------

    def _run(self) -> None:
        looked = battery_at = -LOOK_EVERY
        first = True
        while True:
            with self._wake:
                if not self._running:
                    return
                if self._wanted is None:
                    self._wake.wait(0.25)
                wanted, self._wanted = self._wanted, None
            now = time.monotonic()
            if self.mouse is None or self.view.status != READY:
                if now - looked > LOOK_EVERY or first:
                    looked = now
                    self._look(first)
                    battery_at = now
                    first = False
                continue
            if wanted is not None:
                self._write(wanted)
            elif isinstance(self.mouse, op1.Mouse) and now - looked > LOOK_EVERY:
                # The wired mouse has a physical DPI selector and no battery query.
                looked = now
                self._look(False)
            elif isinstance(self.mouse, atk.Mouse) and self._moved():
                self._look(False)
            elif now - battery_at > BATTERY_EVERY:
                battery_at = now
                self._tell(battery=self.mouse.battery())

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
                    if found != self.view:
                        self._emit(found)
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
            view = View(READY, mouse.model.name, model=mouse.model,
                        problem='This ATK mouse is not supported. Supported: ATK VXE R1 S.')
            if view != self.view:
                self._emit(view)
            return
        except lamzu.MouseError as error:
            self._emit(View(READY, mouse.model.name, mouse.model.wireless, model=mouse.model,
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
        view = View(READY, mouse.model.name, mouse.model.wireless, settings, mouse.model, battery)
        if view != self.view:
            self._emit(view)

    def _op1_problem(self, message: str) -> None:
        view = View(READY, op1.MODEL.name, model=op1.MODEL, problem=message)
        if view != self.view:
            self._emit(view)

    def _write(self, wanted: lamzu.Settings) -> None:
        mouse, view = self.mouse, self.view
        if mouse is None or view.status != READY or view.settings is None:
            return
        try:
            mouse.apply(view.settings, wanted)
            self._emit(View(READY, view.name, view.wireless, wanted, view.model, view.battery))
        except ValueError as error:
            self._emit(View(READY, view.name, view.wireless, view.settings, view.model, view.battery,
                            problem=f'Setting not applied: {error}.'))
        except TimeoutError:
            if isinstance(mouse, op1.Mouse):
                self._drop()
                self._op1_problem('The mouse did not respond. Reconnect the USB cable and check the settings.')
            else:
                self._emit(View(ASLEEP, view.name, view.wireless, model=view.model))
        except lamzu.MouseError as error:
            # Refused part-way: show what the mouse really holds now.
            try:
                now = mouse.read()
            except OSError:
                now = view.settings
            self._emit(View(READY, view.name, view.wireless, now, view.model, view.battery,
                            problem=f'The mouse did not accept the change ({error}).'))
        except OSError as error:
            self._drop()
            if isinstance(mouse, op1.Mouse):
                self._op1_problem(f'Windows could not verify the change (error {error.errno}). '
                                  'Reconnect the mouse and check the settings.')
            else:
                self._emit(View(ABSENT))

    def _tell(self, battery) -> None:
        view = self.view
        if battery is not None and battery != view.battery:
            self._emit(View(view.status, view.name, view.wireless, view.settings, view.model, battery, view.problem))

    def _emit(self, view: View) -> None:
        self.view = view
        self.changed.emit(view)

    def _drop(self) -> None:
        if self.mouse is not None:
            try:
                self.mouse.close()
            except (OSError, hid.HidError):
                pass
        self.mouse = None
