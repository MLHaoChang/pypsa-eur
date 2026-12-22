"""
Load shape (site commercial UX A2): heatmaps, a week, monthly and annual energy.

Worked by hand on small networks, then run on the three Energy Hub templates
the owner reads. A group the network does not model, or the run cannot
establish, is never a zero.
"""
from __future__ import annotations

import logging
import pathlib
import sys

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy.energization import apply_energization, wrap_lp
from services.results.load_shape import _limit_words, at_import_limit, import_limit, load_shape
from tests.golden import fixture as gf

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "project_templates"))
import eh_templates as T  # noqa: E402

TEMPLATES = ["eh_datacenter", "eh_h2_hub", "eh_microgrid"]


def _solve(n):
    logging.disable(logging.CRITICAL)
    try:
        status, cond = n.optimize(solver_name="highs")
    finally:
        logging.disable(logging.NOTSET)
    assert (status, cond) == ("ok", "optimal")
    return n


def _site(snapshots, load, pv_profile, *, step_hours=1.0, weight=None):
    """Grid + PV + battery serving one load: grid import, solar, export, excess."""
    n = pypsa.Network()
    n.set_snapshots(snapshots)
    w = step_hours if weight is None else weight
    n.snapshot_weightings.loc[:, :] = w
    n.snapshot_weightings["stores"] = step_hours
    n.add("Bus", "site")
    n.add("Bus", "grid")
    n.add("Carrier", ["solar", "grid", "battery"])
    n.add("Generator", "pv", bus="site", carrier="solar", p_nom=10, p_max_pu=pv_profile, marginal_cost=0)
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=100, p_min_pu=-1, marginal_cost=50)
    n.add("Link", "tie", bus0="grid", bus1="site", p_nom=8, p_min_pu=-1, efficiency=1.0)
    n.add("StorageUnit", "bat", bus="site", carrier="battery", p_nom=2, max_hours=2,
          cyclic_state_of_charge=True)
    n.add("Load", "demand", bus="site", p_set=load)
    return n


def _week_net():
    idx = pd.date_range("2030-03-04", periods=24 * 7, freq="h")           # a Monday
    hour = idx.hour.to_numpy()
    pv = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, 1)
    return _solve(_site(idx, 3.0 + 2.0 * (hour >= 18), pv))


def test_heatmap_cells_are_the_mean_mw_at_that_weekday_and_hour():
    n = _week_net()
    p = load_shape(n)
    assert p["status"] == "ok"
    grid = p["heatmaps"]["import"]
    assert grid["status"] == "ok"
    imp = n.generators_t.p["grid_supply"].clip(lower=0)
    idx = imp.index
    for d, h in [(0, 20), (3, 7), (6, 23)]:
        want = float(imp[(idx.dayofweek == d) & (idx.hour == h)].mean())
        assert grid["mean_mw"][d][h] == pytest.approx(want, abs=1e-3)
        assert grid["snapshots"][d][h] == 1
    # an hour no snapshot covers is empty, not 0
    sub = load_shape(n, window=(0, 5))["heatmaps"]["import"]
    assert sub["mean_mw"][0][12] is None and sub["snapshots"][0][12] == 0
    assert sub["mean_mw"][0][2] is not None


def test_export_heatmap_is_what_left_for_the_grid():
    n = _week_net()
    exp = (-n.generators_t.p["grid_supply"].clip(upper=0))
    assert exp.sum() > 0, "the fixture must export"
    got = load_shape(n)["heatmaps"]["export"]["mean_mw"]
    idx = exp.index
    assert got[0][12] == pytest.approx(float(exp[(idx.dayofweek == 0) & (idx.hour == 12)].mean()), abs=1e-3)


def test_week_profile_has_the_groups_the_network_models_and_names_the_rest():
    p = load_shape(_week_net())
    w = p["week"]
    assert w["status"] == "ok" and len(w["index"]) == 168 and w["selected"] == 0
    assert [x["key"] for x in w["weeks"]] == ["2030-W10"]
    assert w["series"]["solar"]["status"] == "ok" and len(w["series"]["solar"]["mw"]) == 168
    assert w["series"]["battery_soc"]["status"] == "ok"
    for k in ("wind", "genset", "ev", "flexible"):
        assert w["series"][k]["status"] == "not_modelled" and "mw" not in w["series"][k]
    # no lost-load capture: unserved cannot be established, so it is not 0
    assert w["series"]["unserved"]["status"] == "unavailable"


