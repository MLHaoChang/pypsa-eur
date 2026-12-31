# Builder, task 92 (sites in the United States), PR 1: money

Session: session_01G7qCunAkt2LNqFUiSoSBt6. Written 31 Dec 2026, 10:30 CET.

## Tasks and PRs
- Task 92 PR 1: PR #3620, branch `claude/us-sites-money`, head 2b3aaa68c9fb808c9617c319224e9c387b619ee2. Order: `.scratch/integrated-tool-2026-12-31/issues/92-sites-in-the-united-states.md`.
- Decided by the coordinator, not started: UI PR "1b" (input fields for the minimum bill and the heating value, with UX), after #3620; PR 2 as 2a (region naming, after 77) and 2b (equipment at 13.8 / 34.5 / 138 / 230 kV); PR 3 (US start, after 45); a small fix so a fuel cell is told apart from a turbine.

## Done (all in #3620)
- US tax pack: `fuel_cell_itc` (30 %, construction after 31 Dec 2025), `clean_hydrogen_credit` (construction before 1 Jan 2028); the builder pays the fuel cell credit, the hydrogen credit gives 0 with its reason.
- Minimum bill: `TariffItem.minimum_demand = {share, contracted_kw}` in the model, the bill (`tariff_engine.py`), the optimisation (`lp_bindings.py`) and the hub split (`hub_allocation.py`).
- `services/fuel_basis.py`: gas price per MWh or million BTU on either heating value. Nothing calls it yet.
- PR text with sources: `.scratch/claude-us-sites-money/pr-body.md` on the branch.

## Unpublished
- Nothing.

## Next step, and what I wait for
1. CI on 2b3aaa68 (green on 88292fed; since then: one line in `live_parse_sandbox.py`, tests, the wording of two fuel cell reasons and their words on the business case page).
2. Verdicts on 2b3aaa68, all asked: finance (OKs on 88292fed and c7e6665c, stale), second pass (session_01G7qCuo2Nt1LAKgWndJ6jns; NOT OK @88292fed, both asks done), UX (session_01G7qCujqkKtcD8jjoJiBoJm; NOT OK @c7e6665c, its ask done), GK A2 (first review).
3. `scripts/coord/premerge.sh 3620`, then `ready for batch <sha>` to the merge lead. Check whether premerge asks for Security (`live_parse_sandbox.py`) or UX (`frontend/src/utils/decisionVocabulary.ts`, one sentence in the mirror table).
4. Then the UI PR "1b". Finance asks for it: the minimum bill also binds the "today" side of a case; an investment credit on an electrolyser should read "not valued", not "technology".

## Verdicts not on GitHub
- GK A2, plan of the minimum bill: GO with nine changes (one all-hours window only; refuse revenue and export items; tiers after the floor; unknown peak stays unknown; note when more is used or planned than contracted; one contract for all stages; floor named in LP row and record; hub split by the month's own peak with its own flag; test that no battery is built for the demand charge). All are in c7e6665c. No review verdict yet.
- GK finance: plan GO; FINANCE OK @88292fed is on the PR.
- Mutant runs (on 0ebb8051): results and the survivors left are in the PR text.
- Coordinator: first commit e62df78e9 keeps its co-author line; later commits carry only the session line.

## Sources opened on 31 Dec 2026
- Pub. L. 119-21 §70511, §70513(f), (g)(4): govinfo.gov/content/pkg/PLAW-119publ21/html/PLAW-119publ21.htm
- 26 U.S.C. 45V and 48(c)(1): law.cornell.edu/uscode/text/26/45V and /48 (uscode.house.gov answered 404)
- Virginia SCC Final Order, Case PUR-2025-00058, 25 Nov 2025, "Minimum Demand Charges": 85 % distribution, 85 % transmission, 60 % generation; read in a copy at npr.brightspotcdn.com (20251125-virginiascc-dominionenergyruling.pdf)
- Not confirmed: Dominion's Schedule GS-5 sheet (not on its rates page); whether the §48(c)(1)(B) cap limits the new fuel cell credit; a foreign-entity rule for the hydrogen credit.

## Local test results
- `cd pypsa-gui/backend && python3 -m pytest tests/test_minimum_demand.py tests/test_fuel_basis.py tests/test_finance_incentives_us_fuel_cell_hydrogen.py tests/test_finance_incentives.py tests/test_finance_packs.py tests/test_commercial_hash_versions.py -m "live_solve or not live_solve"`: 130 passed (at 0ebb8051).
- At 88292fed: tests/test_decision_vocabulary_parity.py, test_minimum_demand.py, test_dc_architecture.py, test_eh_ipp.py, test_eh_ammonia_staged.py, test_tariff_currency_gate.py, test_e1d_planning_single_year_ipp.py pass.
- `scripts/coord/prepush.sh` at edb10162: all steps passed except the repr guard (fixed in 0ebb8051); the random-order step was cut at 600 s without a failure.

## Findings for whoever continues
- A case has energy only for generators, so the hydrogen credit can't be paid per kg yet; it needs hydrogen output and an emissions class as inputs.
- The app's templates model a fuel cell as a generator with carrier `gas` or `H2` (`project_templates/eh_templates.py`); the pack knows a fuel cell only by the carriers `fuel cell`, `fuel_cell`, `H2 Fuel Cell`.
- The US pack's hash changed (pin in `tests/fixtures/investment_case/pack_hashes.json`): stored US cases read as built with an older pack until run again.

## Files only I should change at the moment
`pypsa-gui/backend/services/finance/packs/us_federal.py`, `services/finance/incentives.py`, `services/fuel_basis.py`, and the minimum-bill parts of `models/commercial.py`, `services/commercial/tariff_engine.py`, `lp_bindings.py`, `hub_allocation.py`.
