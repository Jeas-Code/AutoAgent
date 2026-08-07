"""Tests for the parts that need no audio device and no network.

Runs standalone (``python -m meeting_bot.tests.test_logic``) or under pytest.
Deliberately covers only pure logic: resampling, VAD segmentation, addressing,
reply trimming, and event payload parsing. The ASR/TTS/LLM stages are exercised
by hand against a real meeting; mocking them here would test the mocks.
"""

from __future__ import annotations

import numpy as np

from ..audio import UtteranceSegmenter, downmix_to_mono, frame_rms, resample_pcm16
from ..brain import Addressing, Brain
from ..config import ASR_RATE, BrainConfig, VADConfig
from ..vc_events import extract_meeting_id, extract_topic


def _tone(samples: int, amp: int = 6000) -> bytes:
    return (np.sin(np.arange(samples) * 0.05) * amp).astype(np.int16).tobytes()


def test_resample_ratios() -> None:
    src = _tone(4800)
    assert len(resample_pcm16(src, 48_000, ASR_RATE)) // 2 == 1600
    # 44.1k is not an integer multiple; allow the off-by-one of rounding.
    got = len(resample_pcm16(src, 44_100, ASR_RATE)) // 2
    assert abs(got - 1741) <= 1, got
    # Same rate must be a pure passthrough, not a re-encode.
    assert resample_pcm16(src, ASR_RATE, ASR_RATE) == src


def test_resample_empty_is_safe() -> None:
    assert resample_pcm16(b"", 48_000, ASR_RATE) == b""


def test_downmix_halves_stereo() -> None:
    mono = _tone(100)
    stereo = np.repeat(np.frombuffer(mono, dtype=np.int16), 2).tobytes()
    assert downmix_to_mono(stereo, 2) == mono
    # channels=1 must not touch the buffer.
    assert downmix_to_mono(mono, 1) == mono


def test_frame_rms_ordering() -> None:
    quiet = np.zeros(320, dtype=np.int16).tobytes()
    assert frame_rms(quiet) == 0.0
    assert frame_rms(_tone(320)) > frame_rms(_tone(320, amp=100))


def test_segmenter_emits_one_utterance() -> None:
    cfg = VADConfig()
    seg = UtteranceSegmenter(cfg, frame_ms=20)
    n = ASR_RATE * 20 // 1000
    loud = (np.random.randn(n) * 6000).astype(np.int16).tobytes()
    quiet = np.zeros(n, dtype=np.int16).tobytes()

    out = [u for f in [quiet] * 10 + [loud] * 50 + [quiet] * 60 if (u := seg.push(f))]
    assert len(out) == 1, f"expected 1 utterance, got {len(out)}"
    # 50 frames of speech = 1000 ms, plus preroll and the trailing hangover.
    assert 1000 <= out[0].duration_ms <= 2600, out[0].duration_ms
    assert len(out[0].pcm) == out[0].duration_ms * ASR_RATE // 1000 * 2


def test_segmenter_ignores_blips_below_minimum() -> None:
    cfg = VADConfig()
    seg = UtteranceSegmenter(cfg, frame_ms=20)
    n = ASR_RATE * 20 // 1000
    loud = (np.random.randn(n) * 6000).astype(np.int16).tobytes()
    quiet = np.zeros(n, dtype=np.int16).tobytes()
    # 2 frames = 40 ms, well under min_utterance_ms (500).
    assert [u for f in [loud] * 2 + [quiet] * 60 if (u := seg.push(f))] == []


def _brain_cfg(**kw: object) -> BrainConfig:
    cfg = BrainConfig()
    for key, value in kw.items():
        setattr(cfg, key, value)
    return cfg


def test_wake_word_strips_itself_from_query() -> None:
    a = Addressing(_brain_cfg(wake_words=("小助手", "hermes")))
    r = a.check("小助手，帮我总结一下刚才的讨论")
    assert r.addressed and r.reason.startswith("wake:")
    assert r.query == "帮我总结一下刚才的讨论", r.query


def test_wake_word_is_case_insensitive() -> None:
    a = Addressing(_brain_cfg(wake_words=("hermes",)))
    assert a.check("Hermes what is the deadline?").addressed
    assert a.check("HERMES, status?").addressed


def test_not_addressed_without_wake_word() -> None:
    a = Addressing(_brain_cfg(wake_words=("小助手",), answer_all_questions=False))
    r = a.check("这个方案可行吗？")
    assert not r.addressed and r.reason == "not-addressed"
    # The text still comes back, so the caller can log it as context.
    assert r.query == "这个方案可行吗？"


def test_answer_all_catches_questions() -> None:
    a = Addressing(_brain_cfg(wake_words=("小助手",), answer_all_questions=True))
    assert a.check("这个方案可行吗？").reason == "question"
    assert a.check("how long will that take").reason == "question"
    # A statement is still not a question.
    assert not a.check("我们下周发布").addressed


def test_empty_input_is_not_addressed() -> None:
    a = Addressing(_brain_cfg())
    for text in ("", "   ", "\t\n"):
        assert a.check(text).reason == "empty"


def test_trim_cuts_at_sentence_boundary() -> None:
    b = Brain(_brain_cfg(reply_char_limit=40))
    out = b._trim("第一句话。" * 20)
    assert len(out) <= 40
    assert out.endswith("。"), out
    # Short replies pass through untouched.
    assert b._trim("好的") == "好的"
    # limit <= 0 disables trimming.
    assert len(Brain(_brain_cfg(reply_char_limit=0))._trim("x" * 500)) == 500


def test_context_window_is_bounded() -> None:
    b = Brain(_brain_cfg(max_context_turns=3))
    for i in range(50):
        b.observe(f"line {i}")
    assert len(b._history) == 6  # 3 turns * 2 messages
    assert b._history[-1]["content"] == "line 49"
    b.observe("", speaker="x")  # blank lines are dropped
    assert b._history[-1]["content"] == "line 49"
    b.observe("hi", speaker="张三")
    assert b._history[-1]["content"] == "张三: hi"
    b.clear()
    assert len(b._history) == 0


def test_event_payload_parsing() -> None:
    # dict shape, as delivered over websocket
    payload = {"event": {"meeting": {"id": "6911188411932033028", "topic": "周会"}}}
    assert extract_meeting_id(payload) == "6911188411932033028"
    assert extract_topic(payload) == "周会"

    # object shape, as lark-oapi sometimes hands back
    class _M:
        id, topic = "abc123", "sync"

    class _E:
        meeting = _M()

    class _P:
        event = _E()

    assert extract_meeting_id(_P()) == "abc123"
    assert extract_topic(_P()) == "sync"

    # missing data must not raise
    assert extract_meeting_id({}) is None
    assert extract_topic({}) == "(untitled)"
    assert extract_meeting_id({"event": {}}) is None


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = []
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception as exc:  # noqa: BLE001 - report and continue
            failed.append(fn.__name__)
            print(f"  FAIL  {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - len(failed)}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
