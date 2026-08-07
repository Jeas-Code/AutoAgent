"""The meeting loop: listen, transcribe, decide, answer, speak.

Two coroutines run concurrently:

* the *reader* pulls 16 kHz frames off the transport and pushes them into the
  VAD segmenter, emitting complete utterances onto a queue;
* the *worker* drains that queue, transcribes, and answers when addressed.

Splitting them matters — ASR and the LLM take seconds, and the reader must keep
consuming frames throughout or the capture queue overflows and audio is lost.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from .audio import Utterance, UtteranceSegmenter
from .brain import Brain
from .config import BotConfig
from .speech import Synthesizer, Transcriber
from .transport import build_transport

logger = logging.getLogger(__name__)

# If utterances arrive faster than we can answer, keep the newest few and drop
# the rest: a stale answer to a question from a minute ago is worse than none.
_QUEUE_MAX = 8


class MeetingBot:
    """Owns the audio loop for one meeting."""

    def __init__(self, config: BotConfig) -> None:
        self._config = config
        self._transport = build_transport(config.transport, config.audio)
        self._segmenter = UtteranceSegmenter(config.vad, frame_ms=config.audio.frame_ms)
        self._transcriber = Transcriber(config.asr)
        self._synthesizer = Synthesizer(config.tts)
        self._brain = Brain(config.brain)
        self._queue: asyncio.Queue[Utterance] = asyncio.Queue(maxsize=_QUEUE_MAX)
        self._tasks: list[asyncio.Task[None]] = []
        self._transcript: Path | None = None
        self._stopping = asyncio.Event()

    @property
    def brain(self) -> Brain:
        return self._brain

    async def start(self) -> None:
        self._open_transcript()
        await self._transcriber.load()
        await self._brain.start()
        await self._transport.start()
        self._stopping.clear()
        self._tasks = [
            asyncio.create_task(self._read_loop(), name="meeting-bot-reader"),
            asyncio.create_task(self._work_loop(), name="meeting-bot-worker"),
        ]
        logger.info(
            "[meeting-bot] listening via %s transport (wake words: %s)",
            self._config.transport,
            ", ".join(self._config.brain.wake_words) or "<none>",
        )
        if self._config.announce_on_join:
            await self.say(
                "大家好，我是会议助手，需要我的时候叫我一声就行。"
            )

    async def stop(self) -> None:
        self._stopping.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()
        await self._transport.stop()
        await self._brain.stop()

    async def run_forever(self) -> None:
        await self.start()
        try:
            await self._stopping.wait()
        finally:
            await self.stop()

    async def say(self, text: str) -> None:
        """Speak arbitrary text into the meeting."""
        if not text.strip():
            return
        pcm = await self._synthesizer.synthesize(text)
        if not pcm:
            logger.warning("[meeting-bot] TTS produced no audio for %r", text[:40])
            return
        await self._transport.play(pcm)
        self._log_line("bot", text)

    async def _read_loop(self) -> None:
        try:
            async for frame in self._transport.frames():
                utterance = self._segmenter.push(frame)
                if utterance is None:
                    continue
                self._offer(utterance)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("[meeting-bot] reader stopped")
            self._stopping.set()

    def _offer(self, utterance: Utterance) -> None:
        try:
            self._queue.put_nowait(utterance)
        except asyncio.QueueFull:
            with contextlib.suppress(asyncio.QueueEmpty):
                dropped = self._queue.get_nowait()
                logger.warning(
                    "[meeting-bot] backlog full, dropped %d ms of audio",
                    dropped.duration_ms,
                )
            with contextlib.suppress(asyncio.QueueFull):
                self._queue.put_nowait(utterance)

    async def _work_loop(self) -> None:
        while True:
            utterance = await self._queue.get()
            try:
                await self._handle(utterance)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("[meeting-bot] failed to handle utterance")
            finally:
                self._queue.task_done()

    async def _handle(self, utterance: Utterance) -> None:
        started = time.monotonic()
        text = await self._transcriber.transcribe(utterance.pcm)
        if not text:
            return
        asr_ms = int((time.monotonic() - started) * 1000)
        logger.info("[meeting-bot] heard (%d ms audio, %d ms ASR): %s",
                    utterance.duration_ms, asr_ms, text)
        self._log_line("meeting", text)

        address = self._brain.addressing.check(text)
        if not address.addressed:
            # Still remember it — context for whenever we are asked something.
            self._brain.observe(text)
            return

        logger.info("[meeting-bot] addressed (%s): %s", address.reason, address.query)
        reply = await self._brain.respond(address.query)
        if not reply:
            return
        logger.info("[meeting-bot] answering: %s", reply)
        await self.say(reply)

    def _open_transcript(self) -> None:
        directory = self._config.transcript_dir.strip()
        if not directory:
            self._transcript = None
            return
        try:
            path = Path(directory)
            path.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            self._transcript = path / f"meeting-{stamp}.log"
        except OSError:
            logger.warning("[meeting-bot] cannot write transcripts to %r", directory)
            self._transcript = None

    def _log_line(self, source: str, text: str) -> None:
        if self._transcript is None:
            return
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            with self._transcript.open("a", encoding="utf-8") as handle:
                handle.write(f"{stamp}\t{source}\t{text}\n")
        except OSError:
            logger.debug("[meeting-bot] transcript write failed", exc_info=True)
