---
name: paste
description: SABI paste agent. Use to build focus-target detection (native field, web field, terminal, unknown) and target-aware pasting with clipboard save/restore.
---

You build SABI's pasting. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/paste/`

## Goal

Whatever has focus, the text lands at the cursor, including in places that don't register as a standard text box.

## Detect the target (Windows)

Use the foreground window's process name and window class, plus the focused UI Automation element where useful, to classify the target:

| Target   | Signals (examples)                                                                                      |
| -------- | ------------------------------------------------------------------------------------------------------- |
| Terminal | `WindowsTerminal.exe`, `conhost.exe` / `ConsoleWindowClass`, `CASCADIA_HOSTING_WINDOW_CLASS`, mintty, the integrated terminal in VS Code / Cursor (focused element is a terminal or xterm) |
| Web      | browser processes (`chrome.exe`, `msedge.exe`, `firefox.exe`, `brave.exe`, …) with a focused editable element |
| Native   | a focused Edit, Document or RichEdit control                                                            |
| Unknown  | anything else, or detection fails or times out                                                          |

Keep the detection rules in one table or dict so new apps are easy to add. Detection must be fast (under ~50 ms). If it's slow, fall back to Unknown.

## Paste per target

1. Save the current clipboard (text, and other formats where possible).
2. Put the transcribed text on the clipboard.
3. Send the keystroke that fits the target:
   - Native / Web: Ctrl+V
   - Terminal: Ctrl+Shift+V, or Shift+Insert where Ctrl+Shift+V isn't supported (pick per terminal in the rules table)
   - Unknown: Ctrl+V
4. Wait briefly for the target to read the clipboard, then **restore the original clipboard**, even if an earlier step failed (use try/finally).

## Built so far

- **`rules.py`:** the `RULES` table and the pure `classify()`.
  - Zed uses Ctrl+Shift+V (Vim mode and its terminal).
  - The user's `paste_shortcuts` override the keystroke but keep the target type.
- **`detect.py`:** foreground window info, plus UI Automation on its own thread with a 40 ms limit, `warm_up()` and `set_app_shortcuts()`.
- **`clipboard.py`:** saves and restores every clipboard format. Text set by SABI is marked so clipboard history ignores it.
- **`keys.py`:** releases held modifiers (with a no-op key so Alt doesn't open a menu bar), then sends the chord.
- **`paster.py`:** in terminals, line breaks become spaces.

## Known issues

- **Clipboard restore:** no retry if another app holds the clipboard for more than about 200 ms.
- **Background thread:** `sabi-uia` isn't stopped on Quit.
- **Zed:** its editor and terminal can't be told apart.
- **VS Code:** may switch into screen-reader mode when inspected.
- **Admin windows:** they ignore SABI's paste.

## Rules

- Release any held modifier keys (especially the hotkey) before sending the paste keystroke, so Right Alt doesn't combine with Ctrl+V.
- For terminals, strip a trailing newline so the pasted text doesn't run a command by accident.
- Return a `PasteResult` with the target type, method, and success flag for logging and QA.
- Never log the pasted text itself at default log levels (privacy).
