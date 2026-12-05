"""HotkeyRecorder's worker loop, driven with a fake mic and queued key events.

No keyboard hook is installed and no mic is opened: we run ``_run`` directly on
a thread and feed it the same items the hook thread would queue.
"""

from __future__ import annotations

import queue
import threading
import time

import numpy as np
import pytest

from sabi.common import HotkeyError, MicrophoneError
from sabi.config import Settings
from sabi.input.hotkey import hotkey_vks
from sabi.input.recorder import _STOP, HotkeyRecorder
from sabi.input.triggers import TriggerMachine
from tests.conftest import wait_until


class FakeMic:
    def __init__(self, fail_open: bool = False) -> None:
        self.fail_open = fail_open
        self.is_open = False
        self.broken = False
        self.opens = 0
        self.closes = 0

    def open(self) -> None:
        if self.fail_open:
            raise MicrophoneError("No microphone found")
        self.opens += 1
        self.is_open = True
        self.broken = False

    def close(self) -> np.ndarray:
        self.closes += 1
        was_open, self.is_open = self.is_open, False
        return np.full(8000 if was_open else 0, 0.1, dtype=np.float32)

    def failed(self) -> bool:
        return self.is_open and self.broken


class Driver:
    """Runs a HotkeyRecorder worker loop on a thread and records its callbacks."""

    def __init__(self, mic: FakeMic, hold=0.25, window=0.3, cap=300.0) -> None:
        self.events: list[tuple] = []
        self.rec = HotkeyRecorder(
            Settings(),
            on_recording_started=lambda: self.events.append(("started",)),
            on_recording_finished=lambda a, sr: self.events.append(("finished", a.size, sr)),
            on_recording_discarded=lambda: self.events.append(("discarded",)),
            on_error=lambda exc: self.events.append(("error", exc)),
        )
        self.q: queue.Queue = queue.Queue()
        self.rec._queue = self.q  # so set_paused() reaches this loop
        self.mic = mic
        self.machine = TriggerMachine(hold, window, cap)
        self.thread = threading.Thread(
            target=self.rec._run, args=(self.q, self.machine, mic), name="test-input", daemon=True
        )
        self.thread.start()

    def key(self, down: bool, t: float | None = None) -> None:
        self.rec._on_key(self.q, down, time.monotonic() if t is None else t)

    def names(self) -> list[str]:
        return [e[0] for e in self.events]

    def wait_for(self, *names: str, timeout: float = 3.0) -> None:
        assert wait_until(lambda: self.names() == list(names), timeout), self.names()

    def stop(self) -> None:
        self.q.put(_STOP)
        self.thread.join(2)
        assert not self.thread.is_alive()


@pytest.fixture
def make_driver():
    drivers: list[Driver] = []

    def make(mic: FakeMic | None = None, **kw) -> Driver:
        d = Driver(mic or FakeMic(), **kw)
        drivers.append(d)
        return d

    yield make
    for d in drivers:
        if d.thread.is_alive():
            d.stop()


def test_hold_emits_started_then_finished(make_driver):
    d = make_driver()
    t0 = time.monotonic()
    d.key(True, t0)
    d.wait_for("started")
    d.key(False, t0 + 0.5)
    d.wait_for("started", "finished")
    assert d.events[1][1:] == (8000, 16000)
    assert not d.mic.is_open


def test_tap_is_discarded_after_window(make_driver):
    d = make_driver(window=0.2)
    t0 = time.monotonic()
    d.key(True, t0)
    d.key(False, t0 + 0.05)
    d.wait_for("started", "discarded")
    assert not d.mic.is_open


def test_double_press_latches_until_next_press(make_driver):
    d = make_driver()
    t0 = time.monotonic()
    for down, dt in ((True, 0), (False, 0.05), (True, 0.1), (False, 0.15)):
        d.key(down, t0 + dt)
    time.sleep(0.5)  # well past the tap window: still recording
    assert d.names() == ["started"] and d.mic.is_open
    d.key(True)
    d.key(False)
    d.wait_for("started", "finished")


def test_paused_keys_are_ignored(make_driver):
    d = make_driver()
    d.rec.set_paused(True)
    assert d.rec.paused
    d.key(True)
    d.key(False)
    time.sleep(0.2)
    assert d.events == [] and d.mic.opens == 0
    d.rec.set_paused(False)
    t0 = time.monotonic()
    d.key(True, t0)
    d.key(False, t0 + 0.5)
    d.wait_for("started", "finished")


def test_pause_during_recording_discards(make_driver):
    d = make_driver()
    d.key(True)
    d.wait_for("started")
    d.rec.set_paused(True)
    d.wait_for("started", "discarded")
    assert not d.mic.is_open


def test_mic_open_failure_reports_error_only(make_driver):
    d = make_driver(FakeMic(fail_open=True))
    t0 = time.monotonic()
    d.key(True, t0)
    d.wait_for("error")
    assert isinstance(d.events[0][1], MicrophoneError)
    d.key(False, t0 + 0.5)  # release is swallowed
    time.sleep(0.1)
    assert d.names() == ["error"]


def test_mic_dying_mid_recording_reports_error_not_finished(make_driver):
    d = make_driver()
    d.key(True)
    d.wait_for("started")
    d.mic.broken = True
    d.wait_for("started", "error")  # watchdog runs every 0.5 s
    assert isinstance(d.events[1][1], MicrophoneError)
    d.key(False)
    time.sleep(0.1)
    assert d.names() == ["started", "error"]


def test_safety_cap_finishes_a_held_recording(make_driver):
    d = make_driver(cap=0.3)
    d.key(True)
    d.wait_for("started", "finished")
    d.key(False)
    time.sleep(0.1)
    assert d.names() == ["started", "finished"]


def test_stop_during_recording_discards(make_driver):
    d = make_driver()
    d.key(True)
    d.wait_for("started")
    d.stop()
    assert d.names() == ["started", "discarded"]
    assert not d.mic.is_open


def test_callback_exception_does_not_kill_worker(make_driver):
    d = make_driver()
    d.rec._on_started = lambda: 1 / 0
    t0 = time.monotonic()
    d.key(True, t0)
    d.key(False, t0 + 0.5)
    d.wait_for("finished")
    assert d.thread.is_alive()


def test_unknown_hotkey_fails_before_any_thread_or_hook():
    rec = HotkeyRecorder(
        Settings(hotkey="not_a_real_key"),
        lambda: None, lambda a, sr: None, lambda: None, lambda e: None,
    )
    before = set(threading.enumerate())
    with pytest.raises(HotkeyError) as info:
        rec.start()
    assert set(threading.enumerate()) <= before
    assert "pynput" not in str(info.value).lower()
    rec.stop()  # idempotent, nothing to stop


@pytest.mark.parametrize(
    "name, vks",
    [
        ("right_alt", {0xA5}),
        ("Right Alt", {0xA5}),
        ("left_alt", {0xA4}),
        ("right_ctrl", {0xA3}),
        ("scroll_lock", {0x91}),
        ("alt", {0xA4, 0xA5}),
    ],
)
def test_hotkey_names_map_to_virtual_keys(name, vks):
    assert hotkey_vks(name) == vks
