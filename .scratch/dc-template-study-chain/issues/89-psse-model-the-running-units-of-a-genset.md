<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 89 PSS/E system cases: model the running units of a genset

Status: needs-triage
Review: GK GridSpine
Blocked by: 47
Size: M
Source: GK GridSpine (12), C3 of the plan GO for issue 47 PR 3
Confidentiality: SAGC-1. Public grid codes and generic engineering only.

## What

A campus genset can stand for several units (`island.unit_mw`). The PSS/E pack writes it as one machine: its MBASE and
inertia are those of all built units, also in an hour when fewer of them run, and a `unit_trip` loses the whole
genset. The pack names each such genset with its running and built units (issue 47 PR 3), but the runs are not
corrected.

Decide how a dispatch point carries the running units only: MBASE and inertia scaled to them, or one machine per unit,
so that a trip loses one unit. The `.dyr` is shared by a pack's dispatch points, so a base that changes with the hour
needs its own record or its own pack.
