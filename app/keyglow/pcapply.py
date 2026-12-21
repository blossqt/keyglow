"""Keyglow's lighting for the motherboard, set again as Windows starts: `Keyglow.exe --apply-lighting`,
run by a sign-in task (suitestart.py), with no window, and gone in half a minute.

Why: an ASUS Aura board keeps only its *shutdown* lighting in its own memory. Once the PC is on
it shows its default rainbow until some program sets the lighting, so a colour saved to the
board does not come back after a restart (found on a PRIME B650M-A AX II, 2026-12-21). ASRock's
Polychrome boards keep it themselves, so they are left alone."""

from __future__ import annotations

import time

from . import aura, pc
from . import state as st

LOOK_FOR = 40.0         # s the board is waited for (USB is up well before this)
AGAIN = (5.0, 20.0)     # s after the first set: set again - ASUS's own services may set theirs late


def wanted():
    """The lighting to show - what the Motherboard page last had (the shared lighting, if synced) -
    or None if the person never set one: the PC then keeps its own."""
    if not isinstance(pc._read().get('board'), dict):
        return None
    parts = pc.load()
    _, lighting, _ = pc.load_sync()
    return pc.resolved('board', parts['board'], lighting or st.State())


def run(find=aura.find, sleep=time.sleep, clock=time.monotonic) -> int:
    part = wanted()
    if part is None:
        return 0
    end = clock() + LOOK_FOR
    board = None
    while board is None and clock() < end:
        try:
            board = find()
        except Exception:
            board = None
        if board is None:
            sleep(2.0)
    if board is None:
        return 1
    try:
        effect = pc.board_effect(part)
        board.set(*effect)
        done = 0.0
        for at in AGAIN:
            sleep(at - done)
            done = at
            board.set(*effect)
    finally:
        board.close()
    return 0
