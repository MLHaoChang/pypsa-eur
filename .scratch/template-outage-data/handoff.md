<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off: sourced failure data in the templates (OUTAGE-DATA-1 to -3)

Branch `claude/sourced-outage-data`, from master 05ac647b. **No product code has changed yet.** The plan is approved with conditions, so the next step is to build. No PR is open.

## Gatekeeper's update, 22 December 12:11Z: build

This replaces O3 and O4 below and settles the first three points under "Found, not yet settled".

- **O3:** the feeder's breaker is **not** counted. The ledger row says "breaker not counted; each would add about 0.30 h/yr" (library row `mv_switchgear`).
- **O4:** the ledger row gives the hours per km (1.93 h/yr, plus 0.02 for the terminations) and the length at which the 3 h goal is missed, about 1.5 km.
- `grid_import` and `grid_export` marked "assumed, no source": agreed in every template that has them, so those ledgers may change. Test that no result moves.
- New text of `step_up_transformer`: agreed, values unchanged.
- Feeder length: no length field in this PR. The user edits the outage rate and repair time; the row gives the calculation so another length can be worked out by hand. A real length input is a separate PR. The coordinator has this as an owner question; check for an answer.
- New ledger rows on both paths of `template_meta()`, both tested. The missing `grid_supply` rows are a separate small issue, first shown by a run.

## Decided by the owner (relayed by the coordinator, 22 December)

1. `site_transformer` (data centre, single and staged): above 10 MVA, repaired, no spare. 1/65 failures a year, 1178.5 h, 18.09 h/yr.
2. `hospital_feeder` (microgrid, single and staged): 1 km buried cable plus two terminations. 1/49.4 a year per km at 95.5 h, and 1/3300 a year per termination at 25.0 h. Together 0.020849 a year, 93.45 h, 1.95 h/yr. The 1 km is shown as assumed and editable.
3. `grid_import` (0.002, 12 h): published data in its own PR right after this one. Until then it is marked "assumed, no source" in all seven templates that have it and in the site form.
4. The library's `step_up_transformer`: 336 h is an assumption that reads like a published value; label it so. Values unchanged.

## Source

M.H.J. Bollen, TU Eindhoven report 93-E-276 (1993), https://pure.tue.nl/ws/files/4315803/9312415.pdf. I opened it; the gatekeeper opened it too and confirmed the figures.

- Table 3 p. 7 (1979 IEEE survey), above 10 MVA: 65 years (range 35 to 400), repair 1178.5 h, replace with a spare 192 h. The times are estimates for work around the clock.
- Table 42 p. 94 (Gold Book 1991): cable. Table 46 p. 99 (1972 survey): termination, in duct or conduit below ground.
- Cross-check, Table 2 p. 7 (1972 survey), transformers above 15 kV: 77 years, 1076 h of actual downtime.

IEEE Std 493 and the survey papers were **not** opened. Write "as reported in Bollen 1993".

## Plan, approved by GK A2 (9), session_01G7qCukdbN2Nh6x9EkoRnRp

1. `services/adequacy/bop.py`: new `BOP_LIBRARY` rows for a transformer above 10 MVA, an MV cable per km and an MV cable termination.
2. The transformer row holds both times, repair and replace with a spare. `bop_component` gets an argument for a spare on site; default no spare. A row without a replacement time refuses a spare by name. One test each.
3. A small function for parts in series: rate = sum of rates, repair = sum(rate x repair) / sum of rates. Then the existing `unavailability()`.
4. The templates call these functions; no copied numbers.
5. Ledger rows for rate and repair time, built like `grid_supply_outage_ledger()`.
6. Tests first, seen to fail.

Conditions, shortened from the gatekeeper's message:

