"""Fixture-level checks for a one-day port and truck depot."""

import json
from pathlib import Path

import pytest

from tests import new_template_parts as parts

FIXTURES = Path(__file__).with_name("fixtures") / "new_templates"
PORT = "port_shore_power"
TRUCKS = "truck_charging"


def _parts(site):
    return parts.read(FIXTURES / f"{site}.json")


def _solve(site, *, size_battery):
    inputs = _parts(site)
    grid, solar = inputs["sources"]
    solar["p_nom_mw"] = 0
    if not size_battery:
        grid["p_nom_mw"] = 10
        battery = inputs["stores"][0]
        del battery["sizable"]
        battery["e_nom_mwh"] = 0

    network = parts.network(inputs)
    assert len(network.snapshots) == 24
    assert len(network.buses) <= 6
    assert not network.generators.p_nom_extendable.any()
    assert not network.links.p_nom_extendable.any()
    assert network.stores.e_nom_extendable.to_list() == [size_battery]
    assert network.optimize(solver_name="highs", solver_options={"threads": 1}) == (
        "ok",
        "optimal",
    )
    return network


@pytest.mark.live_solve
@pytest.mark.parametrize("site,cost", [(PORT, 3300), (TRUCKS, 3100)])
def test_grid_only_day(site, cost):
    """Port: methanol 0.25 MW / (0.5 * 0.5) = 1 MW at the grid.
    The grid supplies that for 24 h, plus berth 1 at 2 MW for 3 h and
    berth 2 at 1 MW for 3 h: (24 + 6 + 3) MWh * 100 EUR/MWh = 3,300 EUR.

    Trucks: twenty 0.1 MW chargers give 2 MW peak. The 4 night and 3 noon
    peak hours use 2 MW, the other 17 h use 1 MW:
    (7 * 2 + 17 * 1) MWh * 100 EUR/MWh = 3,100 EUR.
    """
    network = _solve(site, size_battery=False)
    assert network.objective == pytest.approx(cost, abs=1e-4, rel=0)
    assert network.generators_t.p["grid"].sum() == pytest.approx(cost / 100)


@pytest.mark.live_solve
@pytest.mark.parametrize(
    "site,limit,energy",
    [(PORT, 2, 4 / 0.9), (TRUCKS, 1.5, 2 / 0.9)],
)
def test_smallest_battery_for_grid_limit(site, limit, energy):
    """The round-trip 0.81 is 0.9 on charge times 0.9 on discharge.

    Port: at 07:00–09:00 gross draw is 3, 3, 4 MW against 2 MW.
    Consecutive deficits of 1, 1, 2 MWh require 4/0.9 MWh in the store.
    Before 07:00, 1 MW headroom for 7 h can store 7*0.9 MWh.

    Trucks: the 1.5 MW grid misses 0.5 MW for 4 night hours and 3 noon
    hours. The night block needs 2/0.9 MWh, the noon block 1.5/0.9 MWh.
    Between blocks, 8 h at 0.5 MW can store 4*0.9 MWh. After noon,
    9 h at 0.5 MW can store 4.5*0.9 MWh before the next night. Thus the
    blocks need not add, and the night block sets the cyclic capacity.
    """
    network = _solve(site, size_battery=True)
    assert network.stores.at["battery", "e_nom_opt"] == pytest.approx(
        energy, abs=1e-4, rel=0
    )
    assert network.generators_t.p["grid"].max() == pytest.approx(limit)


@pytest.mark.parametrize("site,count", [(PORT, 121), (TRUCKS, 67)])
def test_placeholder_figures_are_allowed_and_counted(site, count):
    figures = _parts(site)["figures"]
    task = 69 if site == PORT else 71
    placeholders = [f for f in figures.values() if f["status"] == "placeholder"]
    assert len(placeholders) == count
    assert {f["source"] for f in placeholders} == {f"to be sourced in task {task}"}


def _read_change(tmp_path, change, *, site=PORT):
    original = json.loads((FIXTURES / f"{site}.json").read_text(encoding="utf-8"))
    change(original)
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(original))
    return parts.read(path)


@pytest.mark.parametrize("hours", [23, 25])
def test_shape_must_have_24_hours(tmp_path, hours):
    def change(data):
        data["loads"][0]["shape"] = [0] * hours

    with pytest.raises(ValueError, match=r"berth_1.*24"):
        _read_change(tmp_path, change)


@pytest.mark.parametrize("share", [-0.1, 1.1])
def test_shape_shares_must_be_in_unit_interval(tmp_path, share):
    def change(data):
        data["loads"][0]["shape"][0] = share

    with pytest.raises(ValueError, match=r"berth_1.*\[0, 1\]"):
        _read_change(tmp_path, change)


def test_reject_fixed_and_sizable_capacity(tmp_path):
    def change(data):
        data["sources"][0]["sizable"] = True

    with pytest.raises(ValueError, match=r"grid.*p_nom_mw.*sizable"):
        _read_change(tmp_path, change)


def test_reject_link_to_unknown_bus(tmp_path):
    def change(data):
        data["links"][0]["to"] = "missing"

    with pytest.raises(ValueError, match=r"electrolyser.*missing"):
        _read_change(tmp_path, change)


def test_reject_number_without_figure_by_name(tmp_path):
    def change(data):
        del data["figures"]["loads[0].shape[0]"]

    with pytest.raises(ValueError, match=r"loads\[0\]\.shape\[0\]"):
        _read_change(tmp_path, change)


@pytest.mark.parametrize(
    "field,value",
    [
        ("charger_count", 19),
        ("charger_power_mw", 0.05),
        ("charger_count", None),
        ("charger_power_mw", None),
    ],
)
def test_charger_peak_matches_count_times_unit_power(tmp_path, field, value):
    def change(data):
        if value is None:
            del data["loads"][0][field]
        else:
            data["loads"][0][field] = value

    with pytest.raises(ValueError, match=r"chargers.*charger_count.*charger_power_mw"):
        _read_change(tmp_path, change, site=TRUCKS)


@pytest.mark.parametrize("field", ["charger_count", "charger_power_mw"])
def test_charger_inputs_require_figures(tmp_path, field):
    key = f"loads[0].{field}"

    def change(data):
        del data["figures"][key]

    with pytest.raises(ValueError, match=field):
        _read_change(tmp_path, change, site=TRUCKS)
