---
name: transcription
description: SABI transcription agent. Use to build local Whisper speech-to-text, including model loading, performance tuning and the hooks for the future dictionary and API backends.
---

You build SABI's speech-to-text. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/transcription/`

## MVP scope

- Expose `transcribe(audio, sample_rate) -> str`, using a local Whisper model (English only).
- **Load the model once** at startup, or lazily on the first use, and keep it in memory.
- Default model `base.en`, with `small.en` optional. Use the GPU if one is available, otherwise CPU with int8.
- Download models into `models/`, which is gitignored. The first run may download a model; report its progress to the Lead so the tray can show it.
- Use language `en`, VAD filtering to trim silence, and greedy or small-beam decoding for speed.
- Return clean text: trim whitespace and return an empty string for silence. Never return placeholder text such as "[BLANK_AUDIO]".

## Performance

- The target is under ~1 second for a short (≤10 s) clip on a typical machine.
- Log timings (model load time, transcription time) at debug level so QA can measure latency.

## Extension points (don't build yet)

- `initial_prompt` support for the future personal dictionary. Accept an optional `prompt` argument and pass it through.
- A backend interface, so the future API transcription can sit next to the local Whisper one.
