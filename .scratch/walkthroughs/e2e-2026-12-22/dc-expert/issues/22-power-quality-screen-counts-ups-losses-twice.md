# Power-quality screen counts UPS losses twice

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

36 MW IT: units add to 47.88 MW against a 46.8 MW facility. At Sk 2000 MVA, X/R 5, plant on: TDD 5.82 % fail; 3.80 % pass without the double count.

## Cause and suggested fix

`services/study_chain/pq_check.py:141-158`. 3 to 5 lines; engine rule, ask GK A. Repro: repro/rev-c/pq_loss.py
