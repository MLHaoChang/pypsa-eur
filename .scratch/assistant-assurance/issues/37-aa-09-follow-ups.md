<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# AA 09 follow-ups: route parity, multi-period stores, ledger domain review

Status: done
Type: task
Review: GK B
Source: AA 09 hand-offs (#2110 and earlier) (filed 2026-11-28 from the coordinator's follow-up lists)

## What is left

- Route parity for the store energy and loss figures.
- Multi-period Stores are refused; decide whether to support them.
- Issue 29 (the metric ledger): the ledger's domain review.
- Issue 09's closing comment lists open topics; copy each to its own issue if it is still open.

## Comments

Triage 2026-12-01: umbrella list; issue 29 is already done; split the remaining bullets into their own issues first.

**2026-12-08** Owner decision AA37-MULTIPERIOD-1: support multi-period Stores in the assistant's store figures. Other leftovers stay as listed.

**2026-12-11** Split done: issue 09's closing-comment topics are filed as 57 (arbitrary-language scope), 58 (broader storage economics) and 59 (calibration and release gates). Issue 29 is done; its ledger domain review stays listed here.

**2026-12-11** Done: multi-period Stores answered by `store-dispatch/1` (optional `period` on the request scope, listed in `V1_SCOPE_ADDITIONS`; GK B plan GO C1–C7); route parity for the store energy and loss figures verified in the ledger (energies with equal weight columns; the loss on a whole cyclic horizon, where the route's net absorbed energy is the loss). The route's weighting basis differs from the answer's (generators column and period years vs stores column) and stays recorded in two tests. Issue 29's ledger domain review stays pending: it needs GK B's domain review, not code.
