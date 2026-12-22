# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
E8-28, E8-29: a fixed asset counts at its own size, whatever size an earlier
solve wrote beside it, and a joint edit clears that solved size as a single
edit does.
"""

from __future__ import annotations

import time

import pandas as pd
import pytest

from services.adequacy.copt import solved_capacity
from services.adequacy.sweep import freeze_capacities
from services.dispatch_status import size_cleared
from services.study.findings import copy_network
from tests.test_adequacy_front_http import URL, _revision, _run, _setup
from tests.test_adequacy_mc_endpoint import _network

BULK = "/api/network/_bulk"


@pytest.mark.parametrize(
    "own, solved, extendable, counted",
    [
        (20.0, 60.0, False, 20.0),
        (110.0, 60.0, False, 110.0),
        (0.0, 60.0, False, 0.0),
        (60.0, 0.0, False, 60.0),
        (60.0, 60.0, False, 60.0),
        (20.0, 60.0, True, 60.0),
        (20.0, 0.0, True, 0.0),
        (-5.0, 60.0, False, 0.0),
    ],
)
def test_which_size_counts(own, solved, extendable, counted):
    row = {"p_nom": own, "p_nom_opt": solved, "p_nom_extendable": extendable}
    assert solved_capacity(pd.Series(row)) == counted


def _solve_ends(client):
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    for _ in range(600):
        status = client.get("/api/simulation/status").json()
        if status.get("status") not in ("running", "queued", "building", "solving"):
            break
        time.sleep(0.05)
    return status["status"]


def solve(client):
    assert _solve_ends(client) == "completed"


def _hours_short(client):
    return client.get("/api/results/copt").json()["metrics"]["lole_hours"]


@pytest.mark.parametrize("way", ["one by one", "together"])
@pytest.mark.parametrize(
    # Load 100 MW, 24 h, two units with an outage rate of 0.1 each.
    "size, hours",
    [(110.0, 24 * 0.1**2), (20.0, 24.0), (60.0, 24 * (1 - 0.9**2))],
)
def test_an_edit_after_a_solve_counts_at_once(
    client, install_network, way, size, hours
):
    n = _network()
    n.generators["marginal_cost"] = 50.0
    install_network(n)
    solve(client)
    assert _hours_short(client) == pytest.approx(24 * (1 - 0.9**2))
    if way == "together":
        body = {"component_class": "Generator", "names": ["g1", "g2"]}
        r = client.patch(BULK, json={**body, "updates": {"p_nom": size}})
        assert r.status_code == 200, r.text
    else:
        for g in ("g1", "g2"):
            body = {"name": g, "bus": "b", "p_nom": size}
            r = client.put(f"/api/network/generators/{g}", json=body)
            assert r.status_code == 200, r.text
    assert _hours_short(client) == pytest.approx(hours)


@pytest.mark.parametrize(
    "updates, cleared",
    [
        ({"p_nom": 70.0}, True),
        ({"p_nom_max": 200.0}, True),
        ({"p_nom_min": 5.0}, True),
        ({"p_nom_extendable": True}, True),
        ({"p_nom": 60.0}, False),  # the value it had
        ({"marginal_cost": 9.0}, False),
    ],
)
def test_a_joint_edit_clears_the_solved_size_only_where_a_size_changed(
    client, install_network, session_ctx, updates, cleared
):
    n = _network()
    n.generators["p_nom_opt"] = 60.0
    install_network(n)
    body = {"component_class": "Generator", "names": ["g1"], "updates": updates}
    assert client.patch(BULK, json=body).status_code == 200
    opt = session_ctx(client).network.generators.p_nom_opt
    assert opt.to_dict() == {"g1": 0.0 if cleared else 60.0, "g2": 60.0}


@pytest.mark.parametrize("size, energy", [(20.0, 24 * (100 - 0.9 * 40)), (0.0, 2400.0)])
def test_the_energy_after_a_joint_edit(client, install_network, size, energy):
    n = _network()
    n.generators["p_nom_opt"] = 60.0
    # A small unit beside them: two units of 0 MW alone are no fleet.
    n.add("Generator", "tiny", bus="b", carrier="gas", p_nom=1e-9)
    n.generators.loc["tiny", ["outage_rate_value", "mttr_hours"]] = [0.1, 24.0]
    install_network(n)
    body = {"component_class": "Generator", "names": ["g1", "g2"]}
    r = client.patch(BULK, json={**body, "updates": {"p_nom": size}})
    assert r.status_code == 200, r.text
    metrics = client.get("/api/results/copt").json()["metrics"]
    assert metrics["eue_mwh"] == pytest.approx(energy)
    assert metrics["lole_hours"] == pytest.approx(24.0)


def test_a_fixed_asset_of_size_zero_counts_as_zero_everywhere():
    """An old solved size above it never brings the asset back."""
    from services.adequacy.critical_feeders import _supplied_buses
    from services.adequacy.link_supply import sampled_fleet

    def fleet(own):
        n = _network()
        for b in ("gen_bus", "bat_bus", "store_bus", "far"):
            n.add("Bus", b, carrier="AC")
        n.add("Generator", "g3", bus="gen_bus", carrier="gas", p_nom=own)
        n.add("StorageUnit", "bat", bus="bat_bus", p_nom=own, max_hours=4.0)
        n.add("Store", "tank", bus="store_bus", e_nom=own)
        n.add("Generator", "far_gen", bus="far", carrier="gas", p_nom=500.0)
        n.add("Link", "tie", bus0="far", bus1="b", p_nom=own, carrier="AC")
        n.links["eh_role"] = "grid_import"
        for df in (n.generators.loc[["g3"]], n.links):
            table = n.generators if df is not n.links else n.links
            table.loc[df.index, ["outage_rate_value", "mttr_hours"]] = [0.1, 24.0]
        for df, col in ((n.generators, "p_nom_opt"), (n.storage_units, "p_nom_opt"),
                        (n.stores, "e_nom_opt"), (n.links, "p_nom_opt")):  # fmt: skip
            df[col] = 60.0
        inputs = sampled_fleet(n)
        inputs = inputs[0] if isinstance(inputs, tuple) else inputs
        supply = {u.name for u in inputs.units if u.capacity_mw > 0}
        storage = {s.name for s in inputs.storage if s.p_nom_mw > 0}
        return supply, storage, _supplied_buses(n)

    supply, storage, buses = fleet(30.0)
    assert {"g3", "bat"} <= supply | storage and any("tie" in u for u in supply)
    assert {"gen_bus", "bat_bus", "store_bus"} <= buses
    supply, storage, buses = fleet(0.0)
    assert not storage and supply == {"g1", "g2"}
    assert not {"gen_bus", "bat_bus", "store_bus"} & buses


def test_the_other_readers_of_a_fixed_size():
    from services.adequacy.dc_backup import fleet_mw
    from services.adequacy.eh_report import _p_nom
    from services.adequacy.redundancy import _finite_base_mw

    n = _network()
    n.generators["p_nom"] = [20.0, 90.0]
    n.generators["p_nom_opt"] = 60.0
    n._objective = 1.0
    g1, g2 = (n.generators.loc[g] for g in ("g1", "g2"))
    assert (_p_nom(g1), _p_nom(g2)) == (20.0, 90.0)
    assert (_finite_base_mw(g1), _finite_base_mw(g2)) == (20.0, 90.0)
    island = {"units": {g: {"kind": "genset"} for g in ("g1", "g2")}}
    assert fleet_mw(n, island) == 110.0
    # One a solve sizes still reads what the solve chose.
    n.generators["p_nom_extendable"] = True
    assert _p_nom(n.generators.loc["g1"]) == 60.0
    assert _finite_base_mw(n.generators.loc["g1"]) == 60.0
    assert fleet_mw(n, island) == 120.0


@pytest.mark.parametrize("own, extendable", [(100.0, True), (30.0, False)])
def test_an_edited_size_ends_the_build_year_breakdown(own, extendable):
    from services.adequacy.activity import vintage_breakdown

    n = _network()
    n.generators.loc["g1", ["p_nom_extendable", "p_nom_opt"]] = [True, 60.0]
    periods = [{"build_year": y, "p_nom_opt": 30.0} for y in (2030, 2040)]
    n.meta["vintage_results"] = {
        "Generator": {"g1": {"initial_capacity": 0.0, "periods": periods}}
    }

    def breakdown():
        return vintage_breakdown(n, "generators", "g1", n.generators.loc["g1"])

    assert [v[:2] for v in breakdown()["vintages"]] == [(2030, 30.0), (2040, 30.0)]
    n.generators.loc["g1", ["p_nom", "p_nom_extendable"]] = [own, extendable]
    if extendable:
        n.generators.loc["g1", "p_nom_opt"] = 0.0  # what an edit of its limits leaves
    assert breakdown() is None


def _sizing_network():
    n = _network()
    n.generators["marginal_cost"] = 50.0
    n.generators["p_nom_extendable"] = True
    n.generators["p_nom_max"] = 80.0
    n.generators["capital_cost"] = [1.0, 2.0]
    return n


@pytest.mark.parametrize("way", ["one by one", "together"])
def test_an_asset_edited_after_the_solve_is_not_studied_at_size_zero(
    client, install_network, session_ctx, way
):
    from services.adequacy.eh_report import sized_assets
    from services.adequacy.island_survival import NotSolved, fix_design
    from services.adequacy.mc_loop_runner import _installed
    from services.adequacy.scr_gate import _solved_assets
    from services.adequacy.sweep import SizeClearedError

    def built(n):
        return {r["name"]: r["built_mw"] for r in sized_assets(n)}

    install_network(_sizing_network())
    assert _installed(session_ctx(client).network, "g1")["basis"] == "not_sized"
    solve(client)
    n = session_ctx(client).network
    assert n.generators.p_nom_opt.to_dict() == pytest.approx({"g1": 80.0, "g2": 20.0})
    assert _installed(n, "g1") == {"mw": pytest.approx(80.0), "basis": "p_nom_opt"}
    freeze_capacities(copy_network(n))
    if way == "together":
        body = {"component_class": "Generator", "names": ["g1"]}
        r = client.patch(BULK, json={**body, "updates": {"p_nom_max": 70.0}})
    else:
        body = {"name": "g1", "bus": "b", "p_nom_max": 70.0}
        r = client.put("/api/network/generators/g1", json=body)
    assert r.status_code == 200, r.text
    n = session_ctx(client).network
    # 0 MW until the next solve, and nowhere a size that a solve chose.
    assert _installed(n, "g1") == {"mw": 0.0, "basis": "not_sized"}
    assert _solved_assets(n, "generators") == {"g2"}
    assert built(n) == {"g1": None, "g2": pytest.approx(20.0)}
    held = copy_network(n)
    with pytest.raises(
        SizeClearedError,
        match="^“g1” changed after the last solve and has no solved size yet. Solve again first.$",
    ):
        freeze_capacities(held)
    assert held.generators.p_nom_max.to_dict() == {"g1": 70.0, "g2": 80.0}
    screening = client.get("/api/results/copt")
    assert screening.status_code == 200, screening.text
    assert screening.json()["scope"]["statements"][0] == {
        "id": "no_solved_size",
        "text": "“g1” has no solved size yet and counts as 0 MW here. Solve again to "
        "include it.",
        "names": ["g1"],
    }
    freeze_capacities(copy_network(n), sizes={"generators/g1": 70.0})  # a recorded size
    freeze_capacities(copy_network(n), source="nom")
    with pytest.raises(NotSolved, match="g1"):
        fix_design(copy_network(n))
    solve(client)
    n = session_ctx(client).network
    assert _installed(n, "g1") == {"mw": pytest.approx(70.0), "basis": "p_nom_opt"}
    freeze_capacities(copy_network(n))


def test_a_unit_the_solve_declined_is_still_not_built(
    client, install_network, session_ctx
):
    from services.adequacy.mc_loop_runner import _installed

    n = _sizing_network()
    n.generators["p_nom_max"] = 200.0
    install_network(n)
    solve(client)
    for updates in ({}, {"p_nom_max": 150.0}):
        if updates:  # an edit takes no size away from it
            body = {"component_class": "Generator", "names": ["g2"], "updates": updates}
            assert client.patch(BULK, json=body).status_code == 200
        n = session_ctx(client).network
        assert _installed(n, "g2") == {"mw": 0.0, "basis": "not_built"}
        freeze_capacities(copy_network(n))


def _edit(client, way, **updates):
    if way == "together":
        body = {"component_class": "Generator", "names": ["g1"], "updates": updates}
        r = client.patch(BULK, json=body)
    else:
        r = client.put(
            "/api/network/generators/g1", json={"name": "g1", "bus": "b", **updates}
        )
    assert r.status_code == 200, r.text


@pytest.fixture
def edited(client, install_network, session_ctx):
    """Solved with g1 at 80 MW, then its limit edited: no solved size."""
    install_network(_sizing_network())
    solve(client)
    _edit(client, "together", p_nom_max=70.0)
    assert size_cleared(session_ctx(client).network, "Generator", "g1")
    return lambda: session_ctx(client).network


def test_a_solve_without_a_plan_keeps_the_record(client, edited):
    n = edited()
    n.loads.loc["l", "p_set"] = 1e4
    assert _solve_ends(client) != "completed"
    assert size_cleared(edited(), "Generator", "g1")


@pytest.mark.parametrize(
    "point, size",
    [("before LP solve", 0.0), ("after LP, before AC PF auto-chain", 70.0)],
)
def test_a_stopped_solve_keeps_the_record(client, edited, monkeypatch, point, size):
    """Stopped after its plan, the solve has left a size, and that one counts."""
    from services import solver_service

    check, stopped = solver_service._check_stop, []

    def stop_here(stop_event, phase, where):
        if where == point:
            stopped.append(where)
            stop_event.set()
        check(stop_event, phase, where)

    monkeypatch.setattr(solver_service, "_check_stop", stop_here)
    assert _solve_ends(client) != "completed"
    assert stopped == [point]
    n = edited()
    assert "Generator/g1" in n.meta["sizes_cleared"]
    assert n.generators.at["g1", "p_nom_opt"] == pytest.approx(size)
    assert size_cleared(n, "Generator", "g1") is (size == 0)


def test_the_record_comes_along_in_an_imported_project(client, edited, install_network):
    name = "alpha"
    install_network(copy_network(edited()), name=name)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    bundle = client.get(f"/api/projects/{name}/bundle").content
    install_network(_sizing_network())
    assert not size_cleared(edited(), "Generator", "g1")
    r = client.post(
        "/api/projects/import_bundle",
        files={"file": ("alpha.zip", bundle, "application/zip")},
        params={"name": "imported"},
    )
    assert r.status_code == 200, r.text
    assert size_cleared(edited(), "Generator", "g1")


def test_the_record_follows_undo_rename_delete_and_a_copy(client, edited, tmp_path):
    assert client.post("/api/network/undo").status_code == 200
    assert not size_cleared(edited(), "Generator", "g1")
    assert edited().generators.at["g1", "p_nom_opt"] == pytest.approx(80.0)

    _edit(client, "one by one", p_nom_max=70.0)
    edited().export_to_netcdf(tmp_path / "copy.nc")
    copied = type(edited())(tmp_path / "copy.nc")
    assert size_cleared(copied, "Generator", "g1")

    body = {"name": "unit", "bus": "b"}
    r = client.put("/api/network/generators/g1", json=body)
    assert r.status_code == 200, r.text
    n = edited()
    assert size_cleared(n, "Generator", "unit") and not size_cleared(
        n, "Generator", "g1"
    )
    assert client.delete("/api/network/generators/unit").status_code in (200, 204)
    n = edited()
    assert not size_cleared(n, "Generator", "unit")
    freeze_capacities(copy_network(n))


@pytest.mark.parametrize("way", ["one by one", "together"])
def test_only_an_asset_a_solve_sizes_is_waiting_for_a_size(client, edited, way):
    """Fixed at its own size it counts at that size; handed back to the solve it waits again."""
    _edit(client, way, p_nom_extendable=False, p_nom=50.0)
    n = edited()
    assert not size_cleared(n, "Generator", "g1")
    freeze_capacities(copy_network(n))
    n.meta.pop("sizes_cleared")
    _edit(client, way, p_nom=40.0)
    assert "sizes_cleared" not in edited().meta
    _edit(client, way, p_nom_extendable=True)
    assert size_cleared(edited(), "Generator", "g1")


def test_the_assistants_size_edit_owns_the_solved_size_it_ends():
    from harness.outcomes import _allowed

    def allowed(attr, path):
        item = {"kind": "cell", "name": "g1", "attr": attr}
        return _allowed({"cls": "Generator", "items": [item]}, path)

    for path in ("/Generator/g1/p_nom_opt", "/meta/sizes_cleared/Generator/g1"):
        assert allowed("p_nom", path) and allowed("p_nom_max", path)
        assert not allowed("marginal_cost", path)
        assert not allowed("p_nom", path.replace("g1", "g2"))


def test_a_design_from_the_trade_off_study_counts_at_its_own_sizes(
    client, install_network, session_ctx
):
    """Load 100 MW, 4 h, two units with an outage rate of 0.05: the second
    design halves the first unit and builds the second (E8-29)."""
    _setup(client, install_network)
    solve(client)
    points = _run(client)["result"]["points"]
    sizes = [p["point"]["capacities"] for p in points if p.get("point")]
    assert min(sizes[1].values()) > 1.0
    body = {"index": 1, "expected_revision": _revision(session_ctx, client)}
    r = client.post(f"{URL}/apply", json=body)
    assert r.status_code == 200, r.text
    metrics = client.get("/api/results/copt").json()["metrics"]
    assert metrics["lole_hours"] == pytest.approx(4 * (1 - 0.95**2), abs=1e-6)
    assert metrics["eue_mwh"] == pytest.approx(20.0, rel=1e-3)


def test_a_design_that_cannot_be_applied_leaves_the_solved_sizes(
    client, install_network, session_ctx, monkeypatch
):
    from services import dirty_state

    _setup(client, install_network)
    solve(client)
    _run(client)
    before = session_ctx(client).network.generators.copy()

    def refuse():
        raise RuntimeError("no")

    revision = _revision(session_ctx, client)
    monkeypatch.setattr(dirty_state, "bump_revision", refuse)
    with pytest.raises(RuntimeError):
        client.post(f"{URL}/apply", json={"index": 1, "expected_revision": revision})
    after = session_ctx(client).network.generators
    columns = ["p_nom", "p_nom_opt", "p_nom_extendable"]
    pd.testing.assert_frame_equal(after[columns], before[columns])


def test_many_assets_without_a_solved_size_are_counted():
    from services.adequacy.scope_statements import _without_a_size
    from services.adequacy.sweep import SizeClearedError

    n = _network()
    for i in range(7):
        n.add("Generator", f"n{i}", bus="b", carrier="gas", p_nom_extendable=True)
    n.meta["sizes_cleared"] = {f"Generator/n{i}": True for i in range(7)}
    named = "“n0”, “n1”, “n2”, “n3”, “n4” and 2 more"
    assert [s["text"] for s in _without_a_size(n)] == [
        f"{named} have no solved size yet and count as 0 MW here. Solve again to "
        "include them."
    ]
    with pytest.raises(SizeClearedError) as refusal:
        freeze_capacities(n, then="the B/C sweep")
    assert str(refusal.value) == (
        f"{named} changed after the last solve and have no solved size yet. Solve "
        "again, then run the B/C sweep."
    )
