# Investment case asks for 'A solved project — Run the solve' right after Run study says 'Solved'

Status: done (seen 2026-12-22 on f11b1555: the case runs straight after Run study, on both templates)
Severity: major
Area: dc (walkthrough e2e-2026-12-09), step: Results → Investment case

## What happened

Guided Results shows 'Hour-by-hour operation: Solved' after the reliability study ran, but 'Run the investment case' answers 'needs: A solved project — Run the solve'. The user has just run a study; 'study' (reliability) and 'solve' (dispatch LP) are two different runs and nothing says so. The link does start the LP solve (it works), but the user has to discover the second run by being refused.

## Suggested fix

Say which run is missing ('the dispatch solve has not run for this design') and offer it from the same card, or run it as part of the investment case. Files: results/investment/investmentCaseNeeds.ts, hubDesign/cards/ResultsHeadline* (held by #2409/#2413), so not fixed here.

Shots: shots/13-invest.small.png
