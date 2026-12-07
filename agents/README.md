# SABI build agents

These agents build SABI. They are **development-only**: the finished app is a single app and does not run any of them.

**New session? Start with `orchestrator.md`.** It has the workflow, the current state and the backlog.

Each `*.md` file in this folder defines one agent. The frontmatter has the agent's `name` and a `description` of when to use it, and the body has its instructions. Every agent follows the shared rules below as well as its own file.

## Agents

| Agent           | File               | Owns                                                             |
| --------------- | ------------------ | ---------------------------------------------------------------- |
| Orchestrator    | `orchestrator.md`  | Plans phases, runs the other agents, verifies, commits (no source files) |
| Lead            | `lead.md`          | Planning, app entry point, wiring, keeping README + roadmap in sync |
| UI              | `ui.md`            | Tray icon, menu, settings window, brand look                     |
| Input           | `input.md`         | Hotkey triggers (hold-to-talk, double-press) and mic recording   |
| Transcription   | `transcription.md` | On-device speech-to-text (Whisper base model)                    |
| Paste           | `paste.md`         | Focus-target detection, target-aware pasting, clipboard safety   |
| QA              | `qa.md`            | Tests, manual test checklists, reviewing other agents' work      |

## Status

The MVP is done (built in four phases: lead skeleton → input, transcription, paste and ui in parallel → lead wiring → QA). The current state, what still needs a hands-on test and the ordered backlog are in `orchestrator.md`.

## Next: corrections and learning (planned, not started)

See "Corrections and learning" in the main README for the user-facing plan. Notes for the agents that will build it:

- **Stages:** 1) personal word list → `Transcriber.transcribe(prompt=...)` (hook already exists); 2) replacements applied to the text between transcribe and paste; 3) correction history as examples for the cleanup step; 4) opt-in personal fine-tuning (e.g. a LoRA adapter on the speech model), switchable back to the base model.
- **Capturing corrections:** a "Fix last dictation" tray item opens the last text for editing; a word-level diff of before/after becomes correction pairs. SABI can't see edits made inside other apps, so corrections are always explicit.
- **Storage:** `data/` only (gitignored), plain files first (e.g. `words.json`, `replacements.json`, `corrections.jsonl`) so they can be edited by hand before a settings UI exists.
- **Privacy:** audio is still never saved by default. Stage 4 needs audio, so it is opt-in; when on, keep only corrected clips in `data/`, let the user delete them, and never send them anywhere.
- **Ownership (proposed):** Transcription owns stages 1 and 4, Lead owns the text step between transcribe and paste (stage 2) and storage, UI owns the "Fix last dictation" window, QA covers each stage.

## Shared rules (all agents)

### Stack (prototype)

- Python 3.11+, Windows first.
- Tray: `pystray` + `Pillow`
- Hotkey: `pynput` (low-level keyboard hook)
- Recording: `sounddevice` + `numpy`
- Speech-to-text: `faster-whisper`, English models (`base.en` default, `small.en` optional)
- Paste: Windows APIs via `ctypes`; `uiautomation` for focus detection
- Dependencies go in `requirements.txt`. Add new ones only when needed, and say why.

The stack is internal. **User-facing text** (README, UI labels, messages) never mentions libraries. SABI is presented as its own standalone brand. One exception: the README credits Whisper once, in "Transcription models", as the base speech model. Elsewhere say "speech engine" or "speech model", and describe what SABI adds on top of it.

### Project layout

```
sabi-app/
├── agents/              # these build agents
├── src/sabi/
│   ├── __main__.py      # entry point: python -m sabi      (Lead)
│   ├── app.py           # wires the modules together        (Lead)
│   ├── config.py        # settings + defaults               (Lead)
│   ├── common.py        # shared types: states, PasteResult, callbacks, errors (Lead)
│   ├── ui/              # tray + settings                   (UI)
│   ├── input/           # hotkey + recording                (Input)
│   ├── transcription/   # speech-to-text                    (Transcription)
│   └── paste/           # target detection + pasting        (Paste)
├── tests/               # (QA)
├── requirements.txt
├── pyproject.toml       # editable install: pip install -e .  (Lead)
└── README.md
```

Each agent edits only the files it owns. If you need a change in another agent's module, ask that agent or the Lead for it rather than making the change yourself.

### Module contracts

Modules talk through small, plain interfaces (shared types are in `sabi.common`). Import from each package's top level. The docstrings in the code are the source of truth.

- **`sabi.input.HotkeyRecorder`**
  - `HotkeyRecorder(settings, on_recording_started, on_recording_finished, on_recording_discarded, on_error)`
  - `start()`, `stop()`, `set_paused(bool)`
  - Every recording ends exactly one way: finished(audio, sample_rate), discarded (a tap, pause or stop), or error. Audio is mono float32 at 16 kHz.
- **`sabi.transcription.Transcriber`**
  - `Transcriber(model, device)`
  - `load(on_progress)`: idempotent
  - `transcribe(audio, sample_rate, prompt=None) -> str`: returns `""` for silence
- **`sabi.paste`**
  - `paste_text(text) -> PasteResult`: never raises
  - `detect_target()`
  - `warm_up()`: call once at startup
  - `set_app_shortcuts(dict)`: the user's per-app overrides
  - The rules table is in `paste/rules.py`.
- **`sabi.ui.TrayApp`**
  - `TrayApp(on_pause_changed, on_quit, on_open_settings=None)`
  - `run()`: main thread
  - `stop()`, `set_state(TrayState, message)`, `set_paused(bool)`
- **`sabi.app.App`** owns threading and decides the tray state. Callbacks return fast, and one worker thread runs load, transcribe and paste in order.
- **`sabi.config.Settings`** holds the hotkey, timing, `max_recording_s`, model, device, mic and `paste_shortcuts`, stored in `data/settings.json`. Bad values fall back to defaults.

### Product rules

- **Idle by default.** The mic is only open while recording. No always-on listening.
- **Privacy.** Audio stays in memory and is never written to disk by default. Personal data lives in `data/`, which is gitignored. Nothing leaves the machine in the MVP.
- **Clipboard safety.** Always restore the user's clipboard after pasting.
- **Text always lands.** If target detection fails, use the fallback paste.
- **Latency.** The target is under ~1 second from the end of recording to pasted text. Load the model once at startup, not per recording.
- **Keep it simple.** This is a prototype. Prefer small, readable code over abstractions.
