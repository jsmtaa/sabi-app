"""Local speech-to-text with a Whisper model.

The model is downloaded once into ``models/<name>/`` and kept in memory after
``load``. Heavy imports happen inside ``load`` so importing this module stays
instant and never fails, even if the speech engine can't start on this machine.

Extension point (don't build yet): a backend interface so a future hosted
backend can sit next to the local one behind this same ``Transcriber`` API.
The local backend's state is ``self._model`` plus ``_decode``; a hosted backend
would replace exactly those two.
"""

from __future__ import annotations

import errno
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from sabi.common import SAMPLE_RATE, ModelError, ProgressCallback, TranscriptionError
from sabi.config import MODELS_DIR

log = logging.getLogger(__name__)

# Model name -> download source. English-only models.
_MODEL_REPOS: dict[str, str] = {
    "base.en": "Systran/faster-whisper-base.en",
    "small.en": "Systran/faster-whisper-small.en",
}
_MODEL_FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.*"]
_DOWNLOAD_SHARE = 0.9  # progress fraction reserved for downloading; the rest is loading

# Clips shorter than this hold no words; skip the model entirely.
_MIN_SAMPLES = SAMPLE_RATE // 10  # 0.1 s

# Non-speech tags the model sometimes emits instead of words, e.g. "[BLANK_AUDIO]",
# "[Music]", "(upbeat music)", "*sighs*". Square-bracket tags are dropped anywhere;
# round/star tags only when they make up a whole segment (so real dictated
# parentheses survive).
_BRACKET_TAG = re.compile(r"\[[^\]]*\]")
_WHOLE_SEGMENT_TAG = re.compile(r"^\s*(\([^)]*\)|\*[^*]*\*|♪[^♪]*♪|♪+)\s*$")
_SPACES = re.compile(r"\s+")


