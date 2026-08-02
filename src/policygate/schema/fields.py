"""The extraction contract: a field is either known and evidenced, or explicitly unknown."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal, Self, TypeGuard

from pydantic import BaseModel, ConfigDict, Discriminator, model_validator


class Span(BaseModel):
    """A half-open character range into normalized document text."""

    model_config = ConfigDict(frozen=True)

    start: int
    end: int

    @model_validator(mode="after")
    def _check_ordering(self) -> Self:
        if self.start < 0:
            raise ValueError(f"span start must be non-negative, got {self.start}")
        if self.end <= self.start:
            raise ValueError(f"span end ({self.end}) must be greater than start ({self.start})")
        return self

    def slice(self, text: str) -> str:
        """Return the text this span points at."""
        return text[self.start : self.end]

    def is_within(self, text: str) -> bool:
        return self.end <= len(text)


class UnknownReason(StrEnum):
    """Why a field carries no value.

    The distinction is not cosmetic: a rule may reasonably pass a contract whose liability cap is
    ABSENT from an addendum while refusing to pass one whose cap could not be read, and the
    reviewer triaging a queue needs to know which of the two they are looking at.
    """

    ABSENT = "absent"
    """The document genuinely does not state this."""

    AMBIGUOUS = "ambiguous"
    """The document states it, but more than one reading is defensible."""

    CONTRADICTORY = "contradictory"
    """The document states it more than once, with conflicting values."""

    UNVERIFIED_SPAN = "unverified_span"
    """A value was proposed but its cited span did not match the document text."""

    MALFORMED = "malformed"
    """A value was proposed in a shape the field cannot hold."""

    LOW_CONFIDENCE = "low_confidence"
    """A value was proposed below the configured confidence floor."""


class Unknown(BaseModel):
    """An explicitly absent value.

    This exists so that "not present" is a value the pipeline carries rather than a hole in it.
    Modelling absence as `None` would make it indistinguishable from a field nobody looked at,
    and every downstream consumer would be free to coerce it to a pass by accident.
    """

    model_config = ConfigDict(frozen=True)

    # No default, so the discriminator lands in the schema's required list.
    status: Literal["unknown"]
    reason: UnknownReason
    note: str | None = None


class Known[V](BaseModel):
    """A value together with the document text that supports it."""

    model_config = ConfigDict(frozen=True)

    status: Literal["known"]
    value: V
    quote: str
    evidence: Span
    confidence: float

    @model_validator(mode="after")
    def _check_confidence(self) -> Self:
        # Enforced here rather than as a JSON Schema range, which decoders may ignore.
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be within [0.0, 1.0], got {self.confidence}")
        return self


type Field[V] = Annotated[Known[V] | Unknown, Discriminator("status")]
"""Either a known, evidenced value or an explicit unknown. There is no third state."""


def is_known[V](field: Known[V] | Unknown) -> TypeGuard[Known[V]]:
    """Narrowing guard, so a consumer that reads `.value` without checking fails type checking."""
    return isinstance(field, Known)


def unknown(reason: UnknownReason, note: str | None = None) -> Unknown:
    return Unknown(status="unknown", reason=reason, note=note)


def known[V](value: V, quote: str, evidence: Span, confidence: float) -> Known[V]:
    return Known[V](
        status="known", value=value, quote=quote, evidence=evidence, confidence=confidence
    )
