# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E5-31: from defaults pack 2026-12-25 the gas genset is a gas engine (Danish catalogue, sheet 51). Until then it carried
the open-cycle gas turbine's values (sheet 52), which ``scgt`` keeps. The templates' gas price stays what it was."""

from __future__ import annotations

import json
import pathlib

import pytest
from project_templates import eh_site, eh_templates
from services.library.defaults_pack import loader
from services.library.defaults_pack.loader import load_defaults_pack

NEW, PREV = "2026-12-25", "2026-12-24"
HASHES = (
    pathlib.Path(__file__).parent / "fixtures" / "defaults_pack" / "pack_hashes.json"
)
PARAMETERS = ("overnight", "fom_share", "lifetime", "efficiency")
#: 2015 EUR to 2025 EUR, technology-data v0.14.0.
FACTOR = 1469.3834 / 1100
#: EUR/kW, 2015 EUR.
RANGE = (443, 616)


def before_the_engine(monkeypatch, *modules):
    """The templates with the gas genset they had until E5-31: the turbine's row and 165 EUR/MWh typed. A digest
    pinned before returns to its old value under it, so E5-31 moved nothing else.
    ``modules``: the test's own copy of ``eh_templates``, when it imports one by its bare name."""
    for m in (eh_templates, *modules):
        monkeypatch.setattr(m, "TEMPLATE_PACK_VERSION", "2026-12-07")
        monkeypatch.setattr(m, "genset_marginal_cost", lambda load_spec=None: 165.0)
        monkeypatch.setattr(m, "_genset_vom", lambda: 0.0)  # that pack has no such row


def _files(version):
    root = loader.version_dir(version)
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file()
    }


def _values(version, technology):
    pack = load_defaults_pack(version)
    return [pack.value(f"{technology}.investment.{p}").value for p in PARAMETERS]


def test_the_new_version_is_pinned_and_follows_the_previous_one():
    pins = json.loads(HASHES.read_text())["generic_defaults"]
    versions = loader.available_versions()
    assert versions[versions.index(PREV) + 1] == NEW
    assert load_defaults_pack(NEW).hash == pins[NEW]
    assert load_defaults_pack(PREV).hash == pins[PREV]


def test_only_the_gas_genset_rows_changed():
    old, new = _files(PREV), _files(NEW)
    assert old.keys() == new.keys()
    assert {k for k in old if old[k] != new[k]} == {"manifest.json", "values.csv"}
    a, b = (f["values.csv"].decode().split("\n") for f in (old, new))
    keys = [f"gas-genset.investment.{p}" for p in (*PARAMETERS, "vom")]
    assert [line.split(",")[0] for line in b if line not in a] == keys
    assert [line for line in b if line.split(",")[0] not in keys] == [
        line for line in a if line.split(",")[0] not in keys
    ]


def test_the_values_are_the_engine_sheets():
    # Sheet 51, 2030: 0.474 M EUR/MW, 6,250 EUR/MW a year, 25 years, 48 % annual average, in 2015 EUR.
    overnight, fom, life, efficiency = _values(NEW, "gas-genset")
    assert (
        overnight == pytest.approx(474e3 * FACTOR) == pytest.approx(633_170.7, abs=0.1)
    )
    assert overnight * fom == pytest.approx(6250 * FACTOR, rel=1e-4)
    assert (life, efficiency) == (25.0, 0.48)
    # 6 EUR/MWh of electricity.
    assert load_defaults_pack(NEW).value(
        "gas-genset.investment.vom"
    ).value == pytest.approx(6 * FACTOR, abs=1e-4)
    rows = {r.key: r for r in load_defaults_pack(NEW).cost_values}
    # The sheet's own range of the upkeep: 2.6 to 8.5 EUR/MWh.
    vom = rows["gas-genset.investment.vom"]
    assert (vom.range.low, vom.range.high) == pytest.approx(
        (2.6 * FACTOR, 8.5 * FACTOR), abs=1e-4
    )
    assert "315 g of methane" in rows["gas-genset.investment.efficiency"].note
    rows = [rows[f"gas-genset.investment.{p}"] for p in PARAMETERS]
    # Note L: 0.443 to 0.616 M EUR/MW observed.
    assert (rows[0].range.low, rows[0].range.high) == pytest.approx(
        (RANGE[0] * 1e3 * FACTOR, RANGE[1] * 1e3 * FACTOR), rel=1e-6
    )
    assert all("51 Natural Gas Engine Plant" in r.source for r in rows)


