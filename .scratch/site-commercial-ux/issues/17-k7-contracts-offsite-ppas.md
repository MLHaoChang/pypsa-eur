<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 17 Contracts and offsite PPAs (K7)

Status: done
Owner: SCU04-K4K5-1.
Blocked by: none (K4 merged). Independent of K6.
Design: `.scratch/project-workflow/commercial-finance.md` §7 row K7 and §7b (C3: one contract list and one editor per type; C9: offsite PPA cards). Parent: issue 04.
Model: opus. Review: GK B (finance; contract settlement) and UX.
Size: L (contract editors for six types, pickers, offsite cards, settlement rules). Split before building: K7a the contract list and editors, K7b offsite PPA cards on the board.

## Split (SCU04 K7a / K7b)

- **K7a** (this issue's first PR, branch `claude/scu04-k7a-contracts`): the 7b contract list and the editors. Criteria 1, 3 and 5, and the K7a half of 6 (a real-app run of the list, a PPA that can and one that cannot change the dispatch, and a demand response). No settlement, model or LP change. The dispatch rule is one case table, `frontend/src/pages/results/investment/ppaDispatchCases.json`, run by `backend/tests/test_ppa_dispatch_cases.py` through `lp_bindings._ppa_dispatch_spec` and by `ppaDispatch.test.ts` through the form's `dispatchRefusal`.
- **K7b** (the next session): criteria 2 and 4, and the K7b half of 6. That covers offsite PPA cards (financial or virtual as a CfD against a reference, sleeved with its fee and party) on the party board, the Sankey exclusion test for a financial PPA, hand-oracle tests for CfD and sleeved cash flows, NPV sums unchanged with no offsite contract, and the real-app run with one financial and one sleeved PPA.

## Problem

Contracts are edited type by type and name assets, loads and parties by typed text. Offsite PPAs (financial, virtual, sleeved) have no card on the party board.

## User-visible impact

Section 7b shows one contract list with one editor per type (PPA, CfD, DR, lease, EaaS, retail), and each contract picks its assets, loads and parties from lists. A financial or virtual PPA and a sleeved PPA show on the party board.

## Acceptance criteria

- [x] (K7a) One contract list in 7b; one editor per type (PPA, CfD, DR, lease, EaaS, retail). Assets come from section 5, loads from 4, parties from 7e, all through pickers.
- [x] (K7b) A financial or virtual PPA is a CfD against a reference price with no physical flow; a sleeved PPA is a PPA of kind `sleeved` with its sleeving fee and party. Both show on the party board. A financial PPA never appears in the energy Sankey (test).
- [x] (K7a) A PPA that changes dispatch is marked so (today only fixed-price, pay-as-produced, on-site, site as buyer). Any other PPA says on the form that it settles after the solve.
- [x] (K7b) Gatekeeper review of settlement: hand-oracle tests for CfD and sleeved cash flows, and NPV sums unchanged for projects with no offsite contract.
- [x] (K7a) Words follow K4's (stream words, board names, no ids). Money through the shared helper.
- [x] (K7b) Real-app run with one financial and one sleeved PPA.

## Likely files

`pypsa-gui/frontend/src/pages/commercial/` (7b contract editors, board cards), `backend/models/commercial.py`, `services/commercial/` contract settlement, the Sankey builder (exclusion test).

## Not here

Sector templates (K6); market bundles (K8). Stay out of `services/adequacy/*` and the write gate (AA 49 PR 2).
