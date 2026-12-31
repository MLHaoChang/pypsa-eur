# Sensitivities say '10 runs, one after another, minutes each' but a step takes about 10 s

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there; 10 steps took 137 s, about 14 s each)
Severity: polish
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

IPP: the ten steps ran in about 100 s in total (first step 'Running' at 5 s, 'Finished' by 15 s). The text under the heading says 'minutes each' before the run and after it.

## Why it matters

A user decides whether to wait or to start another job from that sentence.

## Suggested fix

State the measured step time after a run, or 'about as long as the last optimisation took' (9.5 s here). `SensitivitiesSection.tsx`.

Shots: shots/05-ipp-tornado-light.small.png
