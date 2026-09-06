"""Provider boundary. Nothing here opens a socket or reads a credential."""

from __future__ import annotations

import json
import os
import socket
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from policygate.providers import (
    FIXTURES_VAR,
    MODEL_VAR,
    PROVIDER_VAR,
    RECORD_VAR,
    AnthropicProvider,
    FixtureMissError,
    FixtureStore,
    ModelRequest,
    ModelResponse,
    OllamaProvider,
    ProviderUnavailableError,
    RecordedProvider,
    RecordingProvider,
    TokenUsage,
    build_provider,
    estimate_cost,
    fixture_key,
)
from policygate.schema import extraction_json_schema

SCHEMA = extraction_json_schema()


def request(prompt: str = "Extract the terms.", checksum: str = "abc123") -> ModelRequest:
    return ModelRequest(prompt=prompt, json_schema=SCHEMA, document_checksum=checksum)


def test_the_offline_guard_actually_refuses_a_connection() -> None:
    """The suite claims to run without a network. This is what makes that claim checkable."""
    with pytest.raises(RuntimeError, match="reach the network"):
        socket.create_connection(("example.com", 80))

    with pytest.raises(RuntimeError, match="reach the network"):
        socket.getaddrinfo("example.com", 80)

    with pytest.raises(RuntimeError, match="reach the network"):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(("93.184.216.34", 80))

    # The one that would actually happen by accident: a client library reaching a live service.
    with pytest.raises(Exception, match="reach the network"):
        httpx.get("http://example.com", timeout=1.0)


def test_a_socket_pair_is_still_allowed_so_an_event_loop_can_run() -> None:
    """The guard must not be so broad that it forces whole categories of test to be skipped."""
    left, right = socket.socketpair()
    with left, right:
        left.send(b"ping")
        assert right.recv(4) == b"ping"


def test_exported_credentials_are_cleared_before_a_test_runs() -> None:
    assert os.environ.get("ANTHROPIC_API_KEY") is None


class StubProvider:
    """A live provider stand-in, so recording can be exercised without a network."""

    def __init__(self, content: str = '{"ok": true}') -> None:
        self.calls = 0
        self._content = content

    @property
    def name(self) -> str:
        return "stub"

    def complete(self, model_request: ModelRequest) -> ModelResponse:
        self.calls += 1
        return ModelResponse(
            content=self._content,
            model="stub-1",
            usage=TokenUsage(input_tokens=100, output_tokens=20),
        )


# --- fixture keys ------------------------------------------------------------------------


def test_the_same_request_always_keys_the_same() -> None:
    assert fixture_key(request()) == fixture_key(request())


def test_a_different_document_keys_differently() -> None:
    """Otherwise a second document would replay the first one's answer."""
    assert fixture_key(request(checksum="one")) != fixture_key(request(checksum="two"))


def test_a_different_prompt_keys_differently() -> None:
    assert fixture_key(request(prompt="a")) != fixture_key(request(prompt="b"))


def test_the_key_does_not_depend_on_dict_ordering() -> None:
    reordered = dict(reversed(list(SCHEMA.items())))
    assert fixture_key(request()) == fixture_key(
        ModelRequest(prompt="Extract the terms.", json_schema=reordered, document_checksum="abc123")
    )


# --- recorded replay ---------------------------------------------------------------------


def test_a_fixture_miss_is_loud(tmp_path: Path) -> None:
    """Returning empty output would let a test pass against nothing at all."""
    provider = RecordedProvider.from_directory(tmp_path)

    with pytest.raises(FixtureMissError) as error:
        provider.complete(request())

    message = str(error.value)
    assert fixture_key(request()) in message
    assert "abc123" in message


def test_a_recorded_response_replays_exactly(tmp_path: Path) -> None:
    store = FixtureStore(tmp_path)
    live = StubProvider(content='{"counterparty": "Acme"}')
    recorder = RecordingProvider(live, store)

    original = recorder.complete(request())
    replayed = RecordedProvider(store).complete(request())

    assert replayed == original
    assert live.calls == 1


def test_replay_does_not_call_the_live_provider(tmp_path: Path) -> None:
    store = FixtureStore(tmp_path)
    live = StubProvider()
    RecordingProvider(live, store).complete(request())

    for _ in range(3):
        RecordedProvider(store).complete(request())

    assert live.calls == 1


def test_re_recording_unchanged_inputs_rewrites_identical_bytes(tmp_path: Path) -> None:
    """A fixture diff should show a real change, not a reordering."""
    store = FixtureStore(tmp_path)
    recorder = RecordingProvider(StubProvider(), store)

    recorder.complete(request())
    first = store.path_for(fixture_key(request())).read_bytes()
    recorder.complete(request())
    second = store.path_for(fixture_key(request())).read_bytes()

    assert first == second


def test_a_recorded_fixture_is_readable_json(tmp_path: Path) -> None:
    """Fixtures are reviewed in diffs, so they have to be legible."""
    store = FixtureStore(tmp_path)
    RecordingProvider(StubProvider(), store).complete(request())

    payload = json.loads(store.path_for(fixture_key(request())).read_text(encoding="utf-8"))
    assert payload["provider"] == "stub"
    assert payload["document_checksum"] == "abc123"
    assert payload["response"]["usage"]["input_tokens"] == 100


# --- ollama ------------------------------------------------------------------------------


