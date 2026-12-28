# Island Microgrid example fails its own reliability goal out of the box, and the top recommendation is circular

Status: needs-triage (rechecked 2026-12-22: still there; following the advice also drops the feeder finding, `eh_review.py:174-196` and `_Rerun.with_`)
Severity: major
Area: microgrid (e2e walkthrough 2026-12-09)

## What I saw

Step 9-10 (Guided). A fresh `eh_microgrid` project, site location set, Run study: verdict reads "Not certified: about 87.6 h/yr of shortfall vs a 3 h/yr goal, driven by Hospital feeder". Improve lists as IMPORTANT "run the reliability study again" with aim "size the local capacity that islanded operation needs" - the study that just ran. The only actionable item (second feeder at the hospital) is a WORTH DOING card below it.

## Why it matters

A new user's first result on the flagship island example is a red failure with a next step that repeats what they just did. The example's blurb promises an island that keeps its hospital running.

## Suggested fix

Either size the template so the goal is reachable (the 0-12 MW diesel candidate was `none built`, the bess 7.52 MW), or make the Improve card name the hospital-feeder fix first and drop 'run again' when the verdict came from that same run. Touches `eh_templates.py` (DC 03 in flight) and the Improve card text; owner call on which.
