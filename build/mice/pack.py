"""Pack the meshes and pictures of the preview drawn live, and compile its shaders: pack.py FOLDER [picture size].
Run with Keyglow's PySide6 venv. FOLDER comes from solid.py and holds NAME.mesh (KGM1) and NAME-colour, -normal, -material and maybe -light.png."""
import ctypes
from pathlib import Path
import struct
import sys
import zlib

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

HERE = Path(__file__).parent
UI = HERE.parents[1] / 'app' / 'keyglow' / 'ui' / 'solid'
TEXTURE = int(sys.argv[2]) if len(sys.argv) > 2 else 1024
SAME = {'maya-x-v2': 'maya-x', 'op1-rgb': 'op1-8k'}      # the same shape in other colours
UI.mkdir(exist_ok=True)
for mesh in Path(sys.argv[1]).glob('*.mesh'):
    raw = mesh.read_bytes()
    magic, points, indices, _ = struct.unpack_from('<4s3I', raw)
    if magic != b'KGM1' or len(raw) != 16 + points * 20 + indices * 4:
        raise SystemExit(f'{mesh.name} is not a KGM1 mesh')
    shape = SAME.get(mesh.stem)
    if shape and mesh.with_name(f'{shape}.mesh').read_bytes() != raw:
        raise SystemExit(f'{mesh.stem} no longer has the shape of {shape}: change SAME here and SHAPE in solidmouse.py')
    if not shape:
        (UI / mesh.name).write_bytes(zlib.compress(raw, 9))
    for kind in ('colour', 'normal', 'material', 'light'):
        if (kind == 'light' and not mesh.with_name(f'{mesh.stem}-light.png').is_file()) or (kind == 'normal' and shape):
            continue
        image = QImage(str(mesh.with_name(f'{mesh.stem}-{kind}.png'))).convertToFormat(QImage.Format_RGB888)
        image = image.scaled(TEXTURE, TEXTURE, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        if image.isNull() or not image.save(str(UI / f'{mesh.stem}-{kind}.webp'), 'WEBP', 100):     # 100: lossless
            raise SystemExit(f'The {kind} picture of {mesh.stem} could not be saved')
compiler = ctypes.WinDLL('d3dcompiler_47')
source = (HERE / 'preview.hlsl').read_bytes()
for entry, target in (('vertex', 'vs_5_0'), ('pixel', 'ps_5_0')):
    code, errors = ctypes.c_void_p(), ctypes.c_void_p()
    failed = compiler.D3DCompile(source, ctypes.c_size_t(len(source)), None, None, None, entry.encode(), target.encode(),
                                 1 << 15, 0, ctypes.byref(code), ctypes.byref(errors))
    blob = errors if failed else code
    call = ctypes.cast(blob, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    where = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(call[3])(blob)
    size = ctypes.WINFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(call[4])(blob)
    data = ctypes.string_at(where, size)
    if failed:
        raise SystemExit(data.decode())
    (UI / f'{entry}.cso').write_bytes(data)
print({p.name: p.stat().st_size for p in UI.iterdir()})
