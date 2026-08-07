"""ASR and TTS stages.

ASR is faster-whisper, loaded once and called off the event loop. TTS is
edge-tts, whose MP3 output is decoded to 16 kHz PCM16 with PyAV (already a
faster-whisper dependency, so no extra install).
"""

from __future__ import annotations

import asyncio
import io
import logging
from typing import Optional

import numpy as np

from .config import ASR_RATE, ASRConfig, TTSConfig

logger = logging.getLogger(__name__)


class Transcriber:
    def __init__(self, config: ASRConfig) -> None:
        self._config = config
        self._model = None
        self._lock = asyncio.Lock()

    async def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        device = self._config.device
        if device == "auto":
            device = "cpu"
            try:
                import ctranslate2

                if ctranslate2.get_cuda_device_count() > 0:
                    device = "cuda"
            except Exception:
                pass
        compute_type = self._config.compute_type
        if device == "cuda" and compute_type == "int8":
            compute_type = "float16"
        logger.info(
            "[meeting-bot] loading whisper model=%s device=%s compute=%s",
            self._config.model,
            device,
            compute_type,
        )
        self._model = await asyncio.to_thread(
            WhisperModel,
            self._config.model,
            device=device,
            compute_type=compute_type,
        )

    async def transcribe(self, pcm16: bytes) -> str:
        if self._model is None:
            await self.load()
        audio = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        if audio.size == 0:
            return ""

        def _run() -> str:
            segments, _info = self._model.transcribe(  # type: ignore[union-attr]
                audio,
                language=self._config.language or None,
                beam_size=self._config.beam_size,
                vad_filter=False,
                condition_on_previous_text=False,
                initial_prompt=self._config.initial_prompt or None,
            )
            return "".join(segment.text for segment in segments).strip()

        async with self._lock:
            try:
                return await asyncio.to_thread(_run)
            except Exception:
                logger.exception("[meeting-bot] transcription failed")
                return ""


class Synthesizer:
    def __init__(self, config: TTSConfig) -> None:
        self._config = config

    async def synthesize(self, text: str) -> bytes:
        """Return 16 kHz mono PCM16, or b'' on failure."""
        if not text.strip():
            return b""
        try:
            import edge_tts
        except ImportError:
            logger.error("[meeting-bot] edge-tts not installed; cannot speak")
            return b""

        mp3 = bytearray()
        try:
            communicate = edge_tts.Communicate(
                text,
                self._config.voice,
                rate=self._config.rate,
                volume=self._config.volume,
            )
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    mp3.extend(chunk["data"])
        except Exception:
            logger.exception("[meeting-bot] edge-tts synthesis failed")
            return b""
        if not mp3:
            return b""
        return await asyncio.to_thread(_decode_mp3_to_pcm16, bytes(mp3))


def _decode_mp3_to_pcm16(data: bytes) -> bytes:
    try:
        import av
    except ImportError:
        logger.error("[meeting-bot] PyAV not installed; cannot decode TTS output")
        return b""
    try:
        with av.open(io.BytesIO(data), mode="r") as container:
            resampler = av.audio.resampler.AudioResampler(
                format="s16", layout="mono", rate=ASR_RATE
            )
            out = bytearray()
            for frame in container.decode(audio=0):
                for resampled in resampler.resample(frame):
                    out.extend(bytes(resampled.planes[0]))
            return bytes(out)
    except Exception:
        logger.exception("[meeting-bot] mp3 decode failed")
        return b""
