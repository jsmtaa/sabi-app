"""Shared types used across modules (owned by Lead).

Every module may import from here; no module edits it except Lead.
Kept dependency-light on purpose (numpy is the only import beyond stdlib).

(Named ``common`` rather than ``types`` so it can never shadow the stdlib
``types`` module.)
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

import numpy as np

# --------------------------------------------------------------------------
# Audio
# --------------------------------------------------------------------------

SAMPLE_RATE = 16_000
"""Sample rate of all audio passed between modules (Hz). Audio is mono float32."""


# --------------------------------------------------------------------------
# Callback types
# --------------------------------------------------------------------------

RecordingStartedCallback = Callable[[], None]
"""Input -> App. Fired on hotkey key-down, as soon as the mic starts."""

RecordingFinishedCallback = Callable[[np.ndarray, int], None]
"""Input -> App. ``(audio, sample_rate)``; audio is 1-D float32 mono at 16 kHz."""

RecordingDiscardedCallback = Callable[[], None]
"""Input -> App. A recording that was started was thrown away (accidental tap)."""

ErrorCallback = Callable[[Exception], None]
"""Any background thread -> App. Report a failure that happened off the caller's thread."""

ProgressCallback = Callable[[float | None], None]
"""Transcription -> App. Model download/load progress as a fraction 0.0-1.0,
or ``None`` when progress is unknown (indeterminate). Called from the loading thread."""

PauseChangedCallback = Callable[[bool], None]
"""UI -> App. User toggled Pause/Resume. Argument is the new state: ``True`` = paused."""

ActionCallback = Callable[[], None]
"""UI -> App. A plain menu action (Quit, Settings)."""


# --------------------------------------------------------------------------
# Tray state
# --------------------------------------------------------------------------


class TrayState(str, Enum):
    """The four states the tray icon can show."""

    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    ERROR = "error"


# --------------------------------------------------------------------------
# Paste
# --------------------------------------------------------------------------


class PasteTarget(str, Enum):
    """What kind of thing had focus when we pasted."""

    NATIVE = "native"
    WEB = "web"
    TERMINAL = "terminal"
    UNKNOWN = "unknown"


class PasteMethod(str, Enum):
    """The keystroke used to paste."""

    CTRL_V = "ctrl+v"
    CTRL_SHIFT_V = "ctrl+shift+v"
    SHIFT_INSERT = "shift+insert"
    NONE = "none"  # nothing was sent (e.g. empty text, or failed before sending)


@dataclass(frozen=True)
class PasteResult:
    """Outcome of ``paste_text``. Never contains the pasted text (privacy)."""

    target: PasteTarget
    method: PasteMethod
    success: bool
    error: str | None = None  # short internal description when success is False


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class SabiError(Exception):
    """Base class for expected failures.

    ``str(exc)`` must be a short, friendly, user-facing message (it may be shown
    in the tray), e.g. "No microphone found". Never mention library names.
    Put technical detail in the log or in ``__cause__`` (``raise ... from exc``).
    """


class MicrophoneError(SabiError):
    """No mic available, device failed to open, or the stream died. (Input)"""


class HotkeyError(SabiError):
    """Hotkey name not recognised or the keyboard hook could not start. (Input)"""


class ModelError(SabiError):
    """Speech model could not be downloaded or loaded. (Transcription)"""


class TranscriptionError(SabiError):
    """Transcribing a clip failed. (Transcription)"""
