<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# E1-41 A line that is shut for an hour still blocks its ring

Status: ready-for-agent (after issue 09)
Rank: A
Found by: the builder of #3280 (session_01G7qCujjHeZbTFZ2ns8JWbG); GK A (74) got the same result

A line shut by the hour (`s_max_pu` 0) stays in PyPSA's cycle constraints, so no power may flow through the rest of its ring. In a ring of three lines, shutting the weak one should let 100 MW through; the solve delivers 0 MW in that hour.

**Do:** leave a shut line out of the cycle constraints in its hours; say in the result which lines were open in which hours. Check every other user of the same rows: N-1 (SCLOPF), several periods, the rolling solve, and the load flow after the solve, which must treat the line as open too.

**Done when:** the ring delivers 100 MW; random rings match a separate solve per hour with the line taken out; all templates before and after, naming those with a ring or parallel transformers.

## Wider than filed (2026-12-23, by the builder; GK A asked to confirm)

A line that is switched off (`active` = false) still blocks its ring in every solve without investment periods. Shown in the app's own solve on a ring of three lines, 100 MW load, 200 MW plant: weak line deleted, 100 MW arrive; weak line switched off, 0 MW arrive, status "optimal", no warning.

Cause: PyPSA 1.1.2 builds the ring equations from all lines and drops only the switched-off line's own flow, so the others must add up to 0. With investment periods PyPSA leaves the line out and the result is right. Transformers use the same code (not tested yet). The nine templates have neither lines nor transformers in the plan. Way out today: delete the line.

Order: before E1-42.

Confirmed by GK A on master with own cases, rank A, GO given. Line or transformer switched off: wrong in one-year and rolling solves, right with investment periods; with N-1 a one-year solve stops with an error. Line shut by its hourly limit: wrong in every way of solving tried.
