# "Answer not checked" under every user message when checking is off

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: minor
Area: chat (walkthrough e2e-2026-12-09)

## What

Steps 4-6. Every user turn carries the label although the footer already says answer checks are not enabled on this server and the user never asked for them. It reads as a warning about every answer.

## Suggested fix

Show the label only when the user turned checking on, or only on assistant answers that claim numbers. Touches assurance wording (owner decisions on checked answers), so owner call.
