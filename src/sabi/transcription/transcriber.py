"""Stub: interface for local speech-to-text. Transcription replaces the bodies.

Extension point (don't build yet): a backend interface so a future hosted
backend can sit next to the local one behind this same ``Transcriber`` API.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from sabi.common import ProgressCallback
from sabi.config import MODELS_DIR


class Transcriber:
    """Owns the speech model. Load once, then transcribe many clips.

    Threading: the App calls ``load`` and ``transcribe`` from one background
    worker thread (never the hotkey or tray thread), one call at a time.
    """

    def __init__(
        self,
        model: str = "base.en",
        device: str = "auto",
        models_dir: Path = MODELS_DIR,
    ) -> None:
        """Store options only; no loading here (keeps startup instant).

        ``model``: "base.en" or "small.en". ``device``: "auto" | "cpu" | "cuda"
        ("auto" = GPU if available, else CPU with int8). Models download into
        ``models_dir`` (gitignored).
        """
        raise NotImplementedError

    def load(self, on_progress: ProgressCallback | None = None) -> None:
        """Download (first run only) and load the model. Blocking; idempotent.

        Calls ``on_progress(fraction)`` with 0.0-1.0 while downloading/loading,
        or ``on_progress(None)`` if progress can't be measured, and finally
        ``on_progress(1.0)`` when ready. Raises ``ModelError`` on failure.
        Logs load time at debug level.
        """
        raise NotImplementedError

    @property
    def is_loaded(self) -> bool:
        """True once ``load`` has succeeded."""
        raise NotImplementedError

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int,
        prompt: str | None = None,
    ) -> str:
        """Transcribe mono float32 audio to English text.

        Loads the model first if ``load`` wasn't called. ``prompt`` is passed
        through as the initial prompt (future personal dictionary); the App
        passes ``None`` for now. Returns trimmed text, or ``""`` for silence or
        empty audio, never placeholder tokens. Raises ``TranscriptionError``
        (or ``ModelError`` if a lazy load fails). Logs timing at debug level.
        """
        raise NotImplementedError
