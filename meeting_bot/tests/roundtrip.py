"""End-to-end check of the speech stages, no meeting or audio device needed.

Synthesizes a known sentence with edge-tts, feeds the PCM through the VAD
segmenter and Whisper, and prints what came back. This exercises every stage
except the transport: TTS, MP3 decode, resample, VAD, ASR.

Run: python -m meeting_bot.tests.roundtrip
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..audio import UtteranceSegmenter
from ..config import ASR_RATE, BotConfig
from ..speech import Synthesizer, Transcriber

PHRASES = [
    "我们下周要发布二点零版本，测试还没做完。",
    "这个方案的风险主要在时间上。",
]

# Must survive ASR intact or the bot never wakes up. Whisper returning
# Traditional script here would silently break addressing, so it is asserted
# rather than just printed.
WAKE_PHRASE = "小助手，帮我总结一下现在的风险。"


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(name)s: %(message)s")
    cfg = BotConfig.from_env()

    synth = Synthesizer(cfg.tts)
    asr = Transcriber(cfg.asr)
    print(f"loading Whisper model {cfg.asr.model!r} (first run downloads it)...")
    t0 = time.time()
    await asr.load()
    print(f"model ready in {time.time() - t0:.1f}s\n")

    failures = 0
    for phrase in PHRASES:
        t0 = time.time()
        pcm = await synth.synthesize(phrase)
        tts_s = time.time() - t0
        if not pcm:
            print(f"FAIL  TTS produced no audio for {phrase!r}")
            failures += 1
            continue
        secs = len(pcm) / 2 / ASR_RATE

        # Push it through the real segmenter so VAD is on the tested path.
        seg = UtteranceSegmenter(cfg.vad, frame_ms=cfg.audio.frame_ms)
        step = cfg.audio.frame_samples * 2
        utterances = []
        for i in range(0, len(pcm) - step, step):
            got = seg.push(pcm[i : i + step])
            if got:
                utterances.append(got)
        utterances.extend(seg.drain())

        t0 = time.time()
        heard = await asr.transcribe(pcm)
        asr_s = time.time() - t0

        print(f"said:   {phrase}")
        print(f"heard:  {heard}")
        print(
            f"        tts={tts_s:.1f}s audio={secs:.1f}s asr={asr_s:.1f}s "
            f"segments={len(utterances)} rtf={asr_s / secs:.2f}"
        )
        if not heard.strip():
            print("        FAIL: transcription empty")
            failures += 1
        print()

    # The addressing check has to work on what the ASR actually produced, not
    # on the clean text we synthesized from.
    from ..brain import Addressing

    heard = await asr.transcribe(await synth.synthesize(WAKE_PHRASE))
    verdict = Addressing(cfg.brain).check(heard)
    print(f"said:   {WAKE_PHRASE}")
    print(f"heard:  {heard}")
    print(f"        addressed={verdict.addressed} reason={verdict.reason}")
    print(f"        query={verdict.query!r}")
    if not verdict.addressed:
        print(
            "        FAIL: wake word did not survive ASR — check "
            "MEETING_BOT_WAKE_WORDS against the transcript above"
        )
        failures += 1
    print()

    print("roundtrip OK" if not failures else f"{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
