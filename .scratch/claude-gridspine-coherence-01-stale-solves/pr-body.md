First part of GridSpine coherence issue 01 (`.scratch/gridspine-coherence-2026-12-22/issues/01-old-or-failed-solve-feeds-later-studies.md`). The issue stays open until PR 2.

## Changes proposed in this Pull Request

The planning study and the campus study read a project's saved dispatch and only checked that one exists. After an edit, or a failed solve, they ran on the old dispatch and read as current. Both now refuse it.

```
saved project ─► provenance_graph.runs.saved_run_state ─► none | current | out_of_date | unknown  (+ one reason)
                          │  fingerprints, FP-OLD-1 recipes, no new rule
                          ▼
                 services/saved_solve.require ─► 409 saved_solve_out_of_date   (solve again and save)
                          │                      409 saved_solve_moved         (saved meanwhile: try again)
                          ▼
     campus: draft, enqueue, run(), refresh_ratings      planning: source, config, start, worker, from_dispatch
                          ▼
                 solve_check.json beside the run (verdict + sha256 of the network judged)
```

- **Not verified.** A saved dispatch with no recorded solve is accepted and recorded as not verified, never as current. The mark travels with `from_dispatch`.
- **A dispatch taken from another study.** It answers for the network recorded in that run's `solve_check.json`, whatever that study is set to now: refused when that network holds another solve. A run from before this check is refused when its study reads stale on its network, else it is not verified.
- **Imported projects.** A bundle's `solve_check.json` names a file on the machine it came from. The import drops that path, whatever is in the file, and the run reads "not verified". A run imported before this change may still hold such a path: only the `network.nc` of a project in the same organization is ever opened, and a file of another shape counts as no check.
- **One network.** The study is refused if the network it loaded is not the one that was checked. `run_study` and `dispatch_from_network` take `network_sha256` and raise `SourceChanged`.
- **Partial solves.** A rolling, operational rolling or myopic solve that fails or is aborted after its first write loses its input record and is marked partial (`services/solver/partial_dispatch.py`). Before, undoing the edit made a mixed dispatch read current. The results routes also withhold such a run as out of date, with or without an edit behind it (`runs.kept_run_stale`).
- **Solves that write nothing.** These leave the last run as it was: `meta` records, series, the objective constant and every static column that is not an input (sizes, prices of constraints, the PCS and STATCOM sizes) are put back in one step (`Watch.keep_results`). Before, a failed solve left its own firm power and SCUC records, cleared losses and vintage sizes on a run that read current once the edit was undone. A whole-network comparison tests it for four kinds of failure.
- **Overlapping solves.** `/run` starts a new solve while an aborted one is still winding down. The watch now starts and ends inside the solve lock, and the LP chain is built there too, so the second solve cannot clear the first one's flag. Before that fix, an intact run could be refused. A solve refused or aborted during its setup now undoes its modelling changes before it lets go of the lock; before, the next solve could start on a network that was still being put back.
- **Copies.** The write hook acts on the watched network only, so a network copied during a solve solves for itself.
- **Storage initial state.** PyPSA's rolling loop overwrites `state_of_charge_initial` and `e_initial`; the user's values are now restored.

**Not in this PR (C8 and the display part of GK A's C5, PR 2):** runs finished before this change are not marked yet, and the "not verified" mark is recorded but not shown on the results, exports or investment case.

### `_network(project)` callers

| Caller | Gated | Why |
|---|---|---|
| `_planned_draft` (draft, its edit card) | yes | ratings and hourly tables come from the dispatch |
| `enqueue_run`, `run` (`_job_network`; queue, `campus_island_cuts._rerun`) | yes | the study reads the dispatch |
| `campus_island_cuts.refresh_ratings` | yes | re-drafts from the dispatch |
| `campus_island_cuts.get_cuts` | no | the estimates read unit costs and control settings, never the dispatch, and it is a polled read |
| `run_island_study` | no | solves for itself |
| `_fixed_ratings`, `control_strategy._class_index` | no | read no dispatch |

The Guided study's own solve keeps its existing run stamp check.

### Cost

IEEE 39-bus network, 8,760 hours, 13.9 MB file, on a busy 4-core machine:

| | seconds |
|---|---|
| Check (each of the request and the worker) | 1.2–1.6 |
| Plain load, for scale | 0.3–0.6 |
| sha256 of the file | 0.04–0.08 |

It runs at a study's start only, never on a polled read.

### Known limits

- Entering finance inputs for the first time reads as out of date, here and in the rest of the app: the fingerprint includes the currency, and that recipe is frozen. Later finance edits are accepted.
- A standalone power flow that raises before writing anything drops the last record, so the project is refused until it is solved again.

- Undoing an edit reads as out of date when the asset has others in its class: the edit route moves the row to the end, and the frozen fingerprint includes the row order. The app's own "out of date" label already does this. It also happens when an unchanged value is sent. The app gatekeeper accepts it for this PR (C9); issue 29 keeps the row's place, and issue 01 stays open until it has merged.
- Applying a memory parameter writes the value, then its source stamp, in two steps. If a solve starts between the two and then fails, the value stays and the stamp is lost (`services/memory_parameters.py`). The window is a few lines wide; not changed here.
- `get_cuts` is not gated, although C5 names `cut_estimates`; the table above gives the reason, and the app gatekeeper accepts it.
- For a run that was only partly written, some messages still say that the inputs changed, not that the solve did not finish. The reason text is part of PR 2.
- With an objective scale of 10, `_objective_constant` is stored too small. It was so before this PR; filed as issue 28.

### A standing rule, changed for one case

`docs/agents/review-gk.md` says a solve record in `n.meta` is cleared at solve start. GK A2 ruled on 2026-12-22 that a solve that writes nothing leaves every record as it was; once anything was written, the old records stay dropped. The ruling is quoted in issue 01, and #3044 updates the file.

### Size

About 2,400 added lines, over the 1,500 of PR-SIZE-1; about 1,700 of them are tests. It stays one PR because the gates are only right with the partial-solve mark.

### Evidence

- **Review asks.** The engine gatekeeper (3), the second pass (1), security (2) and the app gatekeeper (3) each asked for changes; all are in. Every code ask has a test that failed first.
- **Focused tests.** The new tests and those of the changed parts pass after each fix. `test_saved_run_state.py` and `test_saved_solve_gates.py` passed in full before the last review fixes (77 of 77), and are running in full again on the head.
- **Results routes.** `test_pg13_edit_keeps_run`, `test_pg14_*`, `test_pg15_*`, `test_results_workbook` and `test_retained_emissions` pass with the partly-written-run fix (145 tests).
- **`tests/gridspine`.** The 12 files that run the study: 275 passed; `gridspine/` has not changed since.
- **Red first.** With master's call sites, 13 of 24 and 15 of 21 of the first tests failed.
- **Mutants and the wider backend suites** are still running in separate worktrees. Results, with each survivor argued, follow as a comment.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated.)

Session: session_01G7qCuiMo3L4tmBYCDLpNJ8

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCuiMo3L4tmBYCDLpNJ8
