"""Tamper-evident SHA-256 hash-chained audit log computation & chain verifier."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from app.core.telemetry import mask_secrets

GENESIS_PREV_HASH = "sha256:" + ("0" * 64)


def compute_audit_entry_hash(
    *,
    prev_hash: str,
    tenant_id: UUID | str | None,
    actor_user_id: UUID | str | None,
    action: str,
    payload: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """Sanitize payload and compute deterministic SHA-256 hash chained to prev_hash."""
    safe_payload = mask_secrets(payload)
    canonical_obj = {
        "prev_hash": prev_hash,
        "tenant_id": str(tenant_id) if tenant_id else None,
        "actor_user_id": str(actor_user_id) if actor_user_id else None,
        "action": action,
        "payload": safe_payload,
    }
    raw = json.dumps(canonical_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    entry_hash = "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return safe_payload, entry_hash


def verify_audit_chain(entries_asc: list[dict[str, Any]]) -> bool:
    """Verify full SHA-256 hash-chain integrity across ordered audit_log entries."""
    if not entries_asc:
        return True
    expected_prev = entries_asc[0]["prev_hash"]
    for entry in entries_asc:
        if entry["prev_hash"] != expected_prev:
            return False
        _, recomputed = compute_audit_entry_hash(
            prev_hash=entry["prev_hash"],
            tenant_id=entry.get("tenant_id"),
            actor_user_id=entry.get("actor_user_id"),
            action=entry["action"],
            payload=entry.get("payload") or {},
        )
        if recomputed != entry["entry_hash"]:
            return False
        expected_prev = entry["entry_hash"]
    return True
