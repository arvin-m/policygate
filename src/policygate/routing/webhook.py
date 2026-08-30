"""Outbound webhook delivery with a signed, replay-resistant request."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

import httpx

from policygate.routing.destinations import (
    PermanentDeliveryError,
    TransientDeliveryError,
)
from policygate.routing.envelope import ProcessingResult

SIGNATURE_HEADER = "X-PolicyGate-Signature"
SIGNATURE_VERSION = "v1"

DEFAULT_TOLERANCE_SECONDS = 300

# 408 and 429 mean "not now", not "not ever", so they retry rather than dead-letter.
RETRYABLE_STATUS = frozenset({408, 429})


def signature_payload(timestamp: int, body: bytes) -> bytes:
    """The bytes that actually get signed."""
    return f"{timestamp}.".encode() + body


def sign(secret: str, body: bytes, timestamp: int) -> str:
    digest = hmac.new(
        secret.encode("utf-8"), signature_payload(timestamp, body), hashlib.sha256
    ).hexdigest()
    return f"t={timestamp},{SIGNATURE_VERSION}={digest}"


def verify_signature(
    secret: str,
    body: bytes,
    header: str,
    now: int | None = None,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> bool:
    """Check a received signature. Constant time, and refuses anything past the tolerance."""
    parts = dict(
        piece.split("=", 1) for piece in header.split(",") if "=" in piece and piece.count("=") >= 1
    )
    raw_timestamp = parts.get("t")
    received = parts.get(SIGNATURE_VERSION)
    if raw_timestamp is None or received is None:
        return False

    try:
        timestamp = int(raw_timestamp)
    except ValueError:
        return False

    current = int(time.time()) if now is None else now
    if abs(current - timestamp) > tolerance_seconds:
        return False

    expected = hmac.new(
        secret.encode("utf-8"), signature_payload(timestamp, body), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, received)


def build_payload(result: ProcessingResult) -> dict[str, Any]:
    """What a receiver is told."""
    return {
        "correlation_id": result.correlation_id,
        "idempotency_key": result.idempotency_key,
        "source": result.inbound.source_name,
        "origin": result.inbound.origin,
        "filename": result.inbound.filename,
        "document_checksum": result.document.checksum,
        "received_at": result.inbound.received_at.isoformat(),
        "pack": {
            "id": result.evaluation.pack_id,
            "version": result.evaluation.pack_version,
        },
        "model": result.report.model,
        "outcome": result.outcome.value,
        "findings": [
            {
                "rule_id": finding.rule_id,
                "severity": finding.severity.value,
                "outcome": finding.outcome.value,
                "reason": finding.reason,
                "clause_id": finding.clause.clause_id,
            }
            for finding in result.evaluation.findings
        ],
    }


class WebhookDestination:
    """Posts a signed JSON summary of a result to an HTTP endpoint."""

    def __init__(
        self,
        url: str,
        secret: str,
        client: httpx.Client,
        name: str = "webhook",
        timeout_seconds: float = 10.0,
    ) -> None:
        if not secret:
            raise ValueError(
                "a webhook secret is required. An unsigned webhook lets anyone who learns the "
                "receiver's URL post a compliance decision to it."
            )
        self._url = url
        self._secret = secret
        self._client = client
        self._name = name
        self._timeout = timeout_seconds

    @property
    def name(self) -> str:
        return self._name

    def deliver(self, result: ProcessingResult) -> None:
        # Serialised once, so the signed bytes are the sent bytes.
        body = json.dumps(build_payload(result), sort_keys=True).encode("utf-8")
        timestamp = int(time.time())

        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign(self._secret, body, timestamp),
            "X-PolicyGate-Correlation-Id": result.correlation_id,
            # Lets a receiver deduplicate on its own side without parsing the body.
            "X-PolicyGate-Idempotency-Key": result.idempotency_key,
        }

        try:
            response = self._client.post(
                self._url, content=body, headers=headers, timeout=self._timeout
            )
        except httpx.HTTPError as error:
            raise TransientDeliveryError(f"{self._name}: {type(error).__name__}: {error}") from None

        if response.status_code < 300:
            return

        detail = f"{self._name}: HTTP {response.status_code}"
        if response.status_code in RETRYABLE_STATUS or response.status_code >= 500:
            raise TransientDeliveryError(detail)
        raise PermanentDeliveryError(detail)