def ollama_transport(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ollama_sends_the_schema_as_the_format_constraint() -> None:
    """The schema constrains decoding; it is not an instruction in the prompt."""
    captured: dict[str, Any] = {}

    def handler(sent: httpx.Request) -> httpx.Response:
        captured.update(json.loads(sent.content))
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": '{"counterparty": "Acme"}'},
                "prompt_eval_count": 812,
                "eval_count": 145,
            },
        )

    provider = OllamaProvider(model="llama3.1", client=ollama_transport(handler))
    response = provider.complete(request())

    assert captured["format"] == SCHEMA
    assert captured["stream"] is False
    assert captured["options"]["temperature"] == 0
    assert SCHEMA["title"] not in captured["messages"][0]["content"]

    assert response.content == '{"counterparty": "Acme"}'
    assert response.usage.input_tokens == 812
    assert response.usage.output_tokens == 145


def test_ollama_reports_local_inference_as_genuinely_free() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"message": {"content": "{}"}, "prompt_eval_count": 1, "eval_count": 1}
        )

    response = OllamaProvider(client=ollama_transport(handler)).complete(request())
    assert response.estimated_cost_usd == Decimal(0)


def test_an_unpulled_ollama_model_says_how_to_pull_it() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model not found"})

    provider = OllamaProvider(model="mistral", client=ollama_transport(handler))
    with pytest.raises(ProviderUnavailableError, match="ollama pull mistral"):
        provider.complete(request())


def test_an_unreachable_ollama_says_how_to_start_it() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = OllamaProvider(client=ollama_transport(handler))
    with pytest.raises(ProviderUnavailableError, match="ollama serve"):
        provider.complete(request())


# --- anthropic ---------------------------------------------------------------------------


class FakeBlock:
    def __init__(self, text: str) -> None:
        self.type = "text"
        self.text = text


class FakeUsage:
    def __init__(self) -> None:
        self.input_tokens = 4200
        self.output_tokens = 380


class FakeMessages:
    def __init__(self, blocks: list[Any] | None = None) -> None:
        self.kwargs: dict[str, Any] = {}
        self._blocks = [FakeBlock('{"counterparty": "Acme"}')] if blocks is None else blocks

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        response = type("Response", (), {})()
        response.content = self._blocks
        response.usage = FakeUsage()
        response.stop_reason = "end_turn"
        return response


class FakeAnthropic:
    def __init__(self, blocks: list[Any] | None = None) -> None:
        self.messages = FakeMessages(blocks)


def test_anthropic_passes_the_schema_through_output_config() -> None:
    """A prompt instruction is a request the model may decline; output_config is a constraint."""
    client = FakeAnthropic()
    AnthropicProvider(client=client).complete(request())

    assert client.messages.kwargs["output_config"] == {
        "format": {"type": "json_schema", "schema": SCHEMA}
    }
    assert client.messages.kwargs["model"] == "claude-opus-5"


def test_anthropic_reports_usage_and_estimated_cost() -> None:
    response = AnthropicProvider(client=FakeAnthropic()).complete(request())

    assert response.usage.input_tokens == 4200
    assert response.usage.output_tokens == 380
    # 4200 input at $5/MTok plus 380 output at $25/MTok.
    assert response.estimated_cost_usd == Decimal("0.0305")


def test_a_missing_api_key_fails_only_this_provider() -> None:
    with pytest.raises(ProviderUnavailableError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider(api_key="")


def test_an_unpriced_model_reports_unknown_cost_rather_than_zero() -> None:
    """Zero would be a claim the call was free, which is a measurement nobody made."""
    response = AnthropicProvider(model="claude-experimental", client=FakeAnthropic()).complete(
        request()
    )
    assert response.estimated_cost_usd is None


def test_cost_estimation_covers_the_published_models() -> None:
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert estimate_cost("claude-opus-5", usage) == Decimal(30)
    assert estimate_cost("claude-sonnet-5", usage) == Decimal(18)
    assert estimate_cost("claude-haiku-4-5", usage) == Decimal(6)
    assert estimate_cost("gpt-9", usage) is None


# --- selection ---------------------------------------------------------------------------


def test_the_default_provider_needs_no_configuration_at_all() -> None:
    """A fresh clone must run without a key, a server, or a network."""
    assert isinstance(build_provider({}), RecordedProvider)


def test_each_provider_is_selectable_by_configuration_alone(tmp_path: Path) -> None:
    ollama = build_provider({PROVIDER_VAR: "ollama", MODEL_VAR: "mistral"})
    assert isinstance(ollama, OllamaProvider)
    assert ollama.name == "ollama:mistral"

    anthropic = build_provider({PROVIDER_VAR: "anthropic", "ANTHROPIC_API_KEY": "test-key"})
    assert isinstance(anthropic, AnthropicProvider)
    assert anthropic.name == "anthropic:claude-opus-5"


def test_an_unknown_provider_name_lists_the_real_ones() -> None:
    with pytest.raises(ProviderUnavailableError, match="recorded, ollama, anthropic"):
        build_provider({PROVIDER_VAR: "gpt4all"})


def test_recording_wraps_a_live_provider_when_enabled(tmp_path: Path) -> None:
    provider = build_provider(
        {
            PROVIDER_VAR: "ollama",
            RECORD_VAR: "1",
            FIXTURES_VAR: str(tmp_path),
        }
    )
    assert isinstance(provider, RecordingProvider)
    assert provider.name == "recording[ollama:llama3.1]"


def test_recording_is_ignored_when_replaying(tmp_path: Path) -> None:
    """Recording a replay would write back what it just read."""
    provider = build_provider(
        {PROVIDER_VAR: "recorded", RECORD_VAR: "1", FIXTURES_VAR: str(tmp_path)}
    )
    assert isinstance(provider, RecordedProvider)


def test_the_fixtures_directory_is_configurable(tmp_path: Path) -> None:
    store = FixtureStore(tmp_path)
    RecordingProvider(StubProvider(), store).complete(request())

    provider = build_provider({FIXTURES_VAR: str(tmp_path)})
    assert provider.complete(request()).model == "stub-1"
