"""On-disk store of recorded model responses."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from policygate.providers.base import FixtureMissError, ModelRequest, ModelResponse


def fixture_key(request: ModelRequest) -> str:
    """Stable digest of everything that determines a response."""
    payload = json.dumps(
        {
            "prompt": request.prompt,
            "json_schema": request.json_schema,
            "document_checksum": request.document_checksum,
            "max_tokens": request.max_tokens,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


class Fixture(BaseModel):
    """A recorded exchange, with enough of the request to be readable in a diff."""

    model_config = ConfigDict(frozen=True)

    key: str
    provider: str
    document_checksum: str
    prompt: str
    response: ModelResponse


class FixtureStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def load(self, request: ModelRequest) -> Fixture:
        key = fixture_key(request)
        path = self.path_for(key)

        if not path.exists():
            raise FixtureMissError(
                f"no recorded response for key {key}.\n"
                f"Expected: {path}\n"
                f"Document checksum: {request.document_checksum}\n"
                f"Record one by running with a live provider and recording enabled."
            )

        return Fixture.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, request: ModelRequest, provider: str, response: ModelResponse) -> Fixture:
        fixture = Fixture(
            key=fixture_key(request),
            provider=provider,
            document_checksum=request.document_checksum,
            prompt=request.prompt,
            response=response,
        )

        self.root.mkdir(parents=True, exist_ok=True)
        # Sorted keys and a trailing newline, so an unchanged re-record is a no-op diff.
        self.path_for(fixture.key).write_text(
            json.dumps(fixture.model_dump(mode="json"), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return fixture

    def keys(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(path.stem for path in self.root.glob("*.json"))
