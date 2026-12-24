# Shared walk 19: Expert "Access and approvals" says writes need no card, but an edit shows one

Status: needs-triage
Severity: minor
Area: shared layer (e2e-2026-12-22)

## What happens

`update_component` raises a "CONFIRM · WRITE" card in Expert.

## Where

`harness/access.py` reads the tier policy, not the edit card. Fix with 09.

## Evidence

Browser, as admin; the card also seen over the API.
