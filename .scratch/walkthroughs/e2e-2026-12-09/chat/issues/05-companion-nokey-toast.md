# Opening the in-page companion with no key shows a 'Continuous speech is not enabled' error toast

Status: needs-triage (2026-12-22: not rechecked)
Severity: minor
Area: chat (walkthrough e2e-2026-12-09)

## What

Step 3. The companion popover says 'Model key is not configured' and an error toast about speech (a flag-off feature) appears at once; the page also shows 'Set up the assistant' twice (hub banner and companion).

## Suggested fix

Do not toast for a feature that is off; one setup prompt. In companion files owned by #2406: filed, not fixed.
