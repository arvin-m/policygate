"""Where a processed document goes, and how a destination reports that it could not take it."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from policygate.routing.envelope import ProcessingResult


class DeliveryError(RuntimeError):
    """Base for every failure a destination can report."""


class TransientDeliveryError(DeliveryError):
    """The delivery failed in a way that may succeed if tried again."""


class PermanentDeliveryError(DeliveryError):
    """The delivery failed in a way that retrying cannot fix."""


@runtime_checkable
class Destination(Protocol):
    """Somewhere a result is sent once the system is confident in it."""

    @property
    def name(self) -> str: ...

    def deliver(self, result: ProcessingResult) -> None: ...
