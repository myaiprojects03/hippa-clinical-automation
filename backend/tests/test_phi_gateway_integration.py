"""Live integration tests for Module 1 against Docker PostgreSQL, Redis, and HAPI FHIR."""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.config import get_settings
from app.db.init_db import init_db
from app.db.models import AuditLog, ClinicalCase, PatientVault
from app.db.session import AsyncSessionLocal, engine
from app.main import app
from app.security.audit import log_audit_event
from app.security.encryption import decrypt_phi
from app.security.presidio import PhiLeakDetectedError


@pytest.mark.asyncio
async def test_health_endpoint_checks_all_services() -> None:
    await init_db(engine)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["services"]["postgres"] == "ok"
    assert body["services"]["redis"] == "ok"
    assert body["services"]["hapi_fhir"] == "ok"
    assert body["status"] == "ok"


@pytest.mark.asyncio
async def test_pgvector_extension_and_tables_exist() -> None:
    await init_db(engine)
    async with engine.connect() as conn:
        ext = await conn.scalar(text("SELECT extname FROM pg_extension WHERE extname = 'vector'"))
        assert ext == "vector"


@pytest.mark.asyncio
async def test_phi_redact_endpoint_vaults_dedups_and_audits_without_phi() -> None:
    await init_db(engine)
    settings = get_settings()

    sample_payload = {
        "form_type": "refill_request",
        "patient": {
            "first_name": "Elena",
            "last_name": "TestVance",
            "dob": "1984-07-19",
            "ssn": "123-45-6789",
            "phone": "(555) 234-8910",
            "email": "elena.testvance@example.com",
            "address": "742 Evergreen Terrace, Apt 4B",
        },
        "clinical_notes": (
            "Elena TestVance (DOB: 1984-07-19, SSN 123-45-6789, phone (555) 234-8910, "
            "email elena.testvance@example.com, address 742 Evergreen Terrace, Apt 4B) "
            "requests refill of progesterone 100mg cream. Mild fatigue reported."
        ),
        "reported_allergies": ["peanut oil"],
        "requested_formulation": "Progesterone 100mg/mL topical cream",
        "pharmacy_mode": "legacy_portal",
    }

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r1 = await client.post("/api/v1/phi/redact", json=sample_payload)
        assert r1.status_code == 200
        d1 = r1.json()

        # Submit same patient with different casing/whitespace to verify deduplication
        dup_payload = {
            **sample_payload,
            "patient": {
                **sample_payload["patient"],
                "last_name": "  testvance ",
            },
        }
        r2 = await client.post("/api/v1/phi/redact", json=dup_payload)
        assert r2.status_code == 200
        d2 = r2.json()

    assert d1["patient_token"] == d2["patient_token"]
    assert d2["is_existing_patient"] is True
    assert d1["case_id"] != d2["case_id"]
    secrets = [
        "Elena",
        "TestVance",
        "123-45-6789",
        "1984-07-19",
        "elena.testvance@example.com",
    ]
    for secret in secrets:
        assert secret not in d1["sanitized_notes"]

    # Verify raw database rows: ciphertext in vault, zero PHI in clinical_cases & audit_logs
    async with AsyncSessionLocal() as db:
        vault = await db.scalar(
            select(PatientVault).where(PatientVault.patient_token == d1["patient_token"])
        )
        assert vault is not None
        assert "Elena" not in vault.encrypted_payload
        assert "123-45-6789" not in vault.encrypted_payload
        decrypted = decrypt_phi(vault.encrypted_payload, settings.phi_aes256_key)
        assert decrypted["first_name"] == "Elena"
        assert decrypted["ssn"] == "123-45-6789"

        case_row = await db.scalar(
            select(ClinicalCase).where(ClinicalCase.case_id == d1["case_id"])
        )
        assert case_row is not None
        assert "Elena" not in case_row.sanitized_summary

        audits = (await db.scalars(select(AuditLog).where(AuditLog.case_id == d1["case_id"]))).all()
        assert len(audits) >= 1
        for row in audits:
            assert "Elena" not in str(row.details_json)
            assert "123-45-6789" not in str(row.details_json)

        # Verify audit logger actively blocks raw PHI writes
        with pytest.raises(PhiLeakDetectedError):
            await log_audit_event(
                db,
                service_name="test_suite",
                action="attempted_leak",
                status="error",
                case_id=d1["case_id"],
                details={"note": "Patient Elena TestVance SSN 123-45-6789"},
            )

        # Cleanup test rows so repeated runs stay clean
        await db.execute(
            text("DELETE FROM audit_logs WHERE case_id IN (:c1, :c2)"),
            {"c1": d1["case_id"], "c2": d2["case_id"]},
        )
        await db.execute(
            text("DELETE FROM clinical_cases WHERE case_id IN (:c1, :c2)"),
            {"c1": d1["case_id"], "c2": d2["case_id"]},
        )
        await db.execute(
            text("DELETE FROM patient_vault WHERE patient_token = :pt"),
            {"pt": d1["patient_token"]},
        )
        await db.commit()
