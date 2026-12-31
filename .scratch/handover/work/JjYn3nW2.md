# State note: builder of task 83 (stopped on the coordinator's order, 31 Dec)

- Role: builder, task 83 (planned stops and restart times of process units count). Session session_01G7qCujKpGGBbNnJjYn3nW2. Reviewers' answers now go to session_01G7qCunEoU4EQ21Nzw9RPkd.
- Order: .scratch/integrated-tool-2026-12-31/issues/83-*.md. Gatekeeper GK A2, second reader SP18. Three PRs (GK A2 (14); the coordinator agreed).

## PRs
- **PR 1, #3625**, branch claude/process-planned-stops, head 5f6ee48e7170ca236dcac3fc2dfa3088260b5b78. Planned stops in the product simulation, names, one placing rule.
  - GK OK @5f6ee48e (09:30Z), SECOND PASS OK @5f6ee48e (09:28Z), both on the PR.
  - **Open: Security.** SECURITY OK is on 84b64fcc and reads stale by one commit (5f6ee48e7, product_system.py `_with_stops` and one test). Asked for a fresh OK at about 10:30Z; no answer yet.
  - CI on 5f6ee48e: all completed. premerge.sh at 10:28Z: blocked on "SECURITY OK missing; own tests skipped, needs the batch's full test; overlap: 1 code file" (pypsa-gui/backend/routers/results.py; no conflict; premerge tests the overlap once the reviews are complete).
  - Next: after Security's OK run `scripts/coord/premerge.sh 3625` and send the merge lead `ready for batch 5f6ee48e7170ca236dcac3fc2dfa3088260b5b78` with the output.
- **PR 1b, #3667**, branch claude/process-stops-in-plan, head 48c775095103c02207997d6bf3c209586d12f495, label lands-in-batch, built on #3625. Planned stops in the plan on every solve path.
  - Owner decision PROCESS-STOPS-1 (31 Dec, 10:43Z): go live as built. The table is in the PR text.
  - Review asked of GK A2 and SP18 (messages, about 10:50Z). Not asked yet: GK app (9) for the 7 lines in services/workflow_tools.py (`_walk_digests`, part "planned-stops/1"); Security (needed or not).
  - Not run on this head: scripts/coord/prepush.sh, mp-code-review. CI not looked at.
- **PR 2, restart time: not started.**

## Unpublished
- Nothing. Both branches are pushed at the heads above.

## What PR 2 needs (rulings of GK A2 (14) and SP18, not on GitHub)
- `links.restart_time_h` into `product_system.Machine` (None = not entered). Not entered is named in the result ("restart time not entered: counted as none"), never read as 0 without a word.
- One function extends every drawn outage of a machine by its restart hours before the draws reach `Dispatch.run`; `product_reliability._years` and `product_range._worst_year` use the same one. A trip of 1 h with a restart of 4 h loses 5 h.
- Overlapping extended outages join; no hour counts twice. An outage that runs over the year's end keeps its restart. Restart hours may pass inside a planned window.
- Hours, not time steps. A restart that is not whole hours is rounded up, and the hours used are shown.
- No restart after a planned stop: the window holds it. The help text and the result say so (the note NOTE_PLANNED in product_reliability.py already does).
- Only a stop forced by missing supply waits max(min_down_time, restart hours) (`Unit.least_off`); a planned stop of the dispatch keeps min_down_time.
- A link without on/off states has no `Unit`: a supply trip there has no restart wait. If its restart time is entered and not counted, name it, and the result is not "reached".
- Say beside the assumed ranges (assumed_ranges.py) that surveyed downtime may already include the restart; it applies at both ends.
- By hand: an outage to the end of the period; a second failure inside the restart; a failure that ends inside a planned window.
- Table before live: the concentrator's product figures move (mills 4 h) on a direct call of product_reliability; ammonia sets no restart time. No page calls the product simulation yet.

## Facts
- No route or worker calls the product simulation. No template stores a maintenance window. Both templates as shipped run on hours that stand for the year, where the plan places no stop.
- Table runs: script and logs are in this session's container only; the figures are in #3667.

## Limits to know (also in the PR texts)
- #3625: stops of a store, battery, line or unknown name are named as not counted; the new result keys are on no page; GET/PUT of the windows need a reliability diagram; a repeated week with a stop runs slower.
- #3667: no solve_rules entry (the fingerprint part does it); adequacy_maintenance.json is not in solve_capture.sidecars(), a private study's copy carries the windows instead; a queued solve reads the windows from the project folder when it runs; the island check and the island study do not pass the "not placed" lines on; the failure hint's setting "maintenance" has no link on the failure card.

## Local test results
- From pypsa-gui/backend: `python -m pytest tests/test_planned_stops_in_plan.py tests/test_planned_stops_paths.py tests/test_planned_stops_bypass_paths.py tests/test_planned_stops_fingerprint.py tests/test_product_planned_stops.py tests/test_process_unit_windows.py -q -p no:cacheprovider`: all pass on 48c77509.
- Mutants on services/adequacy/planned_stops.py against tests/test_planned_stops_in_plan.py: stopped after 9 of 64 (about 4 min each): 7 killed, 2 survived (line 100 `if not units:` → `if False:`; line 121 `if not storage_dir:` → `if not not storage_dir:`). 55 not run. Command: `python scripts/coord/mutants.py pypsa-gui/backend/services/adequacy/planned_stops.py pypsa-gui/backend/tests/test_planned_stops_in_plan.py --timeout 240`.

## Files only the successor should change now
- pypsa-gui/backend/services/adequacy/planned_stops.py, product_system.py, product_reliability.py, ram_inputs.py (window part), tests/test_planned_stops_*.py, tests/test_product_planned_stops.py, tests/test_process_unit_windows.py.
