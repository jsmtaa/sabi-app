"""Settings: defaults, save/load round trip, fallbacks for bad files."""

from __future__ import annotations

import json
from dataclasses import asdict

import pytest

from sabi.config import Settings, load_settings, save_settings


def write(path, data) -> None:
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_defaults():
    s = Settings()
    assert s.hotkey == "right_alt"
    assert s.hold_threshold_ms == 300
    assert s.double_press_window_ms == 400
    assert s.max_recording_s == 300
    assert s.model == "base.en"
    assert s.device == "auto"
    assert s.mic_device is None


def test_missing_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "nope.json") == Settings()


def test_round_trip(tmp_path):
    path = tmp_path / "data" / "settings.json"  # data/ doesn't exist yet
    s = Settings(hotkey="scroll_lock", hold_threshold_ms=250, double_press_window_ms=500,
                 max_recording_s=60, model="small.en", device="cpu", mic_device=3)  # fmt: skip
    save_settings(s, path)
    assert path.exists()
    assert not (path.parent / "settings.json.tmp").exists()
    assert load_settings(path) == s


def test_round_trip_mic_by_name(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(mic_device="USB Microphone"), path)
    assert load_settings(path).mic_device == "USB Microphone"


def test_partial_file_keeps_other_defaults(tmp_path):
    path = tmp_path / "settings.json"
    write(path, {"hotkey": "right_ctrl"})
    assert load_settings(path) == Settings(hotkey="right_ctrl")


@pytest.mark.parametrize(
    "key, value",
    [
        ("hotkey", ""),
        ("hotkey", "   "),
        ("hotkey", 5),
        ("hold_threshold_ms", -1),
        ("hold_threshold_ms", 0),
        ("hold_threshold_ms", "300"),
        ("hold_threshold_ms", True),
        ("hold_threshold_ms", 250.5),
        ("double_press_window_ms", None),
        ("max_recording_s", [60]),
        ("model", None),
        ("device", "gpu"),
        ("device", "CPU"),
        ("mic_device", True),
        ("mic_device", 1.5),
        ("mic_device", ["mic"]),
    ],
)
def test_invalid_value_falls_back_to_default(tmp_path, key, value):
    path = tmp_path / "settings.json"
    write(path, {key: value, "hotkey": "f9"} if key != "hotkey" else {key: value})
    s = load_settings(path)
    assert getattr(s, key) == getattr(Settings(), key)
    if key != "hotkey":
        assert s.hotkey == "f9"  # one bad value doesn't throw away the rest


def test_unknown_keys_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    write(path, {"colour": "blue", "hotkey": "pause", "nested": {"a": 1}})
    assert load_settings(path) == Settings(hotkey="pause")


@pytest.mark.parametrize("content", ["{not json", "", "[1, 2, 3]", '"right_alt"', "null"])
def test_broken_file_gives_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    write(path, content)
    assert load_settings(path) == Settings()


def test_non_utf8_file_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b'{"hotkey": "\xff\xfe"}')
    assert load_settings(path) == Settings()


def test_old_key_max_latched_recording_s_is_still_read(tmp_path):
    path = tmp_path / "settings.json"
    write(path, {"max_latched_recording_s": 120})
    assert load_settings(path).max_recording_s == 120


def test_new_key_wins_over_old_key(tmp_path):
    path = tmp_path / "settings.json"
    write(path, {"max_latched_recording_s": 120, "max_recording_s": 90})
    assert load_settings(path).max_recording_s == 90


def test_invalid_old_key_falls_back(tmp_path):
    path = tmp_path / "settings.json"
    write(path, {"max_latched_recording_s": -5})
    assert load_settings(path).max_recording_s == Settings().max_recording_s


def test_saved_file_is_plain_json_of_all_settings(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(), path)
    assert json.loads(path.read_text(encoding="utf-8")) == asdict(Settings())


# --- per-app paste shortcuts -------------------------------------------------

def test_paste_shortcuts_default_empty():
    from sabi.config import Settings

    assert Settings().paste_shortcuts == {}


def test_paste_shortcuts_load_normalized_and_invalid_dropped(tmp_path):
    import json

    from sabi.config import load_settings

    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"paste_shortcuts": {
        "Code": "Ctrl+Shift+V", "zed.exe": "shift + insert", "bad.exe": "alt+v", "": "ctrl+v", "n.exe": 3,
    }}), encoding="utf-8")
    assert load_settings(p).paste_shortcuts == {"code.exe": "ctrl+shift+v", "zed.exe": "shift+insert"}


def test_paste_shortcuts_not_a_dict_falls_back(tmp_path):
    import json

    from sabi.config import load_settings

    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"paste_shortcuts": ["code.exe"]}), encoding="utf-8")
    assert load_settings(p).paste_shortcuts == {}


def test_paste_shortcuts_round_trip(tmp_path):
    from sabi.config import Settings, load_settings, save_settings

    p = tmp_path / "settings.json"
    save_settings(Settings(paste_shortcuts={"code.exe": "ctrl+shift+v"}), p)
    assert load_settings(p).paste_shortcuts == {"code.exe": "ctrl+shift+v"}
