"""Stub: interface for target detection + pasting. Paste replaces the bodies."""

from __future__ import annotations

from sabi.common import PasteResult, PasteTarget


def detect_target() -> PasteTarget:
    """Classify what currently has keyboard focus (Windows).

    Fast (under ~50 ms); returns ``PasteTarget.UNKNOWN`` on any failure or
    timeout. Never raises. Exposed separately so QA can test classification.
    """
    raise NotImplementedError


def paste_text(text: str) -> PasteResult:
    """Paste ``text`` at the cursor of whatever has focus.

    Detects the target, puts the text on the clipboard, releases held modifier
    keys (including the hotkey), sends the target's paste keystroke, waits
    briefly, then ALWAYS restores the previous clipboard (try/finally). For
    terminals, strips trailing newlines. Unknown targets use the Ctrl+V fallback.

    Never raises: failures come back as ``PasteResult(success=False, error=...)``.
    Empty ``text`` returns ``PasteResult(UNKNOWN, NONE, success=True)`` without
    touching the clipboard. Called from the App's worker thread. Never logs
    ``text`` at default log levels.
    """
    raise NotImplementedError
