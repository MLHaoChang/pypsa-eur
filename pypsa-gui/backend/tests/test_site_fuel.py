# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-43 part 2: the entered fuel tank reaches the outage simulation."""

from __future__ import annotations

import json
import pathlib
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from project_templates import eh_templates as T  # noqa: N812
from services.adequacy import fuel_source as FS  # noqa: N812
from services.adequacy import fuel_tank, mc, site_fuel
from services.adequacy.copt import CoptUnit, must_take_generators
from services.adequacy.link_supply import assemble_fleet, loop_scope
from services.pypsa_service import PyPSAService


MICROGRID = pathlib.Path(T.__file__).parent / "eh_microgrid" / "island_config.json"


def _project(tmp_path, **fields):
    """The microgrid's island requirements with ``fields``: ``(value, source)``,
    or None to leave one out."""
    island = json.loads(MICROGRID.read_text())
    for f, said in fields.items():
        island["requirements"].pop(f, None)
        if said:
            island["requirements"][f] = {"value": said[0], "source": said[1]}
    (tmp_path / "island_config.json").write_text(json.dumps(island))
    return tmp_path


def _site(carrier="diesel", tie=20.0, eta=0.4):
    """The microgrid template with its sea cable at ``tie`` MW."""
    n = T.BUILDERS["eh_microgrid"]()
    n.links.loc["subsea_tie", ["p_nom", "p_max_pu"]] = tie, float(tie > 0)
    gensets = n.generators.index[n.generators.index.str.startswith("diesel_")]
    n.generators.loc[gensets, ["carrier", "efficiency"]] = carrier, eta
    return n


def _applied(n, project):
    ctx = SimpleNamespace(storage_dir=project)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(PyPSAService, "solve_target_context", classmethod(lambda cls: ctx))
        inputs = assemble_fleet(n, loop_scope(n))
    return inputs, inputs.fuel_why


OWN = "datasheet"


def test_the_entered_tank_is_simulated(tmp_path):
    n = _site(tie=2.0)
    project = _project(
        tmp_path, fuel_tank_mwh=(100.0, OWN), fuel_delivery_h=(48.0, OWN)
    )
    inputs, why = _applied(n, project)
    assert not why
    tank = inputs.tank
    assert (tank.fuel_mwh, tank.delivery_h) == (100.0, 48.0)
    assert tank.units == (("diesel_1", 0.4), ("diesel_2", 0.4), ("diesel_3", 0.4))
    assert not (tank.size_assumed or tank.delivery_assumed)
    assert fuel_tank.endless(inputs) == []
    endless = _applied(n, None)[0]
    a, b = (mc.simulate(x, draws=300, seed=1)[0].mean() for x in (endless, inputs))
    assert b > a


def test_with_a_grid_connection_a_delivery_takes_72_hours_until_one_is_entered(
    tmp_path,
):
    project = _project(tmp_path, fuel_tank_mwh=(100.0, OWN))
    tank = _applied(_site(), project)[0].tank
    assert (tank.delivery_h, tank.delivery_assumed, tank.size_assumed) == (
        72.0,
        True,
        False,
    )
    # The microgrid's cable is not built, so a delivery time has to be entered.
    inputs, why = _applied(_site(tie=0.0), project)
    assert (inputs.tank, why) == (None, site_fuel.NO_DELIVERY)
    assert fuel_tank.endless(inputs)


def test_a_connection_that_comes_later_leaves_the_years_before_it_off_the_grid():
    links = SimpleNamespace(
        import_firm_mw=None,
        import_units=[
            CoptUnit("link:tie", 20.0, 0.01, capacity_series=np.repeat([0.0, 20.0], 24))
        ],
    )
    assert not site_fuel.connected(links, ((2027, 0, 24), (2030, 24, 48)))
    assert site_fuel.connected(links, ((2030, 24, 48),))
    firm = SimpleNamespace(import_units=[], import_firm_mw=np.repeat([5.0, 0.0], 24))
    assert site_fuel.connected(firm, ((2027, 0, 24),))
    assert not site_fuel.connected(firm, ((2027, 0, 24), (2030, 24, 48)))


