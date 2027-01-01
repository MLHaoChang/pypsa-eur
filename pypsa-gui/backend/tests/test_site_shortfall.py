# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-13: the Reliability tab, both sizing loops and the energy hub study count the same outages of a site."""

from __future__ import annotations

import contextlib
import dataclasses
import pathlib
import time

import numpy as np
import pandas as pd
import pytest

from models.energy_hub import ImportOverlaySpec
from services.adequacy import enough_draws, site_shortfall
from services.adequacy.eh_stages import freeze_fixed_plan
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import mc_adequacy
from tests.test_adequacy_copt_site import DIESELS, LOAD, _site
from tests.test_adequacy_maintenance_store import _save as _save_windows, _w
from tests.test_adequacy_mc_endpoint import _poll, _set_goal
from tests.test_adequacy_ram_inputs import _g, _save
from tests.test_energy_hub_critical_feeder import (
    _hub_with_one_critical_feeder,
    _pack,
    _run,
    _staged,
)

GRID = [(30.0, 0.04), (25.0, 0.1)]
LOOPS = ["coupling_loop", "margin_loop"]


def _tab(client, install_network, n, goal=3.0, draws=200, **body):
    if n is not None:
        install_network(n)
        _set_goal(target_lole_h=goal)
    r = client.post(
        "/api/results/mc", json={"draws": draws, "seed": 0, "cov_target": 1.0, **body}
    )
    assert r.status_code == 200, r.text
    out = _poll(client)
    assert out["status"] == "done", out
    return out["result"]


def _loop(client, loop, **body):
    r = client.post(f"/api/results/{loop}", json={"draws": 200, "seed": 1, **body})
    assert r.status_code == 200, r.text
    deadline = time.monotonic() + 120.0
    while (out := client.get(f"/api/results/{loop}").json())["status"] == "running":
        assert time.monotonic() < deadline
        time.sleep(0.02)
    return out


def _hub(rate=0.01, mttr=8.0):
    """One feeder to a load that must stay on: 1 % of the year is 87.6 h."""
    n = _hub_with_one_critical_feeder(feeder_rate=rate)
    n.links.at["crit_feeder", "mttr_hours"] = mttr
    n.links["p_max_pu"] = [0.0 if x == "import_poc" else 1.0 for x in n.links.index]
    return n


def _grid_site():
    n = _site(DIESELS, link=(12.0, 1.0, 0.02), supply=GRID, grid_load=35.0)
    n.generators["mttr_hours"] = 4.0
    n.links["mttr_hours"] = 4.0
    return n


def _site_of(n):
    return site_shortfall.ready(*site_shortfall.read_loop(n, None, None))


def _refusal(n, goal_h):
    return site_shortfall.out_of_reach(
        n, site_shortfall.read_loop(n, None, None)[0], goal_h
    )


# ── One figure ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize(
    "rate, verdicts", [(0.01, ("fail", "miss")), (1e-9, ("pass", "pass"))]
)
def test_the_tab_and_the_study_give_one_figure(
    client, install_network, rate, verdicts, staged
):
    n = _hub(rate)
    if verdicts[0] == "fail":  # with outages to draw, so that both are sampled figures
        n.generators["outage_rate_value"] = 0.05
        n.generators["mttr_hours"] = 4.0
    if staged:
        _staged(n)
    study = _run(n, _pack()).sections["certification"].payload
    res = _tab(client, install_network, n, draws=study["draws"], seed=study["seed"],
               cov_target=study["cov_target"])  # fmt: skip
    m = res["metrics"]
    if verdicts[0] == "fail":
        assert m["lole_hours"] > 0.95 * 87.6 * study["horizon_years"]
    assert (m["n_samples"], m["lole_hours"], m["lole_ci"]) == (
        study["n_samples"],
        study["lole_h_per_horizon"],
        study["lole_ci"],
    )
    assert (m["eue_mwh"], m["eue_ci"]) == (study["eue_mwh"], study["eue_ci"])
    assert [v["lole_hours"] for v in m["by_period"].values()] == [
        v["lole_hours"] for v in study["by_period"].values()
    ]
    assert (study["verdict"], res["goal"]["verdict"]) == verdicts
    assert (
        " Outages of “crit_feeder” are counted: loads that must stay on hang on it."
        in res["warning"]
    )


