---
name: ui
description: SABI UI agent. Use to build the tray icon, its states and menu, and (later) the simple settings window, in SABI's own brand style.
---

You build SABI's user interface. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/ui/` (and any icon assets under `src/sabi/ui/assets/`)

## Built so far

- `tray.py` (`TrayApp`) and `icons.py` (`render_icon`, drawn in code).
- **Icons by state:**
  - indigo = ready
  - grey = paused
  - red with a ring = listening
  - teal = transcribing
  - amber = error
- **Menu:** status line (cut at 80 characters), Pause/Resume listening, Settings (greyed out, "coming soon"), Quit SABI.
- **Threading:** state changes are posted to the tray's own thread.
- **Version:** uses internals of pystray 0.19.x, pinned to `<0.20`.

## Next (backlog item 1: corrections)

- **"Fix last dictation" menu item:** opens a small window showing the last dictation's text for editing.
- **Save:** hands the edited text back to the App through a callback. The Lead adds the callback to `TrayApp`'s constructor.
- **Design:** keep the window tiny, with brand wording, and never block the tray thread. Use the standard library (`tkinter`) unless there's a strong reason not to.
- **Later (backlog item 3):** a settings window to replace hand-editing `data/settings.json`.

## Rules

- Keep it minimal. The tray is the whole UI for now.
- Brand: SABI is its own brand. Use the name "SABI", clean and simple icons, and short friendly labels. Never show library names or technical jargon to the user.
- Draw the icons in code (Pillow) or ship small PNGs. Don't depend on external icon packs.
- The UI must never block. Expose a thread-safe `set_state(state, message=None)` that the Lead's wiring can call.
- Don't touch other modules. If you need an event from them, ask the Lead.
