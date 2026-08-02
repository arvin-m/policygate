"""Extraction, and the verification that decides whether to believe it."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from conftest import CONTRACTS
from policygate.extraction import CONFIDENCE_FLOOR, ExtractionError, Verification, extract
from policygate.parsing import Document, parse
from policygate.providers import (
    FixtureStore,
    ModelRequest,
    ModelResponse,
    RecordedProvider,
    RecordingProvider,
    TokenUsage,
)
from policygate.schema import Known, Unknown, UnknownReason

QUOTES = {
    "counterparty": "Northwind Logistics Group Ltd.",
    "effective_date": "15 March 2024",
    "termination_date": "14 March 2027",
    "payment_terms_days": "thirty (30) days",
    "governing_law": "State of New York",
    "auto_renewal": "shall not renew automatically",
    "liability_cap": "USD 2,000,000",
    "data_processing_clause": "data processing terms set out in Schedule C",
}

VALUES: dict[str, Any] = {
    "counterparty": "Northwind Logistics Group Ltd.",
    "effective_date": "2024-03-15",
    "termination_date": "2027-03-14",
    "payment_terms_days": 30,
    "governing_law": "State of New York",
    "auto_renewal": False,
    "liability_cap": {"amount": "2000000", "currency": "USD"},
    "data_processing_clause": True,
}


@pytest.fixture
def document() -> Document:
    return parse(CONTRACTS / "01-northwind-logistics.pdf")


def model_output(
    document: Document,
    *,
    overrides: dict[str, Any] | None = None,
    confidence: float = 0.9,
) -> str:
    """Build the JSON a schema-constrained model would return for this document."""
    payload: dict[str, Any] = {}
    for name, quote in QUOTES.items():
        start = document.text.index(quote)
        payload[name] = {
            "status": "known",
            "value": VALUES[name],
            "quote": quote,
            "evidence": {"start": start, "end": start + len(quote)},
            "confidence": confidence,
        }
    payload.update(overrides or {})
    return json.dumps(payload)


class ScriptedProvider:
    """Returns prepared model output. Stands in for a model without pretending to be one."""

    def __init__(self, content: str, model: str = "scripted-1") -> None:
        self.content = content
        self.requests: list[ModelRequest] = []
        self._model = model

    @property
    def name(self) -> str:
        return "scripted"

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        return ModelResponse(
            content=self.content,
            model=self._model,
            usage=TokenUsage(input_tokens=1200, output_tokens=310),
        )


# --- the call ----------------------------------------------------------------------------


def test_the_schema_is_sent_as_a_constraint_not_asked_for_in_prose(document: Document) -> None:
    provider = ScriptedProvider(model_output(document))
    extract(document, provider)

    request = provider.requests[0]
    assert request.json_schema["type"] == "object"
    assert "additionalProperties" in json.dumps(request.json_schema)
    # The prompt explains meaning, never shape.
    assert "json" not in request.prompt.lower()
    assert request.document_checksum == document.checksum


def test_the_document_text_reaches_the_model(document: Document) -> None:
    provider = ScriptedProvider(model_output(document))
    extract(document, provider)
    assert "Northwind Logistics Group Ltd." in provider.requests[0].prompt


def test_a_clean_extraction_keeps_every_field(document: Document) -> None:
    report = extract(document, ScriptedProvider(model_output(document)))

    assert set(report.verification.values()) == {Verification.EXACT}
    assert not report.needs_review
    assert isinstance(report.extraction.counterparty, Known)
    assert report.extraction.counterparty.value == "Northwind Logistics Group Ltd."


def test_token_usage_and_duration_are_recorded(document: Document) -> None:
    report = extract(document, ScriptedProvider(model_output(document)))

    assert report.usage.input_tokens == 1200
    assert report.usage.output_tokens == 310
    assert report.usage.total_tokens == 1510
    assert report.duration_ms >= 0
    assert report.document_checksum == document.checksum


# --- span verification -------------------------------------------------------------------


def test_a_quote_the_document_does_not_contain_demotes_the_field(document: Document) -> None:
    """The failure this whole step exists for: support that is simply fiction."""
    fabricated = {
        "liability_cap": {
            "status": "known",
            "value": {"amount": "50000000", "currency": "USD"},
            "quote": "liability is unlimited in all circumstances",
            "evidence": {"start": 100, "end": 142},
            "confidence": 0.98,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=fabricated)))

    assert report.verification["liability_cap"] is Verification.UNVERIFIED
    field = report.extraction.liability_cap
    assert isinstance(field, Unknown)
    assert field.reason is UnknownReason.UNVERIFIED_SPAN
    assert report.needs_review
    assert "liability_cap" in report.demoted_fields


def test_high_confidence_does_not_rescue_a_fabricated_quote(document: Document) -> None:
    """Confidence is the model's opinion of itself. Verification is a fact about the document."""
    fabricated = {
        "governing_law": {
            "status": "known",
            "value": "Cayman Islands",
            "quote": "governed by the laws of the Cayman Islands",
            "evidence": {"start": 0, "end": 41},
            "confidence": 1.0,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=fabricated)))
    assert report.verification["governing_law"] is Verification.UNVERIFIED


