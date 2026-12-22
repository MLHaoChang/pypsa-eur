<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E8-09 (B): the margin loop does not say that the plan met the target before it started

Status: needs-triage

**What is wrong.** The first solve, at the user's own margin, is never tested against the target. The loop starts 5 % above that plan's own margin, finds the target met and advises that higher margin.

**Numbers** (case `m1`). Target 10 h. The plan without any margin has LOLE 0.159 h (exact 0.158 h) and costs 26,280 EUR. The loop reports: "verified at a reserve margin of 35.5% ... To keep it, set reserve_margin = 0.3549", a plan of 72,533 EUR with the same LOLE. Nothing says the target was already met.

Run: copy `harness/e8_adequacy_loops.py` to `pypsa-gui/backend/tests/test_zz_e8.py`, then `E8_CASE=<case> E8_OUT=<file> python -m pytest -q tests/test_zz_e8.py`. `harness/e8_exact_lole.py` is the second route: exact enumeration of the unit states, no app code.

**Line at fault.** `margin_loop_runner._position_x0`: the probing solve is read for its margin only.

**Fix.** Sample the probe's plan too; if it passes, end with "already met at your own margin". Test: case `m1` must name the plan the user started with.
