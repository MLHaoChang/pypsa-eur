<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-32 (A): each repeat of the reserve-margin loop makes the plan bigger and dearer

Status: needs-triage

**What is wrong.** The loop starts 5 % above the margin the project already has and accepts the first plan that meets the target. With "keep the result" that margin becomes the setting. The next run starts 5 % above it, and so on. Each run says the target is met and the plan is verified, and never says that the plan already met it. This is E8-09's cause, with an effect that grows.

**Numbers** (`harness/e8_loop_repeat.py`, target 1 h; the plan before the first run already has 0.16 h):

| Run | Margin kept | Capacity | Cost |
|---|---|---|---|
| before | none | 180.00 MW | 26,280 EUR |
| 1 | 35.5 % | 182.31 MW | 72,533 EUR |
| 2 | 37.3 % | 184.74 MW | 121,098 EUR |
| 3 | 39.1 % | 187.29 MW | 172,091 EUR |
| 6 | 45.3 % | 195.73 MW | 340,959 EUR |

By hand, run 1: 1.69 percentage points of 130 MW, at 95 % availability, is 2.31 MW. The unserved-energy loop is stable: six runs, the same setting and cost.

**Line at fault.** `margin_loop_runner._position_x0`: the start is the plan's own margin times the overshoot.

**Fix.** As E8-09: test the user's own plan first and stop there if it passes. Test: two runs in a row give the same margin and cost.
