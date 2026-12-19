import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Any, Optional, List, Tuple
from fastapi import HTTPException, status

PRECISION_12 = Decimal("0.000000000001")
ONE_MILLION_DECIMAL = Decimal("1000000")


class Cost(Decimal):
    """
    Subclass of Decimal providing arbitrary financial precision (up to 12+ decimal places)
    with seamless interoperability with legacy assertions comparing to float.
    Prevents truncation of micro-costs such as $0.000000075 / token.
    """
    def __new__(cls, value="0"):
        if isinstance(value, float):
            value = str(value)
        return super().__new__(cls, value)

    def __sub__(self, other):
        if isinstance(other, float):
            return float(self) - other
        val = super().__sub__(Decimal(str(other)) if not isinstance(other, Decimal) else other)
        return Cost(val)

    def __rsub__(self, other):
        if isinstance(other, float):
            return other - float(self)
        other_dec = Decimal(str(other)) if not isinstance(other, Decimal) else other
        return Cost(other_dec.__sub__(self))

    def __add__(self, other):
        if isinstance(other, float):
            return float(self) + other
        val = super().__add__(Decimal(str(other)) if not isinstance(other, Decimal) else other)
        return Cost(val)

    def __radd__(self, other):
        if isinstance(other, float):
            return other + float(self)
        other_dec = Decimal(str(other)) if not isinstance(other, Decimal) else other
        return Cost(super().__add__(other_dec))

    def __mul__(self, other):
        if isinstance(other, float):
            return float(self) * other
        val = super().__mul__(Decimal(str(other)) if not isinstance(other, Decimal) else other)
        return Cost(val)

    def __rmul__(self, other):
        if isinstance(other, float):
            return other * float(self)
        other_dec = Decimal(str(other)) if not isinstance(other, Decimal) else other
        return Cost(super().__mul__(other_dec))

    def __truediv__(self, other):
        if isinstance(other, float):
            return float(self) / other
        val = super().__truediv__(Decimal(str(other)) if not isinstance(other, Decimal) else other)
        return Cost(val)

    def __rtruediv__(self, other):
        if isinstance(other, float):
            return other / float(self)
        other_dec = Decimal(str(other)) if not isinstance(other, Decimal) else other
        return Cost(other_dec.__truediv__(self))

    def __eq__(self, other):
        if isinstance(other, float):
            return float(self) == other
        if isinstance(other, (int, str)):
            try:
                return super().__eq__(Decimal(other))
            except Exception:
                return False
        if isinstance(other, Decimal):
            return super().__eq__(other)
        return False

    def __lt__(self, other):
        if isinstance(other, float):
            return float(self) < other
        if isinstance(other, (int, str)):
            return super().__lt__(Decimal(other))
        if isinstance(other, Decimal):
            return super().__lt__(other)
        return NotImplemented

    def __le__(self, other):
        if isinstance(other, float):
            return float(self) <= other
        if isinstance(other, (int, str)):
            return super().__le__(Decimal(other))
        if isinstance(other, Decimal):
            return super().__le__(other)
        return NotImplemented

    def __gt__(self, other):
        if isinstance(other, float):
            return float(self) > other
        if isinstance(other, (int, str)):
            return super().__gt__(Decimal(other))
        if isinstance(other, Decimal):
            return super().__gt__(other)
        return NotImplemented

    def __ge__(self, other):
        if isinstance(other, float):
            return float(self) >= other
        if isinstance(other, (int, str)):
            return super().__ge__(Decimal(other))
        if isinstance(other, Decimal):
            return super().__ge__(other)
        return NotImplemented

