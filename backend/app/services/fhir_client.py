"""Module 2B: HAPI FHIR R4 EMR Sandbox Client (Deterministic Patient Dedup + Clinical Records)."""

import base64
import json
from datetime import UTC, date, datetime
from typing import Any

import httpx

from app.config import get_settings
from app.schemas.intake import ClinicalTriageResult
from app.schemas.pharmacy import PrescriptionOrder


class FhirClientError(RuntimeError):
    """Raised when HAPI FHIR R4 returns an unexpected error."""


class FhirClient:
    """Async FHIR R4 client for Patient deduplication, DocumentReference, Allergies, and Meds."""

    def __init__(self, base_url: str | None = None) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.fhir_base_url).rstrip("/")
        self._headers = {
            "Accept": "application/fhir+json",
            "Content-Type": "application/fhir+json",
            # HAPI caches identical searches ~60s; guardrails must never see stale allergies/labs.
            "Cache-Control": "no-cache",
        }

    async def find_or_create_patient(
        self,
        *,
        identifiers: dict[str, Any],
        patient_token: str,
    ) -> tuple[str, bool]:
        """Deterministically match Patient by family name + birthdate to prevent EMR duplicates."""
        last_name = str(identifiers["last_name"]).strip()
        first_name = str(identifiers["first_name"]).strip()
        dob = str(identifiers["dob"]).strip()

        async with httpx.AsyncClient(timeout=15.0) as client:
            search_resp = await client.get(
                f"{self.base_url}/Patient",
                params={"family": last_name, "birthdate": dob},
                headers=self._headers,
            )
            if search_resp.status_code != 200:
                msg = f"FHIR GET /Patient failed ({search_resp.status_code})"
                raise FhirClientError(f"{msg}: {search_resp.text[:300]}")

            bundle = search_resp.json()
            entries = bundle.get("entry") or []

            # Exact case-insensitive family + birthdate check to avoid partial FHIR prefix matches
            for entry in entries:
                resource = entry.get("resource") or {}
                if resource.get("birthDate") != dob:
                    continue
                for name_obj in resource.get("name") or []:
                    if str(name_obj.get("family", "")).strip().lower() == last_name.lower():
                        existing_id = str(resource["id"])
                        return existing_id, True

            telecom: list[dict[str, str]] = []
            if identifiers.get("phone"):
                telecom.append({"system": "phone", "value": str(identifiers["phone"])})
            if identifiers.get("email"):
                telecom.append({"system": "email", "value": str(identifiers["email"])})

            patient_resource: dict[str, Any] = {
                "resourceType": "Patient",
                "identifier": [
                    {
                        "system": "urn:hipaa-mvp:patient-token",
                        "value": patient_token,
                    }
                ],
                "active": True,
                "name": [{"use": "official", "family": last_name, "given": [first_name]}],
                "birthDate": dob,
            }
            if telecom:
                patient_resource["telecom"] = telecom
            if identifiers.get("address"):
                patient_resource["address"] = [{"text": str(identifiers["address"])}]

            create_resp = await client.post(
                f"{self.base_url}/Patient",
                json=patient_resource,
                headers=self._headers,
            )
            if create_resp.status_code not in (200, 201):
                msg = f"FHIR POST /Patient failed ({create_resp.status_code})"
                raise FhirClientError(f"{msg}: {create_resp.text[:300]}")
            created = create_resp.json()
            return str(created["id"]), False

    async def post_document_reference(
        self,
        *,
        fhir_patient_id: str,
        case_id: str,
        form_type: str,
        triage: ClinicalTriageResult,
    ) -> str:
        """Store structured intake notes in HAPI FHIR via POST /DocumentReference."""
        doc_payload = {
            "case_id": case_id,
            "form_type": form_type,
            "chief_complaint": triage.chief_complaint,
            "allergies": triage.allergies,
            "requested_formulation": triage.requested_formulation,
            "urgency_score": triage.urgency_score,
            "target_queue": triage.target_queue,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        encoded = base64.b64encode(json.dumps(doc_payload, indent=2).encode("utf-8")).decode(
            "ascii"
        )

        document_resource: dict[str, Any] = {
            "resourceType": "DocumentReference",
            "status": "current",
            "type": {
                "coding": [
                    {
                        "system": "http://loinc.org",
                        "code": "11488-4",
                        "display": "Consult note",
                    }
                ],
                "text": f"Structured Intake ({form_type})",
            },
            "subject": {"reference": f"Patient/{fhir_patient_id}"},
            "date": datetime.now(UTC).isoformat(),
            "description": f"Case {case_id} structured intake triage note",
            "content": [
                {
                    "attachment": {
                        "contentType": "application/json",
                        "data": encoded,
                        "title": f"{case_id}_intake.json",
                    }
                }
            ],
        }

        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.base_url}/DocumentReference",
                json=document_resource,
                headers=self._headers,
            )
            if resp.status_code not in (200, 201):
                raise FhirClientError(
                    f"FHIR POST /DocumentReference failed ({resp.status_code}): {resp.text[:300]}"
                )
            return str(resp.json()["id"])

    async def sync_allergies(
        self,
        *,
        fhir_patient_id: str,
        allergies: list[str],
    ) -> list[str]:
        """Ensure reported allergies exist as FHIR AllergyIntolerance resources for guardrails."""
        if not allergies:
            return []

        existing = await self.get_patient_allergies(fhir_patient_id)
        existing_lower = {a.lower() for a in existing}
        created_ids: list[str] = []

        async with httpx.AsyncClient(timeout=15.0) as client:
            for substance in allergies:
                cleaned = substance.strip()
                if not cleaned or cleaned.lower() in existing_lower:
                    continue
                resource = {
                    "resourceType": "AllergyIntolerance",
                    "clinicalStatus": {
                        "coding": [
                            {
                                "system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical",
                                "code": "active",
                            }
                        ]
                    },
                    "code": {"text": cleaned},
                    "patient": {"reference": f"Patient/{fhir_patient_id}"},
                }
                resp = await client.post(
                    f"{self.base_url}/AllergyIntolerance",
                    json=resource,
                    headers=self._headers,
                )
                if resp.status_code in (200, 201):
                    created_ids.append(str(resp.json()["id"]))
                    existing_lower.add(cleaned.lower())

        return created_ids

    async def get_patient_allergies(self, fhir_patient_id: str) -> list[str]:
        """Fetch active allergy substance names from HAPI FHIR for a patient."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self.base_url}/AllergyIntolerance",
                params={"patient": fhir_patient_id},
                headers=self._headers,
            )
            if resp.status_code != 200:
                raise FhirClientError(
                    f"FHIR GET /AllergyIntolerance failed ({resp.status_code}): {resp.text[:300]}"
                )
            entries = resp.json().get("entry") or []
            allergies: list[str] = []
            for entry in entries:
                code = (entry.get("resource") or {}).get("code") or {}
                text_val = code.get("text")
                if text_val:
                    allergies.append(str(text_val))
            return allergies

    async def get_latest_lab_date(self, fhir_patient_id: str) -> date | None:
        """Return the effective date of the most recent DiagnosticReport, if any."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self.base_url}/DiagnosticReport",
                params={"subject": f"Patient/{fhir_patient_id}", "_sort": "-date", "_count": 1},
                headers=self._headers,
            )
        if resp.status_code != 200:
            raise FhirClientError(
                f"FHIR GET /DiagnosticReport failed ({resp.status_code}): {resp.text[:300]}"
            )
        entries = resp.json().get("entry") or []
        if not entries:
            return None
        report = entries[0].get("resource") or {}
        raw = report.get("effectiveDateTime") or report.get("issued")
        return date.fromisoformat(str(raw)[:10]) if raw else None

    async def create_medication_request(
        self,
        *,
        fhir_patient_id: str,
        case_id: str,
        formulation_name: str,
        order: PrescriptionOrder,
        status: str,
    ) -> str:
        """Record the compounding Rx in the EMR as a FHIR MedicationRequest."""
        resource: dict[str, Any] = {
            "resourceType": "MedicationRequest",
            "status": status,
            "intent": "order",
            "identifier": [{"system": "urn:hipaa-mvp:case-id", "value": case_id}],
            "medicationCodeableConcept": {
                "coding": [{"system": "urn:hipaa-mvp:formulary", "code": order.formulation_code}],
                "text": formulation_name,
            },
            "subject": {"reference": f"Patient/{fhir_patient_id}"},
            "authoredOn": datetime.now(UTC).isoformat(),
            "dosageInstruction": [
                {
                    "text": order.directions,
                    "doseAndRate": [
                        {"doseQuantity": {"value": order.dose, "unit": order.dose_unit}}
                    ],
                }
            ],
            "dispenseRequest": {
                "quantity": {"value": order.quantity},
                "numberOfRepeatsAllowed": order.refills,
            },
        }
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.base_url}/MedicationRequest", json=resource, headers=self._headers
            )
        if resp.status_code not in (200, 201):
            raise FhirClientError(
                f"FHIR POST /MedicationRequest failed ({resp.status_code}): {resp.text[:300]}"
            )
        return str(resp.json()["id"])

    async def update_medication_status(
        self, med_request_id: str, status: str, *, pharmacy_order_id: str | None = None
    ) -> None:
        """Set MedicationRequest.status and attach the pharmacy confirmation ID."""
        url = f"{self.base_url}/MedicationRequest/{med_request_id}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            current = await client.get(url, headers=self._headers)
            if current.status_code != 200:
                raise FhirClientError(f"FHIR GET MedicationRequest failed ({current.status_code})")
            resource = current.json()
            resource["status"] = status
            if pharmacy_order_id:
                resource.setdefault("identifier", []).append(
                    {"system": "urn:hipaa-mvp:pharmacy-order", "value": pharmacy_order_id}
                )
            resp = await client.put(url, json=resource, headers=self._headers)
        if resp.status_code not in (200, 201):
            raise FhirClientError(
                f"FHIR PUT MedicationRequest failed ({resp.status_code}): {resp.text[:300]}"
            )

    async def post_diagnostic_report(self, report: dict[str, Any]) -> str:
        """Store an incoming lab DiagnosticReport so guardrail lab-recency checks see it."""
        # Stamp receipt time: servers with duplicate-resource checks (e.g. the public HAPI) reject
        # a repeat of an identical report, and a re-sent lab is still a new event to us.
        report = {**report, "issued": report.get("issued") or datetime.now(UTC).isoformat()}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.base_url}/DiagnosticReport", json=report, headers=self._headers
            )
        if resp.status_code not in (200, 201):
            raise FhirClientError(
                f"FHIR POST /DiagnosticReport failed ({resp.status_code}): {resp.text[:300]}"
            )
        return str(resp.json()["id"])

    async def get_medication_request(self, med_request_id: str) -> dict[str, Any]:
        """Flatten a MedicationRequest into the Rx fields the clinician split-view shows."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{self.base_url}/MedicationRequest/{med_request_id}", headers=self._headers
            )
        if resp.status_code != 200:
            raise FhirClientError(f"FHIR GET MedicationRequest failed ({resp.status_code})")
        r = resp.json()
        med = r.get("medicationCodeableConcept") or {}
        dosage = (r.get("dosageInstruction") or [{}])[0]
        dose = ((dosage.get("doseAndRate") or [{}])[0]).get("doseQuantity") or {}
        dispense = r.get("dispenseRequest") or {}
        return {
            "fhir_status": r.get("status"),
            "formulation_code": ((med.get("coding") or [{}])[0]).get("code"),
            "formulation_name": med.get("text"),
            "dose": dose.get("value"),
            "dose_unit": dose.get("unit"),
            "quantity": (dispense.get("quantity") or {}).get("value"),
            "refills": dispense.get("numberOfRepeatsAllowed"),
            "directions": dosage.get("text"),
        }