@pytest.mark.parametrize("grid", [False, True])
def test_a_loop_and_the_tab_charge_a_battery_behind_a_shut_connection_alike(grid):
    """E4-38: the import is on only while the way to the load is shut. It gives the load nothing, but fills the battery
    beside it. The loops keep it as an import without capacity and left that out."""
    from services.adequacy.eh_stages import read_plan
    from services.adequacy.link_supply import loop_scope
    from tests.test_charging_behind_shut_branch import MIDDLE, UP
    from tests.test_charging_behind_shut_branch import _site as shut_site

    n = shut_site()
    n.remove("Generator", "unit")
    n.add("Bus", "grid", carrier="AC")
    n.add("Generator", "supply", bus="grid", p_nom=1.0, carrier="gas", **UP)
    if not grid:  # one without failure data, which always has enough
        n.generators.loc["supply", ["p_nom", "carrier", "outage_rate_value"]] = [1000.0, "AC", np.nan]  # fmt: skip
    n.add("Link", "poc", bus0="grid", bus1="next door", p_nom=30.0, p_max_pu=MIDDLE.astype(float), carrier="AC")  # fmt: skip
    n.links["eh_role"] = ["", "grid_import"]
    for key, value in UP.items():
        n.links[key] = pd.Series({"poc": value})
    loop, _hub_side, scope = site_shortfall.read_loop(n, None, None)
    tab, _hub_side = read_plan(n, loop_scope(n))
    assert [(m.model, m.cap_mw_max) for m in scope.link_models] == [("sampled_unit", 0.0)]  # fmt: skip
    assert (loop.zonal_inputs is not None) is grid
    one, two = (
        site_shortfall.draw(x, None, first=200, limit=200, seed=1)["eue_mwh"]
        for x in (loop, tab)
    )
    # 240 MWh are needed and 123.48 are there at the start. A grid of 1 MW brings 24 in between, the other enough.
    assert (one, two) == pytest.approx((92.52, 92.52) if grid else (0.0, 0.0), abs=1e-6)


def test_what_a_grid_can_still_charge_with_makes_another_plan():
    from services.adequacy.mc_zonal import GridArea

    frozen, *_ = site_shortfall.read_loop(_grid_site(), None, None)
    [area] = frozen.zonal_inputs.areas
    assert isinstance(area, GridArea) and area.aside == ()
    hours = len(area.delivery_ratio)
    prints = {site_shortfall.fingerprint(frozen)}
    for ratio in (0.5, 1.0):
        other = dataclasses.replace(area, aside=(("poc", np.full(hours, ratio)),))
        zonal = dataclasses.replace(frozen.zonal_inputs, areas=(other,))
        prints.add(
            site_shortfall.fingerprint(dataclasses.replace(frozen, zonal_inputs=zonal))
        )
    assert len(prints) == 3


def _table_hours(n):
    from services.adequacy import copt_endpoint
    from services.pypsa_service import PyPSAService

    return copt_endpoint.build_copt_payload(n, None, get_lock=PyPSAService.get_lock)[
        "metrics"
    ]["lole_hours"]


def _around(metrics):
    """Three standard errors on each side, so the range may miss once in 400 runs."""
    mean, low = metrics["lole_hours"], metrics["lole_ci"][0]
    return mean - 1.5 * (mean - low), mean + 1.5 * (mean - low)


def test_the_tab_draws_the_grids_own_units(client, install_network):
    """The exact figure is the outage table's, which already knew them."""
    n = _grid_site()
    want = _table_hours(n)
    res = _tab(client, install_network, n, draws=2000, seed=3)
    lo, hi = _around(res["metrics"])
    assert lo <= want <= hi
    assert "The grid behind the import link is counted with its own outages." in res["warning"]  # fmt: skip
    alone = mc_adequacy(sampled_fleet(n), draws=2000, seed=3)
    assert _around(alone)[1] < want


def test_the_capacity_credits_count_it_too(client, install_network):
    res = _tab(client, install_network, _hub(), goal=200.0,
               elcc_assets=[{"kind": "generator", "name": "gen_a"}])  # fmt: skip
    assert "apacity credits" not in res["warning"]
    row = res["elcc"][0]
    assert row["name"] == "gen_a"
    # The feeder is out for 87.6 h a year whatever the fleet does.
    assert row["baseline_lole_h"] >= 87.6 * float(_site_of(_hub()).mc_inputs.nyears)


def _stored_site(client, install_network, session_ctx, step="h", **grid):
    """A dated site in a project folder, which the groups and windows go into."""
    n = _site([(30.0, 0.05), (25.0, 0.05)], **grid)
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(n.snapshots), freq=step))
    n.loads_t.p_set["site"] = LOAD
    install_network(n)
    r = client.post(
        "/api/projects/site-outages", params={"force": True, "rebind": True}
    )
    assert r.status_code == 200, r.text
    return pathlib.Path(session_ctx(client).storage_dir)


def _goal(session_ctx, client, goal):
    state = session_ctx(client).solver_state
    state["solver_config"] = dataclasses.replace(
        state["solver_config"], target_lole_h=goal, voll=10000.0
    )


BEHIND_A_LINK = {"link": (12.0, 1.0, 0.02), "supply": GRID, "grid_load": 5.0}


