"""The extraction schema is the contract with the model, so its shape is asserted, not assumed."""

import json
from decimal import Decimal
from typing import Any

from conftest import money, sample_extraction, span
from policygate.schema import (
    ContractExtraction,
    Known,
    Money,
    Unknown,
    UnknownReason,
    extraction_json_schema,
)
from policygate.schema.fields import known

# Keywords a constrained decoder need not honour. An ignored bound is worse than none.
UNSUPPORTED_KEYWORDS = frozenset(
    {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "pattern"}
)


def walk(node: Any, path: str = "") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key in UNSUPPORTED_KEYWORDS:
                found.append((path, key))
            found.extend(walk(value, f"{path}/{key}"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(walk(value, f"{path}[{index}]"))
    return found


def test_schema_carries_no_constraint_a_decoder_may_ignore() -> None:
    assert walk(extraction_json_schema()) == []


def test_schema_has_no_recursive_reference() -> None:
    schema = extraction_json_schema()
    definitions = schema["$defs"]

    def refs_of(node: Any) -> set[str]:
        if isinstance(node, dict):
            found = {node["$ref"].split("/")[-1]} if "$ref" in node else set()
            for value in node.values():
                found |= refs_of(value)
            return found
        if isinstance(node, list):
            return set().union(*(refs_of(v) for v in node)) if node else set()
        return set()

    def reachable(name: str, seen: frozenset[str]) -> None:
        assert name not in seen, f"recursive definition through {name}"
        for child in refs_of(definitions[name]):
            reachable(child, seen | {name})

    for name in definitions:
        reachable(name, frozenset())


def test_every_field_declares_which_branch_of_the_union_it_is() -> None:
    """Without `status` in `required`, a decoder may emit an object matching neither branch."""
    schema = extraction_json_schema()
    branches = {
        name: definition
        for name, definition in schema["$defs"].items()
        if name.startswith("Known_") or name == "Unknown"
    }

    assert branches, "no union branches found; the schema shape changed"
    for name, definition in branches.items():
        assert "status" in definition["required"], name


def test_all_contract_fields_are_required() -> None:
    schema = extraction_json_schema()
    assert set(schema["required"]) == set(ContractExtraction.model_fields)


def test_every_object_forbids_properties_nobody_will_read() -> None:
    """Strict decoders require this before they will constrain an object at all."""
    schema = extraction_json_schema()

    objects = [schema] + [d for d in schema["$defs"].values() if d.get("type") == "object"]
    assert objects
    for definition in objects:
        assert definition["additionalProperties"] is False, definition.get("title")


def test_the_schema_uses_anyof_and_never_oneof() -> None:
    """The API rejects `oneOf` outright: "Schema type 'oneOf' is not supported"."""
    rendered = json.dumps(extraction_json_schema())

    assert "oneOf" not in rendered
    assert "anyOf" in rendered


def test_the_discriminator_annotation_is_dropped() -> None:
    """An OpenAPI extension, not JSON Schema. It constrains nothing a decoder could enforce."""
    assert "discriminator" not in json.dumps(extraction_json_schema())


def test_switching_oneof_to_anyof_loses_nothing() -> None:
    """Safe only because the branches are disjoint: `status` is a different const in each."""
    definitions = ContractExtraction.model_json_schema()["$defs"]
    branches = [name for name in definitions if name.startswith("Known_")] + ["Unknown"]

    statuses = [definitions[name]["properties"]["status"]["const"] for name in branches]
    known = [status for status in statuses if status == "known"]
    assert set(statuses) == {"known", "unknown"}
    assert len(known) == len(branches) - 1, "more than one branch could match a single value"


def test_the_constrained_schema_differs_from_the_model_only_by_decoder_shaping() -> None:
    """Keeps decoder-specific shaping visible instead of letting the two quietly diverge."""

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            cleaned = {
                key: strip(value)
                for key, value in node.items()
                if key not in {"additionalProperties", "discriminator"}
            }
            if "oneOf" in cleaned:
                cleaned["anyOf"] = cleaned.pop("oneOf")
            return cleaned
        if isinstance(node, list):
            return [strip(item) for item in node]
        return node

    assert strip(extraction_json_schema()) == strip(ContractExtraction.model_json_schema())


def test_money_amount_is_a_plain_string_in_the_schema() -> None:
    """Pydantic's default Decimal schema uses a negative lookahead many decoders cannot compile."""
    schema = extraction_json_schema()
    assert schema["$defs"]["Money"]["properties"]["amount"] == {"title": "Amount", "type": "string"}


def test_unknown_survives_a_json_round_trip_without_becoming_null() -> None:
    original = sample_extraction()
    payload = json.loads(original.model_dump_json())

    assert payload["liability_cap"] is not None
    assert payload["liability_cap"]["status"] == "unknown"
    assert payload["liability_cap"]["reason"] == "absent"

    restored = ContractExtraction.model_validate(payload)
    assert isinstance(restored.liability_cap, Unknown)
    assert restored.liability_cap.reason is UnknownReason.ABSENT
    assert restored == original


def test_known_fields_survive_a_json_round_trip() -> None:
    original = sample_extraction()
    restored = ContractExtraction.model_validate_json(original.model_dump_json())

    assert isinstance(restored.counterparty, Known)
    assert restored.counterparty.value == "Northwind Logistics Group Ltd."
    assert restored.counterparty.evidence.start == 0


def test_money_keeps_its_precision_through_json() -> None:
    field = known(money("10000000.55", "SEK"), "SEK 10,000,000.55", span(0, 20), 0.9)
    restored = Known[Money].model_validate_json(field.model_dump_json())
    assert restored.value.amount == Decimal("10000000.55")
    assert restored.value.currency == "SEK"
