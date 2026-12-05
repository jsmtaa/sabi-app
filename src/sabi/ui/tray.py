"""Stub: interface for the tray app. UI replaces the bodies.

Icons: draw in code or ship small PNGs under ``src/sabi/ui/assets/``.
"""

from __future__ import annotations

from sabi.common import ActionCallback, PauseChangedCallback, TrayState


class TrayApp:
    """The tray icon + menu. The whole user interface for the MVP.

    Menu actions are reported back to the App through the callbacks passed to
    the constructor. They may be called on the tray's thread and must return
    quickly; the App does any heavy work elsewhere.

    Menu (labels are UI's call, keep them short and brand-safe):
      - status line (current state message, not clickable)
      - Pause listening / Resume listening -> ``on_pause_changed(new_paused)``
      - Settings                           -> ``on_open_settings()`` (placeholder OK)
      - Quit                               -> ``on_quit()``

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
        None, the Settings item is hidden or disabled.
        """
        raise NotImplementedError

    def run(self) -> None:
        """Show the tray icon and run its event loop. Blocks until ``stop()``.

        The App calls this on the main thread, last thing in startup.
        """
        raise NotImplementedError

    def stop(self) -> None:
        """Remove the icon and make ``run()`` return. Thread-safe, idempotent."""
        raise NotImplementedError

    def set_state(self, state: TrayState, message: str | None = None) -> None:
        """Change icon + status line. Thread-safe and non-blocking.

        ``message`` overrides the default status text for that state. The App
        uses it for e.g. error text ("No microphone found") and model loading
        ("Getting ready... 42%", shown with ``TRANSCRIBING``). The App decides
        when to go from ``ERROR`` back to ``IDLE``; UI just shows what it's told.
        """
        raise NotImplementedError

    def set_paused(self, paused: bool) -> None:
        """Reflect pause state in the menu (and optionally the icon). Thread-safe.

        UI flips its own menu label when the user clicks Pause/Resume before
        calling ``on_pause_changed``; this method lets the App force it.
        """
        raise NotImplementedError
