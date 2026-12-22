"""DC 26 PR3: GET /api/results/contingency_dispatch and its reader `contingency_dispatch_view.read`.

The fixture is the PR2 wiring site (`test_contingency_dispatch_wiring._site`): a 10 MW critical load fed by a
20 MW grid import, with an extendable diesel, solved with one grid-loss event (1 per year, 8 h) at voll 10 000.
The reader copies the stored record; it never recomputes, so every figure is checked against the record itself.
"""

from __future__ import annotations

import copy
import json

import pandas as pd
import pypsa
import pytest

from services.solver import contingency_dispatch as cd
from services.solver import contingency_dispatch_view as V
from services.solver_service import build_lp_chain
from tests.conftest import install_network_into_backend
from tests.test_contingency_dispatch_wiring import GRID_LOSS, _cfg, _project, _site

URL = "/api/results/contingency_dispatch"


@pytest.fixture(scope="module")
def solved(tmp_path_factory):
    storage = str(_project(tmp_path_factory.mktemp("p")))
    real = cd.project_inputs
    mp = pytest.MonkeyPatch()
    mp.setattr(cd, "project_inputs", lambda storage_=None, **_: real(storage))
    try:
        n = _site()
        fn = build_lp_chain(n, _cfg(contingency_scenarios=[GRID_LOSS]), None)
        status, _ = n.optimize(solver_name="highs", extra_functionality=fn)
        assert status == "ok"
        assert cd.finish(n) is not None
    finally:
        mp.undo()
    return n


def _plain():
    n = _site()
    n.optimize(solver_name="highs")
    return n


# ── the reader ────────────────────────────────────────────────────────────────


def test_a_run_without_the_record_reads_off_never_zero():
    out = V.read(_plain())
    assert out == {"title": V.TITLE, "on": False, "message": V.OFF}


@pytest.mark.parametrize("meta", [None, "x", []])
def test_a_network_whose_meta_is_not_a_dict_reads_off(meta):
    import types

    assert V.read(types.SimpleNamespace(meta=meta))["on"] is False
    assert V.read(object())["on"] is False


def test_the_record_reads_as_stored(solved):
    rec = solved.meta[cd.META_KEY]
    res = rec["result"]
    out = V.read(solved)
    assert (out["on"], out["readable"], out["title"]) == (True, True, V.TITLE)
    assert out["total"] == res["total"]
    assert out["objective"] == res["objective"]
    assert out["normal_cost"] == res["cost"]["normal"]
    assert out["emergency_cost"] == res["cost"]["emergency"]
    # Copied, not recomputed: the split adds up exactly as PR2 stores it.
    assert out["normal_cost"] + out["emergency_cost"] == out["total"]
    assert out["emergency_cost"] > 0
    for k in (
        "expected_shortfall_mwh_per_yr",
        "critical_energy_mwh_per_yr",
        "time_base_h",
        "availability",
    ):
        assert out[k] == res[k], k
    assert out["time_base_h"] == 8760.0
    assert out["critical_loads"] == ["dc"]
    assert out["voll"] == 10_000.0
    assert out["common_cause"] == []
    # Every disclosure in full (D7).
    assert out["scope"] == res["scope"]
    assert out["truncated"] is False


def test_each_event_reads_its_inputs_and_its_result(solved):
    res = solved.meta[cd.META_KEY]["result"]["scenarios"]["grid_loss"]
    [ev] = V.read(solved)["events"]
    assert ev == {
        "name": "grid_loss",
        "kind": "grid_loss",
        "kind_label": "Grid loss",
        "frequency_per_year": 1.0,
        "duration_h": 8.0,
        "outaged": [{"kind": "Grid link", "name": "import"}],
        "outaged_total": 1,
        "weight": res["weight"],
        "cost": res["cost"],
        "covered": True,
        "served_share": res["served_share"],
        "expected_shortfall_mwh_per_yr": res["expected_shortfall_mwh_per_yr"],
        # DC 27 PR1: the stored series, re-checked (`test_contingency_dispatch_series_view`).
        "dispatch": {
            **res["dispatch"],
            "series_total": len(res["dispatch"]["series"]),
            "series_dropped": 0,
            "null_values": 0,
            "complete": True,
        },
        "dispatch_message": None,
    }
    assert ev["weight"] == pytest.approx(8.0 / 8760.0)


