# Foundation of the new design: closing note (tasks 13 slices 1 and 2, task 14)

Session: session_01G7qCumSMiqpaxtQz9F9YXk, closed on 1 January 2027 (SESSIONS-6). Codex takes the rest on.
Read on master 951c152ff79c. `F/` is `pypsa-gui/frontend/src/`. Nothing is unpushed.

## Where it stands

- **On master:** 3654, 3658, 3669, 3674, 3678, 3682, 3691, 3693, 3696, 3700, 3702 (Codex B), 3703. All new work starts from master, not from the old `claude/design-*` branches.
- **Open, all three tests only, reported ready to the merge lead:**
  - #3745 `claude/test-locks-own-db` @b503d7d7b13845237d38ae7f0b7b6e6994a52a8c: GK app OK on this head, prepush PASS. Missing: the full test of its batch.
  - #3747 `claude/test-siblings-own-db` @55780699493a2072ccc36fb4c28ea11b687585df: the same.
  - #3751 `claude/test-load-record-share` @0cb058d00f2f02aa7d1d1d609bdedbf98a7ad907: the same. Batches 95 and 96 need it together with #3186.
- **Needs its owner:** #3709 (Codex B) still has the base `claude/design-table-props`. That branch has landed, so its base should become `master`.
- **See it:** start the app with `VITE_NEW_FRAME=1` (`F/frame/frameSwitch.ts`). Without it the old frame shows.

## Who owns the joints now

`design-build.md` rule 3 gave these to this session: `ui/contracts.ts`, the index files, `index.css`, `frame/`, `App.tsx`, the switch. **The coordinator names one new owner.** Two Codex packages that change them at once will collide. Until then a missing prop is BLOCKED, as before.

## Undo slice (task 14 slice 3, `UndoButton` and `NoUndoNote`)

Neither part exists yet; only their props do (`UndoButtonProps`, `NoUndoNoteProps` in `F/ui/contracts.ts`).

**The undo of task 09 is not on master and does not give what the button needs.** #3665 (open, @7aa66a9a0e) adds one stored undo for one thing only: a taken design (`POST /api/network/integrated-design/undo`). The everyday undo is `GET /api/network/undo/info` and `POST /api/network/undo` (`services/network_undo.py`). It knows how many steps there are, not what the last one was. So:

1. **Server first, a small PR.** `undo/info` has to say the last step in words, and whether it can be undone or why not. The entry is pushed by `undo_snapshot_middleware` in `main.py` and by the assistant's tools, so the words must be set at both. An entry without words reads "Last change", never a guess. `undo/info` is asked every 3 seconds: no work in it. It changes a route's answer, so Security reads.
2. **Then the button**, `F/frame/UndoButton.tsx`, props only; the state behind it in `F/layout/`. Take over from `AppHeader.tsx`, where it stands today:
   - `invalidateAfterUndo`: what is read again, including the data-centre set-up.
   - `undoErrorMessage`: after a 409 say nothing more, the server's sentence is already shown.
   - `announceUndo`: the steps left, and `notes` (settings of units that are gone).
   - Off while read only, while a calculation runs, and while an undo is under way. The reason is text, never `disabled: true`.
   - Ctrl+Z comes from `F/frame/keys.ts` (`undo`) and must not fire while typing.
3. In the new frame, the old undo button in `AppHeader`'s second row goes when the new one is in. In the old frame it stays until switch-over.
4. Whether the button belongs in the header is a question for UX: the approved header has logo, project, save state, Library, Settings, Assistant and the mode switch. Search was added on the owner's word.
5. `NoUndoNote` stands beside a control before it is used. First user: taking a design that was too large to store.

**Limits:** an ordinary save clears the undo steps, an autosave keeps them (`clear_undo: false`). `in_file` says whether the steps left are already in the file. "Steps left" therefore does not mean "unsaved".

## Next frame slices, before the switch can go on

Task 14's slices 1, 2 and 4 are done. Still old, inside the new frame:

- **The second row of `AppHeader`** (`inNewFrame`): all that has no place yet, among it run, gate, status and Abort (`layout/RunControls.tsx`; tasks 52 and 63) and undo.
- **`Sidebar.tsx` stays mounted but hidden in Guided**, because it holds the autosave and the dialogs for new project, import and export. Move these out before it is deleted. Expert keeps it until task 60's tree.
- **`ProjectTabs`** still shows. The approved pages have no tab strip; the project pages (43) replace it.
- **The step list never says "done" or "assumed":** `NewFrame.tsx` passes `states={{}}` and `done: false`, because the server says nothing per step. It needs a source, never a guess in the frontend.
- **Search:** the search for values does not say when it cuts at 8 (units and commands do). Commands carry old page names ("Open solver settings", "Open snapshots panel", "Open solve queue"). Guided offers pages it does not have.
- **Settings:** take colours and spacing out of the old sidebar when the switch goes on. UX's words for the spacing row: "How close the rows stand in the tables under the diagram. You see it in Expert."
- **Not built:** the browser test with two signed-in users that order 14 asks for.

## Joints for the Codex pages

For a page that replaces an old one:

1. **Props** from `F/ui/contracts.ts`, parts from `F/ui/`, frame from `F/frame/`. `ui/`, `frame/`, `texts/` and `views/` never import from `pages/` or `layout/`; guards test it.
2. **`F/frame/steps.ts` is the one list** of steps and pages. Step list and search read it, the assistant will (task 23). Never a second list.
   - When a page is rebuilt, its `oldPanel` and `oldSections` go, and `layout/openStep.ts` opens the new page. `openStep` has no way to open a new page yet: the first page package adds it, and the later ones use it.
   - `layout/NewFrame.tsx` marks the current step from the old panel and section. It needs the same change, or a new page marks no step.
3. **Width and scrolling:** `NewFrame` gives `Frame` the prop `fill`, because the old pages scroll themselves. A new page wants the frame's own column, so `fill` must depend on the page.
4. **Sizes** come from `data-size` on the frame, never from a prop.
5. **Words:** one file for each page, `F/texts/pages/<page>.ts`; for each part, `F/texts/parts/<part>.ts`.
6. **Old parts:** `F/ui/oldParts.test.ts` counts their users, and a count may only fall. Lower the number in the PR that removes a user.
7. **Nothing old is deleted by a page package** (`design-build.md` rule 1, which wins over the orders). It names the old file and where each guarantee is proven now. Removal comes at switch-over.
8. **Tables and charts:** GK app's five rules for builders are in the text of #3703. `timeZone` in `ChartFrameProps` comes with #3709.
9. **Shared states** (`F/ui/states/`) are on master. The conditions before a page uses them stand in `design-build.md` under #3717. `fromResult.ts` waits for task 12.
10. **Figures in the drawings are examples.** None goes into code or texts.

## Left on the server

- Places that still ask only whether results are unsaved, and so miss an unsaved undo: `workflow_tools` (about 1196 and 1246), `sweep_card` (170), `run_shipped_engine` (421 and 685), `supply_architecture_runner` (63). Lines were read before #3696 landed. GK app: `unsaved()` is too strict for them, because steps that the autosave already wrote may remain.
- Second pass: one more restore test with `results_unsaved=200`; clear `results_unsaved` before the save and set it back on failure.
- #3694 (open, another session) changes `restore_snapshot`, as #3696 did. Whoever lands it runs the restore tests of both together.

## Known limits

- `projectActions.switch.test.ts` sometimes passes its 5 second limit; plain master does too.
- A new worktree has no `node_modules`, so prepush fails in vitest until it is linked or installed.
