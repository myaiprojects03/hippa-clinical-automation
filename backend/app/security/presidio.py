"""Microsoft Presidio + deterministic regex PHI redaction and Zero-PHI enforcement."""

import re
from functools import lru_cache
from typing import Any

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_analyzer.nlp_engine import NlpEngineProvider
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

PHI_ENTITIES = [
    "PERSON",
    "US_SSN",
    "PHONE_NUMBER",
    "EMAIL_ADDRESS",
    "DOB",
    "STREET_ADDRESS",
]

SAFE_TOKEN_PATTERN = re.compile(
    r"\b(?:CASE-\d{4}-[A-Z0-9]{4,8}|PT-[A-Z0-9]{6,12}|(?:APIRX|LRX)-[A-Z0-9]{8})\b"
)

# Non-PHI structural workflow labels that small NER models occasionally misclassify as PERSON
SAFE_OPERATIONAL_LABELS = [
    "Dashboard",
    "Clinician HITL Dashboard",
    "Case Reference",
    "Workflow Queue",
    "Priority Level",
    "Operational Summary",
    "Priority",
    "Refill Request",
    "New Intake",
    "New Patient Intake",
    "Symptom Check-in",
    "Clinical Triage",
    "Refill Queue",
    "Urgent Escalation",
    "Approved for Pharmacy",
    "Hold - Clinical Review",
    "Clinical Review",
    "Lab Review Required",
    "Completed",
    "Shipped",
    "Summary",
    "Status",
    "Queue",
]

SSN_REGEX = re.compile(r"\b\d{3}-\d{2}-\d{4}\b|\bSSN[:\s#]*\d{9}\b", re.IGNORECASE)
DOB_REGEX = re.compile(
    r"(?:DOB|Date of Birth|Birthdate)[:\s-]*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{2,4})",
    re.IGNORECASE,
)
PHONE_REGEX = re.compile(r"(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}\b")
EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
ADDRESS_REGEX = re.compile(
    r"\b\d{1,6}\s+[A-Za-z0-9.\s]{2,40}\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Drive|Dr\.?|Lane|Ln\.?|Court|Ct\.?|Way|Parkway|Pkwy\.?)"
    r"(?:,?\s*(?:Apt\.?|Suite|Ste\.?|Unit|#)\s*[A-Za-z0-9-]+)?",
    re.IGNORECASE,
)


class PhiLeakDetectedError(ValueError):
    """Raised when raw PHI is detected attempting to cross into a Non-PHI zone."""

    def __init__(self, context: str, findings: list[str]) -> None:
        self.context = context
        self.findings = findings
        super().__init__(f"Zero-PHI violation blocked in {context}: {', '.join(findings)}")


@lru_cache
def _get_analyzer() -> AnalyzerEngine:
    """Build and cache a lightweight Presidio AnalyzerEngine using en_core_web_sm."""
    configuration = {
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
    }
    nlp_engine = NlpEngineProvider(nlp_configuration=configuration).create_engine()
    analyzer = AnalyzerEngine(nlp_engine=nlp_engine, supported_languages=["en"])

    dob_recognizer = PatternRecognizer(
        supported_entity="DOB",
        patterns=[
            Pattern(
                name="dob_labeled",
                regex=DOB_REGEX.pattern,
                score=0.95,
            )
        ],
    )
    address_recognizer = PatternRecognizer(
        supported_entity="STREET_ADDRESS",
        patterns=[
            Pattern(
                name="us_street_address",
                regex=ADDRESS_REGEX.pattern,
                score=0.90,
            )
        ],
    )
    ssn_recognizer = PatternRecognizer(
        supported_entity="US_SSN",
        patterns=[
            Pattern(
                name="us_ssn_strict",
                regex=SSN_REGEX.pattern,
                score=0.95,
            )
        ],
    )
    analyzer.registry.add_recognizer(dob_recognizer)
    analyzer.registry.add_recognizer(address_recognizer)
    analyzer.registry.add_recognizer(ssn_recognizer)
    return analyzer


@lru_cache
def _get_anonymizer() -> AnonymizerEngine:
    """Return a cached Presidio AnonymizerEngine."""
    return AnonymizerEngine()


def _scrub_known_identifiers(
    text: str, known_identifiers: dict[str, Any] | None
) -> tuple[str, list[str]]:
    """Deterministically redact exact known patient identifier values before NLP."""
    if not known_identifiers:
        return text, []

    redacted = text
    detected_types: list[str] = []

    field_tags = [
        ("full_name", "NAME"),
        ("first_name", "NAME"),
        ("last_name", "NAME"),
        ("dob", "DOB"),
        ("ssn", "SSN"),
        ("phone", "PHONE"),
        ("email", "EMAIL"),
        ("address", "ADDRESS"),
    ]
    # Also compose full_name if first + last are provided
    values: list[tuple[str, str]] = []
    first = str(known_identifiers.get("first_name") or "").strip()
    last = str(known_identifiers.get("last_name") or "").strip()
    if first and last:
        values.append((f"{first} {last}", "NAME"))

    for key, tag in field_tags:
        val = str(known_identifiers.get(key) or "").strip()
        if len(val) >= 3:
            values.append((val, tag))

    # Replace longest values first to avoid partial leftover tokens
    values.sort(key=lambda item: len(item[0]), reverse=True)
    for val, tag in values:
        pattern = re.compile(re.escape(val), re.IGNORECASE)
        if pattern.search(redacted):
            redacted = pattern.sub(f"<REDACTED_{tag}>", redacted)
            detected_types.append(tag)

    return redacted, detected_types


