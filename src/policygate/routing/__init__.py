"""Document sources in, routed destinations out, with delivery semantics in between."""

from policygate.routing.destinations import (
    DeliveryError,
    Destination,
    PermanentDeliveryError,
    TransientDeliveryError,
)
from policygate.routing.envelope import (
    SUPPORTED_SUFFIXES,
    InboundDocument,
    ProcessingResult,
    idempotency_key,
)
from policygate.routing.retry import RetryPolicy
from policygate.routing.router import Router, RunSummary
from policygate.routing.sources import (
    DirectorySource,
    ImapConnection,
    ImapSource,
    Source,
)
from policygate.routing.store import DeadLetter, ReviewItem, Store, StoredDocument
from policygate.routing.webhook import (
    SIGNATURE_HEADER,
    WebhookDestination,
    build_payload,
    sign,
    verify_signature,
)

__all__ = [
    "SIGNATURE_HEADER",
    "SUPPORTED_SUFFIXES",
    "DeadLetter",
    "DeliveryError",
    "Destination",
    "DirectorySource",
    "ImapConnection",
    "ImapSource",
    "InboundDocument",
    "PermanentDeliveryError",
    "ProcessingResult",
    "RetryPolicy",
    "ReviewItem",
    "Router",
    "RunSummary",
    "Source",
    "Store",
    "StoredDocument",
    "TransientDeliveryError",
    "WebhookDestination",
    "build_payload",
    "idempotency_key",
    "sign",
    "verify_signature",
]
