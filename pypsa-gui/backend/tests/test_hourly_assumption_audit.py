"""
Where the backend assumes HOURLY data (Edge Investment Case P1 WP1.0).

15-minute settlement makes an hourly assumption a silent 4× error. This test
does not remove them — most are correct (8760 as HOURS PER YEAR is right at
any resolution once snapshot weights are in hours) or are prose. It PINS them:
every site is listed with a reason, and a new site fails the test until
someone decides whether it is safe and says why.
"""
from __future__ import annotations

import pathlib
import re

_BACKEND = pathlib.Path(__file__).resolve().parent.parent
_SERVICES = _BACKEND / "services"
# The chat harness (`harness/`) holds the tool catalogue since 2026-10-05;
# its files are keyed `harness/<path>` so the pin follows the move.
_HARNESS = _BACKEND / "harness"
_PATTERN = re.compile(r'8760|freq="h"|Timedelta\(hours=1\)')

# file (relative to services/) -> (count, reason)
ALLOWED: dict[str, tuple[int, str]] = {
    "snapshot_index.py": (4, "`pd.Timedelta(hours=…)` turns step lengths into hours and back, and `end` names "
                             "the window's last hour: no step is assumed to be one hour long"),
    "adequacy/copt.py": (1, "8760 h/yr in the occurrence-rate formula — a unit, not a step"),
    "adequacy/mc.py": (2, "prose about horizon length and accumulator size"),
    "adequacy/metrics.py": (4, "HOURS_PER_YEAR constant + prose; weights are hours (WP1.0)"),
    "adequacy/occurrence.py": (2, "8760 h/yr in events/yr = 8760·rate/MTTR — a unit"),
    "adequacy/sweep.py": (3, "same occurrence formula as occurrence.py — a unit"),
    "adequacy/eh_stages.py": (1, "common-mode occurrence 8760·q/MTTR events/yr — the "
                                 "occurrence.py formula, a unit"),
    "adequacy/bop.py": (4, "8760 h/yr in q = λr/(8760 + λr) and λ = 8760·q/((1−q)·MTTR), "
                           "the docstrings naming the hour-year convention — a unit"),
    "adequacy/ram.py": (2, "docstrings: planned downtime (Ac − Ao)·8760 and Ao with PM/8760, "
                           "hours per year — a unit"),
    "adequacy/ram_inputs.py": (2, "DC 72: YEAR_H = 8760, the maintenance-window year (hours "
                                  "per year, a unit); _step_starts reads each step's length from "
                                  "the time index and compares it with its weight"),
    "study_chain/availability.py": (1, "docstring: LOLE = (1 − A)·8760 h/yr — a unit"),
    "adequacy/eh_study.py": (2, "modelled hours = nyears × 8760 (nyears is Σ weights / 8760, "
                                "weights in hours); a repair of up to 8760 h fits in a full year "
                                "(repair_note), in hours — units"),
    "adequacy/sizing_loop_runner.py": (1, "AS-06: a RangeIndex has no step, so the tsam view reads it as hourly "
                                          "(documented in _PeriodView); a timestamped index keeps its own step"),
    "adequacy/levers.py": (2, "annualise to MWh/yr: Σ w·p × 8760 / Σ w and p_nom × 8760 — "
                              "8760 h/yr, weights in hours; a unit"),
    "solver/adequacy.py": (3, "EH import-energy cap: E MWh/yr × Σ w / 8760 per period "
                              "(formula, code, message) — a unit"),
    "solver_service.py": (1, "comment restating the solver/adequacy.py cap formula"),
    "solver/contingency_dispatch.py": (5, "DC chain 26: π = f·D/8760, the share of the year in a "
                                          "contingency (docstring, HOURS_PER_YEAR), the time-base "
                                          "disclosure (docstring, result scope) and the common-cause "
                                          "frequency f = λ_cc·8760 (docstring) — 8760 h/yr, a unit"),
    "solver/battery_wear.py": (1, "issue 05: the wear charge is per year; 8760 h turns a period's "
                                  "represented hours into years — units"),
    "solver/island_fuel.py": (1, "E4-19: steps × the axis' own step length against 8,760 h tells a full year, whose "
                                 "outages are read one by one, from selected weeks — a unit"),
    "solver/co2_cap.py": (3, "DC review 02 CO2 limit goal: the cap's constant is "
                             "limit t/yr × years × Σ w / 8760 per period (docstring, "
                             "HOURS_PER_YEAR, year_fraction) — 8760 h/yr, a unit"),
    "solver/envelope_floors.py": (4, "AS-03 genset run-hour cap: H h/yr × Σ w / 8760 per period "
                                     "(docstring, code) and the cap's [0, 8760] h/yr range — a unit"),
    "asset_results/compute.py": (2, "prose explaining why Σweights/8760 is avoided"),
    "asset_schema/fields.py": (1, "MTTR help text restating the occurrence.py formula "
                                  "(8760 × rate / MTTR events/yr) — prose, a unit (S1a)"),
    "integrated_design/contracts.py": (1, "HOURS_A_YEAR: the most h/yr a yearly figure can count, and whether a "
                                          "run's hours cover a year; the records hold hours, never steps — a unit"),
    "harness/loop.py": (1, "prompt text about CSV row counts"),
    "harness/pending_readback.py": (1, "AA 42: a generated profile covers at least one weather year, so "
                                       "its artifact has at least 8760 rows at any resolution of hourly "
                                       "or finer — hours per year as a lower bound, not a step"),
    "study_chain/data_request.py": (2, "the h and h/yr range [0, 8760] in the request sheet's allowed ranges "
                                       "(DC chain 41) — hours per year, a unit, not a step"),
    "study_chain/basis.py": (1, "the availability criterion's LOLE range [0, 8760] h/yr "
                                "(DC chain 40) — a unit, not a step"),
    "solver/periodized_costs.py": (3, "HOURS_PER_YEAR converts Σ objective weights to years "
                                      "(PyPSA's n.nyears) to scale annual FOM and capital cost "
                                      "to the modelled horizon — a unit, not a step (FOM merge, "
                                      "IC P2 WP2.0)"),
    "commercial/tariff_engine.py": (4, "8760 h/yr converts a capacity item's €/kW-year to the "
                                       "represented hours (Σ energy hours / 8760, the LP fee's "
                                       "nyears) — a unit, not a step (IC P2 WP2.1a-i)"),
    "commercial/lp_bindings.py": (1, "Σ weights ≈ 8760 h tells whether a period's snapshots "
                                     "REPRESENT a whole year (then every month is billed) — a "
                                     "unit test, not a step (IC WP1.5a review #2)"),
    "commercial/billing.py": (1, "Σ weights ≈ 8760 h tells whether a period's snapshots "
                                 "REPRESENT a whole year (then its calendar year is the billing "
                                 "period) — the lp_bindings rule, a unit test, not a step "
                                 "(IC P2 WP2.1b)"),
    "commercial/connection.py": (4, "8760 h/yr converts an ANNUAL connection fee to the "
                                    "operating time the snapshots represent (Σ weights / 8760) "
                                    "— a unit, not a step (IC WP1.4a)"),
    "chat_tools.py": (2, "prose / output-budget guidance"),
    "harness/catalogue.py": (2, "tool descriptions (row counts, default hours)"),
    # get_asset_results' description, moved out of catalogue.py (RETRO-FRAG-1 S5)
    "harness/catalogue_tools/asset_results.py": (1, "tool descriptions (row counts, default hours)"),
    "harness/sensitivity_comparison.py": (1, "HOURS_PER_YEAR = 8760 h/yr annualises; not a snapshot step"),
    "harness/system_cost_calculations.py": (2, "nyears = Σ objective weights / 8760 (docstring, "
                                              "HOURS_PER_YEAR) scales annual costs; a unit, not a step"),
    "harness/fact_identity.py": (1, "comment: capex per horizon, nyears = Σ objective weights / 8760"),
    "legacy_import.py": (1, "prose describing a legacy fixture"),
    "profile_gen/load_archetypes.py": (4, "an archetype is drawn on the source year's "
                                          "HOURS by design (load shapes are hourly only); "
                                          "apply aligns it onto the snapshots and refuses "
                                          "a sub-hourly axis. Issue 87's count kinds: the "
                                          "same hourly year, arrival moments as fractional "
                                          "hours of it, and the one-hour jump over the hour "
                                          "daylight saving skips; the peak inside the hour "
                                          "stands beside the hourly value"),
    "profile_gen/load_upload.py": (1, "resamples a meter export to HOURLY power, the load "
                                      "family's axis: sub-hourly readings are averaged and a "
                                      "coarser step is refused, never assumed"),
    "profile_gen/availability.py": (1, "an availability bound is drawn on the source year's "
                                       "HOURS like every generated profile; apply aligns it "
                                       "onto the snapshots"),
    "profile_gen/current.py": (1, "a series read from a snapshot window is padded onto its "
                                 "source year, the hourly axis every source has (spec §4)"),
    "profile_gen/series.py": (1, "a price/inflow/COP series is drawn on the source "
                                 "year's HOURS like every generated profile; apply aligns "
                                 "it onto the snapshots"),
    "profile_shapes.py": (2, "168 h week template used ONLY when there are no snapshots "
                             "to follow; with snapshots the template follows the axis"),
    "process_heat.py": (1, "the two-level heat demo builds its OWN network on an hourly axis "
                           "(`hours` snapshots); user snapshots are never assumed hourly, a "
                           "flat demand on non-whole-hour snapshots is refused"),
    "results/finance_case.py": (3, "IC P4 C3: a period is a year when its represented hours "
                                   "(Σ snapshot weights, any resolution) are 8760 h (8784 in a leap "
                                   "year); `annualise` scales by 8760 / those hours, and so does the "
                                   "note on short-lived battery cells its cycles — units"),
    "results/ageing.py": (1, "E5-21: the yearly targets of an aged solve are read per year; Σ snapshot "
                             "weights / 8760 is the share of a year a period stands for, at any "
                             "resolution — a unit"),
    "results/asset_economics.py": (1, "capacity factor = energy / (8760 × p_nom × years) — a unit"),
    "serialization.py": (1, "prose about payload size"),
    "solver/load_smoothing.py": (1, "DC chain 07: each 06 high-res window covers one hour (len × resolution "
                                    "= 3600 s is checked beside it), so windows one hour apart are adjacent "
                                    "and the controller runs through the boundary"),
    "solver/minimum_times.py": (1, "MOST: the largest minimum up or down time that is accepted. PyPSA counts it in "
                                   "steps; the bound is a year of hourly steps and enters no calculation"),
    "solver/myopic.py": (1, "prose: nyears = Σ hours / 8760"),
    "solver/process_uc.py": (1, "YEAR_HOURS: the year time base is 8,760 hourly snapshots per period by "
                                "construction (eh_site.stage_network); is_year_base counts snapshots, so a "
                                "sub-hourly year is not taken for it and keeps linearised UC"),
    "solver/objective.py": (2, "prose: PyPSA's nyears = Σ weights / 8760"),
    "time_aggregation_service.py": (3, "prose about tsam's 8760-hour year; the period length "
                                       "is converted to STEPS via the axis step hours and weights "
                                       "rescale to the period's original hours (WP1.0 review #8)"),
    "timeseries_qa.py": (1, "prose example"),
    "user_timeseries.py": (2, "annual HOURLY reference for representative-week sampling; the "
                              "sampler refuses sub-hourly axes (not_supported_for_freq)"),
    "validation_service.py": (4, "prose + the Σ weight × hours ≈ 8760 sanity message"),
    # The guided investment study (GS branch, merged in U2 WP0). Its site pack
    # IS hourly by design (MVP-1: one non-leap year of 8760 hourly steps,
    # weights 1, a leap year refused); `study/tariff.py` went in U2 WP10.
    "study/packs.py": (7, "the site pack's own axis: 8760 hourly steps of one non-leap year "
                          "(HOURS, the date_range and the uploaded-load check against it), a "
                          "leap year refused, and prose — a declared hourly model, not an "
                          "assumption about someone else's axis"),
    "study/runner.py": (2, "prose: each option is one 8760 h LP (deadline sizing, fidelity)"),
    "study/compile.py": (1, "with no snapshot axis given, an hourly calendar of one non-leap "
                            "year enumerates every (month, weekday, hour) a tariff band can "
                            "key on, to refuse unpriced hours; band rules read the hour of day "
                            "only, so the check is complete at any resolution — an enumeration, "
                            "not a step (U2 WP4)"),
    "study/engine_adapter.py": (1, "a bill is annual when Σ objective weights (hours at any "
                                   "resolution) is a 365- or 366-day year, 8760 or 8784 h — a "
                                   "unit, not a step (GS's annual-bill rule, U2 WP5)"),
    # The renewable profile generator (spec: profile generation via atlite /
    # synthetic sources). Its product IS an hourly weather-year axis by
    # design; the apply path pins that shape before aligning to a network.
    "profile_gen/synthetic.py": (3, "the generator's own axis: one full weather year of "
                                    "hourly steps (8760, or 8784 with Feb 29 in a leap year) — "
                                    "a declared hourly product, like study/packs.py, not an "
                                    "assumption about someone else's axis"),
    "profile_gen/atlite_source.py": (1, "prose: the axis length contract is the cutout's, "
                                        "explicitly not assumed to be 8760"),
    "profile_gen/apply.py": (1, "_ONE_HOUR (Timedelta(hours=1)) verifies the generated axis "
                                "is contiguous hourly before alignment — a shape check on the "
                                "artifact, not an assumption about the network's resolution"),
    "profile_gen/shape.py": (2, "FLH = mean CF x the WEATHER year's hours (8760 or 8784) and "
                                "peak_shift's hourly-axis check — both about the generated "
                                "artifact's own calendar, before alignment to any network"),
    "profile_gen/compare.py": (1, "FLH = generator-weighted mean CF times the calendar year's "
                                  "8760 or 8784 hours — an annual unit conversion, not a "
                                  "snapshot-step assumption"),
    # SCU06 S1a: the ENTSO-E day-ahead series is published per hour of the
    # UTC calendar year (PT15M/PT30M are averaged to hourly), so its axis is
    # the market's own, checked before it is stored.
    "market_prices.py": (3, "the fetched day-ahead series' own axis: every hour of one "
                            "complete UTC calendar year (8760 or 8784), built to refuse "
                            "a year with a missing hour, to trim to that year and to "
                            "check a cached file's length — a "
                            "declared hourly product, not an assumption about a "
                            "network's resolution"),
}


