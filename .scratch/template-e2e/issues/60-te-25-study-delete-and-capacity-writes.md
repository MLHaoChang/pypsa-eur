<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Project delete and Capacity-bounds writes during a study

Status: done
Model: claude-opus-5-5
Review: GK A + GK B
Blocked by: none
Size: M
Type: task
Source: te 25 hand-off (#2114); GK A (40) rules in `docs/agents/review-gk.md` (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- Project DELETE during a study may still answer 409 (no `abortRunningSim` on that path). The delete guard must check the project's own resident context (`get_context(registry_key)`).
- Backend Capacity-bounds writes during a study are unchecked; the write must match `ctx.loaded_project == proj.name` exactly.

## Comments

- 2026-12-11 (branch `claude/te-60-study-delete-capacity-writes`): Delete: the backend guard on the project's own resident context was already in place (te 12 b) but untested; now pinned (`test_study_delete_and_capacity_writes.py`), with a test that a study on the active project does not block deleting another one. The two frontend delete paths (Projects home card menu, Scenarios panel) read every 409 as "has child scenarios"; they now open the cascade prompt only for `descendants_exist` and show any other refusal in its own words, and a delete that takes the open project (itself, or a cascade from its ancestor in the Scenarios panel) and is refused because a study is running stops that run and deletes once more (`deleteProjectStoppingItsRun`), as a project switch does. A refusal for any other reason (child scenarios, ACL, queue, busy report, lock) leaves the run going. Capacity bounds: `PUT`/`DELETE /api/network/vintage_bounds/…` and `_cleanup_orphans` refuse (409) while any study runs on the request's own context; the middleware let `eh_study` and `mc` through, and the chat tools call the handlers directly. These routes take no project name: they write to the request's context by construction, so the `loaded_project == proj.name` form has nothing to compare.