class Transcriber:
    """Owns the speech model. Load once, then transcribe many clips.

    Threading: the App calls ``load`` and ``transcribe`` from one background
    worker thread (never the hotkey or tray thread), one call at a time.
    """

    def __init__(
        self,
        model: str = "base.en",
        device: str = "auto",
        models_dir: Path = MODELS_DIR,
    ) -> None:
        """Store options only; no loading here (keeps startup instant).

        ``model``: "base.en" or "small.en". ``device``: "auto" | "cpu" | "cuda"
        ("auto" = GPU if available, else CPU with int8). Models download into
        ``models_dir`` (gitignored).
        """
        self.model_name = model
        self.device = device
        self.models_dir = Path(models_dir)
        self._model: Any = None  # the loaded WhisperModel
        self._lock = threading.Lock()
        # Filled in by load(), for logs and the Lead's diagnostics.
        self.active_device: str | None = None
        self.active_compute_type: str | None = None

    # ------------------------------------------------------------------ load

    def load(self, on_progress: ProgressCallback | None = None) -> None:
        """Download (first run only) and load the model. Blocking; idempotent.

        Calls ``on_progress(fraction)`` with 0.0-1.0 while downloading/loading,
        or ``on_progress(None)`` if progress can't be measured, and finally
        ``on_progress(1.0)`` when ready. Raises ``ModelError`` on failure.
        Logs load time at debug level.
        """
        report = _safe_progress(on_progress)
        with self._lock:
            if self._model is not None:
                report(1.0)
                return

            repo = _MODEL_REPOS.get(self.model_name)
            if repo is None:
                raise ModelError(f'Unknown speech model "{self.model_name}".')
            if self.device not in ("auto", "cpu", "cuda"):
                raise ModelError(f'Unknown speech device "{self.device}".')

            start = time.perf_counter()
            try:
                import ctranslate2  # noqa: F401  (native engine; fails here if runtime DLLs are missing)
                from faster_whisper import WhisperModel
            except (ImportError, OSError) as exc:
                raise ModelError(
                    "The speech engine couldn't start. Installing the latest "
                    "Microsoft Visual C++ Redistributable (x64) may fix this."
                ) from exc

            model_dir = self.models_dir / self.model_name
            if _is_complete(model_dir):
                report(None)  # loading only: no measurable progress
            else:
                self._download(repo, model_dir, report)
                report(_DOWNLOAD_SHARE)
            downloaded = time.perf_counter()

            self._model = self._load_model(WhisperModel, model_dir)
            loaded = time.perf_counter()
            log.debug(
                "Speech model %s ready on %s/%s: download %.2fs, load+warm-up %.2fs, total %.2fs",
                self.model_name,
                self.active_device,
                self.active_compute_type,
                downloaded - start,
                loaded - downloaded,
                loaded - start,
            )
        report(1.0)

    def _download(self, repo: str, model_dir: Path, report: ProgressCallback) -> None:
        """Fetch the model files into ``model_dir``, reporting byte progress."""
        log.info("Downloading speech model %s to %s", self.model_name, model_dir)
        report(0.0)
        # The download library warns about anonymous (no-account) downloads and
        # rate limits; that's expected here and only noise in SABI's log.
        logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
        try:
            from huggingface_hub import snapshot_download

            model_dir.mkdir(parents=True, exist_ok=True)
            snapshot_download(
                repo,
                local_dir=model_dir,
                allow_patterns=_MODEL_FILES,
                tqdm_class=_progress_bar_class(report, scale=_DOWNLOAD_SHARE),
            )
        except Exception as exc:  # network, disk, server: all mean "no model"
            if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
                raise ModelError("Not enough disk space to download the speech model.") from exc
            raise ModelError(
                "Couldn't download the speech model. Check your internet connection and try again."
            ) from exc
        if not _is_complete(model_dir):
            raise ModelError("The speech model download was incomplete. Please try again.")

    def _load_model(self, whisper_model_cls: Any, model_dir: Path) -> Any:
        """Create the model on the chosen device and run one warm-up pass.

        The warm-up makes the first real dictation fast, and it catches GPU
        setups that only fail at first use (missing GPU libraries). With
        device "auto" such failures fall back to CPU.
        """
        candidates: list[tuple[str, str]] = []
        if self.device in ("auto", "cuda") and _cuda_available():
            candidates.append(("cuda", _cuda_compute_type()))
        elif self.device == "cuda":
            raise ModelError("No compatible graphics card found. Set the device to Auto or CPU.")
        if self.device in ("auto", "cpu"):
            candidates.append(("cpu", "int8"))

        last_exc: Exception | None = None
        for device, compute_type in candidates:
            try:
                model = whisper_model_cls(
                    str(model_dir),
                    device=device,
                    compute_type=compute_type,
                    cpu_threads=_cpu_threads() if device == "cpu" else 0,
                    local_files_only=True,
                )
                t0 = time.perf_counter()
                _decode(model, np.zeros(SAMPLE_RATE, dtype=np.float32), None, vad=False)
                log.debug("Warm-up on %s/%s took %.2fs", device, compute_type, time.perf_counter() - t0)
            except Exception as exc:
                last_exc = exc
                log.warning("Speech model failed on %s/%s: %r", device, compute_type, exc)
                continue
            self.active_device, self.active_compute_type = device, compute_type
            return model

        if self.device == "cuda":
            msg = "Couldn't run the speech model on the graphics card. Set the device to Auto or CPU."
        else:
            msg = (
                "Couldn't load the speech model. Delete the "
                f'"{self.model_name}" folder in the models folder and restart SABI.'
            )
        raise ModelError(msg) from last_exc

    @property
    def is_loaded(self) -> bool:
        """True once ``load`` has succeeded."""
        return self._model is not None

    # ------------------------------------------------------------ transcribe

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int,
        prompt: str | None = None,
    ) -> str:
        """Transcribe mono float32 audio to English text.

        Loads the model first if ``load`` wasn't called. ``prompt`` is passed
        through as the initial prompt (future personal dictionary); the App
        passes ``None`` for now. Returns trimmed text, or ``""`` for silence or
        empty audio, never placeholder tokens. Raises ``TranscriptionError``
        (or ``ModelError`` if a lazy load fails). Logs timing at debug level.
        """
        if self._model is None:
            self.load()

        try:
            samples = _prepare_audio(audio, sample_rate)
        except Exception as exc:
            raise TranscriptionError("Couldn't read the recorded audio.") from exc
        duration = samples.size / SAMPLE_RATE
        if samples.size < _MIN_SAMPLES:
            log.debug("Skipped transcription of %.2fs clip (too short)", duration)
            return ""

        start = time.perf_counter()
        try:
            texts = _decode(self._model, samples, prompt or None, vad=True)
        except Exception as exc:
            raise TranscriptionError("Couldn't transcribe that. Please try again.") from exc
        text = _clean(texts)
        log.debug(
            "Transcribed %.2fs of audio in %.3fs (%d chars)",
            duration,
            time.perf_counter() - start,
            len(text),
        )
        return text


