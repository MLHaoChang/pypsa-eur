# Builder, session_01G7qCuj9invhnxEKrcsCAq3

State at 2026-12-31 11:15Z. Role: builder for PRs whose builders rest, plus fault 5 of task 02.

## Tasks and PRs

| PR / task | Branch | Head | State |
|---|---|---|---|
| #3306 | claude/outage-screens-reactive-limits | 08db73d8da76139537e4eec12c7698e2b53dc796 | all four OKs, "ready for batch" sent, in a batch: push nothing |
| #3269 | claude/generating-plant-reactive | fae7f4f722087e0aecdddff4ac6174064fee041b | UX OK, FINANCE OK; GK GridSpine has read the code and run its tests, its OK waits for the nine-template rows; SECOND PASS and SECURITY not in |
| #3408 | claude/island-ride-through-follows-the-site | d7537fab39fca056b1ee4276a489026d94d4632c | UX OK, SECOND PASS OK; GK A, SECURITY not in. Conflicts with master now (campus_island_report.py, solver/island.py): one merge by hand, with GK A's asks, then the second pass reads the join |
| #3296 | claude/frequency-hours-without-flow | bb3c3b940b7f48aa03e0ebf72a8925bebe5c810b | UX OK, GK OK; SECURITY, SECOND PASS not in |
| Fault 5 of task 02 (unit trip tries every source) | claude/unit-trip-every-source | 8a3782aaf8d2553d6acb32603ea51b0d6bd3af61 | WIP, no PR yet |
| #3455 | (not touched) | | waits for #3383 to be live, then one merge of master |
| #3439, #3243, #3448 | (not touched) | | wait for task 02's fixes (coordinator's decision) |

## Done

- #3306: master merged, asks answered, ready.
- #3269: gatekeeper asks 1, 2, 4 and the security ask answered, #3560's head joined, body and release note updated.
- #3408: master merged; the gatekeeper's "greater of the two" for losses, the second-pass and UX asks answered. It solves E1-60 in full; E1-58 landed with #3396.
- #3296: master merged (six files by hand), one test adapted to master's hourly table.
- Fault 5: engine and tests written (see below).

## Unpublished

Nothing in code. Template numbers are local only (scratchpad, lost with the container):
the "before" side at #3560's head 072d2cdab for 7 of 9 templates, the "after" side at fae7f4f7 for eh_datacenter.

## Next step, and what I wait for

1. #3269: finish the nine-template comparison (below), write each changed row into the PR body, tell GK GridSpine; then premerge and "ready for batch" once SECOND PASS and SECURITY are in.
2. Fault 5: fix the failing grid test, run the rest of the grid suite and the backend report tests, compare both microgrid templates before and after, open the PR, ask GK GridSpine, GK A2 and the second pass, report to the planning lead.
3. #3408: before/after table of template sizes on the final head to the coordinator before it lands.
4. #3455 after #3383; #3439, #3243, #3448 after task 02.

## Nine-template comparison for #3269, as far as it is

Command, per side, in `pypsa-gui/backend` with `PYTHONPATH=<worktree>`:
`python smoke/template_numbers.py collect --out <dir> --jobs 2 --templates <names>`, then
`python smoke/template_numbers.py compare <before> <after>`.

- Before (072d2cdab): all nine done.
- After (fae7f4f7): seven done. Running: eh_ipp_hybrid, eh_microgrid_staged (about 65 and 85 minutes each).
- Seven compared (eh_ammonia_staged, eh_concentrator_staged, eh_datacenter, eh_datacenter_staged, eh_h2_hub, eh_h2_hub_staged, eh_microgrid): **no result row changes.** 199 new fields (`demand_limit_only` False on every investment row, `site_class`, `site_class_stated`, `generating_plant` False, `owner_assets_unresolved_demand` 0) and 99 hashes or temporary paths (`source_hash`, `assumptions_hash`, `current_hash`, `state_sha256`, the solve check's network path). GK GridSpine has the interim result of the first four.
- The container was restarted twice while idle; detached jobs die with it, tracked background jobs do not.

## Fault 5, what the WIP commit holds

- `gridspine/static/frequency.py`: E3 runs every source's trip (`unit_trips`) and the worst is the row (`trip_order`: failed, then not judged, then passed; then nearest a limit over every judged value, `Verdict.closest`; then the larger loss; then the name). New column `tried` ("fails for 1 of 2 sources"). Alike sources run once. `EVENT_RULE` raised to `...-6`. `every_trip` gives the settings search one case per source.
- `gridspine/drivers/campus_study.py`: `gfm_settings_campus` uses `every_trip`; a case's key ends with the source.
- Report words and the column label in the app; release note; the issue file.
- `EVENT_RULE` is also touched by #3296/#3439's stack: whoever lands second takes the higher number.

## Measurements and local test results

- Fault 5, new tests: `pytest tests/gridspine/test_unit_trip_every_source.py` 14 passed. The first one fails on master (the trip of a 1 MW battery fails while the 9 MW genset's passes).
- Fault 5, `pytest tests/gridspine -n 2` on the first WIP commit: 11642 passed, 25 failed. 13 of them because the shared test campus cannot hold when its only battery trips (the dip drops the UPS load, the frequency then passes 52 Hz): their expected values are updated exactly, each still checks its own point. 7 were README hash pins of the PSS/E pack (one reworded assumption line). 2 packaging tests fail in a side checkout only (no package metadata). The suite is running again on the current head.
- Fault 5 finding, older than this change: `frequency._event_run` rebuilds an event without the study's trip floor, so a rebuilt run goes on past a UPS window where the study stopped.
- Fault 5: every trip's row is in `FrequencyStudy.unit_trips` (not written to a CSV yet).
- Fault 5, time of one study hour on the two-source test campus, machine busy: 1.46 and 1.59 s before, 1.63 and 1.69 s after.
- #3269 at the joined head: 308 grid tests, the app tests, six scanners and the tripwires passed; `scripts/coord/prepush.sh` passed after the style commit's fix (2 CUT). Not run again after the style commit.
- #3408 at d7537fab: island site, held reserves, fuel, rows, solve rules and design-input tests passed; prepush PASS (2 CUT).
- #3296 at bb3c3b94: 404 grid tests and the backend tests passed; prepush PASS (2 CUT).

## Files only I should change at the moment

`gridspine/static/frequency.py` around E3 (`_start_events`, `largest_trip`, `EVENT_COLUMNS`), `tests/gridspine/test_unit_trip_every_source.py`, and the four PR branches above.
