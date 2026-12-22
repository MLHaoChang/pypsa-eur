# H2 and ammonia walk 04: quiet read busy race

Status: ready-for-agent
Severity: major
Evidence: seen live in the app, 3 of 4 section opens

## What was seen

Opening Loads & demand shows "The power-quality check could not be read. Try again in a moment." GET power-quality answers 409 network_busy because a sibling GET holds the mutation lock for a few ms; the query never retries. Affects data-centre projects too.

## Where to look

pypsa-gui/backend/routers/campus_electrical.py _quiet_read tries the lock twice with no wait. Add a bounded wait (total 1 s or less) between attempts. Plan sent to GK B (113).

The card staying on the message for good is a second defect: after network_busy it should offer a retry (GK B (113) L6, UX 2).
