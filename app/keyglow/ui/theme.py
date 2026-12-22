"""Colours for Keyglow's window, following Windows' light or dark mode.

They are the suite's, from suitetheme.py - the shared file Hanami keeps in step across the
suite's apps (its tests/check_copies.py) - and Keyglow adds none of its own.
"""

from pathlib import Path

from .suitetheme import *  # noqa: F401,F403 - the suite's look, used as theme.<name>

BLOSSOM = str(Path(__file__).with_name('blossom.bloom'))     # the window's flower, a Kawazu (suitebloom.py)
