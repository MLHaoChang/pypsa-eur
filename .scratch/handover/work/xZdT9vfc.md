# Library builder — session_01G7qCummeaVkKLjxZdT9vfc

State of 31 December 2026, 14:10 UTC. Tasks 76 (in work) and 77 (not started).

## Tasks and PRs
| PR | Branch | Head | State |
|---|---|---|---|
| #3604 grid-code citations (G3, G4) | `claude/library-grid-code-citations` | `15189871fbbb0717409b9e959629edcb70ca04f2` | joined once with #3256's head c40c06d6 at the merge lead's ask (batch 91); GK GridSpine OK on this head; second pass (now SP19) asked to renew for the join; CI queued; then `premerge.sh`, "ready for batch" |
| #3605 money labels (T4, M7) | `claude/library-money-labels` | `1010b0a4968e9e8116b48399751dc0bd3fb0d390` | CI green; GK A2, UX and Finance OK on this head; waits for the second pass only (SP19 asked) |
| #3627 region of a library value (step 2, part 2-0a) | `claude/library-region-field` | `78ff4728cac8d7efacab33063d098ca515cee149` | CI green; GK A2 OK on this head; Finance OK on be4ec76c (words only since), renewal asked; second pass (SP19) asked |
| #3649 price outlook data and joining rule (step 3, part a) | `claude/library-price-outlook-data` | `9426dc967d1d1c7774d9746e3fc4a315d53b8540` | no reader, no result changes; review asked: GK A2, Finance; then second pass |
| #3663 the project's library region: setting, routes, copies (step 2, part 2-0b, backend half) | `claude/library-site-region`, base `claude/library-region-field` | `44c028b31dd72349e1b047cf477b45b0533053f8` | nothing reads it yet; review asked: GK app (its ten conditions), GK A2; then second pass. The page half (select, create forms, words, count) is not started |

