"""SABI tray icon + menu (owned by UI).

Threading model
---------------
``run()`` owns the tray's message loop on the main thread. Everything else
(``set_state``, ``set_paused``, ``stop``) may be called from any thread and
never blocks: it records the wanted state under a lock and asks the tray
thread to redraw. On Windows that request is a posted window message, so all
icon/menu changes happen on the tray thread, and the menu is never rebuilt
while it is open. Requests that arrive in a burst (e.g. download progress)
collapse into one redraw.
"""

from __future__ import annotations

import logging
import sys
import threading

import pystray

from sabi.common import ActionCallback, PauseChangedCallback, TrayState
from sabi.ui.icons import render_icon

log = logging.getLogger(__name__)

APP_NAME = "SABI"

DEFAULT_STATUS = {
    TrayState.IDLE: "Ready",
    TrayState.RECORDING: "Listening…",
    TrayState.TRANSCRIBING: "Transcribing…",
    TrayState.ERROR: "Something went wrong",
}
PAUSED_STATUS = "Paused"

LABEL_PAUSE = "Pause listening"
LABEL_RESUME = "Resume listening"
LABEL_SETTINGS = "Settings"
LABEL_SETTINGS_SOON = "Settings (coming soon)"
LABEL_QUIT = "Quit SABI"

