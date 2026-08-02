from conftest import money, quoted
from policygate.parsing import Document
from policygate.policy import ClauseIndex, Evaluation, Outcome, PolicyPack, evaluate
from policygate.schema import ContractExtraction, UnknownReason, unknown

type Case = tuple[Document, ContractExtraction]


def outcomes(evaluation: Evaluation) -> dict[str, Outcome]:
    return {finding.rule_id: finding.outcome for finding in evaluation.findings}


def test_a_compliant_contract_passes_every_rule(
    northwind: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    document, extraction = northwind
    evaluation = evaluate(extraction, document, standard_pack, clauses)

    assert evaluation.outcome is Outcome.PASS
    assert set(outcomes(evaluation).values()) == {Outcome.PASS}


def test_evaluation_is_repeatable(
    beacon: Case, conservative_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """Same document plus same pack must give byte-identical findings, every time."""
    document, extraction = beacon
    first = evaluate(extraction, document, conservative_pack, clauses)
    second = evaluate(extraction, document, conservative_pack, clauses)

    assert first.model_dump_json() == second.model_dump_json()


def test_the_two_packs_disagree_about_the_same_document(
    beacon: Case, standard_pack: PolicyPack, conservative_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """Onboarding a stricter client changes a file, not the engine."""
    document, extraction = beacon
    standard = evaluate(extraction, document, standard_pack, clauses)
    conservative = evaluate(extraction, document, conservative_pack, clauses)

    assert standard.outcome is Outcome.REVIEW
    assert conservative.outcome is Outcome.FAIL

    # 45 day terms sit inside the baseline limit of 60 and outside the tightened limit of 30.
    assert outcomes(standard)["payment-terms-within-limit"] is Outcome.PASS
    assert outcomes(conservative)["payment-terms-within-limit"] is Outcome.FAIL


def test_an_unknown_field_follows_the_rule_that_declared_it(
    beacon: Case, standard_pack: PolicyPack, conservative_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """The same missing liability cap routes to a person or to a failure, as the pack chose."""
    document, extraction = beacon
    standard = evaluate(extraction, document, standard_pack, clauses)
    conservative = evaluate(extraction, document, conservative_pack, clauses)

    assert outcomes(standard)["liability-cap-present-and-adequate"] is Outcome.REVIEW
    assert outcomes(conservative)["liability-cap-present-and-adequate"] is Outcome.FAIL


def test_an_unknown_is_never_silently_a_pass(
    beacon: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    document, extraction = beacon
    evaluation = evaluate(extraction, document, standard_pack, clauses)
    finding = next(
        f for f in evaluation.findings if f.rule_id == "liability-cap-present-and-adequate"
    )

    assert finding.outcome is not Outcome.PASS
    assert "cannot decide" in finding.reason
    assert finding.evidence[0].unknown_reason is UnknownReason.ABSENT


def test_a_finding_traces_all_the_way_back_to_the_document_text(
    northwind: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """rule -> field value -> evidence span -> document text, plus the clause it enforces."""
    document, extraction = northwind
    evaluation = evaluate(extraction, document, standard_pack, clauses)
    finding = next(f for f in evaluation.findings if f.rule_id == "payment-terms-within-limit")

    evidence = finding.evidence[0]
    assert evidence.field == "payment_terms_days"
    assert evidence.rendered_value == "30"
    assert evidence.span is not None
    assert evidence.quote == "thirty (30) days"
    assert document.text[evidence.span.start : evidence.span.end] == evidence.quote

    assert finding.clause.clause_id == "fin.payment-terms"
    assert "payment" in finding.clause.text.lower()


def test_a_pinned_clause_and_a_retrieved_clause_are_distinguishable(
    northwind: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """A reader should be able to tell an author's assertion from a scoring function's guess."""
    document, extraction = northwind
    evaluation = evaluate(extraction, document, standard_pack, clauses)
    citations = {f.rule_id: f.clause for f in evaluation.findings}

    pinned = citations["payment-terms-within-limit"]
    assert pinned.resolved_by == "pinned"
    assert pinned.score is None

    retrieved = citations["data-processing-terms-incorporated"]
    assert retrieved.resolved_by == "retrieved"
    assert retrieved.clause_id == "dp.processing-terms"
    assert retrieved.score is not None and retrieved.score > 0


def test_a_liability_cap_in_an_uncovered_currency_cannot_be_decided(
    northwind: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """Converting would mean inventing a rate, so the rule declines rather than guesses."""
    document, extraction = northwind
    in_yen = extraction.model_copy(
        update={"liability_cap": quoted(document, "USD 2,000,000", money("300000000", "JPY"))}
    )

    evaluation = evaluate(in_yen, document, standard_pack, clauses)
    finding = next(
        f for f in evaluation.findings if f.rule_id == "liability-cap-present-and-adequate"
    )

    assert finding.outcome is Outcome.REVIEW
    assert "JPY" in finding.reason


def test_a_contradicted_end_date_on_a_renewing_agreement_is_a_violation(
    northwind: Case, conservative_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """`exists` is how a pack makes absence a definite failure rather than an open question."""
    document, extraction = northwind
    broken = extraction.model_copy(
        update={
            "auto_renewal": quoted(document, "shall not renew automatically", True),
            "termination_date": unknown(UnknownReason.CONTRADICTORY),
        }
    )

    evaluation = evaluate(broken, document, conservative_pack, clauses)
    assert outcomes(evaluation)["renewal-has-a-tracked-end-date"] is Outcome.FAIL
    assert outcomes(evaluation)["automatic-renewal-prohibited"] is Outcome.FAIL

    # `exists` is decidable here, so this reports a definite violation rather than unknown.
    assert outcomes(evaluation)["termination-date-established"] is Outcome.FAIL


def test_the_worst_outcome_wins(
    beacon: Case, conservative_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    document, extraction = beacon
    evaluation = evaluate(extraction, document, conservative_pack, clauses)

    assert Outcome.PASS in outcomes(evaluation).values()
    assert evaluation.outcome is Outcome.FAIL


def test_the_evaluation_records_which_pack_version_produced_it(
    northwind: Case, standard_pack: PolicyPack, clauses: ClauseIndex
) -> None:
    """A finding is only reproducible if the pack that produced it can be identified."""
    document, extraction = northwind
    evaluation = evaluate(extraction, document, standard_pack, clauses)

    assert evaluation.pack_id == "standard"
    assert evaluation.pack_version == "1.0.0"
    assert evaluation.document_checksum == document.checksum
