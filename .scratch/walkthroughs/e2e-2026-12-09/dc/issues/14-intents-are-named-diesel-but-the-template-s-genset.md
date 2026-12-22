# Intents are named 'diesel' but the template's gensets burn gas

Status: done (rechecked 2026-12-22 in the app: the intents read "Replace the gensets", "Keep the gensets ...", with no "diesel")
Severity: polish
Area: dc (walkthrough e2e-2026-12-09), step: Grid study → Intent comparison

## What happened

Intents A–D read 'Replace diesel', 'Keep diesel + MV smoothing BESS', 'Keep diesel, no new BESS'; the DC template's fixed gensets are carrier gas (Assets: gas 40 MW). Check whether the labels are deliberate generic wording from the spec.

## Suggested fix

Say 'generators' (or follow the project's genset carrier). Owner/DC spec call.

Shots: shots/52-gridstudy.small.png
