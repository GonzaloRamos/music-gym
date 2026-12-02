"""AES-256-GCM Encrypted Write-Only Secret Vault & Dynamic Gemini Key Resolver (H12 / OWASP API3)."""

from __future__ import annotations

import base64
import os
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import Settings, get_settings

_VAULT_PREFIX = "v1:"
_VAULT_SALT = b"music-gym-secret-vault-v1"
_VAULT_INFO = b"music-gym-ai-provider-secret-aes256gcm"
_NONCE_BYTES = 12


def _derive_aes256_key(settings: Settings | None = None) -> bytes:
    """Derive a 256-bit AES key via HKDF-SHA256 from APP_SECRETS_KEY (or JWT_SECRET fallback)."""
    st = settings or get_settings()
    ikm_str = st.get_app_secrets_key() or st.get_jwt_secret()
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_VAULT_SALT,
        info=_VAULT_INFO,
    )
    return hkdf.derive(ikm_str.encode("utf-8"))


def encrypt_secret(plaintext: str, settings: Settings | None = None) -> str:
    """Encrypt secret string with AES-256-GCM and a fresh random 12-byte nonce (`v1:<b64url>`)."""
    key = _derive_aes256_key(settings)
    nonce = os.urandom(_NONCE_BYTES)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
    token = base64.urlsafe_b64encode(nonce + ct).decode("ascii")
    return f"{_VAULT_PREFIX}{token}"


def decrypt_secret(ciphertext: str, settings: Settings | None = None) -> str:
    """Decrypt a `v1:<b64url(nonce+ct)>` AES-256-GCM secret payload."""
    if not ciphertext or not ciphertext.startswith(_VAULT_PREFIX):
        raise ValueError("Invalid secret ciphertext format")
    raw = base64.urlsafe_b64decode(ciphertext[len(_VAULT_PREFIX) :].encode("ascii"))
    if len(raw) <= _NONCE_BYTES + 16:
        raise ValueError("Truncated secret ciphertext")
    nonce, ct = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    key = _derive_aes256_key(settings)
    pt = AESGCM(key).decrypt(nonce, ct, None)
    return pt.decode("utf-8")


def mask_api_key(key: str | None) -> str:
    """Return safe masked hint (first 4 + '…' + last 4, or '****' if short)."""
    if not key:
        return "****"
    cleaned = key.strip()
    if len(cleaned) < 10:
        return "****"
    return f"{cleaned[:4]}…{cleaned[-4:]}"


def scrub_secret(text: str, secret: str | None) -> str:
    """Remove any accidental occurrence of the raw secret from error messages or logs."""
    if not text or not secret:
        return text
    cleaned = secret.strip()
    if not cleaned:
        return text
    return text.replace(cleaned, "[REDACTED]")


async def resolve_gemini_api_key(
    repo: Any,
    settings: Settings | None = None,
) -> tuple[str | None, str, str | None, str | None]:
    """Resolve active Gemini API key dynamically without container restart.

    Precedence:
      1. UI-configured AES-256-GCM encrypted secret in `ai_provider_secret` (`source="ui_encrypted"`)
      2. Server environment `GEMINI_API_KEY` (`source="env"`)
      3. None (`source="none"`)

    Returns: `(plaintext_key, source, key_hint, updated_at_iso)`
    """
    st = settings or get_settings()
    try:
        stored = await repo.get_provider_secret("gemini")
    except Exception:
        stored = None

    if stored and stored.get("ciphertext"):
        try:
            plaintext = decrypt_secret(str(stored["ciphertext"]), settings=st).strip()
            if plaintext:
                return (
                    plaintext,
                    "ui_encrypted",
                    str(stored.get("key_hint") or mask_api_key(plaintext)),
                    stored.get("updated_at"),
                )
        except Exception:
            # If decryption fails (e.g. rotated master key), fall through cleanly to env/none
            pass

    if st.gemini_api_key_configured:
        env_key = st.get_gemini_api_key()
        return env_key, "env", mask_api_key(env_key), None

    return None, "none", None, None
