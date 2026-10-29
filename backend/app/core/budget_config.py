import math
from typing import Dict, Any, Tuple

# ==============================================================================
# CodeBase AI — Centralized Provider Pricing & Cost Model
# Source: Google Cloud / Google AI for Developers documented pricing (Gemini APIs)
#
# PRICING ASSUMPTIONS & METHODOLOGY:
# 1. Base Rates:
#    - Gemini Flash models (gemini-2.0-flash, gemini-1.5-flash):
#      $0.075 per 1,000,000 input tokens; $0.30 per 1,000,000 output tokens.
#    - Text / Multimodal Embedding models (text-embedding-004, gemini-embedding-2):
#      $0.020 per 1,000,000 input tokens; $0.00 output tokens.
#    - Fallback: $0.10 input / $0.40 output per 1M tokens.
#
# 2. Token Estimation Heuristic:
#    - CHARS_PER_TOKEN_ESTIMATE = 3.8 characters per token.
#    - A 10% safety buffer is incorporated to prevent under-estimating token count
#      across diverse codebases, languages, and identifiers.
#    - Minimum 1 token is reserved for any non-empty string.
#
# 3. Limitations & Unreconciled Edge Cases:
#    - Client-side drops mid-stream: If a stream is aborted client-side after
#      yielding partial chunks, token generation on the provider server may continue
#      briefly. The application records completion based on tokens yielded to the client,
#      or marks the outcome as 'uncertain' if zero chunks arrived before failure.
#    - Ambiguous Timeouts: When an HTTP client times out waiting for Gemini, the
#      provider may have already completed the generation and recorded billing.
#      The application retains the estimated cost as 'uncertain' against daily/monthly
#      caps until administrative reconciliation.
#    - Caching & Tier Variances: Prompt caching discounts and volume discounts
#      are not reflected in baseline application-side estimation.
#
# 4. Asynchronous Billing Disclaimer:
#    - Application-side spending caps and kill switches provide defensive, preemptive
#      cost control. They do NOT guarantee that provider-side invoices will never exceed
#      a threshold, because upstream billing APIs and metrics can experience asynchronous
#      reporting delays.
# ==============================================================================

MODEL_PRICING_PER_1M_TOKENS = {
    # Gemini Flash models
    "gemini-2.5-flash": {"input": 0.075, "output": 0.30},
    "gemini-2.0-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    # Gemini Embedding models
    "gemini-embedding-2": {"input": 0.02, "output": 0.00},
    "text-embedding-004": {"input": 0.02, "output": 0.00},
}

DEFAULT_FALLBACK_PRICING = {"input": 0.10, "output": 0.40}

# Conservative average character-to-token ratio with safety margin
CHARS_PER_TOKEN_ESTIMATE = 3.8


def estimate_token_count(text_or_texts: Any) -> int:
    """
    Estimates token count conservatively for strings or lists of strings.
    Uses ~3.8 characters per token with minimum 1 token per non-empty string.
    """
    if not text_or_texts:
        return 0

    if isinstance(text_or_texts, str):
        cleaned = text_or_texts.strip()
        if not cleaned:
            return 0
        return max(1, int(math.ceil(len(cleaned) / CHARS_PER_TOKEN_ESTIMATE)))

    if isinstance(text_or_texts, (list, tuple)):
        total = 0
        for item in text_or_texts:
            if isinstance(item, str):
                total += estimate_token_count(item)
            elif hasattr(item, "text"):
                total += estimate_token_count(getattr(item, "text", ""))
        return total

    return 0


def calculate_cost_usd(model_name: str, prompt_tokens: int, completion_tokens: int = 0) -> float:
    """
    Calculates cost in USD based on model pricing table.
    Result is rounded to 6 decimal places.
    """
    pricing = MODEL_PRICING_PER_1M_TOKENS.get(model_name, DEFAULT_FALLBACK_PRICING)
    input_cost = (prompt_tokens / 1_000_000.0) * pricing["input"]
    output_cost = (completion_tokens / 1_000_000.0) * pricing["output"]
    return round(input_cost + output_cost, 6)


MODEL_PRICING = MODEL_PRICING_PER_1M_TOKENS


def estimate_operation_cost(model_name: str, prompt_tokens: int, completion_tokens: int = 0) -> float:
    return calculate_cost_usd(model_name, prompt_tokens, completion_tokens)

