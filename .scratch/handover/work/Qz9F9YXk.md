# Foundation of the new design (tasks 13 slices 1 and 2, task 14)

Session: session_01G7qCumSMiqpaxtQz9F9YXk

Stacked in this order, all labelled `lands-in-batch`:

- **Task 13 slice 1:** PR 3654, head 402c2ec80. All four OKs; ready for batch, merge lead told.
- **Task 13 slice 2:** PR 3658, head 3fbfb9402. All four OKs; ready for batch, merge lead told.
- **Task 14 slice 1a (page frame, behind a switch that is off):** PR 3669, head c920337bf. All four OKs; ready for batch, merge lead told.
- **Task 14 slice 1b (moves):** PR 3674, head 9d55a3e33. All four OKs; ready for batch, merge lead told.
- **Task 14 slice 2a (one way to save):** PR 3678, head 63ccec4e8. All four OKs; ready for batch, merge lead told.
- **Task 14 slice 2b (header, saved state, lock, other project):** PR 3682, head 9073d7c7d. All four OKs; ready for batch, merge lead told.
- **Task 14 slice 4 (search, shortcuts, colours):** PR 3691, head b94834223. All four OKs; ready for batch, merge lead told.
- **Search follow-up (review points of 3691):** PR 3693, head 4aba41a63. All four OKs; ready for batch, merge lead told.
- **Save follow-up (GK app's point on 3678: a restore after an autosave and an undo):** PR 3696, head c3e94a5f8. All four OKs; merge lead told ready.
- **Search link and Spacing row (the owner's two answers):** PR 3700, head 0585175a8, on 3693. All four OKs; merge lead told ready.
- **Task 14 slice 3 (undo)** waits for task 09.
- **Chart and table props:** CX-088 builds them, not this session.
- **Before the switch goes on:** the search for values should say when it cuts at 8; the search's commands still carry the names of old pages, and Guided offers pages it does not have. Spacing only changes the tables under the diagram in Expert.

## For the teams that build on this until 4 January

Everything is pushed; no work is only in this session. No new slice is started.

- **Table and chart parts:** start from `claude/design-table-props`, PR 3703, head bd4994805. It is 3658 plus 3702 (Codex B) plus the four additions UX asked for, types only. All four OKs; merge lead told ready. Codex B adds `timeZone` to `ChartFrameProps` in 3709, not here. 3702 must land before it.
- **Pages in the new frame:** start from `claude/design-frame-search-3`, PR 3700, head 0585175a8: the whole frame stack without 3696, 3702 and 3703. 3703 merges into it without conflict (tried); 3696 too.
- **Where things are:** props in `pypsa-gui/frontend/src/ui/contracts.ts`, parts in `src/ui/`, frame in `src/frame/`. These folders and `src/texts/` and `src/views/` never import from `pages/` or `layout/`; guards test that.
- **Rules from GK app for the table and chart parts:** in the text of PR 3703.
- **Landing order:** 3654, 3658, 3669, 3674, 3678, 3682, 3691, 3693, 3700; 3696 any time after 3678; 3702 and then 3703 any time after 3658. The newest frame head merges with master without conflict (31 Dec, 17:00Z).
- **Watch out:** 3694 (another session) changes `restore_snapshot` like 3696 does. No conflict, but their tests have not run together.

## Left for later

- Undo button, after task 09.
- Spacing row, clearer line from UX: "How close the rows stand in the tables under the diagram. You see it in Expert."
- When the switch goes on: take colours and spacing out of the old sidebar.
- Places on the server that still ask only for unsaved results, and the second pass's extra restore test: listed in the text of PR 3696.

## 31 December, test repair (coordinator's 21:55Z order)

- #3745 `claude/test-locks-own-db` @b503d7d7b1: `test_project_locks.py` on its own database file. Second thread, 20 runs: before 8 pass, after 20. Prepush PASS. Waits for GK app, then the merge lead.
- Five sibling files have the same weakness and need more than one line each; not touched, the coordinator is asked.

- #3745 has GK's OK and is reported ready to the merge lead.
- Coordinator chose: repair the five siblings too. #3747 `claude/test-siblings-own-db`, prepush PASS, waits for GK app.
- #3747 has GK's OK, reported ready. Test repair finished; next is the undo slice after task 09, on the coordinator's word.
