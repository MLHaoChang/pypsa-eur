# The assistant's series card does not show that prices changed

Status: needs-triage
Severity: polish
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

Replacing € 50 with € 5,000 on the same hours gives identical cells (`harness/edit_card_library.py:265`). Also `import_library_series` describes `timezone` wrongly (`harness/catalogue.py:3250`): a model that follows it is refused.

## Suggested fix

Add min, mean and max. Repro: `../repro/rev-d/test_series.py.txt`.
