<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 64 — IC inputs the assumptions hash does not cover

Status: needs-triage
Review: GK A + GK B
Blocked by: none
Size: S
Type: task
Parent: 53 (GK A (47) G6)

## Problem

The stored investment case is checked against its current inputs through the
`assumptions_hash` (`routers/results.py::_ic_assumptions`), and since 53
against the network fingerprint it was built on. Two inputs reach the case
(`_ic_build_case`) without either:

- the template growth-placeholder flags (`_ic_growth_flags`, read from the
  project's template metadata): they add `growth_placeholder:*` flags to the
  case. They carry no figure and are not `solve_ppa_*` flags, so S-C's
  `ppa_price` is unaffected, but the stored report's flags can disagree with
  the current metadata without reading stale.
- `last_lost_load` (the solve's VOLL slack capture): it is a solve output, so
  a re-solve moves it together with the dispatch digest and
  `solve_freshness`. It is not hashed on its own.

## What to decide

Whether either should join `assumptions_digest` as its own part (each part is
named by `staleness`), or whether the existing coverage is enough, recorded
as the reason.
