"""Static checks: everything compiles and config resolves. No audio, no network.

Run: python -m meeting_bot.tests.selfcheck
"""

from __future__ import annotations

import compileall
import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FEISHU = ROOT / "hermes" / "hermes-agent-main" / "gateway" / "platforms" / "feishu.py"


def main() -> int:
    failures = 0

    ok = compileall.compile_dir(str(ROOT / "meeting_bot"), quiet=2, force=True)
    print(f"compile meeting_bot: {'ok' if ok else 'FAILED'}")
    failures += 0 if ok else 1

    if FEISHU.is_file():
        try:
            py_compile.compile(str(FEISHU), doraise=True)
            print("compile feishu.py:    ok")
        except py_compile.PyCompileError as exc:
            print(f"compile feishu.py:    FAILED {exc}")
            failures += 1
    else:
        print(f"compile feishu.py:    SKIP (not found at {FEISHU})")

    from ..config import BotConfig

    cfg = BotConfig.from_env()
    print(f"transport:            {cfg.transport}")
    print(f"llm model:            {cfg.brain.model}")
    print(f"llm key resolved:     {bool(cfg.brain.api_key)}")
    print(f"asr model / prompt:   {cfg.asr.model} / {bool(cfg.asr.initial_prompt)}")
    print(f"wake words:           {', '.join(cfg.brain.wake_words)}")
    print(f"audio in / out:       {cfg.audio.input_device} / {cfg.audio.output_device}")

    if not cfg.brain.api_key:
        print("WARN: no LLM key — set MEETING_BOT_LLM_API_KEY or configure "
              "custom_providers in hermes/config.yaml")
    if not cfg.brain.wake_words:
        print("WARN: no wake words configured; bot will never be summoned "
              "unless MEETING_BOT_ANSWER_ALL=true")
        failures += 1

    print("\nselfcheck OK" if not failures else f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
