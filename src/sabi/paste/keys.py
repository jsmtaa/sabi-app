"""Synthetic keystrokes for pasting (Windows SendInput).

Each paste is sent as ONE SendInput batch (release held modifiers + the paste
chord), so real keyboard input can't interleave with it.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from sabi.common import PasteMethod

_user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0

VK_SHIFT_L, VK_SHIFT_R = 0xA0, 0xA1
VK_CTRL_L, VK_CTRL_R = 0xA2, 0xA3
VK_ALT_L, VK_ALT_R = 0xA4, 0xA5
VK_WIN_L, VK_WIN_R = 0x5B, 0x5C
VK_INSERT = 0x2D
VK_V = 0x56
VK_NONE = 0xE8  # unassigned; tapped to stop a lone Alt/Win release opening a menu

_EXTENDED = {VK_CTRL_R, VK_ALT_R, VK_WIN_L, VK_WIN_R, VK_INSERT}
MODIFIERS = (VK_SHIFT_L, VK_SHIFT_R, VK_CTRL_L, VK_CTRL_R, VK_ALT_L, VK_ALT_R, VK_WIN_L, VK_WIN_R)

ULONG_PTR = ctypes.c_size_t


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]  # fmt: skip


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]  # fmt: skip


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


_user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
_user32.SendInput.restype = wintypes.UINT
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = ctypes.c_short
_user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
_user32.MapVirtualKeyW.restype = wintypes.UINT

# (vk, key_up) steps for each paste method
_CHORDS: dict[PasteMethod, tuple[int, ...]] = {
    PasteMethod.CTRL_V: (VK_CTRL_L, VK_V),
    PasteMethod.CTRL_SHIFT_V: (VK_CTRL_L, VK_SHIFT_L, VK_V),
    PasteMethod.SHIFT_INSERT: (VK_SHIFT_L, VK_INSERT),
}


def _key(vk: int, up: bool) -> _INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0)
    scan = _user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC) & 0xFF
    inp = _INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = _KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def held_modifiers() -> list[int]:
    """Modifier keys that are down right now (physically or logically)."""
    return [vk for vk in MODIFIERS if _user32.GetAsyncKeyState(vk) & 0x8000]


def build_events(method: PasteMethod, held: list[int]) -> list[tuple[int, bool]]:
    """The (vk, key_up) sequence: release ``held`` modifiers, then the paste chord.

    Pure, for tests. If Alt or Win is among the released keys, a no-op key is
    tapped first so the lone release doesn't activate a menu bar / Start menu.
    """
    events: list[tuple[int, bool]] = []
    if any(vk in (VK_ALT_L, VK_ALT_R, VK_WIN_L, VK_WIN_R) for vk in held):
        events += [(VK_NONE, False), (VK_NONE, True)]
    events += [(vk, True) for vk in held]
    chord = _CHORDS.get(method, ())
    events += [(vk, False) for vk in chord]
    events += [(vk, True) for vk in reversed(chord)]
    return events


def send_paste(method: PasteMethod) -> None:
    """Release held modifiers and send ``method``'s chord to the focused window."""
    events = build_events(method, held_modifiers())
    if not events:
        return
    arr = (_INPUT * len(events))(*(_key(vk, up) for vk, up in events))
    sent = _user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))
    if sent != len(events):
        raise OSError(f"SendInput sent {sent}/{len(events)} events (error {ctypes.get_last_error()})")
