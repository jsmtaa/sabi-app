"""Target detection + target-aware pasting with clipboard save/restore."""

from __future__ import annotations

import logging
import re
import sys
import time

from sabi.common import PasteMethod, PasteResult, PasteTarget
from sabi.paste import detect as _detect

log = logging.getLogger(__name__)

# How long the target gets to read the clipboard before we restore it. This
# doesn't delay the text appearing; it only holds the worker thread.
RESTORE_DELAY_S = 0.25


def detect_target() -> PasteTarget:
    """Classify what currently has keyboard focus (Windows).

    Fast (under ~50 ms); returns ``PasteTarget.UNKNOWN`` on any failure or
    timeout. Never raises. Exposed separately so QA can test classification
    (the pure rules live in ``sabi.paste.rules.classify``).
    """
    try:
        return _detect.detect()[0]
    except Exception:  # noqa: BLE001
        return PasteTarget.UNKNOWN


def terminal_safe(text: str) -> str:
    """Text for a terminal: no trailing newline, and inner line breaks become
    spaces, so pasting never runs a command by itself."""
    text = text.rstrip("\r\n")
    return re.sub(r"\s*[\r\n]+\s*", " ", text)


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
    if not text:
        return PasteResult(PasteTarget.UNKNOWN, PasteMethod.NONE, success=True)
    if sys.platform != "win32":
        return PasteResult(PasteTarget.UNKNOWN, PasteMethod.NONE, False, "pasting is Windows-only")

    target, method, sent = PasteTarget.UNKNOWN, PasteMethod.NONE, PasteMethod.NONE
    try:
        from sabi.paste import clipboard, keys  # Windows-only modules

        target, method = _detect.detect()
        if target is PasteTarget.TERMINAL:
            text = terminal_safe(text)
            if not text:
                return PasteResult(target, PasteMethod.NONE, success=True)

        try:
            snapshot: clipboard.Snapshot | None = clipboard.save()
        except Exception:  # noqa: BLE001 - text landing matters more than the old clipboard
            log.warning("Could not save the clipboard; it won't be restored", exc_info=True)
            snapshot = None

        our_seq: int | None = None
        try:
            our_seq = clipboard.set_text(text)
            keys.send_paste(method)
            sent = method
            time.sleep(RESTORE_DELAY_S)
        finally:
            _restore(clipboard, snapshot, our_seq)

        log.info("Pasted %d chars into %s target via %s", len(text), target.value, method.value)
        return PasteResult(target, method, success=True)
    except Exception as exc:  # noqa: BLE001
        log.warning("Paste failed (%s target, %s)", target.value, method.value, exc_info=True)
        return PasteResult(target, sent, success=False, error=f"{type(exc).__name__}: {exc}")


def _restore(clipboard, snapshot, our_seq: int | None) -> None:  # noqa: ANN001
    """Put the user's clipboard back unless someone copied something new since."""
    if snapshot is None:
        return
    try:
        if our_seq is not None and clipboard.sequence_number() != our_seq:
            log.info("Clipboard changed during paste; leaving the new content in place")
            return
        clipboard.restore(snapshot)
    except Exception:  # noqa: BLE001
        log.warning("Could not restore the clipboard", exc_info=True)
