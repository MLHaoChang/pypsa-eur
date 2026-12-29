# 'Not available for this run' tiles tell the admin to ask an administrator, with no route to the setting

Status: needs-triage (rechecked 2026-12-22: still present)
Severity: polish
Area: results (e2e walkthrough 2026-12-09)

## What I saw

On this dev installation (signed in as the admin) the headline row shows LCOE (real) and Curtailment rate as 'Not available for this run: Checked figures are off on this installation; an administrator can turn them on.' That is 2 of 5 tiles on the data-centre case and 1 of 4 on the microgrid. Both are identical in Guided, Expert, light and dark. The LCOE tile adds a link to the Investment case.

## Why it matters

The reader is the administrator and the sentence names no setting or place. 'Checked figures' is not a term used anywhere else on the page. A tile that is permanently unavailable on an installation is better collapsed to one line than repeated as a card.

## Suggested fix

Name where the switch is (or link to it for an admin), say once above the row instead of per tile, and use the page's own words ('figures with a stated check'). The text is in `backend/services/results/headline_kpis.py` (`SWITCHED_OFF`); the earlier walk (2026-11-17 issue 06) added the LCOE pointer only. The NPV/IRR tiles are FIN-10's, not touched here.

Shots: shots/03-guided-summary-dark.small.png
