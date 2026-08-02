"""Document in, verified facts out. No compliance decision is taken here."""

from __future__ import annotations

import json
import logging
import time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from policygate.extraction.prompt import build_prompt
from policygate.extraction.verify import CONFIDENCE_FLOOR, Verification, verify_field
from policygate.parsing.document import Document
from policygate.providers.base import ModelProvider, ModelRequest, ProviderError, TokenUsage
from policygate.schema import (
    ContractExtraction,
    Unknown,
    UnknownReason,
    extraction_json_schema,
    unknown,
)

logger = logging.getLogger("policygate.extraction")

_FIELD_ADAPTERS: dict[str, TypeAdapter[Any]] = {
    name: TypeAdapter(info.annotation) for name, info in ContractExtraction.model_fields.items()
}


def _field_or_malformed(name: str, payload: Any) -> Any:
    """Validate one field, or demote just that field."""
    if payload is None:
        return unknown(UnknownReason.MALFORMED, note=f"{name} was absent from the model output")

    try:
        return _FIELD_ADAPTERS[name].validate_python(payload)
    except ValidationError as error:
        first = error.errors()[0]
        return unknown(
            UnknownReason.MALFORMED,
            note=f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}",
        )


class ExtractionError(RuntimeError):
    """The model returned something that is not a valid extraction at all."""


class ExtractionReport(BaseModel):
    """The result plus what it cost and what had to be corrected to get it."""

    model_config = ConfigDict(frozen=True)

    source_name: str
    document_checksum: str
    model: str
    extraction: ContractExtraction
    verification: dict[str, Verification]
    usage: TokenUsage
    estimated_cost_usd: Decimal | None
    duration_ms: int

    @property
    def demoted_fields(self) -> tuple[str, ...]:
        """Fields that arrived with a value and left without one."""
        demoted = {
            Verification.UNVERIFIED,
            Verification.LOW_CONFIDENCE,
            Verification.EMPTY_QUOTE,
            Verification.MALFORMED,
        }
        return tuple(
            name for name, outcome in sorted(self.verification.items()) if outcome in demoted
        )

    @property
    def needs_review(self) -> bool:
        """Whether a person should look before this result is trusted."""
        return bool(self.demoted_fields)


def extract(
    document: Document,
    provider: ModelProvider,
    confidence_floor: float = CONFIDENCE_FLOOR,
    max_tokens: int = 8192,
) -> ExtractionReport:
    request = ModelRequest(
        prompt=build_prompt(document),
        json_schema=extraction_json_schema(),
        document_checksum=document.checksum,
        max_tokens=max_tokens,
    )

    started = time.perf_counter()
    response = provider.complete(request)
    duration_ms = int((time.perf_counter() - started) * 1000)

    try:
        payload = json.loads(response.content)
    except json.JSONDecodeError as error:
        # The schema should make this impossible; if it happens the provider is not constraining.
        raise ExtractionError(
            f"{document.source_name}: model output was not JSON at all. "
            f"This means the provider did not constrain decoding. {error}"
        ) from None

    if not isinstance(payload, dict):
        raise ExtractionError(
            f"{document.source_name}: model output was {type(payload).__name__}, not an object. "
            f"This means the provider did not constrain decoding."
        )

    verified: dict[str, object] = {}
    outcomes: dict[str, Verification] = {}

    for name in ContractExtraction.model_fields:
        proposed = _field_or_malformed(name, payload.get(name))
        field, outcome = verify_field(proposed, document, confidence_floor)
        verified[name] = field
        outcomes[name] = (
            Verification.MALFORMED
            if isinstance(proposed, Unknown) and proposed.reason is UnknownReason.MALFORMED
            else outcome
        )

    report = ExtractionReport(
        source_name=document.source_name,
        document_checksum=document.checksum,
        model=response.model,
        extraction=ContractExtraction.model_validate(verified),
        verification=outcomes,
        usage=response.usage,
        estimated_cost_usd=response.estimated_cost_usd,
        duration_ms=duration_ms,
    )

    _log(report, provider)
    return report


def _log(report: ExtractionReport, provider: ModelProvider) -> None:
    """One structured record per document."""
    logger.info(
        json.dumps(
            {
                "event": "extraction.complete",
                "source_name": report.source_name,
                "document_checksum": report.document_checksum,
                "provider": provider.name,
                "model": report.model,
                "duration_ms": report.duration_ms,
                "input_tokens": report.usage.input_tokens,
                "output_tokens": report.usage.output_tokens,
                "estimated_cost_usd": (
                    str(report.estimated_cost_usd)
                    if report.estimated_cost_usd is not None
                    else None
                ),
                "verification": {
                    name: outcome.value for name, outcome in report.verification.items()
                },
                "demoted_fields": list(report.demoted_fields),
                "needs_review": report.needs_review,
            },
            sort_keys=True,
        )
    )


__all__ = ["ExtractionError", "ExtractionReport", "ProviderError", "extract"]
