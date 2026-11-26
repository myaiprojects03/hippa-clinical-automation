# SOP-06 PHI Handling and Minimum Necessary Standard

## Principle
Staff and systems access only the minimum protected health information needed for the task, in line with the HIPAA Privacy Rule minimum necessary standard.

## Storage
Direct identifiers (name, date of birth, SSN, phone, email, address) are stored only in the encrypted patient vault using AES-256-GCM. Operational records reference patients by opaque tokens such as PT-XXXXXXXX.

## AI Processing
Clinical text is de-identified with Presidio and regex rules before it is sent to any large language model. Identifiers are never included in prompts.

## Breach Reporting
Any suspected exposure of PHI must be reported to the Privacy Officer within 24 hours of discovery.
