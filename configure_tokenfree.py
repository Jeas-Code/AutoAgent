"""Securely validate and activate TokenFree in Hermes."""

from __future__ import annotations

import getpass
import json
import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import yaml
from openai import OpenAI


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_ROOT / "hermes" / "config.yaml"
BASE_URL = "https://api.tokenfree.shop/v1"
MODEL = "gpt-5.6-luna"


def safe_error(exc: Exception, api_key: str) -> str:
    response = getattr(exc, "response", None)
    body = None
    if response is not None:
        try:
            body = response.json()
        except Exception:
            body = None
    return json.dumps(
        {
            "type": type(exc).__name__,
            "status": getattr(exc, "status_code", None),
            "body": body,
            "message": str(exc).replace(api_key, "[REDACTED]"),
        },
        ensure_ascii=False,
    )


def atomic_write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as handle:
        yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)
        temp_path = Path(handle.name)
    os.replace(temp_path, path)


def main() -> int:
    api_key = getpass.getpass("Enter the new TokenFree API Key (input hidden): ").strip()
    if not api_key:
        print("No key entered; configuration was not changed.")
        return 2

    client = OpenAI(api_key=api_key, base_url=BASE_URL, timeout=30.0)
    try:
        model_ids = sorted(item.id for item in client.models.list().data)
        print(f"Authentication succeeded. {len(model_ids)} models are visible.")
        if MODEL not in model_ids:
            print(f"Note: {MODEL} is not present in the model list; testing it directly.")
            print("Visible models: " + ", ".join(model_ids))
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": "Reply with OK only."}],
            max_tokens=16,
        )
        content = response.choices[0].message.content or ""
        if not content.strip():
            raise RuntimeError("The model returned an empty response")
        print(f"Model test succeeded: {content.strip()}")
    except Exception as exc:
        print("Validation failed: " + safe_error(exc, api_key))
        print("Hermes configuration was not changed.")
        return 1

    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    backup_path = CONFIG_PATH.with_name(
        "config.yaml.bak.before-tokenfree-" + datetime.now().strftime("%Y%m%d_%H%M%S")
    )
    shutil.copy2(CONFIG_PATH, backup_path)

    model_config = config.setdefault("model", {})
    model_config.update(
        {
            "default": MODEL,
            "provider": "custom",
            "base_url": BASE_URL,
            "api_key": api_key,
        }
    )
    model_config.pop("ollama_num_ctx", None)
    model_config.pop("context_length", None)

    providers = config.setdefault("custom_providers", [])
    saved = next((item for item in providers if item.get("name") == "JeasAPI"), None)
    if saved is None:
        saved = {"name": "JeasAPI"}
        providers.append(saved)
    saved.update({"base_url": BASE_URL, "api_key": api_key, "model": MODEL})

    atomic_write_yaml(CONFIG_PATH, config)
    print("TokenFree configuration saved successfully. You may close this window.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
