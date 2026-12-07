"""HotkeyRecorder: wires the hotkey hook, the trigger state machine and the mic.

Threads:
  - hook thread (pynput): timestamps hotkey events and queues them. Never blocks.
  - worker thread ("sabi-input"): runs the state machine, opens/closes the mic,
    applies timeouts (tap window, safety cap, mic watchdog) and calls the App's
    callbacks. All callbacks come from this one thread, in order.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

from sabi.common import (
    SAMPLE_RATE,
    ErrorCallback,
    MicrophoneError,
    RecordingDiscardedCallback,
    RecordingFinishedCallback,
    RecordingStartedCallback,
)
from sabi.config import Settings
from sabi.input.hotkey import HotkeyHook, hotkey_vks
from sabi.input.mic import Mic
from sabi.input.sound import play
from sabi.input.triggers import Action, State, TriggerMachine

log = logging.getLogger(__name__)

_WATCHDOG_S = 0.5  # how often to check the mic while recording
_STOP = object()


class HotkeyRecorder:
    """Listens for the global hotkey and records the mic.

    Callbacks are registered once, in the constructor, by the App. They are
    called from Input's own worker thread, so they must return quickly; the
    App hands real work off to its worker thread.

    Event sequence per recording:
      - key down (not paused)        -> ``on_recording_started()`` immediately
      - hold >= hold threshold, up   -> ``on_recording_finished(audio, 16000)``
      - short tap, no 2nd press      -> ``on_recording_discarded()``
      - tap + 2nd press in window    -> latched; next press -> ``on_recording_finished``
      - any recording hits the cap   -> ``on_recording_finished`` with what was captured
      - mic fails mid-recording      -> ``on_error(MicrophoneError(...))``; no finished event
      - mic fails to open on key down -> ``on_error(MicrophoneError(...))`` only (no started)
      - paused or stopped mid-recording -> ``on_recording_discarded()``

    ``audio`` is a 1-D ``numpy.float32`` array, mono, 16 kHz, kept in memory only.
    Exactly one of finished / discarded / error follows every started.
    Never call transcription or paste from here.
    """

    def __init__(
        self,
        settings: Settings,
        on_recording_started: RecordingStartedCallback,
        on_recording_finished: RecordingFinishedCallback,
        on_recording_discarded: RecordingDiscardedCallback,
        on_error: ErrorCallback,
    ) -> None:
        """Store settings and callbacks. Does not touch the keyboard or mic yet."""
        self._settings = settings
        self._on_started = on_recording_started
        self._on_finished = on_recording_finished
        self._on_discarded = on_recording_discarded
        self._on_error = on_error
        self._paused = False
        self._lock = threading.Lock()
        self._hook: HotkeyHook | None = None
        self._worker: threading.Thread | None = None
        self._queue: queue.Queue = queue.Queue()

    # -- public API --------------------------------------------------------

    def start(self) -> None:
        """Install the global keyboard hook. Non-blocking (runs on its own thread).

        Raises ``HotkeyError`` if the hotkey name is unknown or the hook fails.
        Does not open the mic (the mic opens only while recording).
        """
        with self._lock:
            if self._hook is not None:
                return
            s = self._settings
            hotkey_vks(s.hotkey)  # validate before starting any thread
            self._queue = q = queue.Queue()
            machine = TriggerMachine(
                hold_threshold_s=s.hold_threshold_ms / 1000,
                double_press_window_s=s.double_press_window_ms / 1000,
                max_recording_s=s.max_recording_s,
            )
            mic = Mic(device=s.mic_device, max_seconds=s.max_recording_s)
            worker = threading.Thread(
                target=self._run, args=(q, machine, mic), name="sabi-input", daemon=True
            )
            hook = HotkeyHook(
                s.hotkey,
                on_event=lambda down, t: self._on_key(q, down, t),
                should_swallow=lambda: not self._paused,
            )
            worker.start()
            try:
                hook.start()
            except Exception:
                q.put(_STOP)
                worker.join(timeout=2)
                raise
            self._hook, self._worker = hook, worker
            log.info("Hotkey ready: %s", s.hotkey)

    def stop(self) -> None:
        """Remove the hook and close the mic if open (discarding any audio). Idempotent.

        A recording in progress is ended with ``on_recording_discarded``.
        """
        with self._lock:
            hook, self._hook = self._hook, None
            worker, self._worker = self._worker, None
        if hook is not None:
            hook.stop()
        if worker is not None:
            self._queue.put(_STOP)
            if worker is not threading.current_thread():
                worker.join(timeout=2)

    def set_paused(self, paused: bool) -> None:
        """While paused the hotkey is ignored completely. Thread-safe.

        Pausing during a recording cancels it and fires ``on_recording_discarded``.
        """
        paused = bool(paused)
        with self._lock:
            if paused == self._paused:
                return
            self._paused = paused
            self._queue.put(("pause", paused))

    @property
    def paused(self) -> bool:
        """Whether the hotkey is currently ignored."""
        return self._paused

    # -- hook thread -------------------------------------------------------

    def _on_key(self, q: queue.Queue, is_down: bool, t: float) -> None:
        if not self._paused:
            q.put(("key", is_down, t))

    # -- worker thread -----------------------------------------------------

    def _run(self, q: queue.Queue, machine: TriggerMachine, mic: Mic) -> None:
        while True:
            timeout = None
            deadline = machine.deadline()
            if deadline is not None:
                timeout = max(0.0, deadline - time.monotonic())
            if mic.is_open:
                timeout = _WATCHDOG_S if timeout is None else min(timeout, _WATCHDOG_S)
            try:
                item = q.get(timeout=timeout)
            except queue.Empty:
                item = None

            if item is _STOP:
                if machine.cancel():
                    self._end(mic, Action.DISCARD)
                return
            try:
                if item is None:
                    actions = machine.tick(time.monotonic())
                elif item[0] == "key":
                    _, is_down, t = item
                    was_latched = machine.state == State.LATCHED
                    actions = machine.key_down(t) if is_down else machine.key_up(t)
                    # Stop cue only when a press ends a hands-free recording.
                    if is_down and was_latched and machine.state == State.WAIT_RELEASE:
                        play("dictation_stop")
                else:  # ("pause", paused)
                    actions = []
                    if item[1]:
                        if machine.cancel():
                            self._end(mic, Action.DISCARD)
                        machine.reset()  # key events are dropped while paused
                for action in actions:
                    if action is Action.START:
                        self._begin(machine, mic)
                    else:
                        self._end(mic, action)
                if machine.recording and mic.failed():
                    machine.cancel()
                    mic.close()
                    self._call(
                        self._on_error, MicrophoneError("The microphone stopped working")
                    )
            except Exception as exc:  # keep the worker alive no matter what
                log.exception("Input worker error")
                if machine.cancel() or mic.is_open:
                    mic.close()
                    self._call(self._on_error, exc)

    def _begin(self, machine: TriggerMachine, mic: Mic) -> None:
        try:
            mic.open()
        except MicrophoneError as exc:
            log.warning("Mic failed to open: %r", exc.__cause__ or exc)
            machine.cancel()
            self._call(self._on_error, exc)
            return
        play("dictation_start")
        self._call(self._on_started)

    def _end(self, mic: Mic, action: Action) -> None:
        audio = mic.close()
        if action is Action.FINISH:
            log.debug("Recording finished: %.2f s", audio.size / SAMPLE_RATE)
            self._call(self._on_finished, audio, SAMPLE_RATE)
        else:
            log.debug("Recording discarded")
            self._call(self._on_discarded)

    @staticmethod
    def _call(fn, *args) -> None:
        try:
            fn(*args)
        except Exception:
            log.exception("Callback %s failed", getattr(fn, "__name__", fn))
