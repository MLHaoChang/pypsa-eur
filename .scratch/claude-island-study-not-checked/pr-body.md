## Changes proposed in this Pull Request

**A cost-of-islanding study that checked nothing no longer reads as a pass.** First PR of the "False passes" package (2a). Spec and gatekeeper conditions M1-M9: `.scratch/walkthroughs/e2e-2026-12-22/microgrid/issues/03-island-study-checked-nothing-reads-pass.md` and `.../h2/issues/18-island-ride-through-false-pass.md`.

- One rule, `services/solver/island.py::not_checked_reason` (M1). The producer, every reader of a stored study (`settled_study`) and `island_survival` call it. An unchecked scenario has no objective, no cost and no "limits reached" (M4).
- Scorecard: `unknown` with the reason; a known fuel shortfall fails the ride-through line (M2); fuel has its own line, "Fuel on site" (M3).
- Report, Word report, workbook, Guided Control tile and the Island & ride-through table say "Not checked" with the reason and leave the cost empty. Guided's Dynamics stage is not done when no scenario was checked (M5).
- Staged projects: `GET /island` carries `study_refusal`; the Expert run button is disabled with the sentence beside it; the run answers 422 with `error_kind: island_study_multi_period_unsupported` in the same sentence. A study stored before the project was staged no longer shows its cost.
- Follow-up filed (M6): `.scratch/claude-island-study-not-checked/issues/01-island-study-of-a-fixed-plan-runs-the-survival-check.md`.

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

### Questions for the reviewers

- **Engine gatekeeper:** a study that checked nothing but has a known fuel shortfall reads `unknown` with both reasons on the ride-through line. Is that right, or should it fail (M2)?
- **UX:** the reason ends with " Fixed: <unit names>." because M1 asks for the names. Is that fine?

### Known limits

- Staleness after a network edit is the next PR (M9). The reactive range at solved size 0 is its own PR (M7).
- The new "Fuel on site" row is also a warning gate of the data-centre run. Where no autonomy is asked for, that gate reads "no evidence", as "Grid-forming ability" does today.
- Only refusals that start with a limit's engine name are reworded. Other refusals keep the engine's sentence, some with a field name in it.
- Mutant results: see the comment below, added when the run ends.
- Run locally on this head or its parent: all 224 tests of `test_island_study`, `test_island_rows`, `test_island_survival` and `test_island_not_checked`, `test_campus_island_service`, the contract tests, `tsc` and the mapped frontend tests. CI must cover the rest: the mapped backend tests and the random-order run were cut off at 240 s with no failure so far, and the full affected set was not finished.

## Checklist

**Required:**
- [x] Changes are tested locally and behave as expected.
- [x] Code and workflow changes are documented.
- [x] A release note is added as a new file under `doc/release-notes.d/` (see its `README.md`); `doc/release_notes.md` is not edited directly.
- [ ] The description is human-written and any AI-generated content is marked. (AI-generated)

Session: session_01G7qCumrotfqp1ZxMjNEQJr

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_01G7qCumrotfqp1ZxMjNEQJr