def test_unserved_load_and_flagged_intervals_come_from_the_lost_load_capture():
    n = _week_net()
    shed = pd.DataFrame({"demand": np.zeros(len(n.snapshots))}, index=n.snapshots)
    shed.iloc[10, 0] = 1.5
    p = load_shape(n, lost_load={"lost_load_t": shed})
    w = p["week"]
    assert w["series"]["unserved"]["status"] == "ok"
    assert w["series"]["unserved"]["mw"][10] == pytest.approx(1.5)
    assert 10 in w["flagged"] and "unserved load" in w["flag_basis"]


@pytest.mark.parametrize(
    ("schedule", "pu", "words"),
    [(None, 1.0, "grid import at 40 MW connection"),
     (30.0, 1.0, "grid import at the connection's limit of 30 MW, below its size of 40 MW"),
     (50.0, 1.0, "grid import at 40 MW connection"),
     (None, [1.0, 0.5], "grid import at the connection's limit, which varies from 20 to 40 MW this week"),
     ([float("nan"), 10.0], 1.0, "grid import at the connection's limit, which varies from 10 to 40 MW this week")])
def test_the_week_flags_the_hours_at_the_connections_limit(schedule, pu, words):
    """E8-12: the limit is the size times p_max_pu, or the connection schedule where that is lower (`site-import/1`
    counts the same hours: test_site_import_assurance). Hour 0 has room, hour 1 is at whatever the limit is."""
    idx = pd.date_range("2030-03-04", periods=2, freq="h")
    n = pypsa.Network(snapshots=idx)
    n.add("Bus", ["site", "grid"])
    n.add("Carrier", "grid")
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=100, marginal_cost=50)
    n.add("Generator", "own", bus="site", p_nom=100, marginal_cost=90)
    n.add("Link", "tie", bus0="grid", bus1="site", p_nom=40, eh_role="grid_import",
          p_max_pu=pd.Series(pu, index=idx))
    limit = np.fmin(np.broadcast_to(np.nan if schedule is None else schedule, 2), 40.0 * np.broadcast_to(pu, 2))
    n.add("Load", "demand", bus="site", p_set=pd.Series([5.0, 60.0], index=idx))
    if schedule is not None:
        n.links_t["eh_energization_mw"] = pd.DataFrame({"tie": np.broadcast_to(schedule, 2)}, index=idx)
        undo = apply_energization(n)
    _solve(n)
    if schedule is not None:
        undo()
    assert n.links_t.p0["tie"].to_numpy() == pytest.approx([5.0, limit[1]])
    week = load_shape(n)["week"]
    assert week["flagged"] == [1] and week["flag_basis"] == [words]


def test_a_week_is_flagged_against_its_own_hours_limits():
    """The basis names the limit in the week on screen, not the year's."""
    idx = pd.date_range("2030-03-04", periods=24 * 14, freq="h")
    n = _site(idx, 12.0, np.zeros(len(idx)))
    n.links["eh_role"] = "grid_import"
    n.add("Generator", "own", bus="site", p_nom=100, marginal_cost=90)
    n.links_t["eh_energization_mw"] = pd.DataFrame({"tie": np.repeat([3.0, 6.0], 24 * 7)}, index=idx)
    undo = apply_energization(n)
    _solve(n)
    undo()
    size = n.links.at["tie", "p_nom"]
    for week, mw in ((0, 3), (1, 6)):
        w = load_shape(n, week=week)["week"]
        assert w["flag_basis"] == [f"grid import at the connection's limit of {mw} MW, below its size of {size:g} MW"]
        assert len(w["flagged"]) == 24 * 7


