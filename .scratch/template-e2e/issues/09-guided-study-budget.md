<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 09 — Guided cannot choose the study size; the staged concentrator study runs 15+ minutes

Status: done; (b) merged in #2169 (TE0912-HORIZON-1), (a) the Guided "Calculation steps" field merged in #2178; the live "N of M calculation steps" count while a study runs moved to issue 69
Owner: unassigned
Size: S (a) or S (b)
Gated: UX (a); GK A (b)
Likely files: pypsa-gui/frontend/src/pages/hubDesign/shared/GoalStudyRun.tsx (the progress line and Abort); pypsa-gui/frontend/src/pages/results/EhReferenceDesignPanel.tsx (the only `budget_solves` field, 1 to 120); pypsa-gui/backend/services/run_profiles.py (`eh_study` profile, `budget_solves: 2`)
Journey fit: set up the question (section 8) → run (section 9) → wait → results. The wait is where a user needs to know how big the study is, and the PR-CI journeys need a small one.
Expected-fail id: `budget` (template-journeys.mjs; PR #1629).

## What

When a user starts the study in Guided (section 9), the page says "Studying… up to N calculation steps" and offers only Abort. There is no way to see the size before the run or to choose a smaller one. The same size can be set only in Expert, in the reference-design panel (1 to 120). For most templates the default is small. For the Mining Concentrator (staged growth) it is not: 26,280 hourly snapshots over three periods and up to 30 steps, and the study had not finished after 15 minutes, with the user watching a progress line and an Abort button.

Run times measured by the short journeys (local container, default settings):

| Template | Run |
|---|---|
| eh_datacenter | 25 s |
| eh_datacenter_staged | 58 s |
| eh_site (hospital) | 63 s |
| eh_microgrid | 12 s |
| eh_microgrid_staged | 90 s |
| eh_h2_hub | 25 s |
| eh_h2_hub_staged | 53 s |
| eh_ammonia_staged | 178 s |
| eh_concentrator_staged | not done after 15 min |

Consequence for CI: PR CI cannot wait for the concentrator verdict, so its short journey starts the run, checks the progress line and aborts it. The full journey on the schedule waits up to 50 minutes.

## Candidate fixes

**a) A study-size line in Guided section 9** (recommended first: it also serves the user). Show the study size as an editable line labelled "calculation steps" next to "Run study", using the existing study-size value. GAP03-ADD-1 applies: Guided edits existing values.
- Journey steps once built: section 9 has a field labelled "calculation steps" (the `budget` predicate); set it to 2; run; the progress line reads "of 2 calculation steps" (the `budget` predicate); for the concentrator the verdict arrives within the short budget; the progress line reads "of 2 calculation steps". The concentrator short journey then waits for the verdict instead of aborting.

**b) A smaller default study size for the staged concentrator.** One line in the template's run profile, but it changes the study results the template produces, so GK A reviews it.
- Journey steps once built: the concentrator's short journey waits for the verdict within 300 s; the abort branch (`slow: true`) is removed.

Both can ship; (a) alone leaves the concentrator slow by default.

## Acceptance

- A Guided user can see and change the study size before a run, or the concentrator's default finishes within the short-journey budget.
- The `budget` marker in `template-journeys.mjs` flips to a normal assertion and, for (b), the `slow` branch goes.

## Triage (2026-11-19, master 9f850d36)

Checked by code reading only; the app was not re-run. Still true: `GoalStudyRun.tsx` shows the size only in the progress line, and `run_profiles.py` `eh_study` still has `budget_solves: 2` with no Guided field. Scope: fixes (a) (UX gate) and (b) (GK A); one PR each. Fix (b) is also in scope. Decision (owner, 2026-11-19, TE2E-09-SMALLER-1): lower the staged concentrator's default horizon/budget in its run profile; GK A reviews the changed results; fix (a) still lets users go bigger. Acceptance for (b): the concentrator's short journey waits for the verdict within 300 s and the abort branch (`slow: true`) is removed. Blocked by: none.

## Fix (b) done (2026-11-30, owner decision TE0912-HORIZON-1)

- The concentrator's default horizon is one 1,030-h window per period (issue 12 (a)); the template recommends `budget_solves` 6, read by `formFromTemplate` (Guided and Expert) and its server mirror `flow_service.site_card_study_body`.
- Study wall time with 6 steps: 196 s on 4 vCPU, 218 s on 2 cores (under the 300-s short budget with 20 % margin). `template-journeys.mjs`: the concentrator's `slow` abort branch is removed; it runs to the verdict in short mode.
- At 6 steps: plan 1 + FMEA 2 + levers 3. Levers stays not established: the import-cap options (0 / 25 / 50 MW) get no solve; 9 steps would establish it. DTC is not run; frontier and redundancy are skipped. Fix (a) should say so next to the field.

### Binary check on the window (GK A (40) W4, recorded per GK A (41) N1(a))

- **Network:** the template's default build: `eh_concentrator_staged`, 3 periods (2027, 2030, 2035), each a 1,030 h window from hour 6,048. It was created through the app API with `POST /api/projects/from_template/eh_concentrator_staged`, with a dummy site anchor, because the run otherwise refuses with 422 `site_location_missing`. It was then solved with `/simulation/run` and checked with `/results/process_uc_check`.
- **Solver:** HiGHS. The plan is a plain LP (the window marker keeps process UC `plain`), with objective 174,552,239 EUR and a solve time of 18.4 s. The check uses binary UC with the default MIP settings (gap 0.01, no time limit) and took 48.3 s on 3 workers.
- **Weeks:** two 168 h weeks per period, starting at hours 173 and 688 of the window. Each week is re-solved with capacities fixed at the plan and starting from the plan's store levels and unit states. It is solved once as the plan's LP and once with binary UC.
- **Result:** status ok, nothing flagged (the threshold is 2 % cost or any extra shortfall).

| period | week from hour | binary vs LP cost | extra shortfall |
|---|---|---|---|
| 2027 | 173 | +0.68 % | none |
| 2027 | 688 | +0.75 % | none |
| 2030 | 173 | +0.76 % | none |
| 2030 | 688 | +0.71 % | none |
| 2035 | 173 | +0.00 % | none |
| 2035 | 688 | +0.54 % | none |

- **Worst gap:** +0.76 %, 2030, the week from hour 173.
