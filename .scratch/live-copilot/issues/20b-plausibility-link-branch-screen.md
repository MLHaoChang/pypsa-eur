<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LC-20b — plausibility branch screen covers Links

Status: ready-for-agent
Type: task
Parent: LC-20 (`20-results-plausibility-check.md`), PR #851
Source: GK A on #851 (physics review @32842b04): "Better, cover Links … Do it in this PR or file a follow-up; with a follow-up, the note stays."

## What

`services/results/plausibility.py::_branches` screens Lines and Transformers only. Since #851 it lists
"Links (incl. DC links) are not covered by the branch screen." under `not_evaluated` whenever the
network has Links, so `branch_overload` can never read `passed` on such a network (fail-closed,
GK B ruling on #851).

Screen Links in the same rule:

- forward: `p0(t)` against `p_nom(_opt) · p_max_pu(t)`;
- reverse: `p0(t)` against `p_nom(_opt) · p_min_pu(t)`;
- the limit applies to `p0`, not `p1` (efficiency losses sit on `p1`);
- use `p_nom_opt` when `p_nom_extendable`, and the same relative tolerance (`REL_TOL`) and
  multi-period build-year/lifetime handling as the Line/Transformer screen;
- drop the "Links not covered" note once Links are screened.

## Done when

- A Link above `p_nom·p_max_pu(t)` forward, or below `p_nom·p_min_pu(t)` in reverse, is a
  `branch_overload` finding whose facts name the Link, snapshot and limit.
- A network whose Lines and Links are all within limits reads `passed`.
- Boundary tests at the relative tolerance, and a test that a large `p1` with an in-limit `p0` is not
  a finding.
- GK A OK on physics.
