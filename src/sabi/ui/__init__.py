"""Tray icon, menu and (later) settings window (owned by UI).

Public API (import from ``sabi.ui``; internal file layout is up to UI):

    TrayApp, TrayState

``TrayState`` is defined in ``sabi.common`` (shared, Lead-owned) and re-exported here.
"""

from sabi.common import TrayState
from sabi.ui.tray import TrayApp

__all__ = ["TrayApp", "TrayState"]
