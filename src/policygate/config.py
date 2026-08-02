"""Reading configuration from a local `.env` file."""

from __future__ import annotations

import os
from pathlib import Path


def parse_env_file(text: str) -> dict[str, str]:
    values: dict[str, str] = {}

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue

        key, _, value = stripped.partition("=")
        value = value.strip()

        # Quotes are stripped so a value with trailing whitespace can be written deliberately.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]

        values[key.strip()] = value

    return values


def load_dotenv(path: Path, environ: dict[str, str] | None = None) -> list[str]:
    """Load `path` into the environment and return the names it set."""
    target = os.environ if environ is None else environ
    if not path.exists():
        return []

    loaded: list[str] = []
    for key, value in parse_env_file(path.read_text(encoding="utf-8")).items():
        if key not in target:
            target[key] = value
            loaded.append(key)

    return loaded
