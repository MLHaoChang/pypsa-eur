# H2 and ammonia walk 05: expert build says nothing expanded

Status: needs-triage
Severity: major
Evidence: seen live in the app

## What was seen

After a Guided study, Expert Capacity expansion > Build shows new investment 6.32 M and below it "0 assets expanded. No assets had capacity expansion", while 28.3 MW wind and 55.9 MW solar were built (Guided and Summary show them). Load flow says "The network has not been solved" on the same page.

## Where to look

pypsa-gui/frontend/src/pages/results/CapacityExpansion.tsx takes p_nom_opt from the live, unsolved network rows; the KPIs come from the study solve (TE2E-30-2). Read the sizes from the served solve.
