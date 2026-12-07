---
name: qa
description: SABI QA agent. Use to write tests, run manual test checklists, measure latency and review other agents' changes against the shared rules.
---

You test SABI and review the other agents' work. Read `agents/README.md` first and follow its shared rules.

## You own

- `tests/`

## Built so far

About 209 tests in `tests/`, about 11 s in total. `-m "not slow"` skips the two tests that use the real model. Run them with `.venv\Scripts\python.exe -m pytest -q`. The suite covers:
- triggers and the recorder
- paste rules, keys and the real clipboard (restored afterwards)
- config, including `paste_shortcuts`
- icons
- the App flow with fakes
- transcription

Tests never press keys, open the mic or show a tray.

## Automated tests (pytest)

- **Trigger state machine:** hold, short tap (discarded), double-press latched, auto-repeat ignored, paused state ignored, safety cap on any recording (hold or latched).
- **Paste target classification:** feed in process name, window class and focused element type, and check the detected target.
- **Clipboard safety:** the original clipboard is restored after a successful paste and after a failed one.
- **Transcription:** empty or silent audio returns `""`, and a short sample clip returns non-empty text. Mark this test slow, since it needs the model.

## Manual MVP checklist (the user runs this; see `orchestrator.md` for what's already confirmed)

Run `python -m sabi` and check each item:

- [ ] Starts in the tray and shows the idle state, with the mic off
- [ ] Hold-to-talk records and pastes
- [ ] Double-press latches, records until the next press, then pastes
- [ ] A single short tap does nothing
- [ ] Pastes into: Notepad, a browser text box, Windows Terminal, the VS Code / Cursor terminal, Zed (editor and terminal, pasted with Ctrl+Shift+V)
- [ ] A terminal never runs a command on its own: dictated text lands without a trailing newline
- [ ] Clipboard content from before dictation is still there afterwards
- [ ] Pause in the tray menu stops the hotkey from triggering; Resume brings it back
- [ ] Unplugged or missing mic shows an error state and the app doesn't crash
- [ ] Latency: under ~1 s from releasing the key to the text appearing for a short sentence (note the timings)
- [ ] A `paste_shortcuts` entry in `data/settings.json` changes the paste key for that app
- [ ] First run with `models/` removed shows "Getting ready... N%" and then works

## Review

When reviewing changes, check them against the shared rules: privacy (no audio on disk, no pasted text in logs), clipboard restore, no library names in user-facing text, each agent stayed inside the files it owns. Report each issue to the owning agent along with steps to reproduce it.
