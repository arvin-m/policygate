import pytest
from pydantic import ValidationError

from policygate.schema import Known, Span, Unknown, UnknownReason, is_known, unknown
from policygate.schema.fields import known

TEXT = "Payment is due within forty-five (45) days of receipt of a valid invoice."


def test_span_slices_the_text_it_points_at() -> None:
    span = Span(start=22, end=38)
    assert span.slice(TEXT) == "forty-five (45) "


def test_span_rejects_an_empty_or_reversed_range() -> None:
    with pytest.raises(ValidationError):
        Span(start=10, end=10)
    with pytest.raises(ValidationError):
        Span(start=10, end=4)


def test_span_rejects_a_negative_start() -> None:
    with pytest.raises(ValidationError):
        Span(start=-1, end=5)


def test_span_knows_when_it_runs_past_the_document() -> None:
    assert Span(start=0, end=len(TEXT)).is_within(TEXT)
    assert not Span(start=0, end=len(TEXT) + 1).is_within(TEXT)


def test_a_known_value_cannot_exist_without_evidence() -> None:
    with pytest.raises(ValidationError):
        Known[str](status="known", value="Acme Ltd", confidence=0.9)  # type: ignore[call-arg]


def test_confidence_outside_the_unit_interval_is_rejected() -> None:
    span = Span(start=0, end=7)
    for bad in (-0.01, 1.01):
        with pytest.raises(ValidationError):
            known("Payment", "Payment", span, bad)


def test_unknown_carries_a_reason() -> None:
    field = unknown(UnknownReason.ABSENT, note="no liability section")
    assert field.reason is UnknownReason.ABSENT
    assert not is_known(field)


def test_unknown_requires_a_reason() -> None:
    with pytest.raises(ValidationError):
        Unknown(status="unknown")  # type: ignore[call-arg]


def test_fields_are_immutable() -> None:
    field = known("Acme Ltd", "Acme Ltd", Span(start=0, end=7), 0.9)
    with pytest.raises(ValidationError):
        field.value = "Other Ltd"
