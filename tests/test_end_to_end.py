"""Document in, findings out, with the model boxed into one step in the middle."""

from __future__ import annotations

import json
from typing import Any

import pytest

from conftest import CONTRACTS, POLICIES
from policygate.extraction import extract
from policygate.parsing import Document, parse
from policygate.policy import ClauseIndex, Outcome, evaluate, load_clauses, load_pack
from policygate.schema import Known
from test_extraction import QUOTES, VALUES, ScriptedProvider


@pytest.fixture
def northwind_document() -> Document:
    return parse(CONTRACTS / "01-northwind-logistics.pdf")


def scripted_for(document: Document, overrides: dict[str, Any] | None = None) -> ScriptedProvider:
    payload: dict[str, Any] = {}
    for name, quote in QUOTES.items():
        start = document.text.index(quote)
        payload[name] = {
            "status": "known",
            "value": VALUES[name],
            "quote": quote,
            "evidence": {"start": start, "end": start + len(quote)},
            "confidence": 0.9,
        }
    payload.update(overrides or {})
    return ScriptedProvider(json.dumps(payload))


def test_a_compliant_document_passes_end_to_end(
    northwind_document: Document, clauses: ClauseIndex
) -> None:
    pack = load_pack(POLICIES / "packs" / "standard.yaml")
    report = extract(northwind_document, scripted_for(northwind_document))
    evaluation = evaluate(report.extraction, northwind_document, pack, clauses)

    assert evaluation.outcome is Outcome.PASS
    assert evaluation.document_checksum == report.document_checksum


def test_every_cited_span_still_slices_the_document_it_came_from(
    northwind_document: Document, clauses: ClauseIndex
) -> None:
    """The chain end to end: rule, value, span, and the document's own text."""
    pack = load_pack(POLICIES / "packs" / "standard.yaml")
    report = extract(northwind_document, scripted_for(northwind_document))
    evaluation = evaluate(report.extraction, northwind_document, pack, clauses)

    checked = 0
    for finding in evaluation.findings:
        for evidence in finding.evidence:
            if evidence.span is None:
                continue
            quoted = northwind_document.text[evidence.span.start : evidence.span.end]
            assert quoted == evidence.quote
            field = getattr(report.extraction, evidence.field)
            assert isinstance(field, Known)
            assert quoted == field.quote
            checked += 1

    assert checked, "no spans were checked, so this proved nothing"


def test_a_fabricated_quote_cannot_reach_a_passing_finding(
    northwind_document: Document, clauses: ClauseIndex
) -> None:
    """A cap the document never stated must not become an approval, however confident."""
    fabricated = {
        "liability_cap": {
            "status": "known",
            "value": {"amount": "99000000", "currency": "USD"},
            "quote": "liability shall be unlimited",
            "evidence": {"start": 0, "end": 28},
            "confidence": 1.0,
        }
    }
    pack = load_pack(POLICIES / "packs" / "standard.yaml")
    report = extract(northwind_document, scripted_for(northwind_document, fabricated))
    evaluation = evaluate(report.extraction, northwind_document, pack, clauses)

    outcome = next(
        finding.outcome
        for finding in evaluation.findings
        if finding.rule_id == "liability-cap-present-and-adequate"
    )
    assert outcome is Outcome.REVIEW
    assert evaluation.outcome is Outcome.REVIEW


def test_the_same_extraction_gates_differently_under_a_stricter_pack(
    clauses: ClauseIndex,
) -> None:
    """Extraction is a fact-finding step; the verdict belongs to whichever pack is loaded."""
    document = parse(CONTRACTS / "02-beacon-analytics.docx")

    # Only the liability cap is absent, so the packs differ on terms, not on missing data.
    stated: dict[str, tuple[str, Any]] = {
        "counterparty": ("Beacon Analytics LLC", "Beacon Analytics LLC"),
        "effective_date": ("1 July 2025", "2025-07-01"),
        "termination_date": ("30 June 2026", "2026-06-30"),
        "payment_terms_days": ("forty-five (45) days", 45),
        "governing_law": ("Commonwealth of\nMassachusetts", "Commonwealth of Massachusetts"),
        "auto_renewal": ("renews automatically", True),
        "data_processing_clause": ("acts as a processor", True),
    }

    payload: dict[str, Any] = {"liability_cap": {"status": "unknown", "reason": "absent"}}
    for name, (quote, value) in stated.items():
        start = document.text.index(quote)
        payload[name] = {
            "status": "known",
            "value": value,
            "quote": quote,
            "evidence": {"start": start, "end": start + len(quote)},
            "confidence": 0.9,
        }

    report = extract(document, ScriptedProvider(json.dumps(payload)))
    standard = evaluate(
        report.extraction, document, load_pack(POLICIES / "packs" / "standard.yaml"), clauses
    )
    conservative = evaluate(
        report.extraction, document, load_pack(POLICIES / "packs" / "conservative.yaml"), clauses
    )

    assert standard.outcome is Outcome.REVIEW
    assert conservative.outcome is Outcome.FAIL


def test_the_clause_index_is_never_consulted_before_the_verdict(
    northwind_document: Document,
) -> None:
    """Retrieval grounds the citation. A bad match degrades an explanation, never an outcome."""
    pack = load_pack(POLICIES / "packs" / "standard.yaml")
    report = extract(northwind_document, scripted_for(northwind_document))

    full = load_clauses(POLICIES / "clauses.yaml")
    verdicts = {
        finding.rule_id: finding.outcome
        for finding in evaluate(report.extraction, northwind_document, pack, full).findings
    }

    # Same documents and pack, corpus text replaced. If retrieval mattered, verdicts would move.
    scrambled = ClauseIndex(
        [clause.model_copy(update={"text": "unrelated wording"}) for clause in _clauses_of(full)]
    )
    rescored = {
        finding.rule_id: finding.outcome
        for finding in evaluate(report.extraction, northwind_document, pack, scrambled).findings
    }

    assert verdicts == rescored


def _clauses_of(index: ClauseIndex) -> list[Any]:
    return [index.get(clause_id) for clause_id in index.clause_ids]
