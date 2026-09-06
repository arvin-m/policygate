"""The shapes the JSON API returns."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from policygate.extraction.verify import Verification
from policygate.policy.finding import Finding, Outcome
from policygate.schema import ContractExtraction


class Health(BaseModel):
    """Whether this instance can serve, and what it is holding."""

    model_config = ConfigDict(frozen=True)

    status: str
    documents: int


class DocumentSummary(BaseModel):
    """One processed document, without its extraction payload."""

    model_config = ConfigDict(frozen=True)

    idempotency_key: str
    filename: str
    source: str
    outcome: Outcome
    needs_review: bool
    model: str
    """Which model produced the facts. Recorded per document because it can change."""

    pack: str
    """The policy that judged it, as `id@version`."""

    processed_at: str


class DocumentDetail(BaseModel):
    """One document with everything the pipeline concluded about it."""

    model_config = ConfigDict(frozen=True)

    idempotency_key: str
    correlation_id: str
    filename: str
    document_checksum: str
    outcome: Outcome
    needs_review: bool

    extraction: ContractExtraction
    """Every field: a value with its span, or an explicit unknown with a reason."""

    verification: dict[str, Verification]
    """What happened to each field's evidence: matched, relocated, or demoted."""

    findings: list[Finding]
    """One entry per rule that was evaluated, with the clause it enforces."""


class ReviewEntry(BaseModel):
    """A document held back from delivery because a person has to look at it."""

    model_config = ConfigDict(frozen=True)

    idempotency_key: str
    filename: str
    reason: str
    queued_at: str


class DeadLetterEntry(BaseModel):
    """A delivery that exhausted its retries or failed permanently."""

    model_config = ConfigDict(frozen=True)

    idempotency_key: str
    destination: str
    attempts: int
    failure: str
    reason: str
    failed_at: str
