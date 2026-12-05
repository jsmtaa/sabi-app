"""Target classification rules: a pure function of what has focus.

No Windows calls in here, so QA can unit-test it on any machine:

    classify("code.exe", "Chrome_WidgetWin_1",
             ElementInfo(control_type="Edit", class_name="xterm-helper-textarea"))
    -> (PasteTarget.TERMINAL, PasteMethod.CTRL_SHIFT_V)

To support a new app, add a ``Rule`` to ``RULES``. Rules are checked top to
bottom and the first match wins. Every condition set on a rule must hold; a
condition left as ``None`` is ignored. Conditions on the focused element never
match when the element is unknown (``None``), e.g. when UI Automation timed out.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from sabi.common import PasteMethod, PasteTarget


@dataclass(frozen=True)
class ElementInfo:
    """The focused UI Automation element (only the bits we classify on).

    ``control_type`` is the short UIA name without the "Control" suffix, e.g.
    "Edit", "Document", "Pane". ``name`` is the element's accessible label; it
    is never logged at default levels.
    """

    control_type: str = ""
    class_name: str = ""
    name: str = ""
    automation_id: str = ""
    framework_id: str = ""


@dataclass(frozen=True)
class Rule:
    """One classification rule. All set conditions must match.

    - ``processes``: foreground process exe names, lowercase (``"code.exe"``).
    - ``window_classes``: foreground top-level window class names, exact.
    - ``element_class``: regex searched (case-insensitive) in the focused element's class.
    - ``element_name``: regex searched (case-insensitive) in the focused element's name.
    - ``editable``: True = the focused element must look like a text field.
    """

    note: str
    target: PasteTarget
    method: PasteMethod
    processes: frozenset[str] | None = None
    window_classes: frozenset[str] | None = None
    element_class: str | None = None
    element_name: str | None = None
    editable: bool | None = None


def _s(*items: str) -> frozenset[str]:
    return frozenset(items)


T, M = PasteTarget, PasteMethod

BROWSERS = _s(
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
    "opera_gx.exe", "vivaldi.exe", "arc.exe", "librewolf.exe", "waterfox.exe",
    "zen.exe", "floorp.exe", "chromium.exe", "iexplore.exe", "thorium.exe",
)  # fmt: skip

# Electron code editors whose integrated terminal is an xterm.js widget.
ELECTRON_EDITORS = _s("code.exe", "code - insiders.exe", "cursor.exe", "windsurf.exe", "vscodium.exe", "trae.exe")

# Control types / element classes that mean "a text field has focus".
EDITABLE_CONTROL_TYPES = _s("Edit", "Document")
EDITABLE_CLASS_RE = re.compile(r"^(Edit|RichEdit\w*|RICHEDIT\w*|Scintilla|_WwG)$", re.IGNORECASE)

RULES: tuple[Rule, ...] = (
    # --- Terminals inside other apps (checked first: they live in editors and browsers) ---
    Rule("xterm.js terminal (VS Code, Cursor, Hyper, Tabby, web terminals)",
         T.TERMINAL, M.CTRL_SHIFT_V, element_class=r"xterm"),
    Rule("Electron editor terminal identified by its label (\"Terminal 1, ...\")",
         T.TERMINAL, M.CTRL_SHIFT_V, processes=ELECTRON_EDITORS, element_name=r"^terminal\s*\d"),
    # --- Standalone terminals ---
    Rule("Windows Terminal", T.TERMINAL, M.CTRL_SHIFT_V,
         processes=_s("windowsterminal.exe", "windowsterminalpreview.exe")),
    Rule("Windows Terminal window class", T.TERMINAL, M.CTRL_SHIFT_V,
         window_classes=_s("CASCADIA_HOSTING_WINDOW_CLASS")),
    Rule("Classic console (conhost)", T.TERMINAL, M.SHIFT_INSERT,
         window_classes=_s("ConsoleWindowClass")),
    Rule("Console processes", T.TERMINAL, M.SHIFT_INSERT,
         processes=_s("conhost.exe", "openconsole.exe", "cmd.exe", "powershell.exe", "pwsh.exe")),
    Rule("mintty (Git Bash, Cygwin, MSYS2)", T.TERMINAL, M.SHIFT_INSERT,
         processes=_s("mintty.exe")),
    Rule("mintty window class", T.TERMINAL, M.SHIFT_INSERT, window_classes=_s("mintty")),
    Rule("PuTTY / KiTTY", T.TERMINAL, M.SHIFT_INSERT,
         processes=_s("putty.exe", "kitty.exe")),
    Rule("PuTTY window class", T.TERMINAL, M.SHIFT_INSERT, window_classes=_s("PuTTY", "KiTTY")),
    Rule("ConEmu / Cmder", T.TERMINAL, M.SHIFT_INSERT,
         processes=_s("conemu64.exe", "conemu.exe", "cmder.exe")),
    Rule("ConEmu window class", T.TERMINAL, M.SHIFT_INSERT, window_classes=_s("VirtualConsoleClass")),
    Rule("Other GPU / Electron terminals", T.TERMINAL, M.CTRL_SHIFT_V,
         processes=_s("alacritty.exe", "wezterm-gui.exe", "hyper.exe", "tabby.exe", "warp.exe",
                      "rio.exe", "ghostty.exe", "fluentterminal.app.exe")),
    # --- Apps where Ctrl+V doesn't paste ---
    # Zed exposes no focused element, so its editor and terminal look the same.
    # Ctrl+Shift+V pastes in both its terminal and its Vim mode (where Ctrl+V is
    # visual block).
    Rule("Zed (editor + terminal)", T.NATIVE, M.CTRL_SHIFT_V, processes=_s("zed.exe")),
    # --- Web fields ---
    Rule("Browser with a focused text field", T.WEB, M.CTRL_V, processes=BROWSERS, editable=True),
    # --- Native fields (includes Electron apps' editors, Office, Notepad, ...) ---
    Rule("Focused text field", T.NATIVE, M.CTRL_V, editable=True),
)

DEFAULT: tuple[PasteTarget, PasteMethod] = (T.UNKNOWN, M.CTRL_V)


def is_editable(element: ElementInfo | None) -> bool:
    """True if the focused element looks like a text field."""
    if element is None:
        return False
    return element.control_type in EDITABLE_CONTROL_TYPES or bool(
        EDITABLE_CLASS_RE.match(element.class_name or "")
    )


def _matches(rule: Rule, process: str, window_class: str, element: ElementInfo | None) -> bool:
    if rule.processes is not None and process not in rule.processes:
        return False
    if rule.window_classes is not None and window_class not in rule.window_classes:
        return False
    if rule.element_class is not None:
        if element is None or not re.search(rule.element_class, element.class_name or "", re.IGNORECASE):
            return False
    if rule.element_name is not None:
        if element is None or not re.search(rule.element_name, element.name or "", re.IGNORECASE):
            return False
    if rule.editable is not None and is_editable(element) != rule.editable:
        return False
    return True


def find_rule(process: str, window_class: str, element: ElementInfo | None) -> Rule | None:
    """The first rule that matches, or None."""
    process = (process or "").lower()
    window_class = window_class or ""
    for rule in RULES:
        if _matches(rule, process, window_class, element):
            return rule
    return None


def classify(
    process: str,
    window_class: str,
    element: ElementInfo | None,
    app_shortcuts: Mapping[str, PasteMethod] | None = None,
) -> tuple[PasteTarget, PasteMethod]:
    """Classify the focused target. Pure; never raises for string/None inputs.

    ``process`` is the exe name (any case, e.g. "Code.exe"), ``window_class`` the
    foreground window's class, ``element`` the focused UIA element or None if unknown.
    ``app_shortcuts`` (lowercase exe name -> method) are the user's per-app
    overrides: they replace the keystroke but keep the detected target type.
    Returns the target type and the paste keystroke to use. Unmatched -> UNKNOWN + Ctrl+V.
    """
    rule = find_rule(process, window_class, element)
    target, method = (rule.target, rule.method) if rule else DEFAULT
    override = (app_shortcuts or {}).get((process or "").lower())
    return target, override or method
