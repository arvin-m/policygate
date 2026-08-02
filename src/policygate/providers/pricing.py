"""Published per-token rates, used to estimate what a run cost."""

from __future__ import annotations

from decimal import Decimal

from policygate.providers.base import TokenUsage

_PER_MILLION = Decimal(1_000_000)

RATES_USD_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "claude-opus-5": (Decimal("5"), Decimal("25")),
    "claude-sonnet-5": (Decimal("3"), Decimal("15")),
    "claude-haiku-4-5": (Decimal("1"), Decimal("5")),
}
"""Model id -> (input, output) US dollars per million tokens."""


def estimate_cost(model: str, usage: TokenUsage) -> Decimal | None:
    rates = RATES_USD_PER_MTOK.get(model)
    if rates is None:
        return None

    input_rate, output_rate = rates
    return (usage.input_tokens * input_rate + usage.output_tokens * output_rate) / _PER_MILLION
