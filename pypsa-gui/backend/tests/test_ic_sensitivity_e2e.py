"""Business-case 20: the investment case's sensitivities end to end on the
shipped IPP template (eh_ipp_hybrid): the project is created, solved, saved
and its investment case run through the routes as a user does; then
`POST /results/investment_case/sensitivities` queues ten chained re-solves
through the real run queue. Each bar is checked against an oracle that edits
the inputs itself (never `services.finance.sensitivity`'s steps) and runs
the investment case's own build on a copy (GK B (80) conditions 1, 2, 7)."""

from __future__ import annotations

import hashlib
import copy
import json
import time
from pathlib import Path

import pytest

TEMPLATE = "eh_ipp_hybrid"
NAME = "IPP sensitivities"
SENS = "/api/results/investment_case/sensitivities"


def _poll(pred, timeout: float, interval: float = 0.5):
    end = time.time() + timeout
    while time.time() < end:
        got = pred()
        if got:
            return got
        time.sleep(interval)
    raise AssertionError("timed out")


def _solve(client):
    r = client.post("/api/simulation/run")
    assert r.status_code == 200, r.text
    st = _poll(
        lambda: (lambda b: b if b.get("status") not in ("running", "queued") else None)(
            client.get("/api/simulation/status").json()
        ),
        600,
    )
    assert st.get("status") == "completed", st


def _run_case(client):
    r = client.post("/api/results/investment_case", json={})
    assert r.status_code == 200, r.text
    rec = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get("/api/results/investment_case").json()
        ),
        600,
    )
    assert rec["status"] == "done", rec
    return client.get(
        "/api/results/investment_case/report", params={"detail": "full"}
    ).json()


@pytest.fixture
def ipp(client, session_ctx):
    r = client.post(f"/api/projects/from_template/{TEMPLATE}", params={"name": NAME})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{NAME}")
    assert r.status_code == 200, r.text
    _solve(client)
    r = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    report = _run_case(client)
    root = Path(session_ctx(client).storage_dir)
    # The case's run evidence is published by a watcher thread that polls the
    # case status every 0.25 s (`run_evidence.watch_study_run`), so it can land
    # after the status reads done: wait for it, or the tree digest races it.
    _poll(
        lambda: (
            (
                not any(root.glob("run_evidence/*/running.json"))
                and any(root.glob("run_evidence/*/manifest.json"))
            )
            or None
        ),
        30,
        0.1,
    )
    return client, report, root


def _tree_digest(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _live_state(client, ctx) -> dict:
    """What a copy's re-solve must leave alone in the open project: its input
    fingerprint, its solve (the dispatch digest and the solver state's run
    keys) and what the app reports as the last run (GK B (80) C1). The run
    records and the saved results live under the project directory, which
    `_tree_digest` covers."""
    from services.dispatch_status import dispatch_digest
    from services.workflow_tools import _network_input_fingerprint

    state = ctx.solver_state
    return {
        "fingerprint": _network_input_fingerprint(ctx, exact=True),
        "dispatch": dispatch_digest(ctx.network),
        "solver_state": {
            k: repr(state.get(k))
            for k in sorted(state)
            if isinstance(state.get(k), (str, int, float, bool, type(None)))
        },
        "status": client.get("/api/simulation/status").json(),
    }


@pytest.mark.live_solve
def test_ten_chained_steps_write_only_their_record(ipp, session_ctx):
    client, report, root = ipp
    before = _tree_digest(root)
    live_before = _live_state(client, session_ctx(client))
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    body = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get(SENS).json()
        ),
        580,
        1.0,
    )
    assert body["status"] == "done", (body["stale_reason"], body["steps"])
    assert body["out_of_date"] is False
    assert body["base"]["npv"] == report["npv_at_wacc"]
    for key, step in body["steps"].items():
        assert step["status"] in ("done", "failed"), (key, step)
    after = _tree_digest(root)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed == {"investment_sensitivity.json"}, changed
    assert _live_state(client, session_ctx(client)) == live_before
    # A change to the case's inputs makes the run out of date, and a new run
    # is refused until the investment case is run again.
    fin = client.get("/api/simulation/finance").json()["finance"]
    r = client.put(
        "/api/simulation/finance", json={"finance": {**fin, "wacc_nominal": 0.09}}
    )
    assert r.status_code == 200, r.text
    assert client.get(SENS).json()["out_of_date"] is True
    r = client.post(SENS)
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "ic_sensitivity_case_stale"
    )
    print(
        "STEPS",
        json.dumps(
            {
                k: {
                    x: v[x]
                    for x in (
                        "assets",
                        "contracts",
                        "floored",
                        "wacc",
                        "npv",
                        "irr",
                        "status",
                        "reason",
                    )
                    if x in v
                }
                for k, v in body["steps"].items()
            }
        ),
        "BASE",
        body["base"],
    )


