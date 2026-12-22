"""The ALT's preview as a Qt Quick scene (board.qml) hosted in a QQuickWidget: opt-in GPU variant of
Board, chosen by KEYGLOW_GPU=quick (see make_board). It subclasses Board for the geometry (unit(),
key_rect(), key_at(), shapes), the picking/mouse logic and the colours (st.colors), and replaces only
the drawing: Python pushes one flat list of colours per frame and the scene graph does the rest.

Why QQuickWidget and not createWindowContainer: a container is a native child window, which on
Windows can't be translucent over the glass window's Acrylic/Mica backdrop (it is an opaque HWND, or
needs its own DWM composition), and it breaks z-order/clipping/mouse hand-off with the other widgets.
QQuickWidget renders to a texture that Qt composes into the top-level's backing store, so alpha works.

Transparency notes (verified under Mesa/Xvfb only; see the project report for what is unverified on Windows):
 - setClearColor(transparent) + WA_TranslucentBackground make the scene's untouched pixels alpha 0
   (test_transparent_background). Without them the scene clears to opaque white.
 - Having a QQuickWidget in a window makes Qt compose that whole top-level through RHI (D3D11 on
   Windows) instead of the raster backing store. If the glass window's backdrop (Acrylic/Mica via DWM)
   needs a translucent top-level, check on Windows that the swapchain is premultiplied-alpha
   (QT_QUICK_BACKEND/QSG_RHI_BACKEND=d3d11 is the default); a black preview or window means it is not.
 - Colours are worked out in Python and pushed through two QAbstractListModels (one dataChanged per frame).
   A single big list property was ~35 ms/frame: every JS binding re-marshalled the whole list.
Bundle: board.qml must ship next to this module (PyInstaller datas) with Qt's QtQuick + QtQuick/Shapes QML dirs."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Property, QAbstractListModel, QModelIndex, QObject, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor

from .. import state as st
from . import board as raster
from . import theme
from .board import CASE_PAD, GLOW, Board

QML = Path(__file__).with_name('board.qml')


class _Rows(QAbstractListModel):
    """Rows of per-light colour roles the scene binds to. Python works every colour out (it is a few
    multiplications) and says once per frame which rows changed; QML only copies QColors."""
    ROLES = ()

    def __init__(self, count: int):
        super().__init__()
        self._n = count
        self._rows = [self._row((0, 0, 0)) for _ in range(count)]
        self._names = {Qt.UserRole + 1 + i: n.encode() for i, n in enumerate(self.ROLES)}

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self._n

    def roleNames(self) -> dict:
        return self._names

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or role <= Qt.UserRole:
            return None
        return self._rows[index.row()][role - Qt.UserRole - 1]

    def push(self, lit: list, old: list | None) -> None:
        """New (r, g, b) per row; only the span of rows that differ is announced."""
        changed = [i for i in range(self._n) if old is None or lit[i] != old[i]]
        if not changed:
            return
        for i in changed:
            self._rows[i] = self._row(lit[i])
        self.dataChanged.emit(self.index(changed[0]), self.index(changed[-1]))


_CAP = QColor('#1b1c20')
_CR, _CG, _CB = _CAP.red() * 0.58, _CAP.green() * 0.58, _CAP.blue() * 0.58


class _KeyRows(_Rows):
    ROLES = ('halo', 'cap', 'face', 'shine', 'lit')

    def _row(self, rgb):
        r, g, b = rgb
        mr, mg, mb = int(_CR + r * 0.42), int(_CG + g * 0.42), int(_CB + b * 0.42)
        shine = QColor(r, g, b) if max(r, g, b) > 24 else QColor(120, 122, 130)
        if shine.lightness() < 150:
            shine = shine.lighter(170)
        return (QColor(r, g, b, 110), QColor(mr, mg, mb),
                QColor(int(mr * 1.08 + 4), int(mg * 1.08 + 4), int(mb * 1.08 + 4)), shine, max(r, g, b) > 8)


class _EdgeRows(_Rows):
    ROLES = ('glow', 'glowOff', 'dot', 'on')

    def _row(self, rgb):
        r, g, b = rgb
        return QColor(r, g, b, 170), QColor(r, g, b, 0), QColor(r, g, b, 230), max(r, g, b) >= 8


class _Backend(QObject):
    """What board.qml binds to. Static things (geometry) change on resize; `lit` every frame."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._v = {'unit': 20.0, 'glow': GLOW, 'keyCount': st.KEYS, 'edgeCount': st.EDGE, 'dim': False,
                   'dark': True, 'caseRect': [0.0, 0.0, 1.0, 1.0], 'edge': [0.0] * (2 * st.EDGE),
                   'keys': [0.0] * (8 * st.KEYS), 'labels': [''] * st.KEYS, 'fontFamily': '', 'fontPx': 8,
                   'picked': [0] * st.KEYS, 'drag': [0, 0, 0, 0, 0], 'accent': QColor('#ffd1dc')}
        self.key_rows, self.edge_rows = _KeyRows(st.KEYS), _EdgeRows(st.EDGE)
        self.key_rows.setParent(self)
        self.edge_rows.setParent(self)

    def set(self, **kw) -> None:
        for k, v in kw.items():
            if self._v[k] != v:
                self._v[k] = v
                getattr(self, 'changed_' + k).emit()

    def _prop(name, typ):                                   # noqa: N805
        sig = Signal()
        return sig, Property(typ, lambda self: self._v[name], notify=sig)

    changed_unit, unit = _prop('unit', float)
    changed_glow, glow = _prop('glow', float)
    changed_keyCount, keyCount = _prop('keyCount', int)
    changed_edgeCount, edgeCount = _prop('edgeCount', int)
    changed_dim, dim = _prop('dim', bool)
    changed_dark, dark = _prop('dark', bool)
    changed_caseRect, caseRect = _prop('caseRect', list)
    changed_edge, edge = _prop('edge', list)
    changed_keys, keys = _prop('keys', list)
    changed_labels, labels = _prop('labels', list)
    changed_fontFamily, fontFamily = _prop('fontFamily', str)
    changed_fontPx, fontPx = _prop('fontPx', int)
    changed_picked, picked = _prop('picked', list)
    changed_drag, drag = _prop('drag', list)
    changed_accent, accent = _prop('accent', QColor)
    keyModel = Property(QObject, lambda self: self.key_rows, constant=True)
    edgeModel = Property(QObject, lambda self: self.edge_rows, constant=True)


