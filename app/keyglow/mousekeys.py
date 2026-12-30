"""What a mouse button can do, as the Mouse page shows it and a mouse's protocol writes it."""

from __future__ import annotations

from dataclasses import dataclass

LEFT, RIGHT, MIDDLE, BACK, FORWARD = range(5)

# Simple jobs, by the name kept in Button.kind -> what the page calls them. In the page's order.
JOBS = {
    'left': 'Left click', 'right': 'Right click', 'middle': 'Middle click', 'back': 'Back', 'forward': 'Forward',
    'dpi_cycle': 'Next DPI stage', 'dpi_up': 'DPI up', 'dpi_down': 'DPI down',
    'scroll_up': 'Scroll up', 'scroll_down': 'Scroll down', 'scroll_left': 'Scroll left', 'scroll_right': 'Scroll right',
    'profile_next': 'Next profile', 'profile_previous': 'Previous profile',
    'profile_2': 'Profile 2', 'profile_3': 'Profile 3', 'profile_4': 'Profile 4',
    'off': 'Off',
}
# Jobs with details of their own: 'keys' (a shortcut), 'fire' (repeated clicks), 'macro', and 'other':
# something Keyglow does not know, kept as found and never written.
DETAILED = {'keys': 'Keyboard shortcut', 'fire': 'Rapid fire', 'macro': 'Macro', 'other': 'Other'}

MODIFIERS = {0x01: 'Ctrl', 0x02: 'Shift', 0x04: 'Alt', 0x08: 'Win',
             0x10: 'Right Ctrl', 0x20: 'Right Shift', 0x40: 'Right Alt', 0x80: 'Right Win'}
MODIFIER_USAGES = {0xE0 + i: name for i, name in enumerate(MODIFIERS.values())}

# USB keyboard usage -> name.
KEYS = {0x04 + i: chr(ord('A') + i) for i in range(26)}
KEYS |= {0x1E + i: '1234567890'[i] for i in range(10)}
KEYS |= {0x28: 'Enter', 0x29: 'Esc', 0x2A: 'Backspace', 0x2B: 'Tab', 0x2C: 'Space', 0x2D: '-', 0x2E: '=',
         0x2F: '[', 0x30: ']', 0x31: '\\', 0x33: ';', 0x34: "'", 0x35: '`', 0x36: ',', 0x37: '.', 0x38: '/',
         0x39: 'Caps Lock', 0x46: 'Print Screen', 0x47: 'Scroll Lock', 0x48: 'Pause', 0x49: 'Insert',
         0x4A: 'Home', 0x4B: 'Page Up', 0x4C: 'Delete', 0x4D: 'End', 0x4E: 'Page Down', 0x4F: 'Right',
         0x50: 'Left', 0x51: 'Down', 0x52: 'Up', 0x53: 'Num Lock', 0x54: 'Num /', 0x55: 'Num *', 0x56: 'Num -',
         0x57: 'Num +', 0x58: 'Num Enter', 0x63: 'Num .', 0x64: 'ISO \\', 0x65: 'Menu'}
KEYS |= {0x3A + i: f'F{i + 1}' for i in range(12)} | {0x68 + i: f'F{i + 13}' for i in range(12)}
KEYS |= {0x59 + i: f'Num {(i + 1) % 10}' for i in range(10)}

ACTIONS_MAX = 70
REPEATS = {'loop': 'A number of times', 'hold': 'While held', 'toggle': 'Until pressed again',
           'any': 'Until any button is pressed'}


@dataclass(frozen=True)
class Action:
    """One step of a macro: kind 'key' (code: USB usage, modifiers included), 'button' (code: LEFT..FORWARD)
    or 'scroll' (code: 1 up, -1 down; down is True). delay: ms to wait after it."""
    kind: str
    code: int
    down: bool = True
    delay: int = 30


@dataclass(frozen=True)
class Macro:
    actions: tuple[Action, ...]
    repeat: str = 'loop'
    count: int = 1                      # for 'loop'


@dataclass(frozen=True)
class Button:
    kind: str
    modifiers: int = 0                  # 'keys': the MODIFIERS bits
    key: int = 0                        # 'keys': a USB usage, or 0 for modifiers alone
    count: int = 0                      # 'fire': clicks
    interval: int = 0                   # 'fire': ms
    macro: Macro | None = None          # 'macro'
    raw: bytes = b''                    # 'other': as the mouse stores it


def shortcut_name(modifiers: int, key: int) -> str:
    parts = [name for bit, name in MODIFIERS.items() if modifiers & bit]
    if key:
        parts.append(KEYS.get(key, f'Key {key:#04x}'))
    return ' + '.join(parts) or 'None'
