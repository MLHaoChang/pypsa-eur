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

Taken on the first form of this change (#3092 at 9e531080); not repeated on the rebuild.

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

## As built

The size is `ActivityContext.capacity_by_period` (the solved size under activity, each step of a staged link from its own build year), at most `UNBUILT_LINK_MW` counting as not built. A study saved before this with a link ranking reads out of date through `study_rules` (rule `link_sweep_solved_size`), as a whole. This replaces C7's per-reader reading (coordinator, rebuild of #3092). The reason texts are UX's from #3092, in place of C2's.

Still open, both as before this change:

- The FMEA worksheet does not show `sweep_left_out` or `study_left_out`, so its ranking can read as complete.
- Report documents print `fmea_top` rows without saying that the study is out of date.
