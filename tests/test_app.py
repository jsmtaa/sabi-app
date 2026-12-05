"""App wiring with fake tray, recorder, transcriber and paste.

The App's input/tray callbacks are called directly, the way the real
HotkeyRecorder and TrayApp would call them.
"""

from __future__ import annotations

import logging
import threading

import numpy as np
import pytest

import sabi.app
import sabi.paste
from sabi.app import GENERIC_ERROR, HOTKEY_OFF_HINT, PASTE_ERROR, App
from sabi.common import (
    HotkeyError,
    ModelError,
    PasteMethod,
    PasteResult,
    PasteTarget,
    TranscriptionError,
    TrayState,
)
from sabi.config import Settings
from tests.conftest import sabi_threads, wait_until

SECRET = "PURPLE-ELEPHANT-4471 my bank pin"
AUDIO = np.full(16000, 0.1, dtype=np.float32)
IDLE, REC, BUSY, ERR = TrayState.IDLE, TrayState.RECORDING, TrayState.TRANSCRIBING, TrayState.ERROR


class FakeTray:
    def __init__(self) -> None:
        self.states: list[tuple[TrayState, str | None]] = []
        self._stopped = threading.Event()

    def set_state(self, state, message=None):
        self.states.append((TrayState(state), message))

    @property
    def state(self):
        return self.states[-1][0] if self.states else None

    @property
    def message(self):
        return self.states[-1][1] if self.states else None

    def run(self):
        self._stopped.wait(30)

    def stop(self):
        self._stopped.set()


class FakeRecorder:
    def __init__(self, start_error: Exception | None = None) -> None:
        self.start_error = start_error
        self.started = self.stopped = 0
        self.paused: list[bool] = []

    def start(self):
        self.started += 1
        if self.start_error:
            raise self.start_error

    def stop(self):
        self.stopped += 1

    def set_paused(self, paused):
        self.paused.append(paused)


class FakeTranscriber:
    model_name, active_device, active_compute_type = "base.en", "cpu", "int8"

    def __init__(self, text: str = SECRET) -> None:
        self.text = text
        self.error: Exception | None = None
        self.load_error: Exception | None = None
        self.gate = threading.Event()
        self.gate.set()
        self.calls = 0

    def load(self, on_progress=None):
        if on_progress:
            on_progress(None)
            on_progress(0.5)
        if self.load_error:
            raise self.load_error

    def transcribe(self, audio, sample_rate, prompt=None):
        self.calls += 1
        self.gate.wait(5)
        if self.error:
            raise self.error
        return self.text


class FakePaste:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.result = PasteResult(PasteTarget.NATIVE, PasteMethod.CTRL_V, True)

    def __call__(self, text):
        self.texts.append(text)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class Rig:
    def __init__(self, recorder: FakeRecorder | None = None) -> None:
        self.tray = FakeTray()
        self.recorder = recorder or FakeRecorder()
        self.transcriber = FakeTranscriber()
        self.paste = FakePaste()
        self.app = App(Settings(), tray=self.tray, transcriber=self.transcriber,
                       recorder=self.recorder, paste_text=self.paste)  # fmt: skip

    def start(self):
        self.app.start()
        assert wait_until(lambda: self.tray.state is IDLE), self.tray.states
        self.mark = len(self.tray.states)

    def states_since_start(self):
        return [s for s, _ in self.tray.states[self.mark:]]

    def dictate(self):
        self.app._on_recording_started()
        self.app._on_recording_finished(AUDIO, 16000)


def dedupe(seq):
    out = []
    for x in seq:
        if not out or out[-1] != x:
            out.append(x)
    return out


@pytest.fixture(autouse=True)
def _no_real_paste_warmup(monkeypatch):
    monkeypatch.setattr(sabi.paste, "warm_up", lambda: None)
    monkeypatch.setattr(sabi.app, "ERROR_DISPLAY_S", 0.15)


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.app.shutdown()


