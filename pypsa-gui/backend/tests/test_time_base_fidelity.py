"""
Time-base fidelity (DC chain 12, PR A): the figures, the score, the curves and the read-only route.
Hand years: 8760 hourly steps, a flat 3 MW renewable and a load of 10 MW, 20 MW in January and 30 MW on
1 January only, so the January medoid day is a plain 20 MW day.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from services import time_base_fidelity as F
from services.adequacy import stress_bundle as B
from tests.test_stress_bundle import _net

HOURLY = pd.date_range("2030-01-01", periods=8760, freq="h")


def _hand_net(snapshots=HOURLY, pv=0.2):
    ts = pd.DatetimeIndex(snapshots)
    load = np.full(len(ts), 10.0)
    load[ts.month == 1] = 20.0
    load[(ts.month == 1) & (ts.day == 1)] = 30.0
    return _net(load=load, pv=np.full(len(ts), pv), snapshots=snapshots)


def _metrics(rows):
    return {r["id"]: r for r in rows}


def test_error_per_metric_equals_a_hand_computation(tmp_path):
    out = F.build(_hand_net(), tmp_path)
    m = _metrics(out["metrics"])
    # net load: 1 Jan 27 MW, rest of January 17 MW, other months 7 MW
    assert m["severity"]["full"] == pytest.approx(27 * 24 + 17 * 720 + 7 * 8016)
    assert m["severity"]["full"] == pytest.approx(69000.0)
    assert m["severity"]["linked"] == pytest.approx(17 * 744 + 7 * 8016)
    assert m["severity"]["linked"] == pytest.approx(68760.0)
    assert m["severity"]["error_pct"] == pytest.approx(-240 / 69000 * 100)
    assert m["peak_net_load"]["full"] == pytest.approx(27.0)
    assert m["peak_net_load"]["linked"] == pytest.approx(17.0)
    assert m["peak_net_load"]["error_pct"] == pytest.approx(-10 / 27 * 100)
    assert m["renewable_yield"]["full"] == pytest.approx(3 * 8760)
    assert m["renewable_yield"]["error_pct"] == pytest.approx(0.0, abs=1e-9)
    assert (
        out["n_days"] == 12 and out["steps_linked"] == 288 and out["steps_full"] == 8760
    )
    assert out["score"]["value"] == 63 and out["score"]["band"] == "poor"
    assert out["score"]["worst_metric"] == "peak_net_load"
    assert out["score"]["worst_error_pct"] == pytest.approx(10 / 27 * 100)
    assert F.NOT_EVALUATED_NOTE in out["notes"]


def _row(i, err):
    return {
        "id": i,
        "label": i,
        "full": 1.0,
        "linked": 1.0,
        "error_pct": err,
        "reason": None,
    }


def test_the_metric_labels_are_the_words_the_view_shows(tmp_path):
    out = F.build(_hand_net(pv=0.0), tmp_path)
    assert [m["label"] for m in out["metrics"]] == [
        "Energy from other sources",
        "Peak net load",
        "Renewable yield",
    ]
    assert out["score"]["reason"].startswith("Renewable yield: ")


def test_the_score_is_the_worst_error_not_the_mean():
    s = F.score_from([_row("a", 1.0), _row("b", -9.0), _row("c", 0.0)])
    assert s["value"] == 91 and s["worst_metric"] == "b" and s["worst_error_pct"] == 9.0


def test_the_score_never_goes_below_zero():
    assert F.score_from([_row("a", -150.0)])["value"] == 0


def test_tolerance_and_band_edges_are_pinned():
    assert (F.TOLERANCE_PCT, F.FAIR_PCT) == (3, 10)
    for err, band in [(3.0, "good"), (3.01, "fair"), (-10.0, "fair"), (10.01, "poor")]:
        assert F.score_from([_row("a", err)])["band"] == band
    assert F.score_from([_row("a", 3.0)])["tolerance_pct"] == 3


def test_a_zero_full_value_gives_a_reason_and_no_score(tmp_path):
    out = F.build(_hand_net(pv=0.0), tmp_path)
    m = _metrics(out["metrics"])
    assert m["renewable_yield"]["error_pct"] is None
    assert "zero" in m["renewable_yield"]["reason"]
    assert out["score"]["value"] is None and out["score"]["band"] is None
    assert "Renewable yield" in out["score"]["reason"]


def test_every_missing_reason_is_kept():
    a = {**_row("a", None), "reason": "first reason."}
    b = {**_row("b", None), "reason": "second reason."}
    assert F.score_from([a, b])["reason"] == "first reason. second reason."
    assert (
        F.score_from([_row("a", float("nan")) | {"error_pct": None, "reason": "r"}])[
            "value"
        ]
        is None
    )


def test_a_non_finite_figure_has_no_error():
    row = F._error_row("x", "k", "X", {"k": float("inf")}, {"k": 1.0})
    assert row["error_pct"] is None and row["reason"]
    row = F._error_row("x", "k", "X", {"k": 0.0}, {"k": 0.0})
    assert row["error_pct"] is None


@pytest.mark.parametrize(
    "snapshots,total",
    [
        (pd.date_range("2030-01-01", periods=8760, freq="h"), 8760.0),
        (pd.date_range("2032-01-01", periods=8784, freq="h"), 8784.0),
        (pd.date_range("2030-01-01", periods=8760 * 4, freq="15min"), 8760.0),
    ],
)
def test_both_curves_end_at_the_same_total_hours(tmp_path, snapshots, total):
    n = _hand_net(snapshots)
    if len(snapshots) == 8760 * 4:
        n.snapshot_weightings.loc[:, :] = 0.25
    out = F.build(n, tmp_path)
    full, linked = out["duration_curves"]["full"], out["duration_curves"]["linked"]
    assert full["total_hours"] == pytest.approx(total) and linked[
        "total_hours"
    ] == pytest.approx(total)
    assert full["hours"][-1] == pytest.approx(total) and linked["hours"][
        -1
    ] == pytest.approx(total)
    assert len(full["hours"]) == len(snapshots)
    assert len(linked["hours"]) == out["steps_linked"]
    assert full["net_load_mw"] == sorted(full["net_load_mw"], reverse=True)
    assert out["steps_full"] == len(snapshots)


def test_the_full_side_uses_each_steps_own_weight(tmp_path):
    hourly = F.build(_hand_net(), tmp_path)
    q = pd.date_range("2030-01-01", periods=8760 * 4, freq="15min")
    n = _hand_net(q)
    n.snapshot_weightings.loc[:, :] = 0.25
    quarter = F.build(n, tmp_path)
    for k in ("severity", "peak_net_load", "renewable_yield"):
        a, b = _metrics(hourly["metrics"])[k], _metrics(quarter["metrics"])[k]
        assert b["full"] == pytest.approx(a["full"]) and b["linked"] == pytest.approx(
            a["linked"]
        )


def test_a_leap_year_judges_the_extra_day(tmp_path):
    out = F.build(
        _hand_net(pd.date_range("2032-01-01", periods=8784, freq="h")), tmp_path
    )
    assert _metrics(out["metrics"])["renewable_yield"]["full"] == pytest.approx(
        3 * 8784
    )


def test_full_year_metrics_use_the_bundles_own_formula():
    year = B.year_from_network(_hand_net())
    full = B.full_year_metrics(year)
    assert full["peak_net_load_mw"] == pytest.approx(27.0)
    assert set(full) == {"severity_mwh", "peak_net_load_mw", "renewable_yield_mwh"}


def test_stress_cases_and_traces_come_from_the_bundle(tmp_path):
    out = F.build(_hand_net(), tmp_path)
    assert [c["id"] for c in out["stress_cases"]] == ["best", "average", "worst"]
    assert sum(c["probability"] for c in out["stress_cases"]) == pytest.approx(1.0)
    assert [t["id"] for t in out["member_traces"]] == ["best", "average", "worst"]
    assert all(
        len(t["net_load_mw"]) == 288 == len(t["timestamps"])
        for t in out["member_traces"]
    )


def test_a_non_finite_linked_figure_has_no_error():
    row = F._error_row("x", "k", "X", {"k": 2.0}, {"k": float("nan")})
    assert row["error_pct"] is None and row["reason"]


def test_a_member_trace_is_load_times_multiplier_minus_renewable_times_multiplier():
    year = B.year_from_network(_hand_net())
    member = {
        "id": "m",
        "name": "M",
        "time_base": [
            {
                "start": year.timestamps[0].isoformat(),
                "load_multiplier": 2.0,
                "availability_multiplier": 0.5,
            }
        ],
    }
    t = F._trace(year, member)
    # 1 January: load 30, renewable 3 -> 2 * 30 - 0.5 * 3
    assert t["net_load_mw"] == [58.5] * 24 and len(t["timestamps"]) == 24


def test_refusals_are_in_plain_words():
    assert F.plain_refusal(
        ValueError("the stress bundle needs a single-period network")
    ).startswith("The time base needs")
    assert "bundle" not in F.plain_refusal(
        ValueError("stress bundle: 2030-03 is a partial month (3 of 31 whole days)")
    )
    assert "'" not in F.plain_refusal(ValueError("something else"))


@pytest.mark.parametrize(
    "make,word",
    [
        (
            lambda: _hand_net(pd.date_range("2030-01-01", periods=24 * 100, freq="h")),
            "partial month",
        ),
        (lambda: _hand_net(pd.RangeIndex(8760)), "timestamped"),
    ],
)
def test_unreadable_years_are_refused_by_name(tmp_path, make, word):
    with pytest.raises(ValueError, match=word):
        F.build(make(), tmp_path)


# ── the route ──────────────────────────────────────────────────────────


def _digest(root: pathlib.Path) -> dict:
    return {
        str(p.relative_to(root)): (
            p.stat().st_mtime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def _keyer(project_row):
    from services import project_registry

    return lambda name: project_registry.registry_key(project_row(name))


@pytest.fixture
def route(client, api_project, project_storage_dir, _keyer):
    """The route's URL, the project's resident context, a setter for its network and its storage dir."""
    from services import study_chain

    name = api_project("tbf_route")
    ctx = study_chain._resident(name, _keyer(name))
    assert ctx is not None
    cfg = ctx.solver_state["solver_config"]
    original = ctx.network
    cfg.lf_time_base = "monthly_linked"

    def get(network=None):
        if network is not None:
            ctx.network = network
        return client.get(f"/api/projects/{name}/time-base-fidelity")

    yield SimpleNamespace(
        get=get, ctx=ctx, cfg=cfg, dir=project_storage_dir(name), name=name
    )
    ctx.network = original
    cfg.lf_time_base = "clustered"


def _detail(r):
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert set(d) == {"error_kind", "message"}
    return d["message"]


def test_the_route_reads_a_whole_year_and_writes_nothing(route):
    before = _digest(route.dir)
    r = route.get(_hand_net())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["score"]["value"] == 63 and body["n_days"] == 12
    assert _digest(route.dir) == before


def test_not_linked_is_an_empty_state_not_a_4xx(route):
    route.cfg.lf_time_base = "clustered"
    r = route.get()
    assert r.status_code == 200, r.text
    assert r.json() == {
        "state": "not_linked",
        "error_kind": "time_base_not_linked",
        "message": "This project does not use linked representative days, so there is no time base to judge.",
    }


def test_not_open_is_refused_in_plain_words(route, monkeypatch):
    from services import study_chain

    monkeypatch.setattr(study_chain, "_resident", lambda *a: None)
    assert _detail(route.get()) == (
        "The project is not open, so its time base cannot be read."
    )


def test_a_multi_period_network_is_refused_in_plain_words(route):
    idx = pd.MultiIndex.from_product([[2030, 2040], HOURLY[:48]])
    assert _detail(route.get(_net(snapshots=idx))) == (
        "The time base needs a single-period project."
    )


def test_a_zero_weight_day_is_refused_in_plain_words(route):
    n = _hand_net()
    n.snapshot_weightings.loc[HOURLY[:24], :] = 0.0
    assert _detail(route.get(n)) == (
        "A day in the year has no weight, so the time base cannot be judged."
    )


def test_a_month_without_a_whole_day_is_refused_in_plain_words(route):
    keep = HOURLY[(HOURLY.month != 2) | (HOURLY.day == 1) & (HOURLY.hour < 12)]
    assert _detail(route.get(_hand_net(keep))) == (
        "Every month needs at least one whole day of snapshots."
    )


def test_bad_stress_settings_are_refused_without_their_keys(route):
    from services.adequacy import stress as ST

    (route.dir / ST.SIDECAR_NAME).write_text(
        json.dumps({"__schema__": ST.SCHEMA, "scenarios": [], "bundle": {"samples": 0}})
    )
    text = _detail(route.get(_hand_net()))
    assert text == (
        "The stress settings of this project cannot be used, so the stress cases cannot be built."
    )
    assert "samples" not in text


def test_a_write_in_flight_gives_network_busy(route, monkeypatch):
    from services import network_read

    monkeypatch.setattr(network_read, "WAIT_S", 0.05)
    route.ctx.write_epoch.begin()
    try:
        r = route.get(_hand_net())
    finally:
        route.ctx.write_epoch.end()
    assert r.status_code == 409 and r.json()["detail"]["error_kind"] == "network_busy"


def test_the_route_is_project_scoped(client):
    assert (
        client.get("/api/projects/no_such_project/time-base-fidelity").status_code
        == 404
    )
