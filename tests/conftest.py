"""Shared helpers for SABI tests.

Rules for every test here: no real keystrokes, no keyboard hooks, no mic, no
real tray icon. Windows-only pieces are marked with ``windows_only``.
"""

from __future__ import annotations

import sys
import threading
import time

import pytest

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only")


def wait_until(predicate, timeout: float = 5.0, interval: float = 0.01) -> bool:
    """Poll ``predicate`` until it is true or ``timeout`` passes. Returns its last value."""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value or time.monotonic() >= deadline:
            return bool(value)
        time.sleep(interval)


def sabi_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith("sabi-") and t.is_alive()]


@pytest.fixture(autouse=True)
def _no_sounds(monkeypatch):
    """Keep the start/stop cues silent during tests."""
    monkeypatch.setattr("sabi.input.recorder.play", lambda name: None)
