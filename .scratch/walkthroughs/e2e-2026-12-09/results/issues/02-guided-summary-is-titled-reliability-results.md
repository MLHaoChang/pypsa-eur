# Guided Results > Summary is titled 'Reliability results: Adequacy and failure-mode (FMEA) risk results'

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: minor
Area: results (e2e walkthrough 2026-12-09)

## What I saw

Guided, any solved template: Results opens on Summary. The page title is 'Reliability results' with the subtitle 'Adequacy and failure-mode (FMEA) risk results for the hub design.', above cost, emissions and capacity tiles and a 'The reliability study has not run' line. The other tabs name themselves ('Capacity expansion results', 'Commercial & finance results').

## Why it matters

The first thing a Guided user sees on Results describes something the page is not, and on a project whose reliability study has not run it reads as a missing result.

## Suggested fix

`pages/Results.tsx` (`hubHeader`, `guidedTitle`): Summary says 'Results summary' / 'What the run gave: cost, emissions, adequacy and capacities.' Held back: the code comment calls the shared header deliberate (P29) and `Results.uiMode.test.tsx:200` locks 'Reliability results' for Summary, so the owner decides.

Shots: shots/03-guided-summary-dark.small.png
