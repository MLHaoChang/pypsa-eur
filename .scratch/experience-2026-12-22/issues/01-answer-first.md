# Results open with the answer

Status: needs-triage; partly done, checked 2026-12-30; left: The summary now leads with the study verdict, but the adequacy card can still show a green cap, and the shortfall-against-goal bar, supply chart and folded assumptions are missing.
Size: L
Changes an owner decision: No. Restores guided-results spec §2 (assumptions as one collapsed group); keeps the synthetic-data line by the verdict.

## What was seen

Guided §10 shows 16 to 17 assumptions between the verdict and the first figure. On the hydrogen hub the VERDICT label is followed by assumptions, and hydrogen cost appears twice (€ 1.60/kg and € 1.6/kg) further down. Expert Summary for the data centre says "0 MWh unserved of 416.46 MWh allowed", partly in green, while Guided says "Not certified: about 44.4 h/yr of shortfall vs a 3 h/yr goal" for the same study. The energy-cap line wins in `SummaryTab.tsx` whenever an adequacy payload exists.

## What it should do

- [ ] Both modes open with the same verdict sentence, then the shortfall-against-goal bar.
- [ ] Expert Summary adds one supply-by-carrier chart beside it.
- [ ] The Adequacy card gives the study's shortfall first. The energy cap is the solve's own check, in muted text, never green beside a failed goal. (The Reliability row is being fixed elsewhere: see Notes.)
- [ ] A hub with no reliability verdict leads with its product cost and output, shown once.
- [ ] Assumptions fold into one line below the figures, with the count and how many move the result.
- [ ] The synthetic-data line stays beside the verdict. This is a standing rule: a demo-data label stays visible wherever a total uses demo data, in both modes (#1174, #1194). The prototype folds it away: do not copy that.

## Notes

Work in flight: the DC Expert frontend fixes (branch `claude/dc-expert-frontend-fixes`, plan seen by UX 2 on 2026-12-22) make the Expert Summary Reliability row lead with Guided's headline sentence, then "In the dispatch solve: …". Start after it lands. What is left here is the bar, the supply chart, the Adequacy card, the assumptions fold and the hub with no verdict.

Builds on guided-results 05 (verdict on Expert Summary), h2 walk 04 and 06. New here: the order, the bar and the picture. "Is the hydrogen delivery met" has no figure today; it needs a backend fact.

## Shots

![01-guided-dc-before](../shots/01-guided-dc-before.small.png)
![01-guided-dc-after](../shots/01-guided-dc-after.small.png)
![01-guided-h2-dark-before](../shots/01-guided-h2-dark-before.small.png)
![01-guided-h2-dark-after](../shots/01-guided-h2-dark-after.small.png)
![01-expert-summary-dc-before](../shots/01-expert-summary-dc-before.small.png)
![01-expert-summary-dc-after](../shots/01-expert-summary-dc-after.small.png)