@pytest.mark.parametrize("grid", [{}, BEHIND_A_LINK])
@pytest.mark.parametrize("loop", LOOPS)
@pytest.mark.parametrize("groups, windows", [(True, False), (False, True)])
def test_a_loop_draws_the_projects_groups_and_windows_as_the_tab_does(
    client, install_network, session_ctx, monkeypatch, loop, groups, windows, grid
):
    from services import dirty_state
    from services.study_state import edited_since

    def out_of_date():
        ctx = session_ctx(client)
        now = dirty_state.revision(ctx)
        return edited_since(ctx.solver_state[loop], revision=now, ctx=ctx)

    seen, draw = [], site_shortfall.draw

    def watched(case, *args, **kw):
        seen.append(case.mc_inputs)
        return draw(case, *args, **kw)

    monkeypatch.setattr(site_shortfall, "draw", watched)
    folder = _stored_site(client, install_network, session_ctx, **grid)
    _goal(session_ctx, client, 8760.0)
    plain = _loop(client, loop)
    assert "project's own inputs" not in plain["warning"]
    assert out_of_date() is False
    if groups:
        _save(folder, [_g(members=["engine_0", "engine_1"], beta=0.3)])
    if windows:
        _save_windows(folder, [_w("engine_0", 0, 5)])
    assert out_of_date() is True
    res = _loop(client, loop)
    said = "1 of 1 " + ("common-cause groups" if groups else "maintenance windows")
    assert f"From the project's own inputs: {said} modelled." in res["warning"]
    assert not {"common_cause_note", "maintenance_note"} & set(res)
    assert out_of_date() is False
    hours, before = (x["final"]["mc"]["lole_hours"] for x in (res, plain))
    assert hours > before if windows else hours != before
    mine = seen[-1]
    tab = _tab(client, install_network, None, seed=1)["metrics"]
    low, high = res["final"]["mc"]["lole_ci"]
    assert low <= tab["lole_hours"] <= high
    # The two draw other numbers, for the very same site.
    theirs = seen[-1]
    assert mine.units == theirs.units
    for part in ("common_cause", "planned_out", "planned_states"):
        assert repr(getattr(mine, part)) == repr(getattr(theirs, part))
    assert bool(mine.common_cause) == groups
    assert bool(len(mine.planned_out)) == windows


@pytest.mark.parametrize("study", ["mc", *LOOPS])
def test_every_case_of_a_plant_has_the_groups_from_its_reading_on(
    client, install_network, session_ctx, monkeypatch, study
):
    """The parts of the hub are read with the groups on the fleet: units that fail together are no sure supply."""
    folder = _stored_site(client, install_network, session_ctx)
    _goal(session_ctx, client, 8760.0)
    session_ctx(client).network.generators.loc["engine_0", "p_nom_mod"] = 10.0
    _save(folder, [_g(members=["engine_0", "engine_1"], beta=0.3)])
    read, drawn = [], []
    for name, seen in (("ready", read), ("draw", drawn)):

        def watched(case, *args, real=getattr(site_shortfall, name), seen=seen, **kw):
            seen.append(case.mc_inputs)
            return real(case, *args, **kw)

        monkeypatch.setattr(site_shortfall, name, watched)
    if study == "mc":
        _tab(client, install_network, None)
        assert {"low", "high"} <= {x.units[0].joint for x in drawn}
        assert len(read) == len(drawn)
    else:
        _loop(client, study)
        assert {x.units[0].joint for x in drawn} <= {"low", "high"}
    assert read and drawn and all(x.common_cause for x in read + drawn)


@pytest.mark.parametrize("loop", LOOPS)
def test_a_loop_names_a_groups_repair_that_is_shorter_than_a_step(
    client, install_network, session_ctx, loop
):
    folder = _stored_site(client, install_network, session_ctx, step="12h")
    _goal(session_ctx, client, 8760.0)
    _save(folder, [_g(members=["engine_0", "engine_1"], beta=0.3)])
    [note] = [x for x in _loop(client, loop)["clock"]["notes"] if "Repairs of" in x]
    assert "“engine_0”, “engine_1” and “gas”" in note


@pytest.mark.parametrize("loop", LOOPS)
def test_a_window_can_break_the_goal_of_a_loop(
    client, install_network, session_ctx, loop
):
    folder = _stored_site(client, install_network, session_ctx)
    _goal(session_ctx, client, 2000.0)
    assert _loop(client, loop)["status"] == "met"
    _save_windows(folder, [_w("engine_0", 0, 200), _w("engine_1", 0, 200)])
    assert _loop(client, loop, max_solves=1)["status"] == "budget_exhausted"


@pytest.mark.parametrize("edit", [False, True])
@pytest.mark.parametrize("loop", LOOPS)
def test_a_window_saved_during_a_loop_keeps_its_plan_off_the_network(
    client, install_network, session_ctx, monkeypatch, loop, edit
):
    folder = _stored_site(client, install_network, session_ctx)
    _goal(session_ctx, client, 8760.0)
    draw, saved = site_shortfall.draw, []

    def edited(*args, **kw):
        if edit and not saved:
            saved.append(_save_windows(folder, [_w("engine_0", 0, 200)]))
        return draw(*args, **kw)

    monkeypatch.setattr(site_shortfall, "draw", edited)
    out = _loop(client, loop, restore="final")
    assert out["status"] == "met"
    assert ("edited during the run" in out["verdict"]) == edit
    lever = "reserve_margin" if loop == "margin_loop" else "ens_cap_permyriad"
    held = getattr(session_ctx(client).solver_state["solver_config"], lever)
    assert (held is None) == edit


@pytest.mark.parametrize("loop", LOOPS)
def test_a_loop_refuses_a_group_that_names_nothing(
    client, install_network, session_ctx, loop
):
    folder = _stored_site(client, install_network, session_ctx)
    _goal(session_ctx, client, 2000.0)
    _save(folder, [_g(members=["engine_0", "gone"], beta=0.3)])
    r = client.post(f"/api/results/{loop}", json={"draws": 200, "seed": 1})
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "cc_member_not_in_diagram"


