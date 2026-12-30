"""Draws a mouse's mesh on the graphics card into a picture (Direct3D 11, called directly).

No window is involved, so the see-through window is drawn as before. Every call can fail, on a PC with
no usable graphics card or after its driver restarts; OSError then tells the page to use its pictures.
"""
from __future__ import annotations

import ctypes
import struct
import zlib
from ctypes import POINTER, Structure, byref, c_float, c_int, c_size_t, c_ubyte, c_uint, c_void_p
from pathlib import Path

from PySide6.QtGui import QImage, QVector3D

DATA = Path(__file__).with_name('solid')
STRIDE = 20         # a point: x, y, z in mm, and its place in the pictures
# The middle of the view along the mouse and the width shown, in mm; whether the shell is white;
# and how much its edges darken (or glow, below 0).
VIEW = {'maya-x': (62, 140, 1, 0), 'maya-x-v2': (62, 140, 0, 0), 'r1-s': (60.3, 140, 0, 0),
        'op1-8k': (44.5, 168, 1, .13), 'op1-rgb': (44.5, 168, 0, -.9)}
SHAPE = {'maya-x-v2': 'maya-x', 'op1-rgb': 'op1-8k'}    # the same mesh and normals in other colours
FAR = 700.          # the camera's distance
LIGHTS = ((-.58, -.45, .90), (.72, .22, .66), (.15, .85, .50),              # key, fill, rim
          (-.48, -.58, .66), (.58, .36, .73), (.10, .82, .56), (0, 0, 1))   # shines, and up in the room
SAMPLES = 8
BGRA, FLOAT3, FLOAT2, INDEX, RGBA, DEPTH = 87, 6, 16, 42, 28, 40
VERTEX_BUFFER, INDEX_BUFFER, CONSTANTS, TEXTURE, TARGET, DEPTHS = 1, 2, 4, 8, 32, 64


class Buffer(Structure):
    _fields_ = [(n, c_uint) for n in ('size', 'usage', 'bind', 'cpu', 'misc', 'stride')]


class Texture(Structure):
    _fields_ = [(n, c_uint) for n in ('width', 'height', 'mips', 'array', 'format', 'samples', 'quality',
                                      'usage', 'bind', 'cpu', 'misc')]


class Data(Structure):
    _fields_ = [('data', c_void_p), ('pitch', c_uint), ('slice', c_uint)]


class Element(Structure):
    _fields_ = [('name', ctypes.c_char_p), ('index', c_uint), ('format', c_uint), ('slot', c_uint),
                ('offset', c_uint), ('per', c_uint), ('step', c_uint)]


class Raster(Structure):
    _fields_ = [('fill', c_uint), ('cull', c_uint), ('ccw', c_int), ('bias', c_int), ('clamp', c_float),
                ('slope', c_float), ('clip', c_int), ('scissor', c_int), ('multisample', c_int), ('lines', c_int)]


class Sampler(Structure):
    _fields_ = [('filter', c_uint), ('u', c_uint), ('v', c_uint), ('w', c_uint), ('bias', c_float),
                ('anisotropy', c_uint), ('compare', c_uint), ('border', c_float * 4), ('low', c_float), ('high', c_float)]


def _call(thing, slot, result, *kinds):
    """A method of a COM object by its place in the table."""
    table = ctypes.cast(thing, POINTER(POINTER(c_void_p))).contents
    method = ctypes.WINFUNCTYPE(result, c_void_p, *kinds)(table[slot])
    return lambda *values: method(thing, *values)