def test_a_saved_copy_reads_the_same(solved, tmp_path):
    path = tmp_path / "n.nc"
    solved.export_to_netcdf(path)
    assert V.read(pypsa.Network(path)) == V.read(solved)


def test_a_figure_that_is_not_a_finite_number_reads_unknown_never_zero(solved):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    rec["result"]["cost"]["emergency"] = float("nan")
    rec["result"]["availability"] = float("inf")
    rec["result"]["time_base_h"] = "x"
    rec["result"]["total"] = True  # a bool is not a number
    del rec["result"]["expected_shortfall_mwh_per_yr"]
    sc = rec["result"]["scenarios"]["grid_loss"]
    sc["covered"] = "yes"
    sc["cost"] = None
    n.meta = {cd.META_KEY: rec}
    out = V.read(n)
    assert out["emergency_cost"] is None
    assert out["availability"] is None
    assert out["time_base_h"] is None
    assert out["total"] is None
    assert out["expected_shortfall_mwh_per_yr"] is None
    assert out["normal_cost"] == rec["result"]["cost"]["normal"]
    [ev] = out["events"]
    assert (ev["covered"], ev["cost"]) == (None, None)


def test_an_event_without_a_result_reads_unknown(solved):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    rec["result"]["scenarios"] = {}
    n.meta = {cd.META_KEY: rec}
    [ev] = V.read(n)["events"]
    assert ev["name"] == "grid_loss"
    assert all(
        ev[k] is None
        for k in (
            "weight",
            "cost",
            "covered",
            "served_share",
            "expected_shortfall_mwh_per_yr",
        )
    )


@pytest.mark.parametrize(
    "rec",
    [
        "a string",
        [],
        {},
        {"inputs": {"scenarios": {"grid_loss": {}}}, "result": {}},
        {"inputs": {}},
        {"result": {}},
        {"inputs": [], "result": {}},
        {"inputs": {}, "result": None},
    ],
)
def test_a_record_that_cannot_be_read_says_so_never_off(rec):
    n = _site()
    n.meta = {cd.META_KEY: rec}
    assert V.read(n) == {
        "title": V.TITLE,
        "on": True,
        "readable": False,
        "message": V.UNREADABLE,
    }


def test_odd_kinds_and_outaged_entries_read_as_plain_words(solved):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    spec = rec["inputs"]["scenarios"][0]
    spec["kind"] = "meteor"
    spec["outaged"] = [
        ["Store", "h2"],
        ["Generator", "diesel"],
        ["bad"],
        "x",
        "xy",
        {"a": 1, "b": 2},
        ["Link", 5],  # a name that is not text
    ]
    n.meta = {cd.META_KEY: rec}
    [ev] = V.read(n)["events"]
    assert (ev["kind"], ev["kind_label"]) == (None, V.OTHER_KIND)
    assert ev["outaged"] == [
        {"kind": V.OTHER_ASSET, "name": "h2"},
        {"kind": "Unit", "name": "diesel"},
    ]


def test_an_empty_record_reads_no_events_and_the_common_cause_sources_as_stored():
    n = _site()
    n.meta = {
        cd.META_KEY: {
            "inputs": {
                "scenarios": None,
                "critical_loads": None,
                "common_cause": [
                    {
                        "group": "g",
                        "beta": 0.1,
                        "members": {"gt1": [1.0, 2.0], "bad": "x", 5: [1.0]},
                        "x": 1,
                    },
                    "junk",
                ],
            },
            "result": {},
        }
    }
    out = V.read(n)
    assert (out["on"], out["readable"], out["events"]) == (True, True, [])
    assert out["critical_loads"] == []
    assert out["common_cause"] == [
        {
            "group": "g",
            "beta": 0.1,
            "members": {"gt1": [1.0, 2.0], "bad": []},
            "members_total": 2,
        }
    ]
    assert out["normal_cost"] is None
    assert out["scope"] == {
        "coverage": None,
        "normal_stage": None,
        "network": None,
        "time_base": None,
        "not_modelled_not_credited": {"Store": [], "Link": []},
    }


def test_odd_stored_shapes_read_unknown_never_a_crash_or_letters():
    n = _site()
    n.meta = {
        cd.META_KEY: {
            "inputs": {
                "scenarios": [
                    {"name": ["x"], "kind": "grid_loss"},
                    {"kind": "unit_trip"},
                ],
                "critical_loads": "dc",
                "common_cause": {"a": 1},
            },
            "result": {"scenarios": {"None": {"cost": 5.0}}},
        }
    }
    out = V.read(n)
    assert [e["cost"] for e in out["events"]] == [None, None]
    assert (out["critical_loads"], out["common_cause"]) == ([], [])


