# The TRGC (SAGC) compliance chain shows on a Berlin site whose scorecard applies EU RfG/DCC

Status: needs-triage
Severity: major
Area: grid (e2e walkthrough 2026-12-09)

## What I saw

Expert > Grid study shows 'Grid compliance (TRGC)', 25 deliverables, on a data-centre project at 52.5 N, 13.4 E. The scorecard and the results tab name EU RfG (2016/631) and DCC (2016/1388), Continental Europe. The tracker is the same chain whichever code applies. The same chain shows on the off-grid island (microgrid walk 07) and a US-coordinate site was already filed (DC walk, DC-07).

## Why it matters

The chain is the public SAGC/TRGC submission process. On an EU or US site it asks for deliverables of a code that does not apply, and the TSO named in it is not the site's.

## Suggested fix

Owner call: show the tracker only when the SAGC/TRGC profile is the code in force, or label it 'SAGC/TRGC process' with a line saying which code the scorecard uses. Needs the profile to be a project setting first (DC-07).
