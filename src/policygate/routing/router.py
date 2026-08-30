"""The pipeline as an integration: source in, decision stored, destinations delivered."""

from __future__ import annotations

import json
import logging
import random
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from policygate.extraction.pipeline import ExtractionError, extract
from policygate.parsing import parse_bytes
from policygate.policy.clauses import ClauseIndex
from policygate.policy.engine import evaluate
from policygate.policy.pack import PolicyPack
from policygate.providers.base import ModelProvider, ProviderError
from policygate.routing.destinations import (
    Destination,
    PermanentDeliveryError,
    TransientDeliveryError,
)
from policygate.routing.envelope import InboundDocument, ProcessingResult, idempotency_key
from policygate.routing.retry import RetryPolicy
from policygate.routing.sources import Source
from policygate.routing.store import Store

logger = logging.getLogger("policygate.routing")


@dataclass
class RunSummary:
    """What one pass over a source did."""

    processed: int = 0
    duplicates: int = 0
    review: int = 0
    delivered: int = 0
    dead_lettered: int = 0
    failed: list[str] = field(default_factory=list)
    """Documents that could not be processed at all, by origin."""


class Router:
    """Ties a source, the extraction pipeline, the policy engine, and destinations together."""

    def __init__(
        self,
        provider: ModelProvider,
        pack: PolicyPack,
        clauses: ClauseIndex,
        store: Store,
        destinations: Sequence[Destination] = (),
        retry_policy: RetryPolicy | None = None,
        rng: random.Random | None = None,
        sleep: Callable[[float], None] = time.sleep,
        correlation_ids: Callable[[], str] | None = None,
    ) -> None:
        self._provider = provider
        self._pack = pack
        self._clauses = clauses
        self._store = store
        self._destinations = tuple(destinations)
        self._retry = retry_policy or RetryPolicy()
        self._rng = rng or random.Random()
        self._sleep = sleep
        self._correlation_ids = correlation_ids or (lambda: uuid.uuid4().hex)

    def run(self, source: Source) -> RunSummary:
        summary = RunSummary()

        for inbound in source.poll():
            self._process_one(inbound, summary)

        return summary

    def _process_one(self, inbound: InboundDocument, summary: RunSummary) -> None:
        correlation_id = self._correlation_ids()

        try:
            document = parse_bytes(inbound.filename, inbound.content)
        except (ValueError, KeyError, OSError) as error:
            self._log(
                "document.unreadable",
                correlation_id,
                origin=inbound.origin,
                error=f"{type(error).__name__}: {error}",
            )
            summary.failed.append(inbound.origin)
            return

        key = idempotency_key(document.checksum, self._pack.id, self._pack.version)

        # Checked before extraction: the model call is the expensive part.
        if self._store.has(key):
            summary.duplicates += 1
            self._log("document.duplicate", correlation_id, key=key, origin=inbound.origin)
            self._deliver_all(key, summary, correlation_id)
            return

        try:
            report = extract(document, self._provider)
        except (ExtractionError, ProviderError) as error:
            self._log(
                "document.extraction_failed",
                correlation_id,
                origin=inbound.origin,
                error=f"{type(error).__name__}: {error}",
            )
            summary.failed.append(inbound.origin)
            return

        result = ProcessingResult(
            correlation_id=correlation_id,
            idempotency_key=key,
            inbound=inbound,
            document=document,
            report=report,
            evaluation=evaluate(report.extraction, document, self._pack, self._clauses),
        )

        self._store.record(result)
        summary.processed += 1
        self._log(
            "document.processed",
            correlation_id,
            key=key,
            origin=inbound.origin,
            outcome=result.outcome.value,
            needs_review=result.needs_review,
            demoted_fields=list(report.demoted_fields),
        )

        if result.needs_review:
            self._store.enqueue_review(key, self._review_reason(result))
            summary.review += 1
            self._log("document.queued_for_review", correlation_id, key=key)
            return

        self._deliver_all(key, summary, correlation_id)

    @staticmethod
    def _review_reason(result: ProcessingResult) -> str:
        reasons = []
        if result.report.needs_review:
            reasons.append(f"unreadable fields: {', '.join(result.report.demoted_fields)}")
        if result.evaluation.outcome.value == "review":
            undecided = [
                finding.rule_id
                for finding in result.evaluation.findings
                if finding.outcome.value == "review"
            ]
            reasons.append(f"rules routed to review: {', '.join(undecided)}")
        return "; ".join(reasons)

    def _deliver_all(self, key: str, summary: RunSummary, correlation_id: str) -> None:
        """Deliver a stored decision to every destination that has not already had it."""
        result = self._store.load_result(key)
        if result is None or result.needs_review:
            return

        for destination in self._destinations:
            if self._store.was_delivered(key, destination.name):
                self._log(
                    "delivery.skipped",
                    correlation_id,
                    key=key,
                    destination=destination.name,
                    decided_by=result.correlation_id,
                )
                continue

            if self._deliver(destination, result, correlation_id):
                summary.delivered += 1
            else:
                summary.dead_lettered += 1

    def _deliver(
        self, destination: Destination, result: ProcessingResult, correlation_id: str
    ) -> bool:
        """Attempt one delivery, retrying transient failures. Returns whether it succeeded."""
        last_error = ""
        failure = "transient"

        for attempt in range(self._retry.max_attempts):
            try:
                destination.deliver(result)
            except PermanentDeliveryError as error:
                # Not retried: a rejected payload is rejected the same way every time.
                self._log(
                    "delivery.permanent_failure",
                    correlation_id,
                    key=result.idempotency_key,
                    destination=destination.name,
                    attempt=attempt + 1,
                    error=str(error),
                )
                self._store.dead_letter(
                    result.idempotency_key, destination.name, attempt + 1, "permanent", str(error)
                )
                return False
            except TransientDeliveryError as error:
                last_error = str(error)
                remaining = self._retry.max_attempts - attempt - 1
                self._log(
                    "delivery.transient_failure",
                    correlation_id,
                    key=result.idempotency_key,
                    destination=destination.name,
                    attempt=attempt + 1,
                    remaining=remaining,
                    error=last_error,
                )
                if remaining:
                    self._sleep(self._retry.delay_for(attempt, self._rng))
                continue
            else:
                self._store.mark_delivered(result.idempotency_key, destination.name, attempt + 1)
                self._store.clear_dead_letter(result.idempotency_key, destination.name)
                self._log(
                    "delivery.succeeded",
                    correlation_id,
                    key=result.idempotency_key,
                    destination=destination.name,
                    attempts=attempt + 1,
                )
                return True

        self._store.dead_letter(
            result.idempotency_key,
            destination.name,
            self._retry.max_attempts,
            failure,
            last_error,
        )
        self._log(
            "delivery.exhausted",
            correlation_id,
            key=result.idempotency_key,
            destination=destination.name,
            attempts=self._retry.max_attempts,
            error=last_error,
        )
        return False

    def replay_dead_letters(self) -> RunSummary:
        """Re-attempt every unreplayed dead letter."""
        summary = RunSummary()
        destinations = {destination.name: destination for destination in self._destinations}

        for letter in self._store.dead_letters():
            destination = destinations.get(letter.destination)
            result = self._store.load_result(letter.idempotency_key)
            if destination is None or result is None:
                continue

            if self._deliver(destination, result, self._correlation_ids()):
                summary.delivered += 1
            else:
                summary.dead_lettered += 1

        return summary

    def _log(self, event: str, correlation_id: str, **fields: Any) -> None:
        """One JSON object per line, and the correlation id is never optional."""
        logger.info(json.dumps({"event": event, "correlation_id": correlation_id, **fields}))
