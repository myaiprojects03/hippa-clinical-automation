# SOP-04 Abnormal Lab Result Handling

## Trigger
When the EMR files a DiagnosticReport whose results carry an abnormal interpretation flag (H high, L low, HH or LL critical, A abnormal), lab gating runs automatically.

## Automatic Pause
All of the patient's pending orders that have not yet been sent to a pharmacy are paused, including orders waiting for clinician approval. Their Trello cards move to Lab Review Required and the EMR MedicationRequest is set to on-hold.

## Clinician Follow-Up
A clinician must review the abnormal result within 1 business day, contact the patient if values are critical (HH or LL), and decide whether to adjust the dose, change formulation, or resume the original order.

## Normal Results
Normal results are filed and logged; no workflow change occurs.
