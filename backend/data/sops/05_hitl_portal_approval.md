# SOP-05 Human-in-the-Loop Approval for Legacy Pharmacy Portals

## Scope
Applies to compounding pharmacies without an API, where orders are entered by the browser automation agent.

## Agent Behaviour
The agent logs in, enters patient demographics and the formulation, and verifies every field on the portal review page against the EMR prescription. It captures a screenshot and stops before clicking Submit Order.

## Clinician Verification
The clinician compares the screenshot with the EMR prescription in the split-view, confirming patient name, date of birth, each ingredient and percentage, dose, quantity, refills, and directions. Approve & Dispatch submits the order; Reject cancels it and moves the card to Hold - Clinical Review.

## Never Allowed
The agent never submits without an explicit approval recorded for that case. If field verification fails, the order is placed on hold and never shown for approval.

## Expiry
A paused portal session expires after 24 hours or if the backend restarts; the order must then be re-dispatched.
