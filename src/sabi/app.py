"""Wires the modules together (owned by Lead).

Phase 1: shell only. Phase 3 fills in the TODOs:
    hotkey -> record -> transcribe -> paste, updating the tray at each step.

Threads:
    main thread      -> TrayApp.run() (blocks until quit)
    input threads    -> HotkeyRecorder callbacks (must return fast)
    worker thread    -> model load, transcribe, paste (one job at a time)
"""

from __future__ import annotations

import logging

import numpy as np

from sabi.config import Settings

log = logging.getLogger(__name__)

ERROR_DISPLAY_S = 3.0  # how long the tray shows an error before returning to idle


class App:
    """Owns the modules and routes events between them."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        # TODO(phase 3): create modules, passing our handlers as callbacks:
        #   self.tray = TrayApp(on_pause_changed=self._on_pause_changed,
        #                       on_quit=self._on_quit)
        #   self.transcriber = Transcriber(settings.model, settings.device)
        #   self.recorder = HotkeyRecorder(settings,
        #                       on_recording_started=self._on_recording_started,
        #                       on_recording_finished=self._on_recording_finished,
        #                       on_recording_discarded=self._on_recording_discarded,
        #                       on_error=self._on_error)
        # TODO(phase 3): single worker thread + queue for load/transcribe/paste.

    def run(self) -> None:
        """Start everything and block in the tray loop until Quit."""
        # TODO(phase 3):
        #   1. start worker; queue transcriber.load(on_progress=...) ->
        #      tray.set_state(TRANSCRIBING, "Getting ready... N%"), then IDLE
        #   2. recorder.start()  (HotkeyError -> tray ERROR, keep tray running)
        #   3. tray.run()        (blocks on main thread)
        #   4. on return: recorder.stop(), stop worker
        raise NotImplementedError("App wiring lands in phase 3")

    # --- input callbacks (input threads: return fast) ---------------------

    def _on_recording_started(self) -> None:
        # TODO(phase 3): tray.set_state(TrayState.RECORDING)
        pass

    def _on_recording_finished(self, audio: np.ndarray, sample_rate: int) -> None:
        # TODO(phase 3): tray TRANSCRIBING; queue job on worker:
        #   text = transcriber.transcribe(audio, sample_rate)
        #   if text: result = paste_text(text); log result (never the text)
        #   tray IDLE; any SabiError -> self._show_error(str(exc))
        #   any other Exception -> log.exception + generic error message
        pass

    def _on_recording_discarded(self) -> None:
        # TODO(phase 3): tray.set_state(TrayState.IDLE)
        pass

    def _on_error(self, exc: Exception) -> None:
        # TODO(phase 3): self._show_error(...) using str(exc) for SabiError
        pass

    # --- tray callbacks -----------------------------------------------------

    def _on_pause_changed(self, paused: bool) -> None:
        # TODO(phase 3): recorder.set_paused(paused)
        pass

    def _on_quit(self) -> None:
        # TODO(phase 3): recorder.stop(); stop worker; tray.stop()
        pass

    # --- helpers ------------------------------------------------------------

    def _show_error(self, message: str) -> None:
        # TODO(phase 3): tray ERROR with message, back to IDLE after ERROR_DISPLAY_S
        # (threading.Timer), unless a newer state was set meanwhile.
        pass

    # Extension points (not MVP): cleanup step between transcribe and paste;
    # personal dictionary -> transcribe(prompt=...); correction log.