_TOOLTIP_MAX = 127  # Windows tray tooltips hold 127 characters plus a terminator


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class TrayApp:
    """The tray icon + menu. The whole user interface for the MVP.

    Menu actions are reported back to the App through the callbacks passed to
    the constructor. They may be called on the tray's thread and must return
    quickly; the App does any heavy work elsewhere.

    Menu:
      - status line (current state message, not clickable)
      - Pause listening / Resume listening -> ``on_pause_changed(new_paused)``
      - Settings                           -> ``on_open_settings()`` (greyed out if None)
      - Quit SABI                          -> ``on_quit()``

    On Quit, UI just calls ``on_quit``; the App shuts modules down and then
    calls ``stop()``.
    """

    def __init__(
        self,
        on_pause_changed: PauseChangedCallback,
        on_quit: ActionCallback,
        on_open_settings: ActionCallback | None = None,
    ) -> None:
        """Store callbacks and build the icon/menu. Does not show anything yet.

        Starts in ``TrayState.IDLE``, not paused. If ``on_open_settings`` is
        None, the Settings item is shown greyed out.
        """
        self._on_pause_changed = on_pause_changed
        self._on_quit = on_quit
        self._on_open_settings = on_open_settings

        # Wanted state (any thread writes, tray thread reads). Guarded by _lock.
        self._lock = threading.Lock()
        self._state = TrayState.IDLE
        self._message: str | None = None
        self._paused = False
        self._refresh_pending = False

        # Lifecycle. Guarded by _life_lock.
        self._life_lock = threading.Lock()
        self._ready = False  # tray loop is running and the icon is shown
        self._stop_requested = False
        self._started = False

        # Display bookkeeping: tray thread only on Windows; _apply_lock covers the fallback.
        self._apply_lock = threading.Lock()
        self._shown_icon_key: tuple[TrayState, bool] | None = None
        self._menu_depth = 0  # >0 while the menu (or another click) is being handled
        self._menu_dirty = False

        self._images = {
            (state, paused): render_icon(state, paused)
            for state in TrayState
            for paused in (False, True)
        }

        menu = pystray.Menu(
            pystray.MenuItem(lambda item: self._menu_text(self._status_text()), None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: LABEL_RESUME if self._is_paused() else LABEL_PAUSE,
                self._handle_pause_clicked,
            ),
            pystray.MenuItem(
                LABEL_SETTINGS if on_open_settings else LABEL_SETTINGS_SOON,
                self._handle_settings_clicked,
                enabled=on_open_settings is not None,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(LABEL_QUIT, self._handle_quit_clicked),
        )
        key = self._icon_key(TrayState.IDLE, False)
        self._icon = pystray.Icon(
            APP_NAME,
            icon=self._images[key],
            title=self._tooltip(self._status_text()),
            menu=menu,
        )
        self._shown_icon_key = key
        self._refresh_msg = self._install_win32_hooks()

    # ------------------------------------------------------------------ public

    def run(self) -> None:
        """Show the tray icon and run its event loop. Blocks until ``stop()``.

        The App calls this on the main thread, last thing in startup.
        """
        with self._life_lock:
            if self._stop_requested or self._started:
                return
            self._started = True
        try:
            self._icon.run(setup=self._on_loop_ready)
        finally:
            with self._life_lock:
                self._ready = False
                self._stop_requested = True

    def stop(self) -> None:
        """Remove the icon and make ``run()`` return. Thread-safe, idempotent."""
        with self._life_lock:
            if self._stop_requested:
                return
            self._stop_requested = True
            ready = self._ready
        # If the loop isn't ready yet, _on_loop_ready sees the flag and stops it.
        if ready:
            try:
                self._icon.stop()
            except Exception:
                log.exception("Could not stop the tray icon")

    def set_state(self, state: TrayState, message: str | None = None) -> None:
        """Change icon + status line. Thread-safe and non-blocking.

        ``message`` overrides the default status text for that state (e.g.
        "No microphone found", "Getting ready... 42%"). Passing None goes back
        to the default text.
        """
        state = TrayState(state)
        with self._lock:
            self._state = state
            self._message = message or None
        self._request_refresh()

    def set_paused(self, paused: bool) -> None:
        """Reflect pause state in the menu and icon. Thread-safe and non-blocking."""
        with self._lock:
            self._paused = bool(paused)
        self._request_refresh()

    # ------------------------------------------------------------ menu actions

    def _handle_pause_clicked(self, icon=None, item=None) -> None:
        with self._lock:
            self._paused = not self._paused
            new_paused = self._paused
        self._request_refresh()
        self._call_safely(self._on_pause_changed, new_paused)

    def _handle_settings_clicked(self, icon=None, item=None) -> None:
        if self._on_open_settings is not None:
            self._call_safely(self._on_open_settings)

    def _handle_quit_clicked(self, icon=None, item=None) -> None:
        self._call_safely(self._on_quit)

    @staticmethod
    def _call_safely(callback, *args) -> None:
        try:
            callback(*args)
        except Exception:
            log.exception("Tray menu callback failed")

    # ---------------------------------------------------------------- display

    def _is_paused(self) -> bool:
        with self._lock:
            return self._paused

    def _status_text(self) -> str:
        with self._lock:
            state, message, paused = self._state, self._message, self._paused
        if message:
            return message
        if paused and state is TrayState.IDLE:
            return PAUSED_STATUS
        return DEFAULT_STATUS[state]

    @staticmethod
    def _icon_key(state: TrayState, paused: bool) -> tuple[TrayState, bool]:
        # Pause only changes the idle look; active states always show what's happening.
        return (state, paused and state is TrayState.IDLE)

    @staticmethod
    def _tooltip(status: str) -> str:
        return _shorten(f"{APP_NAME} · {status}", _TOOLTIP_MAX)

    @staticmethod
    def _menu_text(text: str) -> str:
        # '&' marks a keyboard shortcut in Windows menus; show it literally.
        return _shorten(text, 80).replace("&", "&&")

    def _apply(self) -> None:
        """Push the wanted state to the tray. Runs on the tray thread (Windows)."""
        with self._apply_lock:
            self._apply_locked()

    def _apply_locked(self) -> None:
        with self._lock:
            self._refresh_pending = False
            key = self._icon_key(self._state, self._paused)
        icon = self._icon
        if key != self._shown_icon_key:
            icon.icon = self._images[key]
            self._shown_icon_key = key
        icon.title = self._tooltip(self._status_text())
        if self._menu_depth:
            self._menu_dirty = True  # rebuild once the menu has closed
        else:
            icon.update_menu()

    def _request_refresh(self) -> None:
        with self._life_lock:
            live = self._ready and not self._stop_requested
        if not live:
            return  # applied when the icon is first shown
        if self._refresh_msg is None:
            # Non-Windows fallback: apply directly from the calling thread.
            try:
                self._apply()
            except Exception:
                log.exception("Could not update the tray icon")
            return
        with self._lock:
            if self._refresh_pending:
                return
            self._refresh_pending = True
        try:
            from pystray._util import win32

            win32.PostMessage(self._icon._hwnd, self._refresh_msg, 0, 0)
        except Exception:
            with self._lock:
                self._refresh_pending = False
            log.exception("Could not request a tray update")

    # -------------------------------------------------------------- lifecycle

    def _on_loop_ready(self, icon) -> None:
        """pystray setup hook: runs on a helper thread once the loop is up."""
        with self._life_lock:
            if self._stop_requested:
                stop_now = True
            else:
                stop_now = False
                key = self._icon_key(self._state, self._paused)
                icon.icon = self._images[key]
                self._shown_icon_key = key
                icon.title = self._tooltip(self._status_text())
                icon.visible = True
                self._ready = True
        if stop_now:
            icon.stop()
        else:
            self._request_refresh()  # catch anything that changed meanwhile

    def _install_win32_hooks(self) -> int | None:
        """Route redraws through the tray thread on Windows.

        Returns the window message id used for redraw requests, or None when
        not on Windows (or the hook can't be installed).
        """
        if sys.platform != "win32":
            return None
        icon = self._icon
        try:
            from pystray._util import win32

            handlers = icon._message_handlers
            msg_id = win32.RegisterWindowMessage("SabiTrayRefresh")
            original_notify = handlers[win32.WM_NOTIFY]
        except Exception:
            log.warning("Tray updates will run on the caller's thread", exc_info=True)
            return None

        def on_refresh(wparam, lparam):
            try:
                self._apply()
            except Exception:
                log.exception("Could not update the tray icon")
            return 0

        def on_notify(wparam, lparam):
            # Clicks (incl. the open menu's modal loop) run inside here; don't
            # rebuild the menu under it, defer until it returns.
            self._menu_depth += 1
            try:
                return original_notify(wparam, lparam)
            finally:
                self._menu_depth -= 1
                if not self._menu_depth and self._menu_dirty:
                    self._menu_dirty = False
                    try:
                        icon.update_menu()
                    except Exception:
                        log.exception("Could not update the tray menu")

        handlers[msg_id] = on_refresh
        handlers[win32.WM_NOTIFY] = on_notify
        return msg_id
