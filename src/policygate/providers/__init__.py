"""Model providers and the configuration that selects one."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from policygate.providers.anthropic import AnthropicProvider
from policygate.providers.base import (
    FixtureMissError,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ProviderError,
    ProviderUnavailableError,
    TokenUsage,
)
from policygate.providers.fixtures import Fixture, FixtureStore, fixture_key
from policygate.providers.ollama import OllamaProvider
from policygate.providers.pricing import RATES_USD_PER_MTOK, estimate_cost
from policygate.providers.recorded import RecordedProvider, RecordingProvider

PROVIDER_VAR = "POLICYGATE_MODEL_PROVIDER"
MODEL_VAR = "POLICYGATE_MODEL"
FIXTURES_VAR = "POLICYGATE_FIXTURES"
RECORD_VAR = "POLICYGATE_RECORD"

DEFAULT_PROVIDER = "recorded"
DEFAULT_FIXTURES = Path("fixtures/model")

KNOWN_PROVIDERS = ("recorded", "ollama", "anthropic")


def _fixture_store(env: Mapping[str, str]) -> FixtureStore:
    return FixtureStore(Path(env.get(FIXTURES_VAR, str(DEFAULT_FIXTURES))))


def build_provider(env: Mapping[str, str] | None = None) -> ModelProvider:
    """Construct the configured provider."""
    env = os.environ if env is None else env
    choice = env.get(PROVIDER_VAR, DEFAULT_PROVIDER).strip().lower()

    if choice not in KNOWN_PROVIDERS:
        raise ProviderUnavailableError(
            f"{PROVIDER_VAR}={choice!r} is not a known provider. "
            f"Choose one of: {', '.join(KNOWN_PROVIDERS)}."
        )

    if choice == "recorded":
        # Recording a replay would write back what it just read, so the flag is ignored here.
        return RecordedProvider(_fixture_store(env))

    live: ModelProvider
    if choice == "ollama":
        live = OllamaProvider(
            model=env.get(MODEL_VAR, "llama3.1"),
            host=env.get("OLLAMA_HOST", "http://localhost:11434"),
        )
    else:
        live = AnthropicProvider(
            model=env.get(MODEL_VAR, "claude-opus-5"),
            api_key=env.get("ANTHROPIC_API_KEY"),
        )

    if env.get(RECORD_VAR, "").strip().lower() in {"1", "true", "yes"}:
        return RecordingProvider(live, _fixture_store(env))
    return live


__all__ = [
    "DEFAULT_FIXTURES",
    "DEFAULT_PROVIDER",
    "FIXTURES_VAR",
    "KNOWN_PROVIDERS",
    "MODEL_VAR",
    "PROVIDER_VAR",
    "RATES_USD_PER_MTOK",
    "RECORD_VAR",
    "AnthropicProvider",
    "Fixture",
    "FixtureMissError",
    "FixtureStore",
    "ModelProvider",
    "ModelRequest",
    "ModelResponse",
    "OllamaProvider",
    "ProviderError",
    "ProviderUnavailableError",
    "RecordedProvider",
    "RecordingProvider",
    "TokenUsage",
    "build_provider",
    "estimate_cost",
    "fixture_key",
]