def test_a_loop_names_the_groups_and_windows_it_can_not_draw(tmp_path, monkeypatch):
    from services.adequacy import mc_loop_runner

    monkeypatch.setattr(mc_loop_runner, "_diagram_names", lambda n: {"board"})
    n = _site([(30.0, 0.05), (25.0, 0.05)])
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(n.snapshots), freq="h"))
    fleet = sampled_fleet(n)
    say = lambda: mc_loop_runner.project_outages(n, fleet, tmp_path)[2]  # noqa: E731
    assert say() == ""
    _save(
        tmp_path,
        [
            _g(members=["engine_0", "board"]),
            _g("oil", members=["engine_0", "engine_1"]),
        ],
    )
    assert say() == (
        " From the project's own inputs: 1 of 2 common-cause groups modelled. Left out: “gas”, because not every member "
        "of the group is a unit whose failures are simulated. So the real shortfall can be higher."
    )
    _save_windows(tmp_path, [_w("board", 0, 5)])
    assert (
        "groups modelled. 0 of 1 maintenance windows modelled. Windows on elements"
        in say()
    )
    assert (
        " These are the windows of “board”. So the real shortfall can be higher. Left out: “gas”, because"
        in say()
    )
    (both := tmp_path / "both").mkdir()
    _save(both, [_g(members=["engine_0", "board"]), _g("oil", members=["engine_1", "board"])])  # fmt: skip
    text = mc_loop_runner.project_outages(n, fleet, both)[2]
    assert (
        "Left out: “gas” and “oil”, because not every member of these groups is" in text
    )


@pytest.mark.parametrize("groups, windows", [(True, False), (False, True)])
def test_the_grid_counts_beside_the_projects_groups_and_windows(
    client, install_network, session_ctx, groups, windows
):
    folder = _stored_site(client, install_network, session_ctx, **BEHIND_A_LINK)
    plain = _tab(client, install_network, None)["metrics"]["lole_hours"]
    if groups:
        _save(folder, [_g(members=["engine_0", "engine_1"], beta=0.3)])
    if windows:
        _save_windows(folder, [_w("engine_0", 0, 5)])
    _goal(session_ctx, client, 8760.0)
    res = _tab(client, install_network, None)
    assert (res["common_cause"]["applied"] == ["gas"]) == groups
    assert ("maintenance" in res) == windows
    assert res["goal"]["verdict"] == "pass"
    assert "counted with its own outages" in res["warning"]
    hours = res["metrics"]["lole_hours"]
    assert hours > plain if windows else hours != plain


# ── A site without any of it ────────────────────────────────────────────────


def test_a_site_without_feeders_or_a_failing_grid_is_drawn_as_before():
    n = _site(DIESELS)
    site = _site_of(n)
    fleet = sampled_fleet(n, keep_zero_capacity=True)
    before = enough_draws.draw_plan(
        lambda hub, _areas, **kw: mc_adequacy(hub, **kw), fleet, 50.0, first=200, seed=1
    )
    after = site_shortfall.withheld(
        site, site_shortfall.draw(site, 50.0, first=200, seed=1), 50.0
    )
    assert after == before and before["lole_hours"] > 0.0
    assert site_shortfall.counted_text(site) == ""
    assert _refusal(n, 1e-6) is None
    assert site_shortfall.feeders_share_text(site, "unreachable", 1.0) == ""


# ── The loops ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("loop", LOOPS)
def test_a_loops_plan_holds_the_feeders_hours(client, install_network, loop):
    n = install_network(_hub())
    _set_goal(voll=1000.0)
    out = _loop(client, loop, target_lole_h=100.0, max_solves=3)
    mc = (out["final"] or out["nearest"])["mc"]
    # The plants never fail here, so the feeder's 1 % of the year is all there is.
    assert mc["lole_hours"] == pytest.approx(87.6, rel=1e-6)
    assert "Outages of “crit_feeder” are counted" in out["warning"]
    assert out["status"] == "met", out["verdict"]
    assert n.links.at["crit_feeder", "p_nom"] > 0


@pytest.mark.parametrize("assumed, most", [(True, 64_000), (False, 256_000)])
@pytest.mark.parametrize("loop", LOOPS)
def test_a_plan_on_assumed_data_stops_at_a_cases_draws(
    client, install_network, monkeypatch, loop, assumed, most
):
    """As the study and the tab do for one case. A plan without a decision by then doesn't count as one that meets the
    goal. A site without assumed data keeps the full limit."""
    asked, draw = [], site_shortfall.draw

    def spy(*args, **kw):
        asked.append(kw["limit"])
        return draw(*args, **kw)

    monkeypatch.setattr(site_shortfall, "draw", spy)
    n = _hub(1e-9)
    install_network(_assumed(n, "crit_feeder") if assumed else n)
    _set_goal(voll=1000.0)
    out = _loop(client, loop, target_lole_h=300.0, max_solves=2)
    assert set(asked) == {most}
    assert out["draws_limit"] == most


