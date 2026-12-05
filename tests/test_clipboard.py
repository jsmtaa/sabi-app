"""Real Windows clipboard: save / set / restore round trips.

These touch the user's real clipboard. The ``user_clipboard`` fixture snapshots
it first and always puts it back (try/finally), then checks it really is back.
Assertion messages never include clipboard contents.
"""

from __future__ import annotations

import ctypes
import logging

import pytest

from sabi.common import PasteMethod, PasteTarget
from tests.conftest import windows_only

pytestmark = windows_only

CF_UNICODETEXT = 13


def _text(clipboard) -> str | None:
    return clipboard.get_text()


@pytest.fixture
def user_clipboard():
    from sabi.paste import clipboard

    original = clipboard.save()
    try:
        yield clipboard
    finally:
        clipboard.restore(original)
        after = dict(clipboard.save())
        # GlobalSize may round a block up, so compare the saved prefix only.
        not_back = [fmt for fmt, data in original if after.get(fmt, b"")[: len(data)] != data]
        assert not not_back, f"clipboard formats not restored: {not_back}"


def _custom_format() -> int:
    user32 = ctypes.WinDLL("user32")
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    return user32.RegisterClipboardFormatW("SABI Test Format")


def test_set_text_and_read_back(user_clipboard):
    cb = user_clipboard
    seq = cb.set_text("hello from the test")
    assert _text(cb) == "hello from the test"
    assert cb.sequence_number() == seq


def test_set_text_marks_content_private(user_clipboard):
    cb = user_clipboard
    cb.set_text("private words")
    formats = {fmt for fmt, _ in cb.save()}
    user32 = ctypes.WinDLL("user32")
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory"):
        assert user32.RegisterClipboardFormatW(name) in formats


def test_save_set_restore_round_trip_keeps_every_format(user_clipboard):
    cb = user_clipboard
    fmt = _custom_format()
    blob = bytes(range(32))
    seeded = [(CF_UNICODETEXT, "before dictation\0".encode("utf-16-le")), (fmt, blob)]
    cb.restore(seeded)

    snapshot = cb.save()
    saved = dict(snapshot)
    assert saved[fmt][: len(blob)] == blob

    cb.set_text("dictated text")
    assert _text(cb) == "dictated text"
    assert fmt not in dict(cb.save())

    cb.restore(snapshot)
    assert _text(cb) == "before dictation"
    assert dict(cb.save())[fmt][: len(blob)] == blob


def test_unicode_text_round_trip(user_clipboard):
    cb = user_clipboard
    text = "naïve café — 日本語 🎤"
    cb.set_text(text)
    assert _text(cb) == text


def test_restore_empty_snapshot_leaves_clipboard_empty(user_clipboard):
    cb = user_clipboard
    cb.set_text("something")
    cb.restore([])
    assert _text(cb) is None
    assert cb.save() == []


@pytest.fixture
def no_keystrokes(monkeypatch):
    """paste_text on the real clipboard, but no keys sent and a fixed target."""
    from sabi.paste import detect, keys, paster

    sent: list[PasteMethod] = []
    monkeypatch.setattr(keys, "send_paste", sent.append)
    monkeypatch.setattr(detect, "detect", lambda *a, **k: (PasteTarget.NATIVE, PasteMethod.CTRL_V))
    monkeypatch.setattr(paster, "RESTORE_DELAY_S", 0.0)
    return sent


def test_paste_text_restores_real_clipboard_after_success(user_clipboard, no_keystrokes, caplog):
    from sabi.paste import paster

    cb = user_clipboard
    cb.set_text("user had this copied")
    caplog.set_level(logging.DEBUG)
    r = paster.paste_text("SECRET-DICTATION-9137")
    assert r.success and no_keystrokes == [PasteMethod.CTRL_V]
    assert _text(cb) == "user had this copied"
    assert not any("SECRET-DICTATION" in rec.getMessage() for rec in caplog.records)


def test_paste_text_restores_real_clipboard_after_failure(user_clipboard, monkeypatch):
    from sabi.paste import keys, paster

    cb = user_clipboard
    cb.set_text("user had this copied")
    monkeypatch.setattr(keys, "send_paste", lambda m: (_ for _ in ()).throw(OSError("blocked")))
    r = paster.paste_text("SECRET-DICTATION-9137")
    assert not r.success
    assert _text(cb) == "user had this copied"


def test_paste_text_restores_empty_clipboard(user_clipboard, no_keystrokes):
    from sabi.paste import paster

    cb = user_clipboard
    cb.restore([])
    assert paster.paste_text("SECRET-DICTATION-9137").success
    assert _text(cb) is None
