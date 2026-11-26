"""Deterministic guardrail rules: each failure mode blocks, the happy path passes."""

from datetime import date, timedelta

from app.schemas.pharmacy import PrescriptionOrder
from app.services.guardrails import run_clinical_guardrails

TODAY = date(2026, 11, 25)


def _order(**kw: object) -> PrescriptionOrder:
    base: dict[str, object] = {
        "formulation_code": "BIEST-CREAM",
        "dose": 2.0,
        "dose_unit": "mg/day",
        "quantity": 30,
        "directions": "Apply 1 click to inner arm nightly",
    }
    return PrescriptionOrder(**{**base, **kw})  # type: ignore[arg-type]


def _run(order: PrescriptionOrder, allergies: list[str] | None = None, lab_age: int | None = 10):
    lab = None if lab_age is None else TODAY - timedelta(days=lab_age)
    return run_clinical_guardrails(
        order, emr_allergies=allergies or [], latest_lab_date=lab, today=TODAY
    )


def test_clean_order_passes() -> None:
    report = _run(_order(), ["penicillin"])
    assert report.passed and report.failed_rules == []


def test_active_ingredient_allergy_blocks() -> None:
    assert _run(_order(), ["Estradiol"]).failed_rules == ["allergy_active"]


def test_excipient_allergy_blocks_including_partial_name() -> None:
    assert _run(_order(formulation_code="PROG-TROCHE", dose=100), ["peanut"]).failed_rules == [
        "allergy_excipient"
    ]


def test_dosage_bounds_and_unit_mismatch_block() -> None:
    assert _run(_order(dose=5.01)).failed_rules == ["dosage"]
    assert _run(_order(dose=0.49)).failed_rules == ["dosage"]
    assert _run(_order(dose=5.0)).passed  # inclusive bound
    assert _run(_order(dose_unit="mg/week")).failed_rules == ["dosage"]


def test_lab_recency_gate() -> None:
    assert _run(_order(), lab_age=90).passed  # inclusive
    assert _run(_order(), lab_age=91).failed_rules == ["lab_recency"]
    assert _run(_order(), lab_age=None).failed_rules == ["lab_recency"]
    assert _run(_order(), lab_age=-1).failed_rules == ["lab_recency"]
    # LDN does not require labs
    assert _run(_order(formulation_code="LDN-CAP", dose=4.5), lab_age=None).passed


def test_unknown_formulation_fails_closed() -> None:
    assert _run(_order(formulation_code="MYSTERY")).failed_rules == ["formulary"]


def test_all_violations_reported_together() -> None:
    report = _run(_order(dose=50), ["estriol", "propylene glycol"], lab_age=200)
    expected = {"allergy_active", "allergy_excipient", "dosage", "lab_recency"}
    assert set(report.failed_rules) == expected
