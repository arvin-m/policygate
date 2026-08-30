"""Delivery semantics: what makes this an integration rather than a script."""

import email.message
import json
import logging
import random
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from conftest import CONTRACTS
from policygate.extraction.pipeline import ExtractionReport
from policygate.parsing import Document
from policygate.policy import ClauseIndex, Outcome, PolicyPack
from policygate.policy.finding import Evaluation
from policygate.providers.base import ModelRequest, ModelResponse, TokenUsage
from policygate.routing import (
    SIGNATURE_HEADER,
    DirectorySource,
    ImapSource,
    InboundDocument,
    PermanentDeliveryError,
    ProcessingResult,
    RetryPolicy,
    Router,
    Store,
    TransientDeliveryError,
    WebhookDestination,
    build_payload,
    idempotency_key,
    sign,
    verify_signature,
)
from policygate.schema import ContractExtraction

SECRET = "shhh-not-a-real-secret"


# --- doubles -----------------------------------------------------------------------------


class ScriptedProvider:
    """Returns a prepared extraction. Stands in for a model without pretending to be one."""

    def __init__(self, extraction: ContractExtraction) -> None:
        self.calls = 0
        self._content = extraction.model_dump_json()

    @property
    def name(self) -> str:
        return "scripted"

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.calls += 1
        return ModelResponse(
            content=self._content,
            model="scripted-1",
            usage=TokenUsage(input_tokens=1000, output_tokens=250),
        )


class RecordingDestination:
    """Accepts everything and remembers what it was given."""

    def __init__(self, name: str = "recorder") -> None:
        self._name = name
        self.delivered: list[ProcessingResult] = []

    @property
    def name(self) -> str:
        return self._name

    def deliver(self, result: ProcessingResult) -> None:
        self.delivered.append(result)


class FlakyDestination:
    """Fails a fixed number of times, then succeeds."""

    def __init__(self, failures: int, permanent: bool = False, name: str = "flaky") -> None:
        self._name = name
        self._failures = failures
        self._permanent = permanent
        self.attempts = 0

    @property
    def name(self) -> str:
        return self._name

    def deliver(self, result: ProcessingResult) -> None:
        self.attempts += 1
        if self.attempts <= self._failures:
            if self._permanent:
                raise PermanentDeliveryError(f"{self._name}: rejected")
            raise TransientDeliveryError(f"{self._name}: temporarily unavailable")


class MemorySource:
    """A third source, implemented in the tests only."""

    def __init__(self, documents: list[InboundDocument]) -> None:
        self._documents = documents

    @property
    def name(self) -> str:
        return "memory"

    def poll(self) -> Iterator[InboundDocument]:
        yield from self._documents


class FakeImap:
    """Enough of `imaplib.IMAP4` for the connector, including its awkward return shapes."""

    def __init__(self, messages: dict[str, bytes]) -> None:
        self._messages = messages
        self.flagged: list[str] = []

    def search(self, charset: str | None, *criteria: str) -> tuple[str, list[object]]:
        return "OK", [b" ".join(key.encode() for key in self._messages)]

    def fetch(self, message_set: str, message_parts: str) -> tuple[str, list[object]]:
        return "OK", [(b"1 (RFC822 {123}", self._messages[message_set]), b")"]

    def store(self, message_set: str, command: str, flags: str) -> tuple[str, list[object]]:
        self.flagged.append(message_set)
        return "OK", []


# --- fixtures ----------------------------------------------------------------------------


@pytest.fixture
def inbound(northwind: tuple[Document, ContractExtraction]) -> InboundDocument:
    path = CONTRACTS / "01-northwind-logistics.pdf"
    return InboundDocument(
        source_name="test",
        origin=str(path),
        filename=path.name,
        content=path.read_bytes(),
        received_at=datetime(2026, 8, 30, 12, 0, tzinfo=UTC),
    )


