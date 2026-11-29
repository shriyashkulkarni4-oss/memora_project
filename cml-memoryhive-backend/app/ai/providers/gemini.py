"""First-class Google Gemini multimodal, enrichment, embedding, and health adapter."""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any

import httpx

from app.ai.contracts import (
    ENRICHMENT_SYSTEM_PROMPT,
    EmbeddingRequest,
    EmbeddingResult,
    EnrichmentRequest,
    enrichment_result_from_payload,
)
from app.ai.gateway import (
    ProviderCapability,
    ProviderError,
    ProviderErrorCode,
    ProviderHealth,
    ProviderLimits,
    ProviderModel,
    ProviderProvenance,
    ProviderResponse,
    ProviderType,
    ProviderUsage,
    VisionRequest,
    VisionResponse,
)
from app.ai.providers.http import HttpProviderAdapter

logger = logging.getLogger(__name__)


def _extract_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise exc
        parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("Gemini JSON response must be an object")
    return parsed


def _parse_usage(payload: dict[str, Any]) -> ProviderUsage:
    usage = payload.get("usageMetadata")
    if not isinstance(usage, dict):
        return ProviderUsage()
    input_tokens = usage.get("promptTokenCount")
    output_tokens = usage.get("candidatesTokenCount")
    total_tokens = usage.get("totalTokenCount")
    return ProviderUsage(
        input_tokens=input_tokens if isinstance(input_tokens, int) and input_tokens >= 0 else None,
        output_tokens=output_tokens if isinstance(output_tokens, int) and output_tokens >= 0 else None,
        total_tokens=total_tokens if isinstance(total_tokens, int) and total_tokens >= 0 else None,
    )


