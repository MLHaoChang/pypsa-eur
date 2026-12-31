# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The units on offer, read from the network and the shipped libraries."""

import json
import math
import sys
from pathlib import Path

import pytest

import project_templates.eh_templates as T
from services.adequacy.assumed_ranges import CLASSES
from services.adequacy import bop
from services.integrated_design import contracts as C
from services.integrated_design.candidates import (
    Unusable,
    _unusable,
    offer,
    round_size,
    upfront_per_mw,
)
from services.solver_service import SolverConfig

DC = "eh_datacenter"
TR2 = "site_transformer (2)"
NOMS = [
    ("generators", "p_nom"),
    ("storage_units", "p_nom"),
    ("links", "p_nom"),
    ("stores", "e_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
]


def island(template):
    f = Path(T.__file__).parent / template / "island_config.json"
    return json.loads(f.read_text()) if f.is_file() else None


@pytest.fixture(scope="module")
def dc():
    return offer(T.BUILDERS[DC](), SolverConfig(), island(DC))


def test_the_offer_reads_generator_battery_and_second_transformer(dc):
    by = {c.id: c for c in dc.candidates}
    assert set(by) == {"genset_new", "bess_new", TR2}
    assert (by["genset_new"].unit_size, by["genset_new"].max_units) == (10.0, 4)
    assert (by["bess_new"].unit_size, by["bess_new"].max_units) == (5.0, 6)
    assert by[TR2].kind == "transformer" and by[TR2].max_units == 1
    # The bad cases: 0.0283 failures a year of 3,311 h, and 2.26 of 478 h.
    assert by[TR2].unavailability == pytest.approx(0.0283 * 3311.0 / 8760.0)
    assert by[TR2].repair_h == 3311.0 and by[TR2].failures_per_year is None
    assert by[TR2].sources["repair_h"].kind == C.ASSUMED
    assert by[TR2].sources["repair_h"].text == "bad case of the assumed failure data"
    assert by["genset_new"].unavailability == pytest.approx(2.26 * 478.0 / 8760.0)
    assert by[TR2].sources["capex_eur"].kind == C.ASSUMED
    assert "stops at 40 MVA" in by[TR2].sources["capex_eur"].text
    assert by[TR2].capex_eur == pytest.approx(1_034_500 * 2)
    for c in dc.candidates:
        assert {"unit_size", "capex_eur", "annual_cost_eur"} <= set(c.sources)


def test_a_battery_costs_the_sum_of_its_power_and_energy_part(dc):
    n = T.BUILDERS[DC]()
    row = n.storage_units.loc["bess_new"]
    want = row.inv_power_overnight + row.max_hours * row.inv_energy_overnight
    bess = next(c for c in dc.candidates if c.id == "bess_new")
    assert bess.capex_eur == pytest.approx(5 * want)
    assert upfront_per_mw({"inv_power_overnight": math.nan}, 7.0) == 7.0


def test_what_is_not_offered_is_named(dc):
    (left,) = [x for x in dc.left_out if x.id.startswith("not_offered:")]
    assert left.id == "not_offered:bess_smoothing_new" and left.effect == C.BETTER


def test_the_second_transformer_equals_the_first_and_the_offer_says_so(dc):
    """Unequal ones share by impedance: 30 and 30 MW with 0.1 and 0.2 carry 45 MW, not 60."""
    links = dc.network.links
    same = ["p_nom", "efficiency", "p_min_pu", "p_max_pu", "bus0", "bus1"]
    assert links.loc[TR2, same].equals(links.loc["site_transformer", same])
    (said,) = [x for x in dc.left_out if x.id.startswith("equal_transformers:")]
    assert "taken as equal to site_transformer, in size and in impedance" in said.text
    assert said.effect == C.WORSE
    unit = next(c for c in dc.candidates if c.id == TR2)
    assert unit.sources["unit_size"].text == "taken as equal to site_transformer"


def test_a_unit_without_outage_data_is_offered_and_has_none():
    """It is no unit that never fails: the records hold back every set with it."""
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_new", "outage_range"] = ""
    n.generators["carrier"] = n.generators.carrier.where(
        n.generators.index != "genset_new", "a carrier without a default"
    )
    got = {c.id: c for c in offer(n, SolverConfig(), island(DC)).candidates}
    assert got["genset_new"].unavailability is None
    assert got["genset_new"].repair_h is None


def bare_transformer():
    n = T.BUILDERS[DC]()
    n.links.loc["site_transformer", "outage_range"] = ""
    return n


def test_the_library_gives_the_outage_data_only_when_the_first_transformer_has_none():
    row = bop.BopDefault("t", 1 / 65, 1178.5, "a survey", "the same survey")
    got = offer(bare_transformer(), SolverConfig(), island(DC), transformer=row)
    c = next(c for c in got.candidates if c.id == TR2)
    assert (c.failures_per_year, c.repair_h) == (1 / 65, 1178.5)
    assert "a survey" in c.sources["failures_per_year"].text
    link = got.network.links.loc[TR2]
    assert link.outage_rate_value == pytest.approx(0.0020655, rel=1e-3)
    assert link.mttr_hours == 1178.5 and link.outage_rate_basis == "FOR"
    row = bop.BopDefault("t", 1 / 7, 100.0, "another survey", "the same survey")
    typed = bare_transformer()
    typed.links.loc["site_transformer", ["outage_rate_value", "mttr_hours"]] = (
        0.01,
        90.0,
    )
    own = offer(typed, SolverConfig(), island(DC), transformer=row)
    c = next(c for c in own.candidates if c.id == TR2)
    assert (c.unavailability, c.repair_h, c.failures_per_year) == (0.01, 90.0, None)
    assert c.sources["repair_h"].text == "outage data of the project"
    assert own.network.links.at[TR2, "outage_rate_value"] == 0.01


def test_the_shipped_library_row_is_the_default():
    got = offer(bare_transformer(), SolverConfig(), island(DC))
    c = next(c for c in got.candidates if c.id == TR2)
    assert (c.failures_per_year, c.repair_h) == (0.0062, 336.0)


def typed_rate_alone(outage_range):
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_new", "mttr_hours"] = math.nan
    n.generators.loc["genset_new", "outage_rate_value"] = 0.03
    n.generators["carrier"] = n.generators.carrier.where(
        n.generators.index != "genset_new", "a carrier without a default"
    )
    n.generators.loc["genset_new", "outage_range"] = outage_range
    got = {c.id: c for c in offer(n, SolverConfig(), island(DC)).candidates}
    return got["genset_new"]


def test_a_rate_without_a_repair_time_is_no_outage_data():
    assert typed_rate_alone("").unavailability is None


def test_a_rate_without_a_repair_time_names_the_assumed_hours_as_assumed():
    """The rate is the project's; the hours are those of a gas engine's bad case."""
    c = typed_rate_alone("gas_engine")
    assert c.unavailability == 0.03
    assert c.repair_h == CLASSES["gas_engine"].range.bad.hours_to_repair
    assert c.sources["unavailability"] == C.Source("user", "outage data of the project")
    assert c.sources["repair_h"] == C.Source(
        C.ASSUMED, "bad case of the assumed failure data"
    )


def test_a_unit_without_a_price_is_offered_without_one_and_never_free():
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_new", "overnight_cost"] = math.nan
    got = offer(n, SolverConfig(), island(DC))
    c = next(c for c in got.candidates if c.id == "genset_new")
    assert c.capex_eur is None and c.annual_cost_eur is None
    assert not {"capex_eur", "annual_cost_eur"} & set(c.sources)


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_every_shipped_template_gives_an_offer_or_a_reason(template):
    n = T.BUILDERS[template]()
    free = {
        str(x)
        for df, nom in NOMS
        for x in getattr(n, df).index[getattr(n, df)[f"{nom}_extendable"].astype(bool)]
    }
    got = offer(n, SolverConfig(), island(template))
    named = [c.id for c in got.candidates if c.kind != "transformer"]
    reasons = [x.id.removeprefix("not_offered:") for x in got.left_out]
    reasons = [x for x in reasons if "transformer" not in x]
    assert sorted(named + reasons) == sorted(free)
    assert set(got.members) == {c.id for c in got.candidates}
    for df, nom in NOMS:
        assert not getattr(got.network, df)[f"{nom}_extendable"].any(), df


def test_the_network_offered_from_is_not_changed_and_holds_every_unit(dc):
    n = T.BUILDERS[DC]()
    before = (n.generators.copy(), n.storage_units.copy(), n.links.copy())
    big = offer(n, SolverConfig(), island(DC)).network
    for old, new in zip(before, (n.generators, n.storage_units, n.links), strict=True):
        assert old.equals(new)
    assert set(dc.members["genset_new"]) <= set(big.generators.index)
    assert "genset_new" not in big.generators.index
    assert not big.generators.p_nom_extendable.any()
    assert "bess_smoothing_new" not in big.storage_units.index


def test_no_second_transformer_when_one_of_two_cannot_carry_the_load():
    n = T.BUILDERS[DC]()
    n.links.loc["site_transformer", "p_nom"] = 20.0
    got = offer(n, SolverConfig(), island(DC))
    assert TR2 not in {c.id for c in got.candidates}
    assert any("carries 20 MW" in x.text for x in got.left_out)
    assert not any(x.id.startswith("equal_transformers:") for x in got.left_out)


@pytest.mark.parametrize("over,offered", [(1.01, True), (0.99, False)])
def test_one_transformer_must_carry_the_peak_after_its_losses(over, offered):
    n = T.BUILDERS[DC]()
    peak = n.get_switchable_as_dense("Load", "p_set")["it_load"].max()
    n.links.loc["site_transformer", "efficiency"] = 0.9
    n.links.loc["site_transformer", "p_nom"] = peak * over / 0.9
    got = offer(n, SolverConfig(), island(DC))
    assert (TR2 in {c.id for c in got.candidates}) is offered


@pytest.mark.parametrize(
    "mw,size", [(7.0, 5.0), (0.83, 1.0), (14.9, 20.0), (1.3, 1.0), (80.0, 100.0)]
)
def test_an_assumed_unit_size_is_a_round_number(mw, size):
    assert round_size(mw) == pytest.approx(size)


def test_no_further_transformer_beside_two():
    n = T.BUILDERS[DC]()
    n.add("Link", "site_transformer_b", **n.links.loc["site_transformer"].to_dict())
    got = offer(n, SolverConfig(), island(DC))
    assert {c.id for c in got.candidates} == {"genset_new", "bess_new"}


def by_id(n, template=None):
    got = offer(n, SolverConfig(), island(template) if template else None)
    return got, {c.id: c for c in got.candidates}


@pytest.mark.parametrize("inflation", [0.0, 0.03])
def test_the_second_transformer_costs_the_project_what_the_design_said(inflation):
    """Its row in the project gives the same yearly cost, at a rate that is not the library's."""
    from services.solver.periodized_costs import periodized_capital_costs

    cfg = SolverConfig(discount_rate=0.10, inflation_rate=inflation, annuity_rate_basis="real")  # fmt: skip
    got = offer(T.BUILDERS[DC](), cfg)
    (c,) = [x for x in got.candidates if x.id == TR2]
    row = got.network.links.loc[TR2]
    assert row.discount_rate == 0.10
    yearly = periodized_capital_costs(got.network, cfg)["links"][TR2]["fixed_cost"]
    assert yearly * row.p_nom == pytest.approx(c.annual_cost_eur)


def test_every_unit_is_annualised_at_the_rate_of_the_project():
    """By hand: capex × annuity over the life of the transformer, plus its upkeep."""
    from gridspine.templates.campus_assets import load_asset_library, value

    n = T.BUILDERS[DC]()
    entries = {x["id"]: x for x in load_asset_library()["transformers"]}
    for inflation, rate in ((0.0, 0.08), (0.03, 1.08 / 1.03 - 1)):
        cfg = SolverConfig(
            discount_rate=0.08, inflation_rate=inflation, annuity_rate_basis="real"
        )
        c = next(x for x in offer(n, cfg, island(DC)).candidates if x.id == TR2)
        pick = next(x for x in entries if x in c.sources["annual_cost_eur"].text)
        life, upkeep = (value(entries[pick][k]) for k in ("lifetime_a", "opex_frac"))
        share = rate / (1 - (1 + rate) ** -life) + upkeep
        assert c.annual_cost_eur == pytest.approx(c.capex_eur * share)
        assert f"at the project's rate of {rate:.3g}" in c.sources["annual_cost_eur"].text  # fmt: skip


def test_the_yearly_cost_is_the_same_on_a_site_with_several_stages(dc):
    one = next(c for c in dc.candidates if c.id == "genset_new")
    _, staged = by_id(T.BUILDERS["eh_datacenter_staged"]())
    assert staged["genset_new_2030"].annual_cost_eur == pytest.approx(
        one.annual_cost_eur
    )
    # 10 MW of gas engine: 633,170.70 EUR/MW over 25 years at 7 % plus 1.3186 % upkeep is 62,681.69 EUR/MW a year
    # (60,235.72 for the gas turbine's price until E5-31).
    assert one.annual_cost_eur == pytest.approx(626_817, rel=1e-3)
    n = T.BUILDERS[DC]()
    n.snapshot_weightings *= 2
    assert by_id(n, DC)[1]["genset_new"].annual_cost_eur == pytest.approx(
        one.annual_cost_eur
    )


@pytest.mark.parametrize(
    "template,unit,size",
    [
        ("eh_concentrator_staged", "pv_new_2027", 0.2),
        ("eh_ammonia_staged", "bess_new_2027", 5.0),
    ],
)
def test_ore_hydrogen_and_ammonia_are_no_part_of_the_peak(template, unit, size):
    _, got = by_id(T.BUILDERS[template]())
    assert got[unit].unit_size == pytest.approx(size)


def test_the_peak_is_the_one_of_the_case_not_the_load_as_entered():
    n = T.BUILDERS["eh_microgrid_staged"]()
    cfg = SolverConfig(
        multi_investment_periods=True,
        load_scalers={"2027": 3.0, "2030": 3.0, "2035": 3.0},
    )
    got = {c.id: c for c in offer(n, cfg).candidates}
    assert by_id(n)[1]["bess_new_2027"].unit_size == 1.0
    assert got["bess_new_2027"].unit_size == 5.0


def test_the_unit_size_comes_from_the_best_source_there_is():
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_1", "p_nom"] = 12.0
    # Neither one that may still be sized nor one that is switched off tells how large a machine is.
    n.generators.loc["genset_new", "p_nom"] = 30.0
    n.generators.loc["genset_2", ["p_nom", "active"]] = [25.0, False]
    _, got = by_id(n)
    assert got["genset_new"].unit_size == 12.0
    assert got["genset_new"].sources["unit_size"].kind == C.ASSUMED
    assert "genset_1" in got["genset_new"].sources["unit_size"].text
    n.generators.loc["genset_new", "p_nom_mod"] = 7.0
    _, got = by_id(n)
    assert (got["genset_new"].unit_size, got["genset_new"].max_units) == (7.0, 5)
    assert got["genset_new"].sources["unit_size"].kind == "user"
    assert "5 MW of the limit of 40 MW is no whole unit" in (
        got["genset_new"].sources["unit_size"].text
    )
    # The app's own order: the size the user entered, the build step, then one that the app only assumed.
    _, got = by_id(n, DC)
    assert got["genset_new"].unit_size == 7.0
    n.generators["p_nom_mod"] = 0.0
    _, got = by_id(n, DC)
    assert got["genset_new"].unit_size == 10.0


def test_a_unit_on_offer_has_the_size_the_user_entered():
    n = T.BUILDERS[DC]()
    cfg = SolverConfig(firm_power_unit_mw={"genset_new": 8.0})
    c = {x.id: x for x in offer(n, cfg, island(DC)).candidates}["genset_new"]
    assert (c.unit_size, c.max_units, c.sources["unit_size"].kind) == (8.0, 5, "user")
    assert "the Unit size field" in c.sources["unit_size"].text
    n.generators.loc["genset_new", "p_nom_mod"] = 7.0
    with pytest.raises(Unusable, match="Make them equal"):
        offer(n, cfg, island(DC))


def test_an_assumed_unit_is_never_larger_than_the_limit():
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_new", "p_nom_max"] = 8.0
    n.storage_units.loc["bess_new", "p_nom_max"] = 3.0
    _, got = by_id(n)
    assert (got["genset_new"].unit_size, got["genset_new"].max_units) == (5.0, 1)
    assert (got["bess_new"].unit_size, got["bess_new"].max_units) == (3.0, 1)


def test_a_whole_park_is_no_unit():
    """The hydrogen hub has a wind park of 120 MW and may build 300 MW: that is not two units."""
    _, got = by_id(T.BUILDERS["eh_h2_hub"]())
    assert got["wind_new"].unit_size == 5.0 and got["bess_new"].unit_size == 5.0


def load_behind_a_link(n):
    n.add("Bus", "chilled", carrier="AC", v_nom=0.4)
    n.add("Link", "chiller", bus0="it_bus", bus1="chilled", p_nom=60, efficiency=0.5)
    n.add("Load", "chillers", bus="chilled", p_set=25.0, carrier="electrical")


def test_no_second_transformer_with_conversion_behind_it():
    n = T.BUILDERS[DC]()
    load_behind_a_link(n)
    got, by = by_id(n, DC)
    assert TR2 not in by
    assert any("“chiller” converts power behind it" in x.text for x in got.left_out)


@pytest.mark.parametrize("over_time", [False, True])
def test_a_limited_transformer_is_compared_hour_by_hour(over_time):
    n = T.BUILDERS[DC]()
    load = n.get_switchable_as_dense("Load", "p_set")["it_load"]
    if over_time:
        limit = n.get_switchable_as_dense("Link", "p_max_pu")["site_transformer"]
        limit[load.idxmax()] = 0.4
        n.links_t.p_max_pu["site_transformer"] = limit
    else:
        n.links.loc["site_transformer", "p_max_pu"] = 0.4
    got, by = by_id(n, DC)
    assert TR2 not in by
    assert any("carries 32 MW of the 38 MW" in x.text for x in got.left_out)


def test_the_second_transformer_has_the_first_ones_limit_over_time():
    n = T.BUILDERS[DC]()
    limit = n.get_switchable_as_dense("Link", "p_max_pu")["site_transformer"]
    limit.iloc[3] = 0.9
    n.links_t.p_max_pu["site_transformer"] = limit
    got, by = by_id(n, DC)
    assert TR2 in by and TR2 not in n.links_t.p_max_pu
    assert got.network.links_t.p_max_pu[TR2].equals(limit.rename(TR2))


def test_what_the_project_fixes_stays_and_only_the_rest_is_on_offer():
    n = T.BUILDERS[DC]()
    n.generators.loc["genset_new", ["p_nom_min", "p_nom"]] = 20.0
    got, by = by_id(n)
    assert (by["genset_new"].unit_size, by["genset_new"].max_units) == (10.0, 2)
    assert "on top of the 20 MW it fixes" in by["genset_new"].sources["unit_size"].text
    g = got.network.generators
    assert g.at["genset_new", "p_nom"] == g.at["genset_new", "p_nom_opt"] == 20.0
    assert g.p_nom[list(got.members["genset_new"])].tolist() == [10.0, 10.0]


def test_a_plant_fixed_at_its_limit_stays_and_is_named():
    got, by = by_id(T.BUILDERS["eh_ipp_hybrid"]())
    assert "wind_farm" not in by
    assert got.network.generators.at["wind_farm", "p_nom"] == 60.0
    assert any("fixes it at its limit of 60 MW" in x.text for x in got.left_out)


@pytest.mark.parametrize(
    "df,name,col,value,said",
    [
        ("generators", "genset_new", "e_sum_max", 1e4, "energy limit"),
        ("generators", "genset_new", "e_sum_min", 1e3, "minimum energy"),
        ("generators", "genset_new", "p_set", 5.0, "fixed output"),
        ("generators", "genset_new", "active", False, "switched off"),
        ("storage_units", "bess_new", "inflow", 1.0, "inflow"),
        ("storage_units", "bess_new", "state_of_charge_initial", 9.0, "starting"),
    ],
)
def test_an_amount_for_the_whole_plant_is_not_copied_to_each_unit(
    df, name, col, value, said
):
    n = T.BUILDERS[DC]()
    getattr(n, df).loc[name, col] = value
    got, by = by_id(n, DC)
    assert name not in by
    assert any(x.id == f"not_offered:{name}" and said in x.text for x in got.left_out)


def test_an_amount_over_time_is_not_copied_either():
    n = T.BUILDERS[DC]()
    n.storage_units_t.inflow["bess_new"] = 1.0
    assert "bess_new" not in by_id(n, DC)[1]


def test_a_load_that_is_switched_off_counts_nowhere(dc):
    n = T.BUILDERS[DC]()
    n.add("Load", "later", bus="it_bus", p_set=100.0, carrier="electrical")
    n.loads.loc["later", "active"] = False
    _, by = by_id(n, DC)
    assert TR2 in by and by["bess_new"].unit_size == 5.0


def test_a_link_that_is_switched_off_converts_nothing():
    n = T.BUILDERS[DC]()
    load_behind_a_link(n)
    n.links.loc["chiller", "active"] = False
    n.loads.loc["chillers", "active"] = False
    assert TR2 in by_id(n, DC)[1]


def test_why_there_is_no_second_transformer_is_the_real_reason():
    got, _ = by_id(T.BUILDERS["eh_microgrid"]())
    assert (
        "A second transformer beside “hospital_feeder” is not offered: “hospital_feeder” has 11 kV on both sides, "
        "so it is no transformer; a second cable is not offered yet."
    ) in [x.text for x in got.left_out]
    n = T.BUILDERS[DC]()
    n.links.loc["site_transformer", "p_nom_extendable"] = True
    got, by = by_id(n, DC)
    assert TR2 not in by
    assert any("“site_transformer” is not decided yet" in x.text for x in got.left_out)
    n = T.BUILDERS[DC]()
    n.add("Transformer", "T1", bus0="dc_mv", bus1="it_bus", s_nom=80.0, x=0.1)
    got, _ = by_id(n, DC)
    assert any("“T1” is a Transformer component" in x.text for x in got.left_out)


def test_links_and_stores_stay_at_their_minimum_and_are_named():
    n = T.BUILDERS["eh_h2_hub"]()
    n.links.loc["fuel_cell", "p_nom"] = 33.0
    got, _ = by_id(n)
    assert got.network.links.at["fuel_cell", "p_nom"] == 10.0
    (x,) = [x for x in got.left_out if x.id == "not_offered:fuel_cell"]
    assert "minimum of 10 MW" in x.text and x.effect == C.BETTER
    assert x.text.startswith("“fuel_cell” is not offered: ")
    got, _ = by_id(T.BUILDERS["eh_ammonia_staged"]())
    assert "nh3_tank" not in got.network.stores.index
    assert any("nh3_tank" in x.id and "0 MWh" in x.text for x in got.left_out)


def test_each_purchase_year_is_its_own_stage():
    n = T.BUILDERS["eh_datacenter_staged"]()
    got, by = by_id(n)
    assert [by[f"genset_new_{y}"].stage for y in (2027, 2030, 2035)] == [
        "2027",
        "2030",
        "2035",
    ]
    assert by[TR2].stage == "2027"
    assert got.network.links.at[TR2, "build_year"] == 2027
    n.generators.loc["genset_new_2030", "build_year"] = 2028
    n.generators.loc["genset_new_2035", "build_year"] = 2036
    got, by = by_id(n)
    assert by["genset_new_2030"].stage == "2030" and "genset_new_2035" not in by
    assert any("after the site's last period" in x.text for x in got.left_out)
    assert by_id(T.BUILDERS[DC](), DC)[1]["genset_new"].stage is None


def test_every_unit_has_the_hourly_profile_of_its_plant():
    n = T.BUILDERS["eh_h2_hub"]()
    got, _ = by_id(n)
    units = list(got.members["wind_new"])
    have = got.network.generators_t.p_max_pu
    assert len(units) > 1 and n.generators_t.p_max_pu["wind_new"].nunique() > 1
    for unit in units:
        assert have[unit].tolist() == n.generators_t.p_max_pu["wind_new"].tolist()


def test_a_build_without_the_asset_library_says_that_it_offers_no_transformer(
    monkeypatch, dc
):
    monkeypatch.setitem(sys.modules, "gridspine.templates.campus_assets", None)
    got = offer(T.BUILDERS[DC](), SolverConfig(), island(DC))
    assert {c.id for c in got.candidates} == {c.id for c in dc.candidates} - {TR2}
    more = {x.id: x.text for x in got.left_out if x not in dc.left_out}
    assert list(more) == ["not_offered:a second transformer"]
    assert "no asset library" in more["not_offered:a second transformer"]


@pytest.mark.parametrize(
    "values, about",
    [
        ((None, 0.0, 0.0), []),
        ((0.0, 5.0, 0.0), []),
        ((-1.0, 0.0, 0.0), ["Failure data"]),
        ((math.inf, 0.0, 0.0), ["Failure data"]),
        ((1.0, -1.0, 5.0), ["Investment cost"]),
        ((1.0, 5.0, -1.0), ["Investment cost"]),
        ((1.0, math.inf, 5.0), ["Investment cost"]),
        ((1.0, 5.0, math.inf), ["Investment cost"]),
        ((-1.0, -1.0, 5.0), ["Failure data", "Investment cost"]),
    ],
)
def test_a_value_of_a_unit_on_offer_that_cannot_be_used_is_named(values, about):
    found = _unusable("spare", *values)
    assert [x for x, _ in found] == about
    assert all("“spare”" in why for _, why in found)
