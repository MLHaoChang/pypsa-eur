# Staged form lets the user pick Batteries, notes it will be refused, then refuses on Create

Status: needs-triage (2026-12-22: the create form no longer offers a backup mode; recheck Batteries in the Backup and power card)
Severity: polish
Area: dc (walkthrough e2e-2026-12-09), step: Create form (staged)

## What happened

Backup mode 'Batteries' shows 'Create refuses Batteries on this example at the default PUE: pick Hybrid.' Create stays enabled and the server answers 422 with a clear sentence ('the 2027 peak is 16.7 MW … above the 15 MW energized import … Pick Hybrid or Gensets'). Clear, but it is a known dead end: the sentence is correct, the button should not be offered.

## Suggested fix

Disable Create (with the sentence as its reason) while the combination is known to fail; the rule lives server-side, so needs a small read route or shared constant. Check with GK B before touching dcLoadForm.ts validation.

Shots: shots/41-staged-batteries-dark.small.png, shots/44-batteries-refused.small.png