def _scan() -> dict[str, int]:
    out: dict[str, int] = {}
    for root, prefix in ((_SERVICES, ""), (_HARNESS, "harness/")):
        for p in sorted(root.rglob("*.py")):
            n = sum(1 for line in p.read_text().splitlines() if _PATTERN.search(line))
            if n:
                out[prefix + str(p.relative_to(root))] = n
    return out


def test_every_hourly_assumption_site_is_listed_with_a_reason():
    found = _scan()
    new = {f: c for f, c in found.items() if f not in ALLOWED}
    assert not new, f"new hourly-assumption sites — review and add with a reason: {new}"
    grown = {f: (c, ALLOWED[f][0]) for f, c in found.items() if c > ALLOWED[f][0]}
    assert not grown, f"more sites than allowed (found, allowed): {grown}"


def test_the_inventory_is_pinned():
    # U2 WP10: GS's `study/tariff.py` (3 sites) is deleted.
    # S1a: `asset_schema/fields.py` (1 site, MTTR help text) is added.
    # Profile generator: synthetic.py (3), atlite_source.py (1), apply.py (1) added.
    # RP-06: profile_gen/shape.py (2) added.
    # TS UI: profile_gen/current.py (1) added.
    # TS 03: profile_gen/series.py (1) added.
    # TS 02: profile_gen/availability.py (1) added.
    # TS 01 B3: profile_gen/load_upload.py (1) added.
    # TS 01 B1: profile_gen/load_archetypes.py (1) added.
    # Issue 87: profile_gen/load_archetypes.py 1 -> 4 (count kinds).
    # G-a: profile_gen/compare.py (1) annualises weighted CF in calendar-year hours.
    # LC-18: harness/sensitivity_comparison.py (1) annualises in h/yr.
    # G2P-10: solver/process_uc.py (1) recognises the hourly year time base.
    # AS-03: solver/envelope_floors.py (4) prorates the annual run-hour cap.
    # AS-06: adequacy/sizing_loop_runner.py (1) reads a RangeIndex as hourly for tsam.
    # G2P-15: process_heat.py (1), the two-level heat demo's own hourly snapshots.
    # SCU06 S1a: market_prices.py (3), the ENTSO-E series' own UTC-year axis.
    # DC review 02: solver/co2_cap.py (3) annualises the CO2 limit's constant.
    # AA-10 R3: harness/system_cost_calculations.py (2) and harness/fact_identity.py (1), nyears.
    # DC chain 14: adequacy/bop.py (4) names the hour-year convention.
    # DC chain 43: adequacy/ram.py (2) and study_chain/availability.py (1), docstrings.
    # DC chain 40: study_chain/basis.py (1), the LOLE criterion's [0, 8760] h/yr range.
    # DC chain 07: solver/load_smoothing.py (1), adjacent one-hour high-res windows.
    # DC chain 41: study_chain/data_request.py (2), the h and h/yr range [0, 8760] in the request sheets.
    # AA 42 2b: harness/pending_readback.py (1), the year-hours lower bound on a generated artifact.
    # DC 72 2a: adequacy/ram_inputs.py (2), the window year and the hourly-horizon refusal.
    # DC chain 26: solver/contingency_dispatch.py (4), π = f·D/8760 and the time-base disclosure.
    # DC chain 26 PR2: +1 there, the common-cause frequency f = λ_cc·8760 (docstring).
    # Issue 05: solver/battery_wear.py (1), years from hours.
    # E4-19: solver/island_fuel.py (1), whether the outage windows cover a full year.
    # REAL-RATE-1: results/finance_case.py +1, cycles a year for the note on short-lived cells.
    # Integrated design P0: integrated_design/contracts.py (1), the [0, 8760] h/yr bound of its records.
    # Integrated design slice 1: adequacy/eh_study.py +1, a repair longer than a full year (repair_note).
    # solver/minimum_times.py (1), the upper bound of a minimum up or down time.
    # snapshot_index.py (4) turns calendar step lengths into hours and back.
    # E5-21: results/ageing.py (1), the share of a year each period stands for.
    assert sum(c for c, _ in ALLOWED.values()) == 136
    assert len(ALLOWED) == 70
    assert all(reason for _, reason in ALLOWED.values())
