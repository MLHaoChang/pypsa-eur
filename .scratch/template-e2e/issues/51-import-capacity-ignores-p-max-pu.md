<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 51 — The connection limit reads the import link's p_nom and ignores its p_max_pu

Status: ready-for-agent
Model: claude-opus-5-5
Review: GK A
Blocked by: none
Size: M
Source: te 20 PR A (GK A 40, 2026-11-28); found by te 18
Severity: wrong figure
Area: GK A (engine: `flow_service.import_capacity`)

## What

`flow_service.import_capacity` sums the grid import Links' `p_nom` and does not read `p_max_pu`. A tie that can carry only part of its rating reads as its full rating. This affects:

- Guided readiness (the connection row and the `CAP_*` sentences come from the same function);
- the report's sizing row "Grid connection (import limit, not counted)";
- the te 18 Summary grid note.

On the island microgrid's off_grid pack, the tie's `p_max_pu` is 0, so the site runs off the grid, but the report reads "20.0 MW · peak import 0.0 MW · within the limit".

## Failing cases

| Import link | Reads today | Expected effective limit |
|---|---|---|
| p_nom 20, `p_max_pu` 0 static and in every series value | 20 MW | 0 MW: off the grid (te 18's words "none, the site runs off the grid") |
| p_nom 20, static `p_max_pu` 0.5 | 20 MW | 10 MW |
| p_nom 20, `p_max_pu` series with max 0.5 | 20 MW | 10 MW, per period on a staged plan |

Expected: the effective limit is p_nom × max(p_max_pu), per period on a multi-period network, summed over the import Links. The connection check compares each period's peak against that period's limit.

## Notes

- The readiness `CAP_*` sentences read the same function. A 0 effective limit needs its own sentence; `CAP_ZERO` today says "set one or choose another site type", which is wrong for an islanded tie.
- Separate from te 20's follow-up (a). There, `eh_study.py` passes the study's request, and an off_grid request makes `eh_report._connection` return check "off_grid", rendered in te 18's words.
- The pins in `tests/test_sized_design_parity.py` and `tests/test_flow_connection_limit.py` would need updating.

## Comments

GK A (46), plan GO on option (a), 2026-12-08, verbatim:

> (a): the weak-grid chain keeps reading rating_mw, so the pack writes p_nom back unchanged and keeps p_max_pu. There's one derate, not two, and archetypes stay untouched. Test it: a 20 MW tie at pu 0.5 through with_network_import and _with_network_import_cap gives a study whose effective limit is 10 MW, not 5, and the pack write is a no-op on p_nom.
> T1 The check never under-reports. A time-varying p_max_pu whose max is 0.5 but which is 0.2 at the peak hour must not pass. The "exceeds" check compares demand with p_nom·p_max_pu(t) per snapshot (each period's breach named, with its worst hour and margin). The max-over-time figure is only the displayed "up to X MW". Test: a series at 0.5 off-peak and 0.2 at the peak hour, where the peak exceeds 0.2·p_nom, reads exceeds.
> T2 Per period, count only the import Links active in that period (build_year and lifetime, as the GK A (37)/(38) firm-capacity cap does). Direction follows the GK A (38) Link rule: an import link's rating is p_nom × p_max_pu in its import direction. Keep p_nom as today for extendable links, and say so in the body.
> T3 NaN or non-finite pu (static or any series value) → CAP_UNREADABLE, never 0 and never off_grid. off_grid only when every active link's pu is 0 in every snapshot of the period. A test for each.
> T4 Byte-identity: a network with static pu 1 and no series gives the same payload, evidence bytes and hashes as master. by_period and grid_connection_by_period appear only on multi-period networks (GK A (38) L1: a key only where it changes the output). Pin one eh_report payload and one evidence cell against a literal or master's function.
> T5 The excluded energization schedules are disclosed in the body, with a follow-up filed. Where a schedule exists, the displayed limit says it is the rating before energization, or the follow-up composes them.
> T6 Off-grid wording: readiness and report use CAP_OFF_GRID. A weak-grid request refuses with that sentence plus "choose another site type". The frontend mirrors (notCounted, costBasis te 18) are tested against the same literal.
> T7 Literal tests watched red first, mutants on import_capacity and eh_report._connection with survivors argued, an mp-code-review against issue 51, and before/after in the body. Send me the PR number and head.
