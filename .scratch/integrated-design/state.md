<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Integrated design: what exists today

Master 05ac647b, 22 December 2026. **Run** = I ran it for this table. **Read** = code and module text only. Issue numbers: GS = `.scratch/gridspine-coherence-2026-12-22/`, E4 and E8 = the engine check (branches `claude/engine-check-e4-reliability`, `claude/engine-check-e8-loops`). Paths are under `pypsa-gui/backend/services/` unless they start with `gridspine/`.

## In short

Every step has an engine. No path runs all five steps on one design.

1. **The least-cost solve does not see outages.** On the data-centre template it builds nothing, and the simulation then finds about 16 h/yr of shortfall against a goal of 3 (Run).
2. **Today's reliability searches turn one dial for the whole site** (reserve margin or energy cap). None compares assets on the outage simulation itself.
3. **The electrical assets are chosen elsewhere,** by cost and load flow, with no failure rates.
4. **The chain with version checks and a feedback loop is data-centre only.**

## Steps by engine

| Step | Exists (file, function) | Missing | Where the hand-over breaks |
|---|---|---|---|
| **1 Goal** | `reliability_goal.effective_goal`: one stored goal for Guided and Expert (LOLE, energy cap, draws, site type) with its source. `solver/co2_cap.py`, `cfe_constraint.py`, `renewable_fraction.py`, CO2 price per period. Capex budget (`objective._wrap_with_capex_budget`). `study_chain/basis.py` shows LOLE, CO2 and hourly matching as criteria. | What is minimised is not a setting. No goal for outage frequency or outage hours of the critical load. No limit for space. No proposed goal for a strong-grid site (hydrogen, ammonia, hybrid plant). | The sizing loop refuses an hourly-matching target. The basis is data-centre only. |
| **2 Baseline** | `eh_study._stage_mc_certify`; `mc.mc_adequacy`; `critical_feeders.compose`. | No stored baseline beside the upgraded design. No load flow of outage states (network plan S1 to S4). No outage frequency from the simulation. | The study's certificate leaves out the stored common causes and maintenance windows and only says so (Read). E4-01 to E4-04 are wrong figures in this step. |
| **3a Invest, energy assets** | Expansion solve; `coupling.run_coupling_loop` with an energy cap or a reserve margin; `front.run_front_study` (cost, LOLE, CO2 per point, same random draws); `frontier.knee_index`; `redundancy.py`; `sizing_loop.py`; `solver/firm_power.py`. | A search over real units. What each asset and each goal gives. Contribution per outage type. A battery that fails: today its rate only shrinks its power (`mc.StorageSpec.q`). | One new generator of any size counts as **one machine** in the simulation. The front ignores common causes and maintenance. A front point cannot be applied to a staged project. The sizing loop refuses staged projects. E8-01 to E8-10. |
| **3b Invest, electrical assets** | `campus_invest.select_assets`, `campus_milp.select_assets_milp`: transformers, cables, switchgear, reactive support, least cost, checked by AC load flow. | Failure rates in the asset library. A link to the reliability goal. UPS as a candidate (fixed in the templates). | Runs after 3a, on its result. Its cost reaches finance, not the choice in 3a. Later checks use the campus from before the purchase (GS 17). |
| **3c Costs over time, fade** | One candidate per purchase year in the staged templates; `periodized_costs.py`; `finance/degradation.py` (battery life); `dc_backup.py` (backup battery fade). | Falling cost: the 2027, 2030 and 2035 candidates carry the **same** cost (Run). Fade in the expansion and in the simulation. | Fade shortens the life in finance only; dispatch and reliability see a new battery every year. |
| **4 Grid compliance** | `campus_compliance`; `grid_readiness.py`; `control_strategy.proposal` and `apply`; `gridspine/static/frequency.py`; `campus_island_cuts.apply_loop`; `grid_compliance/tracker.py`. | One verdict for "this design with this control strategy". A way for every failed check to become a limit or a named remedy; today frequency cuts and the sizing loop's cuts do. | Old ratings and island settings after a re-solve (GS 02, 03). E8 suspects the frequency loop may say "all pass" while a bridging failure remains; not confirmed. |
| **5 One result** | `study_chain/record.py`: stages with input fingerprints and "out of date". `feedback.run_feedback`: plan, checks, limits, plan again; its background job is PR #3059. `lifecycle_cost.py`. Reports with evidence tables. | "Validated by all engines". Stages for baseline and compliance. | `run_profiles.DC_CHAIN_TEMPLATES`: two templates only. Reliability, campus, compliance and finance each keep their own "current" check. |