# ── the oracle: each bar against the investment case re-run by hand ─────────
#
# The oracle never calls `services.finance.sensitivity` or the step functions
# of `services.ic_sensitivity`: it makes the step's change through the
# app's own write routes (the component PUTs, which re-derive a composite
# asset's columns; the solver config; the finance inputs), solves, runs the
# investment case and reads its report, then puts the inputs back.

STEP_F = {"ppa_price": 0.10, "capex": 0.15, "opex": 0.15}


def _row(client, plural, name):
    rows = client.get(f"/api/network/{plural}").json()
    rows = rows.get("data", rows) if isinstance(rows, dict) else rows
    return next(r for r in rows if r.get("name") == name)


def _put(client, plural, name, body):
    bus = _row(client, plural, name)["bus"]
    r = client.put(
        f"/api/network/{plural}/{name}", json={"name": name, "bus": bus, **body}
    )
    assert r.status_code == 200, r.text


def _hand_edit(client, key):
    """Make step `key`'s change by hand; returns the undo."""
    driver, side = key.split(":")
    sign = -1.0 if side == "low" else 1.0
    if driver in STEP_F:
        f = 1.0 + sign * STEP_F[driver]
    if driver == "ppa_price":
        cfg = client.get("/api/simulation/solver_config").json()
        com = cfg["commercial"]
        new = {
            **com,
            "contracts": [
                {**c, "price": c["price"] * f}
                if c.get("type") == "ppa" and c.get("seller") == "ipp"
                else c
                for c in com["contracts"]
            ],
        }
        r = client.put("/api/simulation/solver_config", json={"commercial": new})
        assert r.status_code == 200, r.text
        return lambda: client.put(
            "/api/simulation/solver_config", json={"commercial": com}
        )
    if driver in ("discount_rate", "degradation"):
        fin = client.get("/api/simulation/finance").json()["finance"]
        if driver == "discount_rate":
            new = {**fin, "wacc_nominal": fin["wacc_nominal"] + sign * 0.01}
        else:
            new = {
                **fin,
                "degradation_by_asset": {
                    a: v if a == "bess" else max(0.0, v + sign * 0.0025)
                    for a, v in fin["degradation_by_asset"].items()
                },
            }
        r = client.put("/api/simulation/finance", json={"finance": new})
        assert r.status_code == 200, r.text
        return lambda: client.put("/api/simulation/finance", json={"finance": fin})
    gens = {g: _row(client, "generators", g) for g in ("wind_farm", "pv_plant")}
    bess = _row(client, "storage_units", "bess")
    if driver == "capex":
        for g, row in gens.items():
            _put(client, "generators", g, {"overnight_cost": row["overnight_cost"] * f})
        _put(
            client,
            "storage_units",
            "bess",
            {
                "inv_power_overnight": bess["inv_power_overnight"] * f,
                "inv_energy_overnight": bess["inv_energy_overnight"] * f,
                "inv_power_fom_share": bess["inv_power_fom_share"] / f,
            },
        )
        undo_b = {
            k: bess[k]
            for k in (
                "inv_power_overnight",
                "inv_energy_overnight",
                "inv_power_fom_share",
            )
        }
        undo_g = {
            g: {"overnight_cost": row["overnight_cost"]} for g, row in gens.items()
        }
    else:  # opex
        for g, row in gens.items():
            _put(client, "generators", g, {"fom_cost": row["fom_cost"] * f})
        _put(
            client,
            "storage_units",
            "bess",
            {
                "marginal_cost": bess["marginal_cost"] * f,
                "inv_power_fom_share": bess["inv_power_fom_share"] * f,
            },
        )
        undo_b = {
            "marginal_cost": bess["marginal_cost"],
            "inv_power_fom_share": bess["inv_power_fom_share"],
        }
        undo_g = {g: {"fom_cost": row["fom_cost"]} for g, row in gens.items()}

    def undo():
        for g, body in undo_g.items():
            _put(client, "generators", g, body)
        _put(client, "storage_units", "bess", undo_b)

    return undo