def test_a_real_quote_at_wrong_offsets_is_relocated_not_discarded(document: Document) -> None:
    """Models count tokens, not characters. The text is real; only the arithmetic is wrong."""
    quote = QUOTES["payment_terms_days"]
    shifted = {
        "payment_terms_days": {
            "status": "known",
            "value": 30,
            "quote": quote,
            "evidence": {"start": 3, "end": 3 + len(quote)},
            "confidence": 0.9,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=shifted)))

    assert report.verification["payment_terms_days"] is Verification.RELOCATED
    field = report.extraction.payment_terms_days
    assert isinstance(field, Known)
    assert document.text[field.evidence.start : field.evidence.end] == quote
    assert not report.needs_review


def test_a_relocated_span_picks_the_occurrence_nearest_the_claim() -> None:
    """A term can appear several times, so the model's arithmetic is a hint, not an answer."""
    document = parse(CONTRACTS / "03-corvus-systems.pdf")
    quote = "sixty (60) days"
    occurrences = [
        index for index in range(len(document.text)) if document.text.startswith(quote, index)
    ]
    assert len(occurrences) > 1, "sample no longer exercises the ambiguous case"

    later = occurrences[-1]
    payload = json.dumps(
        {
            **json.loads(_unknown_everything()),
            "payment_terms_days": {
                "status": "known",
                "value": 60,
                "quote": quote,
                "evidence": {"start": later + 5, "end": later + 5 + len(quote)},
                "confidence": 0.9,
            },
        }
    )
    report = extract(document, ScriptedProvider(payload))
    field = report.extraction.payment_terms_days
    assert isinstance(field, Known)
    assert field.evidence.start == later


def test_a_value_with_no_supporting_quote_is_demoted(document: Document) -> None:
    empty = {
        "counterparty": {
            "status": "known",
            "value": "Northwind Logistics Group Ltd.",
            "quote": "   ",
            "evidence": {"start": 0, "end": 30},
            "confidence": 0.95,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=empty)))

    assert report.verification["counterparty"] is Verification.EMPTY_QUOTE
    assert isinstance(report.extraction.counterparty, Unknown)


# --- confidence --------------------------------------------------------------------------


def test_a_value_below_the_confidence_floor_is_demoted(document: Document) -> None:
    report = extract(
        document, ScriptedProvider(model_output(document, confidence=CONFIDENCE_FLOOR - 0.01))
    )

    assert set(report.verification.values()) == {Verification.LOW_CONFIDENCE}
    field = report.extraction.counterparty
    assert isinstance(field, Unknown)
    assert field.reason is UnknownReason.LOW_CONFIDENCE
    assert report.needs_review


def test_the_floor_is_configurable_per_call(document: Document) -> None:
    content = model_output(document, confidence=0.4)

    strict = extract(document, ScriptedProvider(content))
    permissive = extract(document, ScriptedProvider(content), confidence_floor=0.3)

    assert strict.needs_review
    assert not permissive.needs_review


# --- unknowns ----------------------------------------------------------------------------


def _unknown_everything() -> str:
    return json.dumps({name: {"status": "unknown", "reason": "absent"} for name in QUOTES})


def test_a_document_missing_every_field_completes_without_raising() -> None:
    document = parse(CONTRACTS / "02-beacon-analytics.docx")
    report = extract(document, ScriptedProvider(_unknown_everything()))

    assert set(report.verification.values()) == {Verification.ABSENT}
    assert isinstance(report.extraction.liability_cap, Unknown)
    # Nothing was demoted: the model declined, which is a valid answer rather than a failure.
    assert not report.needs_review


def test_a_contradiction_is_reported_as_such_rather_than_resolved() -> None:
    """The sample states its termination date twice, with different values."""
    document = parse(CONTRACTS / "03-corvus-systems.pdf")
    payload = json.dumps(
        {
            **json.loads(_unknown_everything()),
            "termination_date": {
                "status": "unknown",
                "reason": "contradictory",
                "note": "31 January 2028 in the body, 31 December 2027 in Schedule A",
            },
        }
    )
    report = extract(document, ScriptedProvider(payload))

    field = report.extraction.termination_date
    assert isinstance(field, Unknown)
    assert field.reason is UnknownReason.CONTRADICTORY
    assert field.note is not None and "Schedule A" in field.note


