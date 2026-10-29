import logging
import time
from typing import Optional, List, Dict, Any, AsyncGenerator, Union

import httpx
from google import genai
from google.genai import types
from google.genai.errors import APIError
from fastapi import HTTPException, status
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception

import math
from app.core.config import settings

logger = logging.getLogger(__name__)


def format_code_chunk_for_embedding(file_path: Optional[str], code_content: str) -> str:
    """
    Format a code chunk for asymmetric retrieval with gemini-embedding-2.
    Document structure: 'title: {file_path} | text: {code_content}' (or 'title: none | text: {code_content}')
    """
    title = file_path.strip() if file_path and file_path.strip() else "none"
    return f"title: {title} | text: {code_content}"


def format_query_for_embedding(question: str) -> str:
    """
    Format a user question for code retrieval with gemini-embedding-2.
    Query structure: 'task: code retrieval | query: {question}'
    """
    cleaned = question.strip() if question else ""
    return f"task: code retrieval | query: {cleaned}"


def is_retryable_gemini_error(exc: BaseException) -> bool:
    """Return True only for transient errors that can succeed on retry, provided kill switch is inactive."""
    if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
        return False
    if isinstance(exc, APIError):
        # 429: rate limit, 500/502/503/504: server overloaded or temporary outage
        return exc.code in {429, 500, 502, 503, 504}
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return True
    return False


