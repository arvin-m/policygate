"""Local inference against a running Ollama server."""

from __future__ import annotations

from decimal import Decimal

import httpx

from policygate.providers.base import (
    ModelRequest,
    ModelResponse,
    ProviderError,
    ProviderUnavailableError,
    TokenUsage,
)

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "llama3.1"


class OllamaProvider:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        host: str = DEFAULT_HOST,
        client: httpx.Client | None = None,
        timeout: float = 120.0,
    ) -> None:
        self._model = model
        self._host = host.rstrip("/")
        # Injected in tests so the suite never opens a socket. Built lazily, not at import.
        self._client = client
        self._timeout = timeout

    @property
    def name(self) -> str:
        return f"ollama:{self._model}"

    def _post(self, payload: dict[str, object]) -> httpx.Response:
        url = f"{self._host}/api/chat"
        try:
            if self._client is not None:
                return self._client.post(url, json=payload, timeout=self._timeout)
            with httpx.Client(timeout=self._timeout) as client:
                return client.post(url, json=payload, timeout=self._timeout)
        except httpx.ConnectError as error:
            raise ProviderUnavailableError(
                f"cannot reach Ollama at {self._host}. Start it with `ollama serve`, or select a "
                f"different provider."
            ) from error

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self._post(
            {
                "model": self._model,
                "messages": [{"role": "user", "content": request.prompt}],
                "stream": False,
                "format": request.json_schema,
                # Extraction is not a creative task, and a fixture must be reproducible.
                "options": {"temperature": 0},
            }
        )

        if response.status_code == 404:
            raise ProviderUnavailableError(
                f"Ollama has no model named {self._model!r}. Pull it with "
                f"`ollama pull {self._model}`."
            )
        if response.status_code >= 400:
            raise ProviderError(f"Ollama returned {response.status_code}: {response.text}")

        body = response.json()

        return ModelResponse(
            content=body["message"]["content"],
            model=self._model,
            usage=TokenUsage(
                input_tokens=body.get("prompt_eval_count", 0),
                output_tokens=body.get("eval_count", 0),
            ),
            # A measured zero, not an unknown: local inference has no per-token price at all.
            estimated_cost_usd=Decimal(0),
        )
