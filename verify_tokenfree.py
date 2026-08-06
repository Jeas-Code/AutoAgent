"""Safely verify the TokenFree endpoint configured in Hermes.

The API key is read from the local Hermes configuration and is never printed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml
from openai import OpenAI


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = PROJECT_ROOT / "hermes" / "config.yaml"


def format_error(exc: Exception, api_key: str) -> str:
    """Return a useful API error without request headers or credentials."""
    status_code = getattr(exc, "status_code", None)
    response = getattr(exc, "response", None)
    body: object = None
    if response is not None:
        try:
            body = response.json()
        except Exception:
            body = getattr(response, "text", None)
    return json.dumps(
        {
            "type": type(exc).__name__,
            "status_code": status_code,
            "body": body,
            "message": str(exc).replace(api_key, "[REDACTED]"),
        },
        ensure_ascii=False,
    )


def verify_chat(api_key: str, base_url: str, model: str, stream: bool = False) -> bool:
    """Verify one minimal chat request against a candidate base URL."""
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Reply with OK only."}],
            max_tokens=16,
            stream=stream,
        )
        if stream:
            content = "".join(
                (chunk.choices[0].delta.content or "")
                for chunk in response
                if chunk.choices
            )
        else:
            content = response.choices[0].message.content or ""
        print(
            "chat_ok="
            + json.dumps(
                {"base_url": base_url, "content": content.strip()},
                ensure_ascii=False,
            )
        )
        return True
    except Exception as exc:
        print(
            "chat_error="
            + json.dumps(
                {
                    "base_url": base_url,
                    "error": json.loads(format_error(exc, api_key)),
                },
                ensure_ascii=False,
            )
        )
        return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Temporarily override the configured model")
    parser.add_argument(
        "--saved-provider",
        help="Use a named entry from custom_providers without changing config",
    )
    parser.add_argument("--stream", action="store_true", help="Test streaming output")
    parser.add_argument("--list-only", action="store_true", help="List models without chatting")
    args = parser.parse_args()

    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    model_config = config.get("model") or {}
    if args.saved_provider:
        saved_providers = config.get("custom_providers") or []
        model_config = next(
            (
                item
                for item in saved_providers
                if item.get("name") == args.saved_provider
            ),
            {},
        )
    base_url = model_config.get("base_url")
    model = args.model or model_config.get("default")
    api_key = model_config.get("api_key")

    print(json.dumps({"base_url": base_url, "model": model}, ensure_ascii=False))
    if not all((base_url, model, api_key)):
        print("configuration_error=base_url, model, or API key is missing")
        return 2

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0)

    try:
        model_ids = [item.id for item in client.models.list().data]
        print(
            json.dumps(
                {
                    "models_ok": True,
                    "model_count": len(model_ids),
                    "selected_available": model in model_ids,
                    "model_ids": sorted(model_ids),
                },
                ensure_ascii=False,
            )
        )
    except Exception as exc:
        print(f"models_error={format_error(exc, api_key)}")

    if args.list_only:
        return 0

    if verify_chat(api_key, base_url.rstrip("/"), model, args.stream):
        return 0

    versioned_base_url = base_url.rstrip("/")
    if not versioned_base_url.endswith("/v1"):
        versioned_base_url += "/v1"
        if verify_chat(api_key, versioned_base_url, model, args.stream):
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