class QuickBoard(Board):
    """Board with the same interface; drawn by Qt Quick (GPU) instead of QPainter (CPU)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtQuickWidgets import QQuickWidget
        self._backend = _Backend()
        self._view = QQuickWidget(self)
        self._view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self._view.setClearColor(Qt.transparent)
        self._view.setAttribute(Qt.WA_AlwaysStackOnTop, False)
        self._view.setAttribute(Qt.WA_TranslucentBackground, True)
        self._view.setAttribute(Qt.WA_TransparentForMouseEvents, True)   # clicks reach Board's handlers
        self._backend.setParent(self._view)     # dies with the scene, not before it (no null `b` warnings)
        self._view.rootContext().setContextProperty('b', self._backend)
        self._view.setSource(QUrl.fromLocalFile(str(QML)))
        if self._view.status() != QQuickWidget.Ready or self._view.rootObject() is None:
            errors = '; '.join(e.toString() for e in self._view.errors())
            self._view.deleteLater()
            raise RuntimeError('board.qml did not load: ' + errors)
        self._view.setGeometry(self.rect())
        self._geo_key = None
        self._push_geometry()
        self._push_colours(self._colours())

    # --- pushing state to the scene -----------------------------------------------------------

    def _push_geometry(self) -> None:
        shapes = self._shapes()                 # Board's own: the same layout as the raster picture
        u = shapes['u']
        key = (self.width(), self.height(), shapes['font'].key(), theme.is_dark())
        if key == self._geo_key:
            return
        self._geo_key = key
        keys, labels = [], []
        for i in range(st.KEYS):
            r = self.key_rect(i)
            at = shapes['keys'][i][3]
            keys += [r.x(), r.y(), r.width(), r.height(), at.x(), at.y(), 0.0, 0.0]
            labels.append(st.LAYOUT[i][3] or '')
        case = self._case()
        edge = [c for p in shapes['edge'] for c in (p.x(), p.y())]
        self._backend.set(unit=u, caseRect=[case.x(), case.y(), case.width(), case.height()], edge=edge,
                          keys=keys, labels=labels, fontFamily=shapes['font'].family(),
                          fontPx=shapes['font'].pixelSize(), dark=theme.is_dark(),
                          accent=QColor(theme.ACCENT))

    def _push_colours(self, lit: list) -> None:
        old, self._drawn = self._drawn, lit
        self._backend.key_rows.push(lit[:st.KEYS], old[:st.KEYS] if old else None)
        self._backend.edge_rows.push(lit[st.KEYS:], old[st.KEYS:] if old else None)

    def _push_static(self) -> None:
        d = self._drag_from is not None and self._drag_to is not None
        box = QRectF(self._drag_from, self._drag_to).normalized() if d else QRectF()
        self._backend.set(dim=self.dim, picked=[1 if i in self.picked_keys else 0 for i in range(st.KEYS)],
                          drag=[box.x(), box.y(), box.width(), box.height(), 1 if d else 0])

    # --- Board's calls, redirected --------------------------------------------------------------

    def update(self, *args) -> None:            # Board calls update() after any change in what it draws
        if hasattr(self, '_backend'):
            self._push_static()

    def show_state(self, state: st.State) -> None:
        self.state = state
        self._clock.sync()
        self._push_colours(self._colours())
        self._push_static()

    def show_light(self, which: str) -> None:
        if which != self.showing:
            self.showing = which
            self._push_colours(self._colours())

    def _tick(self) -> None:
        import time
        now = time.perf_counter()
        fade = st.fade_ms(self.state.keys.speed) / 1000
        self._presses = {led: at for led, at in self._presses.items() if now - at < fade}
        lit = self._colours()
        if lit != self._drawn:
            self._push_colours(lit)
        self._clock.sync()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._view.setGeometry(self.rect())
        self._push_geometry()

    def showEvent(self, event) -> None:
        self._geo_key = None
        self._push_geometry()
        self._push_colours(self._colours())
        super().showEvent(event)

    def paintEvent(self, event) -> None:        # the Qt Quick child draws; nothing here
        self._clock.wake()


def make_board(parent=None) -> Board:
    """KEYGLOW_GPU=quick -> QuickBoard (falls back to the raster Board, logged, if it can't start)."""
    if os.environ.get('KEYGLOW_GPU', '').strip().lower() == 'quick':
        try:
            return QuickBoard(parent)
        except Exception as error:              # QtQuick missing, QML broken, no usable GL/D3D
            print('Keyglow: KEYGLOW_GPU=quick unavailable, using the raster preview: %r' % (error,),
                  file=sys.stderr)
    return Board(parent)