def _tie(idx, load, schedule=None, pu=1.0, periods=None, **link):
    """A grid connection of 40 MW into a site with dearer power of its own, solved with its schedule."""
    n = pypsa.Network(snapshots=idx)
    if periods:
        n.investment_periods = periods
    n.add("Bus", ["site", "grid"])
    n.add("Carrier", "grid")
    n.add("Generator", "grid_supply", bus="grid", carrier="grid", p_nom=100, marginal_cost=50)
    n.add("Generator", "own", bus="site", p_nom=100, marginal_cost=90)
    n.add("Link", "tie", bus0="grid", bus1="site", eh_role="grid_import",
          p_max_pu=pd.Series(pu, index=idx), **{"p_nom": 40, **link})
    n.add("Load", "demand", bus="site", p_set=pd.Series(load, index=idx))
    if schedule is not None:
        n.links_t["eh_energization_mw"] = pd.DataFrame({"tie": np.broadcast_to(schedule, len(idx))}, index=idx)
    undo = apply_energization(n)
    status, _ = n.optimize(solver_name="highs", extra_functionality=wrap_lp(n, None),
                           multi_investment_periods=bool(periods))
    undo()
    assert status == "ok"
    return n


@pytest.mark.parametrize(("schedule", "words"), [
    (None, "grid import at 40 MW connection"),
    (30.0, "grid import at the connection's limit of 30 MW, below its size of 40 MW")])
def test_the_week_reads_the_solved_size_of_a_connection_the_solve_sizes(schedule, words):
    """Entered at 10 MW, sized to 40 MW: the limit is not the entered size."""
    n = _tie(pd.date_range("2030-03-04", periods=2, freq="h"), [20.0, 60.0], schedule,
             p_nom=10, p_nom_extendable=True, p_nom_min=40, p_nom_max=40)
    week = load_shape(n)["week"]
    assert week["flagged"] == [1] and week["flag_basis"] == [words]


@pytest.mark.parametrize(("schedule", "pu"), [(None, [1.0, 1.0, 0.5, 0.5]), ([40.0, 40.0, 20.0, 20.0], 1.0)])
def test_each_period_is_flagged_against_its_own_limits(schedule, pu):
    """20 MW is at the limit in 2040 only."""
    idx = pd.MultiIndex.from_product([[2030, 2040], pd.date_range("2030-03-04", periods=2, freq="h")],
                                     names=["period", "timestep"])
    n = _tie(idx, [5.0, 20.0, 5.0, 20.0], schedule, pu, periods=[2030, 2040])
    for period, flagged, mw in ((2030, [], "40 MW connection"),
                                (2040, [1], "the connection's limit of 20 MW, below its size of 40 MW")):
        week = load_shape(n, period=period)["week"]
        assert week["flagged"] == flagged and week["flag_basis"] == [f"grid import at {mw}"], period


def test_the_second_week_flags_only_the_hours_at_its_own_limit():
    """4 MW is above the first week's limit and has room in the second."""
    hours = 24 * 7
    n = _tie(pd.date_range("2030-03-04", periods=2 * hours, freq="h"), [4.0] * (2 * hours - 1) + [12.0],
             np.repeat([3.0, 6.0], hours))
    assert load_shape(n, week=0)["week"]["flagged"] == list(range(hours))
    assert load_shape(n, week=1)["week"]["flagged"] == [hours - 1]


def test_an_hour_closed_by_the_schedule_is_not_at_the_limit():
    week = load_shape(_tie(pd.date_range("2030-03-04", periods=2, freq="h"), [20.0, 20.0], [0.0, 10.0]))["week"]
    assert week["flagged"] == [1]


def test_an_hour_counts_as_at_the_limit_from_a_thousandth_below_it():
    limit = np.full(4, 1000.0)
    assert at_import_limit(np.array([998.9, 999.0, 999.5, 1000.0]), limit).tolist() == [False, True, True, True]


def test_a_site_without_a_grid_supply_flags_no_import():
    """The connection has a limit, but no flow is known as grid import."""
    n = _tie(pd.date_range("2030-03-04", periods=2, freq="h"), [20.0, 60.0])
    n.generators["carrier"] = ""
    n.buses["carrier"] = "AC"
    week = load_shape(n)["week"]
    assert week["series"]["grid"]["status"] == "not_modelled"
    assert week["flagged"] == [] and week["flag_basis"] == []


def test_one_unreadable_size_leaves_no_limit_for_the_whole_connection():
    links = [{"p_nom_opt": -1.0, "p_max_pu": [1.0]}, {"p_nom_opt": 6.0, "p_max_pu": [1.0]}]
    assert import_limit(links, 1) is None


