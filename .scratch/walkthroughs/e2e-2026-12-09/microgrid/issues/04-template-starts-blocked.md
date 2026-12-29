# Every ready-made example starts 'Not ready to run' because it has no site location

Status: needs-triage (rechecked 2026-12-22: still there)
Severity: minor
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Step 9 (Guided) on a new `eh_microgrid` project: 'Not ready to run: Project & site: The site has no location'. Run study is disabled until coordinates are typed, although the data is synthetic and illustrative.

## Why it matters

A first-time user cannot press Run on an example without finding the location box (see 03).

## Suggested fix

Give the synthetic templates a placeholder site (labelled 'assumed'), or keep the gate and say so in the Start card. Touches `eh_templates.py` (DC 03 in flight): owner call.
