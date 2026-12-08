# H2 hub walk 03: reliability wording on no verdict hub

Status: ready-for-agent
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: fix-small)

## What was seen

After Run study on an H2 hub the toast says 'Reliability study finished' and the results card says 'From the reliability study, <date>'. The same card says 'No reliability verdict for this site type'.

## Why it matters

Two statements contradict each other. The user ran 'the study' to learn whether hydrogen delivery is met and what it costs.

## Suggested fix

For templates with no reliability verdict use 'Study finished' and 'From the study'. Find the strings with grep 'Reliability study finished' in frontend/src; leave pages/results/ and ResultsHeadline* alone (#2409, #2413).
