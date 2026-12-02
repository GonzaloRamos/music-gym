"""Google Gemini REST API Adapter (ADR-16 Cloud Tier, zero tool-calling, structured JSON)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.security.secret_vault import scrub_secret

# Published Gemini pricing estimates (USD per 1M tokens) for FinOps ledger
GEMINI_PRICING_PER_MTOK: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.075, 0.30),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.0-flash-lite": (0.075, 0.30),
}


class AdapterError(Exception):
    """Structured error raised by LLM adapters carrying retryability classification."""

    def __init__(
        self,
        message: str,
        *,
        reason: str,
        http_status: int = 503,
        retryable: bool = False,
        latency_ms: int = 0,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.http_status = http_status
        self.retryable = retryable
        self.latency_ms = latency_ms


@dataclass(slots=True)
class AdapterResult:
    provider: str
    model: str
    model_key: str
    text: str
    parsed_json: dict[str, Any] | None
    tokens_in: int
    tokens_out: int
    latency_ms: int
    cost_usd: float
    data_egress: bool
    http_status: int = 200


def estimate_gemini_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    in_rate, out_rate = GEMINI_PRICING_PER_MTOK.get(model, (0.15, 0.60))
    return round((tokens_in * in_rate + tokens_out * out_rate) / 1_000_000.0, 6)


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected top-level JSON object")
    return parsed


class GeminiAdapter:
    """Calls Google Gemini REST generateContent with zero tools (LLM06) and header-only API key (API3)."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    async def generate(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        expect_json: bool = True,
        temperature: float = 0.1,
        max_output_tokens: int = 1024,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> AdapterResult:
        resolved_key = (api_key if api_key is not None else self._settings.get_gemini_api_key()).strip()
        if not resolved_key or resolved_key.startswith("change-me"):
            raise AdapterError(
                "Gemini API key not configured",
                reason="missing_gemini_api_key",
                http_status=503,
                retryable=False,
                latency_ms=0,
            )

        url = f"{self._settings.gemini_base_url.rstrip('/')}/models/{model}:generateContent"
        # OWASP LLM06: NEVER pass `tools` or `functionDeclarations`
        generation_cfg: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if expect_json:
            generation_cfg["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": generation_cfg,
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": resolved_key,  # Header only — never in query string
        }
        timeout = timeout_seconds if timeout_seconds is not None else self._settings.gemini_timeout_seconds

        t0 = time.perf_counter()
        try:
            if self._client is not None:
                resp = await self._client.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=timeout,
                )
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            raise AdapterError(
                scrub_secret("Gemini request timed out", resolved_key),
                reason="gemini_timeout",
                http_status=504,
                retryable=True,
                latency_ms=ms,
            ) from exc
        except httpx.HTTPError as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            raise AdapterError(
                scrub_secret(f"Gemini network error: {exc.__class__.__name__}", resolved_key),
                reason="gemini_network_error",
                http_status=503,
                retryable=True,
                latency_ms=ms,
            ) from exc

        latency_ms = int((time.perf_counter() - t0) * 1000)
        status = resp.status_code

        if status == 429:
            raise AdapterError(
                "Gemini rate limited (429)",
                reason="gemini_rate_limited",
                http_status=429,
                retryable=True,
                latency_ms=latency_ms,
            )
        if status >= 500:
            raise AdapterError(
                f"Gemini upstream 5xx ({status})",
                reason=f"gemini_http_{status}",
                http_status=status,
                retryable=True,
                latency_ms=latency_ms,
            )
        if status >= 400:
            # 4xx errors (bad key, invalid request, quota forbidden) are NOT retryable
            raise AdapterError(
                f"Gemini client error ({status})",
                reason=f"gemini_http_{status}",
                http_status=status,
                retryable=False,
                latency_ms=latency_ms,
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise AdapterError(
                "Gemini returned invalid JSON body",
                reason="gemini_malformed_body",
                http_status=502,
                retryable=False,
                latency_ms=latency_ms,
            ) from exc

        # Check safety / refusal without retrying
        prompt_fb = body.get("promptFeedback") or {}
        if prompt_fb.get("blockReason"):
            raise AdapterError(
                f"Gemini blocked prompt: {prompt_fb.get('blockReason')}",
                reason="gemini_refusal",
                http_status=422,
                retryable=False,
                latency_ms=latency_ms,
            )

        candidates = body.get("candidates") or []
        if not candidates:
            raise AdapterError(
                "Gemini returned empty candidates",
                reason="gemini_empty_candidates",
                http_status=502,
                retryable=False,
                latency_ms=latency_ms,
            )
        first = candidates[0]
        finish_reason = str(first.get("finishReason", "STOP")).upper()
        if finish_reason in {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST"}:
            raise AdapterError(
                f"Gemini refused output ({finish_reason})",
                reason="gemini_refusal",
                http_status=422,
                retryable=False,
                latency_ms=latency_ms,
            )

        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()
        if not text:
            raise AdapterError(
                "Gemini returned empty text",
                reason="gemini_empty_text",
                http_status=502,
                retryable=False,
                latency_ms=latency_ms,
            )

        usage = body.get("usageMetadata") or {}
        tokens_in = int(usage.get("promptTokenCount") or 0)
        tokens_out = int(usage.get("candidatesTokenCount") or 0)
        cost_usd = estimate_gemini_cost(model, tokens_in, tokens_out)

        parsed_json: dict[str, Any] | None = None
        if expect_json:
            try:
                parsed_json = _extract_json_object(text)
            except (ValueError, json.JSONDecodeError) as exc:
                raise AdapterError(
                    "Gemini output is not a valid JSON object",
                    reason="gemini_invalid_json",
                    http_status=502,
                    retryable=False,
                    latency_ms=latency_ms,
                ) from exc

        return AdapterResult(
            provider="gemini",
            model=model,
            model_key=f"gemini:{model}",
            text=text,
            parsed_json=parsed_json,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            data_egress=True,
            http_status=status,
        )