def test_a_negative_schedule_value_takes_nothing_off_another_connections_limit():
    links = [{"p_nom_opt": 10.0, "p_max_pu": [1.0, 1.0], "schedule_mw": [-5.0, 4.0]},
             {"p_nom_opt": 6.0, "p_max_pu": [1.0, 1.0]}]
    assert import_limit(links, 2).tolist() == [6.0, 10.0]


@pytest.mark.parametrize(("limit", "size", "words"), [
    ([0.0, 0.0], 40.0, "grid import at the connection's limit (0 MW all week, so no import)"),
    ([0.0, 40.0], 40.0, "grid import at the connection's limit, which varies from 0 to 40 MW this week"),
    ([37.4213, 37.4213], 37.4213, "grid import at 37.4 MW connection"),
    ([30.04, 30.04], 30.0, "grid import at the connection's limit of 30.04 MW, above its size of 30 MW"),
    ([29.96, 30.0], 30.0, "grid import at the connection's limit, which varies from 29.96 to 30 MW this week"),
    ([0.004, 0.004], 40.0, "grid import at the connection's limit of 0.004 MW, below its size of 40 MW"),
    ([1e5, 1e5 + 1e-5], 1e5, "grid import at 100000 MW connection"),
    ([30.0, 30.0 + 1e-10], 30.0, "grid import at 30 MW connection"),
])
def test_the_flag_words_name_the_limit_and_keep_different_figures_apart(limit, size, words):
    assert _limit_words(np.array(limit), size) == words


@pytest.mark.parametrize("connection", [
    [], [{"p_nom_opt": None, "p_max_pu": [1.0, 1.0]}], [{"p_nom_opt": float("nan"), "p_max_pu": [1.0, 1.0]}],
    [{"p_nom_opt": -1.0, "p_max_pu": [1.0, 1.0]}], [{"p_nom_opt": 5.0, "p_max_pu": [1.0]}],
    [{"p_nom_opt": 5.0, "p_max_pu": [1.0, float("nan")]}], [{"p_nom_opt": 0.0, "p_max_pu": [1.0, 1.0]}],
    [{"p_nom_opt": 5.0, "p_max_pu": [1.0, 1.0], "schedule_mw": [1.0]}],
    [{"p_nom_opt": 5.0, "p_max_pu": [1.0, 1.0], "schedule_mw": [0.0, -1.0]}]])
def test_an_import_limit_that_cannot_be_read_is_none(connection):
    assert import_limit(connection, 2) is None


def test_the_import_limit_adds_links_each_held_to_its_own_schedule():
    links = [{"p_nom_opt": 10.0, "p_max_pu": [1.0, 0.5], "schedule_mw": [4.0, None]},
             {"p_nom_opt": 6.0, "p_max_pu": [1.0, 1.0]}]
    assert import_limit(links, 2).tolist() == [10.0, 11.0]


def test_week_picker_selects_another_week_and_clamps():
    idx = pd.date_range("2030-03-04", periods=24 * 14, freq="h")
    n = _solve(_site(idx, 3.0, np.clip(np.sin((idx.hour.to_numpy() - 6) / 12 * np.pi), 0, 1)))
    a, b = load_shape(n, week=0)["week"], load_shape(n, week=1)["week"]
    assert [w["key"] for w in a["weeks"]] == ["2030-W10", "2030-W11"]
    assert a["index"][0].startswith("2030-03-04") and b["index"][0].startswith("2030-03-11")
    assert load_shape(n, week=99)["week"]["selected"] == 1


def test_a_representative_week_has_no_calendar_months_but_has_an_annual_total():
    idx = pd.date_range("2030-03-04", periods=24 * 7, freq="h")
    pv = np.clip(np.sin((idx.hour.to_numpy() - 6) / 12 * np.pi), 0, 1)
    n = _solve(_site(idx, 3.0, pv, weight=8760 / 168))
    p = load_shape(n)
    assert p["monthly"]["status"] == "unavailable" and "representative" in p["monthly"]["reason"]
    row = p["annual"][0]
    assert row["status"] == "ok"
    assert row["solar"] == pytest.approx(float((n.generators_t.p["pv"] * 8760 / 168).sum()), rel=1e-6)
    assert row["load_served"] == pytest.approx(3.0 * 8760, rel=1e-6)