@pytest.mark.parametrize("kind, label", sorted(V.KIND.items()))
def test_every_engine_kind_has_its_label(kind, label):
    assert kind in {"grid_loss", "unit_trip", "fuel_interruption", "common_cause"}
    n = _site()
    n.meta = {
        cd.META_KEY: {
            "inputs": {"scenarios": [{"name": "e", "kind": kind}]},
            "result": {},
        }
    }
    assert V.read(n)["events"][0]["kind_label"] == label


# ── the route ─────────────────────────────────────────────────────────────────


def test_the_route_serves_the_view_and_never_solves(client, monkeypatch, solved):
    install_network_into_backend(solved)
    from pypsa.optimization.optimize import OptimizationAccessor

    monkeypatch.setattr(
        OptimizationAccessor,
        "__call__",
        lambda *a, **k: pytest.fail("the route solved"),
    )
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json() == json.loads(json.dumps(V.read(solved)))
    assert r.json()["on"] is True


def test_the_route_writes_nothing_on_the_network(client, solved):
    install_network_into_backend(solved)
    from services.pypsa_service import PyPSAService

    n = PyPSAService.get_network()
    before = copy.deepcopy(n.meta)
    tables = {c: getattr(n, c).copy(deep=True) for c in ("generators", "links")}
    assert client.get(URL).json() == client.get(URL).json()
    assert n.meta == before
    for c, df in tables.items():
        pd.testing.assert_frame_equal(getattr(n, c), df)


def test_the_route_reads_off_for_a_run_without_events(client):
    install_network_into_backend(_plain())
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json() == {"title": V.TITLE, "on": False, "message": V.OFF}


def test_the_route_serves_the_finished_studys_solve(client, monkeypatch, solved):
    import routers.results as R
    from services import solve_snapshot, study_solve

    install_network_into_backend(_site())
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: False)
    monkeypatch.setattr(solve_snapshot, "for_stale_run", lambda live: None)
    monkeypatch.setattr(
        study_solve,
        "fallback",
        lambda *a: {"network": solved, "state": {}, "cfg": None},
    )
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Results-Source") == "study"
    assert r.json()["events"][0]["name"] == "grid_loss"


def test_the_route_is_204_with_nothing_solved(client):
    install_network_into_backend(_site())
    assert client.get(URL).status_code == 204


