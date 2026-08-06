"""Print CC Switch database schema without reading credential values."""

from __future__ import annotations

import sqlite3
import json
from pathlib import Path


DATABASE = Path.home() / ".cc-switch" / "cc-switch.db"
SENSITIVE_PARTS = ("key", "token", "secret", "password", "auth")
SAFE_VALUE_PARTS = ("model", "url", "provider", "endpoint")


def summarize_settings(raw: str | None) -> dict[str, object]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"format": "non-json", "present": True}

    summary: dict[str, object] = {}

    def walk(value: object, path: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = f"{path}.{key}" if path else str(key)
                lowered = str(key).lower()
                if any(part in lowered for part in SENSITIVE_PARTS):
                    summary[child_path] = "[SET]" if bool(child) else "[EMPTY]"
                elif isinstance(child, (dict, list)):
                    walk(child, child_path)
                elif any(part in lowered for part in SAFE_VALUE_PARTS):
                    summary[child_path] = child
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}[{index}]")

    walk(data)
    return summary


def main() -> None:
    connection = sqlite3.connect(f"file:{DATABASE}?mode=ro", uri=True)
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
        )
    ]
    print("Tables:", ", ".join(tables))
    for table in tables:
        quoted = table.replace('"', '""')
        columns = [
            row[1] for row in connection.execute(f'PRAGMA table_info("{quoted}")')
        ]
        print(f"{table}: " + ", ".join(columns))

    print("\nHermes providers:")
    rows = connection.execute(
        """
        SELECT id, name, website_url, is_current, provider_type, settings_config
        FROM providers
        WHERE lower(app_type) = 'hermes'
        ORDER BY is_current DESC, sort_index, name
        """
    ).fetchall()
    for provider_id, name, website_url, is_current, provider_type, settings in rows:
        endpoints = [
            row[0]
            for row in connection.execute(
                "SELECT url FROM provider_endpoints WHERE provider_id = ? AND lower(app_type) = 'hermes'",
                (provider_id,),
            )
        ]
        print(
            {
                "id": provider_id,
                "name": name,
                "website_url": website_url,
                "is_current": bool(is_current),
                "provider_type": provider_type,
                "endpoints": endpoints,
                "settings": summarize_settings(settings),
            }
        )


if __name__ == "__main__":
    main()