def _scrub_regex_fallback(text: str) -> tuple[str, list[str]]:
    """Apply deterministic regex redaction for structured identifier formats."""
    detected: list[str] = []
    rules = [
        (SSN_REGEX, "<REDACTED_SSN>", "US_SSN"),
        (EMAIL_REGEX, "<REDACTED_EMAIL>", "EMAIL_ADDRESS"),
        (PHONE_REGEX, "<REDACTED_PHONE>", "PHONE_NUMBER"),
        (DOB_REGEX, "<REDACTED_DOB>", "DOB"),
        (ADDRESS_REGEX, "<REDACTED_ADDRESS>", "STREET_ADDRESS"),
    ]
    result = text
    for pattern, replacement, entity in rules:
        if pattern.search(result):
            result = pattern.sub(replacement, result)
            detected.append(entity)
    return result, detected


def redact_phi(text: str, known_identifiers: dict[str, Any] | None = None) -> tuple[str, list[str]]:
    """Redact direct PHI identifiers from clinical text using known values + regex + Presidio."""
    if not text:
        return "", []

    working_text, known_hits = _scrub_known_identifiers(text, known_identifiers)
    working_text, regex_hits = _scrub_regex_fallback(working_text)

    analyzer = _get_analyzer()
    anonymizer = _get_anonymizer()

    results = analyzer.analyze(
        text=working_text,
        entities=PHI_ENTITIES,
        language="en",
        score_threshold=0.5,
    )
    operators = {
        "PERSON": OperatorConfig("replace", {"new_value": "<REDACTED_NAME>"}),
        "US_SSN": OperatorConfig("replace", {"new_value": "<REDACTED_SSN>"}),
        "PHONE_NUMBER": OperatorConfig("replace", {"new_value": "<REDACTED_PHONE>"}),
        "EMAIL_ADDRESS": OperatorConfig("replace", {"new_value": "<REDACTED_EMAIL>"}),
        "DOB": OperatorConfig("replace", {"new_value": "<REDACTED_DOB>"}),
        "STREET_ADDRESS": OperatorConfig("replace", {"new_value": "<REDACTED_ADDRESS>"}),
    }
    anonymized = anonymizer.anonymize(
        text=working_text,
        analyzer_results=results,
        operators=operators,
    )
    presidio_hits = [res.entity_type for res in results]
    all_detected = sorted(set(known_hits + regex_hits + presidio_hits))
    return anonymized.text, all_detected


def find_phi_violations(text: str, known_identifiers: dict[str, Any] | None = None) -> list[str]:
    """Scan text destined for Non-PHI zones (Trello, audit_logs) and return entity types found."""
    if not text:
        return []

    # Mask safe opaque IDs and localhost dashboard URLs so they do not trigger false positives
    cleaned = SAFE_TOKEN_PATTERN.sub("OPAQUE_ID", text)
    cleaned = re.sub(r"https?://localhost:\d+/\S*", "INTERNAL_URL", cleaned)
    cleaned = re.sub(r"<REDACTED_[A-Z_]+>", "", cleaned)

    violations: list[str] = []

    if known_identifiers:
        for key in ("first_name", "last_name", "dob", "ssn", "phone", "email", "address"):
            val = str(known_identifiers.get(key) or "").strip()
            if len(val) >= 3 and re.search(re.escape(val), cleaned, re.IGNORECASE):
                violations.append(f"KNOWN_{key.upper()}")

    for pattern, label in [
        (SSN_REGEX, "US_SSN"),
        (EMAIL_REGEX, "EMAIL_ADDRESS"),
        (PHONE_REGEX, "PHONE_NUMBER"),
        (DOB_REGEX, "DOB"),
        (ADDRESS_REGEX, "STREET_ADDRESS"),
    ]:
        if pattern.search(cleaned):
            violations.append(label)

    analyzer = _get_analyzer()
    results = analyzer.analyze(
        text=cleaned,
        entities=PHI_ENTITIES,
        language="en",
        score_threshold=0.65,
        allow_list=SAFE_OPERATIONAL_LABELS,
    )
    for res in results:
        violations.append(res.entity_type)

    return sorted(set(violations))


def assert_zero_phi(
    text: str,
    context: str,
    known_identifiers: dict[str, Any] | None = None,
) -> None:
    """Raise PhiLeakDetectedError if any direct PHI identifier is found in text."""
    findings = find_phi_violations(text, known_identifiers=known_identifiers)
    if findings:
        raise PhiLeakDetectedError(context=context, findings=findings)
