"""Resampling and voice-activity segmentation.

Turns a stream of fixed-size PCM16 frames into discrete utterances, which is
the unit the ASR stage consumes. webrtcvad is used when installed; otherwise
an RMS-energy gate stands in, which is noticeably worse in noisy rooms but
keeps the bot runnable without a compiler toolchain.
"""

from __future__ import annotations

import collections
import logging
from dataclasses import dataclass
from typing import Iterator, Optional

import numpy as np

from .config import ASR_RATE, VADConfig

logger = logging.getLogger(__name__)

try:  # pragma: no cover - optional native dep
    import webrtcvad

    WEBRTCVAD_AVAILABLE = True
except Exception:  # pragma: no cover
    webrtcvad = None  # type: ignore[assignment]
    WEBRTCVAD_AVAILABLE = False


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Resample mono PCM16. Integer ratios use a box filter (cheap lowpass)."""
    if src_rate == dst_rate or not pcm:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if src_rate % dst_rate == 0:
        factor = src_rate // dst_rate
        usable = (len(samples) // factor) * factor
        if usable == 0:
            return b""
        samples = samples[:usable].reshape(-1, factor).mean(axis=1)
    else:
        out_len = max(1, int(round(len(samples) * dst_rate / src_rate)))
        samples = np.interp(
            np.linspace(0, len(samples) - 1, out_len),
            np.arange(len(samples), dtype=np.float32),
            samples,
        )
    return np.clip(samples, -32768, 32767).astype(np.int16).tobytes()


def downmix_to_mono(pcm: bytes, channels: int) -> bytes:
    if channels <= 1 or not pcm:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16)
    usable = (len(samples) // channels) * channels
    if usable == 0:
        return b""
    mono = samples[:usable].reshape(-1, channels).mean(axis=1)
    return np.clip(mono, -32768, 32767).astype(np.int16).tobytes()


def frame_rms(frame: bytes) -> float:
    if not frame:
        return 0.0
    samples = np.frombuffer(frame, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(np.square(samples))))


@dataclass(slots=True)
class Utterance:
    pcm: bytes
    duration_ms: int


class UtteranceSegmenter:
    """Feed 10/20/30 ms frames in; get an Utterance out at each end-of-speech."""

    def __init__(self, config: VADConfig, frame_ms: int = 20) -> None:
        if frame_ms not in (10, 20, 30):
            raise ValueError("webrtcvad only accepts 10, 20 or 30 ms frames")
        self._config = config
        self._frame_ms = frame_ms
        self._vad = None
        if WEBRTCVAD_AVAILABLE:
            self._vad = webrtcvad.Vad(max(0, min(3, config.aggressiveness)))
        else:
            logger.warning(
                "[meeting-bot] webrtcvad not installed; falling back to RMS gate "
                "(threshold=%.0f). pip install webrtcvad-wheels for better results.",
                config.energy_threshold,
            )
        preroll_frames = max(1, config.preroll_ms // frame_ms)
        self._preroll: collections.deque[bytes] = collections.deque(maxlen=preroll_frames)
        self._voiced: list[bytes] = []
        self._silence_frames = 0
        self._speech_frames = 0
        self._triggered = False

    @property
    def triggered(self) -> bool:
        """True while an utterance is being accumulated."""
        return self._triggered

    def _is_speech(self, frame: bytes) -> bool:
        if self._vad is not None:
            try:
                return self._vad.is_speech(frame, ASR_RATE)
            except Exception:
                return frame_rms(frame) >= self._config.energy_threshold
        return frame_rms(frame) >= self._config.energy_threshold

    def push(self, frame: bytes) -> Optional[Utterance]:
        speech = self._is_speech(frame)
        if not self._triggered:
            self._preroll.append(frame)
            if speech:
                self._triggered = True
                self._voiced = list(self._preroll)
                self._preroll.clear()
                self._silence_frames = 0
                # The frame that tripped the trigger is speech; count it.
                self._speech_frames = 1
            return None

        self._voiced.append(frame)
        if speech:
            self._silence_frames = 0
            self._speech_frames += 1
        else:
            self._silence_frames += 1

        duration_ms = len(self._voiced) * self._frame_ms
        hit_silence = self._silence_frames * self._frame_ms >= self._config.silence_ms
        hit_cap = duration_ms >= self._config.max_utterance_ms
        if not (hit_silence or hit_cap):
            return None
        return self._flush(duration_ms)

    def _flush(self, duration_ms: int) -> Optional[Utterance]:
        pcm = b"".join(self._voiced)
        speech_ms = self._speech_frames * self._frame_ms
        self.reset()
        # Gate on actual speech, not buffer length: the buffer also holds the
        # preroll and the trailing silence that ended the utterance, which
        # together exceed min_utterance_ms on their own and would let every
        # cough through.
        if speech_ms < self._config.min_utterance_ms:
            logger.debug(
                "[meeting-bot] dropped %d ms buffer with only %d ms of speech",
                duration_ms,
                speech_ms,
            )
            return None
        return Utterance(pcm=pcm, duration_ms=duration_ms)

    def reset(self) -> None:
        self._voiced = []
        self._silence_frames = 0
        self._speech_frames = 0
        self._triggered = False
        self._preroll.clear()

    def drain(self) -> Iterator[Utterance]:
        if self._triggered:
            leftover = self._flush(len(self._voiced) * self._frame_ms)
            if leftover is not None:
                yield leftover