def _extract_text_and_reason(payload: dict[str, Any]) -> tuple[str, str | None]:
    prompt_feedback = payload.get("promptFeedback")
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        raise ProviderError(ProviderErrorCode.CONTENT_REFUSAL, ProviderType.GEMINI)

    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ProviderError(ProviderErrorCode.MALFORMED_RESPONSE, ProviderType.GEMINI)

    candidate = candidates[0]
    if not isinstance(candidate, dict):
        raise ProviderError(ProviderErrorCode.MALFORMED_RESPONSE, ProviderType.GEMINI)

    finish_reason = candidate.get("finishReason")
    if finish_reason in {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"}:
        raise ProviderError(ProviderErrorCode.CONTENT_REFUSAL, ProviderType.GEMINI)

    content = candidate.get("content")
    if not isinstance(content, dict):
        raise ProviderError(ProviderErrorCode.MALFORMED_RESPONSE, ProviderType.GEMINI)

    parts = content.get("parts")
    if not isinstance(parts, list) or not parts:
        raise ProviderError(ProviderErrorCode.MALFORMED_RESPONSE, ProviderType.GEMINI)

    texts = [
        part["text"]
        for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ]
    combined = "".join(texts).strip()
    if not combined:
        raise ProviderError(ProviderErrorCode.MALFORMED_RESPONSE, ProviderType.GEMINI)
    return combined, str(finish_reason) if finish_reason is not None else None


class GeminiAdapter(HttpProviderAdapter):
    """Adapter for the Google Gemini REST API (multimodal OCR, extraction, enrichment, embeddings)."""

    provider_type = ProviderType.GEMINI
    capabilities = frozenset(
        {
            ProviderCapability.ENRICHMENT,
            ProviderCapability.VISION,
            ProviderCapability.EMBEDDINGS,
            ProviderCapability.MODEL_LISTING,
            ProviderCapability.TOKEN_USAGE,
            ProviderCapability.HEALTH,
        }
    )

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        default_model: str = "gemini-3.6-flash",
        vision_model: str | None = None,
        embedding_model: str | None = None,
        maximum_tokens: int = 4096,
        temperature: float = 0.1,
        client: httpx.AsyncClient | None = None,
        limits: ProviderLimits | None = None,
    ) -> None:
        super().__init__(client)
        if not api_key or not default_model:
            raise ValueError("Gemini API key and default model are required")
        if maximum_tokens < 1 or not 0 <= temperature <= 2:
            raise ValueError("Gemini generation limits are invalid")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.default_model = default_model
        self.vision_model = vision_model or default_model
        self.embedding_model = embedding_model
        if not embedding_model:
            self.capabilities = self.capabilities - frozenset(
                {ProviderCapability.EMBEDDINGS}
            )
        self.maximum_tokens = maximum_tokens
        self.temperature = temperature
        self.limits = limits or ProviderLimits(
            timeout_seconds=60,
            maximum_payload_bytes=20 * 1024 * 1024,
        )

    def _headers(self) -> dict[str, str]:
        return {
            "x-goog-api-key": self.api_key,
            "content-type": "application/json",
        }

    def _model_path(self, model_name: str) -> str:
        clean = model_name.strip()
        if clean.startswith("models/"):
            return clean
        return f"models/{clean}"

    def _log_token_status(
        self,
        *,
        operation: str,
        model: str,
        usage: ProviderUsage | None = None,
        error: ProviderError | None = None,
    ) -> None:
        if error is not None:
            if error.code in {ProviderErrorCode.RATE_LIMIT, ProviderErrorCode.BUDGET_EXCEEDED}:
                logger.warning(
                    "[GEMINI] Key tokens/quota EXHAUSTED during %s (model=%s, code=%s, retry_after=%s)",
                    operation,
                    model,
                    error.code.value,
                    error.retry_after_seconds,
                )
            elif error.code in {ProviderErrorCode.AUTHENTICATION, ProviderErrorCode.AUTHORIZATION}:
                logger.warning(
                    "[GEMINI] API key authentication/authorization failed during %s (model=%s, code=%s)",
                    operation,
                    model,
                    error.code.value,
                )
            else:
                logger.warning(
                    "[GEMINI] Request failed during %s (model=%s, code=%s)",
                    operation,
                    model,
                    error.code.value,
                )
            return
        if usage is not None:
            logger.info(
                "[GEMINI] Tokens OK during %s (model=%s, input_tokens=%s, output_tokens=%s, total_tokens=%s)",
                operation,
                model,
                usage.input_tokens,
                usage.output_tokens,
                usage.total_tokens,
            )

    async def vision(self, request: VisionRequest) -> VisionResponse:
        selected_model = request.model or self.vision_model
        parts: list[dict[str, Any]] = []
        if request.content:
            if request.media_type.startswith("text/"):
                text_body = request.content.decode("utf-8", errors="replace")
                parts.append({"text": f"{request.prompt}\n\n---\n{text_body}"})
            else:
                encoded = base64.b64encode(request.content).decode("ascii")
                parts.append(
                    {
                        "inline_data": {
                            "mime_type": request.media_type,
                            "data": encoded,
                        }
                    }
                )
                parts.append({"text": request.prompt})
        else:
            parts.append({"text": request.prompt})

        started = time.perf_counter()
        try:
            response = await self._request(
                "POST",
                f"{self.base_url}/{self._model_path(selected_model)}:generateContent",
                headers=self._headers(),
                json={
                    "contents": [{"role": "user", "parts": parts}],
                    "generationConfig": {
                        "temperature": self.temperature,
                        "maxOutputTokens": self.maximum_tokens,
                    },
                },
            )
        except ProviderError as exc:
            self._log_token_status(operation="vision", model=selected_model, error=exc)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                ProviderErrorCode.MALFORMED_RESPONSE, self.provider_type
            ) from exc

        text, finish_reason = _extract_text_and_reason(payload)
        usage = _parse_usage(payload)
        self._log_token_status(operation="vision", model=selected_model, usage=usage)
        return VisionResponse(
            text=text,
            usage=usage,
            provenance=ProviderProvenance(
                provider=self.provider_type,
                model=selected_model,
                configured_model=selected_model,
                resolved_provider=self.provider_type.value,
                request_id=response.headers.get("x-request-id"),
                latency_ms=latency_ms,
                finish_reason=finish_reason,
            ),
        )

    async def enrich(
        self, request: EnrichmentRequest, *, model: str | None = None
    ) -> ProviderResponse:
        selected_model = model or self.default_model
        started = time.perf_counter()
        user_prompt = (
            "Extract structured metadata as JSON with keys: "
            "summary (string), detailed_summary (string|null), topics (string[]), "
            "suggested_tags (string[]), classification (string|null), "
            "entities (string[]), key_phrases (string[]), "
            "content_language (string|null), confidence (number 0..1|null), "
            "warnings (string[]).\n\n"
            f"Content:\n{request.contextual_text}"
        )
        generation_config: dict[str, Any] = {
            "temperature": self.temperature,
            "maxOutputTokens": self.maximum_tokens,
            "responseMimeType": "application/json",
        }
        if "2.5" in selected_model or "3." in selected_model:
            generation_config["thinkingConfig"] = {"thinkingBudget": 0}
        try:
            response = await self._request(
                "POST",
                f"{self.base_url}/{self._model_path(selected_model)}:generateContent",
                headers=self._headers(),
                json={
                    "systemInstruction": {
                        "parts": [{"text": ENRICHMENT_SYSTEM_PROMPT}]
                    },
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": generation_config,
                },
            )
        except ProviderError as exc:
            self._log_token_status(operation="enrich", model=selected_model, error=exc)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        try:
            payload = response.json()
            text, finish_reason = _extract_text_and_reason(payload)
            parsed = _extract_json_object(text)
            enrichment = enrichment_result_from_payload(
                {
                    **parsed,
                    "attempted": True,
                    "succeeded": True,
                    "provider": self.provider_type.value,
                    "model": selected_model,
                }
            )
        except ProviderError:
            raise
        except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
            logger.warning(
                "[GEMINI] Failed to parse enrichment JSON (model=%s): %s",
                selected_model,
                exc,
            )
            raise ProviderError(
                ProviderErrorCode.MALFORMED_RESPONSE, self.provider_type
            ) from exc

        usage = _parse_usage(payload)
        self._log_token_status(operation="enrich", model=selected_model, usage=usage)
        return ProviderResponse(
            enrichment=enrichment,
            usage=usage,
            provenance=ProviderProvenance(
                provider=self.provider_type,
                model=selected_model,
                configured_model=selected_model,
                resolved_provider=self.provider_type.value,
                request_id=response.headers.get("x-request-id"),
                latency_ms=latency_ms,
                finish_reason=finish_reason,
            ),
        )

    async def embed(self, request: EmbeddingRequest) -> EmbeddingResult:
        if not self.embedding_model:
            raise ProviderError(
                ProviderErrorCode.UNSUPPORTED_CAPABILITY, self.provider_type
            )
        selected_model = request.model or self.embedding_model
        response = await self._request(
            "POST",
            f"{self.base_url}/{self._model_path(selected_model)}:embedContent",
            headers=self._headers(),
            json={
                "model": self._model_path(selected_model),
                "content": {"parts": [{"text": request.text}]},
            },
        )
        try:
            payload = response.json()
            values = payload["embedding"]["values"]
            if not isinstance(values, list) or not values:
                raise ValueError("missing embedding vector")
            vector = tuple(float(item) for item in values)
        except (ValueError, TypeError, KeyError) as exc:
            raise ProviderError(
                ProviderErrorCode.MALFORMED_RESPONSE, self.provider_type
            ) from exc
        return EmbeddingResult(
            vector=vector,
            model=selected_model,
            provider=self.provider_type.value,
        )

    async def list_models(self) -> tuple[ProviderModel, ...]:
        response = await self._request(
            "GET",
            f"{self.base_url}/models",
            headers={"x-goog-api-key": self.api_key},
        )
        try:
            payload = response.json()
            models = payload.get("models", [])
            result: list[ProviderModel] = []
            for item in models:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    continue
                model_id = item["name"].removeprefix("models/")
                methods = set(item.get("supportedGenerationMethods") or [])
                caps: set[ProviderCapability] = set()
                if "generateContent" in methods:
                    caps.update({ProviderCapability.ENRICHMENT, ProviderCapability.VISION})
                if "embedContent" in methods:
                    caps.add(ProviderCapability.EMBEDDINGS)
                result.append(ProviderModel(id=model_id, capabilities=frozenset(caps)))
            return tuple(result)
        except (ValueError, TypeError) as exc:
            raise ProviderError(
                ProviderErrorCode.MALFORMED_RESPONSE, self.provider_type
            ) from exc

    async def health(self) -> ProviderHealth:
        started = time.perf_counter()
        await self._request(
            "GET",
            f"{self.base_url}/models",
            headers={"x-goog-api-key": self.api_key},
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        return ProviderHealth(available=True, latency_ms=latency_ms)