## Steps by site type

"Yes" = works with the gaps above. Shortfall figures: Run, templates as shipped, all candidates at zero, 4,000 draws, no feeders, no load flow.

| Site type (template) | 1 Goal | 2 Baseline | 3 Invest | 4 Compliance | 5 Result |
|---|---|---|---|---|---|
| Data centre | 3 h/yr proposed | yes, 16.4 h/yr | generators and batteries; UPS, transformer and grid connection are fixed | yes; two transformers in the campus draft | chain exists |
| Data centre, staged | 3 h/yr proposed | yes, per period | as above, per purchase year; no sizing loop | per period | chain exists; critical-load figure wrong until #3080 |
| Microgrid, island | 3 h/yr proposed | yes, 5.3 h/yr. The sea cable is taken as not delivering | diesel and battery | needs the island load flow | no chain |
| Microgrid, staged | 3 h/yr proposed | yes | adds PV and wind | same | no chain |
| Hybrid plant (IPP) | none | no load, so LOLE says nothing; needs delivered energy or outage hours of the export | battery only; wind and PV sizes fixed | yes, no transformer in the draft | no chain |
| Hydrogen, single and staged | none | electricity only; lost hydrogen is not simulated | wind, solar, battery, fuel cell; not the electrolyser in the single template | yes; hydrogen load is left out by design | no chain |
| Ammonia, staged | none | as hydrogen | plus electrolyser, hydrogen store, tank | not run here | no chain |
| Concentrator, staged | 3 h/yr proposed | not run here: my plain solve did not finish in 85 s | PV, battery, ore stockpile | not run here | no chain |
| Heat | **no template** has a heat network | `multi_energy.py` reports heat not served, without outages | - | - | - |

## Grid checks and finance per template

Run on 22 December: own solve, draft with the shipped island data, transformer sizing and the first compliance table with the assumed placeholder grid code (`generic_assumed`). No fault, harmonic, island or control-strategy study.

| Template | Reactive power, voltages, transformer loading | Switchgear | Reactive band and power factor at the connection |
|---|---|---|---|
| Data centre | pass (loading 86 %, lowest voltage 0.951 pu) | not rated | unknown: no limit in the code |
| Microgrid | pass (loading 5 %) | not rated | unknown |
| Microgrid, staged | pass (loading 8 %) | not rated | unknown |
| Hydrogen hub | reactive power 25.7 of 48.7 Mvar, loading 42 %, lowest voltage 0.987 pu; status column not printed | value 14.0, no limit | no value |
| Hybrid plant | the draft refused my solved file as "not solved"; cause not found | - | - |
| Ammonia, staged | my run stopped at 110 s with no output | - | - |
| Concentrator, staged | plain solve not finished after about 2 minutes, stopped | - | - |
| Data centre staged, hydrogen staged | not run | - | - |

- The checks at the grid connection also run and pass on the microgrid, which has no delivering grid. The compliance step must say "does not apply" there.
- Four grid codes ship: EU RfG and DCC, IEEE 2800 with NERC, the Saudi code (assumed) and the placeholder.
- **Finance (read, not run):** every template has a business-case preset. Data centre and microgrid share one preset between single and staged. All use the defaults pack of 2026-11-10, the data centre that of 2026-12-13. Concentrator and hybrid plant offer no extra revenue lines.

