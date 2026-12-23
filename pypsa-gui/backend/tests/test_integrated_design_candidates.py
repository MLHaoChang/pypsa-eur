# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The units on offer, read from the network and the shipped libraries."""

import json
import math
from pathlib import Path

import pytest

import project_templates.eh_templates as T
from services.adequacy import bop
from services.integrated_design import contracts as C
from services.integrated_design.candidates import offer, round_size, upfront_per_mw
from services.solver_service import SolverConfig

DC = "eh_datacenter"
TR2 = "site_transformer (2)"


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
    assert (by[TR2].failures_per_year, by[TR2].repair_h) == (0.0062, 336.0)
    assert by["genset_new"].unavailability == pytest.approx(
        T.BUILDERS[DC]().generators.at["genset_new", "outage_rate_value"]
    )
    assert by[TR2].sources["capex_eur"].kind == C.ASSUMED
    assert "stops at 40 MVA" in by[TR2].sources["capex_eur"].text
    assert by[TR2].capex_eur == pytest.approx(1_360_800 * 2)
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
    n.generators.loc["genset_new", ["outage_rate_value", "mttr_hours"]] = math.nan
    n.generators["carrier"] = n.generators.carrier.where(
        n.generators.index != "genset_new", "a carrier without a default"
    )
    got = {c.id: c for c in offer(n, SolverConfig(), island(DC)).candidates}
    assert got["genset_new"].unavailability is None
    assert got["genset_new"].repair_h is None


def test_the_second_transformer_has_the_outage_data_it_is_given():
    row = bop.BopDefault("t", 1 / 65, 1178.5, "a survey", "the same survey")
    got = offer(T.BUILDERS[DC](), SolverConfig(), island(DC), transformer=row)
    c = next(c for c in got.candidates if c.id == TR2)
    assert (c.failures_per_year, c.repair_h) == (1 / 65, 1178.5)
    assert "a survey" in c.sources["failures_per_year"].text
    link = got.network.links.loc[TR2]
    assert link.outage_rate_value == pytest.approx(0.0020655, rel=1e-3)
    assert link.mttr_hours == 1178.5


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
    free = sum(
        int(getattr(n, df).p_nom_extendable.sum())
        for df in ("generators", "storage_units")
    )
    got = offer(n, SolverConfig(), island(template))
    named = [c for c in got.candidates if c.kind != "transformer"]
    reasons = [x for x in got.left_out if "transformer" not in x.id]
    assert len(named) + len(reasons) == free
    assert set(got.members) == {c.id for c in got.candidates}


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
    peak = n.get_switchable_as_dense("Load", "p_set").sum(axis=1).max()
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
