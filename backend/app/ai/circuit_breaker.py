"""Per-model Circuit Breaker persisted in PostgreSQL UNLOGGED `circuit_breaker_state`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


class CircuitBreaker:
    """Closed -> Open -> Half-Open state machine per AI model endpoint."""

    FAILURE_THRESHOLD = 3
    INITIAL_BACKOFF_S = 30
    MAX_BACKOFF_S = 300

    def __init__(self, repo: Any) -> None:
        self._repo = repo

    async def is_allowed(self, model_key: str) -> tuple[bool, str]:
        """Return (allowed, state). Transitions expired OPEN breakers to HALF_OPEN."""
        row = await self._repo.get_circuit_breaker(model_key)
        if row is None:
            return True, "closed"

        state = str(row.get("state", "closed"))
        if state == "closed":
            return True, "closed"

        now = datetime.now(timezone.utc)
        open_until = row.get("open_until")
        if isinstance(open_until, str):
            open_until = datetime.fromisoformat(open_until)

        if state == "open":
            if open_until is not None and open_until > now:
                return False, "open"
            # Cooldown expired: allow single half-open probe
            await self._repo.upsert_circuit_breaker(
                model_key=model_key,
                state="half_open",
                total_calls_window=int(row.get("total_calls_window", 0)),
                failed_calls_window=int(row.get("failed_calls_window", 0)),
                consecutive_failures=int(row.get("consecutive_failures", 0)),
                open_until=None,
                open_backoff_s=int(row.get("open_backoff_s", self.INITIAL_BACKOFF_S)),
                half_open_probes=int(row.get("half_open_probes", 0)) + 1,
                half_open_successes=int(row.get("half_open_successes", 0)),
            )
            return True, "half_open"

        # half_open
        return True, "half_open"

    async def record_success(self, model_key: str) -> None:
        row = await self._repo.get_circuit_breaker(model_key)
        total = int((row or {}).get("total_calls_window", 0)) + 1
        await self._repo.upsert_circuit_breaker(
            model_key=model_key,
            state="closed",
            total_calls_window=total,
            failed_calls_window=0,
            consecutive_failures=0,
            open_until=None,
            open_backoff_s=self.INITIAL_BACKOFF_S,
            half_open_probes=0,
            half_open_successes=0,
        )

    async def record_failure(self, model_key: str) -> str:
        row = await self._repo.get_circuit_breaker(model_key)
        prev_state = str((row or {}).get("state", "closed"))
        total = int((row or {}).get("total_calls_window", 0)) + 1
        failed = int((row or {}).get("failed_calls_window", 0)) + 1
        consec = int((row or {}).get("consecutive_failures", 0)) + 1
        backoff = int((row or {}).get("open_backoff_s", self.INITIAL_BACKOFF_S))

        should_open = prev_state == "half_open" or consec >= self.FAILURE_THRESHOLD
        if should_open:
            next_backoff = min(self.MAX_BACKOFF_S, backoff * 2 if prev_state == "half_open" else backoff)
            open_until = datetime.now(timezone.utc) + timedelta(seconds=next_backoff)
            new_state = "open"
        else:
            next_backoff = backoff
            open_until = None
            new_state = "closed"

        await self._repo.upsert_circuit_breaker(
            model_key=model_key,
            state=new_state,
            total_calls_window=total,
            failed_calls_window=failed,
            consecutive_failures=consec,
            open_until=open_until,
            open_backoff_s=next_backoff,
            half_open_probes=0,
            half_open_successes=0,
        )
        return new_state
