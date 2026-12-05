"""Local Ollama SLM Adapter (ADR-16 Full-Local / Hybrid Fallback, $0, zero data egress)."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.ai.gemini_adapter import AdapterError, AdapterResult, _extract_json_object
from app.core.config import Settings, get_settings


class OllamaAdapter:
    """Calls local Ollama `/api/chat` with structured JSON format, zero tools (LLM06), $0 cost."""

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
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.1,
        max_output_tokens: int = 1024,
    ) -> AdapterResult:
        base = (self._settings.ollama_base_url or "").strip().rstrip("/")
        if not base:
            raise AdapterError(
                "Ollama not configured (OLLAMA_BASE_URL is empty)",
                reason="ollama_not_configured",
                http_status=503,
                retryable=False,
                latency_ms=0,
            )
        url = f"{base}/api/chat"

        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {
                "temperature": temperature,
                "num_predict": max_output_tokens,
            },
        }
        if expect_json:
            payload["format"] = json_schema if json_schema is not None else "json"

        t0 = time.perf_counter()
        try:
            if self._client is not None:
                resp = await self._client.post(
                    url,
                    json=payload,
                    timeout=self._settings.ollama_timeout_seconds,
                )
            else:
                async with httpx.AsyncClient(timeout=self._settings.ollama_timeout_seconds) as client:
                    resp = await client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            raise AdapterError(
                "Ollama request timed out",
                reason="ollama_timeout",
                http_status=504,
                retryable=True,
                latency_ms=ms,
            ) from exc
        except httpx.HTTPError as exc:
            ms = int((time.perf_counter() - t0) * 1000)
            raise AdapterError(
                f"Ollama unreachable: {exc.__class__.__name__}",
                reason="ollama_unreachable",
                http_status=503,
                retryable=False,
                latency_ms=ms,
            ) from exc

        latency_ms = int((time.perf_counter() - t0) * 1000)
        status = resp.status_code

        if status == 404:
            raise AdapterError(
                f"Ollama model '{model}' not installed",
                reason="ollama_model_not_installed",
                http_status=404,
                retryable=False,
                latency_ms=latency_ms,
            )
        if status >= 500:
            raise AdapterError(
                f"Ollama server error ({status})",
                reason=f"ollama_http_{status}",
                http_status=status,
                retryable=True,
                latency_ms=latency_ms,
            )
        if status >= 400:
            raise AdapterError(
                f"Ollama client error ({status})",
                reason=f"ollama_http_{status}",
                http_status=status,
                retryable=False,
                latency_ms=latency_ms,
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise AdapterError(
                "Ollama returned malformed JSON",
                reason="ollama_malformed_body",
                http_status=502,
                retryable=False,
                latency_ms=latency_ms,
            ) from exc

        msg = body.get("message") or {}
        text = str(msg.get("content", "")).strip()
        if not text:
            raise AdapterError(
                "Ollama returned empty message",
                reason="ollama_empty_text",
                http_status=502,
                retryable=False,
                latency_ms=latency_ms,
            )

        tokens_in = int(body.get("prompt_eval_count") or 0)
        tokens_out = int(body.get("eval_count") or 0)

        parsed_json: dict[str, Any] | None = None
        if expect_json:
            try:
                parsed_json = _extract_json_object(text)
            except (ValueError, json.JSONDecodeError) as exc:
                raise AdapterError(
                    "Ollama output is not a valid JSON object",
                    reason="ollama_invalid_json",
                    http_status=502,
                    retryable=False,
                    latency_ms=latency_ms,
                ) from exc

        return AdapterResult(
            provider="ollama",
            model=model,
            model_key=f"ollama:{model}",
            text=text,
            parsed_json=parsed_json,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=0.0,
            data_egress=False,
            http_status=status,
        )
