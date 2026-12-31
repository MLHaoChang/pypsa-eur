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

- PR 3703, head bd4994805, branch `claude/design-table-props`, on 3702 (Codex B): types only, four additions UX asked for. GK app, UX, Security and second pass asked. The table and chart packages start from it.
