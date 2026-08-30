"""Retry policy for transient destination failures."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    """How many times to try, and how long to wait between attempts."""

    max_attempts: int = 4
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 30.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError(f"max_attempts must be at least 1, got {self.max_attempts}")
        if self.base_delay_seconds <= 0:
            raise ValueError(f"base_delay_seconds must be positive, got {self.base_delay_seconds}")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must not be below base_delay_seconds")

    def delay_for(self, attempt: int, rng: random.Random) -> float:
        """Full jitter: a uniform draw from zero up to the exponentially growing ceiling."""
        if attempt < 0:
            raise ValueError(f"attempt must be non-negative, got {attempt}")
        ceiling = min(self.max_delay_seconds, self.base_delay_seconds * (2.0**attempt))
        return rng.uniform(0.0, ceiling)