def test_an_ambiguous_date_is_not_silently_resolved() -> None:
    """03/04/2025 is 3 April or 4 March, and the document never says which."""
    document = parse(CONTRACTS / "04-meridian-data.txt")
    payload = json.dumps(
        {
            **json.loads(_unknown_everything()),
            "effective_date": {
                "status": "unknown",
                "reason": "ambiguous",
                "note": "03/04/2025 could be 3 April or 4 March; the document sets no convention",
            },
        }
    )
    report = extract(document, ScriptedProvider(payload))

    field = report.extraction.effective_date
    assert isinstance(field, Unknown)
    assert field.reason is UnknownReason.AMBIGUOUS


# --- determinism and failure -------------------------------------------------------------


def test_extraction_is_repeatable_under_the_recorded_provider(
    document: Document, tmp_path: Path
) -> None:
    store = FixtureStore(tmp_path)
    scripted = ScriptedProvider(model_output(document))

    # Recorded through the pipeline, so the fixture is keyed on the request it really makes.
    extract(document, RecordingProvider(scripted, store))

    provider = RecordedProvider(store)
    first = extract(document, provider)
    second = extract(document, provider)

    assert scripted.requests, "the recording pass never reached the scripted provider"
    assert len(scripted.requests) == 1, "replay called the live provider again"
    assert first.extraction == second.extraction
    assert first.verification == second.verification


def test_output_that_is_not_json_at_all_is_a_named_failure(document: Document) -> None:
    """If this fires, the provider is not constraining decoding, and guessing would be worse."""
    with pytest.raises(ExtractionError, match="did not constrain decoding"):
        extract(document, ScriptedProvider("I could not find the terms."))


def test_output_that_is_not_an_object_is_a_named_failure(document: Document) -> None:
    with pytest.raises(ExtractionError, match="not an object"):
        extract(document, ScriptedProvider('["counterparty"]'))


def test_one_unparseable_value_costs_that_field_and_no_other(document: Document) -> None:
    """A contract writes ten million as `10,000,000`, and models copy what they read."""
    malformed = {
        "liability_cap": {
            "status": "known",
            "value": {"amount": "not a number at all", "currency": "USD"},
            "quote": "USD 2,000,000",
            "evidence": {"start": 0, "end": 13},
            "confidence": 0.95,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=malformed)))

    assert report.verification["liability_cap"] is Verification.MALFORMED
    field = report.extraction.liability_cap
    assert isinstance(field, Unknown)
    assert field.reason is UnknownReason.MALFORMED
    assert report.needs_review

    # Everything else survived.
    assert isinstance(report.extraction.counterparty, Known)
    assert report.verification["payment_terms_days"] is Verification.EXACT


def test_thousands_separators_are_accepted_where_the_reading_is_unambiguous(
    document: Document,
) -> None:
    quote = QUOTES["liability_cap"]
    start = document.text.index(quote)
    grouped: dict[str, Any] = {
        "liability_cap": {
            "status": "known",
            "value": {"amount": "2,000,000", "currency": "USD"},
            "quote": quote,
            "evidence": {"start": start, "end": start + len(quote)},
            "confidence": 0.95,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=grouped)))

    field = report.extraction.liability_cap
    assert isinstance(field, Known)
    assert field.value.amount == Decimal("2000000")


def test_an_amount_whose_convention_is_ambiguous_is_refused(document: Document) -> None:
    """`10.000,50` is ten thousand or ten depending on the reader, so it is not guessed at."""
    ambiguous = {
        "liability_cap": {
            "status": "known",
            "value": {"amount": "10.000,50", "currency": "EUR"},
            "quote": "USD 2,000,000",
            "evidence": {"start": 0, "end": 13},
            "confidence": 0.95,
        }
    }
    report = extract(document, ScriptedProvider(model_output(document, overrides=ambiguous)))
    assert report.verification["liability_cap"] is Verification.MALFORMED


def test_a_field_absent_from_the_model_output_is_demoted_not_fatal(document: Document) -> None:
    payload = json.loads(model_output(document))
    del payload["governing_law"]

    report = extract(document, ScriptedProvider(json.dumps(payload)))

    assert report.verification["governing_law"] is Verification.MALFORMED
    field = report.extraction.governing_law
    assert isinstance(field, Unknown)
    assert field.note is not None and "absent" in field.note


# --- logging -----------------------------------------------------------------------------


def test_one_structured_record_is_logged_per_document(
    document: Document, caplog: pytest.LogCaptureFixture
) -> None:
    """A run over a corpus should be aggregatable without parsing prose out of a log file."""
    with caplog.at_level(logging.INFO, logger="policygate.extraction"):
        extract(document, ScriptedProvider(model_output(document)))

    records = [json.loads(record.message) for record in caplog.records]
    assert len(records) == 1

    entry = records[0]
    assert entry["event"] == "extraction.complete"
    assert entry["source_name"] == "01-northwind-logistics.pdf"
    assert entry["provider"] == "scripted"
    assert entry["input_tokens"] == 1200
    assert entry["output_tokens"] == 310
    assert entry["verification"]["counterparty"] == "exact"
    assert entry["needs_review"] is False
