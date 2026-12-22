# te 58 follow-up: the study's solve is not served after a new sign-in and "Resume project"

Status: needs-triage

Found in the te 58 PR 2 walkthrough (H2 staged, `eh_h2_hub_staged`). After the Guided study (no dispatch solve), the Results routes serve the study's solve (#2217) until the user signs in again and resumes the project. Then `/api/results/cost_breakdown` answers a plain 204 (no `X-Results-State`), and Expert Summary falls back to the study-only verdict without the figures.

Likely cause: the held solve lives in the in-memory solver state (`solver_state["eh_study_solve"]`, `services/study_solve.py`) and is not restored when the project is reopened. During the walkthrough the backend also ran under `--reload`, which could clear it as well; reproduce without `--reload` first.

Options to weigh (GK A): restore the held solve from the study's saved network on reopen, or say in the Summary that the study's figures need the study re-run.

## Comments

2026-12-22 (tail of #3060): reproduced over HTTP without `--reload`, at 9e6cfeba. Run a study on a project with no dispatch solve, save it, drop every resident context (what a new process does), then `GET /api/projects/{name}`:

| | After the study | After the reload |
| --- | --- | --- |
| `/results/eh_study` | done, not edited | done, not edited |
| `/results/eh_review` | ok, not stale | ok, not stale |
| `cost_before_shortfall_eur` | 15642.1 | null |
| `cost_before_shortfall_reason` | null | null |
| `/simulation/status` | dispatch fresh, objective 15642.1 | dispatch none, objective null |

So the Summary shows the study's verdict with no study cost and no reason. The likely cause above is right: `eh_study` comes back from `results_state.pkl` (`eh_study_record`), but `eh_study_solve` is not in `RESULT_STATE_KEYS`, so `study_solve.fallback` has nothing to serve. `study_solve.nc` and its stamp are on disk beside a saved project, but only the grid checks and the investment case read them (`read_file`). They hold the network only, not the solve's config or its side results (`last_lost_load`), which `study_cost` needs.

Opening another project and coming back within one process did not lose the cost: `activate` swaps back to the resident context. Fix together with issue 93, which is about the same key.