## Done
- Step 1 of task 76 (labels, citations, money years) is in #3604 and #3605.
- Step 2, region rule: `services/library/defaults_pack/region.py` + `regions.json` (#3627). No value moves.
- Joined price path for gas, power and CO2: sent to the coordinator, approved to build on (keep the step at 2030 and name it). Since then LIBRARY-OUTLOOK-4 (power after 2030 = middle of the Danish and the TYNDP path) and LIBRARY-DANISH-1 (the three Danish series may be public, in one file of their own, with agency, publication and "phone approval to the project owner, 31 December 2026").
- Revised plan for step 2: GO from GK A2 (2-0, 2a, 2a-2, 2b, 2c); Finance agreed, three questions open (battery split 100 EUR/kW + 160 EUR/kWh; ageing rule in `finance/degradation.py` under the 2.9 % upkeep; money year of the gas-engine figures); planning lead has not answered the revised plan.

## Unpublished
Nothing in the repository's files: the three branches above hold all code. Working notes and downloaded sources are in the session's scratchpad only (not needed to continue; every source is named below).

## Next steps, in order, and what they wait for
1. #3604, #3605, #3627: OKs and CI, SP20, then `scripts/coord/premerge.sh <pr>` and "ready for batch <sha>" to the merge lead.
2. PR 2-0b: the project's region as a setting of its own (pattern: `services/grid_code_setting.py`), API, selector, the words on the pages; test that a project switched from Europe to the US mixes nothing silently. App and UX review.
3. One new defaults pack version on top of #3224's 2026-12-26, in stacked PRs landing together: battery (LIBRARY-BATTERY-1, -2; inverter life 20 years, table both ways), three values (LIBRARY-THREE-VALUES-1), gas engine (LIBRARY-GAS-ENGINE-1). Waits for #3224 and Finance's three answers. The electrolyser's 2,100 EUR/kW for builds to 2028 waits for the price path (the pack has no build year).
4. Before anything goes live: the table old value, new value, source, effect on all ten templates, one row per value, to the coordinator. Both sides measured with `tests/template_figures.py` of PR #3618 (`eh_ipp_hybrid` fails with the script on master).
5. Price outlook mechanism (path by year with source per year, low and high case); Danish series in one file; TYNDP rows with attribution "TYNDP 2026 Scenarios" (CC BY 4.0); ECB figures cited (title, date, page).
6. Later: equipment to 200 MVA, substation works, losses (plan to GridSpine); failures and hospital values (after #3473; the breaker and cable rates of LIBRARY-FAILURES-1 never in a public file); battery outage and class defaults (after #3295, #3473); `rrpwr`; truck depot and port entries; task 77.

## Findings not on GitHub yet
- technology-data v0.14.0, `inputs/prc_hicp_aind__custom_20097956_spreadsheet.xlsx`, row "European Economic Area": 2021 to 2025 = 2.9, 9.2, 6.4, 2.6, 2.5 %, so 2020 to 2025 money is a factor 1.2573, not the 1.2562 the plan uses (0.09 %). To settle in the three-values PR: derive the factor the pack rows really carry and name the difference to Finance and GK A2.
- ECB staff projections December 2026 (cut-off 27 November 2026), opened: gas (TTF) 67.8 / 39.4 / 28.9 and wholesale power 135.3 / 87.3 / 76.6 EUR/MWh, ETS1 86.6 / 89.6 / 92.9 EUR/t for 2027 / 2028 / 2029, nominal; inflation 3.1, 3.1, 2.3, 2.0 % for 2026 to 2029. The page does not state the gas heating value; x 1.11 to the lower heating value is my assumption. ECB site terms: free use, accurate, ECB cited.
- TYNDP power price, opened: `NT+_KPI_Dashboard.xlsx`, sheet DE, Electricity "Load-Weighted Average", column "Weighted WS": 62.48 / 58.99 / 121.67 / 78.15 EUR/MWh for 2030 / 2035 / 2040 / 2050 (money year not on the sheet; 2024 taken from the fuel workbook, assumed). Middle with the Danish path in 2025 money: 72.2 (2030), 65.2 (2035), 2040 = 95.9 with the TYNDP point or 67.2 without it, 71.1 (2050). Sent to the coordinator with the recommendation "default without the 2040 point, the point in the high case"; the owner decides.
- Plans sent, no code before GO: PR 2-0b, the project's "Site region" (GK A2 pending; UX reviewer OK with changes: select under the site's coordinates in "Project & site", words read from each value's stamp, a currency sentence, a warning that names the values and can end); price outlook in four PRs (data files per publisher and the joining rule; CO2 with one source for solve and case; gas; power), with Finance (two questions) and GK A2.
- Open with the coordinator: the order of LIBRARY-FALLBACK-1 (own, worldwide, European); the pack knows only "own, else European" today.
- The coordinator's `matrix.tsv` has prose cells (several values per cell): regional values need a structured file made row by row, each value read again at its source; cells marked as held privately are to be listed to the coordinator, not filled.
- `open-changes.md` PRs (#3295, #3314, #3328, #3331, #3385, #3404, #3473, #3497) touch none of `defaults_pack/`, `adequacy/redundancy.py`, `adequacy/dc_backup.py`, `asset_schema/provenance.py` (checked by file list on 31 December); #3224 touches the pack README and `pack_hashes.json`.

## Measurements and local results
- #3627: `price_from_pack` for every technology of the European and the three newest regional packs on four component kinds, before and after (180 cases, 79 priced): equal apart from the new `site_region` and `region` on 84 regional stamps; none on the European pack.
- #3604: `python -m pytest tests/gridspine -n 3`: 11,656 passed, 2 failed in `test_packaging.py` only because the run was in a second checkout.
- #3605: the two extraction scripts in `.scratch/gridspine-library-eu/` reproduce the two pinned reference files byte for byte.
- `scripts/coord/prepush.sh` PASS on each head, with the mapped backend and random-order steps cut at 600 s on some runs.

## Files only I should change at the moment
`pypsa-gui/backend/services/library/defaults_pack/region.py`, `regions.json`, the pack README's section "The region of a value"; `services/library/reference_data/eu-dea-2026-08*.json` and `europe_reference.py` until #3605 lands.

- 12:20: the second-pass session `session_01G7qCukVYvwPT5cwPsYX8X8` refuses messages as inactive; the coordinator is told. All four pull requests wait for it.
- Answers in: fallback order own, worldwide, other region converted and marked (worldwide layer with the first worldwide rows); the ten-template table shows both power defaults (with and without the TYNDP 2040 point); GK A2 GO for the outlook's CO2 and gas readers with eight points (stage mean in the solve, no growth on top of a path, held outside the path, typed price wins, path in the fingerprint, one place for all gas users, power as its own plan, assumed label) and for the "Site region" rule with four; storage and routes of "Site region" are with GK app.
- 14:10: the second pass is now SP19, `session_01G7qCuizSwCypztvkY7Pa1W` (SP20 ended). Finance gave GO for the step-2 values (battery 100 EUR/kW + 160 EUR/kWh, "price extrapolated" outside 2 to 4 h; with the pack's 2.9 % upkeep the battery is bought again at 20 years or 6,000 full cycles and not before, capacity loss stays on; gas engine figures are 2024 money) and for the outlook readers (plain mean over a period's years in the solve, each year's price in the case, no fuel growth on top of a path, last value held and named, path in the staleness key; the flat case's 2020 label stays).
