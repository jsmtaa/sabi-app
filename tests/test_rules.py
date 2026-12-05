"""Paste target classification (pure rules, runs on any OS)."""

from __future__ import annotations

import pytest

from sabi.common import PasteMethod as M
from sabi.common import PasteTarget as T
from sabi.paste.rules import RULES, ElementInfo, classify, find_rule, is_editable

E = ElementInfo
XTERM = E(control_type="Edit", class_name="xterm-helper-textarea", name="Terminal 1, pwsh")
MONACO = E(control_type="Edit", class_name="inputarea monaco-mouse-cursor-text", name="Editor content")
PANE = E(control_type="Pane", class_name="Chrome_RenderWidgetHostHWND")
CHROME = "Chrome_WidgetWin_1"

# (id, process, window_class, element, expected target, expected method)
CASES = [
    # terminals inside editors and browsers
    ("vscode-terminal", "Code.exe", CHROME, XTERM, T.TERMINAL, M.CTRL_SHIFT_V),
    ("cursor-terminal", "Cursor.exe", CHROME, XTERM, T.TERMINAL, M.CTRL_SHIFT_V),
    ("browser-web-terminal", "chrome.exe", CHROME, E("Edit", "xterm-helper-textarea"), T.TERMINAL, M.CTRL_SHIFT_V),
    ("vscode-terminal-by-label", "code.exe", CHROME, E("Edit", "", "Terminal 2, bash"), T.TERMINAL, M.CTRL_SHIFT_V),
    ("windsurf-terminal-by-label", "Windsurf.exe", CHROME, E("List", "", "terminal 1"), T.TERMINAL, M.CTRL_SHIFT_V),
    # Electron editor's code editor (not its terminal)
    ("vscode-editor", "Code.exe", CHROME, MONACO, T.NATIVE, M.CTRL_V),
    ("cursor-editor", "Cursor.exe", CHROME, MONACO, T.NATIVE, M.CTRL_V),
    ("vscode-no-element", "Code.exe", CHROME, None, T.UNKNOWN, M.CTRL_V),
    # standalone terminals
    ("windows-terminal", "WindowsTerminal.exe", "CASCADIA_HOSTING_WINDOW_CLASS", None, T.TERMINAL, M.CTRL_SHIFT_V),
    ("windows-terminal-preview", "WindowsTerminalPreview.exe", "", PANE, T.TERMINAL, M.CTRL_SHIFT_V),
    ("windows-terminal-class", "", "CASCADIA_HOSTING_WINDOW_CLASS", None, T.TERMINAL, M.CTRL_SHIFT_V),
    ("conhost-class", "", "ConsoleWindowClass", None, T.TERMINAL, M.SHIFT_INSERT),
    ("cmd", "cmd.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("powershell", "powershell.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("pwsh", "pwsh.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("openconsole", "OpenConsole.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("mintty", "mintty.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("mintty-class", "", "mintty", None, T.TERMINAL, M.SHIFT_INSERT),
    ("putty", "putty.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("putty-class", "", "PuTTY", None, T.TERMINAL, M.SHIFT_INSERT),
    ("conemu", "ConEmu64.exe", "", None, T.TERMINAL, M.SHIFT_INSERT),
    ("conemu-class", "", "VirtualConsoleClass", None, T.TERMINAL, M.SHIFT_INSERT),
    ("alacritty", "alacritty.exe", "", None, T.TERMINAL, M.CTRL_SHIFT_V),
    ("wezterm", "wezterm-gui.exe", "", E("Edit"), T.TERMINAL, M.CTRL_SHIFT_V),
    # Zed: editor and terminal look the same; both get Ctrl+Shift+V
    ("zed-no-element", "zed.exe", "Zed::Window", None, T.NATIVE, M.CTRL_SHIFT_V),
    ("zed-mixed-case", "Zed.exe", "", E("Edit"), T.NATIVE, M.CTRL_SHIFT_V),
    # browsers
    ("chrome-field", "chrome.exe", CHROME, E("Edit", "", "Search"), T.WEB, M.CTRL_V),
    ("edge-contenteditable", "msedge.exe", CHROME, E("Document"), T.WEB, M.CTRL_V),
    ("firefox-field", "firefox.exe", "MozillaWindowClass", E("Edit"), T.WEB, M.CTRL_V),
    ("chrome-page-not-field", "chrome.exe", CHROME, PANE, T.UNKNOWN, M.CTRL_V),
    ("chrome-no-element", "chrome.exe", CHROME, None, T.UNKNOWN, M.CTRL_V),
    ("chrome-label-terminal-not-electron-editor", "chrome.exe", CHROME, E("Edit", "", "Terminal 1"), T.WEB, M.CTRL_V),
    # native fields
    ("notepad-edit", "notepad.exe", "Notepad", E("Edit", "Edit"), T.NATIVE, M.CTRL_V),
    ("notepad-richedit", "Notepad.exe", "Notepad", E("Document", "RichEditD2DPT"), T.NATIVE, M.CTRL_V),
    ("word-by-class", "WINWORD.EXE", "OpusApp", E("Pane", "_WwG"), T.NATIVE, M.CTRL_V),
    ("scintilla", "notepad++.exe", "Notepad++", E("Pane", "Scintilla"), T.NATIVE, M.CTRL_V),
    ("notepad-label-terminal", "notepad.exe", "Notepad", E("Edit", "Edit", "Terminal 1"), T.NATIVE, M.CTRL_V),
    # unknown
    ("explorer-pane", "explorer.exe", "CabinetWClass", E("List", "UIItemsView"), T.UNKNOWN, M.CTRL_V),
    ("nothing", "", "", None, T.UNKNOWN, M.CTRL_V),
]


@pytest.mark.parametrize(
    "process, window_class, element, target, method",
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_classify(process, window_class, element, target, method):
    assert classify(process, window_class, element) == (target, method)


def test_every_rule_is_covered_by_a_case():
    hit = {find_rule(p, w, e) for _, p, w, e, _, _ in CASES} - {None}
    missing = [r.note for r in RULES if r not in hit]
    assert not missing


def test_none_inputs_never_raise():
    assert classify(None, None, None) == (T.UNKNOWN, M.CTRL_V)  # type: ignore[arg-type]


def test_is_editable():
    assert is_editable(E("Edit"))
    assert is_editable(E("Document"))
    assert is_editable(E("Pane", "RICHEDIT50W"))
    assert not is_editable(E("Pane", "EditorPane"))  # anchored: not just any class containing "Edit"
    assert not is_editable(None)


# --- per-app paste shortcuts (user overrides) -------------------------------

def test_app_shortcut_overrides_method_but_keeps_target():
    from sabi.common import PasteMethod, PasteTarget
    from sabi.paste.rules import ElementInfo, classify

    vim = {"code.exe": PasteMethod.CTRL_SHIFT_V}
    editor = ElementInfo(control_type="Edit", class_name="native-edit-context")
    assert classify("Code.exe", "Chrome_WidgetWin_1", editor, vim) == (PasteTarget.NATIVE, PasteMethod.CTRL_SHIFT_V)
    # other apps are untouched
    assert classify("notepad.exe", "Notepad", ElementInfo(control_type="Edit"), vim) == (
        PasteTarget.NATIVE, PasteMethod.CTRL_V)
    # an override can also replace a built-in rule (Zed)
    assert classify("zed.exe", "Zed::Window", None, {"zed.exe": PasteMethod.CTRL_V})[1] is PasteMethod.CTRL_V


def test_set_app_shortcuts_normalizes_and_skips_invalid(monkeypatch):
    from sabi.common import PasteMethod
    from sabi.paste import detect

    monkeypatch.setattr(detect, "_app_shortcuts", {})
    detect.set_app_shortcuts({"Zed": "ctrl+v", " CODE.EXE ": "ctrl+shift+v", "x.exe": "alt+v", "y": "none"})
    assert detect._app_shortcuts == {"zed.exe": PasteMethod.CTRL_V, "code.exe": PasteMethod.CTRL_SHIFT_V}
