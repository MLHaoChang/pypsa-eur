"""The results view and route of the generator-contingency SCUC (DC study chain 22, PR B):
`services/solver/scuc_view.py`, `routers/scuc.py`."""

from __future__ import annotations

import json

import pypsa
import pytest

from services.solver import scuc, scuc_view
from services.solver.operational import run_windows
from services.solver_service import SolverConfig
from tests.conftest import install_network_into_backend
from tests.test_scuc import ON, _fleet, _solve


def _record(n) -> dict:
    return scuc_view.read(n)


def test_a_run_without_scuc_reads_off():
    n = _fleet()
    out = _record(n)
    assert out == {"title": scuc_view.TITLE, "on": False, "message": scuc_view.OFF}


def test_a_solved_run_names_its_losses_and_runtime():
    n = _fleet()
    _solve(n, ON)
    out = _record(n)
    assert out["on"] is True
    assert out["response_min"] == scuc.DEFAULT_RESPONSE_MIN
    assert out["losses"] == [{"kind": "Unit", "name": f"g{i}"} for i in (1, 2, 3)]
    (w,) = out["windows"]
    assert w["window"] is None and w["snapshots"] == len(n.snapshots)
    assert out["rows"] == w["rows"] == 3 * len(n.snapshots)
    rec = n.meta[scuc.META_KEY]
    assert out["build_s"] == pytest.approx(rec["build_s"])
    assert out["solve_s"] == pytest.approx(rec["solve_s"])


def test_every_rolling_window_is_shown():
    n = _fleet(hours=6)
    fn = scuc._wrap_with_scuc(n, None, SolverConfig(**ON))
    run_windows(
        n,
        horizon=2,
        overlap=0,
        reference=True,
        solver_name="highs",
        extra_functionality=fn,
    )
    scuc.finish(n)
    out = _record(n)
    assert [w["window"] for w in out["windows"]] == [0, 1, 2]
    assert out["rows"] == sum(w["rows"] for w in out["windows"])
    assert out["solve_s"] == pytest.approx(sum(w["solve_s"] for w in out["windows"]))


def test_a_build_whose_solve_never_ended_leaves_the_total_open():
    """A partial sum would under-report the runtime."""
    n = _fleet()
    n.meta[scuc.META_KEY] = {
        "response_min": 10.0,
        "contingencies": [
            {"component": "Link", "name": "imp"},
            {"component": "StorageUnit", "name": "b"},
        ],
        "builds": [
            {"window": 0, "snapshots": 2, "rows": 4, "build_s": 0.5, "solve_s": 1.0},
            {
                "window": 1,
                "snapshots": 2,
                "rows": 4,
                "build_s": 0.25,
                "solve_s": None,
                "_built_at": 3.0,
            },
        ],
    }
    out = _record(n)
    assert out["losses"] == [
        {"kind": "Grid link", "name": "imp"},
        {"kind": "Battery", "name": "b"},
    ]
    assert out["build_s"] == pytest.approx(0.75)
    assert out["solve_s"] is None
    assert "_built_at" not in out["windows"][1]


def test_the_engine_label_never_reaches_the_payload():
    n = _fleet()
    _solve(n, ON)
    for out in (_record(n), _record(_fleet())):
        assert scuc.LABEL not in json.dumps(out)
        assert "SCUC" not in json.dumps(out)


def test_the_record_survives_a_save_and_reopen(tmp_path):
    n = _fleet()
    _solve(n, ON)
    path = tmp_path / "n.nc"
    n.export_to_netcdf(path)
    back = pypsa.Network(path)
    assert _record(back) == _record(n)


# ── the route ───────────────────────────────────────────────────────────────


def test_the_route_reads_the_active_network_and_never_solves(client, monkeypatch):
    n = _fleet()
    _solve(n, ON)
    install_network_into_backend(n)
    from pypsa.optimization.optimize import OptimizationAccessor

    monkeypatch.setattr(
        OptimizationAccessor,
        "__call__",
        lambda *a, **k: pytest.fail("the route solved"),
    )
    r = client.get("/api/results/scuc")
    assert r.status_code == 200, r.text
    assert r.json() == json.loads(json.dumps(_record(n)))


def test_the_route_reads_off_without_a_record(client):
    install_network_into_backend(_fleet())
    r = client.get("/api/results/scuc")
    assert r.status_code == 200, r.text
    assert r.json()["on"] is False


def test_the_route_is_409_while_a_solve_runs(client, monkeypatch):
    import routers.results as R

    monkeypatch.setattr(R, "_solver_in_flight", lambda: True)
    r = client.get("/api/results/scuc")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "solver_in_flight"


