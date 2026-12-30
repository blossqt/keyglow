"""The real ATK VXE R1 S: changes each setting, reads it back and puts it back, then checks that the
mouse holds what it did before. With --read, only reads."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from keyglow import atk, lamzu  # noqa: E402

mouse = atk.open_first()
if mouse is None:
    sys.exit('no mouse')
end = time.monotonic() + 40
while True:                             # move the mouse: asleep, it does not answer
    try:
        before = mouse.read()
        break
    except TimeoutError:
        if time.monotonic() > end:
            sys.exit('the mouse is asleep')
print('before', before, mouse.battery())
if '--read' in sys.argv:
    sys.exit()


def raw():
    return mouse._load()[1:]


held = raw()
first = before.stages[0]
changes = [dict(debounce=4 if before.debounce != 4 else 8), dict(sleep=60 if before.sleep != 60 else 120),
           dict(lod=1.0 if before.lod == 2.0 else 2.0), dict(polling=500 if before.polling != 500 else 1000),
           dict(stages=(lamzu.Stage(first.dpi + 50, first.color),) + before.stages[1:]),
           dict(active=(before.active + 1) % len(before.stages)),
           dict(stages=before.stages + (lamzu.Stage(6400),))]
changes += [dict(switches={**before.switches, name: not on}) for name, on in before.switches.items()]
try:
    for change in changes:
        new = before.with_(**change)
        started = time.perf_counter()
        mouse.apply(before, new)        # reads back, and raises if it did not hold
        took = time.perf_counter() - started
        mouse.apply(new, before)
        print('ok', ', '.join(change), f'{took * 1000:.0f} ms')
finally:
    now = mouse.read()
    if now != before:
        mouse.apply(now, before)
    after = raw()
    print('restored', after == held)
    if after != held:
        print(held[0].hex(' '), after[0].hex(' '), held[1].hex(' '), after[1].hex(' '), sep='\n')
    mouse.close()
