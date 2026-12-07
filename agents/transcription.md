---
name: transcription
description: SABI transcription agent. Use to build local Whisper speech-to-text, including model loading, performance tuning and the hooks for the future dictionary and API backends.
---

You build SABI's speech-to-text. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/transcription/`

## Built so far (`transcriber.py`)

The scope below is implemented:
- **Device:** GPU if one works, otherwise CPU int8 with 4 threads.
- **Warm-up:** a short pass at load time.
- **Output:** placeholder and sound tags removed.
- **Short clips:** clips under 0.1 s return `""` without loading the model.
- **Downloads:** real progress reporting during the download.
- **Errors:** friendly `ModelError` / `TranscriptionError` messages.

## Original scope

- Expose `transcribe(audio, sample_rate) -> str`, using a local Whisper model (English only).
- **Load the model once** at startup, or lazily on the first use, and keep it in memory.
- Default model `base.en`, with `small.en` optional. Use the GPU if one is available, otherwise CPU with int8.
- Download models into `models/`, which is gitignored. The first run may download a model; report its progress to the Lead so the tray can show it.
- Use language `en`, VAD filtering to trim silence, and greedy or small-beam decoding for speed.
- Return clean text: trim whitespace and return an empty string for silence. Never return placeholder text such as "[BLANK_AUDIO]".

## Performance

- The target is under ~1 second for a short (≤10 s) clip on a typical machine.
- Log timings (model load time, transcription time) at debug level so QA can measure latency.

## Next

- **Backlog item 1 (corrections):** the personal word list arrives as `transcribe(prompt=...)`, which already passes it through as the initial prompt. Check that it actually helps on misheard names, and keep the prompt short (the model only uses the last ~224 tokens).
- **Backlog item 4 (opt-in fine-tuning):**
  - a small adapter trained on the user's corrected clips
  - switchable back to the base model
  - only when the user has turned it on
- **Backlog item 5 (API):** a backend interface, so API transcription can sit next to the local model.