def test_the_route_is_409_while_a_solve_runs(client, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get(URL)
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "solver_in_flight"


def test_the_route_is_409_while_a_write_runs(client, monkeypatch):
    from services.network_read import NetworkBusy

    def busy(ctx, fn):
        raise NetworkBusy()

    monkeypatch.setattr("services.network_read.ctx_read", busy)
    r = client.get(URL)
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "network_busy"


def test_the_route_takes_no_write(client):
    assert client.post(URL).status_code == 405


def test_any_other_failure_is_not_swallowed(client, monkeypatch, solved):
    install_network_into_backend(solved)

    def boom(*a, **k):
        raise KeyError("x")

    monkeypatch.setattr(V, "read", boom)
    with pytest.raises(KeyError):
        client.get(URL)


# ── GK B (109) D2: a saved network's meta is file content ─────────────────────


def test_a_malformed_record_keeps_its_shape(solved):
    """Unknown keys go, wrong types read None, lists and texts are capped and the cut is said."""
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    rec["evil"] = {"x": 1}
    rec["result"]["evil"] = [1] * 10
    rec["result"]["objective"] = "5"  # text is not a number
    spec = rec["inputs"]["scenarios"][0]
    spec["extra"] = "x"
    spec["outaged"] = [["Link", f"l{i}"] for i in range(10_000)]
    rec["result"]["scenarios"]["grid_loss"]["extra"] = {"nested": [1, {"deep": 2}]}
    rec["result"]["scope"]["coverage"] = {"nested": "junk"}
    rec["result"]["scope"]["network"] = "x" * 10_000
    rec["result"]["scope"]["evil"] = "y"
    rec["result"]["scope"]["not_modelled_not_credited"] = {
        "Store": ["s", 1, None],
        "Bus": ["b"],
    }
    rec["inputs"]["critical_loads"] = ["dc" * 100]
    spec["kind"] = ["grid_loss"]  # unhashable
    rec["result"]["total"] = 10**400  # an int beyond float range
    n.meta = {cd.META_KEY: rec}
    out = V.read(n)
    assert out["total"] is None
    assert (out["events"][0]["kind"], out["events"][0]["kind_label"]) == (
        None,
        V.OTHER_KIND,
    )
    assert "evil" not in out and out["objective"] is None
    [ev] = out["events"]
    assert set(ev) == {
        "name",
        "kind",
        "kind_label",
        "frequency_per_year",
        "duration_h",
        "outaged",
        "outaged_total",
        "weight",
        "cost",
        "covered",
        "served_share",
        "expected_shortfall_mwh_per_yr",
        "dispatch",
        "dispatch_message",
    }
    assert len(ev["outaged"]) == V.LIST_CAP and out["truncated"] is True
    assert out["scope"]["coverage"] is None
    assert len(out["scope"]["network"]) == V.TEXT_CAP
    assert set(out["scope"]) == set(V.SCOPE_TEXTS) | {V.NOT_MODELLED}
    assert out["scope"][V.NOT_MODELLED] == {"Store": ["s"], "Link": []}
    assert out["critical_loads"] == [("dc" * 100)[: V.NAME_CAP]]
    json.dumps(out)


def test_a_list_at_its_cap_is_whole_not_truncated(solved):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    rec["inputs"]["scenarios"][0]["outaged"] = [
        ["Link", f"l{i}"] for i in range(V.LIST_CAP)
    ]
    n.meta = {cd.META_KEY: rec}
    out = V.read(n)
    assert len(out["events"][0]["outaged"]) == V.LIST_CAP
    assert out["truncated"] is False


def test_more_events_than_the_schema_takes_read_unreadable(solved):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    rec["inputs"]["scenarios"] = rec["inputs"]["scenarios"] * (V.MAX_EVENTS + 1)
    n.meta = {cd.META_KEY: rec}
    assert V.read(n)["readable"] is False
    rec["inputs"]["scenarios"] = rec["inputs"]["scenarios"][: V.MAX_EVENTS]
    assert len(V.read(n)["events"]) == V.MAX_EVENTS


# ── GK B (109) D3: the solve's basis ──────────────────────────────────────────


def test_the_route_reads_the_solves_inputs_not_an_edited_setting(client, solved):
    """The events come from the stored record, never from today's solver config."""
    import routers.simulation as sim_router

    install_network_into_backend(solved)
    sim_router._state["solver_config"] = _cfg(
        contingency_scenarios=[
            {"kind": "unit_trip", "frequency_per_year": 3.0, "duration_h": 1.0}
        ]
    )
    [ev] = client.get(URL).json()["events"]
    assert (ev["name"], ev["frequency_per_year"], ev["duration_h"]) == (
        "grid_loss",
        1.0,
        8.0,
    )


def test_the_route_serves_the_kept_copy_of_an_out_of_date_run(
    client, monkeypatch, solved
):
    import dataclasses

    import routers.results as R
    from services import solve_snapshot
    from services.solve_snapshot import _copy

    cfg = _cfg(contingency_scenarios=[GRID_LOSS])
    install_network_into_backend(_site())
    snap = _copy(solved)
    snap.meta[solve_snapshot.CFG_KEY] = json.dumps(dataclasses.asdict(cfg), default=str)
    snap.meta[solve_snapshot.BACKUP_KEY] = json.dumps(
        solve_snapshot._backup(solved, cfg)
    )
    monkeypatch.setattr(R, "_dispatch_ready", lambda n: False)
    monkeypatch.setattr(solve_snapshot, "for_stale_run", lambda live: snap)
    r = client.get(URL)
    assert r.status_code == 200, r.text
    assert r.headers.get("X-Results-State") == "out_of_date"
    assert r.json()["events"][0]["name"] == "grid_loss"


# ── GK B (109) D6: one validator for the form and chat ────────────────────────


def _locs(errors):
    return sorted((tuple(map(str, e["loc"]))[-2:], e["type"]) for e in errors)


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "grid_loss", "frequency_per_year": 0, "duration_h": 8.0},
        {"kind": "grid_loss", "frequency_per_year": 1.0, "duration_h": 8.0, "evil": 1},
        {"kind": "meteor", "frequency_per_year": 1.0, "duration_h": 8.0},
    ],
)
def test_the_form_route_and_chat_refuse_a_bad_event_alike(client, entry):
    from pydantic import ValidationError

    from services import chat_tools

    r = client.put(
        "/api/simulation/solver_config", json={"contingency_scenarios": [entry]}
    )
    assert r.status_code == 422, r.text
    with pytest.raises(ValidationError) as exc:
        chat_tools.update_solver_config({"contingency_scenarios": [entry]})
    assert _locs(r.json()["detail"]) == _locs(exc.value.errors())