@pytest.fixture
def store() -> Iterator[Store]:
    with Store() as opened:
        yield opened


def build_router(
    store: Store,
    provider: ScriptedProvider,
    pack: PolicyPack,
    clauses: ClauseIndex,
    destinations: list[object],
    retry: RetryPolicy | None = None,
) -> Router:
    """A router whose only nondeterminism is removed: no real sleeping, a seeded jitter source,
    and correlation ids that count rather than randomise."""
    counter = iter(f"corr-{index}" for index in range(1000))
    return Router(
        provider=provider,
        pack=pack,
        clauses=clauses,
        store=store,
        destinations=destinations,  # type: ignore[arg-type]
        retry_policy=retry or RetryPolicy(max_attempts=4, base_delay_seconds=0.01),
        rng=random.Random(0),
        sleep=lambda _: None,
        correlation_ids=lambda: next(counter),
    )


# --- idempotency -------------------------------------------------------------------------


def test_the_same_document_twice_is_stored_once_and_delivered_once(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    provider = ScriptedProvider(northwind[1])
    destination = RecordingDestination()
    router = build_router(store, provider, standard_pack, clauses, [destination])
    source = MemorySource([inbound, inbound])

    summary = router.run(source)

    assert summary.processed == 1
    assert summary.duplicates == 1
    assert len(store.documents()) == 1
    assert len(destination.delivered) == 1


def test_a_repeat_does_not_call_the_model_again(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    """The expensive half of the pipeline is the half that must not run twice."""
    provider = ScriptedProvider(northwind[1])
    router = build_router(store, provider, standard_pack, clauses, [])

    router.run(MemorySource([inbound, inbound, inbound]))

    assert provider.calls == 1


def test_the_key_changes_with_the_pack_but_not_with_the_model() -> None:
    first = idempotency_key("abc", "standard", "1.0.0")
    assert first == idempotency_key("abc", "standard", "1.0.0")
    assert first != idempotency_key("abc", "standard", "1.1.0")
    assert first != idempotency_key("abc", "conservative", "1.0.0")
    assert first != idempotency_key("def", "standard", "1.0.0")


def test_the_key_cannot_be_confused_by_a_field_boundary() -> None:
    """Concatenating without a separator would make ("ab", "c") and ("a", "bc") the same key."""
    assert idempotency_key("ab", "c", "1") != idempotency_key("a", "bc", "1")


# --- retry, backoff, and the dead-letter queue -------------------------------------------


def test_a_transient_failure_is_retried_and_eventually_succeeds(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    destination = FlakyDestination(failures=2)
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )

    summary = router.run(MemorySource([inbound]))

    assert destination.attempts == 3
    assert summary.delivered == 1
    assert store.dead_letters() == []


def test_exhausted_retries_land_in_the_dead_letter_queue_with_the_reason(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    destination = FlakyDestination(failures=99)
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )

    summary = router.run(MemorySource([inbound]))

    assert summary.dead_lettered == 1
    letters = store.dead_letters()
    assert len(letters) == 1
    assert letters[0].destination == "flaky"
    assert letters[0].attempts == 4
    assert letters[0].failure == "transient"
    assert "temporarily unavailable" in letters[0].reason


def test_a_permanent_failure_is_not_retried(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    destination = FlakyDestination(failures=99, permanent=True)
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )

    router.run(MemorySource([inbound]))

    assert destination.attempts == 1
    assert store.dead_letters()[0].failure == "permanent"


def test_a_replayed_dead_letter_clears_once_the_destination_recovers(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    destination = FlakyDestination(failures=4)
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )

    router.run(MemorySource([inbound]))
    assert len(store.dead_letters()) == 1

    summary = router.replay_dead_letters()

    assert summary.delivered == 1
    assert store.dead_letters() == []


def test_backoff_grows_and_stays_inside_the_ceiling() -> None:
    policy = RetryPolicy(max_attempts=6, base_delay_seconds=1.0, max_delay_seconds=10.0)
    rng = random.Random(1)

    for attempt in range(6):
        ceiling = min(10.0, 1.0 * 2**attempt)
        draws = [policy.delay_for(attempt, rng) for _ in range(50)]
        assert all(0.0 <= draw <= ceiling for draw in draws)

    # Jitter is the point: identical attempts must not produce identical delays.
    assert len({policy.delay_for(3, rng) for _ in range(20)}) > 1


# --- the review queue --------------------------------------------------------------------


def test_an_unverifiable_field_queues_for_review_instead_of_delivering(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    _, extraction = northwind
    corrupted = extraction.model_copy(
        update={
            "counterparty": extraction.counterparty.model_copy(
                update={"quote": "a phrase that is nowhere in this contract"}
            )
        }
    )
    destination = RecordingDestination()
    router = build_router(store, ScriptedProvider(corrupted), standard_pack, clauses, [destination])

    summary = router.run(MemorySource([inbound]))

    assert summary.review == 1
    assert destination.delivered == []
    items = store.review_items()
    assert len(items) == 1
    assert "counterparty" in items[0].reason


# --- webhook signing ---------------------------------------------------------------------


def test_the_receiver_can_recompute_the_signature() -> None:
    body = b'{"outcome":"pass"}'
    header = sign(SECRET, body, timestamp=1_700_000_000)

    assert verify_signature(SECRET, body, header, now=1_700_000_000)


def test_a_tampered_body_fails_verification() -> None:
    header = sign(SECRET, b'{"outcome":"pass"}', timestamp=1_700_000_000)

    assert not verify_signature(SECRET, b'{"outcome":"fail"}', header, now=1_700_000_000)


def test_the_wrong_secret_fails_verification() -> None:
    body = b'{"outcome":"pass"}'
    header = sign(SECRET, body, timestamp=1_700_000_000)

    assert not verify_signature("a-different-secret", body, header, now=1_700_000_000)


def test_a_captured_request_stops_verifying_once_the_window_closes() -> None:
    """Replay protection. Without it a signature is a permanent credential for that payload."""
    body = b'{"outcome":"pass"}'
    header = sign(SECRET, body, timestamp=1_700_000_000)

    assert verify_signature(SECRET, body, header, now=1_700_000_200)
    assert not verify_signature(SECRET, body, header, now=1_700_000_000 + 3600)


def test_the_timestamp_cannot_be_moved_without_breaking_the_digest() -> None:
    """The timestamp is signed, so refreshing it to defeat the window invalidates the signature."""
    body = b'{"outcome":"pass"}'
    original = sign(SECRET, body, timestamp=1_700_000_000)
    digest = original.split(",")[1]

    forged = f"t={1_700_000_000 + 3600},{digest}"
    assert not verify_signature(SECRET, body, forged, now=1_700_000_000 + 3600)


def test_a_malformed_signature_header_is_refused_rather_than_raising() -> None:
    for header in ("", "nonsense", "t=abc,v1=def", "v1=onlythis", "t=1700000000"):
        assert not verify_signature(SECRET, b"{}", header, now=1_700_000_000)


def test_a_webhook_refuses_to_be_built_without_a_secret() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200))
    with httpx.Client(transport=transport) as client, pytest.raises(ValueError, match="secret"):
        WebhookDestination("https://example.test/hook", "", client)


# --- webhook delivery over a mock transport ----------------------------------------------


def webhook_client(status_codes: list[int], captured: list[httpx.Request]) -> httpx.Client:
    remaining = list(status_codes)

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(remaining.pop(0) if remaining else 200)

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("status", [500, 502, 503, 408, 429])
def test_a_retryable_status_is_retried(
    status: int,
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    captured: list[httpx.Request] = []
    with webhook_client([status, status, 200], captured) as client:
        destination = WebhookDestination("https://example.test/hook", SECRET, client)
        router = build_router(
            store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
        )
        summary = router.run(MemorySource([inbound]))

    assert len(captured) == 3
    assert summary.delivered == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_a_client_error_is_not_retried(
    status: int,
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    captured: list[httpx.Request] = []
    with webhook_client([status], captured) as client:
        destination = WebhookDestination("https://example.test/hook", SECRET, client)
        router = build_router(
            store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
        )
        router.run(MemorySource([inbound]))

    assert len(captured) == 1
    assert store.dead_letters()[0].failure == "permanent"


def test_a_delivered_request_carries_a_signature_the_receiver_can_check(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    captured: list[httpx.Request] = []
    with webhook_client([200], captured) as client:
        destination = WebhookDestination("https://example.test/hook", SECRET, client)
        router = build_router(
            store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
        )
        router.run(MemorySource([inbound]))

    request = captured[0]
    assert verify_signature(SECRET, request.content, request.headers[SIGNATURE_HEADER])
    assert request.headers["X-PolicyGate-Correlation-Id"] == "corr-0"

    payload = json.loads(request.content)
    assert payload["outcome"] in {outcome.value for outcome in Outcome}
    assert payload["idempotency_key"] == store.documents()[0].idempotency_key


def test_the_webhook_payload_does_not_carry_the_contract_text(
    northwind: tuple[Document, ContractExtraction], inbound: InboundDocument
) -> None:
    """A misconfigured URL should leak a decision at worst, never the agreement itself."""
    document, extraction = northwind
    result = ProcessingResult(
        correlation_id="c",
        idempotency_key="k",
        inbound=inbound,
        document=document,
        report=_report_for(document, extraction),
        evaluation=_empty_evaluation(document),
    )

    rendered = json.dumps(build_payload(result))
    assert "Northwind Logistics Group Ltd." not in rendered
    assert document.text[:200] not in rendered


def _report_for(document: Document, extraction: ContractExtraction) -> ExtractionReport:
    return ExtractionReport(
        source_name=document.source_name,
        document_checksum=document.checksum,
        model="scripted-1",
        extraction=extraction,
        verification={},
        usage=TokenUsage(input_tokens=1, output_tokens=1),
        estimated_cost_usd=None,
        duration_ms=1,
    )


def _empty_evaluation(document: Document) -> Evaluation:
    return Evaluation(
        pack_id="standard",
        pack_version="1.0.0",
        document_checksum=document.checksum,
        findings=(),
    )


# --- sources -----------------------------------------------------------------------------


def test_a_directory_source_yields_every_supported_file(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one", encoding="utf-8")
    (tmp_path / "b.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "notes.md").write_text("ignored", encoding="utf-8")
    (tmp_path / "nested").mkdir()

    found = list(DirectorySource(tmp_path).poll())

    assert [document.filename for document in found] == ["a.txt", "b.pdf"]
    assert found[0].content == b"one"


def test_a_missing_directory_yields_nothing_rather_than_raising(tmp_path: Path) -> None:
    assert list(DirectorySource(tmp_path / "absent").poll()) == []


def build_message(filename: str, content: bytes) -> bytes:
    message = email.message.EmailMessage()
    message["Message-ID"] = "<vendor-1@example.test>"
    message["Subject"] = "Signed agreement attached"
    message.set_content("Please find the contract attached.")
    message.add_attachment(
        content, maintype="application", subtype="octet-stream", filename=filename
    )
    return bytes(message)


def test_an_imap_source_yields_supported_attachments_and_marks_the_message_seen() -> None:
    mailbox = FakeImap({"1": build_message("contract.pdf", b"%PDF-1.4 body")})

    found = list(ImapSource(mailbox).poll())

    assert len(found) == 1
    assert found[0].filename == "contract.pdf"
    assert found[0].content == b"%PDF-1.4 body"
    assert "vendor-1@example.test" in found[0].origin
    assert mailbox.flagged == ["1"]


def test_an_imap_source_ignores_attachments_it_cannot_read() -> None:
    mailbox = FakeImap({"1": build_message("signature.png", b"\x89PNG")})

    assert list(ImapSource(mailbox).poll()) == []


def test_an_imap_source_leaves_the_message_unread_when_asked_not_to_flag() -> None:
    mailbox = FakeImap({"1": build_message("contract.txt", b"terms")})

    list(ImapSource(mailbox, mark_seen=False).poll())

    assert mailbox.flagged == []


def test_a_source_written_outside_the_package_needs_no_pipeline_change(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    """`MemorySource` is defined in this file and imported by nothing in `src`."""
    router = build_router(store, ScriptedProvider(northwind[1]), standard_pack, clauses, [])

    assert router.run(MemorySource([inbound])).processed == 1


# --- correlation ids and logging ---------------------------------------------------------


def test_every_log_line_for_a_document_carries_the_same_correlation_id(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
    caplog: pytest.LogCaptureFixture,
) -> None:
    destination = FlakyDestination(failures=1)
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )

    with caplog.at_level(logging.INFO, logger="policygate.routing"):
        router.run(MemorySource([inbound]))

    records = [json.loads(record.message) for record in caplog.records]
    assert records, "the router emitted no log lines at all"
    assert all(record["correlation_id"] == "corr-0" for record in records)
    assert {"document.processed", "delivery.succeeded"} <= {r["event"] for r in records}


def test_a_duplicate_pass_logs_one_correlation_id_of_its_own(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A second pass is separate work and gets a separate id, tied to the first by the key."""
    destination = RecordingDestination()
    router = build_router(
        store, ScriptedProvider(northwind[1]), standard_pack, clauses, [destination]
    )
    router.run(MemorySource([inbound]))

    with caplog.at_level(logging.INFO, logger="policygate.routing"):
        router.run(MemorySource([inbound]))

    records = [json.loads(record.message) for record in caplog.records]
    assert {record["correlation_id"] for record in records} == {"corr-1"}
    assert {record["event"] for record in records} == {"document.duplicate", "delivery.skipped"}

    skipped = next(record for record in records if record["event"] == "delivery.skipped")
    assert skipped["decided_by"] == "corr-0"
    assert len(destination.delivered) == 1


def test_an_unreadable_document_is_reported_and_does_not_stop_the_run(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    broken = inbound.model_copy(update={"filename": "notes.md", "origin": "notes.md"})
    router = build_router(store, ScriptedProvider(northwind[1]), standard_pack, clauses, [])

    summary = router.run(MemorySource([broken, inbound]))

    assert summary.failed == ["notes.md"]
    assert summary.processed == 1


# --- the store ---------------------------------------------------------------------------


def test_a_stored_result_round_trips_including_the_document_text(
    store: Store,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    document, extraction = northwind
    router = build_router(store, ScriptedProvider(extraction), standard_pack, clauses, [])
    router.run(MemorySource([inbound]))

    key = store.documents()[0].idempotency_key
    restored = store.load_result(key)

    assert restored is not None
    assert restored.document.text == document.text
    assert restored.document.checksum == document.checksum
    assert restored.inbound.content == inbound.content
    assert len(restored.evaluation.findings) == len(standard_pack.rules)


def test_the_store_survives_being_reopened_from_disk(
    tmp_path: Path,
    inbound: InboundDocument,
    northwind: tuple[Document, ContractExtraction],
    standard_pack: PolicyPack,
    clauses: ClauseIndex,
) -> None:
    path = tmp_path / "policygate.db"
    with Store(path) as first:
        router = build_router(first, ScriptedProvider(northwind[1]), standard_pack, clauses, [])
        router.run(MemorySource([inbound]))
        key = first.documents()[0].idempotency_key

    with Store(path) as second:
        assert second.has(key)
        assert second.load_result(key) is not None
