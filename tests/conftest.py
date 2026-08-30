import socket
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from policygate.parsing import Document, parse
from policygate.policy import ClauseIndex, PolicyPack, load_clauses, load_pack
from policygate.schema import ContractExtraction, Known, Money, Span, UnknownReason, unknown
from policygate.schema.fields import known

CONTRACTS = Path(__file__).resolve().parent.parent / "samples" / "contracts"

CREDENTIAL_VARS = ("ANTHROPIC_API_KEY", "OLLAMA_HOST", "POLICYGATE_MODEL_PROVIDER")


@pytest.fixture(autouse=True)
def offline_and_unauthenticated(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make "the suite runs offline with no credentials" enforced rather than asserted."""

    def refuse(*args: object, **kwargs: object) -> object:
        raise RuntimeError(
            "the test suite tried to reach the network. Tests must run offline: inject a "
            "transport or a fake client instead of reaching a real service."
        )

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)

    for name in CREDENTIAL_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def contract_paths() -> list[Path]:
    return sorted(p for p in CONTRACTS.iterdir() if p.suffix in {".pdf", ".docx", ".txt"})


def span(start: int = 0, end: int = 10) -> Span:
    return Span(start=start, end=end)


def sample_extraction() -> ContractExtraction:
    """A fully populated result with one deliberately unknown field."""
    return ContractExtraction(
        counterparty=known("Northwind Logistics Group Ltd.", "Northwind", span(0, 30), 0.95),
        effective_date=known(date(2024, 3, 15), "15 March 2024", span(30, 43), 0.91),
        termination_date=known(date(2027, 3, 14), "14 March 2027", span(43, 56), 0.88),
        payment_terms_days=known(30, "thirty (30) days", span(56, 70), 0.93),
        governing_law=known("State of New York", "State of New York", span(70, 87), 0.97),
        auto_renewal=known(False, "shall not renew", span(87, 99), 0.85),
        liability_cap=unknown(UnknownReason.ABSENT, note="no limitation of liability clause"),
        data_processing_clause=known(True, "Schedule C", span(99, 120), 0.9),
    )


def money(amount: str, currency: str) -> Money:
    return Money(amount=Decimal(amount), currency=currency)


POLICIES = Path(__file__).resolve().parent.parent / "policies"


@pytest.fixture
def clauses() -> ClauseIndex:
    return load_clauses(POLICIES / "clauses.yaml")


@pytest.fixture
def standard_pack() -> PolicyPack:
    return load_pack(POLICIES / "packs" / "standard.yaml")


@pytest.fixture
def conservative_pack() -> PolicyPack:
    return load_pack(POLICIES / "packs" / "conservative.yaml")


def quoted[V](document: Document, quote: str, value: V, confidence: float = 0.95) -> Known[V]:
    """Build a field whose span really does point at `quote` in `document`."""
    start = document.text.index(quote)
    return known(value, quote, Span(start=start, end=start + len(quote)), confidence)


@pytest.fixture
def northwind() -> tuple[Document, ContractExtraction]:
    """A contract that satisfies the baseline policy on every field."""
    document = parse(CONTRACTS / "01-northwind-logistics.pdf")
    extraction = ContractExtraction(
        counterparty=quoted(
            document, "Northwind Logistics Group Ltd.", "Northwind Logistics Group Ltd."
        ),
        effective_date=quoted(document, "15 March 2024", date(2024, 3, 15)),
        termination_date=quoted(document, "14 March 2027", date(2027, 3, 14)),
        payment_terms_days=quoted(document, "thirty (30) days", 30),
        governing_law=quoted(document, "State of New York", "State of New York"),
        auto_renewal=quoted(document, "shall not renew automatically", False),
        liability_cap=quoted(document, "USD 2,000,000", money("2000000", "USD")),
        data_processing_clause=quoted(
            document, "data processing terms set out in Schedule C", True
        ),
    )
    return document, extraction


@pytest.fixture
def beacon() -> tuple[Document, ContractExtraction]:
    """A contract with no liability clause at all, and terms the two packs disagree about."""
    document = parse(CONTRACTS / "02-beacon-analytics.docx")
    extraction = ContractExtraction(
        counterparty=quoted(document, "Beacon Analytics LLC", "Beacon Analytics LLC"),
        effective_date=quoted(document, "1 July 2025", date(2025, 7, 1)),
        termination_date=quoted(document, "30 June 2026", date(2026, 6, 30)),
        payment_terms_days=quoted(document, "forty-five (45) days", 45),
        governing_law=quoted(
            document, "Commonwealth of\nMassachusetts", "Commonwealth of Massachusetts"
        ),
        auto_renewal=quoted(document, "renews automatically", True),
        liability_cap=unknown(UnknownReason.ABSENT, note="no limitation of liability clause"),
        data_processing_clause=quoted(document, "acts as a processor", True),
    )
    return document, extraction