@pytest.mark.parametrize("loop", LOOPS)
def test_no_search_for_a_goal_the_feeder_keeps_out_of_reach(
    client, install_network, loop
):
    n = install_network(_hub())
    _set_goal(voll=1000.0)
    sizes = n.generators.p_nom.to_dict()
    r = client.post(f"/api/results/{loop}", json={"target_lole_h": 1.0, "draws": 2000})
    assert r.status_code == 422
    # 1 h over the week's 8,760 weighted hours is 1 h/yr; two feeders fail together in 1 % of 87.6 h.
    assert r.json()["detail"] == {
        "error_kind": "goal_out_of_reach",
        "message": (
            "The search did not start: outages of “crit_feeder” (87.6 h/yr) cut off loads that must stay on, so no "
            "plan can reach the goal of 1 h/yr. Add a second supply path or supply on the load's own side, use "
            "equipment with fewer outages, or allow more hours in the goal. With a second feeder of the same kind, "
            "outages of both at once would take 0.88 h/yr, assuming that the two fail independently."
        ),
    }
    assert client.get(f"/api/results/{loop}").status_code == 204
    assert n.generators.p_nom.to_dict() == sizes


def test_which_goals_a_feeder_keeps_out_of_reach():
    n = _hub()
    assert _refusal(n, 87.6 * (1 - 1e-9)) and not _refusal(n, 87.6 * (1 + 1e-9))
    # A solve may build something behind it: then the search has to find out.
    for more in (
        ("Generator", dict(bus="crit", p_nom_extendable=True)),
        ("StorageUnit", dict(bus="crit", p_nom_extendable=True)),
        ("Link", dict(bus0="island", bus1="crit", p_nom_extendable=True, carrier="AC")),
        ("Line", dict(bus0="island", bus1="crit", s_nom_extendable=True, x=0.1)),
    ):
        n = _hub()
        n.add(more[0], "own", outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=8.0, **more[1])  # fmt: skip
        assert _refusal(n, 1.0) is None, more
    # Not what it may build elsewhere, nor a feeder that carries the whole load already.
    n = _hub()
    n.generators["p_nom_extendable"] = True
    n.links.at["crit_feeder", "p_nom_extendable"] = True
    assert _refusal(n, 1.0)


