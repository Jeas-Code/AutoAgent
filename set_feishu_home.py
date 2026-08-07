"""Set the only discovered Feishu DM as Hermes' persistent home channel."""

from __future__ import annotations

import json
import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
HERMES_HOME = PROJECT_ROOT / "hermes"
DIRECTORY_PATH = HERMES_HOME / "channel_directory.json"


def main() -> int:
    if not DIRECTORY_PATH.exists():
        print("No Hermes channel directory found. Start the gateway and message the bot first.")
        return 2

    directory = json.loads(DIRECTORY_PATH.read_text(encoding="utf-8"))
    feishu_entries = directory.get("platforms", {}).get("feishu", [])
    direct_messages = [
        entry
        for entry in feishu_entries
        if entry.get("type") == "dm" and not entry.get("thread_id") and entry.get("id")
    ]
    if len(direct_messages) != 1:
        print(
            "Expected exactly one Feishu DM, found "
            f"{len(direct_messages)}. Send /sethome in the desired Feishu chat instead."
        )
        return 1

    chat_id = str(direct_messages[0]["id"])
    if not chat_id.startswith("oc_"):
        print("The discovered Feishu destination is not a chat ID; configuration was not changed.")
        return 1

    os.environ["HERMES_HOME"] = str(HERMES_HOME)
    from hermes_cli.config import save_env_value

    save_env_value("FEISHU_HOME_CHANNEL", chat_id)
    save_env_value("FEISHU_HOME_CHANNEL_THREAD_ID", "")
    print("Feishu home channel configured successfully. The chat ID was not displayed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
