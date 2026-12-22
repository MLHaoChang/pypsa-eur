# E2E walkthrough: what every template shares (2026-12-22)

Master f11b1555. API (uvicorn) and Vite from `/root/.venv-pypsa-gui`; an admin, an owner, an editor and a viewer.

**Provider.** Steps 1 to 18 ran the real turn loop with a scripted provider (no network): tools, cards, guards and handlers are real, the model's choices are not. Step 19 is four live turns under KEY-1; nothing else says how the model itself behaves.

"API" means driven over HTTP on the running app. "Browser" means Playwright at 1440x900 against an API process started **before** the backend fixes, so those steps show master's backend behaviour. Steps 30 to 33 were walked afterwards against the fixed backend.

## Steps

| # | Step | How | Shown / stored | Result |
|---|------|-----|----------------|--------|
| 1 | Edit card, approve (Expert, Guided) and deny (Guided) | API | cost 110 → 11 → 12, stays 12 after deny; receipt `verified` | pass |
| 2 | Another user answers the card; a second answer to a used card | API | 404 `unknown_session`; 404 `unknown_confirmation_token` | pass |
| 3 | Stale card: the value changed before Approve | API | `edit_preview_stale`, the other edit (77) kept | pass |
| 4 | Card approved after switching project | API | applied to its own project; the open one unchanged | pass |
| 5 | Viewer asks for 8 writes, runs and copies in chat | API | `project_view_only` each time; reads work | pass |
| 6 | Role taken away while a card is open | API | refused `confirmation_revoked`; but see issue 13 | pass |
| 7 | Stop, then send at once | API | the stopped turn finished | **fail**, fixed |
| 8 | Text with U+2028, then restart | API | turn missing (`history_gap` 2), then the chat fails with `internal_error` | **fail**, fixed |
| 9 | Solve from chat; run or queue again while busy; switch project | API | job handle; "already running"; `operation_pending`; the other project stays `idle` | pass |
| 10 | Two users at once, one creating from a template | API | API process segfaults in libhdf5 | **fail**, fixed |
| 11 | Viewer reloads while the owner has an unsaved edit | API | the owner's 55 went back to 110 | **fail**, fixed |
| 12 | Duplicate the open project with an unsaved edit | API | both copies had the old value | **fail**, fixed |
| 13 | Autosave from a tab whose project was deleted | API | an empty project came back | **fail**, fixed |
| 14 | Edit after a solve | API | `out_of_date`; workbook and the older report refused | pass |
| 15 | Cancel a run | API | `aborted`, no results shown | pass |
| 16 | Total system cost in status, project card, headline, workbook, .docx, .pdf | files opened | 3,473,806 EUR in all six | pass; opex differs, see 12 |
| 17 | Report for a project that is not open | API | the unsolved project's report held the open project's 3,473,806 EUR | **fail**, fixed |
| 18 | Restore a project from its own bundle | files compared | 37 files, all byte-identical; same objective; second import 409; cut-off file 400 | pass |
| 19 | Four live turns (Expert): list the generators; an edit denied, then approved; a run on a site with no location | API, live model | right answer; cost 260 after deny, 250 after approve, each reported correctly; the run refused `site_location_missing` and said so | pass |
| 20 | Four clients creating projects from templates at once, 25 s | API, separate process per version | f11b1555: segfault, no create answered; with the fix: 25 created, API up | pass |
| 21 | Approve and deny a card | browser, both modes | receipt 260 → 251; deny leaves 251 | pass |
| 22 | Stop with a card open, then Approve | browser, both modes | card stays live, then "Working…"; nothing runs | **fail**, 05 |
| 23 | Failed turn; reload during a slow answer | browser, both modes | clear error with Try again; partial text marked unfinished | pass |
| 24 | Reload with a card open | browser, both modes | sends refused for about 5 minutes | **fail**, 14 |
| 25 | Viewer asks for a write; opens Access and approvals | browser, both modes | "View only" and no card; the access view does not say so | pass; **fail**, 09 |
| 26 | Viewer starts a blank project | browser, both modes | 403 | **fail**, 07 |
| 27 | Two tabs on one project; two tabs on two projects | browser, both modes | old value kept; banner and write block work, but the other project's values show | **fail**, 16 and 15 |
| 28 | Out-of-date mark after an edit | browser, both modes | on every results tab opened; missing in five other places | **fail**, 17 |
| 29 | Duplicate the open project with an unsaved edit | browser, both modes, with the frontend fix | edit kept in both; chat history moved to the copy | pass; **fail**, 06 |
| 30 | Create a report in B's tab while A (solved) is open; then open B and create it | browser, Expert, fixed backend | first refused `project_not_open`, B has no report; then B's report holds none of A's objective | pass |
| 31 | Editor holds the lock with an unsaved edit; an admin and a viewer open the project and read it again (the second read sent from the page) | browser, both modes, fixed backend | the edit is kept for all three; the editor's undo depth goes from 1 to 0 | pass; undo history lost |
| 32 | Duplicate tab: nothing picked, dirty source, clean source, another source | browser, Expert | "Save & clone" with its line; the edit is in both copies; no warning before a source is picked | pass |
| 33 | "Run again" on a study's run | browser, Expert, queue rows stubbed | disabled, with "Start it again from its study" on the row | pass |