## Wrong or unsourced figures found on the way

- **Decided (OUTAGE-DATA-1 and -2), not yet on master:** the site transformer (above 10 MVA, one failure in 65 years, 1,178.5 h to repair, no spare: 18.1 h/yr) and the hospital feeder (1 km of cable, 1.9 h/yr; at 2 km 3.9). The builder names the source, the IEEE survey; an earlier note gave TU Eindhoven report 93-E-276, 1993. I opened neither. The library's transformer row (2.1 h/yr, all sizes) stays; its 336 h repair time is marked assumed in `bop.py`.
- **The grid connection's 0.2 % and 12 h** have no source and decide both data-centre results: on the builder's trial 19.0 h/yr as shipped, 9.9 with half the value (OUTAGE-DATA-3, next PR). Gensets, diesels, electrolysers and fuel cells have no source either (issue 30).
- **With the new values** the data centre needs a second transformer for its goal, and the microgrid no second feeder: `spec.md`.
- **The data centre's transformer.** The template gives `site_transformer` an unavailability of 0.005 and 72 h (43.8 h/yr). The library row, from IEEE 493, gives 0.0062 failures a year and 336 h (2.1 h/yr), 21 times less. I found no source for the template's value in its ledger. It decides the whole result: with it P0 finds 62 h/yr today and never less than 44 h/yr with generators and batteries.
- So the 16.4 h/yr above, and the upgrade table in `packages.md`, leave out the transformer. They are figures for the supply only.
- `gridspine/handoff/campus_bundle.py` writes the IT load model for every load of every campus (`generic.md`, G2).

## Found by the P11 plan (its author ran it, I only read it)

Source: `site-types.md` on `claude/integrated-site-types` @c698e3f010481985f11d682a8dd4c3b18fa7895b.

- **Microgrid:** the hospital hangs on one feeder, 87.6 h/yr against a goal of 3 in today's certificate, whatever generation is added. The energy-cap search says "met" on the same site because it leaves the feeder out. The feeder's failure data are being replaced (OUTAGE-DATA-1).
- **Lost product** on the least-cost plans, prototype with 20 to 40 draws: hydrogen 98.7 % delivered (staged 99.4 %), ammonia 97.0 %. **These figures are too low:** the prototype lost product while the store held some and rounded outages up. Corrected, the single hydrogen hub delivers 99.4 ± 0.2 % (`spec.md`). The other two were not run again.
- **Reserve-margin search and front** refuse all five other site types: the source behind the grid connection has no outage data.
- **Hybrid plant:** the campus runs (19 s), no cable in the library fits the connection, and the finance step is refused after the grid study, since library prices are in 2025 money and the plant's in 2030 money.
- **Microgrid and hybrid plant:** the control strategy says "Run the campus study first" after a finished study. Hydrogen, ammonia and concentrator: "incomplete", no fault level at the site bus. Causes found by GK GridSpine (7): issues 23 to 25.
- **Concentrator:** solves in 43 s for one period and 142 s for all three; the entries "not finished" above came from too short a limit. No transformer in the library fits its connection. Each mill start dips the voltage by 30 % against a limit of 3 %. The investment case is refused, `value_flows_not_configured`, perhaps only because the walk built one period.
- **Ammonia:** the whole walk runs. The energy-cap search says "unreachable: the cap never binds", as on the concentrator and staged hydrogen.
- **Concentrator, outage simulation:** no fault. The 151 h are over the 18 years the period stands for, 8.4 h/yr, the same as the certificate (GK A2). The staged microgrid's 486 h are over 18 years too.
- **First dimensioning needs a solve** on ammonia, staged hydrogen and the staged microgrid: they ship below what the load needs.

## Not checked

The hourly market side of the hybrid plant and what the chat tools show. The chain check (E7) has been asked twice for its findings; they will be added here.
