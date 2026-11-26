# SOP-02 Allergy and Inactive Excipient Verification

## Purpose
Prevents dispensing a compound that contains an active ingredient or an inactive excipient the patient is allergic to.

## Source of Truth
The EMR AllergyIntolerance list is the only source of truth for allergies. Allergies reported on intake forms are synced into the EMR before any order is evaluated.

## Excipient Review
Every formulation in the clinic formulary lists its inactive excipients (bases, oils, fillers, preservatives). Excipients are checked exactly like active ingredients. Common high-risk excipients include peanut oil in progesterone troches, lactose monohydrate in capsules, and propylene glycol in topical creams.

## Matching Rule
Matching is conservative: an allergy such as "peanut" blocks any ingredient containing that word, such as "peanut oil". A possible false positive is always sent to clinician review rather than dispensed.

## When a Conflict Is Found
The order is halted automatically, the Trello card moves to Hold - Clinical Review, and the prescriber must either select an alternative formulation or document an override in the EMR.
