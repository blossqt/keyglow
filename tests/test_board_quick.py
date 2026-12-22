"""The Qt Quick (GPU) preview board against the raster one: same picture within a loose tolerance,
picking by mouse, and the clock stopping on hide. Skipped without QtQuick / a GL it can run on.

Run (Linux, software GL): xvfb-run -a -s "-screen 0 1280x800x24" python3 -I tests/test_board_quick.py
Run (Windows): <KeyglowBuild venv>\\Scripts\\python.exe tests\\test_board_quick.py   (real D3D11 / GPU)"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

if sys.platform != 'win32' and not os.environ.get('DISPLAY'):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')      # QtQuick needs GL: this will skip
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-quick-test-')
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QRegion  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from keyglow import state as st  # noqa: E402
from keyglow.ui import board as raster  # noqa: E402

try:
    from keyglow.ui import board_quick as bq  # noqa: E402
    from PySide6.QtQuickWidgets import QQuickWidget  # noqa: E402,F401
except ImportError as error:        # pragma: no cover
    bq = None
    WHY = repr(error)

BG = QColor(40, 90, 70)             # what the preview is composited over, both ways
SIZE = (900, 340)


def _app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv)


def _spin(seconds: float = 0.4) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20)
        time.sleep(0.01)


def _make():
    if bq is None:
        raise unittest.SkipTest('QtQuick not importable: ' + WHY)
    try:
        board = bq.QuickBoard()
    except Exception as error:
        raise unittest.SkipTest('QuickBoard unavailable here: %r' % (error,))
    board.resize(*SIZE)
    board.show()
    _spin()
    img = board._view.grabFramebuffer()
    if img.isNull():
        board.close()
        raise unittest.SkipTest('QQuickWidget cannot render here (no usable GL)')
    return board


def _over_bg(img: QImage) -> QImage:
    out = QImage(img.size(), QImage.Format_ARGB32_Premultiplied)
    out.fill(BG)
    p = QPainter(out)
    p.drawImage(0, 0, img)
    p.end()
    return out.convertToFormat(QImage.Format_RGB32)


def _frozen(board, lit):
    board._colours = lambda: lit
    return board


def _rainbow(state) -> list:
    return st.colors(state, 1234)


def _pair(state, lit=None, dim=False, picked=()):
    """(quick image, raster image) of one state, with the colours pinned so both show the same instant."""
    lit = lit or _rainbow(state)
    q = _make()
    r = raster.Board()
    r.resize(*SIZE)
    r.show()
    for b in (q, r):
        _frozen(b, lit)
        b.show_state(state)
        b.set_dim(dim)
        b.picking = True
        b._pick(set(picked))
    _spin()
    quick = _over_bg(q._view.grabFramebuffer())
    r._ready = None
    img = QImage(*SIZE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    r.render(img, QPoint(), QRegion(), QWidget.DrawChildren)       # no window-colour fill: alpha kept
    q.close()
    r.close()
    return quick, _over_bg(img)


def _difference(a: QImage, b: QImage) -> tuple[float, float]:
    """(mean absolute channel difference 0-255, share of pixels off by more than 60 in any channel)."""
    total, far = 0, 0
    for y in range(a.height()):
        for x in range(a.width()):
            p, q = a.pixelColor(x, y), b.pixelColor(x, y)
            d = max(abs(p.red() - q.red()), abs(p.green() - q.green()), abs(p.blue() - q.blue()))
            total += abs(p.red() - q.red()) + abs(p.green() - q.green()) + abs(p.blue() - q.blue())
            far += d > 60
    n = a.width() * a.height()
    return total / n / 3, far / n


class LookTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def check(self, state, **kw):
        quick, ref = _pair(state, **kw)
        mean, far = _difference(quick, ref)
        print('  mean diff %.2f, far %.4f' % (mean, far))
        self.assertLess(mean, 6.0)
        self.assertLess(far, 0.03)

    def test_rainbow(self):
        self.check(st.State())

    def test_solid(self):
        self.check(st.State(), lit=[(200, 40, 90)] * st.KEYS + [(40, 120, 255)] * st.EDGE)

    def test_dim(self):
        self.check(st.State(), dim=True)

    def test_picked(self):
        self.check(st.State(), picked={0, 5, 30, 66})

    def test_transparent_background(self):
        q = _make()
        img = q._view.grabFramebuffer()
        self.assertEqual(img.pixelColor(1, 1).alpha(), 0)       # nothing painted at the corner
        q.close()


class BehaviourTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _app()

    def test_picking_by_mouse(self):
        q = _make()
        got = []
        q.picked.connect(lambda keys: got.append(set(keys)))
        q.set_picking(True)
        centre = q.key_rect(17).center()
        for kind, mods in ((QEvent.MouseButtonPress, Qt.NoModifier), (QEvent.MouseButtonRelease, Qt.NoModifier)):
            event = QMouseEvent(kind, centre, q.mapToGlobal(centre), Qt.LeftButton,
                                Qt.LeftButton if kind == QEvent.MouseButtonPress else Qt.NoButton, mods)
            QApplication.sendEvent(q, event)
        self.assertEqual(q.picked_keys, {17})
        # the real path: a click on the screen position reaches the board through the Quick child
        q.set_picking(False)
        q.set_picking(True)
        from PySide6.QtTest import QTest
        QTest.mouseClick(q, Qt.LeftButton, Qt.NoModifier, centre.toPoint())
        _spin(0.1)
        self.assertEqual(q.picked_keys, {17})
        q.pick_all()
        self.assertEqual(len(q.picked_keys), st.KEYS)
        self.assertEqual(q.key_at(centre), 17)
        q.close()

    def test_clock_follows_visibility(self):
        q = _make()
        q.show_state(st.State())                    # the default state moves
        _spin(0.2)
        self.assertTrue(q._clock.timer.isActive())
        q.hide()
        self.assertFalse(q._clock.timer.isActive())
        q.show()
        _spin(0.2)
        self.assertTrue(q._clock.timer.isActive())
        q.close()

    def test_colours_pushed_by_clock(self):
        q = _make()
        q.show_state(st.State())
        first = list(q._drawn)
        _spin(0.5)
        self.assertNotEqual(first, list(q._drawn))
        q.close()

    def test_fallback(self):
        os.environ['KEYGLOW_GPU'] = ''
        self.assertIs(type(bq.make_board()), raster.Board)
        os.environ['KEYGLOW_GPU'] = 'quick'
        try:
            self.assertIsInstance(bq.make_board(), raster.Board)    # QuickBoard is a Board too
            real, bq.QML = bq.QML, Path('/nonexistent/board.qml')
            try:
                self.assertIs(type(bq.make_board()), raster.Board)  # a broken scene falls back, logged
            finally:
                bq.QML = real
        finally:
            del os.environ['KEYGLOW_GPU']


if __name__ == '__main__':
    unittest.main(verbosity=2)
