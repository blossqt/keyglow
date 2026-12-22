"""An opt-in GPU Board: the same picture and behaviour as board.Board, drawn by Qt's OpenGL paint
engine into a QOpenGLWidget. Chosen only when KEYGLOW_GPU=gl; make_board() falls back to the
raster Board when no OpenGL context can be made.

Notes on what Qt does with a QOpenGLWidget (learned building this):
- It renders into its own FBO and the window's backing store composes that texture over the
  widgets under it, premultiplied-alpha blended. So the Board still shows the glass window through
  it, provided the FBO has an alpha channel (format alpha 8) and is cleared to 0,0,0,0.
- It always repaints the whole FBO. With NoPartialUpdate Qt clears it first, so update(rect) is
  harmless: the paint code ignores the clip and draws everything, as Board already does.
- QPainter(self) in paintGL is an OpenGL paint engine. Board's Layer pixmaps still work (they are
  uploaded as textures) but are no cheaper than drawing straight, and cost an upload when rebuilt.
- MSAA is wanted for Antialiasing; the GL engine's own AA needs samples>0 in the format."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QOffscreenSurface, QOpenGLContext, QPainter, QSurfaceFormat

from .board import Board

try:
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
except ImportError:         # PySide6 without the OpenGL widgets
    QOpenGLWidget = None


def gl_format(samples: int = 4) -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)
    fmt.setSamples(samples)
    fmt.setRenderableType(QSurfaceFormat.OpenGL)
    return fmt


def gl_available() -> bool:
    """Whether an OpenGL context can be made and made current (checked off screen)."""
    if QOpenGLWidget is None:
        return False
    try:
        context = QOpenGLContext()
        context.setFormat(gl_format())
        if not context.create():
            return False
        surface = QOffscreenSurface()
        surface.setFormat(context.format())
        surface.create()
        ok = surface.isValid() and context.makeCurrent(surface)
        if ok:
            context.doneCurrent()
        return bool(ok)
    except Exception:
        return False


def make_board(parent=None) -> Board:
    """The window's Board: GlBoard if KEYGLOW_GPU=gl and OpenGL works, else the raster Board."""
    if os.environ.get('KEYGLOW_GPU', '').lower() == 'gl' and gl_available():
        return GlBoard(parent)
    return Board(parent)


if QOpenGLWidget is not None:
    class GlBoard(QOpenGLWidget):
        picked = Signal(object)

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setFormat(gl_format())
            self.setUpdateBehavior(QOpenGLWidget.NoPartialUpdate)
            self.gl_ok = True               # False once a context could not be made or was lost
            self._setup()

        def initializeGL(self) -> None:
            context = self.context()
            self.gl_ok = context is not None and context.isValid()

        def paintGL(self) -> None:
            if not self.gl_ok or not self.isValid():
                return                      # no context: paint nothing rather than crash
            ready, self._ready = self._ready, None
            lit = ready[1] if ready and time.perf_counter() - ready[0] < 0.1 else self._colours()
            self._drawn = lit
            shapes = self._shapes()
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), QColor(0, 0, 0, 0))       # see-through, then draw over it
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.Antialiasing)
            self._paint_picture(p, lit, shapes)
            p.end()
            self._clock.wake()

        def paintEvent(self, event) -> None:
            super().paintEvent(event)       # QOpenGLWidget's own: renders paintGL, then composes

    # borrow Board's logic and drawing (its methods call QWidget.x(self, ...), not super(), so they
    # run on any QWidget); only the constructor and paintEvent are the base class's business
    for _name, _value in vars(Board).items():
        if _name not in {'__init__', 'paintEvent'} and callable(_value) and _name not in GlBoard.__dict__:
            setattr(GlBoard, _name, _value)
else:
    GlBoard = None
