"""Wires the modules together (owned by Lead).

    hotkey -> record -> transcribe -> paste, updating the tray at each step.

Threads:
    main thread      -> TrayApp.run() (blocks until quit)
    input thread     -> HotkeyRecorder callbacks (must return fast)
    tray thread      -> menu callbacks (must return fast; same as main on Windows)
    worker thread    -> model load, transcribe, paste (one job at a time, in order)
    timer threads    -> clear an error message after ERROR_DISPLAY_S

Tray state is derived in one place (``_refresh_tray``) from a few flags, so
callbacks arriving from different threads can never leave it stale:

    error shown          -> ERROR (until its timer runs out or a new recording starts)
    hotkey failed        -> ERROR (stays: dictation is off until SABI restarts)
    recording            -> RECORDING
    clips being handled  -> TRANSCRIBING
    model still loading  -> TRANSCRIBING "Getting ready... N%"
    otherwise            -> IDLE

Privacy: the dictated text is never logged, only its length.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable

import numpy as np

import sabi.paste
from sabi.common import PasteMethod, SabiError, TrayState
from sabi.config import Settings
from sabi.input import HotkeyRecorder
from sabi.transcription import Transcriber
from sabi.ui import TrayApp

log = logging.getLogger(__name__)

ERROR_DISPLAY_S = 4.0  # how long the tray shows an error before returning to idle
WORKER_JOIN_S = 5.0  # how long Quit waits for a job in progress before giving up
GENERIC_ERROR = "Something went wrong. Please try again."
PASTE_ERROR = "Couldn't paste the text. Please try again."
HOTKEY_OFF_HINT = "Dictation is off until SABI restarts."  # fits the 80-char menu line

_STOP = object()


class App:
    """Owns the modules and routes events between them."""

    def __init__(
        self,
        settings: Settings,
        *,
        tray: TrayApp | None = None,
        transcriber: Transcriber | None = None,
        recorder: HotkeyRecorder | None = None,
        paste_text: Callable[[str], sabi.paste.PasteResult] | None = None,
    ) -> None:
        """Create the modules. The keyword arguments let tests swap in fakes."""
        self.settings = settings
        self.tray = tray or TrayApp(on_pause_changed=self._on_pause_changed, on_quit=self._on_quit)
        self.transcriber = transcriber or Transcriber(settings.model, settings.device)
        self.recorder = recorder or HotkeyRecorder(
            settings,
            on_recording_started=self._on_recording_started,
            on_recording_finished=self._on_recording_finished,
            on_recording_discarded=self._on_recording_discarded,
            on_error=self._on_error,
        )
        self._paste_text = paste_text or sabi.paste.paste_text

        # Tray-state flags, guarded by _lock.
        self._lock = threading.Lock()
        self._recording = False
        self._pending = 0  # clips queued or being transcribed/pasted
        self._loading = False
        self._load_pct: int | None = None
        self._error: str | None = None
        self._error_token = 0  # bumps on every new error, so old timers do nothing
        self._error_timer: threading.Timer | None = None
        self._hotkey_error: str | None = None  # stays on screen: no hotkey, no dictation
        self._stopping = False

        self._jobs: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="sabi-worker", daemon=True)

    # --- lifecycle ----------------------------------------------------------

    def run(self) -> None:
        """Start everything and block in the tray loop until Quit."""
        self.start()
        try:
            self.tray.run()  # main thread, blocks until tray.stop()
        finally:
            self.shutdown()

    def start(self) -> None:
        """Start the worker (model load first) and the hotkey. Never raises."""
        self._worker.start()
        with self._lock:
            self._loading = True
        self._refresh_tray()
        self._jobs.put(self._load_model)
        try:
            sabi.paste.set_app_shortcuts(self.settings.paste_shortcuts)
        except Exception:
            log.exception("Could not apply per-app paste shortcuts")
        threading.Thread(target=self._warm_up_paste, name="sabi-paste-warmup", daemon=True).start()
        try:
            self.recorder.start()
        except SabiError as exc:
            log.error("Hotkey could not start: %r", exc.__cause__ or exc)
            self._set_hotkey_error(str(exc))
        except Exception:
            log.exception("Hotkey could not start")
            self._set_hotkey_error(GENERIC_ERROR)

    def shutdown(self) -> None:
        """Stop the hotkey, drop queued clips and stop the worker. Idempotent."""
        self._begin_stop()
        try:
            self.recorder.stop()
        except Exception:
            log.exception("Could not stop the hotkey")
        self._jobs.put(_STOP)
        if self._worker.is_alive() and self._worker is not threading.current_thread():
            self._worker.join(timeout=WORKER_JOIN_S)
            if self._worker.is_alive():
                log.warning("Worker still busy after %.0fs; exiting anyway", WORKER_JOIN_S)

    def _begin_stop(self) -> None:
        """Mark the app as stopping: new clips and errors are ignored from now on."""
        with self._lock:
            self._stopping = True
            self._error_token += 1
            timer, self._error_timer = self._error_timer, None
        if timer is not None:
            timer.cancel()

    # --- input callbacks (input thread: return fast) ------------------------

    def _on_recording_started(self) -> None:
        with self._lock:
            self._recording = True
            self._error = None  # a new recording replaces any error on display
        self._refresh_tray()

    def _on_recording_finished(self, audio: np.ndarray, sample_rate: int) -> None:
        released = time.perf_counter()
        with self._lock:
            self._recording = False
            if self._stopping:
                return
            self._pending += 1
        self._refresh_tray()
        self._jobs.put(lambda: self._handle_clip(audio, sample_rate, released))

    def _on_recording_discarded(self) -> None:
        # May come from the thread running recorder.stop() (Quit / pause), so it
        # must only flip flags; tray.set_state never blocks.
        with self._lock:
            self._recording = False
        self._refresh_tray()

    def _on_error(self, exc: Exception) -> None:
        with self._lock:
            self._recording = False  # mic errors end the recording
        if isinstance(exc, SabiError):
            log.warning("Input error: %r", exc.__cause__ or exc)
            self._show_error(str(exc))
        else:
            log.error("Input error", exc_info=exc)
            self._show_error(GENERIC_ERROR)

    # --- tray callbacks (tray thread: return fast) --------------------------

    def _on_pause_changed(self, paused: bool) -> None:
        log.info("Listening %s", "paused" if paused else "resumed")
        self.recorder.set_paused(paused)

    def _on_quit(self) -> None:
        log.info("Quit requested")
        self._begin_stop()
        try:
            self.recorder.stop()
        except Exception:
            log.exception("Could not stop the hotkey")
        self._jobs.put(_STOP)  # worker finishes its current job, then exits
        self.tray.stop()  # run() returns and joins the worker in shutdown()

    # --- worker thread --------------------------------------------------------

    def _work(self) -> None:
        while True:
            job = self._jobs.get()
            if job is _STOP:
                return
            with self._lock:
                stopping = self._stopping
            if stopping:
                continue  # drop queued work after Quit (until _STOP arrives)
            try:
                job()
            except Exception:  # jobs handle their own errors; this is a last guard
                log.exception("Worker job failed")
                self._show_error(GENERIC_ERROR)

    def _load_model(self) -> None:
        start = time.perf_counter()
        try:
            self.transcriber.load(on_progress=self._on_load_progress)
        except SabiError as exc:
            log.error("Speech model failed to load: %r", exc.__cause__ or exc)
            self._show_error(str(exc))
        except Exception:
            log.exception("Speech model failed to load")
            self._show_error(GENERIC_ERROR)
        else:
            log.info(
                "Speech model %s ready on %s/%s in %.0f ms",
                self.transcriber.model_name,
                self.transcriber.active_device,
                self.transcriber.active_compute_type,
                (time.perf_counter() - start) * 1000,
            )
        finally:
            with self._lock:
                self._loading = False
                self._load_pct = None
            self._refresh_tray()

    def _on_load_progress(self, fraction: float | None) -> None:
        pct = None if fraction is None else max(0, min(100, int(fraction * 100)))
        with self._lock:
            if pct == self._load_pct:
                return
            self._load_pct = pct
        self._refresh_tray()

    def _handle_clip(self, audio: np.ndarray, sample_rate: int, released: float) -> None:
        """Transcribe one clip and paste it. Runs on the worker thread."""
        record_s = audio.size / sample_rate if sample_rate else 0.0
        try:
            t0 = time.perf_counter()
            text = self.transcriber.transcribe(audio, sample_rate)
            t1 = time.perf_counter()
            if not text:
                log.info(
                    "No speech in %.2f s recording (transcribe %.0f ms); nothing pasted",
                    record_s,
                    (t1 - t0) * 1000,
                )
                return
            with self._lock:
                stopping = self._stopping
            if stopping:
                log.info("Quit during transcription; nothing pasted")
                return
            result = self._paste_text(text)
            t2 = time.perf_counter()
            log.info(
                "Dictation: record %.2f s, wait %.0f ms, transcribe %.0f ms, paste %.0f ms, "
                "total %.0f ms from key release; %d chars -> %s target via %s",
                record_s,
                (t0 - released) * 1000,
                (t1 - t0) * 1000,
                (t2 - t1) * 1000,
                (t2 - released) * 1000,
                len(text),
                result.target.value,
                result.method.value,
            )
            if not result.success:
                log.warning("Paste failed: %s", result.error)
                self._show_error(PASTE_ERROR)
            elif result.method is PasteMethod.NONE:
                log.info("Nothing to paste after target formatting")
        except SabiError as exc:
            log.warning("Dictation failed: %r", exc.__cause__ or exc)
            self._show_error(str(exc))
        except Exception:
            log.exception("Dictation failed")
            self._show_error(GENERIC_ERROR)
        finally:
            with self._lock:
                self._pending -= 1
            self._refresh_tray()

    @staticmethod
    def _warm_up_paste() -> None:
        try:
            sabi.paste.warm_up()
        except Exception:
            log.debug("Paste warm-up failed", exc_info=True)

    # --- tray state ---------------------------------------------------------

    def _show_error(self, message: str) -> None:
        """Show ``message`` as ERROR, then go back to the normal state."""
        with self._lock:
            if self._stopping:
                return
            self._error = message or GENERIC_ERROR
            self._error_token += 1
            token = self._error_token
            timer = threading.Timer(ERROR_DISPLAY_S, self._clear_error, args=(token,))
            timer.name = "sabi-error-timer"
            timer.daemon = True
            old, self._error_timer = self._error_timer, timer
        if old is not None:
            old.cancel()
        self._refresh_tray()
        timer.start()

    def _set_hotkey_error(self, message: str) -> None:
        """Show a hotkey failure as ERROR until SABI restarts (it can't recover by itself)."""
        with self._lock:
            self._hotkey_error = f"{(message or GENERIC_ERROR).rstrip('.')}. {HOTKEY_OFF_HINT}"
        self._refresh_tray()

    def _clear_error(self, token: int) -> None:
        with self._lock:
            if token != self._error_token:
                return  # a newer error (or shutdown) took over
            self._error = None
        self._refresh_tray()

    def _refresh_tray(self) -> None:
        """Push the state implied by the flags to the tray. Any thread; non-blocking."""
        with self._lock:
            if self._error or self._hotkey_error:
                state, message = TrayState.ERROR, self._error or self._hotkey_error
            elif self._recording:
                state, message = TrayState.RECORDING, None
            elif self._loading:
                pct = self._load_pct
                state = TrayState.TRANSCRIBING
                message = "Getting ready..." if pct is None else f"Getting ready... {pct}%"
            elif self._pending > 0:
                state, message = TrayState.TRANSCRIBING, None
            else:
                state, message = TrayState.IDLE, None
            # set_state never blocks, so it's safe under our lock and keeps
            # updates from different threads in order.
            try:
                self.tray.set_state(state, message)
            except Exception:
                log.exception("Could not update the tray")

    # Extension points (not MVP): cleanup step between transcribe and paste;
    # personal dictionary -> transcribe(prompt=...); correction log.
