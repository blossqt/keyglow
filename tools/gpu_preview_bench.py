"""Runs the real Board (raster) or GlBoard (GPU) animating the default rainbow for N seconds and
prints the process CPU time used per second and the frames painted.

  python tools/gpu_preview_bench.py --mode raster --seconds 10
  python tools/gpu_preview_bench.py --mode gl --seconds 10

CPU time is this process's (time.process_time: the GPU's own work and the driver's threads that
run elsewhere are not all counted; compare with Task Manager's GPU column too). Windows-safe."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault('KEYGLOW_DATA', tempfile.mkdtemp(prefix='keyglow-bench-'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('raster', 'gl'), default='raster')
    ap.add_argument('--seconds', type=float, default=10.0)
    ap.add_argument('--size', default='900x340')
    args = ap.parse_args()
    width, height = (int(v) for v in args.size.lower().split('x'))

    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv)
    from keyglow import state as st
    from keyglow.ui import board as bd, board_gl
    from keyglow.ui import anim

    if args.mode == 'gl':
        if not board_gl.gl_available():
            print('no OpenGL context available: cannot run --mode gl')
            return 2
        board = board_gl.GlBoard()
    else:
        board = bd.Board()
    frames = [0]
    cls = type(board)
    real = cls._paint_picture

    def counted(self, p, lit, shapes):
        frames[0] += 1
        return real(self, p, lit, shapes)
    cls._paint_picture = counted
    anim.Clock.active = lambda self: True        # the window is never "behind": paint at full rate
    board.resize(width, height)
    board.show_state(st.State())            # the default state: the rainbow, animating
    board.show()
    app.processEvents()
    board._clock.sync()

    start, cpu0 = time.perf_counter(), time.process_time()
    last_wall, last_cpu, last_frames = start, cpu0, 0
    while time.perf_counter() - start < args.seconds:
        app.processEvents()
        time.sleep(0.002)
        now = time.perf_counter()
        if now - last_wall >= 1.0:
            cpu = time.process_time()
            print(f'{now - start:5.1f}s  cpu {cpu - last_cpu:.3f} s/s  frames {frames[0] - last_frames}')
            last_wall, last_cpu, last_frames = now, cpu, frames[0]
    wall, cpu = time.perf_counter() - start, time.process_time() - cpu0
    print(f'mode={args.mode} size={width}x{height} wall={wall:.1f}s cpu={cpu:.2f}s '
          f'cpu/s={cpu / wall:.3f} frames={frames[0]} ({frames[0] / wall:.1f} fps)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
