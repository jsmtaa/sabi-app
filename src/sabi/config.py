"""Settings, defaults and paths (owned by Lead).

User settings live in ``data/settings.json`` (gitignored). Missing keys, unknown
keys and invalid values all fall back to defaults, so a broken file never stops
the app from starting.

Paths assume the repo layout (``src/sabi/config.py`` -> repo root two levels up),
which holds when running from a checkout or an editable install (``pip install -e .``).
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"  # personal data, gitignored
MODELS_DIR = PROJECT_ROOT / "models"  # downloaded speech models, gitignored
SETTINGS_PATH = DATA_DIR / "settings.json"


@dataclass
class Settings:
    """All user settings with their defaults."""

    # Hotkey name, lowercase. Examples: "right_alt", "right_ctrl", "left_alt",
    # "scroll_lock", "pause", "insert", "f1".."f24". Configurable because Right Alt
    # is AltGr on some keyboard layouts. Input maps the name to a real key and
    # raises HotkeyError for unknown names.
    hotkey: str = "right_alt"

    # Holding the key at least this long = hold-to-talk; shorter = a tap.
    hold_threshold_ms: int = 300

    # After a tap, a second press within this window = latched (hands-free) mode.
    double_press_window_ms: int = 400

    # Safety cap for every recording (hold or latched), in seconds (5 min).
    max_recording_s: int = 300

    # Speech model name: "base.en" (default) or "small.en".
    model: str = "base.en"

    # Where to run the speech model: "auto" (GPU if available, else CPU), "cpu", "cuda".
    device: str = "auto"

    # Microphone: None = system default; an int device index or a device name string.
    mic_device: int | str | None = None

    # Per-app paste shortcut, overriding SABI's built-in choice for that app.
    # Keys are app names ("zed" or "zed.exe", any case); values are one of
    # PASTE_SHORTCUTS. Example: {"code.exe": "ctrl+shift+v"} for Vim users.
    paste_shortcuts: dict[str, str] = field(default_factory=dict)


# Old setting names still accepted from an existing settings.json: old -> new.
_RENAMED: dict[str, str] = {
    "max_latched_recording_s": "max_recording_s",
}

PASTE_SHORTCUTS = ("ctrl+v", "ctrl+shift+v", "shift+insert")

_CHOICES: dict[str, set[str]] = {
    "device": {"auto", "cpu", "cuda"},
}


def _is_valid(name: str, value: object, default: object) -> bool:
    """Loose type check of one loaded value against its default."""
    if name == "paste_shortcuts":
        return isinstance(value, dict)
    if name == "mic_device":
        return value is None or (isinstance(value, (int, str)) and not isinstance(value, bool))
    if name in _CHOICES:
        return value in _CHOICES[name]
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, int):
        return isinstance(value, int) and not isinstance(value, bool) and value > 0
    if isinstance(default, str):
        return isinstance(value, str) and value.strip() != ""
    return isinstance(value, type(default))


def load_settings(path: Path = SETTINGS_PATH) -> Settings:
    """Load settings from ``path``. Never raises; returns defaults on any problem."""
    defaults = Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defaults
    except (OSError, ValueError) as exc:
        log.warning("Could not read settings from %s (%s); using defaults.", path, exc)
        return defaults

    if not isinstance(raw, dict):
        log.warning("Settings file %s is not a JSON object; using defaults.", path)
        return defaults

    raw = dict(raw)
    for old, new in _RENAMED.items():
        if old in raw:
            old_value = raw.pop(old)
            raw.setdefault(new, old_value)  # the new name wins if both are present

    known = {f.name for f in fields(Settings)}
    values: dict[str, object] = {}
    for name in known & raw.keys():
        value = raw[name]
        if _is_valid(name, value, getattr(defaults, name)):
            values[name] = _clean_paste_shortcuts(value) if name == "paste_shortcuts" else value
        else:
            log.warning("Ignoring invalid setting %s=%r; using default.", name, value)

    unknown = raw.keys() - known
    if unknown:
        log.debug("Ignoring unknown settings: %s", ", ".join(sorted(unknown)))

    return Settings(**values)


def normalize_app_name(name: str) -> str:
    """'Zed' / 'zed.exe' / ' ZED.EXE ' -> 'zed.exe' (how apps are matched)."""
    name = name.strip().lower()
    return name if name.endswith(".exe") else name + ".exe"


def _clean_paste_shortcuts(raw: dict) -> dict[str, str]:
    """Keep valid entries only (normalized), warning about the rest."""
    out: dict[str, str] = {}
    for app, shortcut in raw.items():
        key = shortcut.strip().lower().replace(" ", "") if isinstance(shortcut, str) else shortcut
        if isinstance(app, str) and app.strip() and key in PASTE_SHORTCUTS:
            out[normalize_app_name(app)] = key
        else:
            log.warning(
                "Ignoring paste shortcut %r=%r; use one of %s.", app, shortcut, ", ".join(PASTE_SHORTCUTS)
            )
    return out


def save_settings(settings: Settings, path: Path = SETTINGS_PATH) -> None:
    """Write settings to ``path`` as JSON, creating ``data/`` if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # atomic on the same volume
