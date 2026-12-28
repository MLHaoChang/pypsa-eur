# Re-applying a preset by chat drops values the user stated

Status: needs-triage
Severity: minor
Area: IPP and investment (e2e walkthrough 2026-12-22)

## What I saw

`services/business_case/presets.py:198` keeps only price and quantity. `linked_share` 0.8 becomes empty (100 % sold), `indexation` 0 becomes 0.02, `life_years` 20 becomes 30, `start_year` and `derating` are cleared. By reading, the card has no row for `linked_share` or `start_year`.

## Suggested fix

Keep every stated, not assumed, field. Repro: `../repro/rev-b/repro_keep_stated.py.txt`.
