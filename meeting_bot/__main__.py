"""Run the meeting bot standalone: ``python -m meeting_bot``.

Subcommands:

* ``devices`` — list audio devices, so you can confirm the cable names
* ``run``     — start the audio loop and stay in the meeting until Ctrl+C
* ``say``     — speak one line into the meeting (smoke-tests the output path)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import sys

from .config import BotConfig
from .pipeline import MeetingBot


def _list_devices() -> int:
    try:
        import sounddevice as sd
    except Exception as exc:
        print(f"sounddevice unavailable: {exc}", file=sys.stderr)
        return 1
    for index, device in enumerate(sd.query_devices()):
        kind = []
        if device.get("max_input_channels"):
            kind.append("in")
        if device.get("max_output_channels"):
            kind.append("out")
        print(
            f"[{index:>3}] {device['name']}  "
            f"({'/'.join(kind) or '-'}, {int(device.get('default_samplerate', 0))} Hz)"
        )
    return 0


async def _run(config: BotConfig) -> None:
    bot = MeetingBot(config)
    await bot.start()
    print("listening — Ctrl+C to leave", file=sys.stderr)
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        pass
    finally:
        await bot.stop()


async def _say(config: BotConfig, text: str) -> None:
    # Skip the join greeting; we are only testing the output path.
    config.announce_on_join = False
    bot = MeetingBot(config)
    await bot.start()
    try:
        await bot.say(text)
    finally:
        await bot.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="meeting_bot")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("devices", help="list audio devices")
    sub.add_parser("run", help="join and listen until interrupted")
    say = sub.add_parser("say", help="speak one line into the meeting")
    say.add_argument("text")

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )

    if args.command == "devices":
        return _list_devices()

    config = BotConfig.from_env()
    coro = _say(config, args.text) if args.command == "say" else _run(config)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(coro)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