def test_startup_shows_getting_ready_then_idle(rig):
    rig.app.start()
    assert wait_until(lambda: rig.tray.state is IDLE)
    messages = [m for s, m in rig.tray.states if s is BUSY]
    assert "Getting ready..." in messages
    assert "Getting ready... 50%" in messages
    assert rig.recorder.started == 1


def test_dictation_state_sequence_and_paste(rig):
    rig.start()
    rig.transcriber.gate.clear()  # hold the worker so TRANSCRIBING is observable
    rig.dictate()
    assert wait_until(lambda: rig.tray.state is BUSY)
    rig.transcriber.gate.set()
    assert wait_until(lambda: rig.paste.texts and rig.tray.state is IDLE)
    assert dedupe(rig.states_since_start()) == [REC, BUSY, IDLE]
    assert rig.paste.texts == [SECRET]


def test_discarded_recording_goes_back_to_idle(rig):
    rig.start()
    rig.app._on_recording_started()
    rig.app._on_recording_discarded()
    assert dedupe(rig.states_since_start()) == [REC, IDLE]
    assert rig.transcriber.calls == 0


def test_empty_text_is_not_pasted(rig):
    rig.start()
    rig.transcriber.text = ""
    rig.dictate()
    assert wait_until(lambda: rig.transcriber.calls == 1 and rig.tray.state is IDLE)
    assert rig.paste.texts == []
    assert ERR not in rig.states_since_start()


def test_transcription_error_shows_error_then_idle(rig):
    rig.start()
    rig.transcriber.error = TranscriptionError("Couldn't transcribe that. Please try again.")
    rig.dictate()
    assert wait_until(lambda: rig.tray.state is ERR)
    assert rig.tray.message == "Couldn't transcribe that. Please try again."
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)
    assert rig.paste.texts == []


def test_unexpected_error_shows_generic_message(rig):
    rig.start()
    rig.transcriber.error = RuntimeError("cuBLAS failed inside ctranslate2")
    rig.dictate()
    assert wait_until(lambda: rig.tray.state is ERR)
    assert rig.tray.message == GENERIC_ERROR
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)


def test_paste_failure_shows_error(rig):
    rig.start()
    rig.paste.result = PasteResult(PasteTarget.NATIVE, PasteMethod.NONE, False, "OSError: blocked")
    rig.dictate()
    assert wait_until(lambda: rig.tray.state is ERR)
    assert rig.tray.message == PASTE_ERROR
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)


def test_paste_raising_shows_error(rig):
    rig.start()
    rig.paste.result = RuntimeError("boom")
    rig.dictate()
    assert wait_until(lambda: rig.tray.state is ERR)
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)


def test_mic_error_from_input_shows_error(rig):
    from sabi.common import MicrophoneError

    rig.start()
    rig.app._on_recording_started()
    rig.app._on_error(MicrophoneError("No microphone found"))
    assert rig.tray.state is ERR and rig.tray.message == "No microphone found"
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)


def test_new_recording_replaces_error(rig, monkeypatch):
    monkeypatch.setattr(sabi.app, "ERROR_DISPLAY_S", 30)
    rig.start()
    rig.app._on_error(TranscriptionError("Couldn't transcribe that. Please try again."))
    assert rig.tray.state is ERR
    rig.app._on_recording_started()
    assert rig.tray.state is REC


def test_model_load_failure_shows_error_then_idle(rig):
    rig.transcriber.load_error = ModelError("Couldn't download the speech model.")
    rig.app.start()
    assert wait_until(lambda: rig.tray.state is ERR)
    assert rig.tray.message == "Couldn't download the speech model."
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)


