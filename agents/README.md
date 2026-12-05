# SABI build agents

These agents build SABI. They are **development-only**: the finished app is a single app and does not run any of them.

Each `*.md` file in this folder defines one agent. The frontmatter has the agent's `name` and a `description` of when to use it, and the body has its instructions. Every agent follows the shared rules below as well as its own file.

## Agents

| Agent           | File               | Owns                                                             |
| --------------- | ------------------ | ---------------------------------------------------------------- |
| Lead            | `lead.md`          | Planning, app entry point, wiring, keeping README + roadmap in sync |
| UI              | `ui.md`            | Tray icon, menu, settings window, brand look                     |
| Input           | `input.md`         | Hotkey triggers (hold-to-talk, double-press) and mic recording   |
| Transcription   | `transcription.md` | Local Whisper speech-to-text                                     |
| Paste           | `paste.md`         | Focus-target detection, target-aware pasting, clipboard safety   |
| QA              | `qa.md`            | Tests, manual test checklists, reviewing other agents' work      |

## MVP build order

1. **Lead** sets up the project skeleton and the app entry point.
2. **Input**, **Transcription** and **Paste** build their modules. These can be built in parallel.
3. **UI** builds the tray app.
4. **Lead** wires everything together: hotkey → record → transcribe → paste.
5. **QA** tests each module and the full flow, then reports issues back to the owning agent.

Cleanup LLM, personal dictionary and correction log are **not** part of the MVP. Leave clear extension points for them, but don't build them yet.

## Shared rules (all agents)

### Stack (prototype)

- Python 3.11+, Windows first.
- Tray: `pystray` + `Pillow`
- Hotkey: `pynput` (or `keyboard` if `pynput` can't tell hold from double-press reliably)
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
│   ├── transcription/   # Whisper                           (Transcription)
│   └── paste/           # target detection + pasting        (Paste)
├── tests/               # (QA)
├── requirements.txt
├── pyproject.toml       # editable install: pip install -e .  (Lead)
└── README.md
```

Each agent edits only the files it owns. If you need a change in another agent's module, ask that agent or the Lead for it rather than making the change yourself.

### Module contracts

Modules talk through small, plain interfaces so they can be built and tested separately:

- `input` emits `on_recording_started()` and `on_recording_finished(audio: numpy.ndarray, sample_rate: int)`. The audio is mono float32 at 16 kHz.
- `transcription` exposes `transcribe(audio, sample_rate) -> str`.
- `paste` exposes `paste_text(text: str) -> PasteResult`, which reports the target type and the method used.
- `ui` exposes the tray state: `idle`, `recording`, `transcribing` and `error`.

### Product rules

- **Idle by default.** The mic is only open while recording. No always-on listening.
- **Privacy.** Audio stays in memory and is never written to disk by default. Personal data lives in `data/`, which is gitignored. Nothing leaves the machine in the MVP.
- **Clipboard safety.** Always restore the user's clipboard after pasting.
- **Text always lands.** If target detection fails, use the fallback paste.
- **Latency.** The target is under ~1 second from the end of recording to pasted text. Load the model once at startup, not per recording.
- **Keep it simple.** This is a prototype. Prefer small, readable code over abstractions.
