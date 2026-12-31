# Views track (map and 3D), closing state, 31 December, about 11:05Z

Role: builder. Session `session_01G7qCundVyF5BHkRbYATLge` (closed in the wrap-up).
#3600 goes to `session_01G7qCuivkC63sLKhvoffYqe`.

## Open
- #3600 (part 1, PR 2, example sites): `claude/site3d-examples`, head `a42376cbf724a2bd42e390e101613aaf6461beb1`.
  - Joined with #3656 (`82082a04`, exactly that commit). #3656 lands first.
  - Journeys pass locally on this head (`eh_site`, `eh_microgrid`, `eh_ipp_hybrid`, investment).
  - On this head: GK OK (app and gate files), second pass OK. Asked: Security, UX. Missing: gate-file second pass (SP19 or who the merge lead names), the owner's yes, the batch's full test.
  - If #3656 gets a new head before landing: merge that head into the branch once, keep both `TEMPLATES` entries, rerun both journey scripts, ask all reviews again.
  - Then report `ready for batch <full SHA>` with `scripts/coord/premerge.sh 3600` output to the merge lead. Label `lands-in-batch` stays.
- Task 06 (space of one unit per kind): `claude/unit-space`, head `bebce17e4587fc6f2b26274c537c10a1fc8309e9`, pushed, no PR.
  After #3600 lands: merge master, open the PR. PR text: no engine reads the table yet; task B8 must add staleness when the area becomes an input.
  Once task 04 (`claude/shape-unit`) is in: add `backend/services/shapes/unit_space.py` (`KIND = "unit_space"`, `read(source, *, offset=0, only=None)`, strict JSON through `services.shapes.common`, pages of 50) and `"unit_space"` to `SHAPE_ENUM` in `harness/catalogue_tools/shapes.py`.

## Not started (new building goes to Codex through the coordinator)
- More than 120 units: in `frontend/src/site3d/templates.ts` and `fit.ts` lay out the full grid for all units (rows = ceil(units / per row) plus side buildings), so the area never falls as size grows. Drawn equipment stays limited, so `fit.ts` sees the small footprint: say so on the page or record it for D3/B8. Old and new value per template to the coordinator before the change.
- Task 17 (realistic models): only once the owner approves the redrawn design pages.

## Known limits, can wait
- A move that stops halfway leaves "Confirm coordinates" disabled although the note says to retry; no line beside the weather choice; a later change of the example table leaves older projects' positions.
- `free_space` left out of `fit.ts`: passed to task 22.

## Unpublished
- Nothing: all checkouts clean, no stash, no unpushed commit.