@pytest.mark.parametrize(
    "exc, prefix",
    [
        (HotkeyError("Couldn't set up the hotkey"), "Couldn't set up the hotkey."),
        (RuntimeError("hook exploded"), GENERIC_ERROR),
    ],
)
def test_hotkey_start_failure_stays_on_screen(exc, prefix):
    r = Rig(FakeRecorder(start_error=exc))
    try:
        r.app.start()
        assert wait_until(lambda: r.tray.state is ERR)
        assert r.tray.message.startswith(prefix.rstrip("."))
        assert HOTKEY_OFF_HINT in r.tray.message
        assert "hook exploded" not in r.tray.message
        # after several error display periods it is still showing the error
        assert not wait_until(lambda: r.tray.state is not ERR, timeout=0.6)
        # a passing error comes and goes, and the hotkey error is still there afterwards
        r.app._on_error(TranscriptionError("Couldn't transcribe that. Please try again."))
        assert r.tray.message == "Couldn't transcribe that. Please try again."
        assert wait_until(lambda: HOTKEY_OFF_HINT in (r.tray.message or ""), timeout=2)
        assert r.tray.state is ERR
    finally:
        r.app.shutdown()


def test_pause_reaches_recorder(rig):
    rig.start()
    rig.app._on_pause_changed(True)
    rig.app._on_pause_changed(False)
    assert rig.recorder.paused == [True, False]


def test_quit_stops_everything_and_leaves_no_threads():
    r = Rig()
    runner = threading.Thread(target=r.app.run, name="test-app-main", daemon=True)
    runner.start()
    assert wait_until(lambda: r.tray.state is IDLE)
    r.dictate()
    r.app._on_error(TranscriptionError("x"))  # leave an error timer pending
    assert wait_until(lambda: r.paste.texts)
    r.app._on_quit()
    runner.join(10)
    assert not runner.is_alive()
    assert r.recorder.stopped >= 1
    assert wait_until(lambda: not sabi_threads(), timeout=2), [t.name for t in sabi_threads()]


def test_quit_drops_queued_clips():
    r = Rig()
    r.start()
    r.transcriber.gate.clear()
    r.dictate()  # in progress
    assert wait_until(lambda: r.transcriber.calls == 1)
    r.dictate()  # queued behind it
    r.app._on_quit()
    r.transcriber.gate.set()
    r.app.shutdown()
    assert r.transcriber.calls == 1  # the queued clip was never transcribed
    assert r.paste.texts == []  # nor was the one in progress pasted after Quit
    assert wait_until(lambda: not sabi_threads(), timeout=2), [t.name for t in sabi_threads()]


def test_hotkey_error_fits_menu_status_line():
    # The tray menu cuts its status line at 80 characters.
    for prefix in ("Couldn't set up the hotkey.", 'Unknown hotkey "scroll_lock_x".', GENERIC_ERROR):
        assert len(f"{prefix.rstrip('.')}. {HOTKEY_OFF_HINT}") <= 80


def test_shutdown_without_start_is_safe():
    r = Rig()
    r.app.shutdown()
    r.app.shutdown()
    assert not sabi_threads()


def test_dictated_text_never_logged(rig, caplog):
    caplog.set_level(logging.DEBUG)
    rig.start()
    rig.dictate()  # success
    assert wait_until(lambda: len(rig.paste.texts) == 1 and rig.tray.state is IDLE)
    rig.paste.result = PasteResult(PasteTarget.WEB, PasteMethod.CTRL_V, False, "OSError: x")
    rig.dictate()  # paste failure
    assert wait_until(lambda: len(rig.paste.texts) == 2)
    rig.paste.result = RuntimeError("boom")
    rig.dictate()  # paste raises
    assert wait_until(lambda: len(rig.paste.texts) == 3)
    assert wait_until(lambda: rig.tray.state is IDLE, timeout=2)
    assert caplog.records  # the app did log the dictations (timings, lengths)
    for rec in caplog.records:
        assert "PURPLE-ELEPHANT" not in rec.getMessage()
        assert "PURPLE-ELEPHANT" not in (rec.exc_text or "")


def test_start_applies_per_app_paste_shortcuts(monkeypatch):
    applied = []
    monkeypatch.setattr(sabi.paste, "set_app_shortcuts", applied.append)
    r = Rig()
    r.app.settings.paste_shortcuts = {"code.exe": "ctrl+shift+v"}
    try:
        r.start()
        assert applied == [{"code.exe": "ctrl+shift+v"}]
    finally:
        r.app.shutdown()