# ── the plain words and the counts (DC 26 PR4; GK B (110) P7–P10) ─────────────


def _with(solved, edit):
    n = copy.copy(solved)
    rec = copy.deepcopy(solved.meta[cd.META_KEY])
    edit(rec)
    n.meta = {cd.META_KEY: rec}
    return V.read(n)


def test_the_view_restates_exactly_the_texts_the_engine_stores(solved):
    """ENGINE_TEXTS is the engine's stored scope, word for word: a change in the engine fails here (P7)."""
    stored = solved.meta[cd.META_KEY]["result"]["scope"]
    assert {k: stored[k] for k in V.SCOPE_TEXTS} == V.ENGINE_TEXTS
    assert set(V.SENTENCES) == set(V.ENGINE_TEXTS) == set(V.SCOPE_TEXTS)


def test_every_engine_text_has_its_plain_sentence(solved):
    out = V.read(solved)
    assert out["disclosures"] == {
        "coverage": V.SENTENCES["coverage"],
        "normal_stage": V.SENTENCES["normal_stage"],
        "network": "Network flows are not modelled during an event; the site is treated as one node.",
        "time_base": "Energy figures are per year (8,760 modelled hours).",
    }
    for text in out["disclosures"].values():
        for word in ("voll", "time_base_h", "copper plate", "stage 2", "corrective"):
            assert word not in text
    # The stored words still go out as stored (D7).
    assert out["scope"] == solved.meta[cd.META_KEY]["result"]["scope"]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "",
        "  ",
        5,
        ["x"],
        "copper plate: no network flows",
        V.ENGINE_TEXTS["network"] + " ",
    ],
)
def test_any_text_but_the_engines_gets_no_sentence(solved, bad):
    """A changed, partial, padded or non-text disclosure gets None: the page then shows the stored words."""

    def edit(rec):
        for k in V.SCOPE_TEXTS:
            rec["result"]["scope"][k] = bad

    out = _with(solved, edit)
    assert out["disclosures"] == {k: None for k in V.SCOPE_TEXTS}


def test_the_time_base_sentence_names_the_served_hours(solved):
    """Per year at 8,760 h, over N hours otherwise; unresolved when the base is not a finite number (UX (57))."""

    def base(h):
        return lambda rec: rec["result"].__setitem__("time_base_h", h)

    def said(h):
        return _with(solved, base(h))["disclosures"]["time_base"]

    assert said(8760.0) == "Energy figures are per year (8,760 modelled hours)."
    assert (
        said(168.0)
        == "Energy figures are over the run's 168 modelled hours, not a full year."
    )
    assert (
        said(4380.5)
        == "Energy figures are over the run's 4,380.50 modelled hours, not a full year."
    )
    # Only exactly 8,760 h reads per year: a leap year or a base a hair over is not a full year.
    assert (
        said(8784.0)
        == "Energy figures are over the run's 8,784 modelled hours, not a full year."
    )
    assert (
        said(8760.0000001)
        == "Energy figures are over the run's 8,760.00 modelled hours, not a full year."
    )
    for bad in ("8760", float("nan"), None):
        assert said(bad) == V.SENTENCES["time_base"]


def test_the_shortfall_is_over_the_time_base_as_the_sentence_says(tmp_path_factory):
    """ES = π·Σw·shed with π = f·D/8760 (engine docstring): over a 168 h base it is not scaled to a year (P7, P10)."""

    storage = str(_project(tmp_path_factory.mktemp("p")))
    real = cd.project_inputs
    mp = pytest.MonkeyPatch()
    mp.setattr(cd, "project_inputs", lambda storage_=None, **_: real(storage))
    try:
        n = _site()
        n.snapshot_weightings.loc[:, :] = 42.0  # four snapshots: a 168 h base
        n.generators.loc["diesel", "p_nom_max"] = (
            0.0  # nothing to cover with, so the event falls short
        )
        fn = build_lp_chain(n, _cfg(contingency_scenarios=[GRID_LOSS]), None)
        assert n.optimize(solver_name="highs", extra_functionality=fn)[0] == "ok"
        assert cd.finish(n) is not None
    finally:
        mp.undo()
    out = V.read(n)
    [ev] = out["events"]
    assert out["time_base_h"] == 168.0
    assert out["disclosures"]["time_base"] == (
        "Energy figures are over the run's 168 modelled hours, not a full year."
    )
    # The served weight is f·D/8760 whatever the base: "Share of the year" names it.
    assert ev["weight"] == pytest.approx(8.0 / 8760.0)
    shed = ev["expected_shortfall_mwh_per_yr"]
    critical = out["critical_energy_mwh_per_yr"]
    assert critical == pytest.approx(168.0 * 10.0)  # over the 168 h base, not a year
    assert ev["covered"] is False and shed > 0
    assert shed == pytest.approx(ev["weight"] * critical * (1 - ev["served_share"]))


