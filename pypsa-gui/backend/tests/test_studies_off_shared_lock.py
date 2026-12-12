"""
template-e2e 59 (2): the margin, coupling, frontier and FMEA-sweep studies run
on a private copy of the network under a lock of their own
(`private_study.enter_private_study`), so edits, autosaves and deletes of the
project no longer wait for them, and the live network is never solved by them
(except the one `restore="final"` apply of the margin and coupling loops).
Their records carry the study basis, so a sidecar edit reads them stale.
"""

from __future__ import annotations

import time

import pytest

# ── K2: the loop results are master's ────────────────────────────────────────
#
# The literals below were recorded by running each runner on master's code
# (before this change), on the existing fixtures named in each test.


def _r(x):
    return None if x is None else round(float(x), 4)


def _poll_url(client, url, timeout=600.0) -> dict:
    deadline = time.time() + timeout
    body = None
    while time.time() < deadline:
        r = client.get(url)
        assert r.status_code == 200, r.text
        body = r.json()
        if body.get("status") != "running":
            return body
        time.sleep(0.05)
    raise AssertionError(f"{url} never finished: {body!r}")


def _loop_summary(body, lever_key):
    return {
        "status": body["status"],
        "star": _r(body.get(lever_key)),
        "rows": [
            (
                _r(it.get("lever_value", it.get("eps_permyriad"))),
                it["solve_status"],
                _r(it["cost_eur"]),
                _r(it["ens_mwh"]),
                _r((it.get("mc") or {}).get("lole_hours")),
            )
            for it in body["iterations"]
        ],
    }


def _margin_run(client, install_network, **extra):
    from tests.test_adequacy_margin_loop import DRAWS, LOOP_URL, SEED, _setup

    _setup(client, install_network)
    body = {"target_lole_h": 4.0, "draws": DRAWS, "seed": SEED, "max_solves": 2}
    body.update(extra)
    r = client.post(LOOP_URL, json=body)
    assert r.status_code == 200, r.text
    return _poll_url(client, LOOP_URL)


def _coupling_run(client, install_network, **extra):
    from tests.test_adequacy_coupling_endpoint import DRAWS, LOOP_URL, SEED, _setup

    _setup(client, install_network)
    body = {
        "target_lole_h": 4.0,
        "draws": DRAWS,
        "seed": SEED,
        "max_solves": 2,
        "eps0": 50.0,
    }
    body.update(extra)
    r = client.post(LOOP_URL, json=body)
    assert r.status_code == 200, r.text
    return _poll_url(client, LOOP_URL)


def _frontier_run(client, install_network):
    from tests.test_adequacy_frontier import VOLL, _network

    install_network(_network())
    r = client.put(
        "/api/simulation/solver_config", json={"solver_name": "highs", "voll": VOLL}
    )
    assert r.status_code == 200, r.text
    r = client.post("/api/results/frontier", json={"targets_permyriad": [200.0, 50.0]})
    assert r.status_code == 200, r.text
    return _poll_url(client, "/api/results/frontier")


def _fmea_run(client, install_network):
    from tests.test_adequacy_sweep import VOLL, _network

    install_network(_network())
    r = client.put(
        "/api/simulation/solver_config", json={"solver_name": "highs", "voll": VOLL}
    )
    assert r.status_code == 200, r.text
    r = client.post("/api/results/fmea_sweep", json={"scenarios": []})
    assert r.status_code == 200, r.text
    return _poll_url(client, "/api/results/fmea_sweep")


def _frontier_summary(body):
    return {
        "status": body["status"],
        "knee": body.get("knee"),
        "points": [
            (
                _r(p.get("target_permyriad")),
                p.get("status"),
                _r((p.get("point") or {}).get("total_system_cost_eur")),
                _r((p.get("point") or {}).get("achieved_ens_mwh")),
            )
            for p in body["points"]
        ],
    }


def _fmea_summary(body):
    return {
        "status": body["status"],
        "rows": [
            (
                (r.get("failure_mode") or {}).get("name"),
                r.get("status"),
                _r(r.get("delta_eue_mwh")),
                _r(r.get("full_outage_eue_mwh")),
                _r((r.get("failure_mode") or {}).get("criticality_eur_per_year")),
            )
            for r in body["rows"]
        ],
    }


K2_MARGIN = {
    "status": "met",
    "star": 0.0001,
    "rows": [(0.0001, "ok", 42409.3375, 0.0, 0.4375)],
}
K2_COUPLING = {
    "status": "met",
    "star": 50.0,
    "rows": [(50.0, "ok", 42407.3059, 0.0, 0.4375)],
}
K2_FRONTIER = {
    "status": "done",
    "knee": 0,
    "points": [(200.0, "ok", 15321200.0, 24.0), (50.0, "ok", 15925700.0, 6.0)],
}
K2_FMEA = {"status": "done", "rows": [("tie", "ok", 8760.0, 438000.0, 26280000.0)]}


def _k2(name, got, want):
    assert got == want, (name, got)


@pytest.mark.live_solve
def test_k2_margin_loop_result_is_masters(client, install_network):
    _k2("MARGIN", _loop_summary(_margin_run(client, install_network), "lever_star"),
        K2_MARGIN)


@pytest.mark.live_solve
def test_k2_coupling_loop_result_is_masters(client, install_network):
    _k2("COUPLING", _loop_summary(_coupling_run(client, install_network), "eps_star"),
        K2_COUPLING)


@pytest.mark.live_solve
def test_k2_frontier_points_are_masters(client, install_network):
    _k2("FRONTIER", _frontier_summary(_frontier_run(client, install_network)),
        K2_FRONTIER)


@pytest.mark.live_solve
def test_k2_fmea_rows_are_masters(client, install_network):
    _k2("FMEA", _fmea_summary(_fmea_run(client, install_network)), K2_FMEA)
