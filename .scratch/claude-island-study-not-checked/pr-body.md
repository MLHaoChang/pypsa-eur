## Changes proposed in this Pull Request

**A cost-of-islanding study that checked nothing no longer reads as a pass.** First PR of the "False passes" package (2a). Spec and gatekeeper conditions M1-M9: `.scratch/walkthroughs/e2e-2026-12-22/microgrid/issues/03-island-study-checked-nothing-reads-pass.md` and `.../h2/issues/18-island-ride-through-false-pass.md`.

- One rule, `services/solver/island.py::not_checked_reason` (M1). The producer, every reader of a stored study (`settled_study`) and `island_survival` call it. An unchecked scenario has no objective, no cost and no "limits reached" (M4).
- A critical load that asks for 0 MW in every hour is no load to hold: not checked. So is a stored study whose record has another shape (`_variant_readable`, one check in `settled_study`), a number too large for a float, text that is no UTF-8, or more than 40 levels of nesting.
- Bug found on the way, older than this PR: a study of a battery with no size limit records an infinite rating, and `GET /island` answered 500. `settled_study` now gives such a value as `null`.
- Scorecard: `unknown` with the reason. Fuel has its own line, "Fuel on site" (M3), counting only the tanks and generators in service:

| Fuel tank | "Fuel on site" | Ride-through line |
|---|---|---|
| Fixed tank too small, or no tank on the fuel bus | fail | fail, however the solve ended (M2) |
| The project's own tank covers the need | pass, "large enough, when full" | unchanged |
| Solved project, own tank too small, so the study enlarged it | fail, with both sizes | unchanged, with a pointer to the fuel line |
| Project never solved, or edited since so that its dispatch is gone | unknown, "the project has no current solve" | unchanged |
| Study stored before it recorded the tank size or the generators without a tank | unknown, "Run the study again" | unchanged |

  "Solved" reads the saved objective and the dispatch, because a saved network drops a tank whose solved size is 0.
- Report, Word report, workbook, Guided Control tile and the Island & ride-through table say "Not checked" with the reason and leave the cost empty. Guided's Dynamics stage is not done when no scenario was checked (M5).
- Staged projects: `GET /island` carries `study_refusal`; the Expert run button is disabled with the sentence beside it; the run answers 422 with `error_kind: island_study_multi_period_unsupported` in the same sentence. A study stored before the project was staged no longer shows its cost.
- In a staged project's own solve, the fuel need is met in each period, by the tanks there in that period and for its own critical peak. Master counted all tanks together against the highest peak, so 2030 could be left short of fuel (engine gatekeeper's two-period case: 0 and 300 MWh sized on master, 100 and 200 MWh here).
- Follow-ups filed in `.scratch/claude-island-study-not-checked/issues/`: 01, the study of a fixed plan runs the survival check (M6); 02, a critical load that is switched off still counts in the island limits (same on master).

**This branch contains `claude/batch-1222-28` at 0fce221f**, the PRs that land before it, so until they are on master the diff here also shows their changes. Merged by hand: `services/adequacy/island_survival.py` (the batch's `idle` shortfalls, with this PR's `INFEASIBLE` and "not checked" rule) and `CampusIslandSection.tsx` (both wrapping cells kept). `tests/test_island_shortfall_hint.py::_step_hub` now has 1 kW of critical load: without it the survival check checks nothing, and now says so.

### Before and after, every shipped template with an island sidecar

Ride-through verdict and cost of island capability (EUR/a). "Fixed" is the same template with every size fixed.

| Template | Before | After | Fuel on site (new line) |
|---|---|---|---|
| Data centre, as shipped | pass, 2,208,643 | pass, 2,208,643 | unknown: no fuel tank in the model |
| H2 hub, as shipped | pass, 5,647,556 | pass, 5,647,556 | no line (no autonomy asked) |
| Microgrid, as shipped | pass, 184,125 | pass, 184,125 | unknown: no fuel tank in the model |
| Data centre, fixed | **pass, 0** | unknown, no cost | unknown |
| H2 hub, fixed | **pass, 0** | unknown, no cost | no line |
| Microgrid, fixed | **pass, 0** | unknown, no cost | unknown |
| Data centre, staged | unknown, "No island study…" | unknown, names the stages | unknown |
| H2 hub, staged | unknown, "No island study…" | unknown, names the stages | no line |
| Microgrid, staged | unknown, "No island study…" | unknown, names the stages | unknown |

Raw rows: `.scratch/claude-island-study-not-checked/tables/`. Shots (light and dark): `.scratch/claude-island-study-not-checked/shots/`.

### Known limits

- Staleness after a network edit is the next PR (M9). The reactive range at solved size 0 is its own PR (M7).
- "Fuel on site" is a scorecard line, not a gate of the data-centre run: `eh_datacenter@1` stays byte-equal for the runs started on it, so a gate needs a new profile version. The run's ride-through rules warn on every run.
- A critical load that is switched off still counts at its full demand in the island limits, as on master: follow-up 02.
- Only refusals that start with a limit's engine name are reworded. Other refusals keep the engine's sentence, some with a field name in it.

### Tests

- Mutants on the changed lines of the five backend modules: 386 made on head 4a8ca193, 381 killed; one of the five survivors has a test now, and so does the generator efficiency of each period, which the script does not mutate. On the lines changed since: 40 made, 39 killed. Each of the five that are left is explained in the comment on the PR and makes no difference a user can meet.
- Run locally on the merge of `claude/batch-1222-28`, all passing: 99 backend test files (island, scorecard, campus, reports, workbook, run profiles, pilot evaluation; 4,486 tests, 24 skipped), 94 mapped frontend test files and `tsc`. The full affected set in random order is left to CI.
- CI on 85d96c5c also showed an old order dependency between two test files, the same on master: `test_solve_queue_concurrency.py` emptied the list of queue workers, so a reset could not retire the extra one, and `test_lc19_queue_retry_journey.py` then hung if it ran later in the same process. Fixed in the first file; no product code.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated)

Session: session_01G7qCunRZ8PwwLSzTjMufqy

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCunRZ8PwwLSzTjMufqy
