# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The project's own AC power flow gives a load without a stated reactive demand the default of its kind (LOAD-PF-2)."""

import json
import math
import queue
from types import SimpleNamespace

import pandas as pd
import pypsa
import pytest
import yaml

from services import (
    dirty_state,
    ac_pf_service,
    campus_electrical_service as ces,
    load_reactive,
)
from services.pypsa_service import PyPSAService
from services.results import stored_flow
from services.solver_service import SolverConfig


def _net(**load):
    """Two 110 kV buses, one line, one load: the example of engine check E2-14."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Carrier", "AC")
    n.add("Bus", ["a", "b"], v_nom=110.0, carrier="AC")
    n.add("Generator", "g", bus="a", p_nom=200.0, marginal_cost=1.0)
    n.add("Line", "l", bus0="a", bus1="b", r=6.0, x=40.0, s_nom=200.0)
    n.add("Load", "mill", bus="b", p_set=[60.0, 30.0], **load)
    n.optimize(solver_name="highs", log_to_console=False)
    return n


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    c = SimpleNamespace(storage_dir=tmp_path, network_revision=1)
    monkeypatch.setattr(
        PyPSAService, "_transient_target", classmethod(lambda cls, **k: c)
    )
    return c


def _campus(ctx, pf, source, **more):
    d = ctx.storage_dir / ces.SUBDIR
    d.mkdir(exist_ok=True)
    unit = {
        "kind": "load",
        "pypsa_name": "mill",
        "p_mw": {"value": 60.0, "source": "project"},
        "pf": {"value": pf, "source": source},
        **more,
    }
    (d / ces.CAMPUS_FILE).write_text(
        yaml.safe_dump({"campus": {"units": {"MILL": unit}}})
    )


def _flow(n):
    log = queue.SimpleQueue()
    out = ac_pf_service.run_ac_pf_stage(n, SolverConfig(), log)
    said = []
    while not log.empty():
        said.append(log.get())
    return out, "\n".join(said)


def _q(out):
    return out["ac_pf_results"]["loads_t.q"]["mill"].abs().tolist()


def _tan(pf):
    return math.tan(math.acos(pf))


def test_a_load_without_mvar_gets_the_default_and_the_network_keeps_none(ctx):
    n = _net()
    before = n.loads.copy(), n.loads_t["q_set"].copy()
    out, said = _flow(n)
    assert _q(out) == pytest.approx([60 * _tan(0.95), 30 * _tan(0.95)])
    volts = out["ac_pf_results"]["buses_t.v_mag_pu"]["b"].iloc[0]
    assert volts == pytest.approx(0.867, abs=0.002)  # the check's own table, not 0.946
    assert out["ac_pf_load_mvar"] == {
        "rows": [
            {
                "load": "mill",
                "source": "assumed",
                "pf": 0.95,
                "pf_campus_file": None,
                "pf_load": None,
                "file_zero": False,
                "kind": None,
            }
        ],
        "error": None,
        "campus_file": False,
        "links": [],
        "links_counted": True,
        "shared_names": [],
    }
    assert (
        "1 of 1 load has no reactive power in the project; its power factor is assumed"
        in said
    )
    pd.testing.assert_frame_equal(n.loads, before[0])
    pd.testing.assert_frame_equal(n.loads_t["q_set"], before[1])


def test_the_projects_number_wins_over_the_campus_file_and_both_are_kept(ctx):
    _campus(ctx, 0.9, "user")
    out, said = _flow(_net(q_set=20.0))
    assert _q(out) == pytest.approx([20.0, 20.0])
    (row,) = out["ac_pf_load_mvar"]["rows"]
    assert row["source"] == "project" and row["pf_campus_file"] == 0.9
    assert "assumed" not in said


@pytest.mark.parametrize(
    ("source", "pf", "want"),
    [
        ("user", 0.9, "campus file"),
        ("project", 0.95, "assumed"),
        ("assumed", 0.95, "assumed"),
    ],
)
def test_only_a_typed_power_factor_of_the_campus_file_is_used(ctx, source, pf, want):
    _campus(ctx, 0.9, source)
    out, _ = _flow(_net())
    assert out["ac_pf_load_mvar"]["rows"][0]["source"] == want
    assert _q(out)[0] == pytest.approx(60 * _tan(pf))


def test_an_unreadable_campus_file_is_said(ctx):
    _campus(ctx, 0.9, "user")
    (ctx.storage_dir / ces.SUBDIR / ces.CAMPUS_FILE).write_text("campus: [")
    out, said = _flow(_net())
    assert "the campus file could not be read" in out["ac_pf_load_mvar"]["error"]
    assert "The campus file could not be read" in said and _q(out)[0] == pytest.approx(
        60 * _tan(0.95)
    )


@pytest.mark.parametrize("pf", [float("nan"), 0, True, -0.9])
def test_a_number_no_load_can_have_makes_the_campus_file_unreadable(ctx, pf):
    _campus(ctx, pf, "user")
    out, said = _flow(_net())
    assert "the campus file could not be read" in out["ac_pf_load_mvar"]["error"]
    assert _q(out)[0] == pytest.approx(60 * _tan(0.95))


def test_a_powerfactory_import_of_before_states_its_zeros(ctx):
    names = [{"component": "Load", "name": "mill"}, {"component": "Bus", "name": "b"}]
    (ctx.storage_dir / "metadata.json").write_text(
        json.dumps({"import": {"names": names}})
    )
    out, _ = _flow(_net())
    assert (
        _q(out) == pytest.approx([0.0, 0.0])
        and out["ac_pf_load_mvar"]["rows"][0]["source"] == "project"
    )


def test_a_failing_flow_leaves_the_network_without_the_mvar(ctx, monkeypatch):
    n = _net()
    monkeypatch.setattr(ac_pf_service, "_flow_and_capture", lambda n, *a: 1 / 0)
    before = n.loads_t["q_set"].copy()
    with pytest.raises(ZeroDivisionError):
        _flow(n)
    pd.testing.assert_frame_equal(n.loads_t["q_set"], before)


def test_a_typed_power_factor_that_changes_makes_the_flow_out_of_date(ctx):
    out, _ = _flow(_net())
    assert load_reactive.outdated(ctx, out) is None
    _campus(ctx, 0.9, "assumed")  # a draft states nothing: nothing changed
    assert load_reactive.outdated(ctx, out) is None
    _campus(ctx, 0.9, "user")
    assert load_reactive.campus_changed(ctx, out) == ["mill"]
    assert "campus file changed" in load_reactive.outdated(ctx, out)
    out, _ = _flow(_net())
    assert load_reactive.outdated(ctx, out) is None
    _campus(ctx, 0.85, "user")
    assert load_reactive.campus_changed(ctx, out) == ["mill"]


def test_the_campus_file_does_not_outdate_a_load_with_the_projects_own_number(ctx):
    out, _ = _flow(_net(q_set=20.0))
    _campus(ctx, 0.9, "user")
    assert load_reactive.outdated(ctx, out) is None


def test_a_campus_file_that_can_no_longer_or_again_be_read_outdates_the_flow(ctx):
    _campus(ctx, 0.9, "user")
    path = ctx.storage_dir / ces.SUBDIR / ces.CAMPUS_FILE
    good, (out, _) = path.read_text(), _flow(_net())
    path.write_text("campus: [")
    assert load_reactive.campus_changed(ctx, out) == ["mill"]
    out, _ = _flow(_net())
    assert load_reactive.campus_changed(ctx, out) == []
    path.write_text(good)
    assert load_reactive.campus_changed(ctx, out) == ["mill"]


def test_a_flow_from_before_the_rule_is_out_of_date_only_where_a_load_states_nothing(
    ctx,
):
    ctx.network = _net()
    old = {"ac_pf_results": {}}
    assert load_reactive.counted_at_one(ctx, old) == ["mill"]
    assert "at power factor 1" in load_reactive.outdated(ctx, old)
    assert load_reactive.outdated(ctx, {}) is None  # no flow at all
    ctx.network = _net(q_set=20.0)
    assert load_reactive.outdated(ctx, old) is None


def test_a_new_draft_with_the_same_power_factor_does_not_outdate_the_flow(ctx):
    out, _ = _flow(_net())
    _campus(ctx, 0.95, "assumed", load_kind={"value": "other", "source": "assumed"})
    assert load_reactive.campus_changed(ctx, out) == []
    _campus(ctx, 0.98, "assumed", load_kind={"value": "it", "source": "user"})
    assert load_reactive.campus_changed(ctx, out) == ["mill"]


def test_an_old_flow_stays_valid_where_the_open_load_never_draws(ctx):
    ctx.network = _net()
    ctx.network.loads_t["p_set"]["mill"] = 0.0
    assert load_reactive.outdated(ctx, {"ac_pf_results": {}}) is None


def _state(*sources):
    empty = {"pf_campus_file": None, "kind": None}
    rows = [
        {"load": f"L{i}", "source": s, "pf": 0.95, **empty}
        for i, s in enumerate(sources)
    ]
    table = {"rows": rows, "error": None, "campus_file": False, "links": []}
    return {"ac_pf_results": {}, "ac_pf_load_mvar": table}


def test_the_short_line_counts_only_the_assumed_loads():
    line = load_reactive.assumed_line
    assert (
        line(_state("assumed", "project", "campus file"))
        == "Assumes a power factor for 1 of 3 loads."
    )
    assert line(_state("assumed")) == "Assumes a power factor for 1 of 1 load."
    assert line(_state("project", "campus file")) is None
    assert (
        line(_state()) is None
        and line({}) is None
        and line({"ac_pf_load_mvar": None}) is None
    )


def test_the_assumed_numbers_are_the_engines():
    assert load_reactive.defaults() == {"it": 0.98, "other": 0.95}


def test_a_record_without_its_other_half_or_a_network_is_not_judged(ctx):
    out, _ = _flow(_net())
    _campus(ctx, 0.9, "user")
    assert load_reactive.campus_changed(ctx, {**out, "ac_pf_campus_pf": None}) == []
    assert load_reactive.campus_changed(ctx, {**out, "ac_pf_load_mvar": None}) == []
    ctx.network = None
    assert load_reactive.counted_at_one(ctx, {"ac_pf_results": {}}) == []
    ctx.network = _net()
    assert (
        load_reactive.counted_at_one(ctx, out) == []
    )  # a flow with its record is no old one


def test_a_build_without_the_engine_says_so_and_judges_nothing(ctx, monkeypatch):
    monkeypatch.setattr(load_reactive, "gl", None)
    out, said = _flow(_net())
    assert _q(out) == [0.0, 0.0] and load_reactive.NO_RULE in said
    assert out["ac_pf_load_mvar"] == {
        "rows": [],
        "error": load_reactive.NO_RULE,
        "campus_file": False,
        "links": [],
    }
    assert (
        load_reactive.defaults() == {}
        and load_reactive.assumed_line(_state("assumed")) is None
    )
    ctx.network = _net()
    assert (
        load_reactive.outdated(ctx, out) is None
        and load_reactive.outdated(ctx, {"ac_pf_results": {}}) is None
    )


def test_an_electrolyser_is_named_also_where_no_load_is_assumed(ctx):
    n = _net(q_set=20.0)
    n.add("Bus", "h2", carrier="H2")
    n.add("Link", "electrolyser", bus0="b", bus1="h2", p_nom=30.0, efficiency=0.7)
    n.add("Load", "offtake", bus="h2", p_set=14.0)
    n.add(
        "Generator", "backup", bus="h2", p_nom=20.0, marginal_cost=1e4
    )  # the flow needs a slack on each bus
    n.optimize(solver_name="highs", log_to_console=False)
    out, _ = _flow(n)
    assert [r["load"] for r in out["ac_pf_load_mvar"]["rows"]] == [
        "mill",
        "electrolyser",
    ]
    assert load_reactive.assumed_line(out) == (
        "Assumes a power factor for 1 of 2 loads and links that draw power."
    )
    # a run from before the links had a power factor
    both = {
        "ac_pf_load_mvar": {
            **_state("assumed")["ac_pf_load_mvar"],
            "links": ["a", "b"],
        }
    }
    assert load_reactive.assumed_line(both) == (
        "Assumes a power factor for 1 of 1 load. Counts 2 links that draw power at power factor 1."
    )


def test_the_report_reads_the_solve_where_the_flow_is_out_of_date(ctx):
    from services.reports import network_chapters

    out, _ = _flow(_net())
    ctx.network, ctx.solver_state = (
        _net(),
        {**out, "ac_pf_results": {}, "ac_pf_network_revision": 1},
    )
    assert network_chapters._flow_token(ctx) == {"solver_kind": "ac_pf"}
    _campus(ctx, 0.8, "user")
    assert network_chapters._flow_token(ctx) == {}


def test_a_switched_off_load_is_not_counted(ctx):
    n = _net()
    n.add("Load", "spare", bus="b", p_set=5.0, active=False)
    n.optimize(solver_name="highs", log_to_console=False)
    out, said = _flow(n)
    assert [r["load"] for r in out["ac_pf_load_mvar"]["rows"]] == ["mill"]
    assert "1 of 1 load has" in said


def test_a_flow_with_an_infinite_demand_is_refused_by_name_and_reading_it_is_not(ctx):
    n = _net()
    n.loads.at["mill", "q_set"] = math.inf
    with pytest.raises(ValueError, match="load mill is infinite"):
        _flow(n)
    ctx.network = n
    assert (
        load_reactive.outdated(ctx, {"ac_pf_results": {}}) is None
    )  # polled: never raises


def test_a_typed_power_factor_moves_the_flow_and_the_campus_file_no_longer_does(ctx):
    n = _net(load_pf=0.9)
    _campus(ctx, 0.82, "user")
    out, said = _flow(n)
    assert _q(out) == pytest.approx([60 * _tan(0.9), 30 * _tan(0.9)])
    (row,) = out["ac_pf_load_mvar"]["rows"]
    assert (row["source"], row["pf"], row["pf_campus_file"]) == ("load", 0.9, 0.82)
    assert "assumed" not in said
    _campus(ctx, 0.7, "user")
    assert load_reactive.campus_changed(ctx, out) == []


def test_the_field_is_told_what_counts_without_it(ctx):
    n = _net(load_pf=0.9)
    ctx.network = n
    want = {
        "load": "mill",
        "source": "assumed",
        "pf": 0.95,
        "series": False,
        "file_zero": False,
    }
    assert load_reactive.without_card(ctx) == [want]
    _campus(ctx, 0.82, "user")
    assert load_reactive.without_card(ctx) == [
        {**want, "source": "campus file", "pf": 0.82}
    ]
    n.loads["q_set_source"] = "file"
    assert load_reactive.without_card(ctx) == [
        {**want, "source": "project", "pf": 1.0, "file_zero": True}
    ]
    n.loads_t["q_set"]["mill"] = [3.0, 0.0]
    (row,) = load_reactive.without_card(ctx)
    assert (row["source"], row["series"], row["file_zero"]) == ("project", True, False)


def test_the_field_is_saved_checked_and_cleared_through_the_api(
    client, install_network, bound_ctx
):
    url = "/api/network/loads"
    n = pypsa.Network()
    n.add("Bus", "b", v_nom=110.0)
    install_network(n)
    assert client.post(url, json={"name": "mill", "bus": "b"}).status_code == 201
    assert "load_pf" not in n.loads

    def revision():
        with bound_ctx(client):
            return dirty_state.revision(PyPSAService.get_active_context())

    before = revision()
    assert (
        client.put(
            f"{url}/mill", json={"name": "mill", "bus": "b", "load_pf": 0.9}
        ).status_code
        == 200
    )
    # an AC power flow is held to this revision, a campus run to the saved network
    assert revision() > before
    assert n.loads.at["mill", "load_pf"] == 0.9
    for bad in (0, 1.01, -0.5):
        r = client.put(f"{url}/mill", json={"name": "mill", "bus": "b", "load_pf": bad})
        assert r.status_code in (400, 422) and "above 0 and up to 1" in r.text
    assert n.loads.at["mill", "load_pf"] == 0.9
    r = client.get("/api/network/asset_schema/Load/units/mill")
    assert r.json()["reactive"] == {
        "load": "mill",
        "source": "assumed",
        "pf": 0.95,
        "series": False,
        "file_zero": False,
    }
    assert (
        client.put(
            f"{url}/mill", json={"name": "mill", "bus": "b", "load_pf": None}
        ).status_code
        == 200
    )
    assert math.isnan(n.loads.at["mill", "load_pf"])


def test_the_field_says_why_a_load_never_reads_it():
    n = pypsa.Network()
    n.add("Bus", "ac")
    n.add("Bus", "h2", carrier="H2")
    n.add("Load", "mill", bus="ac", p_set=1.0)
    n.add("Load", "off", bus="ac", p_set=1.0, active=False)
    n.add("Load", "gas", bus="h2", p_set=1.0)
    ctx = SimpleNamespace(network=n, project_dir=None)
    assert load_reactive.card_basis(ctx, "mill")["source"] == "assumed"
    assert load_reactive.card_basis(ctx, "off")["unused"] == "switched off"
    assert load_reactive.card_basis(ctx, "gas")["unused"] == "not on an AC bus"


def test_the_card_works_out_its_own_load_only_and_agrees_with_all(monkeypatch):
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "b")
    n.add("Load", "flat", bus="b", p_set=5.0)
    n.add("Load", "zero", bus="b", p_set=5.0, q_set_source="file")
    n.add("Load", "hourly", bus="b", p_set=[1.0, 2.0, 3.0], q_set=[0.0, 1.0, 0.0])
    ctx = SimpleNamespace(network=n, project_dir=None)
    every = {r["load"]: r for r in load_reactive.without_card(ctx)}
    real, sizes = load_reactive.gl.load_mvar, []

    def counted(n, *a, **k):
        q, table = real(n, *a, **k)
        sizes.append(q.shape)
        return q, table

    monkeypatch.setattr(load_reactive.gl, "load_mvar", counted)
    assert {
        name: load_reactive.card_basis(ctx, name) for name in n.loads.index
    } == every
    assert every["zero"]["file_zero"] and every["hourly"]["series"]
    assert sizes == [(3, 1)] * 3


def test_a_card_whose_demand_cannot_be_read_keeps_its_units(
    client, install_network, monkeypatch
):
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Load", "mill", bus="b", p_set=1.0)
    install_network(n)
    url = "/api/network/asset_schema/Load/units/mill"
    want = client.get(url).json()

    def broken(*_):
        raise TypeError("text in q_set")

    monkeypatch.setattr(load_reactive, "card_basis", broken)
    r = client.get(url)
    assert r.status_code == 200 and r.json() == {**want, "reactive": None}


def _damaged(value):
    """``value`` with one part after another replaced by something the flow never writes."""
    for wrong in (object(), "x", -5.5, [], {}, None, math.nan):
        yield wrong
        if isinstance(value, dict):
            for key in value:
                yield {**value, key: wrong}
                yield {k: v for k, v in value.items() if k != key}
        for key in ("rows", "links"):
            if isinstance(value, dict) and value.get(key):
                yield {**value, key: [wrong]}
                if key == "rows":
                    for k in value[key][0]:
                        yield {**value, key: [{**value[key][0], k: wrong}]}


def test_a_stored_table_reads_whole_or_not_at_all(ctx):
    out, _ = _flow(_net())
    out["ac_pf_load_mvar"]["links"] = ["hall"]
    table, campus = out["ac_pf_load_mvar"], out["ac_pf_campus_pf"]
    assert stored_flow.load_table(table) == table
    assert stored_flow.campus_pf(campus) == campus
    ctx.network = _net()
    for key, value in (("ac_pf_load_mvar", table), ("ac_pf_campus_pf", campus)):
        for damaged in _damaged(value):
            state = {"ac_pf_results": {}, **out, key: damaged}
            load_reactive.campus_changed(ctx, state)
            load_reactive.outdated(ctx, state)
            load_reactive.assumed_line(state)
            read = stored_flow.load_table(state["ac_pf_load_mvar"])
            json.dumps(read, allow_nan=False).encode()


def test_a_load_with_next_to_no_mw_keeps_the_table(ctx):
    """Its power factor is written as 0.0, and reads as that of a load that never draws."""
    n = _net()
    n.add("Load", "coil", bus="b", p_set=1e-12, q_set=2.0)
    n.optimize(solver_name="highs", log_to_console=False)
    out, _ = _flow(n)
    assert out["ac_pf_load_mvar"]["rows"][1]["pf"] == 0
    rows = stored_flow.load_table(out["ac_pf_load_mvar"])["rows"]
    assert [(r["load"], r["pf"]) for r in rows] == [("mill", 0.95), ("coil", None)]


def test_the_loads_an_older_flow_left_open_are_worked_out_once_per_edit(monkeypatch):
    n = _net()
    ctx = SimpleNamespace(network=n, storage_dir=None, network_revision=1)
    real, calls = load_reactive.gl.load_mvar, []
    monkeypatch.setattr(
        load_reactive.gl, "load_mvar", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    old = {"ac_pf_results": {}}
    assert load_reactive.counted_at_one(ctx, old) == ["mill"]
    assert load_reactive.counted_at_one(ctx, old) == ["mill"] and len(calls) == 1
    n.loads.loc["mill", "load_pf"] = 0.9
    ctx.network_revision = 2
    assert load_reactive.counted_at_one(ctx, old) == [] and len(calls) == 2
    ctx.network = _net()  # another network with the same counter
    assert load_reactive.counted_at_one(ctx, old) == ["mill"]


def test_the_status_answers_for_a_table_it_cannot_read(
    client, install_network, bound_ctx
):
    n = _net()
    install_network(n)
    out, _ = _flow(n)
    for stored, read in ((out["ac_pf_load_mvar"], 1), ({"rows": [math.nan]}, None)):
        with bound_ctx(client):
            PyPSAService.get_solver_state().update(
                {"ac_pf_results": {}, "ac_pf_convergence": {}, **out}
                | {"ac_pf_load_mvar": stored}
            )
        r = client.get("/api/results/ac_pf/status")
        assert r.status_code == 200, r.text
        table = r.json()["load_mvar"]
        assert (table and len(table["rows"])) == read
