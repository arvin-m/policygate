from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from policygate.schema import ContractExtraction, Money, Span, UnknownReason, unknown
from policygate.schema.fields import known

CONTRACTS = Path(__file__).resolve().parent.parent / "samples" / "contracts"


@pytest.fixture
def contract_paths() -> list[Path]:
    return sorted(p for p in CONTRACTS.iterdir() if p.suffix in {".pdf", ".docx", ".txt"})


def span(start: int = 0, end: int = 10) -> Span:
    return Span(start=start, end=end)


def sample_extraction() -> ContractExtraction:
    """A fully populated result with one deliberately unknown field."""
    return ContractExtraction(
        counterparty=known("Northwind Logistics Group Ltd.", span(0, 30), 0.95),
        effective_date=known(date(2024, 3, 15), span(30, 43), 0.91),
        termination_date=known(date(2027, 3, 14), span(43, 56), 0.88),
        payment_terms_days=known(30, span(56, 70), 0.93),
        governing_law=known("State of New York", span(70, 87), 0.97),
        auto_renewal=known(False, span(87, 99), 0.85),
        liability_cap=unknown(UnknownReason.ABSENT, note="no limitation of liability clause"),
        data_processing_clause=known(True, span(99, 120), 0.9),
    )


def money(amount: str, currency: str) -> Money:
    return Money(amount=Decimal(amount), currency=currency)
