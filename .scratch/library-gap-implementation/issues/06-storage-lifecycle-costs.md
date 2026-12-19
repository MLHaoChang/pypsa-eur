<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# LG-06: Admit bounded storage cost and lifecycle references

Status: done
Type: research-and-implementation
Priority: P1
Group: R2
Blocked by: 01, 02
Model tier: sonnet
Size: M
Gated: yes
Review: GK B
Baseline: reconciled against master `2352fe91` on 2026-12-18; first written at `aba252d2`. Ticket numbers in Blocked by name files in this folder (`01` = LG-01).

## Reconciliation with master (2026-12-18)

OPEN. The `battery.*` rows in pack 2026-12-13 (including `degradation_calendar`, `degradation_cycling`) are unchanged from 2026-10-25. Pack 2026-10-30 split supercapacitor and high-C battery into MW and MWh parts (AS-02); that is structure, not a sourced lifecycle reference.

Every native and test anchor below resolves on `2352fe91`.

## GK plan conditions that apply

From GK's plan OK on #713 (comment 6423480980):

- **C2 Money year.** Desk research can start now. Admitting or applying a monetary value needs LG-02 merged; it is (#747), so `02` is listed under Blocked by and is satisfied. A value with no money year says why in the ticket's delivery record.
- **C3 Pins.** Never repin a saved project, template or study except through LG-02's coordinated change (#747, done); any later repin is its own GK-reviewed ticket. Each new pack or regional version is a new immutable version; old versions keep their hashes byte for byte. LG-02-01 (a saved project pinned to an old pack keeps its values and hash) and LG-03-01 are mandatory regressions in every PR that touches a pack.
- **C4 Sources.** Every admitted value cites an exact edition/revision, its hash, and a row or cell. #491/#524 IDs enter only as aliases in the LG-01 register; those branches are never merged. A source with no rights record or no native consumer stays research-only (LG-01-03).
- **C5 Plan gate.** This ticket edits finance (`services/finance/replacements.py`, `lcos.py`) and defaults packs. Send the reviewer a plan with an exact file allowlist and get a GO before writing code. GK's plan OK on #713 covers only the backlog and its order.
- **C9 Overlap.** Before starting, check `docs/agents/outsourced.md` and open PRs for the files you will touch.

## Observed gap (as of aba252d2)

Storage planning needs chemistry/duration and power/energy boundaries; degradation/augmentation evidence is not a universal calibrated site law.

## Research assignment

Which DEA/PNNL resource cells directly support native battery cost, lifetime, efficiency and replacement fields for a defined chemistry/duration?

Candidate starting points, not import approval:

- https://ens.dk/technologydata
- https://www.pnnl.gov/projects/esgc-cost-performance/download-reports
- https://ora.ox.ac.uk/objects/uuid%3A03ba4b01-cfed-46d3-9b1a-7d4a7bdf6fac
- https://www.batteryarchive.org/

Apply [the source protocol](../research-protocol.md). Deliver a field/source map, exact resource/rights evidence, bounded permitted fixture or extraction recipe, independent numerical/time/identity oracle, and a GO/NEEDS INFO/NO GO record for a specified consumer. Do not mark a candidate verified from a landing page. Desk research can prepare before dependencies; implementation completion needs all listed dependencies and any ticket-specific gates.

## Native anchors and bounded scope

- `pypsa-gui/backend/services/library/europe_reference.py`
- `pypsa-gui/backend/services/library/reference_data`
- `pypsa-gui/backend/services/library/defaults_pack`
- `pypsa-gui/backend/services/finance/replacements.py`
- `pypsa-gui/backend/services/finance/lcos.py`

These are inspected anchors, not permission to rewrite whole directories. Before code, record an exact file allowlist including relevant tests, permitted new reference/fixture files and one release fragment. If a new route, item kind, engine, migration or out-of-scope path is needed, return a scope amendment for review. Check the outsourced register and open PR overlaps first.

## Implementation steps after admission and required plan gates

1. Select one chemistry/duration/reference configuration with explicit currency/money year, power/energy/EPC/connection scope, efficiency boundary, calendar/cycle exposure, replacement/augmentation and O&M assumptions. Respect PNNL current user-scoped terms.
2. Extend existing versioned reference data and native fields only where the source supports them. Do not split aggregate CapEx into MW/MWh components without evidence. New lifecycle laws remain reference-only until an existing or separately approved consumer is validated.
3. Check finance replacements against a hand cashflow and reserve/usable-energy boundary. Oxford ODbL and Battery Archive access restrictions are distinct; do not download or share restricted curves as if CC BY, and do not fit a site failure law from cells.

## Planned acceptance tests — write first

| ID | Trigger | Required observation |
|---|---|---|
| LG-06-01 | A 2 MW/8 MWh reference gives distinct power/energy costs. | Independent MW/kW and MWh/kWh calculation matches and EPC is counted once. |
| LG-06-02 | Only an aggregate installed cost is published. | No invented power/energy split or unjustified duration extrapolation. |
| LG-06-03 | A replacement occurs within a known planning horizon. | Hand-discounted replacement/salvage oracle agrees and avoids duplicate augmentation. |
| LG-06-04 | A cycle-life value has stated DoD/temperature/C-rate conditions. | Incompatible site use is flagged/reference-only, not a universal failure or degradation default. |
| LG-06-05 | Preview and explicit use under the admitted scope. | Original edition/pins and year persist; no old-project reprice or common promotion of user-scoped data. |

Regression anchors (locate renamed/equivalent tests during the current-master audit; do not invent execution):

- `test_storage_cost_assurance.py`
- `test_finance_replacements.py`
- `test_finance_basis_and_lcos.py`
- `test_library_europe_reference.py`
- `test_oj06_ambiguous_storage_cost_journey.py`

## Stop conditions and handoff

Finance plan review precedes engine edits. Detailed ageing calibration, BLAST-Lite integration and cell data ingestion are separate approved scopes, not implied by this ticket.

Follow [spec.md](../spec.md) and [HANDOFF.md](../HANDOFF.md). Keep source, numerical values, semantics, applicability and approval evidence distinct. Record unresolved fields and safe fallbacks; software test success does not establish independent domain calibration. All five acceptance IDs remain planned until executed evidence is attached.

## Comments

### GK B (107) plan GO and amendment A (2026-12-19)

Conditions recorded verbatim in summary. Plan: C1 production reader through `reference_catalogue.reference_detail` (battery branch before the europe load; `reference`/`pack`/`comparison` Optional, None for batteries); C2 own file+sha pin, wrong or missing file refuses only the battery loader and `battery_unavailable` says so; C3 literal sheet oracles, row24 identity for every year, hand literals at the unit ratio and another; C4 EUR 2020 real + 0.84 HICP note on the result; C5 source years only, typed `year_not_in_source`; C6 each flag has present/absent killing cases, both flags reported together; C7 `replacement_already_in_fom` typed refusal; C8 attribution and `.license`; C9 JSON written only by the extractor, sha pinned in a test; C10 check_bundle, packaging test, regressions; replacements.py and lcos.py unchanged; C11 mutants listed in the PR. Amendment A: A1 reachable path chosen = the chat tool `get_library_reference` documents `li-ion-utility` (list_references unchanged, so no frontend list consumer sees a battery); A2 readers listed in the PR; A3 byte-equal test against master-captured hashes for all 24 selectors; A4 `reference_display_only` (422) with an error-kind fragment; A5 branch order tested; A6 text cells D13/D14 keep source text and float, extractor fails closed.

## Delivery record

- Source: DEA Technology Data for Energy Storage data sheet, https://ens.dk/media/6589/download, version 0011, sheet `180 Lithium Ion Battery` (amended May 2025), sha256 `227c63de212697978815a0a6ed86d84527899d2ae309fd411a6a8490fe122405`, CC BY 4.0 (Intro sheet), owner clearance common 2026-10-21. EUR 2020 real (2024 prices deflated 0.84, HICP). Source years 2025/30/35/40/50.
- Decision: GO for a display-only reference (energy, power, other-project/EPC components; efficiency; lifetime; cycle life with note S; FOM with note O). NO GO / research-only: PNNL ESGC (user-scoped, no pack data pulled), Oxford ODbL cells and Battery Archive curves (restricted, not downloaded), any degradation or failure law, any separate augmentation cost.
- Not established (stays unknown): DoD/temperature/C-rate behind the cycle life; costs at any duration other than the source unit's; FOM at other durations; a separate replacement cost (inside FOM, note O).
- Shipped: `reference_data/eu-dea-2026-08-storage-battery.json` (+ `.license`), loader/helpers in `europe_reference.py`, `battery` keys in `reference_detail`, `reference_display_only` refusal in `reference_apply.py`, chat tool text in `harness/catalogue.py`, error-kind fragment, bundle list line, README section, extractor `.scratch/gridspine-library-eu/build_dea_storage_battery.py`. No pack change (LG-02-01/LG-03-01 regressions still run), no finance change.
- Tests: `tests/test_library_battery_lifecycle.py` (37 cases, LG-06-01..05). These were written together with the loader and were green on first run; no red-before-green run is claimed.
- Local runs: new file 34 passed; test_storage_cost_assurance, test_finance_replacements, test_finance_basis_and_lcos, test_library_europe_reference, test_oj06_*, test_library_references, test_library_reference_apply, test_library_electrolyser_lifecycle, test_packaging_requirements passed; test_library_series_semantics, test_market_packs, test_route_chat_disposition, test_golden_coverage passed; assistant_control_matrix, assistant_inventory, assistant_route_parity `--check` ok. `check_bundle.py` needs a built bundle directory and was not run locally.
- Mutants (13 guards): all killed after one added test; the technology guard of the loader first survived and now has `test_an_unknown_battery_technology_is_not_a_year_refusal`.
- Remote CI, GK B final OK and merge: see the PR.
- Next: LG-18 (regional monetary coverage) may add its pack version independently.
