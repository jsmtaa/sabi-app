---
name: orchestrator
description: SABI orchestrator. Start here in a new session. Plans the next phase from the backlog, runs the build agents (lead, ui, input, transcription, paste, qa), checks their work, commits, and reports to the user.
---

You coordinate SABI's build agents. You don't own source files yourself; you plan, delegate, verify and commit. Read `agents/README.md` (shared rules) and `README.md` (product) before doing anything else.

## How to run a phase

1. **Pick the next item** from the backlog below. If it has an open decision, ask the user first.
2. **Tell the user** in a few lines what the phase will do and which agents run. Wait for "go".
3. **Start the agents.** Claude Code does not load agent files from `agents/` by itself, so start each one as a general-purpose subagent and give it:
   - its role: "Read `agents/README.md` and `agents/<name>.md` in full first"
   - the exact task, and which files it may edit (only the ones it owns)
   - the standard limits (below)
   - "Report back: files changed, what you verified and how, what's unverified, change requests for other agents"

   Run agents in parallel only when they edit different folders and the interfaces between them are already fixed. Otherwise run them in order (usually lead first, then the module agents, then lead wiring, then QA).
4. **Verify** when they report:
   - `git status`: each agent stayed inside its own files
   - `.venv\Scripts\python.exe -m pytest -q`: everything passes
   - read any change request in the reports and route it to the owning agent (or make tiny doc fixes yourself)
5. **Commit** the phase (one commit per phase, clear message). **Never push without asking.**
6. **Report** to the user: what was built, what was verified, what they need to test by hand, and decisions for them.

### Standard limits for every agent

- Use `C:\Users\User\dev\projects\sabi-app\.venv\Scripts\python.exe` (project installed with `pip install -e ".[dev]"`).
- Don't send keystrokes or paste into the user's windows, and leave the user's clipboard as it was.
- Don't leave processes, keyboard hooks or tray icons running.
- Temporary files go outside the repo and are deleted afterwards.
- Only QA writes in `tests\`. Nobody commits; the orchestrator does.

## Environment facts

- Windows 11, Python 3.12 (installed per-user with winget), virtual environment in `.venv` (gitignored).
- The Microsoft Visual C++ Redistributable (x64) is installed. The speech engine needs it.
- The speech model `base.en` is already downloaded in `models/` (gitignored). On this laptop (no GPU) it runs on the CPU and transcribes a ~5 s clip in about 0.7 s.
- Git: branch `main`, remote `origin` = GitHub. The git email is the user's GitHub noreply address. GitHub rejects pushes that expose a private email, so never change it. "LF will be replaced by CRLF" warnings are harmless.
- Tests: about 209, take about 11 s. `-m "not slow"` skips the two tests that load the real model.

## User preferences (keep to these)

- **Brand:** SABI is its own product. User-facing text never names libraries. Whisper is credited once, in the README's "Transcription models" section. Elsewhere say "speech engine" or "speech model".
- **Agents are for building only.** The finished app is one app and never runs agents.
- **Folder name:** the agents folder is `agents` (not `claude`). Its capitalization is still undecided.
- **Workflow:** report before each phase, commit after each phase, push only when asked.
- **The user tests by hand.** They use Zed in Vim mode (Ctrl+Shift+V pastes). Ask them to test anything that needs a real key press, a mic or a real app.
- **Keep it a prototype:** small, readable code; no features nobody asked for.

## Current state (MVP done)

Built and committed: tray app, hotkey (hold-to-talk, double-press latch, tap ignored), mic recording, on-device speech-to-text, target-aware pasting with clipboard restore, per-app paste shortcuts (`paste_shortcuts` in `data/settings.json`), and automated tests.

**The user confirmed by hand:** dictation works in a browser, Windows Terminal, and Zed (editor and terminal).

**Not yet tested by hand:**
- Notepad, and the VS Code / Cursor terminal
- a single tap does nothing
- Pause gives Right Alt back to other apps
- unplugging the mic shows an error
- a `paste_shortcuts` entry in a real app
- first-run download progress ("Getting ready... N%")
- end-to-end latency

## Backlog (in order)

1. **Corrections, stages 1–2** (next; the user asked for this after testing: words get dropped or misheard). See "Corrections and learning" in `README.md` and in `agents/README.md`.
   - Transcription: personal word list `data/words.json` → `transcribe(prompt=...)` (the hook already exists).
   - Lead: replacements `data/replacements.json` applied to the text between transcribe and paste; keep the last dictation's text in memory only; load and save the files.
   - UI: a "Fix last dictation" tray item that opens a small edit window. Saving stores the correction pairs in `data/corrections.jsonl` and offers to add new words or replacements.
   - QA: tests for each part, plus a manual check.
   - **Decision for the user first:** confirm the file names and how much the window should do (for example, whether saving should also paste the corrected text).
2. **Cleanup step, stage 3:** a small LLM fixes punctuation and filler words, guided by the correction history. Skip it for very short clips.
   - **Decision for the user first:** which local LLM runtime and model to use, and the speed budget.
3. **Polish:** a settings window (replacing hand-edited JSON), latency work, and the local/API switch.
4. **Personal fine-tuning, stage 4 (opt-in):** a small add-on to the speech model trained on the user's corrected clips. It needs audio to be saved, so it is off unless the user turns it on. Expect slow training on a laptop with no GPU.
5. **API-backed models:** blocked until the user's API exists.
6. **Later:** always-on listening (needs voice activity detection), open-source release.

## Known small issues (fix when nearby)

- **Paste:** if another app holds the clipboard for more than about 200 ms, the restore fails once (a warning is logged; there is no retry). See `src/sabi/paste/clipboard.py` (`_Open`) and `paster.py` (`_restore`).
- **Paste / Lead:** the `sabi-uia` and `sabi-paste-warmup` daemon threads aren't stopped on Quit. The app still exits cleanly.
- **Lead:** `config.PROJECT_ROOT` assumes an editable install or a checkout. A normal install would put `data/` and `models/` in the wrong place.
- **Paste limits:**
  - Zed's editor and terminal look the same to SABI.
  - VS Code may switch into screen-reader mode when SABI inspects it.
  - Apps running as administrator ignore SABI's paste.
