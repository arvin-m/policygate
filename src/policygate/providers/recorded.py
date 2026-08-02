"""Replay and recording."""

from __future__ import annotations

from pathlib import Path

from policygate.providers.base import ModelProvider, ModelRequest, ModelResponse
from policygate.providers.fixtures import FixtureStore


class RecordedProvider:
    def __init__(self, store: FixtureStore) -> None:
        self._store = store

    @classmethod
    def from_directory(cls, root: Path) -> RecordedProvider:
        return cls(FixtureStore(root))

    @property
    def name(self) -> str:
        return "recorded"

    def complete(self, request: ModelRequest) -> ModelResponse:
        return self._store.load(request).response


class RecordingProvider:
    """Delegates to a live provider and stores the result."""

    def __init__(self, inner: ModelProvider, store: FixtureStore) -> None:
        self._inner = inner
        self._store = store

    @property
    def name(self) -> str:
        return f"recording[{self._inner.name}]"

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self._inner.complete(request)
        self._store.save(request, self._inner.name, response)
        return response
