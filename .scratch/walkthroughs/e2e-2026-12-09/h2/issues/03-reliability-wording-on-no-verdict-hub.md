# H2 hub walk 03: reliability wording on no verdict hub

Status: needs-triage
Recheck 2026-12-22 (f11b1555): unchanged: toast "Reliability study finished".
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

After Run study on an H2 hub the toast says 'Reliability study finished' and the results card says 'From the reliability study, <date>'. The same card says 'No reliability verdict for this site type'.

## Why it matters

Two statements contradict each other. The user ran 'the study' to learn whether hydrogen delivery is met and what it costs.

## Suggested fix

For templates with no reliability verdict use 'Study finished' and 'From the study'. The name is a global constant ('Reliability study' in utils/runStatus.ts lines 63 and 183, and components/SourceRunLine.tsx), not per template, and the results card is in #2409's files. A per-template run name needs the template kind passed through; not a small change.
