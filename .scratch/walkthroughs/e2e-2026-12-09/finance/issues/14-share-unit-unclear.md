# Business-case 'Share' of all capital cost does not say fraction or percent

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: polish
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

The Insurance preset line has a 'Share' input, unit 'share'; typing 0.5 was read as 50 % a year, giving an NPV of about -433 M. A hint 'a fraction: 0.01 = 1 %' would have caught it.

## Why it matters

A silent 50x error in the biggest number on the page.

## Suggested fix

Add the unit hint in `BusinessCaseLines.tsx`; consider a refusal above an implausible share.
