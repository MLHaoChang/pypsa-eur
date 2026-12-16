<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Per-party "my view" against BAU (K5)

Status: ready-for-agent
Owner: SCU04-K4K5-1.
Blocked by: none (K4 merged: #2746 backend, #2757 UI).
Design: `.scratch/project-workflow/commercial-finance.md` §7 row K5 (line 213: Results > Commercial "my view" vs BAU; cross-scenario columns, owner decision C7). Parent: issue 04, which stays open for K5–K7.
Model: sonnet. Review: UX (50), plus GK B if it touches `finance_case.py` or the party-NPV payload.

## Problem

After K4, Results shows "NPV by party", but only against the owner's counterfactual, as one list of figures. A tenant or landlord cannot read the case from their own side. They cannot see their own cash against what they pay or get today (BAU, the site-today case), and cannot compare that across scenarios.

## User-visible impact

On a multi-party site, each party can read its own view: its lines, its NPV and the change from BAU. Today the board and "NPV by party" give no per-party breakdown of lines.

## Acceptance criteria

- [ ] Results > Commercial offers a party switcher. The chosen party's view lists its own flows (streams in and out, in board words) and its NPV against BAU.
- [ ] The figures are the ones "NPV by party" shows. They come from the same payload with no second calculation. A party whose NPV is not established reads "Not established: <reason>.", with a link to where the user can fix it.
- [ ] Scenario columns: the same party's NPV and change from BAU across the project's scenarios, so a tenant can compare designs.
- [ ] Words follow K4's: bill items by stream words ("Energy bill: network energy charge"), parties by board name, no ids or `bill:<id>` keys. Money goes through the shared `signedMoney`/headline helper, in whole units.
- [ ] Hand-oracle test on a two-party case (landlord 70 / tenant 30 split) in which the design cuts grid import, so the NPVs are nonzero and the party NPVs sum to the project's.
- [ ] Real-app run on the DC template with a PV or BESS design: both parties show a nonzero change from BAU. The K4 run gave 0 because the hub's new builds do not change grid import.

## Notes from K4

- The DC template names its site party "site", so the board reads "paid by site" and Results "site (owner)". Decide whether K5 should rename it or leave it.
- Reuse `splitsModel.streamLabel`, `PartyNpv.tsx` (`partyNpvRows`, the REASONS word map and the Finance inputs link) and `InputsLink`.
- The 7e "Who is paid each tariff item" rows still read ids. That is a separate fix in issue 14.
- Do not add K6 (sector party templates) or K7 here.

## Likely files

`pypsa-gui/frontend/src/pages/results/investment/` (a `PartyView.tsx` beside `PartyNpv.tsx`), the party-NPV payload route if it needs per-line data.

## Slice 2 (scenario columns)

`GET /api/results/party-scenarios` returns one party's NPV per scenario from each scenario's stored report; the table sits in `PartyView` (`PartyScenarios.tsx`). No chat tool reads it yet (held by this spec).
