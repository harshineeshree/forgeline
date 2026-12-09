"""Token cost in USD."""

from __future__ import annotations

import logging

from forgeline.config import PricingEntry

log = logging.getLogger(__name__)


def cost_usd(
    pricing: dict[str, PricingEntry],
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int,
    cache_write_tokens: int,
) -> float:
    """Cost of one request. A model with no price entry (e.g. a fallback model) uses ``pricing["default"]``."""
    entry = pricing.get(model)
    if entry is None:
        log.warning("no price configured for model %r; using the default price", model)
        entry = pricing["default"]
    return (
        input_tokens * entry.input
        + output_tokens * entry.output
        + cache_read_tokens * entry.cache_read
        + cache_write_tokens * entry.cache_write
    ) / 1_000_000
