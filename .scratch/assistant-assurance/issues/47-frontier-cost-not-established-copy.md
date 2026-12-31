<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Frontier panel: a step whose cost was not established reads "no plan meets this target"

Status: needs-triage; partly done (#3060, #3288), checked 2026-12-30; left: The extra 'also check' point is not done: the sizing loop still passes on a solver cost without checking that it is a real number.
Review: UX
Blocked by: none (follows #2241, AA 21)
Size: S
Type: task
Found by: AA 21 (#2241) review, GK A follow-up, 2026-12-02.

## Problem

Since AA 21, a frontier step whose adequacy report has no established cost (the solve recorded no finite objective) is `status: "cost_not_established", point: null, reason: "objective_not_finite"` (`services/adequacy/frontier.py`). `pypsa-gui/frontend/src/pages/results/FrontierPanel.tsx:331` prints every non-ok row as "no plan meets this target (<status>)", so this row reads "no plan meets this target (cost_not_established)". That is false: the plan met the target; only its cost is unknown. It also shows the raw status word.

## Scope

UI copy only, UX-gated: give `cost_not_established` its own wording (for example "cost not established: the solve recorded no finite objective"), keep `no_report` and the unreachable rows as they are, and pin it in the FrontierPanel tests. `EhReferenceDesignPanel.tsx:~1968` prints `p.status` raw in its table too; check it in the same pass.

Also check (not filed separately): `services/adequacy/sizing_loop_runner.py:402` reads `float(n.objective)` directly and may have the same non-finite problem; it is outside issue 21's reader list.
