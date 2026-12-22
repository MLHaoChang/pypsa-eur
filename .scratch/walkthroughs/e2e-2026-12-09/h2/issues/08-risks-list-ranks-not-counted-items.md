# H2 hub walk 08: risks list ranks not counted items

Status: needs-triage
Recheck 2026-12-22 (f11b1555): partly fixed: rank numbers no longer seen in the text; two of three rows still carry no figure.
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

'Biggest risks': 1 Grid import about EUR 142 k per year; 2 Electrolyser, not counted (outside the electricity metric); 3 Fuel cell, not counted.

## Why it matters

For a hydrogen hub the electrolyser is the main asset; two of three ranked risks carry no number.

## Suggested fix

Rank only items with a figure, and add a one-line hydrogen-side risk (offtake shortfall) when the engine has it.
