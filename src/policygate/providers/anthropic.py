"""The Anthropic API, with schema-constrained output."""

from __future__ import annotations

import os
from typing import Any, Protocol, cast

from policygate.providers.base import (
    ModelRequest,
    ModelResponse,
    ProviderError,
    ProviderUnavailableError,
    TokenUsage,
)
from policygate.providers.pricing import estimate_cost

DEFAULT_MODEL = "claude-opus-5"


class MessagesClient(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class AnthropicClient(Protocol):
    @property
    def messages(self) -> MessagesClient: ...


class AnthropicProvider:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        client: AnthropicClient | None = None,
    ) -> None:
        self._model = model

        if client is not None:
            # Injected for tests, so the suite exercises this code without a key or a socket.
            self._client: AnthropicClient = client
            return

        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderUnavailableError(
                "ANTHROPIC_API_KEY is not set. Set it, or select another provider. "
                "The default provider needs no key."
            )

        # Imported here so selecting another provider does not pay for this import.
        import anthropic

        # The SDK declares its parameters explicitly, so it is narrower than the protocol above.
        self._client = cast(AnthropicClient, anthropic.Anthropic(api_key=key))

    @property
    def name(self) -> str:
        return f"anthropic:{self._model}"

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=request.max_tokens,
            messages=[{"role": "user", "content": request.prompt}],
            output_config={"format": {"type": "json_schema", "schema": request.json_schema}},
        )

        text = next((block.text for block in response.content if block.type == "text"), None)
        if text is None:
            if response.stop_reason == "max_tokens":
                raise ProviderError(
                    f"the model hit the {request.max_tokens} token output limit before finishing, "
                    f"so nothing usable came back. Constrained decoding consumes far more output "
                    f"tokens than the visible JSON suggests; raise max_tokens."
                )
            raise ProviderError(
                f"response contained no text block; stop reason {response.stop_reason!r}"
            )

        usage = TokenUsage(
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

        return ModelResponse(
            content=text,
            model=self._model,
            usage=usage,
            estimated_cost_usd=estimate_cost(self._model, usage),
        )
