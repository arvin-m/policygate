"""What the gate produces: an outcome, the values it rested on, and the clause behind it."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from policygate.schema import Span, UnknownReason


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    REVIEW = "review"
    """Neither passed nor failed. A person has to look."""


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FieldEvidence(BaseModel):
    """One extracted value a finding depends on, with the document text behind it."""

    model_config = ConfigDict(frozen=True)

    field: str
    rendered_value: str
    span: Span | None = None
    quote: str | None = None
    unknown_reason: UnknownReason | None = None

    @property
    def is_known(self) -> bool:
        return self.unknown_reason is None


class ClauseCitation(BaseModel):
    """The policy text a rule enforces."""

    model_config = ConfigDict(frozen=True)

    clause_id: str
    title: str
    text: str
    resolved_by: str
    """`pinned` when the rule named a clause id, `retrieved` when the index chose it."""

    score: float | None = None


class Finding(BaseModel):
    """A single rule's verdict on a single document."""

    model_config = ConfigDict(frozen=True)

    rule_id: str
    description: str
    severity: Severity
    outcome: Outcome
    reason: str
    evidence: tuple[FieldEvidence, ...]
    clause: ClauseCitation


class Evaluation(BaseModel):
    """Every finding for one document under one pack."""

    model_config = ConfigDict(frozen=True)

    pack_id: str
    pack_version: str
    document_checksum: str
    findings: tuple[Finding, ...]

    @property
    def outcome(self) -> Outcome:
        """The worst outcome present."""
        outcomes = {finding.outcome for finding in self.findings}
        if Outcome.FAIL in outcomes:
            return Outcome.FAIL
        if Outcome.REVIEW in outcomes:
            return Outcome.REVIEW
        return Outcome.PASS