# ---------------------------------------------------------------- helpers


def _decode(model: Any, samples: np.ndarray, prompt: str | None, vad: bool) -> list[str]:
    """Run the model, tuned for short dictation clips and low latency."""
    segments, _info = model.transcribe(
        samples,
        language="en",
        task="transcribe",
        beam_size=1,  # greedy: fastest, accurate enough for dictation
        best_of=1,
        temperature=0.0,  # no temperature fallback retries (keeps latency predictable)
        condition_on_previous_text=False,  # avoids repetition loops
        without_timestamps=True,
        initial_prompt=prompt,
        vad_filter=vad,
        vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 200},
    )
    return [segment.text for segment in segments]  # segments is lazy; this runs the decoding


def _clean(texts: list[str]) -> str:
    """Join segments, drop non-speech tags, normalise whitespace."""
    kept = []
    for text in texts:
        text = _BRACKET_TAG.sub(" ", text)
        if _WHOLE_SEGMENT_TAG.match(text):
            continue
        kept.append(text)
    return _SPACES.sub(" ", " ".join(kept)).strip()


def _prepare_audio(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Return 1-D float32 audio at 16 kHz, whatever reasonable shape we got."""
    samples = np.asarray(audio, dtype=np.float32)
    if samples.ndim == 2:  # (frames, channels) from a recorder; mix down
        samples = samples.mean(axis=1 if samples.shape[0] >= samples.shape[1] else 0)
    samples = np.nan_to_num(samples.reshape(-1), nan=0.0, posinf=0.0, neginf=0.0)
    if sample_rate != SAMPLE_RATE and samples.size:
        if sample_rate <= 0:
            raise ValueError(f"bad sample rate {sample_rate}")
        n_out = int(round(samples.size * SAMPLE_RATE / sample_rate))
        positions = np.linspace(0, samples.size - 1, num=n_out, dtype=np.float64)
        samples = np.interp(positions, np.arange(samples.size), samples).astype(np.float32)
    return np.ascontiguousarray(samples, dtype=np.float32)


def _is_complete(model_dir: Path) -> bool:
    """True if every model file is present (downloads only appear when finished)."""
    return all(any(model_dir.glob(pattern)) for pattern in _MODEL_FILES)


def _cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _cuda_compute_type() -> str:
    import ctranslate2

    supported = ctranslate2.get_supported_compute_types("cuda")
    for compute_type in ("float16", "int8_float16", "float32"):
        if compute_type in supported:
            return compute_type
    return "default"


def _cpu_threads() -> int:
    """Physical-ish core count, capped: more threads stop helping past ~8."""
    return max(1, min(8, (os.cpu_count() or 4) // 2 or 1))


def _safe_progress(on_progress: ProgressCallback | None) -> ProgressCallback:
    """Wrap the UI callback so a failure there never breaks loading."""

    def report(fraction: float | None) -> None:
        if on_progress is None:
            return
        try:
            on_progress(fraction)
        except Exception:
            log.exception("Progress callback failed")

    return report


def _progress_bar_class(report: ProgressCallback, scale: float) -> type:
    """A silent progress-bar class that forwards download byte progress to ``report``.

    The downloader creates several bars (file count, bytes received, bytes
    written). We only look at byte bars and report the slowest one, never
    going backwards, scaled into ``0..scale``.
    """
    from tqdm.auto import tqdm

    state = {"last": 0.0}
    byte_bars: list[Any] = []
    lock = threading.Lock()

    class _Devnull:
        def write(self, _s: str) -> None:
            pass

        def flush(self) -> None:
            pass

    class ProgressBar(tqdm):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs.pop("name", None)
            kwargs["disable"] = False
            kwargs["file"] = _Devnull()
            kwargs["mininterval"] = 0.25  # report at most ~4x per second...
            kwargs["miniters"] = 1  # ...but don't let the bar skip updates
            super().__init__(*args, **kwargs)
            if self.unit == "B":
                with lock:
                    byte_bars.append(self)

        def display(self, *args: Any, **kwargs: Any) -> bool:
            with lock:
                fractions = [bar.n / bar.total for bar in byte_bars if bar.total]
                if not fractions:
                    return True
                fraction = min(1.0, max(0.0, min(fractions))) * scale
                if fraction <= state["last"]:
                    return True
                state["last"] = fraction
            report(fraction)
            return True

    return ProgressBar