@pytest.mark.live_solve
def test_each_bar_equals_the_case_re_run_by_hand(ipp, session_ctx):
    client, report, _root = ipp
    assert client.post(SENS).status_code == 200
    body = _poll(
        lambda: (lambda b: b if b.get("status") != "running" else None)(
            client.get(SENS).json()
        ),
        300,
        1.0,
    )
    assert body["status"] == "done", (body["stale_reason"], body["steps"])
    assert body["base"]["npv"] == report["npv_at_wacc"]
    steps = body["steps"]
    # The PPA step names the contracts it priced. bess states 0 %/yr: it follows its wear curve, and
    # neither step gives it a rate instead (E5-23).
    assert sorted(steps["ppa_price:low"]["contracts"]) == ["ppa_pv", "ppa_wind"]
    assert steps["degradation:low"]["floored"] == []
    assert steps["degradation:high"]["floored"] == []
    # The WACC enters no network input (the LP annuitises with the solver's own
    # rate): its steps re-solve to the base dispatch, so the IRR is the base's.
    for side in ("low", "high"):
        assert steps[f"discount_rate:{side}"]["irr"] == pytest.approx(
            report["project_irr_post_tax"], rel=1e-12
        )
    # A cost typed in the app counts as the case's own money; a step moves the library's price, which stays
    # one of its recorded year (MONEY-YEAR-2). So the hand edit keeps where each price came from.
    meta = session_ctx(client).network.meta
    recorded = copy.deepcopy(meta["asset_params"])
    for key in steps:
        undo = _hand_edit(client, key)
        session_ctx(client).network.meta["asset_params"] = copy.deepcopy(recorded)
        try:
            _solve(client)
            got = _run_case(client)
        finally:
            undo()
            session_ctx(client).network.meta["asset_params"] = copy.deepcopy(recorded)
        assert steps[key]["npv"] == pytest.approx(got["npv_at_wacc"], rel=1e-9), key
        assert steps[key]["irr"] == pytest.approx(
            got["project_irr_post_tax"], rel=1e-9
        ), key


@pytest.mark.live_solve
def test_an_unchanged_copy_re_solved_gives_the_reports_npv(ipp, monkeypatch):
    """GK B (80) C2: the step's own path (load the saved project, check its
    base, re-solve the copy, price the case) with a zero step reproduces the
    report the sensitivities start from."""
    import threading

    from services.finance import irr_note
    from services.finance import sensitivity as S
    from services import ic_sensitivity as ics

    client, report, root = ipp
    got: dict = {}
    monkeypatch.setattr(
        ics, "start", lambda **kw: got.update(kw) or {"status": "running"}
    )
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    monkeypatch.setattr(S, "signed_step", lambda key: 0.0)
    # With no limits every IRR above 0 has its note (IRR-NOTE-1).
    monkeypatch.setattr(irr_note, "FIRST_PAYMENT_SHARE", 9.0)
    monkeypatch.setattr(irr_note, "IRR_FALL", -9.0)
    out = ics.evaluate(
        str(root), got["project_name"], got["base"], "capex:high", threading.Event()
    )
    assert out["assets"], out
    assert out["npv"] == pytest.approx(report["npv_at_wacc"], rel=1e-9)
    assert out["irr"] == pytest.approx(report["project_irr_post_tax"], rel=1e-9)
    assert out["irr"] > 0 and out["irr_note"].startswith("The first payment is ")
    assert out["irr_note_figures"].endswith(f" instead of {100 * out['irr']:.1f} %")


@pytest.mark.live_solve
def test_the_data_centre_case_starts_its_sensitivities(client, session_ctx):
    """Finance-2 walkthrough 04: the data-centre template's UPS and BESS never
    dispatch, so their all-zero columns are not in the saved file; the saved
    copy is still the open project's solve, and the run starts."""
    name = "DC sensitivities"
    r = client.post("/api/projects/from_template/eh_datacenter", params={"name": name})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/projects/{name}").status_code == 200
    _solve(client)
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text
    _run_case(client)
    r = client.post(SENS)
    assert r.status_code == 200, r.text
    r = client.post(f"{SENS}/abort")
    assert r.status_code == 200, r.text
    _poll(lambda: client.get(SENS).json().get("status") != "running" or None, 120, 0.5)
