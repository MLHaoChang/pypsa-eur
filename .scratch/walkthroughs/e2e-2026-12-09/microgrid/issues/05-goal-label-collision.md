# Reliability bar: '0' and 'Goal' labels collide at the left edge

Status: needs-triage
Severity: polish
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Step 10 (Guided, light and dark). Under the shortfall bar with goal 3 h/yr on a 105 h/yr axis, the axis label '0' and the goal tick label 'Goal' print as '0Goal'.

## Why it matters

Reads as a typo on the headline chart.

## Suggested fix

Offset the goal label when it is within about 5% of the axis start. File: `hubDesign/cards/ResultsHeadline*` - for GR 11 (#2413 owns it).
