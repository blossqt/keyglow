"""AULA discovery and explicit saves, isolated from the Drop ALT worker."""

from __future__ import annotations

from queue import Empty, Queue
from threading import Event, Thread

from PySide6.QtCore import QObject, Signal

from . import aula, aularadio, hid


class AulaLink(QObject):
    changed = Signal(str, object, str)     # model, Snapshot or None, status

    def __init__(self, find=hid.interfaces, opener=hid.Device):
        super().__init__()
        self._find = find
        self._open = opener
        self._stop = Event()
        self._jobs = Queue()
        self._thread = Thread(target=self._run, name='keyglow-aula', daemon=True)
        self._port = self._snapshot = None
        self._model = ''
        self._rejected = set()

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._jobs.put(None)
        self._thread.join(3)

    def request(self, snapshot, wanted):
        """None for wanted means reload. A queued Apply belongs only to that exact snapshot."""
        self._jobs.put((snapshot, wanted))

    def _close(self):
        if self._port is not None:
            self._port.close()
            self._port = self._snapshot = None
            self._model = ''
            self.changed.emit('', None, '')

    def _scan(self):
        # Prefer a verified cable even if its receiver is still plugged in. Never
        # switch the target of a pending save when the connection changes.
        wired = {i.path: i for i in self._find(aula.VID, aula.PID) if aula.candidate(i)}
        if self._port is not None and self._port.interface.path in wired:
            return
        radios = {i.path: i for i in self._find(aularadio.VID, aularadio.PID) if aularadio.candidate(i)}
        self._rejected.intersection_update(wired.keys() | radios.keys())
        if self._port is not None:
            if self._port.interface.path not in radios or len(radios) != 1:
                self._close()
        for path, interface in wired.items():
            if path in self._rejected:
                continue
            try:
                port = self._open(interface, numbered=True)
            except OSError:
                continue
            try:
                model = aula.identify(port)
                if not model:
                    self._rejected.add(path)
                    continue
                self._close()
                self._port, self._model = port, model
                self._load()
                return
            except OSError:
                continue
            finally:
                if self._port is not port:
                    port.close()
        if self._port is None and len(radios) == 1:
            interface = next(iter(radios.values()))
            if interface.path in self._rejected:
                return
            port = self._open(interface, numbered=True)
            try:
                if not port.supports_io_report(aularadio.REPORT):
                    self._rejected.add(interface.path)
                    return
                self._port, self._model = port, aularadio.NAME
                self._load()
            finally:
                if self._port is not port:
                    port.close()

    def _load(self):
        wireless = self._model == aularadio.NAME
        try:
            self._snapshot = aularadio.read(self._port) if wireless else aula.read(self._port, self._model)
            self.changed.emit(self._model, self._snapshot, '')
        except OSError:
            self._snapshot = None
            if wireless:
                self.changed.emit('2.4 GHz receiver', None, 'Could not read the lighting. Wake the keyboard and reload.')
            else:
                self.changed.emit(self._model, None, 'Could not read the lighting. Close other keyboard apps and reload.')

    def _job(self, snapshot, wanted):
        if self._port is None or snapshot is not self._snapshot:
            return
        wireless = self._model == aularadio.NAME
        try:
            if wanted is None:
                if not wireless and aula.identify(self._port) != self._model:
                    self._close()
                    return
                self._load()
            elif snapshot is not None:
                backend = aularadio if wireless else aula
                self._snapshot = backend.apply(self._port, snapshot, wanted)
                self.changed.emit(self._model, self._snapshot, 'Lighting saved to the keyboard.')
        except (OSError, ValueError) as error:
            if not isinstance(error, (aula.Invalid, ValueError)):
                if not wireless:
                    self._close()
                    return
                error = aula.Invalid('Could not confirm the change. Wake the keyboard and reload.')
            self._snapshot = None
            self.changed.emit(self._model, None, str(error))

    def _run(self):
        try:
            while not self._stop.is_set():
                try:
                    self._scan()
                except OSError:
                    self._close()
                try:
                    job = self._jobs.get(timeout=2)
                except Empty:
                    continue
                if job is not None and not self._stop.is_set():
                    self._job(*job)
        finally:
            self._close()
