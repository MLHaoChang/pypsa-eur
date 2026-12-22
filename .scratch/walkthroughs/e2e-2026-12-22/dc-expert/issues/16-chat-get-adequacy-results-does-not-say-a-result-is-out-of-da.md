# Chat get_adequacy_results does not say a result is out of date

Status: needs-triage
Severity: major
Area: data-centre template, Expert mode (e2e-2026-12-22)
Evidence: code review (reproduced by script; not rechecked in the app)

## What happened

Load 30 to 120 MW after a solve: the route's header says `out_of_date`; the tool still returns `met: True` with no note.

## Cause and suggested fix

`services/chat_tools.py:4588` drops `X-Results-State`. About 10 lines. Repro: repro/rev-e/test_adequacy_note.py