# ==============================================================================
# CodeBase AI — Centralized Provider Pricing & Cost Model
# Reference: https://ai.google.dev/gemini-api/docs/pricing
# Reference: https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash
#
# AUDITED PRICING RULES & METHODOLOGY:
# 1. Gemini 3.8 Flash (Active Production LLM):
#    - Promotion / Standard Paid pricing through December 31, 2026:
#      * Input:  $0.75 per 1,000,000 tokens ($0.00000075 / token)
#      * Output: $3.75 per 1,000,000 tokens ($0.00000375 / token)
#    - Standard Paid pricing starting January 1, 2027:
#      * Input:  $1.50 per 1,000,000 tokens ($0.00000150 / token)
#      * Output: $7.50 per 1,000,000 tokens ($0.00000750 / token)
#    - Thinking tokens: Billed at standard output token rate ($3.75 or $7.50 / 1M).
#
# 2. Gemini Embedding 2 (Active Production Embedding Model):
#    - Standard Request Mode (client.aio.models.embed_content):
#      * Input:  $0.20 per 1,000,000 tokens ($0.00000020 / token)
#      * Output: $0.00
#    - Batch API Mode (Async Google Cloud Batch API jobs):
#      * Input:  $0.10 per 1,000,000 tokens (50% discount)
#      * Output: $0.00
#
# 3. Fail-Closed Unknown Model Policy:
#    - If a model ID is unknown, missing, or uncatalogued, budget estimation
#      raises UnknownModelPricingError (HTTP 400 Bad Request) to BLOCK paid
#      provider dispatch before any network call can occur.
#    - Silent fallback to cheaper or unrelated models is strictly prohibited.
#
# 4. Token Estimation Heuristic:
#    - CHARS_PER_TOKEN_ESTIMATE = 3.8 characters per token.
#    - A 10% safety buffer is incorporated to prevent under-estimating token count
#      across diverse codebases, languages, and identifiers.
#    - Minimum 1 token is reserved for any non-empty string.
#
# 5. Context Caching Policy:
#    - Gemini 2.5 and newer models (including Gemini 3.8 Flash) automatically apply
#      Implicit Context Caching for large, repeated prompt prefixes (>= 4,096 tokens).
#    - Implicit caching incurs $0 storage fees (unlike explicit caching via client.aio.caches.create
#      which incurs $0.50/1M/hr through 2026-12-31 and $1.00/1M/hr from 2027-01-01).
#    - Cached input tokens receive a 90% discount:
#      * Promotional (through Dec 31, 2026): $0.075 per 1,000,000 tokens ($0.000000075 / token)
#      * Standard (starting Jan 1, 2027): $0.15 per 1,000,000 tokens ($0.00000015 / token)
#    - CodeBase AI does not create explicit cache objects; implicit cache hits are automatically
#      reported by Google GenAI in usage_metadata.cached_content_token_count and reconciled.
#    - When cached_content_token_count is missing or None, conservative accounting defaults
#      cached_tokens = 0 (billing the entire prompt at standard input rates; no unearned discount).
#
# 6. Asynchronous Billing Disclaimer:
#    - Application-side spending caps and kill switches provide defensive, preemptive
#      cost control. They do NOT guarantee that provider-side invoices will never exceed
#      a threshold, because upstream billing APIs and metrics can experience asynchronous
#      reporting delays.
# ==============================================================================


@dataclass(frozen=True)
class ModelPriceTier:
    model_id: str
    modality: str  # "text"
    api_mode: str  # "standard" | "batch"
    currency: str  # "USD"
    input_rate_per_1m: float
    output_rate_per_1m: float
    effective_from: datetime
    effective_to: Optional[datetime]
    source: str
    pricing_version: str
    notes: str = ""
    cached_input_rate_per_1m: Optional[float] = None
    cache_storage_rate_per_1m_per_hr: Optional[float] = None

    def is_active_at(self, dt: datetime) -> bool:
        """Checks if this pricing tier is active at the given UTC datetime."""
        if dt < self.effective_from:
            return False
        if self.effective_to is not None and dt > self.effective_to:
            return False
        return True


@dataclass(frozen=True)
class CostCalculationResult:
    cost_usd: Cost
    pricing_version: str
    input_cost_usd: Cost
    output_cost_usd: Cost
    tier: ModelPriceTier
    cached_cost_usd: Cost = field(default_factory=lambda: Cost("0"))
    cache_storage_cost_usd: Cost = field(default_factory=lambda: Cost("0"))


class UnknownModelPricingError(HTTPException):
    def __init__(self, model_name: str, detail: Optional[str] = None):
        msg = detail or (
            f"Blocked AI call: Model '{model_name}' has no verified entry in the pricing catalogue. "
            "Paid operations are blocked by budget controls."
        )
        super().__init__(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg,
        )


