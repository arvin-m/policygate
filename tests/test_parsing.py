import json
from pathlib import Path

import pytest

from conftest import CONTRACTS
from policygate.parsing import PAGE_BREAK, parse
from policygate.parsing.document import media_type_for
from policygate.schema import Span

CHECKSUMS = json.loads((CONTRACTS.parent / "checksums.json").read_text(encoding="utf-8"))


def test_every_sample_format_is_recognised(contract_paths: list[Path]) -> None:
    assert {media_type_for(p) for p in contract_paths} == {
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "text/plain",
    }


def test_an_unsupported_extension_is_refused() -> None:
    with pytest.raises(ValueError, match="unsupported document type"):
        media_type_for(Path("agreement.rtf"))


def test_parsing_is_repeatable(contract_paths: list[Path]) -> None:
    """Offsets recorded against one run must still be valid on the next."""
    for path in contract_paths:
        first, second = parse(path), parse(path)
        assert first.text == second.text
        assert first.checksum == second.checksum


def test_normalized_text_matches_the_committed_checksums(contract_paths: list[Path]) -> None:
    """Guards the whole corpus of evidence spans against a change in normalization."""
    for path in contract_paths:
        assert parse(path).checksum == CHECKSUMS[path.name], path.name


def test_a_span_slices_out_the_text_it_claims() -> None:
    document = parse(CONTRACTS / "01-northwind-logistics.pdf")
    quote = "shall not exceed USD 2,000,000"
    start = document.text.index(quote)
    span = Span(start=start, end=start + len(quote))

    assert document.quote(span) == quote
    assert document.contains(span, quote)


def test_a_span_past_the_end_of_the_document_is_refused() -> None:
    document = parse(CONTRACTS / "04-meridian-data.txt")
    span = Span(start=0, end=len(document.text) + 1)

    assert not document.contains(span, "anything")
    with pytest.raises(ValueError, match="exceeds document length"):
        document.quote(span)


def test_a_span_pointing_at_the_wrong_text_fails_verification() -> None:
    document = parse(CONTRACTS / "01-northwind-logistics.pdf")
    quote = "shall not exceed USD 2,000,000"
    start = document.text.index(quote)

    shifted = Span(start=start + 4, end=start + 4 + len(quote))
    assert not document.contains(shifted, quote)


def test_multi_page_documents_are_joined_with_a_page_break() -> None:
    document = parse(CONTRACTS / "06-vantage-cloud.pdf")
    assert document.page_count == 2
    assert PAGE_BREAK in document.text


def test_docx_tables_are_read() -> None:
    """Terms live in tables often enough that dropping them would look like a model failure."""
    document = parse(CONTRACTS / "05-halcyon-staffing.docx")
    assert "GBP 250,000" in document.text


def test_pdf_tables_are_read() -> None:
    document = parse(CONTRACTS / "06-vantage-cloud.pdf")
    assert "Liability cap | SEK 10,000,000" in document.text
