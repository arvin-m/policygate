"""Evaluating a condition against extracted fields."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum, auto
from typing import Any

from policygate.policy.pack import AllOf, AnyOf, Comparison, Condition, Operator
from policygate.schema import ContractExtraction, Money, is_known


class Verdict(StrEnum):
    TRUE = auto()
    FALSE = auto()
    UNDECIDABLE = auto()


@dataclass(frozen=True)
class ConditionResult:
    verdict: Verdict
    reason: str = ""


def render(value: Any) -> str:
    if isinstance(value, Money):
        return f"{value.currency} {value.amount:,}"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _compare_money(cap: Money, op: Operator, thresholds: dict[str, Any]) -> ConditionResult:
    if cap.currency not in thresholds:
        # Converting would mean inventing an exchange rate, so this declines instead.
        covered = ", ".join(sorted(thresholds))
        return ConditionResult(
            Verdict.UNDECIDABLE,
            f"threshold covers {covered} but the cap is in {cap.currency}",
        )

    threshold = Decimal(str(thresholds[cap.currency]))
    holds = cap.amount <= threshold if op is Operator.AT_MOST else cap.amount >= threshold
    return ConditionResult(Verdict.TRUE if holds else Verdict.FALSE)


def _compare(value: Any, op: Operator, expected: Any) -> ConditionResult:
    if isinstance(value, Money):
        return _compare_money(value, op, expected)

    if isinstance(value, date):
        expected = date.fromisoformat(str(expected))

    match op:
        case Operator.EQUALS:
            holds = value == expected
        case Operator.NOT_EQUALS:
            holds = value != expected
        case Operator.AT_MOST:
            holds = value <= expected
        case Operator.AT_LEAST:
            holds = value >= expected
        case Operator.BEFORE:
            holds = value < expected
        case Operator.AFTER:
            holds = value > expected
        case Operator.ONE_OF:
            holds = value in expected
        case Operator.CONTAINS:
            holds = str(expected).lower() in str(value).lower()
        case Operator.EXISTS:  # pragma: no cover - handled before dispatch
            holds = True

    return ConditionResult(Verdict.TRUE if holds else Verdict.FALSE)


def evaluate_condition(condition: Condition, extraction: ContractExtraction) -> ConditionResult:
    if isinstance(condition, Comparison):
        field = getattr(extraction, condition.field)

        if condition.op is Operator.EXISTS:
            return ConditionResult(Verdict.TRUE if is_known(field) else Verdict.FALSE)

        if not is_known(field):
            return ConditionResult(
                Verdict.UNDECIDABLE,
                f"{condition.field} is unknown ({field.reason.value})",
            )

        return _compare(field.value, condition.op, condition.value)

    if isinstance(condition, AllOf):
        results = [evaluate_condition(branch, extraction) for branch in condition.all_of]
        # A definitively violated branch settles the conjunction even if another cannot be read.
        if any(r.verdict is Verdict.FALSE for r in results):
            return ConditionResult(Verdict.FALSE)
        undecided = [r for r in results if r.verdict is Verdict.UNDECIDABLE]
        if undecided:
            return ConditionResult(Verdict.UNDECIDABLE, "; ".join(r.reason for r in undecided))
        return ConditionResult(Verdict.TRUE)

    results = [evaluate_condition(branch, extraction) for branch in condition.any_of]
    if any(r.verdict is Verdict.TRUE for r in results):
        return ConditionResult(Verdict.TRUE)
    undecided = [r for r in results if r.verdict is Verdict.UNDECIDABLE]
    if undecided:
        return ConditionResult(Verdict.UNDECIDABLE, "; ".join(r.reason for r in undecided))
    return ConditionResult(Verdict.FALSE)


__all__ = ["AnyOf", "ConditionResult", "Verdict", "evaluate_condition", "render"]