def test_a_calendar_year_gives_monthly_energy_that_sums_to_the_annual_energy():
    idx = pd.date_range("2030-01-01", periods=24 * 365, freq="h")
    hour = idx.hour.to_numpy()
    pv = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, 1) * (0.5 + 0.5 * np.sin(idx.dayofyear.to_numpy() / 365 * 2 * np.pi))
    n = _solve(_site(idx, 3.0, pv))
    p = load_shape(n)
    m = p["monthly"]
    assert m["status"] == "ok" and [r["month"] for r in m["months"]] == [f"2030-{i:02d}" for i in range(1, 13)]
    ann = p["annual"][0]
    for k in ("solar", "grid", "export", "excess"):
        assert sum(r[k] for r in m["months"]) == pytest.approx(ann[k], rel=1e-9, abs=1e-6)
    assert m["months"][0]["daily_generation_mwh"] == pytest.approx(
        sum(r for r in [m["months"][0]["solar"] + m["months"][0]["grid"]]) / 31, rel=1e-9)
    assert m["average_daily_generation_mwh"] == pytest.approx(
        np.mean([r["daily_generation_mwh"] for r in m["months"]]), rel=1e-9)


def test_missing_dispatch_is_not_established_not_zero():
    n = _week_net()
    n.generators_t.p = n.generators_t.p.drop(columns=["pv"])
    p = load_shape(n)
    assert p["status"] == "not_established" and p["reason"]
    assert "heatmaps" not in p


def test_a_commodity_bus_is_refused_in_the_same_words_as_the_energy_flows():
    n = _week_net()
    n.buses["unit"] = "t/h"
    p = load_shape(n)
    assert p["status"] == "not_established" and "not an energy unit" in p["reason"]


@pytest.mark.parametrize("tid", TEMPLATES)
def test_templates_render_with_every_group_either_data_or_named_unavailable(tid):
    n = T.BUILDERS[tid]()
    probe = n.copy()
    from services.adequacy.energization import apply_energization
    apply_energization(probe)
    probe.snapshots.name = "snapshot" if probe.snapshots.nlevels > 1 else probe.snapshots.name
    _solve(probe)
    p = load_shape(probe)
    assert p["status"] == "ok"
    assert p["heatmaps"]["import"]["status"] == "ok"
    assert p["week"]["status"] == "ok" and len(p["week"]["index"]) == 168
    for name, s in p["series_status"].items():
        assert s["status"] in ("ok", "not_modelled", "unavailable")
        if s["status"] != "ok":
            assert s["reason"]
    assert p["annual"][0]["status"] == "ok"
    assert p["annual"][0]["load_served"] == pytest.approx(
        float((probe.loads_t.p.sum(axis=1) * probe.snapshot_weightings["generators"]).sum()), rel=1e-6)
    assert p["monthly"]["status"] == "unavailable"          # a representative week, not a year


def test_golden_multi_period_network_has_one_annual_row_per_period():
    n = gf.solve_golden_network()
    p = load_shape(n, gf.GOLDEN_PERIODS[1])
    assert p["period"] == gf.GOLDEN_PERIODS[1] and p["periods"] == list(gf.GOLDEN_PERIODS)
    assert [a["period"] for a in p["annual"]] == list(gf.GOLDEN_PERIODS)
    assert all(a["status"] == "ok" for a in p["annual"])


def test_route_204_before_a_solve(client):
    assert client.get("/api/results/load_shape").status_code == 204


def test_route_serves_the_period_and_narrows_the_heatmap_window(client, reset_backend):
    gf.install_golden(gf.solve_golden_network())
    r = client.get("/api/results/load_shape", params={"period": gf.GOLDEN_PERIODS[0], "from": 0, "to": 5, "week": 0})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["window"]["from"] == 0 and body["window"]["to"] == 5
    # the golden network has no grid connection: said so, not drawn as 0
    assert body["heatmaps"]["import"]["status"] == "not_modelled"
    assert body["week"]["status"] == "ok" and body["week"]["selected"] == 0
