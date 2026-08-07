"""Audio transports.

A transport is the only part of the bot that knows how audio physically enters
and leaves the meeting. Everything downstream sees 16 kHz mono PCM16 frames.

Implementations:
  LoopbackTransport — virtual sound cards (VB-Cable on Windows, PulseAudio
      null-sinks on Linux) paired with a real Feishu client that has joined
      the meeting. Works today, no platform approval.
  SipTransport      — placeholder. Fill in once the tenant has the Room
      Connector add-on; see meeting_bot/README.md for the RTP wiring.
"""

from __future__ import annotations

import asyncio
import logging
import queue
from typing import AsyncIterator, Optional, Protocol

from .audio import downmix_to_mono, resample_pcm16
from .config import ASR_RATE, AudioConfig

logger = logging.getLogger(__name__)


class AudioTransport(Protocol):
    """16 kHz mono PCM16 in both directions."""

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    def frames(self) -> AsyncIterator[bytes]:
        """Yield fixed-size frames of meeting audio."""
        ...

    async def play(self, pcm16: bytes) -> None:
        """Push speech into the meeting. Returns once the audio is queued out."""
        ...


def _resolve_device(name: str, *, want_input: bool) -> Optional[int]:
    """Find a sounddevice index by case-insensitive substring match."""
    import sounddevice as sd

    if not name:
        return None
    needle = name.lower()
    matches = []
    for index, device in enumerate(sd.query_devices()):
        channels = device["max_input_channels"] if want_input else device["max_output_channels"]
        if channels < 1:
            continue
        if needle in str(device["name"]).lower():
            matches.append((index, device["name"], channels))
    if not matches:
        available = ", ".join(
            str(d["name"])
            for d in sd.query_devices()
            if (d["max_input_channels"] if want_input else d["max_output_channels"]) > 0
        )
        raise RuntimeError(
            f"No {'input' if want_input else 'output'} device matching {name!r}. Available: {available}"
        )
    if len(matches) > 1:
        logger.warning(
            "[meeting-bot] %r matched %d devices; using %r",
            name,
            len(matches),
            matches[0][1],
        )
    return matches[0][0]


class LoopbackTransport:
    """Capture the meeting from one virtual cable, speak into another."""

    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self._stream = None
        self._out_stream = None
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=200)
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._capture_rate = config.capture_rate
        self._capture_channels = 1
        self._playback_rate = config.playback_rate
        self._playback_channels = 1
        self._residue = b""
        self._running = False
        self._speaking = asyncio.Event()
        self._speaking.set()  # set == not speaking

    @property
    def is_speaking(self) -> bool:
        return not self._speaking.is_set()

    async def start(self) -> None:
        import sounddevice as sd

        self._loop = asyncio.get_running_loop()
        in_index = _resolve_device(self._config.input_device, want_input=True)
        out_index = _resolve_device(self._config.output_device, want_input=False)

        in_info = sd.query_devices(in_index)
        out_info = sd.query_devices(out_index)
        self._capture_rate = self._config.capture_rate or int(in_info["default_samplerate"])
        self._playback_rate = self._config.playback_rate or int(out_info["default_samplerate"])
        self._capture_channels = 1 if in_info["max_input_channels"] >= 1 else 0
        self._playback_channels = 1

        blocksize = int(self._capture_rate * self._config.frame_ms / 1000)

        def on_audio(indata, frames, time_info, status) -> None:  # noqa: ANN001
            if status:
                logger.debug("[meeting-bot] capture status: %s", status)
            try:
                self._queue.put_nowait(bytes(indata))
            except queue.Full:
                logger.warning("[meeting-bot] capture queue full; dropping frame")

        self._stream = sd.RawInputStream(
            samplerate=self._capture_rate,
            blocksize=blocksize,
            device=in_index,
            channels=self._capture_channels,
            dtype="int16",
            callback=on_audio,
        )
        self._out_stream = sd.RawOutputStream(
            samplerate=self._playback_rate,
            device=out_index,
            channels=self._playback_channels,
            dtype="int16",
        )
        self._stream.start()
        self._out_stream.start()
        self._running = True
        logger.info(
            "[meeting-bot] loopback up: in=%r @%dHz  out=%r @%dHz",
            in_info["name"],
            self._capture_rate,
            out_info["name"],
            self._playback_rate,
        )

    async def stop(self) -> None:
        self._running = False
        for stream in (self._stream, self._out_stream):
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:  # pragma: no cover
                    logger.debug("[meeting-bot] stream close failed", exc_info=True)
        self._stream = None
        self._out_stream = None

    async def frames(self) -> AsyncIterator[bytes]:
        """Yield 16 kHz mono frames of exactly frame_samples * 2 bytes."""
        target = self._config.frame_samples * 2
        while self._running:
            try:
                raw = await asyncio.to_thread(self._queue.get, True, 0.5)
            except queue.Empty:
                continue
            mono = downmix_to_mono(raw, self._capture_channels)
            chunk = resample_pcm16(mono, self._capture_rate, ASR_RATE)
            self._residue += chunk
            while len(self._residue) >= target:
                frame, self._residue = self._residue[:target], self._residue[target:]
                # Drop frames captured while we are talking, so the bot does not
                # transcribe and answer itself through the cable.
                if self.is_speaking:
                    continue
                yield frame

    async def play(self, pcm16: bytes) -> None:
        if not pcm16 or self._out_stream is None:
            return
        out = resample_pcm16(pcm16, ASR_RATE, self._playback_rate)
        self._speaking.clear()
        self._residue = b""
        try:
            await asyncio.to_thread(self._out_stream.write, out)
            # Let the cable drain before we start listening again.
            await asyncio.sleep(0.25)
        finally:
            with self._queue.mutex:
                self._queue.queue.clear()
            self._speaking.set()


class SipTransport:
    """Dial into the meeting as a SIP endpoint. Requires Room Connector.

    The wiring is standard SIP/RTP, so any of pjsua2, baresip or aiortc can
    drive it. Left unimplemented because it cannot be tested without the
    tenant-side add-on; README.md documents the dial string format.
    """

    def __init__(self, config: AudioConfig) -> None:
        self._config = config

    async def start(self) -> None:
        raise NotImplementedError(
            "SIP transport needs the Feishu Room Connector add-on and a SIP stack. "
            "See meeting_bot/README.md > SIP transport."
        )

    async def stop(self) -> None:
        return None

    async def frames(self) -> AsyncIterator[bytes]:  # pragma: no cover
        raise NotImplementedError
        yield b""

    async def play(self, pcm16: bytes) -> None:  # pragma: no cover
        raise NotImplementedError


def build_transport(name: str, config: AudioConfig) -> AudioTransport:
    kind = (name or "loopback").lower()
    if kind == "loopback":
        return LoopbackTransport(config)
    if kind == "sip":
        return SipTransport(config)
    raise ValueError(f"Unknown transport {name!r}; expected 'loopback' or 'sip'")
