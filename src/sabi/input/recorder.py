"""Stub: interface for hotkey triggers + mic recording. Input replaces the bodies.

Suggestion (not part of the contract): keep the hold / tap / double-press logic
as a pure state machine in its own file (e.g. ``triggers.py``) that takes
``(event, timestamp)`` so QA can unit-test it without a keyboard.
"""

from __future__ import annotations

from sabi.common import (
    ErrorCallback,
    RecordingDiscardedCallback,
    RecordingFinishedCallback,
    RecordingStartedCallback,
)
from sabi.config import Settings


class HotkeyRecorder:
    """Listens for the global hotkey and records the mic.

    Callbacks are registered once, in the constructor, by the App. They are
    called from Input's own threads (keyboard hook / audio thread), so they
    must return quickly; the App hands real work off to its worker thread.

    Event sequence per recording:
      - key down (not paused)        -> ``on_recording_started()`` immediately
      - hold >= hold threshold, up   -> ``on_recording_finished(audio, 16000)``
      - short tap, no 2nd press      -> ``on_recording_discarded()``
      - tap + 2nd press in window    -> latched; next press -> ``on_recording_finished``
      - latched hits the safety cap  -> ``on_recording_finished`` with what was captured
      - mic fails mid-recording      -> ``on_error(MicrophoneError(...))``; no finished event
      - mic fails to open on key down -> ``on_error(MicrophoneError(...))`` only (no started)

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
        """Store settings and callbacks. Does not touch the keyboard or mic yet.

        Uses ``settings.hotkey``, ``hold_threshold_ms``, ``double_press_window_ms``,
        ``max_latched_recording_s`` and ``mic_device``.
        """
        raise NotImplementedError

    def start(self) -> None:
        """Install the global keyboard hook. Non-blocking (runs on its own thread).

        Raises ``HotkeyError`` if the hotkey name is unknown or the hook fails.
        Does not open the mic (the mic opens only while recording).
        """
        raise NotImplementedError

    def stop(self) -> None:
        """Remove the hook and close the mic if open (discarding any audio). Idempotent."""
        raise NotImplementedError

    def set_paused(self, paused: bool) -> None:
        """While paused the hotkey is ignored completely. Thread-safe.

        Pausing during a recording cancels it and fires ``on_recording_discarded``.
        """
        raise NotImplementedError

    @property
    def paused(self) -> bool:
        """Whether the hotkey is currently ignored."""
        raise NotImplementedError
