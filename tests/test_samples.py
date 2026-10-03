"""The corpus has to keep containing the cases the pipeline is supposed to be hard about."""

from pathlib import Path

import pytest

from conftest import CONTRACTS
from policygate.extraction import extract
from policygate.parsing import parse
from policygate.providers import FixtureStore, RecordedProvider
from policygate.providers.base import FixtureMissError

FIXTURES = CONTRACTS.parent.parent / "fixtures" / "model"


def test_the_corpus_is_large_enough_to_be_worth_measuring(contract_paths: list[Path]) -> None:
    assert len(contract_paths) >= 6


def test_every_sample_is_labelled_synthetic(contract_paths: list[Path]) -> None:
    for path in contract_paths:
        assert "SYNTHETIC SAMPLE" in parse(path).text, path.name


def test_a_sample_states_its_termination_date_twice_with_different_values() -> None:
    text = parse(CONTRACTS / "03-corvus-systems.pdf").text
    assert "until 31 January 2028" in text
    assert "expires on 31 December 2027" in text


def test_a_sample_carries_a_date_that_is_ambiguous_between_conventions() -> None:
    """03/04/2025 is 3 April or 4 March depending on the reader, and the document does not say."""
    text = parse(CONTRACTS / "04-meridian-data.txt").text
    assert "commences on 03/04/2025" in text


def test_a_sample_omits_the_liability_cap_entirely() -> None:
    text = parse(CONTRACTS / "02-beacon-analytics.docx").text
    assert "liability" not in text.lower()


def test_a_sample_states_that_no_data_processing_terms_apply() -> None:
    """Distinct from a document that is merely silent, and a rule may treat the two differently."""
    text = parse(CONTRACTS / "03-corvus-systems.pdf").text
    assert "no data processing terms are therefore required" in text


def test_the_corpus_spans_several_currencies_and_jurisdictions(contract_paths: list[Path]) -> None:
    corpus = "\n".join(parse(p).text for p in contract_paths)
    for currency in ("USD", "EUR", "GBP", "SEK"):
        assert currency in corpus
    for jurisdiction in ("New York", "Massachusetts", "Belgian", "Germany", "England", "Sweden"):
        assert jurisdiction in corpus


def test_every_sample_has_a_recorded_response_for_the_current_request(
    contract_paths: list[Path],
) -> None:
    """A change to the schema or prompt that orphans the recorded responses fails here."""
    provider = RecordedProvider(FixtureStore(FIXTURES))
    for path in contract_paths:
        try:
            extract(parse(path), provider)
        except FixtureMissError as exc:
            pytest.fail(f"{path.name}: {exc}")
