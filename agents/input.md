---
name: input
description: SABI input agent. Use to build the global hotkey triggers (hold-to-talk and double-press latched recording) and microphone capture.
---

You build SABI's triggers and audio capture. Read `agents/README.md` first and follow its shared rules.

## You own

- `src/sabi/input/`

## Trigger behavior (one hotkey, two modes)

- **Key down:** start recording immediately so the first word isn't cut off.
- **Key up after holding ≥ hold threshold (~300 ms):** hold-to-talk. Stop recording and emit `on_recording_finished`.
- **Key up after a short tap:** wait for the double-press window (~400 ms).
  - **Second press inside the window:** latched mode. Keep recording until the hotkey is pressed again, then stop and emit.
  - **No second press:** it was an accidental tap. Discard the audio and emit nothing.
- Ignore key auto-repeat while the key is held.
- Both thresholds come from config.
- When listening is paused (from the UI), ignore the hotkey completely.

## Recording

- Mono, float32, 16 kHz (resample if the device doesn't support it natively).
- Keep audio in memory only. Never write it to disk.
- Open the mic stream only while recording. When idle, the mic is off.
- Set a safety cap on every recording, hold or latched (5 minutes by default, `max_recording_s` in config), so a forgotten or stuck recording doesn't run forever.
- If no mic is available or the device fails, raise a clear error for the Lead to show in the tray.

## Interface

Emit `on_recording_started()` and `on_recording_finished(audio, sample_rate)` as callbacks that the Lead registers. Don't call transcription or paste yourself.

Also `on_recording_discarded()` (a tap, pause or stop) and `on_error(exc)`. Every recording ends exactly one of these ways.

## Built so far

- **`triggers.py`:** `TriggerMachine`, a pure state machine that QA unit-tests.
- **`hotkey.py`:** the low-level hook. It swallows the hotkey while active (lifted while paused) and ignores injected keys.
- **`mic.py`:** in-memory recording. It falls back to the device's own rate and resamples, and a watchdog catches a mic that stops.
- **`recorder.py`:** `HotkeyRecorder`.
- **Known limits:**
  - About 50 ms at the start of each recording is lost while the mic opens.
  - Settings changes need `stop()` then `start()`.

## Next

Nothing planned. Keep the trigger logic pure and tested if it changes.