class Solid:
    """One mouse on the graphics card. Made on any thread, then used by one at a time."""

    def __init__(self, model: str, start):
        """start: the camera (right, up, eye) the lights are placed for."""
        self._made = []         # everything to give back, in order
        self._size = 0
        self._sized = []
        self._device, self._context = c_void_p(), c_void_p()
        try:
            self._start(model, start)
        except BaseException:
            self.close()
            raise

    @staticmethod
    def has(model: str) -> bool:
        return model in VIEW and (DATA / f'{model}-colour.webp').is_file()

    def _start(self, model, start):
        shape = SHAPE.get(model, model)
        raw = zlib.decompress((DATA / f'{shape}.mesh').read_bytes())
        _, points, self._count, _ = struct.unpack_from('<4I', raw)
        middle, width, self._white, self._edge = VIEW[model]
        self._centre = 0, middle, 18, width
        self._lights = [[QVector3D.dotProduct(QVector3D(*light).normalized(), axis) for axis in start] for light in LIGHTS]
        pictures = [QImage(str(DATA / f'{name}.webp')).convertToFormat(QImage.Format_RGBA8888)
                    for name in (f'{model}-colour', f'{shape}-normal', f'{model}-material')]
        lamp = DATA / f'{model}-light.webp'     # grey: the light the mouse gives off, if it has any
        if lamp.is_file():
            pictures.append(QImage(str(lamp)).convertToFormat(QImage.Format_RGBA8888))
        if any(picture.isNull() for picture in pictures):
            raise OSError('A picture could not be read')
        level = c_uint()
        create = ctypes.WinDLL('d3d11').D3D11CreateDevice
        create.argtypes = [c_void_p, c_uint, c_void_p, c_uint, c_void_p, c_uint, c_uint, c_void_p, c_void_p, c_void_p]
        wanted = (c_uint * 1)(0xb000)
        self._check(create(None, 1, None, 0, wanted, 1, 7, byref(self._device), byref(level), byref(self._context)))
        self._made += [self._device, self._context]

        do = self._do = {name: _call(self._context, slot, None, *kinds) for name, slot, kinds in (
            ('constants', 7, (c_uint, c_uint, c_void_p)), ('pixel_constants', 16, (c_uint, c_uint, c_void_p)),
            ('textures', 8, (c_uint, c_uint, c_void_p)), ('pixel', 9, (c_void_p, c_void_p, c_uint)),
            ('samplers', 10, (c_uint, c_uint, c_void_p)), ('vertex', 11, (c_void_p, c_void_p, c_uint)),
            ('draw', 12, (c_uint, c_uint, c_int)), ('unmap', 15, (c_void_p, c_uint)), ('layout', 17, (c_void_p,)),
            ('points', 18, (c_uint, c_uint, c_void_p, c_void_p, c_void_p)), ('indices', 19, (c_void_p, c_uint, c_uint)),
            ('triangles', 24, (c_uint,)), ('targets', 33, (c_uint, c_void_p, c_void_p)), ('raster', 43, (c_void_p,)),
            ('viewport', 44, (c_uint, c_void_p)), ('copy', 47, (c_void_p, c_void_p)),
            ('update', 48, (c_void_p, c_uint, c_void_p, c_void_p, c_uint, c_uint)),
            ('clear', 50, (c_void_p, c_void_p)), ('clear_depth', 53, (c_void_p, c_uint, c_float, c_ubyte)),
            ('mips', 54, (c_void_p,)), ('resolve', 57, (c_void_p, c_uint, c_void_p, c_uint, c_uint)),
            ('forget', 110, ()), ('flush', 111, ()))}
        self._map = _call(self._context, 14, c_int, c_void_p, c_uint, c_uint, c_uint, c_void_p)

        body = ctypes.create_string_buffer(raw[16:], len(raw) - 16)
        corners = self._buffer(points * STRIDE, VERTEX_BUFFER, ctypes.addressof(body))
        order = self._buffer(self._count * 4, INDEX_BUFFER, ctypes.addressof(body) + points * STRIDE)
        self._view = self._buffer(192, CONSTANTS)

        shaders = []
        for name, slot in (('vertex', 12), ('pixel', 15)):
            code = (DATA / f'{name}.cso').read_bytes()
            shaders.append((self._new(slot, (c_void_p, c_size_t, c_void_p), code, len(code), None), code))
        parts = (Element * 2)()
        for part, (name, kind, offset) in zip(parts, ((b'A', FLOAT3, 0), (b'B', FLOAT2, 12))):
            part.name, part.format, part.offset = name, kind, offset
        code = shaders[0][1]
        layout = self._new(11, (c_void_p, c_uint, c_void_p, c_size_t), parts, 2, code, len(code))

        shown = (c_void_p * 4)()
        for i, picture in enumerate(pictures):
            size = picture.width()
            paint = self._new(5, (c_void_p, c_void_p), byref(Texture(size, size, 0, 1, RGBA, 1, 0, 0, TEXTURE | TARGET, 0, 1)), None)
            view = self._new(7, (c_void_p, c_void_p), paint, None)
            do['update'](paint, 0, None, ctypes.c_char_p(bytes(picture.constBits())), picture.bytesPerLine(), 0)
            do['mips'](view)
            shown[i] = view.value
        smooth = self._new(23, (c_void_p,), byref(Sampler(0x55, 3, 3, 3, 0, 4, 1, (c_float * 4)(), 0, 1e9)))
        raster = self._new(22, (c_void_p,), byref(Raster(3, 1, 0, 0, 0, 0, 1, 0, 1, 0)))

        do['layout'](layout)
        do['points'](0, 1, byref(corners), byref(c_uint(STRIDE)), byref(c_uint(0)))
        do['indices'](order, INDEX, 0)
        do['triangles'](4)
        do['vertex'](shaders[0][0], None, 0)
        do['pixel'](shaders[1][0], None, 0)
        do['constants'](0, 1, byref(self._view))
        do['pixel_constants'](0, 1, byref(self._view))
        do['textures'](0, 4, shown)
        do['samplers'](0, 1, byref(smooth))
        do['raster'](raster)

    @staticmethod
    def _check(result):
        if result < 0:
            raise OSError(f'Direct3D failed: {result & 0xffffffff:#x}')

    def _new(self, slot, kinds, *values):
        made = c_void_p()
        self._check(_call(self._device, slot, c_int, *kinds, c_void_p)(*values, byref(made)))
        self._made.append(made)
        return made

    def _buffer(self, size, bind, where=None):
        data = byref(Data(where, 0, 0)) if where else None
        return self._new(3, (c_void_p, c_void_p), byref(Buffer(size, 0, bind, 0, 0, 0)), data)

    def _resize(self, size):
        """The surfaces drawn into. The old ones are given back first, so memory does not grow."""
        self._do['targets'](0, None, None)
        self._release(self._sized)
        self._do['flush']()         # only now does the driver let go of them
        self._size, before = 0, len(self._made)
        ask = _call(self._device, 30, c_int, c_uint, c_uint, c_void_p)
        for samples in (SAMPLES, 4, 1):
            levels = c_uint()
            if ask(BGRA, samples, byref(levels)) >= 0 and levels.value:
                break

        def surface(kind, count, usage, bind, cpu):
            return self._new(5, (c_void_p, c_void_p), byref(Texture(size, size, 1, 1, kind, count, 0, usage, bind, cpu, 0)), None)

        try:
            self._drawn = surface(BGRA, samples, 0, TARGET, 0)
            depth = surface(DEPTH, samples, 0, DEPTHS, 0)
            self._flat = surface(BGRA, 1, 0, TARGET, 0)
            self._read = surface(BGRA, 1, 3, 0, 0x20000)
            self._target = self._new(9, (c_void_p, c_void_p), self._drawn, None)
            self._depth = self._new(10, (c_void_p, c_void_p), depth, None)
        finally:
            self._sized = self._made[before:]
            del self._made[before:]
        self._do['targets'](1, byref(self._target), self._depth)
        self._do['viewport'](1, (c_float * 6)(0, 0, size, size, 0, 1))
        self._size = size

    def draw(self, right, up, eye, size: int, colour=(0, 0, 0), level: float = 0.) -> QImage:
        """The mouse seen from a camera (three vectors), size pixels square, its light at a level from 0 to 1."""
        do = self._do
        if size != self._size:
            self._resize(size)
        view = (c_float * 48)(*right.toTuple(), self._white, *up.toTuple(), self._edge, *eye.toTuple(), FAR, *self._centre)
        view[44:47] = [c / 255 * level for c in colour]
        for i, (a, b, c) in enumerate(self._lights):
            view[16 + i * 4:19 + i * 4] = (right * a + up * b + eye * c).toTuple()
        do['update'](self._view, 0, None, view, 0, 0)
        do['clear'](self._target, (c_float * 4)())
        do['clear_depth'](self._depth, 1, 1., 0)
        do['draw'](self._count, 0, 0)
        do['resolve'](self._flat, 0, self._drawn, 0, BGRA)
        do['copy'](self._read, self._flat)
        got = Data()
        self._check(self._map(self._read, 0, 1, 0, byref(got)))
        try:
            pixels = (c_ubyte * (got.pitch * size)).from_address(got.data)
            return QImage(pixels, size, size, got.pitch, QImage.Format_ARGB32_Premultiplied).copy()
        finally:
            do['unmap'](self._read, 0)

    @staticmethod
    def _release(things):
        while things:
            _call(things.pop(), 2, c_uint)()

    def close(self):
        if self._context and self._made:
            _call(self._context, 110, None)()
            self._release(self._sized)
            keep = self._made[:2]
            self._release(self._made[2:])
            _call(self._context, 111, None)()       # surfaces go when the queue is flushed
            self._release(keep)
        self._made = []
        self._context = self._device = None