def test_a_genset_that_never_fails_can_still_run_out_of_fuel(tmp_path):
    # 10 MW always on one diesel without outage data: 48 h of fuel every 72 h.
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=168, freq="h"))
    n.snapshot_weightings.loc[:, :] = 8736 / 168
    n.add("Bus", "hub", carrier="AC")
    n.add("Load", "l", bus="hub", p_set=10.0)
    n.add("Generator", "d", bus="hub", carrier="diesel", p_nom=10.0, efficiency=0.4)
    assert must_take_generators(n) == ["d"]
    project = _project(
        tmp_path, fuel_tank_mwh=(1200.0, OWN), fuel_delivery_h=(72.0, OWN)
    )
    inputs, why = _applied(n, project)
    assert not why and fuel_tank.endless(inputs) == []
    [unit] = inputs.units
    assert (unit.name, unit.q) == ("d", 0.0)
    hours = mc.simulate(inputs, draws=2000, seed=1)[0].mean()
    assert hours == pytest.approx(8736 / 3, rel=0.02)


def test_only_the_gensets_on_the_tank_burn_from_it(tmp_path):
    n = _site()
    n.generators.loc["diesel_2", "carrier"] = "gas"
    # Fuel that comes within the hour comes at the end of it.
    project = _project(tmp_path, fuel_tank_mwh=(100.0, OWN), fuel_delivery_h=(0.5, OWN))
    inputs, _ = _applied(n, project)
    assert [g for g, _ in inputs.tank.units] == ["diesel_1", "diesel_3"]
    assert fuel_tank.endless(inputs) == ["diesel_2"]
    assert inputs.tank.delivery_h == 1.0


def test_a_genset_drawn_for_the_tank_is_no_longer_netted_out_of_the_load(tmp_path):
    n = _site()
    n.generators.loc["diesel_2", ["outage_rate_value", "outage_rate_basis"]] = (
        np.nan,
        "",
    )
    n.generators.loc["diesel_2", "carrier"] = "diesel"
    assert "diesel_2" in must_take_generators(n)
    project = _project(tmp_path, fuel_tank_mwh=(100.0, OWN))
    ctx = SimpleNamespace(storage_dir=project)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(PyPSAService, "solve_target_context", classmethod(lambda cls: ctx))
        inputs = assemble_fleet(n, loop_scope(n), vre_assets=["diesel_2"])
    assert "diesel_2" in [u.name for u in inputs.units]
    assert "diesel_2" not in inputs.vre_profiles


@pytest.mark.parametrize("built", [0.0, 6.0])
def test_an_assumed_tank_holds_72_h_at_full_power_of_every_genset_on_it(
    tmp_path, built
):
    """GK A2: also of the gensets the plan adds; an entered size stays as it is."""
    n = _site()
    gensets = ["diesel_1", "diesel_2", "diesel_3"]
    n.generators.loc[gensets, "p_nom"] = [2.0, 2.0, 2.0 + built]
    inputs, _ = _applied(n, _project(tmp_path))
    mwh = 72.0 * (6.0 + built) / 0.4
    assert inputs.tank.size_assumed
    assert inputs.tank.fuel_mwh == pytest.approx(mwh)
    assert "at full power" in fuel_tank.with_fuel("", inputs)
    # What it holds, it holds for any delivery that takes no longer.
    assert fuel_tank.lasts(inputs)
    own = _applied(n, _project(tmp_path, fuel_tank_mwh=(570.0, OWN)))[0]
    assert own.tank.fuel_mwh == 570.0 and not fuel_tank.lasts(own)
    assert "at full power" not in fuel_tank.with_fuel("", own)