# Central Catalogue of Model Pricing Tiers
MODEL_PRICING_CATALOGUE: List[ModelPriceTier] = [
    # Standard text chat. Conservative list-price accounting also applies on free projects.
    *[
        ModelPriceTier(
            model_id=model, modality="text", api_mode="standard", currency="USD",
            input_rate_per_1m=input_rate, output_rate_per_1m=output_rate,
            effective_from=datetime(2026, 12, 18, tzinfo=timezone.utc), effective_to=None,
            source=f"https://aistudio.google.com/docs/models/{model}",
            pricing_version=f"{model}:text-2026-12-18",
            cached_input_rate_per_1m=cached_rate, cache_storage_rate_per_1m_per_hr=1.0,
        )
        for model, input_rate, output_rate, cached_rate in (
            ("gemini-3.1-flash-lite", 0.25, 1.50, 0.025),
            ("gemini-3.5-flash-lite", 0.30, 2.50, 0.03),
        )
    ],
    # --------------------------------------------------------------------------
    # 1. Gemini 3.8 Flash (Active Production LLM)
    # Announced & Released Sept 2, 2026.
    # Promotional period through Dec 31, 2026: $0.75 / $3.75 per 1M tokens
    # Cached input tokens: $0.075 per 1M tokens (90% discount on standard input)
    # Context cache storage: $0.50 per 1M tokens/hr (explicit cache objects only; $0 for implicit)
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="gemini-3.8-flash",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=0.75,
        output_rate_per_1m=3.75,
        effective_from=datetime(2026, 9, 2, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc),
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-3.8-flash:2026-promo-v1",
        notes="Official Google GenAI Gemini 3.8 Flash promotional paid pricing through Dec 31, 2026: $0.75 input, $3.75 output, $0.075 cached input. Storage $0.50/1M/hr applies only to explicit cache objects.",
        cached_input_rate_per_1m=0.075,
        cache_storage_rate_per_1m_per_hr=0.50,
    ),
    # --------------------------------------------------------------------------
    # 2. Gemini 3.8 Flash (Active Production LLM - Effective Jan 1, 2027)
    # Rate starting Jan 1, 2027: $1.50 / $7.50 per 1M tokens
    # Cached input tokens: $0.15 per 1M tokens (90% discount on standard input)
    # Context cache storage: $1.00 per 1M tokens/hr (explicit cache objects only; $0 for implicit)
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="gemini-3.8-flash",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=1.50,
        output_rate_per_1m=7.50,
        effective_from=datetime(2027, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-3.8-flash:2027-standard-v1",
        notes="Official Google GenAI Gemini 3.8 Flash standard paid pricing starting Jan 1, 2027: $1.50 input, $7.50 output, $0.15 cached input. Storage $1.00/1M/hr applies only to explicit cache objects.",
        cached_input_rate_per_1m=0.15,
        cache_storage_rate_per_1m_per_hr=1.00,
    ),
    # --------------------------------------------------------------------------
    # 3. Gemini Embedding 2 (Standard Request Mode — used by client.aio.models.embed_content)
    # Announced March 10, 2026 (Preview) / April 22, 2026 (GA).
    # Rate: $0.20 per 1M input tokens
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="gemini-embedding-2",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=0.20,
        output_rate_per_1m=0.00,
        effective_from=datetime(2026, 3, 10, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-embedding-2:standard-v1",
        notes="Standard embed_content request pricing for gemini-embedding-2 ($0.20 / 1M text-input tokens).",
    ),
    # --------------------------------------------------------------------------
    # 4. Gemini Embedding 2 (Batch API Mode — 50% discount)
    # Rate: $0.10 per 1M input tokens
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="gemini-embedding-2",
        modality="text",
        api_mode="batch",
        currency="USD",
        input_rate_per_1m=0.10,
        output_rate_per_1m=0.00,
        effective_from=datetime(2026, 3, 10, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-embedding-2:batch-v1",
        notes="Batch API request pricing for gemini-embedding-2 ($0.10 / 1M text-input tokens, 50% discount).",
    ),
    # --------------------------------------------------------------------------
    # 5. Text Embedding 004 (Standard & Batch)
    # Announced May 14, 2024 at Google I/O 2024.
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="text-embedding-004",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=0.20,
        output_rate_per_1m=0.00,
        effective_from=datetime(2024, 5, 14, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="text-embedding-004:standard-v1",
        notes="Standard embed_content request pricing for text-embedding-004.",
    ),
    ModelPriceTier(
        model_id="text-embedding-004",
        modality="text",
        api_mode="batch",
        currency="USD",
        input_rate_per_1m=0.10,
        output_rate_per_1m=0.00,
        effective_from=datetime(2024, 5, 14, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="text-embedding-004:batch-v1",
        notes="Batch API request pricing for text-embedding-004 (50% discount).",
    ),
    # --------------------------------------------------------------------------
    # 6. Legacy Models
    # --------------------------------------------------------------------------
    ModelPriceTier(
        model_id="gemini-2.0-flash",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=0.10,
        output_rate_per_1m=0.40,
        effective_from=datetime(2024, 12, 11, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-2.0-flash:standard-v1",
        notes="Standard pricing for gemini-2.0-flash announced Dec 11, 2024.",
    ),
    ModelPriceTier(
        model_id="gemini-1.5-flash",
        modality="text",
        api_mode="standard",
        currency="USD",
        input_rate_per_1m=0.075,
        output_rate_per_1m=0.30,
        effective_from=datetime(2024, 5, 14, 0, 0, 0, tzinfo=timezone.utc),
        effective_to=None,
        source="https://ai.google.dev/gemini-api/docs/pricing",
        pricing_version="gemini-1.5-flash:standard-v1",
        notes="Standard pricing for gemini-1.5-flash announced May 14, 2024.",
    ),
]

CONSERVATIVE_CHARS_PER_TOKEN = 1.0
PER_TURN_STRUCTURAL_ALLOWANCE = 16
PER_TOOL_SCHEMA_ALLOWANCE = 32
STRUCTURAL_FRAMING_OVERHEAD_PER_ITEM = 16  # Backwards-compatible alias for turn framing


def is_tool_schema_component(obj: Any) -> bool:
    """Detects whether an object or dictionary represents a function or tool declaration schema."""
    if obj is None:
        return False
    if isinstance(obj, dict):
        if any(k in obj for k in ("function_declarations", "function_declaration", "tool_config")):
            return True
        if "parameters" in obj and ("description" in obj or "name" in obj):
            return True
        if obj.get("type") in ("function", "object") and "properties" in obj:
            return True
    if hasattr(obj, "function_declarations") or hasattr(obj, "function_declaration"):
        return True
    return False


def estimate_conservative_token_count(text_or_texts: Any, depth: int = 0) -> int:
    """
    Computes an empirical conservative upper bound on token count for input payload.
    CodeBase AI strictly supports text-based operations (prompts, repository code chunks, chat turns,
    system instructions, and tool declarations).

    In subword tokenization (BPE / SentencePiece), common text characters map to at least 1 byte or character.
    This offline heuristic calculates max(len(text), len(text.encode('utf-8')), len(text.split())) per text segment,
    augmented with empirical structural protocol framing allowances:
    - +16 tokens per conversation turn or message structure (PER_TURN_STRUCTURAL_ALLOWANCE)
    - +32 tokens per tool schema declaration (PER_TOOL_SCHEMA_ALLOWANCE)

    IMPORTANT: This estimation is an empirical conservative engineering heuristic for offline reservation
    and preflight budgeting, NOT a mathematically proven guarantee. Subword merges, model-specific tokenizers,
    and internal backend protocol envelopes cannot be formally proven offline without the authoritative provider.
    Authoritative token counting should always prefer Gemini's official count_tokens endpoint using the full
    canonical GenerateContentRequest when online.

    When no defensible count can be established (e.g. unknown types, recursion depth > 20, or binary/multimodal),
    the function fails closed with ValueError before provider dispatch.
    """
    if depth > 20:
        raise ValueError("Payload structure exceeds maximum recursion depth. Failing closed.")

    if text_or_texts is None:
        return 0

    if isinstance(text_or_texts, (bytes, bytearray, memoryview)):
        raise ValueError(
            f"Binary payload type '{type(text_or_texts).__name__}' is not supported. "
            "CodeBase AI only supports text-based code and chat payloads. Failing closed."
        )

    if isinstance(text_or_texts, str):
        cleaned = text_or_texts.strip()
        if not cleaned:
            return 0
        char_bound = int(math.ceil(len(cleaned) / CONSERVATIVE_CHARS_PER_TOKEN))
        byte_bound = len(cleaned.encode("utf-8"))
        word_bound = len(cleaned.split())
        return max(1, char_bound, byte_bound, word_bound)

    if isinstance(text_or_texts, (list, tuple)):
        total = 0
        for item in text_or_texts:
            if item is None:
                continue
            if isinstance(item, (bytes, bytearray, memoryview)):
                raise ValueError(
                    f"Binary payload type '{type(item).__name__}' in list is not supported. "
                    "CodeBase AI only supports text payloads. Failing closed."
                )
            if isinstance(item, str):
                total += estimate_conservative_token_count(item, depth + 1)
            elif isinstance(item, (list, tuple)):
                total += PER_TURN_STRUCTURAL_ALLOWANCE + estimate_conservative_token_count(item, depth + 1)
            elif hasattr(item, "inline_data") and getattr(item, "inline_data"):
                raise ValueError("Multimodal inline_data payload Part is not supported in CodeBase AI. Failing closed.")
            elif hasattr(item, "file_data") and getattr(item, "file_data"):
                raise ValueError("Multimodal file_data payload Part is not supported in CodeBase AI. Failing closed.")
            elif hasattr(item, "text"):
                t_count = estimate_conservative_token_count(getattr(item, "text", ""), depth + 1)
                total += (PER_TURN_STRUCTURAL_ALLOWANCE + t_count) if t_count > 0 else 0
            elif hasattr(item, "parts"):
                parts = getattr(item, "parts", [])
                total += PER_TURN_STRUCTURAL_ALLOWANCE + estimate_conservative_token_count(parts, depth + 1)
            elif isinstance(item, dict):
                if "inline_data" in item or "file_data" in item:
                    raise ValueError(
                        "Multimodal payload component (inline_data/file_data/image/audio/video/PDF) "
                        "is not supported in CodeBase AI. Failing closed."
                    )
                allowance = PER_TOOL_SCHEMA_ALLOWANCE if is_tool_schema_component(item) else PER_TURN_STRUCTURAL_ALLOWANCE
                total += allowance + estimate_conservative_token_count(list(item.values()), depth + 1)
            elif is_tool_schema_component(item):
                decls = getattr(item, "function_declarations", None) or getattr(item, "function_declaration", None)
                total += PER_TOOL_SCHEMA_ALLOWANCE + (estimate_conservative_token_count(decls, depth + 1) if decls else 0)
            else:
                raise ValueError(
                    f"Unsupported payload component type: '{type(item).__name__}'. "
                    "Cannot establish a verified token upper bound; failing closed."
                )
        return total

    if isinstance(text_or_texts, dict):
        if "inline_data" in text_or_texts or "file_data" in text_or_texts:
            raise ValueError(
                "Multimodal payload component (inline_data/file_data/image/audio/video/PDF) "
                "is not supported in CodeBase AI. Failing closed."
            )
        allowance = PER_TOOL_SCHEMA_ALLOWANCE if is_tool_schema_component(text_or_texts) else PER_TURN_STRUCTURAL_ALLOWANCE
        return allowance + estimate_conservative_token_count(list(text_or_texts.values()), depth + 1)

    if hasattr(text_or_texts, "inline_data") and getattr(text_or_texts, "inline_data"):
        raise ValueError("Multimodal inline_data payload is not supported in CodeBase AI. Failing closed.")

    if hasattr(text_or_texts, "file_data") and getattr(text_or_texts, "file_data"):
        raise ValueError("Multimodal file_data payload is not supported in CodeBase AI. Failing closed.")

    if hasattr(text_or_texts, "text"):
        return estimate_conservative_token_count(getattr(text_or_texts, "text", ""), depth + 1)

    if hasattr(text_or_texts, "parts"):
        return PER_TURN_STRUCTURAL_ALLOWANCE + estimate_conservative_token_count(getattr(text_or_texts, "parts", []), depth + 1)

    if is_tool_schema_component(text_or_texts):
        decls = getattr(text_or_texts, "function_declarations", None) or getattr(text_or_texts, "function_declaration", None)
        return PER_TOOL_SCHEMA_ALLOWANCE + (estimate_conservative_token_count(decls, depth + 1) if decls else 0)

    raise ValueError(
        f"Unsupported payload type: '{type(text_or_texts).__name__}'. "
        "Cannot establish a verified token upper bound; failing closed."
    )


def compute_request_hash(
    user_id: Optional[Any],
    model: str,
    operation_type: str,
    contents: Any,
    config: Optional[Any] = None,
) -> str:
    """
    Computes a canonical SHA-256 hash binding:
    - user_id (normalized string or 'anonymous')
    - model (canonical model ID)
    - operation_type
    - canonical payload contents
    - relevant generation configuration settings
    Used to detect payload/config mismatch on idempotency key reuse.
    """
    import hashlib
    import json

    def _canonicalize(obj: Any) -> Any:
        if obj is None:
            return None
        if isinstance(obj, (str, int, float, bool)):
            return obj
        if isinstance(obj, (list, tuple)):
            return [_canonicalize(x) for x in obj]
        if isinstance(obj, dict):
            return {str(k): _canonicalize(v) for k, v in sorted(obj.items())}
        if hasattr(obj, "to_json_dict"):
            try:
                return _canonicalize(obj.to_json_dict())
            except Exception:
                pass
        if hasattr(obj, "parts"):
            return [_canonicalize(p) for p in getattr(obj, "parts", [])]
        if hasattr(obj, "text"):
            return getattr(obj, "text", "")
        return str(obj)

    cfg_summary = {}
    if config is not None:
        if isinstance(config, dict):
            for k in ("max_output_tokens", "temperature", "top_p", "top_k", "thinking_config", "system_instruction", "tools"):
                if k in config:
                    cfg_summary[k] = _canonicalize(config[k])
        else:
            for k in ("max_output_tokens", "temperature", "top_p", "top_k", "thinking_config", "system_instruction", "tools"):
                if hasattr(config, k):
                    v = getattr(config, k, None)
                    if v is not None:
                        cfg_summary[k] = _canonicalize(v)

    canonical_data = {
        "user_id": str(user_id) if user_id is not None else "anonymous",
        "model": str(model),
        "operation_type": str(operation_type),
        "contents": _canonicalize(contents),
        "config": cfg_summary,
    }
    encoded = json.dumps(canonical_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


# Backwards compatibility alias
estimate_token_count = estimate_conservative_token_count


def get_model_pricing_tier(
    model_name: str,
    as_of: Optional[datetime] = None,
    api_mode: str = "standard"
) -> ModelPriceTier:
    """
    Finds the active pricing tier for the specified model, api_mode, and timestamp.
    Raises UnknownModelPricingError (HTTP 400) if model is not catalogued or has no active tier.
    Never falls back to a cheaper unrelated model.
    """
    if not model_name or not isinstance(model_name, str):
        raise UnknownModelPricingError(str(model_name), "Model name must be a non-empty string.")

    target_dt = as_of if as_of is not None else datetime.now(timezone.utc)
    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=timezone.utc)

    # 1. Search for matching model and exact api_mode
    for tier in MODEL_PRICING_CATALOGUE:
        if tier.model_id == model_name and tier.api_mode == api_mode:
            if tier.is_active_at(target_dt):
                return tier

    # 2. If non-standard mode requested but not found, check standard mode
    if api_mode != "standard":
        for tier in MODEL_PRICING_CATALOGUE:
            if tier.model_id == model_name and tier.api_mode == "standard":
                if tier.is_active_at(target_dt):
                    return tier

    raise UnknownModelPricingError(
        model_name,
        f"Blocked AI call: Model '{model_name}' has no active pricing tier for mode '{api_mode}' at {target_dt.isoformat()}. "
        "Paid operations are blocked by budget controls."
    )


def extract_authoritative_gemini_usage(usage_meta: Any) -> Dict[str, Any]:
    """
    Authoritatively extracts billable token counts from Gemini provider usage metadata.
    Handles Pydantic types (GenerateContentResponseUsageMetadata), dict representations,
    and raw SDK response objects.

    Fields extracted:
    - prompt_token_count (total input tokens in prompt, including any cached tokens)
    - cached_content_token_count (subset of prompt served from cache)
    - tool_use_prompt_token_count (input tokens from tool call executions fed back to model)
    - candidates_token_count / response_token_count (output tokens generated in response)
    - thoughts_token_count (reasoning/thinking tokens, billed at output token rate)
    - total_token_count (authoritative total reported by provider: prompt + candidates + tool_use + thoughts)

    Billing Semantics (Google GenAI):
    - Billable Input Tokens = prompt_token_count + tool_use_prompt_token_count
    - Billable Output Tokens = candidates_token_count + thoughts_token_count
    - If total_token_count exceeds (billable_input + billable_output), any discrepancy
      is conservatively attributed to billable output tokens.
    """
    if usage_meta is None:
        return {
            "is_authoritative": False,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "prompt_tokens": 0,
            "cached_tokens": 0,
            "candidates_tokens": 0,
            "thoughts_tokens": 0,
            "tool_use_tokens": 0,
        }

    def _get_val(attr_names: List[str]) -> Optional[int]:
        for name in attr_names:
            val = None
            if isinstance(usage_meta, dict):
                val = usage_meta.get(name)
            elif hasattr(usage_meta, name):
                val = getattr(usage_meta, name)
            if val is not None and isinstance(val, (int, float)):
                try:
                    return max(0, int(val))
                except (ValueError, TypeError):
                    pass
        return None

    raw_prompt = _get_val(["prompt_token_count", "promptTokenCount"])
    raw_cached = _get_val(["cached_content_token_count", "cachedContentTokenCount"])
    raw_tool_use = _get_val(["tool_use_prompt_token_count", "toolUsePromptTokenCount"])
    raw_candidates = _get_val(
        ["candidates_token_count", "candidatesTokenCount", "response_token_count", "responseTokenCount"]
    )
    raw_thoughts = _get_val(["thoughts_token_count", "thoughtsTokenCount"])
    raw_total = _get_val(["total_token_count", "totalTokenCount"])

    is_authoritative = any(v is not None for v in (raw_prompt, raw_candidates, raw_total, raw_thoughts))

    prompt_tokens = raw_prompt or 0
    cached_tokens = raw_cached or 0
    tool_use_tokens = raw_tool_use or 0
    candidates_tokens = raw_candidates or 0
    thoughts_tokens = raw_thoughts or 0
    total_tokens = raw_total or 0

    billable_input = prompt_tokens + tool_use_tokens
    billable_output = candidates_tokens + thoughts_tokens

    # Discrepancy reconciliation with authoritative total_token_count
    if raw_total is not None and total_tokens > (billable_input + billable_output):
        discrepancy = total_tokens - (billable_input + billable_output)
        billable_output += discrepancy
    elif raw_candidates is None and raw_thoughts is None and raw_total is not None and total_tokens >= billable_input:
        billable_output = total_tokens - billable_input

    computed_total = max(total_tokens, billable_input + billable_output)

    return {
        "is_authoritative": is_authoritative,
        "input_tokens": billable_input,
        "output_tokens": billable_output,
        "total_tokens": computed_total,
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "candidates_tokens": candidates_tokens,
        "thoughts_tokens": thoughts_tokens,
        "tool_use_tokens": tool_use_tokens,
    }


def resolve_pricing(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int = 0,
    as_of: Optional[datetime] = None,
    api_mode: str = "standard",
    cached_tokens: int = 0,
) -> CostCalculationResult:
    """
    Calculates cost and returns full pricing metadata including active tier and pricing version.
    Accounts for cached prompt tokens at discounted rate when applicable.
    Fails closed with UnknownModelPricingError if the model is uncatalogued.
    """
    tier = get_model_pricing_tier(model_name, as_of=as_of, api_mode=api_mode)
    p_tokens = max(0, int(prompt_tokens))
    c_tokens = max(0, int(completion_tokens))
    cache_count = min(p_tokens, max(0, int(cached_tokens)))

    p_dec = Decimal(p_tokens)
    c_dec = Decimal(c_tokens)
    cache_dec = Decimal(cache_count)

    if cache_count > 0 and tier.cached_input_rate_per_1m is not None:
        cached_rate = Decimal(str(tier.cached_input_rate_per_1m))
        cached_cost = ((cache_dec / ONE_MILLION_DECIMAL) * cached_rate).quantize(PRECISION_12, rounding=ROUND_HALF_UP)
        std_tokens = p_dec - cache_dec
        std_rate = Decimal(str(tier.input_rate_per_1m))
        std_cost = ((std_tokens / ONE_MILLION_DECIMAL) * std_rate).quantize(PRECISION_12, rounding=ROUND_HALF_UP)
        input_cost = cached_cost + std_cost
    else:
        cached_cost = Decimal("0")
        input_rate = Decimal(str(tier.input_rate_per_1m))
        input_cost = ((p_dec / ONE_MILLION_DECIMAL) * input_rate).quantize(PRECISION_12, rounding=ROUND_HALF_UP)

    output_rate = Decimal(str(tier.output_rate_per_1m))
    output_cost = ((c_dec / ONE_MILLION_DECIMAL) * output_rate).quantize(PRECISION_12, rounding=ROUND_HALF_UP)
    total_cost = (input_cost + output_cost).quantize(PRECISION_12, rounding=ROUND_HALF_UP)

    return CostCalculationResult(
        cost_usd=Cost(total_cost),
        pricing_version=tier.pricing_version,
        input_cost_usd=Cost(input_cost),
        output_cost_usd=Cost(output_cost),
        tier=tier,
        cached_cost_usd=Cost(cached_cost),
        cache_storage_cost_usd=Cost("0"),
    )


def calculate_cost_usd(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int = 0,
    as_of: Optional[datetime] = None,
    api_mode: str = "standard"
) -> float:
    """
    Calculates cost in USD based on active pricing tier.
    Fails closed with UnknownModelPricingError if model is unknown.
    """
    res = resolve_pricing(
        model_name=model_name,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        as_of=as_of,
        api_mode=api_mode,
    )
    return res.cost_usd


def estimate_operation_cost(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int = 0,
    as_of: Optional[datetime] = None,
    api_mode: str = "standard"
) -> float:
    return calculate_cost_usd(model_name, prompt_tokens, completion_tokens, as_of=as_of, api_mode=api_mode)


def get_current_pricing_dict(as_of: Optional[datetime] = None) -> Dict[str, Dict[str, Any]]:
    """Returns dictionary of currently active models and their input/output rates."""
    target_dt = as_of if as_of is not None else datetime.now(timezone.utc)
    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=timezone.utc)
    res: Dict[str, Dict[str, Any]] = {}
    for tier in MODEL_PRICING_CATALOGUE:
        if tier.api_mode == "standard" and tier.is_active_at(target_dt):
            res[tier.model_id] = {
                "input": tier.input_rate_per_1m,
                "output": tier.output_rate_per_1m,
                "pricing_version": tier.pricing_version,
                "currency": tier.currency,
                "effective_from": tier.effective_from.isoformat(),
                "effective_to": tier.effective_to.isoformat() if tier.effective_to else None,
            }
    return res


# Dynamic pricing dictionary proxy for backward compatibility
class _ModelPricingProxy(dict):
    def __getitem__(self, key: str) -> Dict[str, Any]:
        tier = get_model_pricing_tier(key)
        return {
            "input": tier.input_rate_per_1m,
            "output": tier.output_rate_per_1m,
            "pricing_version": tier.pricing_version,
            "currency": tier.currency,
        }

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except UnknownModelPricingError:
            return default

    def items(self):
        return get_current_pricing_dict().items()

    def keys(self):
        return get_current_pricing_dict().keys()

    def values(self):
        return get_current_pricing_dict().values()


MODEL_PRICING = _ModelPricingProxy()
