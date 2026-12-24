<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 29b A sampled pocket whose Monte Carlo draws no outage shows 0, not its closed-form bound

Status: done (#2839)
Type: enhancement
Review: GK A (adequacy engine); UX if a visible sentence changes.
Confidentiality: SAGC-1. Public standards and generic engineering only.
Source: DC COH 29 (this PR), GK A (57) review finding F2, under GK A (55) ruling 2.

## Problem

A critical pocket whose feeders the Monte Carlo samples (`critical_feeders`, `mc`) can read 0 with a confidence interval of [0, 0] when no draw lands an outage in the sampled windows. On the generic EH site (two N-1 feeders, 0.005 unavailability and 72 h repair each) the estimate is exactly 0 at 200, 1000 and 3000 draws: the sampled windows (504 snapshots of an 18-year horizon) rarely hold a ~36 h double outage. The result shows that 0 as the pair's figure, while the true value is bounded above by the closed form, the product of the feeders' q x 8760 taken as independent (0.005 x 0.005 x 8760 = 0.22 h/yr). That bound is an upper bound the pocket's own supply can only lower.

## Wanted

- A sampled pocket whose MC estimate is 0 with CI [0, 0] carries the closed-form bound of its feeders (the product of their q x 8760, independent) as its CI upper end.
- The result names the method for that pocket: "sampled; closed-form bound where no outage was drawn".
- A test on `eh_site`'s two-feeder pocket: estimate 0, CI upper end 0.219 h/yr, the method string, and the verdict still "pass" against the 2 h/yr goal.

## Out of scope

- Common-cause failure between the feeders (the template ledger states beta = 0, assumed).
- Any change to the template (DC COH 29 already adds the second feeder).

## Acceptance criteria

- The three items above, with GK A's review of the engine change.
- Any new visible sentence has a UX OK.

## Result

- The MC (`mc._PocketRun.count_drawn`, single-area and two-area kernels) counts, per sampled pocket, the (hour, draw) cells drawn with every feeder out while the pocket has load; `mc_adequacy` returns the sum over batches as `pocket_cut_cells_drawn`. It changes no draw and no LOLE (pinned).
- "No outage was drawn" is that count being 0: the pocket's own figure is then identically 0 with [0, 0]. `critical_feeders.bound_undrawn` adds the pocket's closed form (Π q, independent, over its loaded hours) to the upper end of `lole_ci` only (Boole, GK A C1: each period's `min(hi + P, h)`, the total the sum of the periods'), keeps the MC estimate, and gives its rows `method` "sampled; closed-form bound where no outage was drawn" and `lole_ci_h` [0, bound]; `lole_h` stays unassigned (GK A C2). A pocket whose cut was drawn keeps `method` "sampled" and the MC's interval.
- One sentence added to the certification note, in UX (53)'s wording: "The simulation drew no hour with Critical feeder and Critical feeder 2 out together, so the upper end of the confidence interval uses their closed-form figure, 0.22 h/yr, which takes each feeder's outages as independent." Shot: `shots/29b-no-outage-drawn-light.small.png` (`pypsa-gui/frontend/scripts/coh29b-undrawn-shots.mjs`).
- Against a 0.1 h/yr goal the same site is no longer a pass (upper end 0.219 h/yr).
- Template results, default strong-grid pack, 200 draws, before -> after: eh_site CI [0, 0] -> [0, 0.219] h/yr, estimate 0 both; datacenter, h2_hub, microgrid, ipp_hybrid unchanged (no sampled pocket). With the 2 h/yr goal eh_site still passes.
- Common cause stays beta = 0 as the template ledger states. The EUE interval gets no closed-form addition.
