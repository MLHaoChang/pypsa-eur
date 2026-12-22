# H2 and ammonia walk 19: expert study panel not marked stale

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

Study run, then an edit (load, electrolyser, tariff, CO2 price, VoLL, discount rate): Guided marks it out of date, the Expert reference-design panel does not, though the API says stale.

## Where to look

pypsa-gui/frontend/src/pages/results/EhReferenceDesignPanel.tsx:1773 waits for `stale`; use edited_since_study.

## Repro

`../repro/`: rev-study/test_stale.py, rev-study/fe/repro.test.tsx