def test_the_turbine_keeps_its_values():
    assert _values(NEW, "scgt") == _values(PREV, "scgt") == _values(PREV, "gas-genset")


def test_every_gas_unit_burns_gas_at_the_price_from_before():
    # The gensets were typed at 165 EUR/MWh_el and priced as a turbine of 41 %.
    gas = 165 * 0.41
    assert eh_templates.ccgt_fuel_price() == pytest.approx(gas) == pytest.approx(67.65)
    assert eh_templates.genset_marginal_cost() == pytest.approx(
        gas / 0.48 + 6 * FACTOR, abs=1e-4
    )
    assert eh_templates.genset_marginal_cost() == pytest.approx(148.95, abs=0.01)


@pytest.mark.parametrize("name", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_data_centres_gensets_run_at_the_gas_price(name):
    g = eh_templates.BUILDERS[name]().generators
    gas = g[g.carrier == "gas"]
    assert len(gas) and (
        (gas.marginal_cost - 8.0148) * gas.efficiency
    ).tolist() == pytest.approx([67.65] * len(gas), abs=1e-3)


@pytest.mark.parametrize("name", ["eh_datacenter", "eh_datacenter_staged"])
def test_a_typed_heat_rate_prices_every_genset_of_the_data_centres(name):
    from models.flex_archetypes import DataCentreLoadSpec

    spec = DataCentreLoadSpec.model_validate(
        {
            **eh_templates.dc_load_preset(name),
            "gensets": [{"fuel": "gas", "heat_rate_mwh_fuel_per_mwh_el": 2.5}],
        }
    )
    g = eh_templates.BUILDERS[name](load_spec=spec).generators
    gas = g[g.carrier == "gas"]
    # 67.65 x 2.5 + 8.0148 of upkeep, for the existing gensets and the new ones of every stage.
    assert gas.p_nom_extendable.any() and not gas.p_nom_extendable.all()
    assert gas.marginal_cost.tolist() == pytest.approx([177.1398] * len(gas), abs=1e-3)


def test_a_sites_gas_gensets_cost_the_same_as_the_data_centres():
    n = eh_site.build_eh_site({"site_type": "industrial"})
    gas = n.generators[n.generators.carrier == "gas"]
    assert len(gas) and gas.marginal_cost.tolist() == pytest.approx(
        [148.9523] * len(gas)
    )


def _typed(heat_rate):
    raw = {"gensets": [{"heat_rate_mwh_fuel_per_mwh_el": heat_rate}]}
    return eh_templates.dc_load_spec("eh_datacenter", raw)


def test_a_typed_heat_rate_moves_the_running_cost_with_the_co2():
    n = eh_templates.build_eh_datacenter(load_spec=_typed(2.5))
    gas = n.generators[n.generators.carrier == "gas"]
    assert gas.efficiency.tolist() == pytest.approx([0.4] * 5)
    assert gas.marginal_cost.tolist() == pytest.approx([67.65 * 2.5 + 8.0148] * 5)


@pytest.mark.parametrize("name", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_gas_price_is_shown_as_assumed(name):
    def row(load_spec=None):
        (r,) = [
            r
            for r in eh_templates.template_meta(name, load_spec=load_spec)["ledger"]
            if r["item"] == "gas price"
        ]
        return r

    r = row()
    assert (
        r["source"] == "assumed"
        and r["value"].startswith("67.65 EUR/MWh of gas")
        and "149 EUR/MWh of electricity" in r["value"]
    )
    for said in (
        "Not a published price",
        "To use your own contract price, divide it by the efficiency",
        "48 % efficiency of a new gas engine",
        "the existing gensets too",
        "8.01 EUR/MWh of variable upkeep",
        "on the higher heating value, multiply the price by 1.11 first",
    ):
        assert said in r["note"]
    typed = row(_typed(2.5))
    assert "177.1" in typed["value"] and "the heat rate you entered" in typed["note"]
    assert "existing gensets" not in typed["note"]


@pytest.mark.parametrize("name", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_methane_left_out_of_the_co2_is_said(name):
    def row(load_spec=None):
        ledger = eh_templates.template_meta(name, load_spec=load_spec)["ledger"]
        (r,) = [r for r in ledger if r["item"] == "methane of the gas gensets"]
        return r

    # 315 g/GJ x 3.6 GJ/MWh x 28 = 31.752 kg per MWh of gas; at 48 %: 66.15 kg, beside 200 / 0.48 = 416.7 kg of CO2.
    r = row()
    assert r["source"] == "assumed"
    assert r["value"].startswith("not counted: about 66 kg of CO2-equivalent")
    assert "about 417 kg" in r["note"] and "about 483 kg" in r["note"]
    # The turbine: 200 / 0.41 = 487.8 kg.
    assert "about 488 kg" in r["note"]
    # At a typed heat rate of 2.5: 79.4 kg beside 500 kg.
    typed = row(_typed(2.5))
    assert "about 79 kg" in typed["value"] and "about 579 kg" in typed["note"]
    n = eh_templates.BUILDERS[name]()
    assert n.carriers.co2_emissions["gas"] == eh_templates.GAS_CO2_T_PER_MWH


def test_only_a_site_with_gas_gensets_shows_the_gas_price():
    def items(params):
        p = eh_site.site_params(params)
        return {r["item"]: r for r in eh_site.template_meta(p)["ledger"]}

    gas = items({"site_type": "industrial"})
    assert "gas price" in gas and "diesel running cost" not in gas
    assert "methane of the gas gensets" in gas
    # A site offers no turbine and no combined cycle, so nothing is said about them.
    assert "gas turbine or" not in gas["gas price"]["note"]
    assert gas["gas price"]["note"].endswith("of variable upkeep.")
    diesel = items({"site_type": "hospital"})
    assert "gas price" not in diesel
    assert (
        "260 EUR/MWh of electricity (fuel and variable upkeep)"
        in diesel["diesel running cost"]["value"]
    )


def test_the_backup_study_says_that_the_variable_upkeep_is_left_out():
    from services.adequacy.dc_backup import COST_NOTES

    assert any("variable upkeep per MWh is not charged" in x for x in COST_NOTES)


def test_no_regional_pack_rests_on_an_engine_while_its_gas_genset_is_a_turbine():
    """E5-32: the British, Canadian and American ``gas-genset`` rows are simple-cycle turbines and take their efficiency
    from the European base. A base with the engine's 48 % would put it on a turbine's price."""
    turbines = set()
    for root in loader.version_dir(NEW).parent.glob("*+*"):
        if any(
            r.startswith("gas-genset.")
            for r in (root / "values.csv").read_text().split("\n")
        ):
            turbines.add(root.name.split("+")[1])
            base = json.loads((root / "manifest.json").read_text())["base_version"]
            assert base < NEW, (
                f"{root.name}: give its gas-genset an engine's values first (E5-32)"
            )
    assert turbines == {"ca_federal", "uk", "us_federal"}


def test_the_templates_other_technologies_cost_what_they_did():
    """The templates' pin moved from 2026-12-07. Turbine, combined cycle, fuel cells, batteries and the rest keep every
    value; only the gas genset and the campus transformers' prices differ."""
    old, new = (
        {r.key: r.value for r in load_defaults_pack(v).cost_values}
        for v in ("2026-12-07", NEW)
    )
    assert (
        {
            "scgt.investment.efficiency",
            "ccgt.investment.efficiency",
            "sofc.stack.overnight",
        }
        <= old.keys()
        <= new.keys()
    )
    assert {
        k for k in old if old[k] != new[k] and not k.startswith("transformer.")
    } == {
        f"gas-genset.investment.{p}"
        for p in PARAMETERS
        if p != "lifetime"  # 25 years for both
    }


def test_the_efficiency_row_says_whether_it_moves_the_running_cost():
    gas = eh_templates.genset_efficiency_row("gas-genset")
    diesel = eh_templates.genset_efficiency_row("diesel-genset")
    assert gas["value"].startswith("48%")
    assert gas["note"].endswith(
        "sets their fuel use and CO2, and their running cost with the gas price"
    )
    assert diesel["note"].endswith(
        "not their running cost, which is given per MWh of electricity"
    )
