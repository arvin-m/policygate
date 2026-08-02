"""The gate."""

from __future__ import annotations

# Imported from the module, not the package: the decision path must not pull in readers.
from policygate.parsing.document import Document
from policygate.policy.clauses import ClauseIndex
from policygate.policy.conditions import Verdict, evaluate_condition, render
from policygate.policy.finding import (
    ClauseCitation,
    Evaluation,
    FieldEvidence,
    Finding,
    Outcome,
)
from policygate.policy.pack import PolicyPack, Rule, UnknownBehaviour, fields_used_by
from policygate.schema import ContractExtraction, is_known

_UNKNOWN_OUTCOMES = {
    UnknownBehaviour.PASS: Outcome.PASS,
    UnknownBehaviour.FAIL: Outcome.FAIL,
    UnknownBehaviour.REVIEW: Outcome.REVIEW,
}


def _evidence_for(
    field_name: str, extraction: ContractExtraction, document: Document
) -> FieldEvidence:
    field = getattr(extraction, field_name)

    if not is_known(field):
        return FieldEvidence(
            field=field_name,
            rendered_value="unknown",
            unknown_reason=field.reason,
        )

    # The quote is read back out of the document rather than carried alongside the value.
    quote = document.quote(field.evidence) if field.evidence.is_within(document.text) else None

    return FieldEvidence(
        field=field_name,
        rendered_value=render(field.value),
        span=field.evidence,
        quote=quote,
    )


def _cite(rule: Rule, clauses: ClauseIndex) -> ClauseCitation:
    pinned = clauses.get(rule.clause)
    if pinned is not None:
        return ClauseCitation(
            clause_id=pinned.id, title=pinned.title, text=pinned.text, resolved_by="pinned"
        )

    match = clauses.search(rule.clause)
    if match is None:
        raise ValueError(
            f"rule {rule.id!r} cites {rule.clause!r}, which is neither a clause id nor a query "
            f"matching any clause in the corpus"
        )

    clause, score = match
    return ClauseCitation(
        clause_id=clause.id,
        title=clause.title,
        text=clause.text,
        resolved_by="retrieved",
        score=round(score, 6),
    )


def evaluate(
    extraction: ContractExtraction,
    document: Document,
    pack: PolicyPack,
    clauses: ClauseIndex,
) -> Evaluation:
    findings: list[Finding] = []

    for rule in pack.rules:
        result = evaluate_condition(rule.when, extraction)

        match result.verdict:
            case Verdict.TRUE:
                outcome, reason = Outcome.PASS, "policy satisfied"
            case Verdict.FALSE:
                outcome = Outcome(rule.on_violation)
                reason = "policy not satisfied"
            case Verdict.UNDECIDABLE:
                outcome = _UNKNOWN_OUTCOMES[rule.unknown]
                reason = f"cannot decide: {result.reason}"

        findings.append(
            Finding(
                rule_id=rule.id,
                description=rule.description,
                severity=rule.severity,
                outcome=outcome,
                reason=reason,
                evidence=tuple(
                    _evidence_for(name, extraction, document)
                    for name in sorted(fields_used_by(rule.when))
                ),
                clause=_cite(rule, clauses),
            )
        )

    return Evaluation(
        pack_id=pack.id,
        pack_version=pack.version,
        document_checksum=document.checksum,
        findings=tuple(findings),
    )
