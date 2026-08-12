"""Offline tests for meeting_summary (no network, no model).

Run:  python -m meeting_bot.tests.test_summary
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from meeting_bot.meeting_summary import (  # noqa: E402
    MeetingSummary,
    MeetingSummaryError,
    _MINUTE_TOKEN_RE,
    fetch_minute_token,  # noqa: F401 (import-check only)
)


def test_minute_token_regex() -> None:
    cases = {
        "https://meetings.feishu.cn/minutes/obcn37dxcftoc3656rgyejm7": "obcn37dxcftoc3656rgyejm7",
        "https://sample.feishu.cn/minutes/obcnq3b9jl72l83w4f149w9c?x=1": "obcnq3b9jl72l83w4f149w9c",
        "https://meetings.feishu.cn/minutes/obcnabc1234567890123456": "obcnabc1234567890123456",
    }
    for url, expected in cases.items():
        got = _MINUTE_TOKEN_RE.search(url)
        assert got is not None, f"no match for {url}"
        assert got.group(1) == expected, f"{url}: {got.group(1)} != {expected}"
    bad = "https://meetings.feishu.cn/minutes/short"
    assert _MINUTE_TOKEN_RE.search(bad) is None, f"should not match {bad}"
    print("PASS test_minute_token_regex")


def test_from_json_plain() -> None:
    raw = (
        '{"summary": "讨论了Q3计划", '
        '"decisions": ["Q3目标定为增长30%"], '
        '"action_items": [{"task": "出方案", "owner": "Leo", "due": "周五"}]}'
    )
    result = MeetingSummary.from_json(raw)
    assert result.summary == "讨论了Q3计划"
    assert result.decisions == ["Q3目标定为增长30%"]
    assert result.action_items[0]["owner"] == "Leo"
    print("PASS test_from_json_plain")


def test_from_json_markdown_fenced() -> None:
    raw = (
        '```json\n'
        '{"summary": "s", "decisions": ["d1"], '
        '"action_items": [{"task": "t1", "owner": "张三"}]}\n'
        '```'
    )
    result = MeetingSummary.from_json(raw)
    assert result.summary == "s"
    assert result.action_items[0]["owner"] == "张三"
    print("PASS test_from_json_markdown_fenced")


def test_from_json_noisy() -> None:
    raw = '好的，以下是总结：{"summary":"abc","decisions":[],"action_items":[]} 完毕'
    result = MeetingSummary.from_json(raw)
    assert result.summary == "abc"
    print("PASS test_from_json_noisy")


def test_from_json_missing_owner_defaults() -> None:
    raw = '{"summary":"s","decisions":[],"action_items":[{"task":"t"}]}'
    result = MeetingSummary.from_json(raw)
    assert result.action_items[0]["owner"] == "待定"
    assert result.action_items[0]["due"] == "待定"
    print("PASS test_from_json_missing_owner_defaults")


def test_to_markdown() -> None:
    result = MeetingSummary(
        summary="会议主题总结",
        decisions=["决策A"],
        action_items=[{"task": "任务1", "owner": "Leo", "due": "周五"}],
    )
    md = result.to_markdown(topic="项目周会")
    assert "会议纪要：项目周会" in md
    assert "## 决策" in md
    assert "## 任务清单" in md
    assert "- [ ] 任务1（负责人：Leo，截止：周五）" in md
    print("PASS test_to_markdown")


def test_from_json_bad_raises() -> None:
    try:
        MeetingSummary.from_json("这不是JSON")
        raise AssertionError("expected MeetingSummaryError")
    except MeetingSummaryError:
        pass
    print("PASS test_from_json_bad_raises")


def test_module_importable_no_deps() -> None:
    # meeting_summary must import without httpx/sounddevice etc.
    import importlib

    mod = importlib.import_module("meeting_bot.meeting_summary")
    assert hasattr(mod, "summarize_meeting")
    print("PASS test_module_importable_no_deps")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    print(f"\nALL PASS ({len(tests)} tests)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
