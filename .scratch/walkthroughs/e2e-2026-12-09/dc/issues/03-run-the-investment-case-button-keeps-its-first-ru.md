# 'Run the investment case' button keeps its first-run label after a result is shown

Status: needs-triage (still so on 2026-12-22, f11b1555)
Severity: minor
Area: dc (walkthrough e2e-2026-12-09), step: Results → Investment case

## What happened

After the case ran, NPV −€18 m is shown and the card still has a red 'Run the investment case' button and the 'compared with…' line, with no 'run again', date or 'based on this solve' note.

## Suggested fix

Label it 'Run again' with the run time once a result exists. File: ResultsHeadline* (held).

Shots: shots/16-invest-done.small.png
