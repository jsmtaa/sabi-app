"""Paste: keystroke building, terminal text, and paste_text with a fake clipboard.

Nothing here sends keystrokes or touches the real clipboard (see
test_clipboard.py for that).
"""

from __future__ import annotations

import logging

import pytest

from sabi.common import PasteMethod, PasteResult, PasteTarget
from sabi.paste.paster import terminal_safe
from tests.conftest import windows_only

SECRET = "PURPLE-ELEPHANT-4471 my bank pin"

# ---------------------------------------------------------------- terminal_safe


@pytest.mark.parametrize(
    "text, expected",
    [
        ("ls -la", "ls -la"),
        ("ls -la\n", "ls -la"),
        ("ls -la\r\n\r\n", "ls -la"),
        ("first line\nsecond line", "first line second line"),
        ("first line \r\n  second line\n", "first line second line"),
        ("a\n\n\nb", "a b"),
        ("a\rb", "a b"),
        ("keep  double  spaces", "keep  double  spaces"),
        ("\n", ""),
        ("", ""),
    ],
)
def test_terminal_safe(text, expected):
    out = terminal_safe(text)
    assert out == expected
    assert "\n" not in out and "\r" not in out


# ---------------------------------------------------------------- build_events


@windows_only
class TestBuildEvents:
    @pytest.fixture(autouse=True)
    def _keys(self):
        from sabi.paste import keys

        self.k = keys

    def _check_balanced(self, events):
        pressed: set[int] = set()
        for vk, up in events:
            if up:
                pressed.discard(vk)
            else:
                pressed.add(vk)
        assert not pressed, "a key was left pressed"

    def test_ctrl_v(self):
        k = self.k
        assert k.build_events(PasteMethod.CTRL_V, []) == [
            (k.VK_CTRL_L, False), (k.VK_V, False), (k.VK_V, True), (k.VK_CTRL_L, True),
        ]  # fmt: skip

    def test_ctrl_shift_v(self):
        k = self.k
        assert k.build_events(PasteMethod.CTRL_SHIFT_V, []) == [
            (k.VK_CTRL_L, False), (k.VK_SHIFT_L, False), (k.VK_V, False),
            (k.VK_V, True), (k.VK_SHIFT_L, True), (k.VK_CTRL_L, True),
        ]  # fmt: skip

    def test_shift_insert(self):
        k = self.k
        assert k.build_events(PasteMethod.SHIFT_INSERT, []) == [
            (k.VK_SHIFT_L, False), (k.VK_INSERT, False), (k.VK_INSERT, True), (k.VK_SHIFT_L, True),
        ]  # fmt: skip

    def test_none_sends_nothing(self):
        assert self.k.build_events(PasteMethod.NONE, []) == []

    def test_held_right_alt_is_released_with_a_menu_guard_first(self):
        k = self.k
        ev = k.build_events(PasteMethod.CTRL_V, [k.VK_ALT_R])
        assert ev[:3] == [(k.VK_NONE, False), (k.VK_NONE, True), (k.VK_ALT_R, True)]
        assert ev[3:] == k.build_events(PasteMethod.CTRL_V, [])
        self._check_balanced(ev)

    def test_held_win_gets_menu_guard(self):
        k = self.k
        ev = k.build_events(PasteMethod.CTRL_V, [k.VK_WIN_L])
        assert ev[:2] == [(k.VK_NONE, False), (k.VK_NONE, True)]

    def test_held_shift_and_ctrl_released_without_guard(self):
        k = self.k
        ev = k.build_events(PasteMethod.SHIFT_INSERT, [k.VK_SHIFT_R, k.VK_CTRL_R])
        assert (k.VK_NONE, False) not in ev
        assert ev[:2] == [(k.VK_SHIFT_R, True), (k.VK_CTRL_R, True)]
        self._check_balanced(ev)

    @pytest.mark.parametrize("method", list(PasteMethod))
    def test_every_method_leaves_no_key_down(self, method):
        self._check_balanced(self.k.build_events(method, list(self.k.MODIFIERS)))


# ---------------------------------------------------------- paste_text (fakes)


