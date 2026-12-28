"""Keyglow's lighting for the motherboard, set again as Windows starts: `Keyglow.exe --apply-lighting`,
run by a sign-in task (suitestart.py), with no window, and gone in half a minute.

Why: an ASUS Aura board keeps only its *shutdown* lighting in its own memory. Once the PC is on
it shows its default rainbow until some program sets the lighting, so a colour saved to the
board does not come back after a restart (found on a PRIME B650M-A AX II, 2026-12-21). ASRock's
Polychrome boards keep it themselves, so they are left alone. RGB Fusion gets
one live update at sign-in when the user enables it."""

from __future__ import annotations

import time

from . import aura, fusion, pc

LOOK_FOR = 40.0         # s the board is waited for (USB is up well before this)
AGAIN = (5.0, 20.0)     # s after the first set: set again - ASUS's own services may set theirs late


def wanted():
    """The lighting to show, as the window would send it: the shared lighting while the board is
    synced (with another device), else what the Motherboard page last had - or None if the person
    never set one: the PC then keeps its own."""
    parts = pc.load()
    keyboard_sync, lighting, _ = pc.load_sync()
    board = parts['board']
    if board.sync and (keyboard_sync or parts['ram'].sync) and lighting is not None:
        return pc.follow('board', lighting)
    if 'board' in pc.load_unset():
        return None
    return pc.replace(board, sync=False)


def find_board():
    return fusion.find() or aura.find()


def run(find=find_board, sleep=time.sleep, clock=time.monotonic) -> int:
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
        if isinstance(board, fusion.Board):
            if not part.partial:
                board.apply(part)
            return 0
        def apply():
            if part.zones or part.partial:
                pc.apply_zones(board, part)
            else:
                board.set(*pc.board_effect(part))

        apply()
        done = 0.0
        for at in AGAIN:
            sleep(at - done)
            done = at
            apply()
    finally:
        board.close()
    return 0
