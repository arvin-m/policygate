"""Pack validation. Every error a pack can contain must surface at load, not at evaluation."""

from pathlib import Path

import pytest

from conftest import POLICIES
from policygate.policy import PolicyPack, PolicyPackError, load_pack

VALID_RULE = """
id: test
version: "1.0.0"
description: Fixture pack.
rules:
  - id: payment-terms
    description: Payment terms must be 30 days or fewer.
    severity: medium
    clause: fin.payment-terms
    when:
      field: payment_terms_days
      op: at_most
      value: 30
    unknown: review
"""


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "pack.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_the_shipped_packs_load(tmp_path: Path) -> None:
    for name in ("standard", "conservative"):
        pack = load_pack(POLICIES / "packs" / f"{name}.yaml")
        assert pack.id == name
        assert pack.rules


def test_a_rule_without_unknown_behaviour_is_refused(tmp_path: Path) -> None:
    """The single most consequential omission a pack author can make."""
    body = VALID_RULE.replace("    unknown: review\n", "")
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    message = str(error.value)
    assert "payment-terms" in message
    assert "unknown" in message
    assert "no safe default" in message


def test_an_unparseable_unknown_behaviour_is_refused(tmp_path: Path) -> None:
    body = VALID_RULE.replace("unknown: review", "unknown: maybe")
    with pytest.raises(PolicyPackError):
        load_pack(write(tmp_path, body))


def test_a_rule_naming_a_field_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    body = VALID_RULE.replace("field: payment_terms_days", "field: payment_terms")
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    # The message lists what the author could have meant, because a typo is the likely mistake.
    assert "payment_terms_days" in str(error.value)


def test_an_operator_that_does_not_apply_to_the_field_type_is_refused(tmp_path: Path) -> None:
    body = VALID_RULE.replace("op: at_most", "op: before")
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    assert "does not apply" in str(error.value)
    assert "integer" in str(error.value)


def test_a_money_threshold_must_be_given_per_currency(tmp_path: Path) -> None:
    body = VALID_RULE.replace(
        "      field: payment_terms_days\n      op: at_most\n      value: 30",
        "      field: liability_cap\n      op: at_least\n      value: 1000000",
    )
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    assert "currency" in str(error.value)


def test_a_malformed_date_literal_is_refused(tmp_path: Path) -> None:
    body = VALID_RULE.replace(
        "      field: payment_terms_days\n      op: at_most\n      value: 30",
        "      field: effective_date\n      op: after\n      value: 31/12/2024",
    )
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    assert "ISO date" in str(error.value)


def test_exists_takes_no_value(tmp_path: Path) -> None:
    body = VALID_RULE.replace("op: at_most", "op: exists")
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    assert "takes no value" in str(error.value)


def test_duplicate_rule_ids_are_refused(tmp_path: Path) -> None:
    body = VALID_RULE + VALID_RULE.split("rules:")[1]
    with pytest.raises(PolicyPackError) as error:
        load_pack(write(tmp_path, body))

    assert "duplicate" in str(error.value)


def test_an_unrecognised_key_is_refused(tmp_path: Path) -> None:
    """Silently ignoring a misspelled key would mean a rule that does not do what it says."""
    body = VALID_RULE.replace("    unknown: review", "    unknown: review\n    sevrity: high")
    with pytest.raises(PolicyPackError):
        load_pack(write(tmp_path, body))


def test_a_third_pack_needs_no_python_change(tmp_path: Path) -> None:
    """Onboarding a client is writing a file. This is the claim the format exists to support."""
    body = """
id: bespoke-client
version: "0.1.0"
description: A pack written without touching the codebase.
rules:
  - id: no-automatic-renewal
    description: Automatic renewal is prohibited outright.
    severity: critical
    clause: legal.auto-renewal
    when:
      field: auto_renewal
      op: equals
      value: false
    unknown: fail
  - id: governing-law-must-be-england
    description: Only English law is acceptable.
    severity: high
    clause: legal.governing-law
    when:
      all_of:
        - field: governing_law
          op: equals
          value: England and Wales
        - field: termination_date
          op: exists
    unknown: review
"""
    pack = load_pack(write(tmp_path, body))
    assert isinstance(pack, PolicyPack)
    assert [rule.id for rule in pack.rules] == [
        "no-automatic-renewal",
        "governing-law-must-be-england",
    ]