def test_each_label_is_what_the_engine_selects(tmp_path_factory):
    """`not_modelled`: every Store, and every Link but an active grid import, so an inactive import is listed
    under the Link label and an active one never is (P8)."""
    n = _site()
    [imp] = cd.imports(n)
    n.add(
        "Link",
        "spare_import",
        bus0=n.links.at[imp, "bus0"],
        bus1=n.links.at[imp, "bus1"],
        p_nom=5,
    )
    n.links.loc["spare_import", ["eh_role", "active"]] = ["grid_import", False]
    n.add("Bus", "heat")
    n.add("Store", "tank", bus="heat", e_nom=1)
    listed = cd.not_modelled(n)
    assert imp not in listed["Link"] and "spare_import" in listed["Link"]
    assert listed["Store"] == ["tank"]
    assert "active grid imports" in V.NOT_MODELLED_LABELS["Link"]
    assert V.NOT_MODELLED_LABELS["Store"].startswith("Energy stores")


def test_each_list_counts_its_readable_items_and_shows_at_most_that(solved):
    """Total counts the readable items, before the cap; shown <= total; a malformed member is dropped and not
    counted; truncated is True exactly when some list shows fewer than its total (P9)."""
    cap = V.LIST_CAP

    def lists(n_loads, n_links, extra_bad):
        def edit(rec):
            bad = [None, 5, ["x"]] if extra_bad else []
            rec["inputs"]["critical_loads"] = [f"c{i}" for i in range(n_loads)] + bad
            rec["inputs"]["common_cause"] = [
                {
                    "group": "g",
                    "beta": 0.1,
                    "members": {**{f"m{i}": [1, 2] for i in range(n_links)}, 7: [1, 2]},
                }
            ] * n_links + ([None, "x"] if extra_bad else [])
            rec["inputs"]["scenarios"][0]["outaged"] = [
                ["Link", f"l{i}"] for i in range(n_links)
            ] + ([["Link"], "x", ["Link", 5]] if extra_bad else [])
            rec["result"]["scope"][V.NOT_MODELLED] = {
                "Store": bad,
                "Link": [f"l{i}" for i in range(n_links)] + bad,
            }

        return _with(solved, edit)

    def counts(out):
        [ev] = out["events"]
        [st, ln] = out["not_modelled"]
        pairs = [
            (len(out["critical_loads"]), out["critical_loads_total"]),
            (len(out["common_cause"]), out["common_cause_total"]),
            (len(ev["outaged"]), ev["outaged_total"]),
            (len(st["names"]), st["total"]),
            (len(ln["names"]), ln["total"]),
        ] + [(len(s["members"]), s["members_total"]) for s in out["common_cause"]]
        assert all(a <= b for a, b in pairs)
        assert out["truncated"] is any(a < b for a, b in pairs)
        return pairs

    # Malformed members are dropped and never counted: nothing reads as cut.
    out = lists(3, 3, extra_bad=True)
    assert counts(out)[:5] == [(3, 3), (3, 3), (3, 3), (0, 0), (3, 3)]
    assert out["truncated"] is False
    # At the cap: whole, even with malformed members past it.
    out = lists(cap, cap, extra_bad=True)
    assert counts(out)[:5] == [(cap, cap)] * 3 + [(0, 0), (cap, cap)]
    assert out["truncated"] is False
    # One readable item past the cap: shown is the cap, total says how many.
    out = lists(cap + 1, cap + 1, extra_bad=False)
    assert counts(out)[:5] == [(cap, cap + 1)] * 3 + [(0, 0), (cap, cap + 1)]
    assert out["common_cause"][0]["members_total"] == cap + 1
    assert out["truncated"] is True