class FakeClipboard:
    """Stands in for sabi.paste.clipboard. Records calls."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.current: list = [(13, b"user\x00")]
        self.seq = 100
        self.fail_save = self.fail_set = False
        self.someone_copied = False

    def save(self):
        self.calls.append("save")
        if self.fail_save:
            raise OSError("clipboard is busy")
        return list(self.current)

    def set_text(self, text):
        self.calls.append("set_text")
        if self.fail_set:
            raise OSError("could not set clipboard text")
        self.current = [(13, text)]
        self.seq += 1
        return self.seq

    def sequence_number(self):
        return self.seq + (1 if self.someone_copied else 0)

    def restore(self, snapshot):
        self.calls.append("restore")
        self.current = list(snapshot)


@windows_only
class TestPasteText:
    @pytest.fixture(autouse=True)
    def _fakes(self, monkeypatch, caplog):
        from sabi.paste import clipboard, detect, keys, paster

        self.cb = FakeClipboard()
        self.sent: list[PasteMethod] = []
        self.send_error: Exception | None = None
        self.target = (PasteTarget.NATIVE, PasteMethod.CTRL_V)

        def send_paste(method):
            if self.send_error:
                raise self.send_error
            self.sent.append(method)

        for name in ("save", "set_text", "sequence_number", "restore"):
            monkeypatch.setattr(clipboard, name, getattr(self.cb, name))
        monkeypatch.setattr(keys, "send_paste", send_paste)
        monkeypatch.setattr(detect, "detect", lambda *a, **k: self.target)
        monkeypatch.setattr(paster, "RESTORE_DELAY_S", 0.0)
        caplog.set_level(logging.DEBUG)
        self.caplog = caplog
        self.paste = paster.paste_text
        yield
        # privacy: the dictated text never reaches the log, at any level
        for rec in caplog.records:
            assert "PURPLE-ELEPHANT" not in rec.getMessage()
            assert "PURPLE-ELEPHANT" not in (rec.exc_text or "")

    def test_success_restores_clipboard(self):
        original = list(self.cb.current)
        r = self.paste(SECRET)
        assert r == PasteResult(PasteTarget.NATIVE, PasteMethod.CTRL_V, True)
        assert self.sent == [PasteMethod.CTRL_V]
        assert self.cb.calls == ["save", "set_text", "restore"]
        assert self.cb.current == original

    def test_failed_keystroke_still_restores_clipboard(self):
        original = list(self.cb.current)
        self.send_error = OSError("SendInput sent 0/4 events")
        r = self.paste(SECRET)
        assert not r.success and r.error
        assert r.method is PasteMethod.NONE
        assert self.cb.calls[-1] == "restore"
        assert self.cb.current == original

    def test_failed_set_text_still_restores_clipboard(self):
        original = list(self.cb.current)
        self.cb.fail_set = True
        r = self.paste(SECRET)
        assert not r.success
        assert self.sent == []
        assert self.cb.calls == ["save", "set_text", "restore"]
        assert self.cb.current == original

    def test_unsaveable_clipboard_still_pastes(self):
        self.cb.fail_save = True
        r = self.paste(SECRET)
        assert r.success
        assert self.sent == [PasteMethod.CTRL_V]
        assert "restore" not in self.cb.calls

    def test_new_copy_during_paste_is_not_overwritten(self):
        self.cb.someone_copied = True
        r = self.paste(SECRET)
        assert r.success
        assert "restore" not in self.cb.calls

    def test_terminal_gets_newline_free_text_and_its_own_shortcut(self, monkeypatch):
        self.target = (PasteTarget.TERMINAL, PasteMethod.SHIFT_INSERT)
        seen = []
        orig = self.cb.set_text
        monkeypatch.setattr("sabi.paste.clipboard.set_text", lambda t: (seen.append(t), orig(t))[1])
        r = self.paste("dir\n")
        assert r == PasteResult(PasteTarget.TERMINAL, PasteMethod.SHIFT_INSERT, True)
        assert seen == ["dir"]
        assert self.sent == [PasteMethod.SHIFT_INSERT]

    def test_terminal_with_only_newlines_sends_nothing(self):
        self.target = (PasteTarget.TERMINAL, PasteMethod.CTRL_SHIFT_V)
        r = self.paste("\r\n")
        assert r == PasteResult(PasteTarget.TERMINAL, PasteMethod.NONE, True)
        assert self.cb.calls == [] and self.sent == []

    def test_empty_text_touches_nothing(self):
        r = self.paste("")
        assert r == PasteResult(PasteTarget.UNKNOWN, PasteMethod.NONE, True)
        assert self.cb.calls == [] and self.sent == []

    def test_detection_failure_uses_fallback(self, monkeypatch):
        from sabi.paste import detect

        # real detect(), but the focus lookup blows up
        monkeypatch.setattr(detect, "detect", _ORIGINAL_DETECT)
        monkeypatch.setattr(detect, "foreground_info", lambda: 1 / 0)
        r = self.paste(SECRET)
        assert r.success
        assert r.target is PasteTarget.UNKNOWN
        assert self.sent == [PasteMethod.CTRL_V]


from sabi.paste.detect import detect as _ORIGINAL_DETECT  # noqa: E402