@pytest.mark.parametrize(
    "entered",
    [{"fuel_tank_mwh": (100.0, OWN)}, {"fuel_delivery_h": (2000.0, OWN)}],
)
def test_one_entered_value_that_lets_the_tank_run_empty_shows(tmp_path, entered):
    """Owner, FUEL-TANK-3: with both values assumed the fuel lasts; with one changed it may not, and that counts."""
    n = _site(tie=2.0)
    assumed = _applied(n, _project(tmp_path))[0]
    changed = _applied(n, _project(tmp_path, **entered))[0]
    endless = _applied(n, None)[0]
    a, b, c = (
        mc.simulate(x, draws=300, seed=1)[0].mean() for x in (endless, assumed, changed)
    )
    assert a == b < c


def test_off_the_grid_an_assumed_size_stays_as_it_is(tmp_path):
    project = _project(tmp_path, fuel_delivery_h=(72.0, OWN))
    inputs = _applied(_site(tie=0.0), project)[0]
    assert (inputs.tank.fuel_mwh, inputs.tank.size_assumed) == (570.0, True)
    assert "at full power" not in fuel_tank.with_fuel("", inputs)


def test_a_result_says_that_an_assumed_tank_never_runs_out(tmp_path):
    def said(delivery):
        project = _project(tmp_path, fuel_delivery_h=delivery)
        inputs = _applied(_site(), project)[0]
        return "the fuel never runs out" in fuel_tank.with_fuel("", inputs)

    assert said(None)
    assert not said((72.0, OWN)) and not said((90.0, "assumed"))


def test_a_larger_assumed_size_stays(tmp_path):
    project = _project(tmp_path, fuel_tank_mwh=(9999.0, "assumed"))
    assert _applied(_site(), project)[0].tank.fuel_mwh == 9999.0


def test_without_a_size_the_fuel_stays_endless(tmp_path):
    inputs, why = _applied(_site(), _project(tmp_path, fuel_tank_mwh=None))
    assert (inputs.tank, why) == (None, site_fuel.NO_SIZE)
    assert fuel_tank.endless(inputs)


def test_a_project_without_island_requirements_says_nothing_of_a_tank(tmp_path):
    for project in (None, tmp_path):
        inputs, why = _applied(_site(), project)
        assert (inputs.tank, why) == (None, "")


def test_gas_engines_are_not_on_the_tank(tmp_path):
    project = _project(tmp_path, fuel_tank_mwh=(100.0, OWN))
    inputs, why = _applied(_site("gas"), project)
    assert (inputs.tank, why) == (None, "")
    assert fuel_tank.endless(inputs) == ["diesel_1", "diesel_2", "diesel_3"]


def test_an_efficiency_nobody_entered_is_the_default_one(tmp_path):
    project = _project(tmp_path, fuel_tank_mwh=(100.0, OWN))
    tank = _applied(_site(eta=1.0), project)[0].tank
    assert {eta for _, eta in tank.units} == {FS.default_efficiency()}


def test_a_broken_file_is_not_a_missing_tank(tmp_path):
    from services.adequacy.island_config import ContractError

    (tmp_path / "island_config.json").write_text("{")
    with pytest.raises(ContractError):
        _applied(_site(), tmp_path)


def test_a_loop_that_met_its_goal_without_a_tank_is_no_evidence():

    from services import run_gates

    def reading(status, **fuel):
        loop = {"status": status, "target_lole_h": 3.0, **fuel}
        step = {"engine": "r1", "status": "done", "result": {"loop": loop}}
        env = SimpleNamespace(task={"steps": [step]}, project_dir=None)
        return run_gates._loop_converged(env, {"id": "r1"})

    none = {"fuel": {"why_not": site_fuel.NO_SIZE}}
    got = reading("met", **none)
    assert isinstance(got, run_gates.NoEvidence)
    assert got.value == "fuel_not_checked"
    assert got.reason == (
        "Not decided: the goal is met only if the fuel lasts through every outage. Enter “Fuel tank "
        "on site” and “Time until a fuel delivery” in the backup requirements to have it checked."
    )
    off_grid = reading("met", fuel={"why_not": site_fuel.NO_DELIVERY}).reason
    assert "Fuel tank on site" not in off_grid and "fuel delivery”" in off_grid
    assert reading("met", fuel={"tank_mwh": 570.0}).value is True
    assert reading("met").value is True
    assert reading("unreachable", **none).value is False


