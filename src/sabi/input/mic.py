"""Microphone capture: mono float32 16 kHz, in memory only.

The stream is opened by ``open()`` and closed by ``close()``; nothing is kept
open between recordings. Audio is never written to disk.
"""

from __future__ import annotations

import logging
import threading
import time

import numpy as np
import sounddevice as sd

from sabi.common import SAMPLE_RATE, MicrophoneError

log = logging.getLogger(__name__)


class Mic:
    """One recording at a time. ``open`` -> ``close`` returns the audio."""

    def __init__(self, device: int | str | None = None, max_seconds: float = 300.0) -> None:
        self.device = device
        self.max_seconds = max_seconds
        self._lock = threading.Lock()
        self._stream: sd.InputStream | None = None
        self._chunks: list[np.ndarray] = []
        self._frames = 0
        self._max_frames = 0
        self._rate = SAMPLE_RATE
        self._closing = False
        self._died = False
        self._last_data = 0.0  # monotonic time of the last callback

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        """Open the mic and start capturing. Raises ``MicrophoneError``."""
        if self._stream is not None:
            return
        self._chunks = []
        self._frames = 0
        self._closing = False
        self._died = False
        last_exc: Exception | None = None
        for rate, channels in self._formats():
            try:
                stream = sd.InputStream(
                    samplerate=rate,
                    channels=channels,
                    dtype="float32",
                    device=self.device,
                    callback=self._callback,
                    finished_callback=self._finished,
                )
            except Exception as exc:  # PortAudioError, ValueError (bad device), ...
                last_exc = exc
                log.debug("Mic format %s Hz x%d rejected: %s", rate, channels, exc)
                continue
            self._rate = rate
            self._max_frames = int(self.max_seconds * rate) + rate  # 1 s slack over the cap
            self._last_data = time.monotonic()
            try:
                stream.start()
            except Exception as exc:
                stream.close(ignore_errors=True)
                raise MicrophoneError("Couldn't start the microphone") from exc
            self._stream = stream
            log.debug("Mic open: %s Hz x%d", rate, channels)
            return
        raise MicrophoneError(_no_mic_message()) from last_exc

    def close(self) -> np.ndarray:
        """Stop capturing and return the audio (1-D float32, 16 kHz). Never raises."""
        stream, self._stream = self._stream, None
        if stream is not None:
            self._closing = True
            try:
                stream.stop(ignore_errors=True)
                stream.close(ignore_errors=True)
            except Exception:  # pragma: no cover - device already gone
                log.debug("Error closing mic stream", exc_info=True)
        with self._lock:
            chunks, self._chunks = self._chunks, []
            self._frames = 0
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(chunks)
        if audio.ndim == 2:
            audio = audio.mean(axis=1)
        audio = audio.astype(np.float32, copy=False)
        if self._rate != SAMPLE_RATE:
            audio = resample(audio, self._rate, SAMPLE_RATE)
        return audio

    def failed(self, stall_s: float = 2.0) -> bool:
        """True if the open stream died or stopped delivering audio for ``stall_s``."""
        if self._stream is None:
            return False
        if self._died or not self._stream.active:
            return True
        return time.monotonic() - self._last_data > stall_s

    # -- internals ---------------------------------------------------------

    def _formats(self) -> list[tuple[int, int]]:
        """Formats to try: 16 kHz mono first, then the device's native rate."""
        formats = [(SAMPLE_RATE, 1)]
        try:
            info = sd.query_devices(self.device, kind="input")
            native = int(info["default_samplerate"])
            max_ch = int(info["max_input_channels"])
        except Exception:
            return formats  # open() will fail with a clear error
        if native != SAMPLE_RATE:
            formats.append((native, 1))
        if max_ch >= 2:
            formats.append((native, 2))
        return formats

    def _callback(self, indata, frames, time_info, status) -> None:  # audio thread
        self._last_data = time.monotonic()
        if status:
            log.debug("Mic status: %s", status)
        with self._lock:
            if self._frames >= self._max_frames:
                return  # safety: never grow without bound
            self._chunks.append(indata[:, 0].copy() if indata.shape[1] == 1 else indata.copy())
            self._frames += frames

    def _finished(self) -> None:  # audio thread
        if not self._closing:
            self._died = True


def _no_mic_message() -> str:
    try:
        devices = sd.query_devices()
        has_input = any(d["max_input_channels"] > 0 for d in devices)
    except Exception:
        has_input = False
    return "Couldn't open the microphone" if has_input else "No microphone found"


def resample(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Resample 1-D float32 audio. Low-pass filters before downsampling."""
    if src_rate == dst_rate or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    if dst_rate < src_rate:
        # Windowed-sinc low-pass at ~90% of the new Nyquist to avoid aliasing.
        cutoff = 0.9 * (dst_rate / 2) / src_rate  # cycles per sample
        n = np.arange(-32, 33)
        taps = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(n.size)
        taps /= taps.sum()
        audio = np.convolve(audio, taps, mode="same")
    duration = audio.size / src_rate
    n_out = int(round(duration * dst_rate))
    x_old = np.arange(audio.size) / src_rate
    x_new = np.arange(n_out) / dst_rate
    return np.interp(x_new, x_old, audio).astype(np.float32)
