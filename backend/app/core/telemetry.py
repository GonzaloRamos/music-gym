"""Structured JSON telemetry logger & sanitized ring buffer (Entrega 2 Sec. 3.2 & OWASP API3)."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

# Patterns that must NEVER appear in logs or telemetry snapshots (OWASP API3 / LLM02)
_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(authorization['\"]?\s*[:=]\s*['\"]?bearer\s+)[a-z0-9._\-]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(x-goog-api-key['\"]?\s*[:=]\s*['\"]?)[^\s,'\"\}]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key['\"]?\s*[:=]\s*['\"]?)[^\s,'\"\}]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(jwt[_-]?secret['\"]?\s*[:=]\s*['\"]?)[^\s,'\"\}]+"), r"\1[REDACTED]"),
    (re.compile(r"([?&]key=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"([?&]ticket=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[EMAIL_REDACTED]"),
]

_SENSITIVE_KEYS = frozenset(
    {
        "api_key",
        "gemini_api_key",
        "jwt_secret",
        "password",
        "password_hash",
        "authorization",
        "access_token",
        "secret",
        "x-goog-api-key",
        "pain_score_consented",
    }
)


def mask_secrets(value: Any) -> Any:
    """Recursively redact secrets, tokens, and PII from telemetry payloads."""
    if isinstance(value, str):
        out = value
        for pattern, repl in _SECRET_PATTERNS:
            out = pattern.sub(repl, out)
        return out
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = mask_secrets(v)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [mask_secrets(item) for item in value]
    return value


@dataclass(slots=True)
class TelemetryEvent:
    timestamp: str
    event_type: str
    trace_id: str
    http_status: int
    latency_ms: int
    provider: str | None = None
    model: str | None = None
    function: str | None = None
    execution_mode: str | None = None
    fallback_chain_trace: list[dict[str, Any]] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    data_egress: bool = False
    degraded: bool = False
    degraded_reason: str | None = None
    tenant_id: str | None = None
    path: str | None = None
    method: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


class TelemetryLogger:
    """Emits clean single-line JSON telemetry to stdout and retains a recent ring buffer."""

    def __init__(self, max_events: int = 500) -> None:
        self._events: deque[dict[str, Any]] = deque(maxlen=max_events)
        self._logger = logging.getLogger("music_gym.telemetry")
        if not self._logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(handler)
            self._logger.propagate = False
        self._logger.setLevel(logging.INFO)

    def emit(self, event: TelemetryEvent) -> dict[str, Any]:
        payload = mask_secrets(asdict(event))
        self._events.append(payload)
        self._logger.info(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        return payload

    def log_ai_call(
        self,
        *,
        trace_id: str,
        function: str,
        execution_mode: str,
        provider: str,
        model: str,
        http_status: int,
        latency_ms: int,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        data_egress: bool,
        degraded: bool,
        degraded_reason: str | None,
        fallback_chain_trace: list[dict[str, Any]],
        tenant_id: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ev = TelemetryEvent(
            timestamp=datetime.now(timezone.utc).isoformat(),
            event_type="ai_call",
            trace_id=trace_id,
            http_status=http_status,
            latency_ms=max(0, int(latency_ms)),
            provider=provider,
            model=model,
            function=function,
            execution_mode=execution_mode,
            fallback_chain_trace=fallback_chain_trace,
            tokens_in=max(0, int(tokens_in)),
            tokens_out=max(0, int(tokens_out)),
            cost_usd=round(max(0.0, float(cost_usd)), 6),
            data_egress=bool(data_egress),
            degraded=bool(degraded),
            degraded_reason=degraded_reason,
            tenant_id=tenant_id,
            extra=extra or {},
        )
        return self.emit(ev)

    def log_http_request(
        self,
        *,
        trace_id: str,
        method: str,
        path: str,
        http_status: int,
        latency_ms: int,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        ev = TelemetryEvent(
            timestamp=datetime.now(timezone.utc).isoformat(),
            event_type="http_request",
            trace_id=trace_id,
            http_status=http_status,
            latency_ms=max(0, int(latency_ms)),
            method=method,
            path=path,
            tenant_id=tenant_id,
        )
        return self.emit(ev)

    def recent(self, limit: int = 50, event_type: str | None = None) -> list[dict[str, Any]]:
        items = list(self._events)
        if event_type:
            items = [e for e in items if e.get("event_type") == event_type]
        return list(reversed(items[-limit:]))

    def clear(self) -> None:
        self._events.clear()


telemetry = TelemetryLogger()
