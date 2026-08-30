"""What travels through the pipeline, and the key that makes reprocessing safe."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict

from policygate.extraction.pipeline import ExtractionReport
from policygate.parsing.document import Document
from policygate.policy.finding import Evaluation, Outcome

SUPPORTED_SUFFIXES = frozenset({".pdf", ".docx", ".txt"})


class InboundDocument(BaseModel):
    """A file a source produced, before anything has been read out of it."""

    model_config = ConfigDict(frozen=True)

    source_name: str
    origin: str
    filename: str
    content: bytes
    received_at: datetime


def idempotency_key(document_checksum: str, pack_id: str, pack_version: str) -> str:
    """Identify a judgement: this document, under this policy."""
    digest = hashlib.sha256()
    for part in (document_checksum, pack_id, pack_version):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


class ProcessingResult(BaseModel):
    """Everything one document produced, and the thread tying it to its log lines."""

    model_config = ConfigDict(frozen=True)

    correlation_id: str
    idempotency_key: str
    inbound: InboundDocument
    document: Document
    report: ExtractionReport
    evaluation: Evaluation

    @property
    def outcome(self) -> Outcome:
        return self.evaluation.outcome

    @property
    def needs_review(self) -> bool:
        """Whether a person has to look before this leaves the system."""
        return self.report.needs_review or self.evaluation.outcome is Outcome.REVIEW


def now_utc() -> datetime:
    """Timestamps are UTC and timezone-aware everywhere."""
    return datetime.now(UTC)
