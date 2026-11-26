"""AES-256-GCM encryption and deterministic HMAC deduplication for the PHI Vault."""

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import UTC, datetime
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE_BYTES = 12


class PhiEncryptionError(ValueError):
    """Raised when PHI encryption key or ciphertext validation fails."""


def _decode_key(key_b64: str) -> bytes:
    """Decode and validate a 256-bit (32-byte) base64 encryption key."""
    try:
        raw = base64.b64decode(key_b64)
    except Exception as exc:
        raise PhiEncryptionError("Invalid base64 encoding for PHI_AES256_KEY") from exc
    if len(raw) != 32:
        raise PhiEncryptionError(
            f"PHI_AES256_KEY must decode to exactly 32 bytes (AES-256), got {len(raw)}"
        )
    return raw


def encrypt_phi(payload: dict[str, Any], key_b64: str) -> str:
    """Encrypt a PHI dictionary using AES-256-GCM with a fresh 96-bit nonce."""
    key = _decode_key(key_b64)
    aesgcm = AESGCM(key)
    nonce = os.urandom(NONCE_SIZE_BYTES)
    plaintext = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext = aesgcm.encrypt(nonce, plaintext, associated_data=None)
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_phi(token_b64: str, key_b64: str) -> dict[str, Any]:
    """Decrypt an AES-256-GCM PHI payload back into a dictionary."""
    key = _decode_key(key_b64)
    try:
        blob = base64.b64decode(token_b64)
        if len(blob) <= NONCE_SIZE_BYTES:
            raise PhiEncryptionError("Ciphertext blob too short")
        nonce = blob[:NONCE_SIZE_BYTES]
        ciphertext = blob[NONCE_SIZE_BYTES:]
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, associated_data=None)
        return json.loads(plaintext.decode("utf-8"))
    except PhiEncryptionError:
        raise
    except Exception as exc:
        raise PhiEncryptionError("Failed to decrypt PHI payload (invalid key or tampered)") from exc


def compute_dedup_hash(last_name: str, dob: str, key_b64: str) -> str:
    """Compute a deterministic HMAC-SHA256 hash from normalized Last Name + DOB."""
    key = _decode_key(key_b64)
    normalized = f"{last_name.strip().lower()}|{dob.strip()}"
    return hmac.new(key, normalized.encode("utf-8"), hashlib.sha256).hexdigest()


def generate_patient_token() -> str:
    """Generate an opaque, non-PHI patient token (e.g., PT-9F3A21B4)."""
    return f"PT-{secrets.token_hex(4).upper()}"


def generate_case_id() -> str:
    """Generate an opaque, non-PHI case reference ID (e.g., CASE-2026-4A9F)."""
    year = datetime.now(UTC).year
    suffix = secrets.token_hex(2).upper()
    return f"CASE-{year}-{suffix}"
