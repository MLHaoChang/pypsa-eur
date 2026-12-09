# Run sensitivities on the data-centre case never starts: 'unsaved edits', then 'differs from the open one'

Status: needs-triage
Severity: major
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Data-centre template, Run study, the dispatch solve, 'Run the investment case' (NPV -17.78 m), Investment case > Run sensitivities. First answer: 'Not started: save the project first: the steps solve its saved copy, and it has unsaved edits', while the sidebar reads 'Saved' and the status bar '0 unsaved changes'. After pressing Save (header button), the answer becomes 'Not started: the saved project differs from the open one: save it first' and stays so on every retry (reproduced twice, clean solve, IC, save, run). Backend: POST /api/results/investment_case/sensitivities 409; `ics.saved_base` raises `StepStale` (fingerprint or `same_dispatch` differs between the saved copy and the live network).
The IPP case runs all 10 steps (about 10 s each), so the cause is specific to the data-centre network (a solved dispatch or campus result that does not round-trip through the saved file).

## Why it matters

The tornado is unreachable for the data-centre case: the user is told to save, saves, and is told the same again. The first message also contradicts the 'Saved' indicators.

## Suggested fix

Needs the owner of `services/ic_sensitivity.py` (GK B) to say which of the three checks fails on the DC network (`_network_input_fingerprint`, the assumption parts, `same_dispatch`) and why. Separately make the 'unsaved edits' test use the same dirty flag as the sidebar.

Shots: shots/04-dc-sensitivities-not-started.small.png
