"""Observability utilities: Sentry SDK initialization and per-tenant LLM cost estimation."""

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger("app.core.observability")

# USD per 1,000,000 tokens (input, output) — updated reference rates for Gemini & Claude.
MODEL_RATES_USD_PER_M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-3.8-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-4-6": (3.00, 15.00),
}
DEFAULT_RATE_USD_PER_M: tuple[float, float] = (0.30, 2.50)


def init_sentry(settings: Settings) -> bool:
    """Initialize Sentry SDK when SENTRY_DSN is configured; safe no-op otherwise."""
    dsn = settings.sentry_dsn.strip()
    if not dsn:
        return False

    sentry_sdk.init(
        dsn=dsn,
        environment=settings.app_env,
        release=settings.app_version,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        integrations=[FastApiIntegration()],
    )
    logger.info("sentry_initialized", env=settings.app_env, release=settings.app_version)
    return True


def estimate_llm_cost_usd(
    *,
    model: str | None,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Estimate LLM API cost in USD from token counts and model identifier."""
    model_key = (model or "").strip().lower()
    in_rate, out_rate = DEFAULT_RATE_USD_PER_M
    for prefix, rates in MODEL_RATES_USD_PER_M.items():
        if prefix in model_key:
            in_rate, out_rate = rates
            break

    cost = (max(0, input_tokens) / 1_000_000.0) * in_rate + (
        max(0, output_tokens) / 1_000_000.0
    ) * out_rate
    return round(cost, 6)
