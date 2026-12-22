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
- **One network.** The study is refused if the network it loaded is not the one that was checked. `run_study` and `dispatch_from_network` take `network_sha256` and raise `SourceChanged`.
- **Partial solves.** A rolling, operational rolling or myopic solve that fails or is aborted after its first write loses its input record and is marked partial (`services/solver/partial_dispatch.py`). Before, undoing the edit made a mixed dispatch read current. Every results reader now shows such a run as out of date, not only the studies.
- **Solves that write nothing.** These leave the last run as it was: `meta` records, series, the objective constant and every static column that is not an input (sizes, prices of constraints, the PCS and STATCOM sizes) are put back in one step (`Watch.keep_results`). Before, a failed solve left its own firm power and SCUC records, cleared losses and vintage sizes on a run that read current once the edit was undone. A whole-network comparison tests it for four kinds of failure.
- **Overlapping solves.** `/run` starts a new solve while an aborted one is still winding down. The watch now starts and ends inside the solve lock, and the LP chain is built there too, so the second solve cannot clear the first one's flag. Before that fix, an intact run could be refused.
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

- Undoing an edit reads as out of date when the asset has others in its class: the edit route moves the row to the end, and the frozen fingerprint includes the row order. The app's own "out of date" label already does this. **For the app gatekeeper:** this may touch C9 (no false refusals). Filed as issue 26 of the review.
- `get_cuts` is not gated, although C5 names `cut_estimates`; the table above gives the reason.
- With an objective scale of 10, `_objective_constant` is stored too small. It was so before this PR; filed as issue 25.

### A standing rule, changed for one case

`docs/agents/review-gk.md` says a solve record in `n.meta` is cleared at solve start. GK A2 ruled on 2026-12-22 that a solve that writes nothing leaves every record as it was; once anything was written, the old records stay dropped. The ruling is quoted in issue 01.

### Size

About 1,900 added lines, over the 1,500 of PR-SIZE-1; about 1,300 of them are tests. It stays one PR because the gates are only right with the partial-solve mark.

@@EVIDENCE@@

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated.)

Session: session_01G7qCunJd9gtj9LFxFf356s

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunJd9gtj9LFxFf356s
