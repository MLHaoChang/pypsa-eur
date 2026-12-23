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
HASHES = pathlib.Path(__file__).parent / "fixtures" / "defaults_pack" / "pack_hashes.json"
PARAMETERS = ("overnight", "fom_share", "lifetime", "efficiency")
#: 2015 EUR to 2025 EUR, technology-data v0.14.0.
FACTOR = 1469.3834 / 1100
#: EUR/kW, 2015 EUR.
RANGE = (443, 616)


def _files(version):
    root = loader.version_dir(version)
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _values(version, technology):
    pack = load_defaults_pack(version)
    return [pack.value(f"{technology}.investment.{p}").value for p in PARAMETERS]


def test_the_new_version_is_pinned_and_follows_the_previous_one():
    pins = json.loads(HASHES.read_text())["generic_defaults"]
    versions = loader.available_versions()
    assert versions[versions.index(PREV) + 1] == NEW
    assert load_defaults_pack(NEW).hash == pins[NEW]
    assert load_defaults_pack(PREV).hash == pins[PREV]


def test_only_the_four_gas_genset_rows_changed():
    old, new = _files(PREV), _files(NEW)
    assert old.keys() == new.keys()
    assert {k for k in old if old[k] != new[k]} == {"manifest.json", "values.csv"}
    a, b = (f["values.csv"].decode().split("\n") for f in (old, new))
    assert len(a) == len(b)
    changed = [y.split(",")[0] for x, y in zip(a, b) if x != y]
    assert changed == [f"gas-genset.investment.{p}" for p in PARAMETERS]


def test_the_values_are_the_engine_sheets():
    # Sheet 51, 2030: 0.474 M EUR/MW, 6,250 EUR/MW a year, 25 years, 48 % annual average, in 2015 EUR.
    overnight, fom, life, efficiency = _values(NEW, "gas-genset")
    assert overnight == pytest.approx(474e3 * FACTOR) == pytest.approx(633_170.7, abs=0.1)
    assert overnight * fom == pytest.approx(6250 * FACTOR, rel=1e-4)
    assert (life, efficiency) == (25.0, 0.48)
    rows = {r.key: r for r in load_defaults_pack(NEW).cost_values}
    rows = [rows[f"gas-genset.investment.{p}"] for p in PARAMETERS]
    # Note L: 0.443 to 0.616 M EUR/MW observed.
    assert (rows[0].range.low, rows[0].range.high) == pytest.approx((RANGE[0] * 1e3 * FACTOR, RANGE[1] * 1e3 * FACTOR), rel=1e-6)
    assert all("51 Natural Gas Engine Plant" in r.source for r in rows)


def test_the_turbine_keeps_its_values():
    assert _values(NEW, "scgt") == _values(PREV, "scgt") == _values(PREV, "gas-genset")


def test_every_gas_unit_burns_gas_at_the_price_from_before():
    # The gensets were typed at 165 EUR/MWh_el and priced as a turbine of 41 %.
    gas = 165 * 0.41
    assert eh_templates.ccgt_fuel_price() == pytest.approx(gas) == pytest.approx(67.65)
    assert eh_templates.genset_marginal_cost() == pytest.approx(gas / 0.48) == pytest.approx(140.9375)


@pytest.mark.parametrize("name", ["eh_datacenter", "eh_datacenter_staged"])
def test_the_data_centres_gensets_run_at_the_gas_price(name):
    g = eh_templates.BUILDERS[name]().generators
    gas = g[g.carrier == "gas"]
    assert len(gas) and (gas.marginal_cost * gas.efficiency).tolist() == pytest.approx([67.65] * len(gas))


def test_a_sites_gas_gensets_cost_the_same_as_the_data_centres():
    n = eh_site.build_eh_site({"site_type": "industrial"})
    gas = n.generators[n.generators.carrier == "gas"]
    assert len(gas) and gas.marginal_cost.tolist() == pytest.approx([140.9375] * len(gas))
