"""Policy pack format, loading, and validation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from policygate.policy.finding import Severity
from policygate.schema.contract import FIELD_KINDS, FieldKind


class PolicyPackError(ValueError):
    """A pack could not be loaded. The message names the file and, where known, the rule."""


class Operator(StrEnum):
    EXISTS = "exists"
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    AT_MOST = "at_most"
    AT_LEAST = "at_least"
    BEFORE = "before"
    AFTER = "after"
    ONE_OF = "one_of"
    CONTAINS = "contains"


OPERATORS_BY_KIND: dict[FieldKind, frozenset[Operator]] = {
    FieldKind.TEXT: frozenset(
        {Operator.EXISTS, Operator.EQUALS, Operator.NOT_EQUALS, Operator.ONE_OF, Operator.CONTAINS}
    ),
    FieldKind.INTEGER: frozenset(
        {Operator.EXISTS, Operator.EQUALS, Operator.NOT_EQUALS, Operator.AT_MOST, Operator.AT_LEAST}
    ),
    FieldKind.DATE: frozenset(
        {Operator.EXISTS, Operator.EQUALS, Operator.NOT_EQUALS, Operator.BEFORE, Operator.AFTER}
    ),
    FieldKind.BOOLEAN: frozenset({Operator.EXISTS, Operator.EQUALS, Operator.NOT_EQUALS}),
    FieldKind.MONEY: frozenset({Operator.EXISTS, Operator.AT_MOST, Operator.AT_LEAST}),
}


class Comparison(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    field: str
    op: Operator
    value: Any = None


class AllOf(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    all_of: tuple[Condition, ...]


class AnyOf(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    any_of: tuple[Condition, ...]


type Condition = Comparison | AllOf | AnyOf


class UnknownBehaviour(StrEnum):
    """What a rule does when it cannot see a value it needs."""

    PASS = "pass"
    FAIL = "fail"
    REVIEW = "review"


class Rule(BaseModel):
    """One policy check."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    description: str
    severity: Severity
    clause: str
    when: Condition
    unknown: UnknownBehaviour
    on_violation: Literal["fail", "review"] = "fail"


class PolicyPack(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    version: str
    description: str
    rules: tuple[Rule, ...]


def fields_used_by(condition: Condition) -> set[str]:
    if isinstance(condition, Comparison):
        return {condition.field}
    branches = condition.all_of if isinstance(condition, AllOf) else condition.any_of
    return {name for branch in branches for name in fields_used_by(branch)}


def _fail(source: str, rule_id: str | None, message: str) -> PolicyPackError:
    where = f"{source}, rule {rule_id!r}" if rule_id else source
    return PolicyPackError(f"{where}: {message}")


def _check_value_shape(source: str, rule_id: str, kind: FieldKind, comparison: Comparison) -> None:
    op, value = comparison.op, comparison.value

    if op is Operator.EXISTS:
        if value is not None:
            raise _fail(
                source, rule_id, f"operator 'exists' on {comparison.field!r} takes no value"
            )
        return

    if value is None:
        raise _fail(source, rule_id, f"operator {op.value!r} on {comparison.field!r} needs a value")

    if kind is FieldKind.MONEY:
        if not isinstance(value, dict) or not value:
            raise _fail(
                source,
                rule_id,
                f"{comparison.field!r} is money, so {op.value!r} needs a mapping of currency to "
                f"amount, for example {{USD: 1000000}}",
            )
        for currency, amount in value.items():
            if not isinstance(currency, str):
                raise _fail(source, rule_id, f"currency key {currency!r} must be a string")
            try:
                Decimal(str(amount))
            except InvalidOperation:
                raise _fail(
                    source, rule_id, f"amount {amount!r} for {currency} is not a number"
                ) from None
        return

    if kind is FieldKind.DATE:
        try:
            date.fromisoformat(str(value))
        except ValueError:
            raise _fail(source, rule_id, f"{value!r} is not an ISO date (YYYY-MM-DD)") from None
        return

    if kind is FieldKind.BOOLEAN and not isinstance(value, bool):
        raise _fail(
            source, rule_id, f"{comparison.field!r} is boolean, so {value!r} must be true or false"
        )

    if kind is FieldKind.INTEGER and not isinstance(value, int):
        raise _fail(
            source, rule_id, f"{comparison.field!r} is an integer, so {value!r} must be a number"
        )

    if kind is FieldKind.TEXT:
        if op is Operator.ONE_OF:
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise _fail(source, rule_id, "operator 'one_of' needs a list of strings")
        elif not isinstance(value, str):
            raise _fail(
                source, rule_id, f"{comparison.field!r} is text, so {value!r} must be a string"
            )


def _validate_condition(source: str, rule_id: str, condition: Condition) -> None:
    if isinstance(condition, Comparison):
        kind = FIELD_KINDS.get(condition.field)
        if kind is None:
            known = ", ".join(sorted(FIELD_KINDS))
            raise _fail(
                source, rule_id, f"unknown field {condition.field!r}. Available fields: {known}"
            )
        if condition.op not in OPERATORS_BY_KIND[kind]:
            allowed = ", ".join(sorted(op.value for op in OPERATORS_BY_KIND[kind]))
            raise _fail(
                source,
                rule_id,
                f"operator {condition.op.value!r} does not apply to {condition.field!r}, which is "
                f"{kind.value}. Allowed: {allowed}",
            )
        _check_value_shape(source, rule_id, kind, condition)
        return

    branches = condition.all_of if isinstance(condition, AllOf) else condition.any_of
    if not branches:
        raise _fail(source, rule_id, "a compound condition needs at least one branch")
    for branch in branches:
        _validate_condition(source, rule_id, branch)


def _require_unknown_behaviour(source: str, raw: dict[str, Any]) -> None:
    """Checked before Pydantic so the message names the omission instead of listing field errors."""
    for index, rule in enumerate(raw.get("rules") or []):
        if not isinstance(rule, dict):
            continue
        if "unknown" not in rule:
            rule_id = rule.get("id", f"#{index}")
            raise _fail(
                source,
                str(rule_id),
                "must declare 'unknown:' as one of pass, fail, or review. A rule has to say what "
                "it does when the value it checks could not be read; there is no safe default.",
            )


def load_pack(path: Path) -> PolicyPack:
    """Read and fully validate a pack. Every error a pack can contain is raised here."""
    source = path.name
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise _fail(source, None, "expected a mapping at the top level")

    _require_unknown_behaviour(source, raw)

    try:
        pack = PolicyPack.model_validate(raw)
    except ValidationError as error:
        raise _fail(source, None, f"invalid pack: {error}") from None

    seen: set[str] = set()
    for rule in pack.rules:
        if rule.id in seen:
            raise _fail(source, rule.id, "duplicate rule id")
        seen.add(rule.id)
        _validate_condition(source, rule.id, rule.when)

    return pack
