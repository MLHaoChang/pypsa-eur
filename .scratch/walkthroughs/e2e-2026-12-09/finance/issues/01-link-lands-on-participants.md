# Guided 'Investment case ›' opens the Participants tab, not the Investment case

Status: fixed in PR (e2e 2026-12-22 ipp-finance)
Severity: minor
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Step 10 (Guided Results, IPP after the investment case ran). The 'Investment case ›' button under the NPV tile opens Results > Commercial & finance > Investment case, but the inner tab selected is Participants (a who-pays-whom table). The user has to find the 'Investment case' inner tab among five. Shot 04.

## Why it matters

A link named for a result that lands on a different one reads as broken; the NPV the user came to check is one more click away.

## Suggested fix

`hubDesign/cards/PlantResult.tsx:36` calls `showResultsTab('investment', { from: 'Results' })`; pass `section: 'case'` (`InvestmentTab.tsx` already reads the requested section). The file is in #2409 (PG 14) territory, so it is filed, not fixed here: hand it to PG 14. `BusinessCaseRun.tsx:121` has the same link text; check it too.
