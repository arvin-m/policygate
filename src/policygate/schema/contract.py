"""The frozen set of contract terms the pipeline extracts."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, WithJsonSchema

from policygate.schema.fields import Field

DecimalAmount = Annotated[Decimal, WithJsonSchema({"type": "string"})]
"""A decimal carried as a JSON string."""


class Money(BaseModel):
    """An amount with its currency.

    Currency is carried alongside the amount rather than assumed, because a liability cap of
    1,000,000 means different things per jurisdiction and a policy threshold compared across
    currencies is a wrong answer that looks like a right one.
    """

    model_config = ConfigDict(frozen=True)

    amount: DecimalAmount
    currency: str


class ContractExtraction(BaseModel):
    """Terms extracted from a single contract document.

    Every member is a `Field`, so each one is either evidenced or explicitly unknown. Adding a
    plain-typed member here would create a term that cannot be traced back to the document.
    """

    model_config = ConfigDict(frozen=True)

    counterparty: Field[str]
    effective_date: Field[date]
    termination_date: Field[date]
    payment_terms_days: Field[int]
    governing_law: Field[str]
    auto_renewal: Field[bool]
    liability_cap: Field[Money]
    data_processing_clause: Field[bool]


class FieldKind(StrEnum):
    """The comparison behaviour a field supports."""

    TEXT = "text"
    INTEGER = "integer"
    DATE = "date"
    BOOLEAN = "boolean"
    MONEY = "money"


FIELD_KINDS: Mapping[str, FieldKind] = {
    "counterparty": FieldKind.TEXT,
    "effective_date": FieldKind.DATE,
    "termination_date": FieldKind.DATE,
    "payment_terms_days": FieldKind.INTEGER,
    "governing_law": FieldKind.TEXT,
    "auto_renewal": FieldKind.BOOLEAN,
    "liability_cap": FieldKind.MONEY,
    "data_processing_clause": FieldKind.BOOLEAN,
}


def _forbid_extra_properties(node: Any) -> Any:
    """Set `additionalProperties: false` on every object in the schema."""
    if isinstance(node, dict):
        updated = {key: _forbid_extra_properties(value) for key, value in node.items()}
        if updated.get("type") == "object":
            updated["additionalProperties"] = False
        return updated
    if isinstance(node, list):
        return [_forbid_extra_properties(item) for item in node]
    return node


def extraction_json_schema() -> dict[str, Any]:
    """The schema handed to a constrained decoder as the required output shape."""
    schema: dict[str, Any] = _forbid_extra_properties(ContractExtraction.model_json_schema())
    return schema