- **O1** Staged data centre: test that the drawn feeder part agrees with 8760 x u when nothing stands behind the feeder. Publish before and after with the most draws the study allows, with ranges. The trial figure 34.8 is not for publishing.
- **O2** Stores start every modelled week full, even during an outage (`mc._simulate_blocks`). Measure the effect on the staged data centre and name it in the ledger row. No engine change; write an issue that also covers the guard at `eh_study.py:628`, which compares with the weighted year.
- **O3** Feeder breaker (`mv_switchgear`, 0.30 h/yr each): count it, unless `with_balance_of_plant` already has the same breaker. In that case don't count it twice, and name it in the ledger as missing from the certificate, with its 0.30.
- **O4** The feeder's ledger row says at which length the goal is missed: about 1.5 km without a breaker, 1.4 with one, 1.2 with two. Put this into the owner's question about the length too.
- **O5** The transformer row shows the survey range, about 33.5 to 2.9 h/yr, and says that 1178.5 h is an estimate.
- **O6** Release note: existing projects keep the old values, and where to change them.
- **O7** Before and after for certificate, failure ranking, block diagram and cost search on the four templates. The other five templates stay byte-equal.
- **O8** New pins as strict as the old. Control test with 0.01 and 8 h stays a fail. Check text that quotes 43.8 or 87.6.
- **O9** The issue file also lists `eh_site.py`: feeders at 0.005, and the note "43.8 x beta". The feeders are in it; the note is not yet.

Also approved: correct the docstring at `eh_templates.py:19` ("every MTTR here (≤ 72 h)").

## Found, not yet settled

- **O3, from reading the code:** `with_balance_of_plant` puts one `mv_switchgear` block for the source bus in series with the whole site. It has no breaker of the feeder's own. Whether that is "the same breaker" is the gatekeeper's call; ask before choosing.
- **O7 against owner decision 3:** marking `grid_import` changes the ledger, and so the shipped `eh_template.json`, of the other templates that have it. Their networks can stay equal, their metadata cannot. The gatekeeper answered before it could have weighed this. Ask.
- **Feeder length as an input:** nothing reads a Link's `length` (`asset_schema/not_offered.py:74`). I proposed a ledger row with the rate per km, with the user editing the outage rate and repair time. The gatekeeper has not answered this, and the coordinator does not know yet that the length itself would not be an input. The owner asked for "editable".
- **Editing link in the assumptions table:** `outage_rate_value` is in `_UNVERIFIED_FIELDS` (`study_chain/data_gaps.py`), so its row offers no link to the field.
- **Entered planning years:** `template_meta()` seems not to add the two `grid_supply` rows back for the data centres on that path. From reading only, not run. Add the new rows on both paths and test both.
- **Integrated design P0** needs the new transformer row's final name.

## Trial runs (master 05ac647b, recommended pack, goal 3 h/yr)

2,000 draws single, 1,000 staged. For orientation only; see O1.

| Template | Before | After |
|---|---|---|
| Data centre | 62.7, fail | 37.1, fail |
| Data centre, staged | 61.5, fail | 34.8, fail |
| Microgrid, single and staged | 87.6, fail | 1.95, pass |

Feeder at 0.5 km: 0.98, pass. At 2 km: 3.88, fail. Library transformer row with 168 h, 336 h and 672 h: 1.0, 2.1 and 4.2 h/yr for the transformer alone; the planning lead asked for half and double in the PR.

Scripts, run from the repo root with `/root/.venv-pypsa-gui/bin/python`: `trial_lole.py`, `trial_sensitivity.py`.

The planning lead also asked for the shortfall of all load and of critical load apart. Not measured yet.

## Files that carry the values

- `project_templates/eh_templates.py:733` and `:1772`; the staged templates inherit them.
- `project_templates/*/eh_template.json`: written by `write_sidecars`, called from `_build.py`. `network.nc` is ignored by git.
- `frontend/src/test/fixtures/templateParity.generated.json`: written by `backend/smoke/template_parity_fixture.py`.
- `tests/test_energy_hub_critical_feeder.py:637-685`: the pins on the shipped templates. Most other 43.8 and 87.6 in the tests belong to made-up networks.
- `services/adequacy/critical_feeders.py:8-10`: docstring with 0.01 and 87.6 for the microgrid template.

## Next PR: the grid connection

One lead: IEEE survey of utility supplies to industrial plants, single circuit, 1.956 failures a year at 1.32 h (Gold Book 1997), 1.78 a year in the 2007 edition. Seen only in search results, not opened. Such a figure may include failures of the upstream grid, which the data centres already carry in `grid_supply`; avoid counting them twice. `grid_export` in the hybrid plant has the same unsourced figure.
