"""Scoring, and the label file it scores against."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from conftest import money
from policygate.evaluation import Judgement, LabelError, Results, Tally, judge, load_labels
from policygate.evaluation.labels import FieldLabel
from policygate.evaluation.metrics import normalize_text, values_match
from policygate.extraction import Verification
from policygate.schema import Known, Span, UnknownReason, unknown
from policygate.schema.contract import FieldKind
from policygate.schema.fields import known

LABELS = Path(__file__).resolve().parent.parent / "evaluation" / "labels.yaml"


def label(
    status: str = "known", value: Any = None, reason: UnknownReason | None = None
) -> FieldLabel:
    return FieldLabel(status=status, value=value, reason=reason)


def field(value: Any) -> Known[Any]:
    return known(value, "quoted text", Span(start=0, end=11), 0.9)


# --- the shipped labels ------------------------------------------------------------------


def test_the_shipped_labels_load_and_cover_every_field() -> None:
    labels = load_labels(LABELS)
    assert len(labels) == 6
    for name, document in labels.items():
        assert len(document.fields) == 8, name


def test_the_labels_carry_the_awkward_cases() -> None:
    """If these become plain values, the corpus has stopped measuring anything interesting."""
    labels = load_labels(LABELS)

    contradictory = labels["03-corvus-systems.pdf"].fields["termination_date"]
    assert contradictory.reason is UnknownReason.CONTRADICTORY

    ambiguous = labels["04-meridian-data.txt"].fields["effective_date"]
    assert ambiguous.reason is UnknownReason.AMBIGUOUS

    absent = labels["02-beacon-analytics.docx"].fields["liability_cap"]
    assert absent.reason is UnknownReason.ABSENT


def test_a_label_file_missing_a_field_is_refused(tmp_path: Path) -> None:
    """A silent hole would produce a precision figure over a corpus nobody knew was incomplete."""
    path = tmp_path / "labels.yaml"
    path.write_text(
        "documents:\n  a.pdf:\n    fields:\n      counterparty: {status: known, value: Acme}\n",
        encoding="utf-8",
    )
    with pytest.raises(LabelError, match="missing labels"):
        load_labels(path)


def test_a_label_for_a_field_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "labels.yaml"
    fields = "\n".join(
        f"      {name}: {{status: unknown, reason: absent}}"
        for name in (
            "counterparty",
            "effective_date",
            "termination_date",
            "payment_terms_days",
            "governing_law",
            "auto_renewal",
            "liability_cap",
            "data_processing_clause",
        )
    )
    path.write_text(
        f"documents:\n  a.pdf:\n    fields:\n{fields}\n"
        "      invented_field: {status: known, value: 1}\n",
        encoding="utf-8",
    )
    with pytest.raises(LabelError, match="unknown fields"):
        load_labels(path)


# --- value comparison --------------------------------------------------------------------


def test_text_comparison_folds_case_whitespace_and_trailing_punctuation() -> None:
    assert values_match(FieldKind.TEXT, "Acme Ltd.", "acme  ltd")
    assert values_match(
        FieldKind.TEXT, "Commonwealth of\nMassachusetts", "Commonwealth of Massachusetts"
    )


def test_text_comparison_does_not_fold_away_words() -> None:
    """A scorer that calls these equal cannot tell whether extraction is improving."""
    assert not values_match(FieldKind.TEXT, "New York", "State of New York")


def test_money_requires_both_amount_and_currency() -> None:
    cap = money("2000000", "USD")
    assert values_match(FieldKind.MONEY, cap, {"amount": "2000000", "currency": "USD"})
    assert not values_match(FieldKind.MONEY, cap, {"amount": "2000000", "currency": "EUR"})
    assert not values_match(FieldKind.MONEY, cap, {"amount": "2000001", "currency": "USD"})


def test_money_compares_numerically_not_textually() -> None:
    assert values_match(
        FieldKind.MONEY, money("2000000.00", "USD"), {"amount": "2000000", "currency": "USD"}
    )


def test_booleans_are_not_satisfied_by_truthy_integers() -> None:
    assert values_match(FieldKind.BOOLEAN, True, True)
    assert not values_match(FieldKind.INTEGER, True, 1)


def test_dates_compare_as_iso_strings() -> None:
    assert values_match(FieldKind.DATE, date(2024, 3, 15), "2024-03-15")
    assert not values_match(FieldKind.DATE, date(2024, 3, 14), "2024-03-15")


# --- judgements --------------------------------------------------------------------------


def test_a_matching_value_is_correct() -> None:
    assert judge(FieldKind.TEXT, field("Acme"), label(value="Acme")) is Judgement.CORRECT


def test_a_mismatched_value_is_wrong_not_missing() -> None:
    assert judge(FieldKind.TEXT, field("Acme"), label(value="Other")) is Judgement.WRONG_VALUE


def test_a_value_where_none_exists_is_a_fabrication() -> None:
    """The most costly failure in this domain, so it gets its own name and its own column."""
    verdict = judge(
        FieldKind.TEXT, field("Acme"), label(status="unknown", reason=UnknownReason.ABSENT)
    )
    assert verdict is Judgement.FABRICATED


def test_declining_where_a_value_existed_is_a_miss() -> None:
    verdict = judge(FieldKind.TEXT, unknown(UnknownReason.ABSENT), label(value="Acme"))
    assert verdict is Judgement.MISSED


def test_declining_where_declining_was_right_is_not_punished() -> None:
    verdict = judge(
        FieldKind.TEXT,
        unknown(UnknownReason.CONTRADICTORY),
        label(status="unknown", reason=UnknownReason.CONTRADICTORY),
    )
    assert verdict is Judgement.CORRECT_ABSTENTION


# --- metrics -----------------------------------------------------------------------------


def tally_of(*pairs: tuple[Judgement, Verification]) -> Tally:
    tally = Tally()
    for judgement, verification in pairs:
        tally.record(judgement, verification)
    return tally


def test_precision_counts_only_the_values_produced() -> None:
    tally = tally_of(
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.WRONG_VALUE, Verification.EXACT),
        (Judgement.CORRECT_ABSTENTION, Verification.ABSENT),
    )
    # Two answers, one right. The abstention is not a wrong answer.
    assert tally.precision == 0.5


def test_recall_counts_only_the_values_that_existed() -> None:
    tally = tally_of(
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.MISSED, Verification.ABSENT),
        (Judgement.CORRECT_ABSTENTION, Verification.ABSENT),
    )
    assert tally.recall == 0.5


def test_abstention_precision_separates_careful_from_lazy() -> None:
    """Both systems abstain half the time. Only one abstains on the right cases."""
    careful = tally_of(
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.CORRECT_ABSTENTION, Verification.ABSENT),
    )
    lazy = tally_of(
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.MISSED, Verification.ABSENT),
    )

    assert careful.abstention_rate == lazy.abstention_rate == 0.5
    assert careful.abstention_precision == 1.0
    assert lazy.abstention_precision == 0.0


def test_span_accuracy_counts_exact_against_relocated() -> None:
    tally = tally_of(
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.CORRECT, Verification.EXACT),
        (Judgement.CORRECT, Verification.RELOCATED),
        (Judgement.CORRECT_ABSTENTION, Verification.ABSENT),
    )
    assert tally.span_accuracy == pytest.approx(2 / 3)


def test_metrics_are_none_rather_than_zero_when_nothing_was_measured() -> None:
    """Zero would claim a measured failure where there was no measurement at all."""
    empty = Tally()
    assert empty.precision is None
    assert empty.recall is None
    assert empty.span_accuracy is None


def test_results_aggregate_per_field_and_overall() -> None:
    results = Results()
    results.record("counterparty", Judgement.CORRECT, Verification.EXACT)
    results.record("liability_cap", Judgement.FABRICATED, Verification.EXACT)

    assert results.overall.total == 2
    assert results.per_field["counterparty"].count(Judgement.CORRECT) == 1
    assert results.per_field["liability_cap"].count(Judgement.FABRICATED) == 1
    assert results.field_names == ["counterparty", "liability_cap"]


def test_normalization_leaves_meaningful_differences_alone() -> None:
    assert normalize_text("  Acme   Ltd. ") == "acme ltd"
    assert normalize_text("Germany") != normalize_text("German law")