Shots of steps 21 to 33 are in `shots/`. Not walked: opening a project while its holder's solve runs (`unsaved_edits_not_saved`, or `solver_in_flight` with nothing unsaved), which tests cover.

`propose_template_plan` and saving a chart are now refused too when the project is not the open one (`project_not_open`): the first wrote its run record into the open project, the second stored that project's figures in this one. Tests cover both.

## Recheck of the 2026-12-09 issues

Status lines are updated in place. Fixed: chat 01, 02; results 01; ux-general 01, 02. Not rechecked: chat 05, project 04, ux-general 08. Every other open one in those five areas is still present; six of them were confirmed by reading code, and say so.

## Fixed in this walk

Every fix has a test in `test_e2e_shared_layer.py`, `test_run_evidence_compare.py` or `NewProjectWizard.clone.test.tsx`. The backend tests were seen failing on f11b1555.

| Sev | Defect |
|-----|--------|
| critical | netCDF work outside the process-wide lock crashed the API for everyone (template create, bundle checks, undo card, technology-mix reads). Same cause as `e2e-2026-12-09/process` 01 |
| critical | A report was filled with another open project's figures, readable by that project's members |
| major | A refused second message un-stopped the turn the user had stopped |
| major | U+2028, U+2029 or U+0085 in a message broke the chat |
| major | Opening a project dropped the lock holder's unsaved edits |
| major | Duplicating the open project dropped its unsaved edits |
| major | "Run again" on a campus or profile job ran an optimisation; a study's job is now refused |
| minor | A stale tab's save brought back a renamed or deleted project |
| minor | Cascade delete ignored a child scenario's edit lock |
| minor | Run comparison gave the wrong sign on the percentage for a negative baseline |

"Run again", cascade delete and the percentage come from the code review and their tests, not from a live step.

## Filed

`issues/01` to `issues/20`. Largest: 02, 04, 06, 14, 15 and 17.

## Not reached

- Live turns beyond step 19, and any in Guided; assistant memory; Guided flows started and advanced from chat; goals; external tools.
- Templated reports (upload, mapping, Word round trip, comments) and generated reports.
- Card expiry (5 minutes), a queued run cancelled from the queue, a superseded run, AC power flow, and long studies started from chat.
- Run comparison in the UI, and undo between two users.
- Browser as editor or owner, and same-user tabs in two separate logins.
- Review not done or partial: `job_adapters.py`, `effects.py`, `guards.py`, `job_hold_store.py`, `assistant_tasks.py`; partly `job_holds.py`, `continuation.py`, `attention.py`, `ChatPanel.tsx`.
