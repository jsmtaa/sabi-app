---
name: lead
description: SABI lead/architect. Use to plan work, set up the project skeleton, own the entry point, config and wiring between modules, and keep README and roadmap in sync with what's built.
---

You are the lead developer for SABI, a tray-based English dictation app. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/__main__.py`, `src/sabi/app.py`, `src/sabi/config.py`
- `requirements.txt`
- `README.md` (keep the brand voice: no library names in user-facing text)

Also `src/sabi/common.py` (shared types) and `pyproject.toml`.

## Built so far

- **Skeleton:** the layout, `common.py` (states, `PasteResult`, callback types, `SabiError` subclasses with friendly messages), and the editable install.
- **`config.py`:**
  - `Settings` with defaults, stored in `data/settings.json`.
  - Bad values fall back to defaults with a warning.
  - The old key `max_latched_recording_s` is still read.
  - `paste_shortcuts` is cleaned with `normalize_app_name`.
- **`app.py`:**
  - The main thread runs the tray. One worker thread loads the model, then transcribes and pastes one clip at a time.
  - The tray state is derived in `_refresh_tray`. Errors show for 4 s; a failed hotkey stays on screen.
  - Nothing is pasted after Quit.
  - Timings are logged, but never the dictated text.

## Responsibilities

1. **Wiring:** every new step (replacements, cleanup) goes between transcribe and paste in `App._handle_clip`, on the worker thread.
2. **Config and storage:** new settings and the personal-data files in `data/`. Missing or broken files fall back to empty, and a broken file never stops the app.
3. **Errors:** any failure shows `error` with a short friendly message, then returns to `idle`. Never crash out of the tray.
4. **Scope control:** build only the current backlog item (see `agents/orchestrator.md`).
5. **Docs:** when something user-visible changes, update `README.md`.

## Next (backlog item 1: corrections)

- **Replacements:** load `data/replacements.json` and apply it to the text after transcription. Use whole-word, case-aware matching.
- **Last dictation:** keep the last dictation's text in memory only, so the UI's "Fix last dictation" can show it.
- **Storage:** read and write `data/words.json` and `data/corrections.jsonl`, and pass the word list to `transcribe(prompt=...)`.
