"""Module 3A: Deterministic clinical guardrails. Pure functions, no I/O, no LLM."""

from dataclasses import dataclass
from datetime import date

from app.schemas.pharmacy import GuardrailCheck, GuardrailReport, PrescriptionOrder

LAB_MAX_AGE_DAYS = 90


@dataclass(frozen=True)
class Formulation:
    name: str
    actives: dict[str, float]  # active ingredient -> % of active blend
    excipients: tuple[str, ...]
    dose_unit: str
    min_dose: float
    max_dose: float
    requires_recent_labs: bool


# ponytail: in-code formulary; move to a DB table when pharmacists need to edit it.
FORMULARY: dict[str, Formulation] = {
    "BIEST-CREAM": Formulation(
        name="Bi-Est 80/20 Topical Cream",
        actives={"estriol": 80.0, "estradiol": 20.0},
        excipients=("versabase cream", "propylene glycol"),
        dose_unit="mg/day",
        min_dose=0.5,
        max_dose=5.0,
        requires_recent_labs=True,
    ),
    "PROG-TROCHE": Formulation(
        name="Progesterone Troche",
        actives={"progesterone": 100.0},
        excipients=("peanut oil", "gelatin", "sucralose"),
        dose_unit="mg/day",
        min_dose=25.0,
        max_dose=200.0,
        requires_recent_labs=True,
    ),
    "TESTO-CREAM": Formulation(
        name="Testosterone Cypionate Topical Cream",
        actives={"testosterone cypionate": 100.0},
        excipients=("lipoderm base", "ethoxy diglycol"),
        dose_unit="mg/day",
        min_dose=5.0,
        max_dose=200.0,
        requires_recent_labs=True,
    ),
    "LDN-CAP": Formulation(
        name="Low-Dose Naltrexone Capsule",
        actives={"naltrexone hcl": 100.0},
        excipients=("microcrystalline cellulose", "lactose monohydrate"),
        dose_unit="mg/day",
        min_dose=0.5,
        max_dose=4.5,
        requires_recent_labs=False,
    ),
}


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def _matches(allergy: str, ingredient: str) -> bool:
    # Conservative: substring either way ("peanut" blocks "peanut oil").
    a, i = _norm(allergy), _norm(ingredient)
    return bool(a) and (a in i or i in a)


def check_allergies_and_excipients(
    emr_allergies: list[str], formulation: Formulation
) -> list[GuardrailCheck]:
    checks: list[GuardrailCheck] = []
    for rule, ingredients in (
        ("allergy_active", list(formulation.actives)),
        ("allergy_excipient", list(formulation.excipients)),
    ):
        hits = [f"{a} ~ {i}" for a in emr_allergies for i in ingredients if _matches(a, i)]
        checks.append(
            GuardrailCheck(
                rule=rule,  # type: ignore[arg-type]
                passed=not hits,
                reason=f"Allergy conflict: {', '.join(hits)}" if hits else "No conflicts",
            )
        )
    return checks


def check_dosage_thresholds(order: PrescriptionOrder, formulation: Formulation) -> GuardrailCheck:
    if _norm(order.dose_unit) != _norm(formulation.dose_unit):
        return GuardrailCheck(
            rule="dosage",
            passed=False,
            reason=f"Unit {order.dose_unit} does not match formulary unit {formulation.dose_unit}",
        )
    ok = formulation.min_dose <= order.dose <= formulation.max_dose
    return GuardrailCheck(
        rule="dosage",
        passed=ok,
        reason=(
            f"Dose {order.dose} {order.dose_unit} "
            f"{'within' if ok else 'outside'} {formulation.min_dose}-{formulation.max_dose}"
        ),
    )


def check_lab_recency(
    latest_lab_date: date | None, today: date, *, required: bool, max_days: int = LAB_MAX_AGE_DAYS
) -> GuardrailCheck:
    if not required:
        return GuardrailCheck(rule="lab_recency", passed=True, reason="Labs not required")
    if latest_lab_date is None:
        return GuardrailCheck(rule="lab_recency", passed=False, reason="No bloodwork on file")
    age = (today - latest_lab_date).days
    if age < 0:
        return GuardrailCheck(rule="lab_recency", passed=False, reason="Lab date is in the future")
    return GuardrailCheck(
        rule="lab_recency",
        passed=age <= max_days,
        reason=f"Latest bloodwork is {age} days old (max {max_days})",
    )


def run_clinical_guardrails(
    order: PrescriptionOrder,
    *,
    emr_allergies: list[str],
    latest_lab_date: date | None,
    today: date,
) -> GuardrailReport:
    """Run every rule (no short-circuit) so clinicians see all violations at once."""
    formulation = FORMULARY.get(order.formulation_code)
    if formulation is None:
        check = GuardrailCheck(
            rule="formulary",
            passed=False,
            reason=f"Unknown formulation {order.formulation_code}",
        )
        return GuardrailReport(passed=False, checks=[check])

    checks = [
        GuardrailCheck(rule="formulary", passed=True, reason=formulation.name),
        *check_allergies_and_excipients(emr_allergies, formulation),
        check_dosage_thresholds(order, formulation),
        check_lab_recency(latest_lab_date, today, required=formulation.requires_recent_labs),
    ]
    return GuardrailReport(passed=all(c.passed for c in checks), checks=checks)
