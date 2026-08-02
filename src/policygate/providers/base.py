"""The single interface through which the system talks to any language model."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict


class ProviderError(RuntimeError):
    """Base for every failure a provider can raise."""


class ProviderUnavailableError(ProviderError):
    """The provider cannot run: missing credentials, unreachable host, model not pulled."""


class FixtureMissError(ProviderError):
    """A recorded provider was asked for something it has never seen."""


class TokenUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    input_tokens: int
    output_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class ModelRequest(BaseModel):
    """Everything that determines a response."""

    model_config = ConfigDict(frozen=True)

    prompt: str
    json_schema: dict[str, Any]
    document_checksum: str
    max_tokens: int = 8192
    """Generous, because constrained decoding bills far more than the visible output."""


class ModelResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    content: str
    """Raw JSON text. Parsing and validation belong to the caller, not to a provider."""

    model: str
    usage: TokenUsage
    estimated_cost_usd: Decimal | None = None
    """None where the provider has no published rate, rather than zero."""


@runtime_checkable
class ModelProvider(Protocol):
    """One method. Everything else is an implementation detail of a specific vendor."""

    @property
    def name(self) -> str: ...

    def complete(self, request: ModelRequest) -> ModelResponse: ...
