"""Module 1 tests: AES-256 encryption, Presidio+regex redaction, and Zero-PHI guards."""

import base64
import os

import pytest

from app.security.encryption import (
    PhiEncryptionError,
    compute_dedup_hash,
    decrypt_phi,
    encrypt_phi,
    generate_case_id,
    generate_patient_token,
)
from app.security.presidio import (
    PhiLeakDetectedError,
    assert_zero_phi,
    find_phi_violations,
    redact_phi,
)


def _fresh_key() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


def test_aes256_encrypt_decrypt_roundtrip_and_unique_nonces() -> None:
    key = _fresh_key()
    payload = {
        "first_name": "Elena",
        "last_name": "Vance",
        "dob": "1984-07-19",
        "ssn": "123-45-6789",
        "phone": "(555) 234-8910",
        "email": "elena.vance@example.com",
        "address": "742 Evergreen Terrace, Apt 4B",
    }
    cipher_1 = encrypt_phi(payload, key)
    cipher_2 = encrypt_phi(payload, key)

    assert cipher_1 != cipher_2  # Unique random 96-bit nonce per encryption
    assert "Elena" not in cipher_1
    assert "123-45-6789" not in cipher_1
    assert decrypt_phi(cipher_1, key) == payload


def test_aes256_rejects_wrong_key_or_invalid_key_length() -> None:
    key_a = _fresh_key()
    key_b = _fresh_key()
    cipher = encrypt_phi({"first_name": "Marcus"}, key_a)

    with pytest.raises(PhiEncryptionError):
        decrypt_phi(cipher, key_b)

    short_key = base64.b64encode(b"too-short").decode("ascii")
    with pytest.raises(PhiEncryptionError):
        encrypt_phi({"first_name": "Marcus"}, short_key)


def test_deterministic_dedup_hash_normalizes_whitespace_and_case() -> None:
    key = _fresh_key()
    h1 = compute_dedup_hash("  Vance ", "1984-07-19", key)
    h2 = compute_dedup_hash("vance", " 1984-07-19 ", key)
    h3 = compute_dedup_hash("Smith", "1984-07-19", key)

    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 64


def test_opaque_tokens_contain_no_phi() -> None:
    token = generate_patient_token()
    case_id = generate_case_id()
    assert token.startswith("PT-")
    assert case_id.startswith("CASE-")
    assert_zero_phi(f"[{case_id}] - Refill Request | Priority: High", context="trello_card")


def test_redact_phi_strips_all_direct_identifiers_from_clinical_notes() -> None:
    known = {
        "first_name": "Sarah",
        "last_name": "Connor",
        "dob": "1979-05-12",
        "ssn": "987-65-4321",
        "phone": "(415) 555-0199",
        "email": "sarah.connor@clinicmail.org",
        "address": "1820 Market Street, Suite 300",
    }
    raw_note = (
        "Patient Sarah Connor (DOB: 1979-05-12, SSN 987-65-4321) called from (415) 555-0199 "
        "and emailed sarah.connor@clinicmail.org from 1820 Market Street, Suite 300. "
        "Requests refill of compounded progesterone 100mg cream; reports mild fatigue."
    )

    sanitized, entities = redact_phi(raw_note, known_identifiers=known)

    for secret in [
        "Sarah",
        "Connor",
        "1979-05-12",
        "987-65-4321",
        "555-0199",
        "sarah.connor@clinicmail.org",
        "1820 Market Street",
    ]:
        assert secret not in sanitized

    assert "progesterone 100mg cream" in sanitized
    assert "mild fatigue" in sanitized
    assert len(entities) >= 5


def test_zero_phi_guard_allows_safe_trello_card_and_blocks_leaks() -> None:
    safe_card = (
        "[CASE-2026-0842] - Refill Request | Priority: High\n"
        "De-identified summary: Compounded topical refill requested; no acute red flags.\n"
        "Dashboard: http://localhost:3000/cases/CASE-2026-0842"
    )
    assert find_phi_violations(safe_card) == []
    assert_zero_phi(safe_card, context="trello_card")

    leaky_cards = [
        "[CASE-2026-0842] Refill for John Doe",
        "[CASE-2026-0842] Contact patient at jane@example.com",
        "[CASE-2026-0842] Call 415-555-0188 for refill",
        "[CASE-2026-0842] Patient SSN 123-45-6789",
        "[CASE-2026-0842] DOB: 1988-02-14",
        "[CASE-2026-0842] Ship to 450 Oak Avenue",
    ]
    for leaky in leaky_cards:
        with pytest.raises(PhiLeakDetectedError):
            assert_zero_phi(leaky, context="trello_card")
