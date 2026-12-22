"""The GPU Board (ui/board_gl.GlBoard) against the raster Board. Skips without OpenGL.

Run: xvfb-run -a -s "-screen 0 1280x800x24" python3 -I tests/test_board_gl.py   (or a Windows venv)"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

if sys.platform.startswith('linux') and not os.environ.get('DISPLAY') and not os.environ.get('QT_QPA_PLATFORM'):
    os.environ['QT_QPA_PLATFORM'] = 'offscreen'
os.environ['KEYGLOW_DATA'] = tempfile.mkdtemp(prefix='keyglow-test-')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPointingDevice, QRegion  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from keyglow import state as st  # noqa: E402
from keyglow.ui import board as bd, board_gl  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
GL = board_gl.gl_available()
SIZE = (900, 340)


def pump(seconds: float = 0.25) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QCoreApplication.processEvents(QEventLoop.AllEvents, 20)


def frozen(board, state: st.State):
    """A board showing one still picture: the colours fixed (the same for every board), so both draw the same."""
    board.show_state(state)
    colours = st.colors(state, 1234, {})
    board._colours = lambda: colours
    board._clock.stop()
    return board


def raster_image(board) -> QImage:
    img = QImage(*SIZE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    board._ready = None
    board.render(img, QPoint(), QRegion(), QWidget.DrawChildren)     # no window background: see-through
    return img


def difference(a: QImage, b: QImage) -> tuple[float, int]:
    a = a.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    b = b.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    assert a.size() == b.size(), (a.size(), b.size())
    total = worst = 0
    for y in range(0, a.height(), 2):
        for x in range(0, a.width(), 2):
            ca, cb = a.pixelColor(x, y), b.pixelColor(x, y)
            d = max(abs(ca.red() - cb.red()), abs(ca.green() - cb.green()), abs(ca.blue() - cb.blue()),
                    abs(ca.alpha() - cb.alpha()))
            total += d
            worst = max(worst, d)
    return total / ((a.width() // 2) * (a.height() // 2)), worst


class FallbackTests(unittest.TestCase):
    def test_default_is_raster(self):
        os.environ.pop('KEYGLOW_GPU', None)
        self.assertIs(type(board_gl.make_board()), bd.Board)

    def test_no_gl_falls_back(self):
        os.environ['KEYGLOW_GPU'] = 'gl'
        real = board_gl.gl_available
        board_gl.gl_available = lambda: False
        try:
            self.assertIs(type(board_gl.make_board()), bd.Board)
        finally:
            board_gl.gl_available = real
            os.environ.pop('KEYGLOW_GPU', None)


@unittest.skipUnless(GL, 'no OpenGL here')
class GlTests(unittest.TestCase):
    def setUp(self):
        os.environ['KEYGLOW_GPU'] = 'gl'
        self.addCleanup(os.environ.pop, 'KEYGLOW_GPU', None)
        self.gl = board_gl.make_board()
        self.assertIsInstance(self.gl, board_gl.GlBoard)
        self.raster = bd.Board()
        for b in (self.gl, self.raster):
            b.resize(*SIZE)
            b.show()
        pump()

    def tearDown(self):
        for b in (self.gl, self.raster):
            b.close()

    def grab(self) -> QImage:
        self.gl.update()
        pump(0.2)
        return self.gl.grabFramebuffer()

    def same(self, name: str):
        frozen(self.gl, self.gl.state)
        img = self.grab()
        self.assertEqual(img.size(), QImage(*SIZE, QImage.Format_ARGB32).size())
        ref = raster_image(self.raster)
        if os.environ.get('DUMP'):
            img.save(f'/tmp/gl_{name}.png'), ref.save(f'/tmp/raster_{name}.png')
        mean, worst = difference(img, ref)
        print(f'  [{name}] mean diff {mean:.3f} worst {worst}')
        self.assertLess(mean, 3.0, f'{name}: mean difference {mean:.2f}, worst {worst}')

    def both(self, fn):
        for b in (self.gl, self.raster):
            fn(b)
        pump(0.1)

    def test_context_is_valid(self):
        self.assertTrue(self.gl.isValid())
        self.assertTrue(self.gl.context().isValid())
        self.assertTrue(self.gl.gl_ok)

    def test_rainbow_default(self):
        state = st.State()
        self.both(lambda b: frozen(b, state))
        self.same('rainbow')

    def test_dim(self):
        self.both(lambda b: (frozen(b, st.State()), b.set_dim(True)))
        self.same('dim')

    def test_picked(self):
        def go(b):
            frozen(b, st.State())
            b.set_picking(True)
            b._pick({0, 5, 20})
        self.both(go)
        self.same('picked')

    def test_dark_and_light(self):
        from keyglow.ui import theme
        for dark in (True, False):
            real = theme.is_dark
            theme.is_dark = lambda d=dark: d
            try:
                self.both(lambda b: (frozen(b, st.State()), setattr(b, '_geo', None)))
                for b in (self.gl, self.raster):
                    b._under._key = None
                self.same('dark' if dark else 'light')
            finally:
                theme.is_dark = real

    def test_transparent_background(self):
        frozen(self.gl, st.State())
        img = self.grab()
        self.assertEqual(img.pixelColor(2, 2).alpha(), 0, 'corner should be see-through')
        self.assertGreater(img.pixelColor(SIZE[0] // 2, SIZE[1] // 2).alpha(), 0)

    def test_grab_framebuffer(self):
        img = self.grab()
        self.assertFalse(img.isNull())
        self.assertEqual((img.width(), img.height()), SIZE)

    def test_partial_update_still_paints_everything(self):
        frozen(self.gl, st.State())
        before = self.grab()
        self.gl.update(self.gl._shapes()['keys_area'])
        pump(0.2)
        after = self.gl.grabFramebuffer()
        self.assertLess(difference(before, after)[0], 0.5)

    def test_picking(self):
        self.gl.set_picking(True)
        got = []
        self.gl.picked.connect(got.append)
        centre = self.gl.key_rect(10).center()
        dev = QPointingDevice.primaryPointingDevice()

        def send(kind, point, buttons):
            ev = QMouseEvent(kind, point, self.gl.mapToGlobal(point), Qt.LeftButton,
                             buttons, Qt.NoModifier, dev)
            QApplication.sendEvent(self.gl, ev)
        send(QEvent.MouseButtonPress, centre, Qt.LeftButton)
        send(QEvent.MouseButtonRelease, centre, Qt.NoButton)
        self.assertEqual(self.gl.picked_keys, {10})
        self.assertEqual(got[-1], {10})
        self.assertEqual(self.gl.key_at(centre), 10)
        # a box dragged over two neighbours
        a, b = self.gl.key_rect(3).center(), self.gl.key_rect(4).center()
        send(QEvent.MouseButtonPress, QPointF(a.x() - 3, a.y() - 3), Qt.LeftButton)
        send(QEvent.MouseMove, QPointF(b.x() + 3, b.y() + 3), Qt.LeftButton)
        send(QEvent.MouseButtonRelease, QPointF(b.x() + 3, b.y() + 3), Qt.NoButton)
        self.assertEqual(self.gl.picked_keys, {3, 4})

    def test_show_hide_clock(self):
        self.gl.show_state(st.State())
        pump(0.3)
        self.assertTrue(self.gl._clock.timer.isActive() or self.gl._drawn is not None)
        self.gl.hide()
        self.assertFalse(self.gl._clock.timer.isActive())
        self.gl.show()
        pump(0.2)
        self.assertTrue(self.grab().width() > 0)

    def test_animates(self):
        self.gl.show_state(st.State())
        pump(0.5)
        first = self.gl._drawn
        pump(0.5)
        self.assertNotEqual(first, self.gl._drawn)


if __name__ == '__main__':
    unittest.main()