@pytest.mark.parametrize("hours, on_the_tank", [(12.0, True), (1.0, False)])
def test_the_simulation_s_own_missed_goal_names_the_assumed_tank(
    client, install_network, monkeypatch, hours, on_the_tank
):
    from tests.test_adequacy_mc_endpoint import _network, _poll, _set_goal

    n = _network()  # 24 h; short for about 4.6 h with endless fuel
    n.generators["carrier"], n.generators["efficiency"] = "diesel", 0.4
    install_network(n)
    said = {"fuel_tank_mwh": (100.0, False), "fuel_delivery_h": (72.0, True)}
    monkeypatch.setattr(site_fuel, "entered", lambda project_dir: said)
    _set_goal(target_lole_h=hours * 365.0)
    r = client.post(
        "/api/results/mc", json={"draws": 200, "seed": 7, "cov_target": 1.0}
    )
    assert r.status_code == 200, r.text
    result = _poll(client)["result"]
    assert result["metrics"]["lole_hours"] > 20.0
    assert result["goal"]["verdict"] == "miss"
    held = "Enter how long a delivery takes" in result["goal"].get("held", "")
    assert held == on_the_tank


@pytest.mark.parametrize("loop", ["coupling", "margin"])
@pytest.mark.parametrize(
    "said", [{}, {"fuel_tank_mwh": (100.0, True), "fuel_delivery_h": (72.0, False)}]
)
def test_the_loops_record_the_tank_they_followed(
    client, install_network, monkeypatch, loop, said
):
    from importlib import import_module

    where = {
        "coupling": "test_adequacy_coupling_endpoint",
        "margin": "test_adequacy_margin_loop",
    }
    L = import_module(f"tests.{where[loop]}")  # noqa: N806
    met = (
        {"lole_seq": [0.5]}
        if loop == "coupling"
        else {"firm_base": 130.0, "lole_fn": lambda m: 0.2}
    )
    n = L._network()
    n.generators["carrier"], n.generators["efficiency"] = "diesel", 0.4
    monkeypatch.setattr(site_fuel, "entered", lambda project_dir: said)
    L._install_stubs(monkeypatch, L._Stubs(**met))
    L._setup(
        client,
        install_network,
        n,
        **({"reserve_margin": 0.10} if loop == "margin" else {}),
    )
    r = client.post(
        L.LOOP_URL,
        json={"target_lole_h": 1.0, "draws": L.DRAWS, "seed": L.SEED, "max_solves": 2},
    )
    assert r.status_code == 200, r.text
    fuel = L._poll(client)["fuel"]
    if said:
        assert (fuel["tank_mwh"], fuel["tank_assumed"], fuel["delivery_h"]) == (
            100.0,
            True,
            72.0,
        )
    else:
        assert fuel == {"why_not": site_fuel.NO_SIZE}


def test_the_study_says_that_fuel_may_run_out_only_where_it_is_endless(monkeypatch):
    from tests.test_adequacy_hub_parts import _held, _night_shift

    n = _night_shift(20.0)
    n.generators["carrier"] = "diesel"
    words = "or more if the fuel runs out during an outage"
    assert words in _held(n)[2]
    monkeypatch.setattr(fuel_tank, "endless", lambda inputs: [])
    assert words not in _held(n)[2]


def test_the_default_heat_rate_is_the_one_of_the_load_spec():
    from models.flex_archetypes import GensetSpec
    from services.adequacy.fuel_source import GENSET_HEAT_RATE

    field = GensetSpec.model_fields["heat_rate_mwh_fuel_per_mwh_el"]
    assert GENSET_HEAT_RATE == field.default
