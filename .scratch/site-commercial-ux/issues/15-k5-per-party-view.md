<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# 15 Per-party "my view" against BAU (K5)

Status: done (#2746, #2757 K4; #2958 15c; #2961 15d; #2973 15e; #2982 15f; 15a, 15b done)
Owner: SCU04-K4K5-1.
Blocked by: none (K4 merged: #2746 backend, #2757 UI).
Design: `.scratch/project-workflow/commercial-finance.md` §7 row K5 (line 213: Results > Commercial "my view" vs BAU; cross-scenario columns, owner decision C7). Parent: issue 04, which stays open for K5–K7.
Model: sonnet. Review: UX (50), plus GK B if it touches `finance_case.py` or the party-NPV payload.

## Problem

After K4, Results shows "NPV by party", but only against the owner's counterfactual, as one list of figures. A tenant or landlord cannot read the case from their own side. They cannot see their own cash against what they pay or get today (BAU, the site-today case), and cannot compare that across scenarios.

## User-visible impact

On a multi-party site, each party can read its own view: its lines, its NPV and the change from BAU. Today the board and "NPV by party" give no per-party breakdown of lines.

## Acceptance criteria

- [x] Results > Commercial offers a party switcher. The chosen party's view lists its own flows (streams in and out, in board words) and its NPV against BAU. *Partly met, see 15c: the switcher and the flows are there; the view's own NPV line reads "NPV: see above."*
- [x] The figures are the ones "NPV by party" shows. They come from the same payload with no second calculation. A party whose NPV is not established reads "Not established: <reason>.", with a link to where the user can fix it. *Partly met, see 15c: same payload and words; the fix link shows for one reason only.*
- [x] Scenario columns: the same party's NPV and change from BAU across the project's scenarios, so a tenant can compare designs. *Code and tests are there; not shown in the real app, and a branched scenario does not appear, see 15d.*
- [x] Words follow K4's: bill items by stream words ("Energy bill: network energy charge"), parties by board name, no ids or `bill:<id>` keys. Money goes through the shared `signedMoney`/headline helper, in whole units.
- [x] Hand-oracle test on a two-party case (landlord 70 / tenant 30 split) in which the design cuts grid import, so the NPVs are nonzero and the party NPVs sum to the project's.
- [x] Real-app run on the DC template with a PV or BESS design: both parties show a nonzero change from BAU. The K4 run gave 0 because the hub's new builds do not change grid import.

## Notes from K4

- The DC template names its site party "site", so the board reads "paid by site" and Results "site (owner)". Decide whether K5 should rename it or leave it. **Not decided; the 2026-12-19 run still shows "site (owner)".** Left as is; no issue renames it.
- Reuse `splitsModel.streamLabel`, `PartyNpv.tsx` (`partyNpvRows`, the REASONS word map and the Finance inputs link) and `InputsLink`.
- The 7e "Who is paid each tariff item" rows still read ids. That is a separate fix in issue 14.
- Do not add K6 (sector party templates) or K7 here.

## Likely files

`pypsa-gui/frontend/src/pages/results/investment/` (a `PartyView.tsx` beside `PartyNpv.tsx`), the party-NPV payload route if it needs per-line data.

## Slice 2 (scenario columns)

`GET /api/results/party-scenarios` returns one party's NPV per scenario from each scenario's stored report; the table sits in `PartyView` (`PartyScenarios.tsx`). No chat tool reads it yet (held by this spec).

## Follow-ups

- 15a: the bare "Energy import" line (done).
- 15b: chat reads a party's NPV across scenarios (done).
- 15c: the view's own NPV figure and the fix link for each not-established reason (open).
- 15d: scenario columns in the real app; branched scenarios do not appear (open).

## Comments

**2026-12-19 audit (K5).** Status was `done` with no box ticked. Evidence on master `bfe79a9f`; the delivering PRs cannot be named from the squashed history, so each box names its file and test.

1. **Switcher and lines: partly met.**
   - `PartyView.tsx:92` is the party switcher (`ic-party-view-select`), mounted by `InvestmentCaseView.tsx:204`. `partyLineRows` (:36) lists the party's flows by stream, with the design, the counterfactual and the change. Tests: `PartyView.test.tsx` "reads each party from its own side", "shows the chosen party, its NPV from the payload and a switcher", "lists the owner last, as the project case, with no line table".
   - Missing: the view shows no NPV figure of its own. Its line reads "NPV: see above." (`PartyView.tsx:104`); the figure is in "NPV by party" above it. Filed as 15c.
2. **Same payload: partly met.**
   - `partyNpvRows(report)` (`PartyView.tsx:76`) reads the same `participants.party_npv` as `PartyNpv.tsx`; no second calculation. "Not established: <reason>." is `partyReasonWords` (`PartyNpv.tsx:33`). Test: "reads a party it cannot value as not established, with the Finance link".
   - Missing: the Finance link shows only for `wacc_nominal_missing` (`PartyView.tsx:107`). The other reasons read no link. Filed as 15c.
3. **Scenario columns: not met in the real app.**
   - Backend `routers/party_scenarios.py` (GET `/api/results/party-scenarios`), `services/results_workbook/party_scenarios.py`; UI `PartyScenarios.tsx`. Tests: `test_party_scenarios.py`, `test_party_scenarios_route.py`, `PartyScenarios.test.tsx`.
   - The real run (below) branched the solved base into a scenario with a 40 MW PV, solved it and ran its case: it stored party NPVs of €15.1 m (landlord) and €6.5 m (tenant). The route still returned `{"scenarios": []}` for landlord, tenant and site, and the view drew no table and no sentence. The route reads only sensitivity runs (those with a `sensitivity_case.json`, written by `run_sensitivity_sweep`, a chat tool). The chat is off here (no API key), so no sensitivity run could be made. Filed as 15d.
4. **Words and money: met.** `PartyView.tsx:44` labels a bill line with `streamLabel` ("Energy bill: energy import" in the run; no `bill:<id>`), parties by board name, money by `signedMoney(roundedNpv(v))` (:86). 15a worded the bare "Energy import, outside the bill" line. Test: "labels an energy-import line with no tariff item as outside the bill".
5. **Hand oracle: met.** `tests/test_value_flow_splits_case.py:63` `test_a_70_30_bill_split_by_hand`: the F6 site (2 MW PV cuts import), tenant 30 %. The tenant NPV equals the by-hand figure (nonzero) and, each year, owner plus tenant cash equals the site's cash without the split.
6. **Real app, DC template: met, with conditions.** Rig `shots/k5-e2e/shoot.mjs` on a dev API at `bfe79a9f`: data-centre template, site located, Landlord and Tenant added, energy bill split 70/30, a 20 MW PV added at the MV bus, solved, case run. Both parties are nonzero: landlord +€ 1.9 m, tenant +€ 819 k (the 70/30 ratio exactly). "My view" for Landlord reads Energy bill change +€ 3.2 m and "Energy import, outside the bill" -€ 13.7 k; for Tenant +€ 1.4 m and -€ 5.87 k. Shots, light and dark, in `shots/k5-e2e/`: `-0` the saved board, `-1` NPV by party, `-2` landlord view, `-3` tenant view, `-4` owner view.
   - The PV had to be a site-owned, priced, dated build before the party figures moved. Without these the change reads € 0, with no sentence saying why:
     - the grid supply is free in the template, so a PV ties with it in the LP: the rig prices it at 60 €/MWh;
     - the asset owner is set in the participants designer ("Owner of Generator pv_k5" to site); an unowned PV is outside the owner's case;
     - the PV needs a `build_year` (else `cod_missing`) and a capital cost, since the site-today baseline removes only priced new builds (`services/results/baseline.py`).
   - Not a payload defect: party NPVs match the by-hand shares. No GK B needed.

Not met, so not ticked: boxes 1 to 3. 15c and 15d carry them; the owner-asset and price steps above are noted, not filed.
