"""Turning stored records into the handful of strings a template needs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from policygate.schema import ContractExtraction, Money
from policygate.schema.fields import is_known


@dataclass(frozen=True)
class FieldView:
    name: str
    label: str
    value: str
    quote: str | None
    start: int | None
    end: int | None
    confidence: float | None
    unknown_reason: str | None

    @property
    def is_known(self) -> bool:
        return self.unknown_reason is None


def render_value(value: Any) -> str:
    """A value as a person reads it, not as JSON writes it."""
    if isinstance(value, Money):
        return f"{value.currency} {value.amount:,}"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:,}"
    return str(value)


def humanise(name: str) -> str:
    return name.replace("_", " ")


def field_views(extraction: ContractExtraction) -> list[FieldView]:
    views: list[FieldView] = []

    for name in ContractExtraction.model_fields:
        field = getattr(extraction, name)
        if is_known(field):
            views.append(
                FieldView(
                    name=name,
                    label=humanise(name),
                    value=render_value(field.value),
                    quote=field.quote,
                    start=field.evidence.start,
                    end=field.evidence.end,
                    confidence=field.confidence,
                    unknown_reason=None,
                )
            )
        else:
            views.append(
                FieldView(
                    name=name,
                    label=humanise(name),
                    value="unknown",
                    quote=None,
                    start=None,
                    end=None,
                    confidence=None,
                    unknown_reason=field.reason.value,
                )
            )

    return views
