"""Document in, verified facts out. No compliance decision is taken here."""

from __future__ import annotations

import json
import logging
import time
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, ValidationError

from policygate.extraction.prompt import build_prompt
from policygate.extraction.verify import CONFIDENCE_FLOOR, Verification, verify_field
from policygate.parsing.document import Document
from policygate.providers.base import ModelProvider, ModelRequest, ProviderError, TokenUsage
from policygate.schema import ContractExtraction, extraction_json_schema

logger = logging.getLogger("policygate.extraction")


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
    max_tokens: int = 4096,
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
        proposed = ContractExtraction.model_validate_json(response.content)
    except ValidationError as error:
        # The schema should make this impossible; if it happens the provider is not constraining.
        raise ExtractionError(
            f"{document.source_name}: model output did not satisfy the extraction schema. "
            f"This means the provider did not constrain decoding. {error}"
        ) from None

    verified: dict[str, object] = {}
    outcomes: dict[str, Verification] = {}

    for name in ContractExtraction.model_fields:
        field, outcome = verify_field(getattr(proposed, name), document, confidence_floor)
        verified[name] = field
        outcomes[name] = outcome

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
