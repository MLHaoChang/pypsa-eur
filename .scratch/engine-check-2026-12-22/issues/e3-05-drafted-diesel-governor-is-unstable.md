<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# The drafted diesel governor swings without settling in PSS/E's equations

Status: ready-for-agent
Rank: A
Area: E3, control design and dynamics

The PSS/E pack gives every reciprocating genset a DEGOV1 governor with typical values (T1 0.2, T2 0.1, T3 0.5, T4 1, T5 0.1, T6 0.2, TD 0.024, K 25). With the templates' inertia of 1.5 s, one such genset on an island never settles.

Two routes: the rightmost eigenvalue is +1.67 with a 6.6 rad/s swing (positive means growing), and a separate time simulation of a 3 MW step swings between 47.39 and 48.61 Hz to the end. The frequency check gives a settled 49.40 Hz for the same genset. Eigenvalues turn negative at an inertia between 2 and 4 s, so a battery that adds inertia can hide it.

The check's own governor time constant `T_g_s` is not carried into the record, so the pack and the check describe different gensets.

Equations: PowerSimulationsDynamics.jl's DEGOV1 page. Not run in PSS/E. The pack labels the values "typical (assumed)" but says nothing about stability.

Line: `gridspine/handoff/campus_bundle.py`, `DEGOV1_TYPICAL`, `_degov1`.
Fix: use a set that is stable at the genset's own inertia and matches `T_g_s`, and refuse or flag one that is not. T1 0.01, T2 0.02, T3 0.2, T4 0.25, T5 0.009, T6 0.0384 settles (rightmost eigenvalue -1.35); its values were typed from memory and need a cited source. Test: the eigenvalues of the drafted record at the campus inertia.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-05).
