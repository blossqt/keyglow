"""CPU cost of the animated keyboard preview: Board (raster, QPainter) or QuickBoard (Qt Quick, GPU).

    python tools/gpu_preview_bench_quick.py --mode raster|quick [--seconds 10] [--size 900x340]
    (Linux box with no GPU:  xvfb-run -a -s "-screen 0 1280x800x24" python3 -I tools/gpu_preview_bench_quick.py --mode quick)

Shows the board in a real window with the default (rainbow) state, keeps it animating, and prints
process CPU seconds per wall second (time.process_time: this process, all threads, user+system),
frames painted/swapped and the Python time spent in the per-frame push. The window must be visible
and not covered (the clock stops otherwise). GPU time is NOT in process_time: read it in Task Manager
(GPU engine) next to this number."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout  # noqa: E402

from keyglow import state as st  # noqa: E402
from keyglow.ui import anim, board as raster  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('raster', 'quick'), required=True)
    ap.add_argument('--seconds', type=float, default=10.0)
    ap.add_argument('--size', default='900x340')
    args = ap.parse_args()
    w, h = (int(v) for v in args.size.lower().split('x'))

    app = QApplication(sys.argv)
    anim.Clock.active = lambda self: True        # never 'behind': paint at full rate
    frames = [0]
    pushes = [0, 0.0]               # count, seconds inside _tick (colours + push)

    if args.mode == 'quick':
        from keyglow.ui import board_quick as bq
        board = bq.QuickBoard()
        board._view.quickWindow().afterRendering.connect(lambda: frames.__setitem__(0, frames[0] + 1))
    else:
        class Counting(raster.Board):
            def paintEvent(self, event):
                frames[0] += 1
                super().paintEvent(event)
        board = Counting()

    real_tick = board._tick

    def timed_tick():
        t = time.perf_counter()
        real_tick()
        pushes[0] += 1
        pushes[1] += time.perf_counter() - t
    board._clock._tick = timed_tick

    host = QWidget()
    QVBoxLayout(host).addWidget(board)
    host.resize(w, h)
    host.show()
    board.show_state(st.State())            # the default rainbow, animating
    host.raise_()
    host.activateWindow()

    def spin(seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            QCoreApplication.processEvents(QEventLoop.AllEvents, 5)
            time.sleep(0.001)

    spin(1.0)                               # warm-up (shader compile, first frames)
    print('mode=%s size=%dx%d clock_running=%s' % (args.mode, w, h, board._clock.timer.isActive()))
    wall0, cpu0 = time.perf_counter(), time.process_time()
    f0, p0 = frames[0], tuple(pushes)
    for second in range(int(args.seconds)):
        w1, c1, f1 = time.perf_counter(), time.process_time(), frames[0]
        spin(1.0)
        print('  t=%2ds cpu/s=%.3f frames=%d' % (second + 1, (time.process_time() - c1) / (time.perf_counter() - w1),
                                                frames[0] - f1))
    wall, cpu = time.perf_counter() - wall0, time.process_time() - cpu0
    n, secs = pushes[0] - p0[0], pushes[1] - p0[1]
    print('total: cpu/s=%.3f  frames/s=%.1f  tick/s=%.1f  tick(colours+push)=%.3f ms each'
          % (cpu / wall, (frames[0] - f0) / wall, n / wall, secs / max(n, 1) * 1000))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
