"""Checking that a field's evidence is real."""

from __future__ import annotations

from enum import StrEnum

from policygate.parsing.document import Document
from policygate.schema import Known, Span, Unknown, UnknownReason, unknown

CONFIDENCE_FLOOR = 0.55
"""Below this, a value is treated as not extracted."""


class Verification(StrEnum):
    EXACT = "exact"
    """The quote appears at exactly the offsets given."""

    RELOCATED = "relocated"
    """The quote is in the document, but not where the model said. The span was corrected."""

    UNVERIFIED = "unverified"
    """The quote does not appear in the document. The field was demoted."""

    LOW_CONFIDENCE = "low_confidence"
    """The value was self-reported below the floor. The field was demoted."""

    EMPTY_QUOTE = "empty_quote"
    """A value arrived with no supporting text at all. The field was demoted."""

    MALFORMED = "malformed"
    """The value was in a shape the field cannot hold. The field was demoted."""

    ABSENT = "absent"
    """The model reported the field as unknown. Nothing to verify."""


def _relocate(document: Document, quote: str, near: int) -> Span | None:
    """Find the occurrence of `quote` closest to where the model thought it was."""
    starts: list[int] = []
    index = document.text.find(quote)
    while index != -1:
        starts.append(index)
        index = document.text.find(quote, index + 1)

    if not starts:
        return None

    best = min(starts, key=lambda start: (abs(start - near), start))
    return Span(start=best, end=best + len(quote))


def verify_field[V](
    field: Known[V] | Unknown,
    document: Document,
    confidence_floor: float = CONFIDENCE_FLOOR,
) -> tuple[Known[V] | Unknown, Verification]:
    """Return the field as it should be stored, and what had to happen to it."""
    if not isinstance(field, Known):
        return field, Verification.ABSENT

    if not field.quote.strip():
        return (
            unknown(UnknownReason.UNVERIFIED_SPAN, note="value arrived with no supporting quote"),
            Verification.EMPTY_QUOTE,
        )

    if field.confidence < confidence_floor:
        return (
            unknown(
                UnknownReason.LOW_CONFIDENCE,
                note=f"confidence {field.confidence:.2f} is below the floor of {confidence_floor}",
            ),
            Verification.LOW_CONFIDENCE,
        )

    if document.contains(field.evidence, field.quote):
        return field, Verification.EXACT

    relocated = _relocate(document, field.quote, near=field.evidence.start)
    if relocated is not None:
        return field.model_copy(update={"evidence": relocated}), Verification.RELOCATED

    return (
        unknown(
            UnknownReason.UNVERIFIED_SPAN,
            note=f"quoted text is not present in the document: {field.quote[:80]!r}",
        ),
        Verification.UNVERIFIED,
    )
