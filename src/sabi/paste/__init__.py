"""Target-aware pasting with clipboard save/restore (owned by Paste).

Public API (import from ``sabi.paste``; internal file layout is up to Paste):

    paste_text, detect_target, warm_up, set_app_shortcuts,
    PasteResult, PasteTarget, PasteMethod

``PasteResult`` / ``PasteTarget`` / ``PasteMethod`` are defined in ``sabi.common``
(shared, Lead-owned) and re-exported here for convenience.

Internals: ``rules`` (pure classification table, ``classify``), ``detect``
(Win32 + UI Automation focus info), ``clipboard`` (save/set/restore),
``keys`` (SendInput keystrokes), ``paster`` (the public functions).

Call ``warm_up()`` once at startup: it loads UI Automation in the background
(~0.4 s) so the first ``detect_target()`` fits in its 50 ms budget.
"""

from sabi.common import PasteMethod, PasteResult, PasteTarget
from sabi.paste.detect import set_app_shortcuts, warm_up
from sabi.paste.paster import detect_target, paste_text

__all__ = ["paste_text", "detect_target", "warm_up", "set_app_shortcuts", "PasteResult", "PasteTarget", "PasteMethod"]
