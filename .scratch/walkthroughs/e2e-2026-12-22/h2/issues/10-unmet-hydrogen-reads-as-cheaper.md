# H2 and ammonia walk 10: unmet hydrogen reads as cheaper

Status: needs-triage
Severity: major
Evidence: reproduced in-process by a code-review subagent; not seen live

## What was seen

eh_h2_hub, electrolyser 60 to 10 MW: 159,432 of 219,000 MWh H2 unmet, status done, target ok, no finding, yearly cost falls from 7.6 M to 4.4 M. Guided says "Check instead: whether the hydrogen delivery is met" but never shows the shortfall.

## Where to look

eh_review.py has no rule; pypsa-gui/frontend/src/pages/hubDesign/cards/ResultsCard.tsx shows nothing.

## Repro

`../repro/`: rev-study/test_unmet.py, rev-study/fe/repro.test.tsx
