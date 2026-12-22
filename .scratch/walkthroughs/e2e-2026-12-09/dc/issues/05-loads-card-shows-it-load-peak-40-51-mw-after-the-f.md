# Loads card shows it_load peak 40.51 MW after the form said IT load 36 MW

Status: needs-triage (2026-12-22: the create form no longer asks for the IT load; the card beside the 34.49 MW peak shows 36 MW, the difference still unexplained)
Severity: minor
Area: dc (walkthrough e2e-2026-12-09), step: Loads & demand

## What happened

The setup form asks for 'IT load: MW of IT equipment, at the rack input' (default 36). Section 4 lists it_load 'Peak load: 40.51 MW', cooling 13.5 MW at the Phoenix-like test site, offices 1.6 MW, with no line saying what the 4.5 MW difference is (workload peak above the hourly mean? UPS loss?). A user comparing the two numbers cannot tell whether the input was honoured.

## Suggested fix

One sentence under the loads list: 'IT 36 MW × workload peak = 40.5 MW; cooling follows ambient; PUE at design 1.3'. Needs the DC load owner to confirm the cause first.

Shots: shots/10-loads.small.png
