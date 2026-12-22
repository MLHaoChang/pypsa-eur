<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# A fast dip passes the rate-of-change limit

Status: ready-for-human
Rank: A
Area: E3, control design and dynamics

The rate of change is the frequency at 0.5 s divided by 0.5 s, for the first window only. When a fast battery turns the frequency around inside that half second, the fall and the rise cancel. A later, steeper change is never read.

| Case (genset 10 MW, H 1.5 s, fast-response battery 10 MW, preset values, limit 1 Hz/s) | Engine | 500 ms window moved over the event |
|---|---|---|
| 3 MW step | 0.15 Hz/s, pass | 1.34 Hz/s, fail |
| 4 MW step | 0.70 Hz/s, pass | 2.32 Hz/s, fail |

Two routes: the moving window on the engine's own trace, and on a separate integration (1.35 and 2.32 Hz/s). With gensets and grid-forming batteries at the shipped settings the two readings differ by under 1 %, so the error matters mainly with fast frequency response.

Source: ENTSO-E's synthetic inertia guidance describes a 500 ms rolling window. A turbine makers' note reads the 500 ms as not rolling, so the definition is an owner choice; the first window alone still hides the steepest half second.

Who sees it: the frequency events table, the failing hours, the frequency cuts and the recommended battery settings.
Line: `gridspine/static/frequency.py`, `metrics` (`rocof_w`).
Fix: take the largest absolute change over any window, counting the frequency before the event as nominal. Test: the two rows above.

Reproduce: `PYTHONPATH=.:pypsa-gui/backend python .scratch/engine-check-2026-12-22/harness/e3_findings.py` (section e3-01).
