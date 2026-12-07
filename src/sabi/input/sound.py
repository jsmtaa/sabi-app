"""Short start/stop cues for dictation. Plays asynchronously; never raises."""

from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

_ASSETS = Path(__file__).resolve().parent.parent / "assets"


def play(name: str) -> None:
    """Play ``assets/<name>.wav`` without blocking (Windows only; no-op elsewhere)."""
    try:
        import winsound

        winsound.PlaySound(
            str(_ASSETS / f"{name}.wav"), winsound.SND_FILENAME | winsound.SND_ASYNC
        )
    except Exception:
        log.debug("Could not play sound %s", name, exc_info=True)
