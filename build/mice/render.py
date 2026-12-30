"""Regenerate the optional turntable resource. Run with Keyglow's PySide6 venv and MinGW g++."""
from pathlib import Path
import subprocess
import PySide6
import tempfile
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[2]
MODELS = ('maya-x', 'maya-x-v2', 'r1-s', 'op1-8k', 'op1-rgb')
WIDTH = 640         # the page draws them at 360: sharp up to 175% scaling
LIT = ('op1-rgb',)  # also rendered as light alone
LIGHT_WIDTH = 320   # light is soft, so half the size is enough


def build(folder):
    renderer = folder / 'studio.exe'
    source = Path(__file__).with_name('studio.cpp')
    subprocess.run(['g++', '-O3', '-std=c++17', str(source), '-lgdiplus', '-o', str(renderer)], check=True)
    rows = (1, 8, 12, 20, 24, 28, 32, 32, 36, 36, 36, 32, 32, 28, 24, 20, 12, 8, 1)
    jobs = [(i, name, row, col, count) for i, name in enumerate(MODELS)
            for row, count in enumerate(rows) for col in range(count)]

    def render(job):
        index, name, row, col, count = job
        stem = f'{name}-{row}-{col}'
        png = stem + '.png'
        subprocess.run([str(renderer), str(index), str(WIDTH), str(col * 360 / count),
                        str(row * 10 - 90), png], cwd=folder, check=True)
        entry = encode(png, stem + '.webp')
        if name in LIT:     # the same view of its light alone, grey, for the page to colour
            png = f'{name}-light-{row}-{col}.png'
            subprocess.run([str(renderer), str(index), str(LIGHT_WIDTH), str(col * 360 / count),
                            str(row * 10 - 90), png, 'light'], cwd=folder, check=True)
            entry += encode(png, f'{name}-light-{row}-{col}.webp')
        return entry

    def encode(png, path):
        image = QImage(str(folder / png))
        if image.isNull() or not image.save(str(folder / path), 'WEBP', 75):
            raise RuntimeError(f'Could not encode {path}')
        return f'<file>{path}</file>'

    with ThreadPoolExecutor(max_workers=3) as pool:
        entries = list(pool.map(render, jobs))
    manifest = folder / 'mice.qrc'
    manifest.write_text('<RCC><qresource prefix="/keyglow/mice">' + ''.join(entries) + '</qresource></RCC>')
    output = ROOT / 'app' / 'keyglow' / 'ui' / 'mice.rcc'
    rcc = Path(PySide6.__file__).with_name('rcc.exe')
    subprocess.run([str(rcc), '--binary', '--no-compress', str(manifest), '-o', str(output)], check=True)
    print(f'{sum(e.count("<file>") for e in entries)} pictures, {output.stat().st_size} bytes')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as work:
        build(Path(work))