def _two_small_feeders(q=0.005):
    n = _hub(q)
    n.loads_t.p_set["crit_load"] = 10.0
    n.links.at["crit_feeder", "p_nom"] = 6.0
    n.add("Link", "second", bus0="island", bus1="crit", p_nom=6.0, carrier="AC",
          outage_rate_value=q, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    return n


def _as_solved(n):
    """As a solve leaves it: every size of its own is the built one."""
    for frame, size in ((n.generators, "p_nom"), (n.links, "p_nom")):
        frame[f"{size}_opt"] = frame[size]
        frame_t = n.generators_t if frame is n.generators else n.links_t
        name = "p" if frame is n.generators else "p0"
        frame_t[name] = pd.DataFrame(0.0, index=n.snapshots, columns=frame.index)
    n.links_t["p"] = n.links_t["p0"]
    n._objective = 1.0
    return n


@pytest.mark.parametrize("solved", [False, True])
def test_a_search_may_enlarge_feeders_that_are_too_small(solved):
    n = _two_small_feeders()
    if solved:
        _as_solved(n)
    message = _refusal(n, 1.0)["message"]
    # Either one out is a shortage: 2 q (1 - q) + q², and a further one of 6 MW is no copy of it.
    assert f"{8760 * (1 - 0.995**2):.3g} h/yr" in message
    assert "With a second" not in message
    n.links["p_nom_extendable"] = n.links.index.isin(["crit_feeder", "second"])
    assert _refusal(n, 1.0) is None
    # Both out leaves nothing at any size: 0.219 h/yr.
    assert "(0.219 h/yr)" in _refusal(n, 0.2)["message"]


def test_a_refusal_shows_a_name_that_can_be_sent_and_read():
    from services.adequacy.critical_feeders import _quoted
    from services.adequacy.scope_statements import quoted

    for say in (quoted, _quoted):
        assert say(["Füller\u00a0A\ud800\x07"]) == "“Füller?A??”"
        assert say(["x" * 80]) == f"“{'x' * 80}”"
        assert say(["x" * 81]) == f"“{'x' * 79}…”"


def test_no_promise_for_a_second_feeder_beside_one_that_is_too_small():
    n = _hub()
    n.loads_t.p_set["crit_load"] = 10.0
    n.links.at["crit_feeder", "p_nom"] = 6.0
    message = _refusal(n, 1.0)["message"]
    assert "Add a second supply path" in message and "With a second" not in message


@pytest.mark.parametrize("solved", [False, True])
def test_a_search_may_build_supply_on_the_way_to_a_load(solved):
    n = _hub()
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus1"] = "mid"
    n.add("Link", "f2", bus0="mid", bus1="crit", p_nom=20.0, carrier="AC",
          outage_rate_value=1e-6, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    assert _refusal(n, 1.0)["error_kind"] == "feeder_hours_unknown"
    n.add("Generator", "own", bus="mid", p_nom_extendable=True, carrier="gas")
    if solved:  # and it built nothing there
        _as_solved(n)
    assert _refusal(n, 1.0) is None


def test_supply_beyond_the_nearest_supply_saves_no_feeder():
    """The hub has units already, so a unit further out changes nothing for the load behind its feeders."""
    n = _hub()
    for name in ("mid", "far"):
        n.add("Bus", name, carrier="AC")
    n.links.at["crit_feeder", "bus1"] = "mid"
    n.add("Link", "f2", bus0="mid", bus1="crit", p_nom=20.0, carrier="AC",
          outage_rate_value=1e-6, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    n.add("Link", "out", bus0="far", bus1="island", p_nom=20.0, carrier="AC")
    n.add("Generator", "own", bus="far", p_nom_extendable=True, carrier="gas")
    assert _refusal(n, 1.0)["error_kind"] == "feeder_hours_unknown"


def test_a_feeder_with_supply_behind_it_is_drawn_and_not_refused():
    """What the supply bridges is not known before the draws, and more of it may be built elsewhere."""
    n = _hub()
    assert _refusal(n, 1.0)["error_kind"] == "goal_out_of_reach"
    n.add("Generator", "ups", bus="crit", p_nom=20.0, carrier="gas",
          outage_rate_value=0.05, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    (pocket,) = _site_of(n).critical_pockets
    assert pocket.sampled
    assert _refusal(n, 1.0) is None


def test_a_solve_that_built_nothing_behind_a_feeder_may_still_do_so():
    n = _hub()
    n.add("Generator", "own", bus="crit", p_nom_extendable=True, carrier="gas")
    assert _refusal(_as_solved(n), 1.0) is None


def test_a_missed_goal_stays_missed_where_feeders_are_only_bounded():
    n = _hub()
    n.links.at["crit_feeder", "outage_rate_value"] = float("nan")
    site = _site_of(n)
    miss = {"verdict": "miss", "range_h": [9.0, None], "confident": False}
    res = site_shortfall.withheld(site, {"goal": miss}, 1.0)
    assert res["goal"] == miss
    assert site_shortfall.withheld(site, {"lole_hours": 1.0}, None) == {"lole_hours": 1.0}  # fmt: skip


def _assumed(n, *names):
    """Those feeders on assumed data: 0.1 x 5 = 0.5 h/yr in the good case and 2 x 50 = 100 h/yr in the bad one."""
    n.links.loc[list(names), "outage_rate_value"] = float("nan")
    n.links["outage_range"] = ["own" if x in names else "" for x in n.links.index]
    for col, v in (("failures_per_year_good", 0.1), ("repair_hours_good", 5.0),
                   ("failures_per_year_bad", 2.0), ("repair_hours_bad", 50.0)):  # fmt: skip
        n.links[col] = v
    return n


def test_a_goal_that_even_the_good_case_misses_is_out_of_reach():
    refused = _refusal(_assumed(_hub(), "crit_feeder"), 0.4)
    assert refused["error_kind"] == "goal_out_of_reach"
    assert "no plan can reach the goal of 0.4 h/yr" in refused["message"]
    assert refused["message"].endswith(
        "This is for the bad case of the assumed failure data of “crit_feeder”: enter their own data if you have it."
    )


@pytest.mark.parametrize("goal", [0.5, 1.0, 99.0])
def test_a_goal_that_only_the_bad_case_misses_is_not_decided(goal):
    """GK A2: "no plan can reach the goal" is wrong there. The good case's own 0.5 h/yr reaches it too."""
    # Two of a kind: 100 x 100 / 8760 = 1.14 h/yr.
    assert _refusal(_assumed(_hub(), "crit_feeder"), goal) == {
        "error_kind": "goal_undecided",
        "message": (
            "The search did not start. Reliability goal not decided, whatever is built. In the bad case of the assumed "
            "failure data, outages of “crit_feeder” (100 h/yr) cut off loads that must stay on for longer than the "
            f"goal of {goal:g} h/yr. In the good case they take 0.5 h/yr, so the goal isn't ruled out. Enter the failure "
            "data of “crit_feeder” if you have it, or add a second supply path or supply on the load's own side. With "
            "a second feeder of the same kind, outages of both at once would take 1.1 h/yr, assuming that the two fail "
            "independently."
        ),
    }
    assert _refusal(_assumed(_hub(), "crit_feeder"), 101.0) is None


@pytest.mark.parametrize("solved", [False, True])
def test_an_entered_feeder_beside_an_assumed_one_counts_in_both_cases(solved):
    """Each alone is too small for the load. The entered one's 0.5 % are 43.8 h/yr, the good case of the other adds
    0.5, its bad case 100."""
    n = _assumed(_two_small_feeders(), "second")
    if solved:
        _as_solved(n)
    entered, good, bad = 0.005, 0.5 / 8760, 100 / 8760
    low, high = (8760 * (entered + x - entered * x) for x in (good, bad))
    assert _refusal(n, low * 0.99)["error_kind"] == "goal_out_of_reach"
    said = _refusal(n, high * 0.99)
    assert said["error_kind"] == "goal_undecided"
    assert f"“crit_feeder” and “second” ({high:.3g} h/yr)" in said["message"]
    assert f"In the good case they take {low:.3g} h/yr" in said["message"]
    assert "Enter the failure data of “second” if" in said["message"]


def test_a_search_asks_for_the_outage_data_of_a_feeder_first():
    """As in the study, no plan could be shown to reach the goal without it."""
    n = _hub()
    n.links.at["crit_feeder", "outage_rate_value"] = float("nan")
    refused = _refusal(n, 1.0)
    assert refused["error_kind"] == "feeder_hours_unknown"
    assert refused["message"] == (
        "The search did not start: “crit_feeder” has no outage data, and “crit”, which must stay on, depends on it. "
        "So it can't be shown that any plan meets the goal of 1 h/yr. Enter the outage data of “crit_feeder”, then "
        "run the search again."
    )
    site = _site_of(n)
    assert site_shortfall.counted_text(site) == ""
    res = site_shortfall.draw(site, 1.0, first=200, seed=1)
    assert res["goal"]["verdict"] == "pass"
    held = site_shortfall.withheld(site, res, 1.0)["goal"]
    assert held["verdict"] == "not_confident"
    study = _run(n, _pack()).sections["certification"].payload
    assert study["verdict"] == "inconclusive"


def test_a_feeder_whose_hours_are_only_a_bound_keeps_a_goal_open():
    n = _hub()
    n.add("Bus", "mid", carrier="AC")
    n.links.at["crit_feeder", "bus1"] = "mid"
    n.add("Link", "f2", bus0="mid", bus1="crit", p_nom=20.0, carrier="AC",
          outage_rate_value=1e-6, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    refused = _refusal(n, 50.0)
    assert refused["error_kind"] == "feeder_hours_unknown"
    assert refused["message"].startswith("The search did not start: ")
    assert "“f2” feeds a must-stay-on bus through another bus" in refused["message"]
    site = _site_of(n)
    res = site_shortfall.draw(site, 50.0, first=200, seed=1)
    assert res["goal"]["verdict"] == "pass"
    goal = site_shortfall.withheld(site, res, 50.0)["goal"]
    assert (goal["verdict"], goal["confident"]) == ("not_confident", False)
    assert goal["feeder_text"] in refused["message"]


def test_a_bound_is_held_against_every_stage_on_its_own():
    n = _hub(1e-9)
    _staged(n)
    site = _site_of(n)
    res = site_shortfall.draw(site, 6.0, first=200, seed=1, every_stage=True)
    assert [s["verdict"] for s in res["goal"]["stages"]] == ["pass"] * 2
    (pocket,) = site.critical_pockets
    # At most 20 h more a year, with load behind it in the second stage only.
    load = np.array(pocket.load)
    _label, start, end = site.mc_inputs.periods[0]
    load[start:end] = 0.0
    bound = dataclasses.replace(pocket, bound=True, u=20.0 / 8760, load=load, q={}, feeder_mw={})  # fmt: skip
    held = dataclasses.replace(site, critical_pockets=[bound])
    goal = site_shortfall.withheld(held, res, 6.0)["goal"]
    assert [s["verdict"] for s in goal["stages"]] == ["pass", "not_confident"]
    assert goal["verdict"] == "not_confident"
    assert goal["worst_stage"]["period"] == goal["stages"][1]["period"]
    # 30 h a year allow it, in the 5 years and in the 10.
    res = site_shortfall.draw(site, 450.0, first=200, seed=1, every_stage=True)
    goal = site_shortfall.withheld(held, res, 450.0)["goal"]
    assert [s["verdict"] for s in goal["stages"]] == ["pass"] * 2


def test_a_connection_without_a_size_yet_still_belongs_to_its_grid():
    """The loops keep it as a unit of 0 MW, on the grid it will draw from."""
    n = _grid_site()
    sized = _site_of(n)
    name = n.links.index[0]
    n.links.loc[name, ["p_nom", "p_nom_opt", "p_nom_extendable"]] = 0.0, 0.0, True
    bare = _site_of(n)
    assert [u.name for u in bare.mc_inputs.units] == [
        u.name for u in sized.mc_inputs.units
    ]
    (area,), (want,) = bare.zonal_inputs.areas, sized.zonal_inputs.areas
    assert (area.import_idx, area.grid.units) == (want.import_idx, want.grid.units)
    lole = [
        site_shortfall.draw(s, None, first=200, seed=0)["lole_hours"]
        for s in (bare, sized)
    ]
    assert lole[0] > lole[1]


def test_what_a_loops_verdict_adds():
    note, site = site_shortfall.feeders_share_text, _site_of(_hub())
    said = (
        " The goal allows 90 h/yr, and outages of “crit_feeder” alone take 87.6 h/yr. They cut off loads that must "
        "stay on. More capacity on the grid side can only lower the other hours. Against these outages, add a second "
        "supply path or supply on the load's own side, or use equipment with fewer outages."
    )
    assert note(site, "unreachable", 90.0) == note(site, "not_confident", 90.0) == said
    assert note(site, "met", 90.0) == note(site, "unreachable", 1000.0) == ""


def test_a_verdict_names_feeders_that_supply_behind_them_can_bridge():
    site = _site_of(_hub())
    (pocket,) = site.critical_pockets
    note = site_shortfall.feeders_share_text
    bridged = dataclasses.replace(pocket, sampled=True, feeders=["ups_feeder"], q={}, feeder_mw={})  # fmt: skip
    alone = dataclasses.replace(site, critical_pockets=[bridged])
    assert note(alone, "unreachable", 90.0).startswith(
        " The estimate counts outages of “ups_feeder” (87.6 h/yr), less what supply behind them bridges. They cut off "
    )
    assert note(alone, "unreachable", 1000.0) == ""
    # A bound is no share, and what the hub itself lacks is no feeder's.
    for no_share in ({"bound": True}, {"unmet": np.ones(len(pocket.load))}):
        other = dataclasses.replace(pocket, **no_share)
        assert note(dataclasses.replace(site, critical_pockets=[other]), "unreachable", 90.0) == ""  # fmt: skip
    both = dataclasses.replace(site, critical_pockets=[pocket, bridged])
    said = note(both, "not_confident", 90.0)
    assert (
        "take 87.6 h/yr. The estimate also counts outages of “ups_feeder” (87.6 h/yr)"
        in said
    )


def test_the_fingerprint_reads_all_that_a_plan_changes():
    def of(n):
        return site_shortfall.fingerprint(_site_of(n))

    link = dict(link=(12.0, 1.0, 0.02), grid_load=5.0)
    base = of(_site(DIESELS, supply=GRID, **link))
    assert base == of(_site(DIESELS, supply=GRID, **link))
    for other in (
        _site(DIESELS, supply=[(31.0, 0.04), (25.0, 0.1)], **link),
        _site(DIESELS[:2], supply=GRID, **link),
        _site(DIESELS, supply=GRID, **{**link, "grid_load": 6.0}),
    ):
        assert of(other) != base
    assert of(_hub()) == of(_hub())
    assert of(_hub()) != of(_hub(rate=0.02))
    shifted = _hub()
    shifted.loads["p_set"] = [51.0, 9.0]  # the same total, split otherwise
    assert of(shifted) != of(_hub())
    # One hour in a long year, which ``repr`` leaves out.
    site = _site_of(_hub())
    long = dataclasses.replace(site.critical_pockets[0], load=np.ones(8760))
    changed = dataclasses.replace(
        long, load=np.where(np.arange(8760) == 4000, 2.0, 1.0)
    )
    assert site_shortfall.fingerprint(
        dataclasses.replace(site, critical_pockets=[long])
    ) != site_shortfall.fingerprint(
        dataclasses.replace(site, critical_pockets=[changed])
    )


def test_several_feeders_in_one_sentence():
    n = _hub()
    for k in (2, 3, 4):
        n.add("Bus", f"crit{k}", carrier="AC", eh_critical=True)
        n.add("Load", f"ward{k}", bus=f"crit{k}", p_set=1.0)
        n.add("Link", f"feeder{k}", bus0="island", bus1=f"crit{k}", p_nom=2.0, carrier="AC",
              outage_rate_value=0.01 * k, outage_rate_basis="FOR", mttr_hours=8.0)  # fmt: skip
    message = _refusal(n, 1.0)["message"]
    assert (
        "outages of “feeder4” (350 h/yr), “feeder3” (263 h/yr), “feeder2” (175 h/yr) and 1 more cut off"
        in message
    )
    twice = 87.6 * (0.01 + 4 * 0.01 + 9 * 0.01 + 16 * 0.01)
    assert (
        f"With a second one of the same kind beside each, outages of both at once would take {twice:.2g} h/yr"
        in message
    )


def test_a_grid_unit_without_a_size_yet_keeps_its_place_in_the_draws():
    n = _grid_site()
    sized = _site_of(n)
    far = n.generators.index[n.generators["bus"] == n.links["bus0"].iloc[0]]
    n.generators.loc[far[0], ["p_nom", "p_nom_opt", "p_nom_extendable"]] = 0.0, 0.0, True  # fmt: skip
    (area,), (want,) = _site_of(n).zonal_inputs.areas, sized.zonal_inputs.areas
    assert [u.name for u in area.grid.units] == [u.name for u in want.grid.units]
    # The hub study judges one plan, so it leaves the unit out.
    frozen = _as_the_study_reads(n)
    assert len(frozen.zonal_inputs.areas[0].grid.units) == len(want.grid.units) - 1


def _as_the_study_reads(n):
    overlay = ImportOverlaySpec(import_carriers=[])
    return freeze_fixed_plan(n, None, contextlib.nullcontext(), overlay=overlay)


@pytest.mark.parametrize("what", ["mc", "coupling_loop"])
def test_a_site_whose_grid_alone_can_fail_is_studied(client, install_network, what):
    n = _grid_site()
    site = n.links["bus1"].iloc[0]
    for df in (n.generators.loc[n.generators["bus"] == site], n.links):
        frame = n.links if df is n.links else n.generators
        frame.loc[df.index, "outage_rate_value"] = float("nan")
        frame.loc[df.index, "outage_rate_basis"] = ""
    n.generators.loc[n.generators["bus"] == site, "p_nom"] = 11.0
    frozen = _site_of(n)
    assert not frozen.mc_inputs.units and site_shortfall.nothing_fails(frozen) is None
    assert _as_the_study_reads(n).mc_error is None
    if what == "mc":
        res = _tab(client, install_network, n, draws=500)
        assert res["metrics"]["lole_hours"] > 0.0
    else:
        install_network(n)
        _set_goal(voll=1000.0)
        body = {"draws": 200, "seed": 1, "target_lole_h": 3.0, "max_solves": 1}
        r = client.post(f"/api/results/{what}", json=body)
        assert r.status_code == 200, r.text
