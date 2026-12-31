# Views track (map and 3D), state 31 December, 09:00Z

Role: builder. Session `session_01G7qCundVyF5BHkRbYATLge`.

## Tasks and PRs
- Part 1, PR 1: #3571, merged.
- Part 1, PR 2 (example sites): #3600, `claude/site3d-examples`, head `c1dc30277c3efd3dfe37e50220bbc47b4a0388da`. Goes into batch 87.
- Task 06 (space of one unit per kind): `claude/unit-space`, head `bebce17e4587fc6f2b26274c537c10a1fc8309e9`. Pushed, no PR yet.

## Done
- #3600: all four OKs current at `c1dc30277`; reported `ready for batch` to the merge lead at 09:00Z (checks red only from the 120-minute cut, run 52916739514, noted on the PR).
- Task 06: table, test and release note written; one-page plan sent to the planning lead and GK A2, their points applied.

## Unpublished
- Nothing. The fix for more than 120 units is **not started**: there is no local code for it.

## Next step, and waiting for
1. #3600: wait for its batch to land (merge lead). Keep the head still.
2. After #3600 lands: merge master into `claude/unit-space`, open the task 06 PR. The PR text must say: no engine reads the table yet; task B8 must add staleness when the area becomes an input.
3. Then the more-than-120-units fix, its own PR (see below).
4. Task 17 (realistic models): only when the coordinator says the owner approved the redrawn design pages.

## The fix for more than 120 units (to build)
- Where: `pypsa-gui/frontend/src/site3d/templates.ts` and `fit.ts`.
- Plan: lay out the full grid for all units (rows = ceil(units / per row), plus the side buildings), so the area never falls as the size grows. The drawn equipment stays limited, so `fit.ts` sees the small footprint: say that on the page, or record it as an open point for D3/B8.
- Old and new value per template goes to the coordinator before the change (it changes the area shown).

## Follow-ups noted
- Task 06: once the task 04 PR (`claude/shape-unit`) is in, add `services/shapes/unit_space.py` (`KIND = "unit_space"`, `read(source, *, offset=0, only=None)`, strict JSON through `services.shapes.common`, lists paged at 50) and `"unit_space"` to `SHAPE_ENUM` in `harness/catalogue_tools/shapes.py`.
- #3600, can wait: a move that stops halfway leaves "Confirm coordinates" disabled although the note says to retry; no line beside the weather choice; a later change of the example table leaves older projects' positions.
- `free_space` left out of `fit.ts`: passed to task 22.

## Measurements
- #3600 at `c1dc30277`: 1463 passed, `pytest -n 4` on `test_template_names_in_engines`, the source-reading guard files, `test_example_site`, `test_site_scene_routes`.
- Task 06: 252 `runTemplate`/`footprintGeometry` outputs identical before and after; `vitest` site3d 881 passed; `test_unit_space` 2 passed; `tsc --noEmit` clean.

## Files only this session should change now
- The #3600 files (keep the head still). `backend/services/site_scene/unit_space.*`, `frontend/src/site3d/assetLibrary.ts`.
