# H2 and ammonia walk 03: data centre cards on hydrogen hub

Status: ready-for-agent
Severity: minor
Evidence: seen live in the app

## What was seen

Guided Loads & demand on eh_h2_hub shows "How the load moves ... Generate the load profile"; Assets & sizing shows "The candidates could not be read. Retry" (GET dc-load answers 422, not a data centre).

## Where to look

Gate LoadSmoothingBlock (SectionView.tsx) and DcCandidateFields (DcSetupFields.tsx) with useIsDcProject. The Expert section in CampusElectricalPanel.tsx is in open PR files (#3037 set): leave it alone.
