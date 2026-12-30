# te 58 follow-up: the study's solve is not served after a new sign-in and "Resume project"

Status: needs-triage; partly done (#3085), checked 2026-12-30; left: After signing in again the study's solve is still not restored for the results pages, so figures come from the live network; some views now warn and ask for a re-run.

Found in the te 58 PR 2 walkthrough (H2 staged, `eh_h2_hub_staged`). After the Guided study (no dispatch solve), the Results routes serve the study's solve (#2217) until the user signs in again and resumes the project. Then `/api/results/cost_breakdown` answers a plain 204 (no `X-Results-State`), and Expert Summary falls back to the study-only verdict without the figures.

Likely cause: the held solve lives in the in-memory solver state (`solver_state["eh_study_solve"]`, `services/study_solve.py`) and is not restored when the project is reopened. During the walkthrough the backend also ran under `--reload`, which could clear it as well; reproduce without `--reload` first.

Options to weigh (GK A): restore the held solve from the study's saved network on reopen, or say in the Summary that the study's figures need the study re-run.

## Comments

- 2026-12-22 (dc-expert 02/08 builder): seen again without `--reload`, on the data-centre template after a new sign-in. The study's record is restored and reads `done`; the held solve is not. (Corrected: after a normal save and reopen `edited_since_study` is false, so no out-of-date notice shows either.) The FMECA and the COPT then read the live network and leave out the unit the study built, and their "Left out" line (`study_solve.left_out`) cannot name it, because it reads the held solve. `study_solve.nc` still holds the sizes beside the project, so restoring the held solve from it on reopen would fix the figures and the line together.
- 2026-12-22 (#3085, second pass): the COPT, the FMECA and the live FMEA rows now say "The sizes from the last study are no longer loaded, so units it sized may be missing from these figures. Run the study again to include them." The figures themselves are still the live network's; restoring the held solve on reopen stays open here.
