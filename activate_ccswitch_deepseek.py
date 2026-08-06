"""Activate the official DeepSeek provider saved by CC Switch for Feishu Hermes."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

import yaml
from openai import OpenAI


PROJECT_ROOT = Path(__file__).resolve().parent
CCSWITCH_DATABASE = Path.home() / ".cc-switch" / "cc-switch.db"
CCSWITCH_CONFIG = Path.home() / ".hermes" / "config.yaml"
TARGET_ENV = PROJECT_ROOT / "hermes" / ".env"
TARGET_CONFIG = PROJECT_ROOT / "hermes" / "config.yaml"
PROVIDER = "deepseek"
API_KEY_NAME = "DEEPSEEK_API_KEY"


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False, suffix=".tmp"
    ) as handle:
        handle.write(text)
        temp_path = Path(handle.name)
    os.replace(temp_path, path)


def upsert_target_env(api_key: str) -> None:
    lines = TARGET_ENV.read_text(encoding="utf-8-sig").splitlines()
    updated: list[str] = []
    replaced = False
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key == API_KEY_NAME:
                updated.append(f"{API_KEY_NAME}={api_key}")
                replaced = True
                continue
        updated.append(line)
    if not replaced:
        updated.append(f"{API_KEY_NAME}={api_key}")
    atomic_write(TARGET_ENV, "\n".join(updated).rstrip() + "\n")


def load_ccswitch_provider() -> tuple[str, str]:
    connection = sqlite3.connect(
        f"file:{CCSWITCH_DATABASE}?mode=ro", uri=True
    )
    row = connection.execute(
        """
        SELECT settings_config
        FROM providers
        WHERE lower(app_type) = 'hermes' AND lower(name) = 'deepseek'
        ORDER BY is_current DESC, sort_index
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        raise RuntimeError("CC Switch has no Hermes DeepSeek provider")
    settings = json.loads(row[0])
    api_key = str(settings.get("api_key", "")).strip()
    base_url = str(settings.get("base_url", "")).strip().rstrip("/")
    if not api_key or not base_url:
        raise RuntimeError("CC Switch DeepSeek provider is incomplete")
    return api_key, base_url


def load_ccswitch_model() -> str:
    config = yaml.safe_load(CCSWITCH_CONFIG.read_text(encoding="utf-8")) or {}
    model = str(config.get("model", {}).get("default", "")).strip()
    if not model.startswith("deepseek-"):
        raise RuntimeError("CC Switch Hermes default model is not a DeepSeek model")
    return model


def safe_error(exc: Exception, api_key: str) -> str:
    message = str(exc).replace(api_key, "[REDACTED]")
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__} (HTTP {status}): {message}"


def main() -> int:
    try:
        api_key, base_url = load_ccswitch_provider()
        model = load_ccswitch_model()
    except Exception as exc:
        print(f"Unable to read CC Switch configuration: {type(exc).__name__}: {exc}")
        return 2

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=45.0)
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with OK only."}],
            max_tokens=16,
            stream=False,
        )
        if not response.choices:
            raise RuntimeError("The model returned no choices")
        print(f"CC Switch {model} API response succeeded.")
    except Exception as exc:
        print("Validation failed: " + safe_error(exc, api_key))
        print("The active Feishu Hermes configuration was not changed.")
        return 1

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    shutil.copy2(TARGET_ENV, TARGET_ENV.with_name(f".env.bak.before-ccswitch-{timestamp}"))
    shutil.copy2(
        TARGET_CONFIG,
        TARGET_CONFIG.with_name(f"config.yaml.bak.before-ccswitch-{timestamp}"),
    )
    upsert_target_env(api_key)

    config = yaml.safe_load(TARGET_CONFIG.read_text(encoding="utf-8")) or {}
    model_config = config.setdefault("model", {})
    model_config["default"] = model
    model_config["provider"] = PROVIDER
    model_config.pop("api_key", None)
    model_config.pop("base_url", None)
    model_config.pop("ollama_num_ctx", None)
    model_config.pop("context_length", None)

    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=TARGET_CONFIG.parent, delete=False, suffix=".tmp"
    ) as handle:
        yaml.safe_dump(config, handle, allow_unicode=True, sort_keys=False)
        temp_config = Path(handle.name)
    os.replace(temp_config, TARGET_CONFIG)
    print(f"Feishu Hermes now uses {PROVIDER}/{model}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
