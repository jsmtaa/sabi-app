"""Global hotkey hook (Windows low-level keyboard hook via pynput).

The hook callback runs on the hook thread and must return fast (Windows drops
slow hooks), so it only timestamps the event and hands it to ``on_event``.
The hotkey's own key events are swallowed so that, e.g., tapping Right Alt
doesn't open an app's menu bar. Other keys pass through untouched.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

from pynput import keyboard

from sabi.common import HotkeyError

log = logging.getLogger(__name__)

_WM_KEYDOWN, _WM_KEYUP, _WM_SYSKEYDOWN, _WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
_LLKHF_INJECTED = 0x10

# Friendly names -> pynput Key names. Any other pynput Key name also works
# ("scroll_lock", "pause", "insert", "f1".."f24", "menu", "caps_lock", ...).
_ALIASES = {
    "right_alt": "alt_r",
    "left_alt": "alt_l",
    "right_ctrl": "ctrl_r",
    "left_ctrl": "ctrl_l",
    "right_shift": "shift_r",
    "left_shift": "shift",
    "right_win": "cmd_r",
    "left_win": "cmd",
    "scrolllock": "scroll_lock",
    "capslock": "caps_lock",
    "numlock": "num_lock",
    "printscreen": "print_screen",
}
# Low-level hooks report left/right-specific virtual keys; map the generic
# ones to both sides.
_GENERIC_VKS = {
    0x10: {0xA0, 0xA1},  # SHIFT -> LSHIFT, RSHIFT
    0x11: {0xA2, 0xA3},  # CONTROL -> LCONTROL, RCONTROL
    0x12: {0xA4, 0xA5},  # MENU (alt) -> LMENU, RMENU
}


def hotkey_vks(name: str) -> frozenset[int]:
    """Map a hotkey name to the Windows virtual-key codes it matches.

    Raises ``HotkeyError`` for unknown names.
    """
    key_name = name.strip().lower().replace("-", "_").replace(" ", "_")
    key_name = _ALIASES.get(key_name, key_name)
    try:
        vk = keyboard.Key[key_name].value.vk
    except (KeyError, AttributeError):
        raise HotkeyError(f'Unknown hotkey "{name}"') from None
    if vk is None:
        raise HotkeyError(f'Unknown hotkey "{name}"')
    return frozenset(_GENERIC_VKS.get(vk, {vk}))


KeyEventCallback = Callable[[bool, float], None]
"""``(is_down, monotonic_time)``. Called on the hook thread; must be quick."""


class HotkeyHook:
    """Watches one hotkey system-wide. ``start`` / ``stop``."""

    def __init__(
        self,
        name: str,
        on_event: KeyEventCallback,
        should_swallow: Callable[[], bool] = lambda: True,
    ) -> None:
        self.vks = hotkey_vks(name)  # raises HotkeyError early
        self._on_event = on_event
        self._should_swallow = should_swallow
        self._listener: keyboard.Listener | None = None

    def start(self) -> None:
        if self._listener is not None:
            return
        listener = keyboard.Listener(win32_event_filter=self._filter)
        self._listener = listener
        try:
            listener.start()
            listener.wait()  # until the hook is installed (or failed)
            ok = listener.running
        except Exception as exc:
            self._listener = None
            raise HotkeyError("Couldn't set up the hotkey") from exc
        if not ok:
            self._listener = None
            raise HotkeyError("Couldn't set up the hotkey")

    def stop(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop()
            listener.join(timeout=2)

    def _filter(self, msg: int, data) -> bool:  # hook thread
        # Returning False tells pynput not to dispatch the event to its own
        # callbacks (we have none); the event still reaches other apps unless
        # we call suppress_event().
        if data.vkCode not in self.vks or data.flags & _LLKHF_INJECTED:
            return False
        if msg in (_WM_KEYDOWN, _WM_SYSKEYDOWN):
            is_down = True
        elif msg in (_WM_KEYUP, _WM_SYSKEYUP):
            is_down = False
        else:
            return False
        try:
            self._on_event(is_down, time.monotonic())
        except Exception:  # never let an error escape into the hook
            log.exception("Hotkey event handler failed")
        listener = self._listener
        if listener is not None and self._should_swallow():
            listener.suppress_event()  # raises; pynput returns 1 from the hook
        return False
