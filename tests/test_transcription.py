"""Transcription: fast tests with a fake model, slow tests with the real base.en model."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
import wave

import numpy as np
import pytest

from sabi.common import ModelError, TranscriptionError
from sabi.config import MODELS_DIR
from sabi.transcription import Transcriber
from sabi.transcription.transcriber import _prepare_audio

LIBRARY_NAMES = ("whisper", "faster", "ctranslate", "huggingface", "cuda", "torch")


class Seg:
    def __init__(self, text: str) -> None:
        self.text = text


class FakeModel:
    def __init__(self, texts=(), error: Exception | None = None) -> None:
        self.texts = list(texts)
        self.error = error
        self.calls = 0

    def transcribe(self, samples, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return iter(Seg(t) for t in self.texts), None


def with_model(model, tmp_path) -> Transcriber:
    t = Transcriber("base.en", "cpu", models_dir=tmp_path)
    t._model = model
    return t


@pytest.mark.parametrize("n", [0, 1, 1599])
def test_short_or_empty_audio_returns_empty_without_running_model(tmp_path, n):
    model = FakeModel([" should not appear"])
    t = with_model(model, tmp_path)
    assert t.transcribe(np.zeros(n, dtype=np.float32), 16000) == ""
    assert model.calls == 0


def test_short_clip_needs_no_model(tmp_path, monkeypatch):
    t = Transcriber("base.en", "cpu", models_dir=tmp_path)

    def no_load(*a, **k):
        raise AssertionError("model was loaded for a clip shorter than 0.1 s")

    monkeypatch.setattr(t, "load", no_load)
    assert t.transcribe(np.zeros(100, dtype=np.float32), 16000) == ""


@pytest.mark.parametrize(
    "segments, expected",
    [
        ([" Hello", " world."], "Hello world."),
        ([" [BLANK_AUDIO]"], ""),
        (["[Music]", " (upbeat music)", " *sighs*", " ♪♪"], ""),
        ([" I said (quietly) hi."], "I said (quietly) hi."),
        ([" Hello [inaudible] there."], "Hello there."),
        ([], ""),
    ],
)
def test_non_speech_tags_are_dropped(tmp_path, segments, expected):
    t = with_model(FakeModel(segments), tmp_path)
    assert t.transcribe(np.zeros(16000, dtype=np.float32), 16000) == expected


def test_decode_failure_raises_friendly_error(tmp_path):
    t = with_model(FakeModel(error=RuntimeError("ctranslate2 exploded")), tmp_path)
    with pytest.raises(TranscriptionError) as info:
        t.transcribe(np.zeros(16000, dtype=np.float32), 16000)
    assert not any(n in str(info.value).lower() for n in LIBRARY_NAMES)


@pytest.mark.parametrize(
    "model, device",
    [("tiny", "cpu"), ("base.en", "tpu")],
)
def test_bad_model_or_device_raises_model_error(tmp_path, model, device):
    t = Transcriber(model, device, models_dir=tmp_path)
    with pytest.raises(ModelError) as info:
        t.load()
    assert not any(n in str(info.value).lower() for n in LIBRARY_NAMES)
    assert not t.is_loaded


def test_prepare_audio_mixes_stereo_and_resamples():
    stereo = np.ones((48000, 2), dtype=np.float32)
    out = _prepare_audio(stereo, 48000)
    assert out.dtype == np.float32 and out.ndim == 1
    assert out.size == 16000
    nan = np.array([np.nan, np.inf, 0.5], dtype=np.float32)
    assert np.all(np.isfinite(_prepare_audio(nan, 16000)))


# ---------------------------------------------------------------- slow: real model

MODEL_READY = (MODELS_DIR / "base.en" / "model.bin").exists()
needs_model = pytest.mark.skipif(not MODEL_READY, reason="models/base.en not downloaded")


@pytest.fixture(scope="module")
def real_transcriber():
    t = Transcriber("base.en", "auto")
    t.load()
    return t


def _tts_wav(path, sentence: str) -> None:
    """Speak ``sentence`` into a 16 kHz mono WAV using Windows' built-in voice."""
    if sys.platform != "win32" or not shutil.which("powershell.exe"):
        pytest.skip("Windows speech synthesis not available")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
        "16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, "
        "[System.Speech.AudioFormat.AudioChannel]::Mono); "
        f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{sentence}'); $s.Dispose()"
    )
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                       check=True, capture_output=True, timeout=60)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Windows speech synthesis failed")
    if not path.exists() or path.stat().st_size < 1000:
        pytest.skip("Windows speech synthesis produced no audio")


def _read_wav(path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 1
        rate = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    return pcm.astype(np.float32) / 32768.0, rate


@pytest.mark.slow
@needs_model
def test_real_model_returns_empty_for_silence(real_transcriber):
    assert real_transcriber.transcribe(np.zeros(16000 * 2, dtype=np.float32), 16000) == ""
    rng = np.random.default_rng(0)
    quiet_noise = (rng.standard_normal(16000 * 2) * 0.001).astype(np.float32)
    assert real_transcriber.transcribe(quiet_noise, 16000) == ""


@pytest.mark.slow
@needs_model
def test_real_model_transcribes_spoken_sentence(real_transcriber, tmp_path):
    wav = tmp_path / "sample.wav"
    _tts_wav(wav, "The quick brown fox jumps over the lazy dog.")
    audio, rate = _read_wav(wav)
    start = time.perf_counter()
    text = real_transcriber.transcribe(audio, rate)
    elapsed = time.perf_counter() - start
    words = text.lower()
    assert text
    assert sum(w in words for w in ("quick", "brown", "fox", "lazy", "dog")) >= 4, text
    print(f"\n[latency] transcribed {audio.size / rate:.2f}s clip in {elapsed * 1000:.0f} ms "
          f"on {real_transcriber.active_device}/{real_transcriber.active_compute_type}")  # fmt: skip
