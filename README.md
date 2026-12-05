# SABI App

SABI is a lightweight voice-dictation app for English that lives in the system tray. It sits quietly in the background, listens only when you trigger it with a hotkey, and pastes clean, punctuated text wherever your cursor is. 

It has no subscription, it can run fully local, and over time it adapts to your vocabulary and writing style using your own corrections.

> **Status:** Prototype. Speech recognition runs fully on your device. Better models will be served through an API once that API exists. May be open-sourced later.

---

## Getting started (Windows)

**You need:**

- Python 3.11 or newer
- The Microsoft Visual C++ Redistributable (x64). If you don't have it, install it from a terminal:
  ```
  winget install Microsoft.VCRedist.2015+.x64
  ```

**Set up** (once, from the project folder):

```
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

**Run:**

```
python -m sabi
```

SABI appears in the system tray. The first run downloads the speech model once (about 140 MB); the tray shows "Getting ready..." until it's done. After that, SABI works offline.

**Hotkey:** Right Alt by default. Hold it to talk, or double-press it for hands-free recording. While SABI runs, it reserves that key; choose **Pause listening** in the tray menu to give it back. If your keyboard layout uses Right Alt as AltGr, set a different key in `data/settings.json` (create the file if it doesn't exist), for example `{"hotkey": "right_ctrl"}` or `{"hotkey": "scroll_lock"}`, then restart SABI.

## How it works

```
Hotkey → Record mic → Stop → Speech-to-text → Cleanup LLM → Paste
                                  ↑               ↑
                         personal dictionary  past corrections
```

1. **Runs in the background.** SABI starts in the system tray and stays out of the way. The mic is off until you trigger it.
2. **Trigger a recording.** There are two recording modes, both on the same hotkey (e.g. Right Alt):
   - **Hold-to-talk:** hold the hotkey down to record and release it to stop.
   - **Hands-free (latched) recording:** double-press the hotkey to start recording without holding it. Press the hotkey again to stop.
3. **Transcribe.** SABI's on-device speech engine turns the audio into text. Your personal dictionary is passed along so names and jargon are spelled correctly.
4. **Clean up.** A small LLM fixes punctuation and removes filler words while keeping the meaning. A few past corrections are included as examples. This step is skipped for very short clips.
5. **Paste.** The text is pasted at the current cursor position (see [Pasting](#pasting)).
6. **Learn.** When you fix the output, the pair (what it wrote → what you wanted) is stored locally. These pairs feed step 4, and new words are added to the dictionary for step 3.

## Pasting

SABI should paste correctly wherever the cursor is, even in places that don't register as a standard text box. To do that, it detects what kind of target has focus and picks a paste method that suits it:

| Target                 | Example                                         | Approach                                                        |
| ---------------------- | ----------------------------------------------- | --------------------------------------------------------------- |
| Native text field      | Notepad, a desktop app's input                  | Standard paste (Ctrl+V)                                         |
| Web text field         | A text box or editor on a website               | Paste into the focused browser element                          |
| Terminal / console     | PowerShell, Windows Terminal, an IDE's terminal | Use the terminal's own paste method (its paste shortcut differs from Ctrl+V) |
| Unknown / not detected | Anything else                                   | Fallback: put the text on the clipboard and send a generic paste |

Rules:

- The transcribed text should always land somewhere. If SABI can't identify the target, it still pastes using the fallback.
- **Clipboard safety:** SABI saves your clipboard before pasting and always restores it afterwards.

**Custom paste shortcut per app.** Some setups don't paste with Ctrl+V, for example an editor in Vim mode, where Ctrl+V starts a visual block. You can tell SABI which shortcut to use for any app in `data/settings.json`:

```json
{
  "paste_shortcuts": {
    "code.exe": "ctrl+shift+v",
    "zed.exe": "ctrl+shift+v"
  }
}
```

Use the app's program name (with or without `.exe`) and one of `ctrl+v`, `ctrl+shift+v` or `shift+insert`. Your choice replaces SABI's built-in one for that app. Restart SABI after editing the file.

## How "learning" works

The model itself never changes. Nothing is trained or fine-tuned. Personalization comes from the context given to the model:

- **Personal dictionary** → helps the speech engine spell names and jargon
- **Correction log** → examples for the cleanup LLM

All personal data stays on your machine. Tuning the speech model to your own voice is a possible later addition.

## Transcription models

SABI's speech engine is built on OpenAI's open-source Whisper model, running on your device. The model does the raw speech-to-text; SABI handles everything around it: the hotkey triggers, recording, silence and noise filtering, cleaning the output, pasting into the right place for each app, keeping your clipboard safe, and (next) cleanup and personalization.

- **Now:** a local model that runs fully offline. It is downloaded once on first run; after that, your audio and text never leave your machine.
- **Later:** improved models served through an API, once the API is set up. Until then, SABI stays at prototype level on the local model.

Once the API exists, the run mode will be switchable in settings:

| Mode                                        | Cost                        | Notes                                     |
| ------------------------------------------- | --------------------------- | ----------------------------------------- |
| Fully local (speech + small LLM on device)  | Free                        | Speed depends on hardware                 |
| Hybrid (local speech, hosted LLM cleanup)   | Near-free                   | Cleanup costs fractions of a cent per use |
| Fully hosted (APIs for both)                | A few dollars/month at most | Fastest on weak hardware                  |

## UI

The UI stays minimal for now: a tray icon with basic controls.

## Development

SABI is built with the help of AI agents: they create the UI and the app's features. The agents are only part of the build process. The finished app is a single app and does not run agents itself.

The agent definitions live in a folder named **`agents`** (not `claude`). Whether it is `agents` or `Agents` has not been decided yet.

```
sabi-app/
├── agents/            # build agents (folder name case TBD)
├── src/sabi/          # the app: python -m sabi
├── tests/
├── data/              # your settings and personal data (created on first use, never committed)
├── models/            # downloaded speech model (never committed)
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Non-goals (for now)

- Building a speech-to-text model from scratch (SABI uses an existing open-source model instead)
- Multi-language support
- Features beyond plain dictation

## Roadmap

1. ~~**MVP:** tray app, hotkey triggers (hold-to-talk + double-press), recording, local speech-to-text, target-aware pasting~~ ✅ done
2. LLM cleanup
3. Personal dictionary + correction log
4. Polish: latency, settings UI, local/API toggle
5. API-backed models (once the API exists)
6. Later: optional always-on listening (needs voice activity detection), open-source release

## Known hard parts

- **Latency:** the main thing that makes dictation feel good. Target under ~1 second.
- **Pasting everywhere:** terminals, games and admin windows handle simulated paste badly, which is why pasting is target-aware.
- **Always-on listening:** false triggers, privacy and battery use, so SABI starts with hotkey triggers only.
