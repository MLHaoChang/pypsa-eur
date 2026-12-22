<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 The link-outage sweep skips links the solver sized

Status: ready-for-agent
Size: S
Review: GK A
Source: GridSpine coherence review 2026-12-22, master f11b1555
Evidence: CONFIRMED on the scan, re-run by the review: `repro/C/s5_classb.py`
Related: Not ../../walkthroughs/e2e-2026-12-22/dc-expert/issues/08, which is the workbook sheet

## What

The scan reads `p_nom`, not the solved size. With the grid import and site transformer sized from 0 (49.7 and 80 MW built), both drop out of the sweep and out of its refused list. From the code, the study then says no link carries outage data.

## Fix and acceptance

Read the capacity through `copt.solved_capacity`, with the activity mask.

- [ ] Sized links are swept; an inactive one is not
- [ ] A link left out is always named with its reason

## Files

Paths are relative to `pypsa-gui/backend/` unless they start with `gridspine/` or `.scratch/`.

`services/adequacy/sweep.py:601`

## Comments

### Plan GO with conditions, GK A2 (3), 2026-12-22 (verbatim)

Q2: Agreed. Only links with outage data are named, as `basis_refused` does today.

C1. Order: activity, then capacity, then basis refusal. An inactive or unbuilt link is on `left_out` only, never also on `basis_refused` (GK A (60) 3).
C2. The reason claims only what the network can show. An unsolved network and a link the solve declined both read 0, and a reload can drop the evidence (GK A (67) 2). So for an extendable link: "no capacity in this plan: the solve built none, or it has not been solved". For a fixed link with p_nom 0: "no capacity entered". Test one case after save and reopen.
C3. Solver noise is not capacity: a size of about 1e-9 MW is left out, not swept. Use one named tolerance, tested on both sides.
C4. More links are now swept, so more solves run. List, per shipped template with links that carry outage data, the count before and after on a solved copy, and whether `fmea_top` still fits the default `budget_solves` and MAX_CLASS_B_LINKS. If one no longer fits, tell me before you build further.
C5. Test a grid import sized from 0 that is also the commercial `poc_link`: its outage solves to optimal, or the row says it did not. It never shows 0.
C6. `left_out` is read from the same network state as the scan, before any solve of the sweep.
C7. Old records (GK A (67) 4): a stored `fmea_top` result or sweep record made before this change must not read as current on a network where the scan now picks other links. Test with a record written by master.
C8. In `/fmea_modes` follow the existing names: `sweep_left_out`, `study_left_out`. `/fmea_modes` readers see no text for them, so say that in the PR body. Check that the frontend's `plainReason` still handles the new readiness and study reasons.

REVIEW (15 and 11): second pass needed (criticality, voltages and MVAr change). Security not needed. UX for the new refusal, reason and log texts. If Switched-off parts must land first, opening with 15 alone is fine. D1 touches solver_service.py, which other open PRs may also change, so merge master before you ask for review.

### C4 measurement, 2026-12-22

Links with outage data / swept before / swept after, on a copy solved with the template's solver config:

| Template | Data | Before | After | New |
|---|---|---|---|---|
| eh_ammonia_staged | 5 | 2 | 4 | electrolyser_new_2030, electrolyser_new_2035 |
| eh_h2_hub_staged | 6 | 3 | 5 | electrolyser_new_2030, electrolyser_new_2035 |
| eh_h2_hub | 3 | 3 | 3 | |
| eh_concentrator_staged | 1 | 1 | 1 | |
| eh_microgrid | 1 | 1 | 1 | |
| eh_datacenter, eh_datacenter_staged, eh_ipp_hybrid | 2 | 2 | 2 | not solved (see below) |
| eh_microgrid_staged | 1 | 1 | 1 | not solved (see below) |

The last four templates did not solve in the bare script (it wrote no `island_config.json`; the IPP hybrid failed validation), so their "after" is on the unsolved network. All their links with outage data were already swept before. MAX_CLASS_B_LINKS (20) holds everywhere. `fmea_top` costs links + 1 solves: 5 instead of 3 and 6 instead of 4, against a default `budget_solves` of 30. What earlier stages leave of that 30 has not been measured.

### Readers of `study_state.edited_since`, 2026-12-22 (GK A2 (7), ask 1)

A record from before `CLASS_B_RULE` reads out of date only for a reader that shows the link ranking. The others pass `link_ranking=False`; an edit still marks them all. The default is the safe side.

| Reader | Link ranking | What it shows |
|---|---|---|
| `/eh_study` (and `/eh_review`, `/eh_reference_design`, which read its flag) | shows it | the study panel, the Results card, the review's dominant-mode finding |
| `copt_endpoint.study_fmea_args`, `_edited_since_sweep` (`/fmea_modes`, the workbook's FMEA sheet) | shows it | the worksheet's rows |
| `fmea_sweep_runner._sweep_reference` (FMECA table, file and report chapter) | shows it | the sweep's criticality per link |
| `study_solve.withheld_state`, `fallback`, `write_file` | does not | the study's dispatch, live and as a saved file |
| `/eh_front` | does not | the cost against reliability table |
| `compare._saved_study` | does not | cost, unserved energy, LOLE, certified |
| `grid_readiness._active_study` | does not | the expected-shortfall row |
| `run_gates._eh_record` | does not | three gates: the study's status and skipped stages, the review's high-severity findings, the off-grid stress. The one finding built on the ranking (`fmea_dominant_mode`) is medium, so no gate reads it |
| `provenance_graph/runs.py`, `provenance_graph/eh_study.py` | does not | the study's run as the source of expected shortfall, design cost and verdict; neither graph has a node for the ranking |
| `campaign._snapshot` | holds none | log entries without rows or report |
| `/frontier`, `/mc`, `/coupling_loop`, `/margin_loop`, `/front`, `harness/run_loops.py` | holds none | records of other studies, which the rule never matches |

`eh_report.report_freshness` asks `class_b_rule_moved` itself: it judges the stored report, which holds the ranking.

### When other changes cannot be told, 2026-12-22 (GK A2 (8) and the second pass on c040c22b)

`edited_since_cause` sends `link_sweep_rule_changed` only when `edited_since(record, link_ranking=False)` is False. When that is None (a saved project's study from before `sidecar_digests`) it sends `link_sweep_rule_changed_rest_unknown`: the ranking's readers say that the check changed, and everything else reads as it does for null, never as "not edited".
