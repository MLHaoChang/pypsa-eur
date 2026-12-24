# Microgrid: investment case NPV +1.65 m and IRR 10.3 % with no word about the reliability verdict 'Not certified'

Status: needs-triage (rechecked 2026-12-22 on f11b1555: still there, by reading)
Severity: polish
Area: finance-2 (e2e walkthrough 2026-12-09)

## What I saw

Microgrid template, Run study: the Results verdict reads 'Not certified: about 87.6 h/yr of shortfall vs a 3 h/yr goal'. After the dispatch solve, 'Run the investment case' answers NPV 1,653,691 and equity IRR 10.34 %, payback 6.9 years, with nothing on the page saying the design does not meet its goal (the case values the solve as run; DC-02 (a) keeps the earlier reliability headline labelled).

## Why it matters

A positive NPV for a hospital island that misses its goal by 85 h/yr reads as a recommendation.

## Suggested fix

One sentence under the headline returns when the last reliability study did not certify the design ('The reliability goal is not met: see Reliability'). Needs a ruling on where it goes; finance and reliability results meet here.

Shots: shots/10-microgrid-investment-case.small.png
