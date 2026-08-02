"""Scoring an extraction against ground truth."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from policygate.evaluation.labels import FieldLabel
from policygate.extraction import Verification
from policygate.schema import Known, Money, Unknown
from policygate.schema.contract import FIELD_KINDS, FieldKind

_WHITESPACE = re.compile(r"\s+")


class Judgement(StrEnum):
    CORRECT = "correct"
    """A known value that matches the label."""

    WRONG_VALUE = "wrong_value"
    """A known value that does not match. The model answered, and answered incorrectly."""

    FABRICATED = "fabricated"
    """A value where the label says none exists. The most costly failure in this domain."""

    MISSED = "missed"
    """Declined where a value was there to be found. Cautious, but a gap."""

    CORRECT_ABSTENTION = "correct_abstention"
    """Declined where declining was right."""


def normalize_text(value: str) -> str:
    """Fold differences that are not differences: case, whitespace, trailing punctuation."""
    return _WHITESPACE.sub(" ", value).strip().strip(".,;:").casefold()


def values_match(kind: FieldKind, extracted: Any, labelled: Any) -> bool:
    if kind is FieldKind.MONEY:
        if not isinstance(extracted, Money) or not isinstance(labelled, dict):
            return False
        try:
            expected = Decimal(str(labelled["amount"]))
        except (InvalidOperation, KeyError):
            return False
        return extracted.amount == expected and extracted.currency == labelled.get("currency")

    if kind is FieldKind.BOOLEAN:
        return isinstance(extracted, bool) and extracted is bool(labelled)

    if kind is FieldKind.INTEGER:
        return (
            isinstance(extracted, int) and not isinstance(extracted, bool) and extracted == labelled
        )

    if kind is FieldKind.DATE:
        return str(extracted) == str(labelled)

    return normalize_text(str(extracted)) == normalize_text(str(labelled))


def judge(kind: FieldKind, extracted: Known[Any] | Unknown, label: FieldLabel) -> Judgement:
    if isinstance(extracted, Unknown):
        return Judgement.CORRECT_ABSTENTION if not label.is_known else Judgement.MISSED
    if not label.is_known:
        return Judgement.FABRICATED
    return (
        Judgement.CORRECT
        if values_match(kind, extracted.value, label.value)
        else Judgement.WRONG_VALUE
    )


@dataclass
class Tally:
    """Counts for one field across the corpus, or for the corpus as a whole."""

    judgements: dict[Judgement, int] = field(default_factory=dict)
    spans_exact: int = 0
    spans_relocated: int = 0

    def record(self, judgement: Judgement, verification: Verification) -> None:
        self.judgements[judgement] = self.judgements.get(judgement, 0) + 1
        if verification is Verification.EXACT:
            self.spans_exact += 1
        elif verification is Verification.RELOCATED:
            self.spans_relocated += 1

    def count(self, *judgements: Judgement) -> int:
        return sum(self.judgements.get(j, 0) for j in judgements)

    @property
    def total(self) -> int:
        return sum(self.judgements.values())

    @property
    def answered(self) -> int:
        """Times a value was produced, right or wrong."""
        return self.count(Judgement.CORRECT, Judgement.WRONG_VALUE, Judgement.FABRICATED)

    @property
    def available(self) -> int:
        """Times a value was there to be found."""
        return self.count(Judgement.CORRECT, Judgement.WRONG_VALUE, Judgement.MISSED)

    @property
    def precision(self) -> float | None:
        """Of the values produced, how many were right. None when nothing was produced."""
        return None if not self.answered else self.count(Judgement.CORRECT) / self.answered

    @property
    def recall(self) -> float | None:
        """Of the values available, how many were found and correct."""
        return None if not self.available else self.count(Judgement.CORRECT) / self.available

    @property
    def abstention_rate(self) -> float | None:
        return None if not self.total else (self.total - self.answered) / self.total

    @property
    def abstention_precision(self) -> float | None:
        """Of the times it declined, how often declining was right."""
        declined = self.count(Judgement.CORRECT_ABSTENTION, Judgement.MISSED)
        return None if not declined else self.count(Judgement.CORRECT_ABSTENTION) / declined

    @property
    def span_accuracy(self) -> float | None:
        """Of the values kept, how many cited offsets that were already right."""
        located = self.spans_exact + self.spans_relocated
        return None if not located else self.spans_exact / located


@dataclass
class Results:
    per_field: dict[str, Tally] = field(default_factory=dict)
    overall: Tally = field(default_factory=Tally)
    documents: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal | None = None

    def record(self, field_name: str, judgement: Judgement, verification: Verification) -> None:
        self.per_field.setdefault(field_name, Tally()).record(judgement, verification)
        self.overall.record(judgement, verification)

    @property
    def field_names(self) -> list[str]:
        return [name for name in FIELD_KINDS if name in self.per_field]
