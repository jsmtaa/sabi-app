"""Target-aware pasting with clipboard save/restore (owned by Paste).

Public API (import from ``sabi.paste``; internal file layout is up to Paste):

    paste_text, detect_target, PasteResult, PasteTarget, PasteMethod

``PasteResult`` / ``PasteTarget`` / ``PasteMethod`` are defined in ``sabi.common``
(shared, Lead-owned) and re-exported here for convenience.
"""

from sabi.common import PasteMethod, PasteResult, PasteTarget
from sabi.paste.paster import detect_target, paste_text

__all__ = ["paste_text", "detect_target", "PasteResult", "PasteTarget", "PasteMethod"]
