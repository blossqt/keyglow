"""Which keyboard preview the window uses. The raster Board is the default; KEYGLOW_GPU=gl or quick
tries a GPU prototype. The prototypes are imported only when asked for, so a normal start loads
nothing extra."""

from __future__ import annotations

import os

from .board import Board


def make_board() -> Board:
    wanted = os.environ.get('KEYGLOW_GPU', '')
    if wanted == 'gl':
        from .board_gl import make_board as make
        return make()
    if wanted == 'quick':
        from .board_quick import make_board as make
        return make()
    return Board()