class GeminiService:
    _instance: Optional['GeminiService'] = None
    _client: Optional[genai.Client] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(GeminiService, cls).__new__(cls)
        return cls._instance

    def _get_client(self) -> genai.Client:
        if not self._client:
            if not settings.GEMINI_API_KEY or not settings.GEMINI_API_KEY.strip():
                raise ValueError("GEMINI_API_KEY is not configured")
            self._client = genai.Client(api_key=settings.GEMINI_API_KEY.strip())
        return self._client

    def _validate_embedding_dimension(self, embedding: List[float]) -> None:
        expected = settings.EMBEDDING_DIMENSIONS
        if not isinstance(embedding, (list, tuple)) or len(embedding) != expected:
            actual = len(embedding) if isinstance(embedding, (list, tuple)) else type(embedding).__name__
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Embedding dimension mismatch: expected {expected}, got {actual}"
            )
        for v in embedding:
            if not isinstance(v, (int, float)) or math.isnan(v) or math.isinf(v):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Invalid float value (NaN/Inf/non-numeric) detected in embedding vector."
                )

    def _handle_api_error(self, e: Exception) -> None:
        """Translates underlying exceptions to appropriate FastAPI HTTPExceptions."""
        if isinstance(e, HTTPException):
            raise e

        if isinstance(e, ValueError) and "GEMINI_API_KEY is not configured" in str(e):
            logger.error("Attempted to call Gemini API but GEMINI_API_KEY is missing.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI services are not configured on this server. Please add an API key."
            )

        if isinstance(e, APIError):
            msg = e.message or ""
            if e.code in (401, 403) or (e.code == 400 and ("API key" in msg or "API_KEY" in msg)):
                logger.error(f"Invalid GEMINI_API_KEY provided: {msg}")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="AI services are improperly configured (Invalid API Key)."
                )
            elif e.code == 429:
                logger.warning(f"Gemini API rate limit exceeded: {msg}")
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="AI service rate limit exceeded. Please try again later."
                )
            elif e.code in (500, 502, 503, 504):
                logger.error(f"Gemini API transient server error {e.code}: {msg}")
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"AI service temporarily unavailable ({e.code}). Please try again."
                )
            else:
                logger.error(f"Gemini API Error {e.code}: {msg}")
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"AI service error ({e.code}): {msg}"
                )

        if isinstance(e, (httpx.TimeoutException, httpx.NetworkError)):
            logger.error(f"Gemini API network timeout/error: {e}")
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="AI service request timed out. Please try again."
            )

        logger.exception("Unexpected error in GeminiService")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An unexpected error occurred while communicating with the AI service: {str(e)}"
        )

    @retry(
        wait=wait_exponential(multiplier=2, min=15, max=75),
        stop=stop_after_attempt(10),
        retry=retry_if_exception(is_retryable_gemini_error),
        reraise=True
    )
    async def _embed_contents_raw(
        self, 
        contents: Union[str, List[str], types.Content, List[types.Content]], 
        model: str
    ) -> types.EmbedContentResponse:
        if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
            logger.warning("AI provider call blocked: Global AI Spending Kill Switch is ACTIVE.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service operations are temporarily paused by the global emergency kill switch.",
            )

        client = self._get_client()
        start_time = time.time()
        config = types.EmbedContentConfig(
            output_dimensionality=settings.EMBEDDING_DIMENSIONS
        )

        # Normalize contents into distinct types.Content objects.
        # Plain strings or lists of strings are wrapped in separate types.Content
        # objects containing types.Part.from_text to guarantee independent embeddings
        # per input rather than one aggregated document embedding.
        normalized_contents: List[types.Content] = []
        if isinstance(contents, str):
            normalized_contents = [types.Content(parts=[types.Part.from_text(text=contents)])]
        elif isinstance(contents, list):
            for item in contents:
                if isinstance(item, str):
                    normalized_contents.append(types.Content(parts=[types.Part.from_text(text=item)]))
                elif isinstance(item, types.Content):
                    normalized_contents.append(item)
                else:
                    normalized_contents.append(item)
        elif isinstance(contents, types.Content):
            normalized_contents = [contents]
        else:
            normalized_contents = contents

        response = await client.aio.models.embed_content(
            model=model,
            contents=normalized_contents,
            config=config
        )
        duration = time.time() - start_time
        num_items = len(normalized_contents) if isinstance(normalized_contents, list) else 1
        logger.info(f"Gemini API embed_content generated {num_items} embedding(s) using {model} (dim={settings.EMBEDDING_DIMENSIONS}) in {duration:.2f}s")
        return response

    async def count_tokens(self, contents: Any, model: str) -> Optional[int]:
        """
        Queries the provider's official count_tokens endpoint.
        Returns exact total_tokens if available, or None in offline/mock mode or on network/API failure.
        """
        try:
            client = self._get_client()
            if not client:
                return None
            res = await client.aio.models.count_tokens(model=model, contents=contents)
            if res and hasattr(res, "total_tokens") and isinstance(res.total_tokens, int):
                return res.total_tokens
            return None
        except Exception as e:
            logger.debug(f"Provider count_tokens unavailable, using conservative estimation: {e}")
            return None

    async def embed_contents_batch(
        self, 
        texts: List[str], 
        model: str = settings.EMBEDDING_MODEL,
        user_id: Optional[Any] = None,
        repository_id: Optional[Any] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[List[float]]:
        if not texts:
            return []

        from app.services.budget_service import BudgetService, is_confirmed_non_billable_error

        exact_tokens = await self.count_tokens(contents=texts, model=model)
        reservation = await BudgetService.reserve_budget(
            model=model,
            operation_type="embedding",
            estimated_input_text=texts,
            exact_input_tokens=exact_tokens,
            user_id=user_id,
            repository_id=repository_id,
            estimated_output_tokens=0,
            idempotency_key=idempotency_key,
        )
        try:
            # Construct distinct Content objects for each text item
            content_objects = [
                types.Content(parts=[types.Part.from_text(text=t)])
                for t in texts
            ]
            response = await self._embed_contents_raw(contents=content_objects, model=model)
            if not response or not response.embeddings:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Empty embedding response returned by AI service."
                )
            if len(response.embeddings) != len(texts):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Embedding batch count mismatch: expected {len(texts)} distinct embeddings, got {len(response.embeddings)}."
                )
            result: List[List[float]] = []
            for idx, emb in enumerate(response.embeddings):
                if emb is None or not hasattr(emb, "values") or emb.values is None:
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail=f"Malformed embedding item at index {idx} in response."
                    )
                values = emb.values
                self._validate_embedding_dimension(values)
                result.append(values)

            actual_prompt = None
            usage_meta = getattr(response, "usage_metadata", None)
            if usage_meta:
                p_cnt = getattr(usage_meta, "prompt_token_count", None)
                if isinstance(p_cnt, int):
                    actual_prompt = p_cnt
            await reservation.complete(prompt_tokens=actual_prompt)
            return result
        except Exception as e:
            if is_confirmed_non_billable_error(e):
                await reservation.release(reason=f"confirmed_non_billable: {type(e).__name__}")
            else:
                await reservation.mark_uncertain(reason=f"ambiguous_provider_outcome: {type(e).__name__} - {str(e)[:100]}")
            self._handle_api_error(e)

    async def embed_content(
        self, 
        text: str, 
        model: str = settings.EMBEDDING_MODEL,
        user_id: Optional[Any] = None,
        repository_id: Optional[Any] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[float]:
        batch_result = await self.embed_contents_batch(
            [text], model=model, user_id=user_id, repository_id=repository_id, idempotency_key=idempotency_key
        )
        return batch_result[0]

    @retry(
        wait=wait_exponential(multiplier=1, min=1, max=8),
        stop=stop_after_attempt(3),
        retry=retry_if_exception(is_retryable_gemini_error),
        reraise=True
    )
    async def _generate_content_raw(
        self, 
        contents: Any, 
        model: str, 
        config: Optional[Dict[str, Any]] = None
    ) -> types.GenerateContentResponse:
        if getattr(settings, "AI_SPENDING_KILL_SWITCH", False):
            logger.warning("AI provider call blocked: Global AI Spending Kill Switch is ACTIVE.")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI service operations are temporarily paused by the global emergency kill switch.",
            )

        client = self._get_client()
        start_time = time.time()
        response = await client.aio.models.generate_content(
            model=model,
            contents=contents,
            config=config
        )
        duration = time.time() - start_time
        logger.info(f"Gemini API generate_content completed in {duration:.2f}s")
        return response

    async def generate_content(
        self, 
        contents: Any, 
        model: str = settings.CHAT_MODEL, 
        config: Optional[Dict[str, Any]] = None,
        user_id: Optional[Any] = None,
        repository_id: Optional[Any] = None,
        operation_type: str = "text_generation",
        idempotency_key: Optional[str] = None,
    ) -> str:
        from app.services.budget_service import BudgetService, is_confirmed_non_billable_error

        # Determine output token reservation: config override or default
        max_output = getattr(settings, "DEFAULT_GENERATION_OUTPUT_TOKENS", 2048)
        if config and isinstance(config, dict) and "max_output_tokens" in config:
            if isinstance(config["max_output_tokens"], int) and config["max_output_tokens"] > 0:
                max_output = config["max_output_tokens"]

        # Attempt exact token counting from provider if available
        exact_tokens = await self.count_tokens(contents=contents, model=model)

        reservation = await BudgetService.reserve_budget(
            model=model,
            operation_type=operation_type,
            estimated_input_text=contents,
            exact_input_tokens=exact_tokens,
            user_id=user_id,
            repository_id=repository_id,
            estimated_output_tokens=max_output,
            idempotency_key=idempotency_key,
        )
        try:
            response = await self._generate_content_raw(contents=contents, model=model, config=config)
            actual_prompt = None
            actual_candidates = None
            usage_meta = getattr(response, "usage_metadata", None)
            if usage_meta:
                p_cnt = getattr(usage_meta, "prompt_token_count", None)
                if isinstance(p_cnt, int):
                    actual_prompt = p_cnt
                c_cnt = getattr(usage_meta, "candidates_token_count", None)
                if isinstance(c_cnt, int):
                    actual_candidates = c_cnt
            await reservation.complete(prompt_tokens=actual_prompt, completion_tokens=actual_candidates)
            return response.text or ""
        except Exception as e:
            if is_confirmed_non_billable_error(e):
                await reservation.release(reason=f"confirmed_non_billable: {type(e).__name__}")
            else:
                await reservation.mark_uncertain(reason=f"ambiguous_provider_outcome: {type(e).__name__} - {str(e)[:100]}")
            self._handle_api_error(e)

    async def generate_content_stream(
        self, 
        contents: Any, 
        model: str = settings.CHAT_MODEL, 
        config: Optional[Dict[str, Any]] = None,
        user_id: Optional[Any] = None,
        repository_id: Optional[Any] = None,
        idempotency_key: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        from app.services.budget_service import BudgetService, is_confirmed_non_billable_error
        from app.core.budget_config import estimate_conservative_token_count

        max_output = getattr(settings, "DEFAULT_STREAMING_OUTPUT_TOKENS", 4096)
        if config and isinstance(config, dict) and "max_output_tokens" in config:
            if isinstance(config["max_output_tokens"], int) and config["max_output_tokens"] > 0:
                max_output = config["max_output_tokens"]

        exact_tokens = await self.count_tokens(contents=contents, model=model)

        reservation = await BudgetService.reserve_budget(
            model=model,
            operation_type="chat_stream",
            estimated_input_text=contents,
            exact_input_tokens=exact_tokens,
            user_id=user_id,
            repository_id=repository_id,
            estimated_output_tokens=max_output,
            idempotency_key=idempotency_key,
        )
        total_output_chars = 0
        try:
            client = self._get_client()
            logger.info("Gemini API generate_content_stream initializing")
            response = await client.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config
            )
            async for chunk in response:
                if chunk.text:
                    total_output_chars += len(chunk.text)
                    yield chunk.text

            completion_tokens = estimate_conservative_token_count("x" * total_output_chars)
            await reservation.complete(completion_tokens=completion_tokens)
        except Exception as e:
            if total_output_chars > 0:
                completion_tokens = max(1, estimate_conservative_token_count("x" * total_output_chars))
                await reservation.complete(completion_tokens=completion_tokens)
            elif is_confirmed_non_billable_error(e):
                await reservation.release(reason=f"confirmed_non_billable: {type(e).__name__}")
            else:
                await reservation.mark_uncertain(reason=f"ambiguous_provider_outcome: {type(e).__name__} - {str(e)[:100]}")
            self._handle_api_error(e)


gemini_service = GeminiService()