def test_the_route_is_409_while_a_write_runs(client, monkeypatch):
    from services.network_read import NetworkBusy

    def busy(ctx, fn):
        raise NetworkBusy()

    monkeypatch.setattr("services.network_read.ctx_read", busy)
    r = client.get("/api/results/scuc")
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "network_busy"


def test_the_route_is_get_only(client):
    assert client.post("/api/results/scuc").status_code == 405


def test_the_card_title_is_the_settings_plain_name():
    """The Results card, the Solver settings sub-block and the catalogue name the setting one way (UX 40/41)."""
    from pathlib import Path

    names = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "frontend/src/catalogue/modelNames.generated.json"
        ).read_text(encoding="utf-8")
    )
    assert names["reliability"]["scuc"] == scuc_view.TITLE
    assert scuc_view.TITLE in scuc_view.OFF


def test_a_malformed_record_reads_safely():
    """Missing lists and counts read as empty; a time that is not a finite, non-negative number reads as None;
    no build at all leaves the totals open rather than 0."""
    n = _fleet()
    n.meta[scuc.META_KEY] = {
        "response_min": 10.0,
        "contingencies": None,
        "builds": None,
    }
    out = _record(n)
    assert out["losses"] == [] and out["windows"] == [] and out["rows"] == 0
    assert out["build_s"] is None and out["solve_s"] is None
    n.meta[scuc.META_KEY] = {
        "response_min": 10.0,
        "builds": [
            {"build_s": 0.0, "solve_s": float("inf")},
            {"build_s": -1.0, "solve_s": float("nan")},
        ],
    }
    out = _record(n)
    assert [(w["snapshots"], w["rows"]) for w in out["windows"]] == [(0, 0), (0, 0)]
    assert [w["build_s"] for w in out["windows"]] == [0.0, None]
    assert [w["solve_s"] for w in out["windows"]] == [None, None]
    assert out["losses"] == []


def test_an_unmapped_component_never_shows_its_class_name():
    n = _fleet()
    n.meta[scuc.META_KEY] = {
        "response_min": 10.0,
        "contingencies": [
            {"component": "Store", "name": "tank"},
            {"component": None, "name": "x"},
        ],
        "builds": [],
    }
    out = _record(n)
    assert out["losses"] == [
        {"kind": scuc_view.OTHER, "name": "tank"},
        {"kind": "Asset", "name": "x"},
    ]
    assert "Store" not in json.dumps(out) and "None" not in json.dumps(
        out["losses"][1]["kind"]
    )


def test_an_unreadable_count_reads_as_zero():
    n = _fleet()
    n.meta[scuc.META_KEY] = {
        "response_min": 10.0,
        "builds": [
            {"snapshots": "many", "rows": float("nan"), "build_s": 0.1, "solve_s": 0.2},
            {"snapshots": -3, "rows": "12", "build_s": 0.1, "solve_s": 0.2},
            {"snapshots": float("inf"), "rows": 0, "build_s": 0.1, "solve_s": 0.2},
        ],
    }
    out = _record(n)
    assert [(w["snapshots"], w["rows"]) for w in out["windows"]] == [
        (0, 0),
        (0, 12),
        (0, 0),
    ]
    assert out["rows"] == 12


@pytest.mark.parametrize(
    "odd", [float("nan"), float("inf"), 10**400, "\ud800", [1], {"a": 1}, None, -1]
)
def test_a_damaged_record_of_a_project_file_still_gives_an_answer(odd):
    n = _fleet()
    part = {"component": odd, "name": odd, "kind": odd}
    build = dict.fromkeys(("window", "snapshots", "rows", "build_s", "solve_s"), odd)
    n.meta["scuc"] = {
        "response_min": odd,
        "contingencies": [part, odd],
        "not_covered": [part, odd],
        "builds": [build, odd],
    }
    json.dumps(_record(n), allow_nan=False, ensure_ascii=False).encode()
    n.meta["scuc"] = dict.fromkeys(n.meta["scuc"], odd)
    json.dumps(_record(n), allow_nan=False, ensure_ascii=False).encode()


def test_a_total_that_is_no_finite_number_reads_as_none():
    n = _fleet()
    build = {"build_s": 1e308, "solve_s": 1.0}
    n.meta[scuc.META_KEY] = {"response_min": 10.0, "builds": [build, build]}
    out = _record(n)
    assert out["build_s"] is None and out["solve_s"] == 2.0
