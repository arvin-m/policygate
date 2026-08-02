"""Three-valued condition logic."""

from conftest import money, quoted
from policygate.parsing import Document
from policygate.policy import Verdict, evaluate_condition
from policygate.policy.pack import AllOf, AnyOf, Comparison, Operator
from policygate.schema import ContractExtraction, UnknownReason, unknown

type Case = tuple[Document, ContractExtraction]

TRUE = Comparison(field="payment_terms_days", op=Operator.AT_MOST, value=60)
FALSE = Comparison(field="payment_terms_days", op=Operator.AT_MOST, value=10)
UNREADABLE = Comparison(field="liability_cap", op=Operator.AT_LEAST, value={"USD": 1})


def without_cap(case: Case) -> ContractExtraction:
    _, extraction = case
    return extraction.model_copy(update={"liability_cap": unknown(UnknownReason.ABSENT)})


def test_a_known_value_compares_normally(northwind: Case) -> None:
    _, extraction = northwind
    assert evaluate_condition(TRUE, extraction).verdict is Verdict.TRUE
    assert evaluate_condition(FALSE, extraction).verdict is Verdict.FALSE


def test_an_unknown_value_makes_a_comparison_undecidable(northwind: Case) -> None:
    extraction = without_cap(northwind)
    result = evaluate_condition(UNREADABLE, extraction)

    assert result.verdict is Verdict.UNDECIDABLE
    assert result.reason == "liability_cap is unknown (absent)"


def test_exists_is_decidable_even_when_the_value_is_not(northwind: Case) -> None:
    """`exists` asks whether a value was found, which is always answerable."""
    extraction = without_cap(northwind)
    condition = Comparison(field="liability_cap", op=Operator.EXISTS)

    assert evaluate_condition(condition, extraction).verdict is Verdict.FALSE
    _, complete = northwind
    assert evaluate_condition(condition, complete).verdict is Verdict.TRUE


def test_a_conjunction_is_false_when_one_branch_is_definitely_false(northwind: Case) -> None:
    """A definite violation settles it: the document is out of policy either way."""
    extraction = without_cap(northwind)
    condition = AllOf(all_of=(FALSE, UNREADABLE))

    assert evaluate_condition(condition, extraction).verdict is Verdict.FALSE


def test_a_conjunction_is_undecidable_when_nothing_is_false_but_something_is_unreadable(
    northwind: Case,
) -> None:
    extraction = without_cap(northwind)
    condition = AllOf(all_of=(TRUE, UNREADABLE))

    assert evaluate_condition(condition, extraction).verdict is Verdict.UNDECIDABLE


def test_a_disjunction_is_true_when_one_branch_holds_despite_an_unreadable_one(
    northwind: Case,
) -> None:
    """A satisfied branch settles it, so an unreadable field costs nothing here."""
    extraction = without_cap(northwind)
    condition = AnyOf(any_of=(TRUE, UNREADABLE))

    assert evaluate_condition(condition, extraction).verdict is Verdict.TRUE


def test_a_disjunction_is_undecidable_when_the_only_hope_was_unreadable(northwind: Case) -> None:
    extraction = without_cap(northwind)
    condition = AnyOf(any_of=(FALSE, UNREADABLE))

    assert evaluate_condition(condition, extraction).verdict is Verdict.UNDECIDABLE


def test_nested_conditions_evaluate(northwind: Case) -> None:
    _, extraction = northwind
    condition = AllOf(all_of=(TRUE, AnyOf(any_of=(FALSE, TRUE))))

    assert evaluate_condition(condition, extraction).verdict is Verdict.TRUE


def test_a_currency_the_threshold_does_not_cover_is_undecidable(northwind: Case) -> None:
    document, extraction = northwind
    in_yen = extraction.model_copy(
        update={"liability_cap": quoted(document, "USD 2,000,000", money("300000000", "JPY"))}
    )
    condition = Comparison(
        field="liability_cap", op=Operator.AT_LEAST, value={"USD": 1000000, "EUR": 900000}
    )

    result = evaluate_condition(condition, in_yen)
    assert result.verdict is Verdict.UNDECIDABLE
    assert "EUR, USD" in result.reason
    assert "JPY" in result.reason


def test_text_comparison_is_case_insensitive_only_for_contains(northwind: Case) -> None:
    _, extraction = northwind
    contains = Comparison(field="governing_law", op=Operator.CONTAINS, value="NEW YORK")
    equals = Comparison(field="governing_law", op=Operator.EQUALS, value="state of new york")

    assert evaluate_condition(contains, extraction).verdict is Verdict.TRUE
    assert evaluate_condition(equals, extraction).verdict is Verdict.FALSE


def test_dates_compare_against_iso_literals(northwind: Case) -> None:
    _, extraction = northwind
    before = Comparison(field="effective_date", op=Operator.BEFORE, value="2025-01-01")
    after = Comparison(field="effective_date", op=Operator.AFTER, value="2025-01-01")

    assert evaluate_condition(before, extraction).verdict is Verdict.TRUE
    assert evaluate_condition(after, extraction).verdict is Verdict.FALSE
