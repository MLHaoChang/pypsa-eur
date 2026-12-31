# Shapes, tasks 04, 07, 09, 11 (session_01G7qCukVNm96BpDdZnKQeaV) — closing, 31 Dec about 11:10Z

Takes over #3607, #3613, #3665: session_01G7qCunEoU4EQ21Nzw9RPkd. New building (07, 08, 10, 12): Codex through the coordinator.

## Open PRs
- #3607 (task 04, unit shape), `claude/shape-unit`, head abb8749ae9569e7cd5b2135243246da8cbc0aa58. GK A2, SP18, Security OK on this head. With the merge lead. Push nothing. #3608 (task 05) goes in the same batch; push nothing there either.
- #3613 (task 11, branch shape), `claude/shape-branch`, head 9af8bb10d6a71cb93dd0382e9525fdd90a628a4e, holds #3607 and #3608. All three OKs on this head; "ready for batch" sent (premerge: own tests skipped, needs the batch's full test).
- #3665 (task 09, undo of a taken design), `claude/taken-undo`, head f86e4da12d104bcbb3505d94668a6d662808aa18, stacked on #3613 (review commits after 9af8bb10d only). No verdict on this head: Security to read the fix commit on top of f5c318a45, GK A2 and SP18 the head (all asked). CI was running. Then `scripts/coord/premerge.sh 3665` and "ready for batch" to session_01G7qCujeeqpxzhbrTjaevGt. Passed locally: taken-undo, take, import and shape tests, ruff guard.

## Pushed, no PR
- Task 10 (need, product, goal): `claude/shape-need-goal` b3526272316d5c628598ee13d79a639010d605e2, on #3607's head. Written; its tests and ruff pass. Not done: code review, mutation run, full backend set, reviews. PR only after #3607 is on master (merge master first). Reviewers: GK A2, SP18, Security (reads a saved project).

## Unpushed
Nothing.

## Task 07 (connection shape), not started
- Blocked: after #3437, or on its branch.
- One `services/shapes/connection.py` (KIND, read), same route and tool; add to SHAPE_ENUM. Guard test: only routers/shapes.py imports services.shapes.
- GOs, with conditions: per kind (Line ohm and S per length; Transformer pu on s_nom, per km "does not apply"; Link no r/x/b), units and base named; a line with a type shows PyPSA's type-derived values from a copy; per row or per circuit said; extendable: which size. The stored value the calculation uses stands beside the length-derived one, difference named. length, r, x of 0 or NaN read "not set" or "0 or not set". Length source "route" or "chord" only while the stored length equals `_branch_geometry_km`, else not known. Link length feeds nothing today: say so. Campus cables are separate: say so. Failures per km "not set" until #3437, then a + b*km with both parts.
- GridSpine (session_01G7qCujzn3gxLA6b6KvCYQb) reviews too.

## After #3607 and #3608 land
- Task files: 04 `Status: done (#3607)`, 05 `Status: done (#3608)`; 10, 11, 09 when theirs land.
- SP18's missing #3607 tests, one follow-up PR (comment 8245535774 on #3607): split storage whose charger or discharger is also listed; converting link whose first bus is not AC (place); busy project 409; out of date for a partial and a "stale" solve; stored plan with gaps emptied before read; approved reference, range, upkeep money year from investment.

## Known limits
- #3665: a stored network file that is not netCDF but matches its recorded hash is not checked before the undo starts. Not tested: year-by-year or vintage solves before an undo, restore of a saved version, record size over a full year (8,760 h). The planning lead was not told how the two plan conflicts were settled (record write fails: the take stands; the UNDO sentence changed).
- #3665: with 300 series of 8,760 h the fingerprint takes about 10 s, most of it in `_serialize_user_ts`; the digest in `services/network_table._series` would be much cheaper.
- #3613: the branch shape probably lists records that a solve writes as differences from the parent. Seen, not checked.
- `activity.period_capacities` appears to return nothing for stores on master. Effect not verified.
