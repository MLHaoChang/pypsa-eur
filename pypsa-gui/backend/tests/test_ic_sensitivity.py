"""Business-case 20: the investment case's sensitivities without a solve — the
steps' signs and sizes, the record (one run at a time, no write after a stop,
concurrent steps), the chain (one job at a time, stopped by an abort or a
stale base) and the routes' refusals. The bars themselves are checked against
the investment case re-run by hand in `test_ic_sensitivity_e2e.py`."""

from __future__ import annotations

import dataclasses
import json
import threading
import types
import uuid

import pypsa
import pytest

from services.finance import sensitivity as S
from services import ic_sensitivity as ics

SENS = "/api/results/investment_case/sensitivities"


# ── the drivers and steps ──────────────────────────────────────────────────


def test_the_steps_are_stated_with_their_sizes():
    assert [(d.key, d.step, d.unit) for d in S.DRIVERS] == [
        ("ppa_price", 0.10, "%"),
        ("capex", 0.15, "%"),
        ("opex", 0.15, "%"),
        ("discount_rate", 0.01, "pp"),
        ("degradation", 0.0025, "pp/yr"),
    ]
    assert len(S.STEP_KEYS) == 10 and S.STEP_KEYS[:2] == (
        "ppa_price:low",
        "ppa_price:high",
    )
    assert S.signed_step("capex:low") == -0.15 and S.signed_step("capex:high") == 0.15
    assert S.factor("ppa_price:low") == pytest.approx(0.9)
    with pytest.raises(ValueError):
        S.factor("discount_rate:low")
    with pytest.raises(ValueError):
        S.split_key("capex:middle")


def _com():
    return {
        "contracts": [
            {"id": "a", "type": "ppa", "seller": "IPP ", "buyer": "x", "price": 60.0},
            {
                "id": "b",
                "type": "ppa",
                "seller": "y",
                "buyer": "ipp",
                "price": 40.0,
                "pricing": "market_plus_premium",
                "premium_eur_per_mwh": 5.0,
            },
            {"id": "c", "type": "ppa", "seller": "other", "buyer": "z", "price": 99.0},
            {"id": "d", "type": "cfd", "seller": "ipp", "buyer": "z", "strike": 70.0},
        ]
    }


def test_the_ppa_step_prices_only_the_owners_ppas_and_names_them():
    got, touched = S.ppa_step(_com(), "ipp", 0.9)
    by = {c["id"]: c for c in got["contracts"]}
    assert touched == ["a", "b"]
    assert by["a"]["price"] == pytest.approx(54.0)
    assert by["b"]["price"] == 40.0 and by["b"]["premium_eur_per_mwh"] == pytest.approx(
        4.5
    )
    assert by["c"]["price"] == 99.0 and by["d"]["strike"] == 70.0
    assert _com()["contracts"][0]["price"] == 60.0  # the input is not mutated
    with pytest.raises(S.StepRefused) as exc:
        S.ppa_step(_com(), "nobody", 1.1)
    assert exc.value.code == "no_ppa_contract"


def test_the_discount_rate_step_moves_the_wacc_by_a_point():
    assert S.discount_rate_step({"wacc_nominal": 0.07}, -0.01)[
        "wacc_nominal"
    ] == pytest.approx(0.06)
    assert S.discount_rate_step({"wacc_nominal": 0.07}, 0.01)[
        "wacc_nominal"
    ] == pytest.approx(0.08)
    with pytest.raises(S.StepRefused):
        S.discount_rate_step({"wacc_nominal": 0.005}, -0.01)
    with pytest.raises(S.StepRefused):
        S.discount_rate_step({}, 0.01)


def test_the_degradation_step_floors_at_zero_and_says_so():
    fin = {"degradation_by_asset": {"pv": 0.005, "bess": 0.0, "w": [0.004, 0.001]}}
    got, floored = S.degradation_step(fin, -0.0025)
    assert got["degradation_by_asset"] == {
        "pv": pytest.approx(0.0025),
        "bess": 0.0,
        "w": [pytest.approx(0.0015), 0.0],
    }
    assert floored == ["bess", "w"]
    got, floored = S.degradation_step(fin, 0.0025)
    assert (
        got["degradation_by_asset"]["bess"] == pytest.approx(0.0025) and floored == []
    )
    with pytest.raises(S.StepRefused):
        S.degradation_step({}, 0.0025)


# ── the network steps ──────────────────────────────────────────────────────


def _net():
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add(
        "Generator",
        "pv",
        bus="b",
        overnight_cost=1000.0,
        fom_cost=20.0,
        lifetime=25,
        p_nom_extendable=True,
        marginal_cost=1.0,
    )
    n.add(
        "Generator",
        "grid",
        bus="b",
        capital_cost=500.0,
        fom_cost=7.0,
        marginal_cost=50.0,
    )
    n.add("StorageUnit", "bess", bus="b", max_hours=2.0, marginal_cost=2.0, lifetime=25)
    from services.asset_schema.derive import apply_parts

    apply_parts(
        n,
        "StorageUnit",
        "bess",
        {
            "inv_power_overnight": 300.0,
            "inv_power_lifetime": 10.0,
            "inv_power_fom_share": 0.02,
            "inv_energy_overnight": 200.0,
            "inv_energy_lifetime": 25.0,
        },
        discount_rate=0.07,
    )
    return n


OWNED = [("Generator", "pv"), ("StorageUnit", "bess")]


def test_the_capex_step_moves_purchase_costs_and_holds_fixed_om():
    n = _net()
    fom0 = n.storage_units.at["bess", "fom_cost"]
    cap0 = n.storage_units.at["bess", "capital_cost"]
    assert ics.capex_step(n, OWNED, 1.15, 0.07) == ["pv", "bess"]
    assert n.generators.at["pv", "overnight_cost"] == pytest.approx(1150.0)
    assert n.generators.at["pv", "fom_cost"] == 20.0
    assert n.storage_units.at["bess", "inv_power_overnight"] == pytest.approx(345.0)
    assert n.storage_units.at["bess", "inv_energy_overnight"] == pytest.approx(230.0)
    assert n.storage_units.at["bess", "fom_cost"] == pytest.approx(fom0)
    assert n.storage_units.at["bess", "capital_cost"] == pytest.approx(cap0 * 1.15)
    # Not the owner's: untouched.
    assert n.generators.at["grid", "capital_cost"] == 500.0
    with pytest.raises(S.StepRefused):
        ics.capex_step(_net(), [("Generator", "nope")], 1.15, 0.07)


def test_the_opex_step_moves_marginal_and_fixed_om_only():
    n = _net()
    fom0 = n.storage_units.at["bess", "fom_cost"]
    cap0 = n.storage_units.at["bess", "capital_cost"]
    assert ics.opex_step(n, OWNED, 0.85, 0.07) == ["pv", "bess"]
    assert n.generators.at["pv", "fom_cost"] == pytest.approx(17.0)
    assert n.generators.at["pv", "marginal_cost"] == pytest.approx(0.85)
    assert n.generators.at["pv", "overnight_cost"] == 1000.0
    assert n.storage_units.at["bess", "marginal_cost"] == pytest.approx(1.7)
    assert n.storage_units.at["bess", "fom_cost"] == pytest.approx(fom0 * 0.85)
    assert n.storage_units.at["bess", "capital_cost"] == pytest.approx(cap0)
    assert n.generators.at["grid", "marginal_cost"] == 50.0


# ── the record ─────────────────────────────────────────────────────────────

BASE = {"assumptions_hash": "h", "fingerprint": "f", "npv": 1.0, "irr": 0.1}


def test_an_older_run_never_writes_over_a_newer_one(tmp_path):
    old = S.new_record(tmp_path, BASE)
    new = S.new_record(tmp_path, BASE)
    assert not S.set_step(tmp_path, old["run_id"], "capex:low", status="done", npv=5.0)
    assert S.set_step(tmp_path, new["run_id"], "capex:low", status="done", npv=7.0)
    rec = S.read_record(tmp_path)
    assert rec["run_id"] == new["run_id"] and rec["steps"]["capex:low"]["npv"] == 7.0


def test_a_stopped_run_takes_no_partial_result(tmp_path):
    rec = S.new_record(tmp_path, BASE)
    S.set_step(tmp_path, rec["run_id"], "ppa_price:low", status="done", npv=2.0)
    S.set_step(tmp_path, rec["run_id"], "ppa_price:high", status="running")
    S.stop(tmp_path, rec["run_id"], status="aborted")
    assert not S.set_step(
        tmp_path, rec["run_id"], "ppa_price:high", status="done", npv=3.0
    )
    got = S.read_record(tmp_path)
    assert got["status"] == "aborted"
    assert got["steps"]["ppa_price:low"] == {"status": "done", "npv": 2.0}
    assert got["steps"]["ppa_price:high"] == {"status": "stopped"}
    assert got["steps"]["degradation:high"] == {"status": "stopped"}


def test_concurrent_steps_all_land(tmp_path):
    rec = S.new_record(tmp_path, BASE)
    threads = [
        threading.Thread(
            target=S.set_step,
            args=(tmp_path, rec["run_id"], k),
            kwargs={"status": "done", "npv": float(i)},
        )
        for i, k in enumerate(S.STEP_KEYS)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = S.read_record(tmp_path)
    assert [got["steps"][k]["npv"] for k in S.STEP_KEYS] == [
        float(i) for i in range(10)
    ]
    assert S.next_step(got) is None
    assert S.finish_if_done(tmp_path, rec["run_id"])["status"] == "done"


# ── the chain ──────────────────────────────────────────────────────────────


class _Queue:
    def __init__(self):
        self.jobs = []

    def enqueue(self, name, *, project_key, storage_dir, run_id, key, user_id=None):
        job = types.SimpleNamespace(
            id=uuid.uuid4(),
            project_id=name,
            project_key=project_key,
            storage_dir=storage_dir,
            enqueued_by_user_id=user_id,
            solver_config_json=json.dumps({"run_id": run_id, "step": key}),
            kind=ics.KIND,
            status="queued",
        )
        self.jobs.append(job)
        return job, True


@pytest.fixture
def chain(tmp_path, monkeypatch):
    q = _Queue()
    monkeypatch.setattr(ics, "_enqueue", q.enqueue)
    calls = []

    def fake_eval(sd, name, base, key, stop_event, *, solve=None):
        calls.append(key)
        return {"npv": float(len(calls)), "irr": 0.1, "flags": []}

    monkeypatch.setattr(ics, "evaluate", fake_eval)
    rec = ics.start(
        project_name="P", project_key="o:u", storage_dir=str(tmp_path), base=BASE
    )
    return q, calls, rec, tmp_path


def _drain(q, *, after=None):
    """Run the queued jobs one by one, as the dispatcher does."""
    done = 0
    while done < len(q.jobs):
        job = q.jobs[done]
        status = ics.run_queued(job, threading.Event())
        done += 1
        if after:
            after(done)
        if status != "aborted":
            ics.chain(job)


def _fake_hydrate(monkeypatch, saves_while_reading: int):
    """A load that a save lands on during its first `saves_while_reading` reads."""
    import os

    from routers import projects

    calls = []

    def hydrate(ctx, src, name, **_kw):
        calls.append(name)
        if len(calls) <= saves_while_reading:
            tmp = src / "network.nc.tmp"
            tmp.write_bytes(os.urandom(8))
            os.replace(tmp, src / "network.nc")

    monkeypatch.setattr(projects, "_hydrate_context_from_disk", hydrate)
    return calls


def test_a_save_landing_during_the_load_is_read_again(tmp_path, monkeypatch):
    (tmp_path / "network.nc").write_bytes(b"saved")
    calls = _fake_hydrate(monkeypatch, saves_while_reading=1)
    ctx = ics._load_saved(str(tmp_path), "p")
    assert len(calls) == 2 and ctx.storage_dir == str(tmp_path)


def test_a_load_that_never_settles_is_stale(tmp_path, monkeypatch):
    (tmp_path / "network.nc").write_bytes(b"saved")
    calls = _fake_hydrate(monkeypatch, saves_while_reading=99)
    with pytest.raises(ics.StepStale, match="being saved"):
        ics._load_saved(str(tmp_path), "p")
    assert len(calls) == ics._LOAD_TRIES


def test_the_chain_queues_one_step_at_a_time_in_order(chain):
    q, calls, rec, sd = chain
    assert len(q.jobs) == 1  # never all ten at once
    seen = []
    _drain(q, after=lambda i: seen.append(len(q.jobs)))
    assert seen == list(range(1, 11))  # the next is queued only after a job ran
    assert calls == list(S.STEP_KEYS)
    got = S.read_record(sd)
    assert got["status"] == "done" and got["job_id"] == str(q.jobs[-1].id)
    assert all(s["status"] == "done" for s in got["steps"].values())


def test_an_abort_stops_the_chain(chain, monkeypatch):
    q, calls, rec, sd = chain
    aborted = []
    from services import solve_queue as sq

    monkeypatch.setattr(sq.solve_queue, "abort", lambda jid: aborted.append(jid))
    _drain(q, after=lambda i: ics.abort(str(sd)) if i == 3 else None)
    got = S.read_record(sd)
    assert got["status"] == "aborted" and len(calls) == 3 and len(q.jobs) == 3
    assert aborted == [q.jobs[-1].id]
    assert [got["steps"][k]["status"] for k in S.STEP_KEYS[3:]] == ["stopped"] * 7


def test_a_stale_base_stops_the_chain(chain, monkeypatch):
    q, calls, rec, sd = chain

    def stale(*a, **k):
        raise ics.StepStale("the saved project changed since the sensitivities started")

    monkeypatch.setattr(ics, "evaluate", stale)
    _drain(q)
    got = S.read_record(sd)
    assert got["status"] == "stale" and len(q.jobs) == 1
    assert got["stale_reason"].startswith("the saved project changed")


def test_a_failed_step_says_why_and_the_chain_goes_on(chain, monkeypatch):
    q, calls, rec, sd = chain
    real = ics.evaluate

    def one_fails(sd_, name, base, key, stop_event, *, solve=None):
        if key == "ppa_price:low":
            raise S.StepRefused(
                "no_ppa_contract", "the owner has no PPA with a price to change"
            )
        return real(sd_, name, base, key, stop_event)

    monkeypatch.setattr(ics, "evaluate", one_fails)
    _drain(q)
    got = S.read_record(sd)
    assert got["status"] == "done"
    assert got["steps"]["ppa_price:low"]["status"] == "failed"
    assert (
        got["steps"]["ppa_price:low"]["reason"]
        == "the owner has no PPA with a price to change"
    )
    assert got["steps"]["ppa_price:high"]["status"] == "done"


def test_a_job_of_a_replaced_run_writes_nothing(chain):
    q, calls, rec, sd = chain
    newer = S.new_record(sd, BASE)
    assert ics.run_queued(q.jobs[0], threading.Event()) == "aborted"
    ics.chain(q.jobs[0])
    assert calls == [] and len(q.jobs) == 1
    assert S.read_record(sd)["run_id"] == newer["run_id"]


# ── the routes' refusals ───────────────────────────────────────────────────


def test_the_routes_refuse_with_an_error_kind(client):
    assert client.get(SENS).status_code == 204
    r = client.post(SENS)
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "ic_sensitivity_no_case"
    )
    r = client.post(f"{SENS}/abort")
    assert (
        r.status_code == 409
        and r.json()["detail"]["error_kind"] == "ic_sensitivity_not_running"
    )


def test_every_refusal_kind_is_in_the_manifest():
    import re
    from pathlib import Path

    src = (
        Path(ics.__file__).read_text()
        + Path(__import__("routers.results").results.__file__).read_text()
    )
    kinds = set(re.findall(r'"(ic_sensitivity_[a-z_]+)"', src))
    frag = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "tool-error-kinds.d"
            / "claude-business-case-20-sensitivities.json"
        ).read_text()
    )["kinds"]
    assert kinds and kinds == set(frag)


# ── the edges the mutant run found untested ─────────────────────────────────


def test_an_unknown_step_is_refused():
    for key in ("foo:low", "capex:middle", "capex"):
        with pytest.raises(ValueError):
            S.split_key(key)


def test_a_priced_contract_that_is_not_a_ppa_is_left_alone():
    com = {
        "contracts": [
            {"id": "e", "type": "cfd", "seller": "ipp", "buyer": "z", "price": 70.0}
        ]
    }
    with pytest.raises(S.StepRefused):
        S.ppa_step(com, "ipp", 0.9)
    for empty in ({}, {"contracts": None}):
        with pytest.raises(S.StepRefused):
            S.ppa_step(empty, "ipp", 0.9)


def test_the_steps_reach_zero_exactly_without_a_refusal_or_floor():
    assert S.discount_rate_step({"wacc_nominal": 0.01}, -0.01)["wacc_nominal"] == 0.0
    got, floored = S.degradation_step({"degradation_by_asset": {"pv": 0.0025}}, -0.0025)
    assert got["degradation_by_asset"]["pv"] == 0.0 and floored == []
    with pytest.raises(S.StepRefused):
        S.degradation_step({"degradation_by_asset": None}, 0.0025)


def test_a_new_record_starts_running_with_every_step_queued(tmp_path):
    S.new_record(tmp_path, {"npv": 1.0})
    rec = S.read_record(tmp_path)
    assert rec["status"] == "running" and rec["finished_at"] is None
    assert rec["stale_reason"] is None and isinstance(rec["started_at"], float)
    assert rec["drivers"] == S.steps_stated() and rec["base"] == {"npv": 1.0}
    assert set(rec["steps"]) == set(S.STEP_KEYS)


def test_no_record_takes_no_update(tmp_path):
    assert S.update(tmp_path, "x", lambda rec: None) is None
    assert S.read_record(tmp_path) is None


def test_a_run_finishes_only_when_running_and_no_step_is_left(tmp_path):
    rid = S.new_record(tmp_path, {})["run_id"]
    assert S.finish_if_done(tmp_path, rid) is None  # steps still queued
    assert S.read_record(tmp_path)["status"] == "running"
    S.update(
        tmp_path,
        rid,
        lambda rec: rec["steps"].update({k: {"status": "done"} for k in S.STEP_KEYS}),
    )
    S.stop(tmp_path, rid, status="aborted")
    assert S.finish_if_done(tmp_path, rid) is None  # a stopped run stays stopped
    assert S.read_record(tmp_path)["status"] == "aborted"


def test_a_finished_run_cannot_be_stopped(tmp_path):
    rid = S.new_record(tmp_path, {})["run_id"]
    S.update(
        tmp_path,
        rid,
        lambda rec: rec["steps"].update(
            {k: {"status": "done", "npv": 1.0} for k in S.STEP_KEYS}
        ),
    )
    assert S.finish_if_done(tmp_path, rid)["status"] == "done"
    assert S.stop(tmp_path, rid, status="aborted") is None
    rec = S.read_record(tmp_path)
    assert rec["status"] == "done" and rec["steps"]["capex:low"]["npv"] == 1.0


def test_a_second_start_while_a_run_is_recorded_running_is_refused(chain, monkeypatch):
    from fastapi import HTTPException

    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    # The step's job has finished and `chain` has not queued the next one yet.
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda jid: {"status": "completed"})
    S.update(
        str(sd),
        rec["run_id"],
        lambda r: r["steps"]["ppa_price:low"].update(status="done"),
    )
    # Between two steps no job is queued: only the record says the run is on.
    with pytest.raises(HTTPException) as exc:
        ics.start(project_name="P", project_key="o:u", storage_dir=str(sd), base=BASE)
    assert exc.value.detail["error_kind"] == "ic_sensitivity_project_busy"
    assert S.read_record(str(sd))["run_id"] == rec["run_id"] and len(q.jobs) == 1


def test_a_start_the_queue_refuses_leaves_the_earlier_record(tmp_path, monkeypatch):
    from fastapi import HTTPException

    busy = types.SimpleNamespace(id=uuid.uuid4(), kind="solve", status="running")
    monkeypatch.setattr(ics, "_enqueue", lambda *a, **k: (busy, False))
    with pytest.raises(HTTPException):
        ics.start(
            project_name="P", project_key="o:u", storage_dir=str(tmp_path), base=BASE
        )
    assert S.read_record(str(tmp_path)) is None
    rid = S.new_record(str(tmp_path), BASE)["run_id"]
    S.update(str(tmp_path), rid, lambda r: r.update(status="done"))
    before = S.read_record(str(tmp_path))
    with pytest.raises(HTTPException) as exc:
        ics.start(
            project_name="P", project_key="o:u", storage_dir=str(tmp_path), base=BASE
        )
    assert exc.value.detail["error_kind"] == "ic_sensitivity_project_busy"
    assert S.read_record(str(tmp_path)) == before


# ── the step and queue edges the second mutant run found ─────────────────────


def test_the_opex_step_scales_a_marginal_cost_series_and_skips_absent_assets():
    import pandas as pd

    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1.0)
    n.generators_t.marginal_cost["g"] = pd.Series([10.0, 0.0], index=n.snapshots)
    owned = [("Generator", "g"), ("Generator", "gone")]
    assert ics.opex_step(n, owned, 0.85, 0.07) == ["g"]
    assert list(n.generators_t.marginal_cost["g"]) == pytest.approx([8.5, 0.0])


@pytest.mark.parametrize(("f", "want"), [(1.15, 5_472_664.0), (0.85, 4_064_056.0)])
def test_the_opex_step_reaches_the_solve_of_a_generator_with_a_fuel_curve(f, want):
    """E5-05: the solve writes the marginal and stand-by cost again from the curve, so the step moves its
    inputs. One 6 MW genset day standing for a year; the start costs stay put."""
    import queue
    import threading

    import pandas as pd

    from services.solver_service import SolverConfig, run_simulation

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=24, freq="h"))
    n.snapshot_weightings.loc[:] = 365.0
    n.add("Carrier", ["AC", "diesel"])
    n.add("Bus", "b", carrier="AC")
    n.add("Load", "l", bus="b", p_set=[2.0] * 6 + [0.0] * 6 + [5.0] * 8 + [0, 0, 3, 3])
    n.add(
        "Generator",
        "g",
        bus="b",
        carrier="diesel",
        p_nom=6.0,
        committable=True,
        p_min_pu=0.2,
        start_up_cost=100.0,
    )
    curve = dict(
        fuel_curve_slope=2.4,
        fuel_curve_no_load=0.2,
        fuel_price=80.0,
        om_cost_per_run_hour=12.0,
    )
    for col, v in curve.items():
        n.generators.loc["g", col] = v

    def cost():
        run = (threading.Lock(), threading.Event(), queue.SimpleQueue())
        status, _ = run_simulation(
            SolverConfig(), n, *run, state_update=lambda **kw: None
        )
        assert status in ("ok", "optimal")
        return n.objective

    assert cost() == pytest.approx(4_768_360.0)
    assert ics.opex_step(n, [("Generator", "g")], f, 0.07) == ["g"]
    g = n.generators.loc["g"]
    assert (g.fuel_price, g.om_cost_per_run_hour) == pytest.approx((80 * f, 12 * f))
    assert (g.fuel_curve_slope, g.fuel_curve_no_load) == (2.4, 0.2)
    assert g.start_up_cost == 100.0
    assert cost() == pytest.approx(want)


def test_the_opex_step_moves_the_om_per_mwh_beside_a_fuel_curve():
    from services import fuel_curve

    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "ccgt", bus="b", p_nom=10.0)
    cols = ["fuel_curve_slope", "fuel_curve_no_load", "fuel_price", "om_cost_per_mwh"]
    n.generators.loc["ccgt", cols] = [1.7, 0.0, 60.0, 5.61]
    fuel_curve.apply(n)
    assert n.generators.at["ccgt", "marginal_cost"] == pytest.approx(107.61)
    assert ics.opex_step(n, [("Generator", "ccgt")], 1.1, 0.07) == ["ccgt"]
    assert fuel_curve.apply(n) == []  # the solve finds the derived cost as it is
    assert n.generators.at["ccgt", "marginal_cost"] == pytest.approx(107.61 * 1.1)


def test_the_opex_step_counts_an_asset_as_touched_only_when_a_cost_moved():
    import pandas as pd

    n = pypsa.Network()
    n.set_snapshots(pd.RangeIndex(2))
    n.add("Bus", "b")
    n.add("Generator", ["free", "static"], bus="b", marginal_cost=[0.0, 40.0])
    zero = pd.DataFrame({"free": [0.0, 0.0], "static": [0.0, 0.0]}, n.snapshots)
    n.generators_t.stand_by_cost = zero
    owned = [("Generator", "free"), ("Generator", "static")]
    assert ics.opex_step(n, owned, 1.15, 0.07) == ["static"]
    assert n.generators.at["static", "marginal_cost"] == pytest.approx(46.0)


def test_the_opex_step_moves_a_run_hour_cost_and_a_typed_stand_by_cost():
    import pandas as pd

    from services import fuel_curve

    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Generator", ["om", "typed", "timed"], bus="b", p_nom=1.0, committable=True)
    n.generators.loc["om", ["marginal_cost", "om_cost_per_run_hour"]] = [50.0, 12.0]
    n.generators.loc["typed", ["stand_by_cost", "fuel_price"]] = [30.0, float("nan")]
    n.generators_t.stand_by_cost = pd.DataFrame({"timed": [5.0, 0.0]}, n.snapshots)
    fuel_curve.apply(n)
    owned = [("Generator", g) for g in ("om", "typed", "timed")]
    assert ics.opex_step(n, owned, 1.1, 0.07) == ["om", "typed", "timed"]
    assert fuel_curve.apply(n) == []  # the solve finds the derived costs as they are
    assert n.generators.at["om", "marginal_cost"] == pytest.approx(55.0)
    assert n.generators.at["om", "stand_by_cost"] == pytest.approx(13.2)
    assert n.generators.at["typed", "stand_by_cost"] == pytest.approx(33.0)
    assert n.generators_t.stand_by_cost["timed"].tolist() == pytest.approx([5.5, 0.0])


def test_an_owner_without_operating_costs_is_refused():
    n = pypsa.Network()
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=1.0)
    with pytest.raises(S.StepRefused) as exc:
        ics.opex_step(n, [("Generator", "g")], 1.15, 0.07)
    assert exc.value.code == "no_owner_opex"


def _job(sd, run_id, key="capex:low"):
    return types.SimpleNamespace(
        id=uuid.uuid4(),
        project_id="P",
        project_key="o:u",
        storage_dir=str(sd),
        enqueued_by_user_id=None,
        kind=ics.KIND,
        status="running",
        solver_config_json=json.dumps({"run_id": run_id, "step": key}),
    )


@pytest.mark.parametrize("state", ["other_run", "stopped"])
def test_a_job_of_a_run_that_is_not_running_does_nothing(tmp_path, monkeypatch, state):
    monkeypatch.setattr(ics, "evaluate", lambda *a, **k: pytest.fail("evaluated"))
    rid = S.new_record(str(tmp_path), BASE)["run_id"]
    if state == "stopped":
        S.stop(str(tmp_path), rid, status="aborted")
    job = _job(tmp_path, rid if state == "stopped" else "other")
    before = S.read_record(str(tmp_path))
    assert ics.run_queued(job, threading.Event()) == "aborted"
    assert S.read_record(str(tmp_path)) == before


def test_start_records_its_job_and_abort_needs_a_running_run(chain, monkeypatch):
    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    assert S.read_record(str(sd))["job_id"] == str(q.jobs[0].id)
    aborted = []
    monkeypatch.setattr(sq.solve_queue, "abort", lambda jid: aborted.append(jid))
    assert ics.abort(str(sd))["status"] == "aborted" and aborted == [q.jobs[0].id]
    assert ics.abort(str(sd)) is None and len(aborted) == 1
    assert ics.abort(str(sd / "none")) is None


def test_the_queue_job_carries_its_run_and_step(monkeypatch):
    from services import solve_queue as sq

    got = {}
    monkeypatch.setattr(
        sq.solve_queue,
        "enqueue_unique",
        lambda name, **kw: got.update(kw, name=name) or ("job", True),
    )
    assert ics._enqueue(
        "P", project_key="o:u", storage_dir="/x", run_id="r", key="capex:low"
    ) == ("job", True)
    assert json.loads(got["solver_config_json"]) == {"run_id": "r", "step": "capex:low"}
    assert got["kind"] == ics.KIND == "ic_sensitivity" and got["name"] == "P"


# ── GK B (80) #2280: the stale checks, a refused chain, a job gone from the queue


def _fake_saved(monkeypatch, *, h="h", fp="f", parts=None, dispatch_same=True):
    monkeypatch.setattr(
        ics, "_load_saved", lambda sd, name: types.SimpleNamespace(network="n")
    )
    monkeypatch.setattr(
        ics, "_saved_key", lambda ctx, digest: (h, parts or {"a": 1}, fp)
    )
    monkeypatch.setattr(ics, "same_dispatch", lambda live, saved: dispatch_same)


@pytest.mark.parametrize(
    "saved, why",
    [({"fp": "other"}, "saved project changed"), ({"h": "other"}, "inputs changed")],
)
def test_a_step_on_a_changed_saved_project_is_stale_and_solves_nothing(
    monkeypatch, saved, why
):
    _fake_saved(monkeypatch, **saved)
    with pytest.raises(ics.StepStale, match=why):
        ics.evaluate(
            "/x",
            "P",
            {"fingerprint": "f", "assumptions_hash": "h"},
            "capex:low",
            threading.Event(),
            solve=lambda *a, **k: pytest.fail("solved"),
        )


@pytest.mark.parametrize(
    "saved",
    [
        {"fp": "other"},
        {"parts": {"a": 2}},
        {"parts": {"a": 1, "b": 0}},
        {"dispatch_same": False},
    ],
)
def test_a_saved_project_unlike_the_open_one_is_no_base(monkeypatch, saved):
    _fake_saved(monkeypatch, **saved)
    with pytest.raises(ics.StepStale, match="save it first"):
        ics.saved_base(
            "/x",
            "P",
            live_network="n",
            live_parts={"a": 1, "dispatch": "x"},
            live_fingerprint="f",
            campus_digest=None,
        )


def test_the_saved_project_is_the_base_whatever_its_dispatch_digest(monkeypatch):
    _fake_saved(monkeypatch, parts={"a": 1, "dispatch": "y"})
    assert ics.saved_base(
        "/x",
        "P",
        live_network="n",
        live_parts={"a": 1, "dispatch": "x"},
        live_fingerprint="f",
        campus_digest=None,
    ) == ("h", "f")


def test_the_route_refuses_a_saved_project_unlike_the_open_one(
    client, session_ctx, monkeypatch, tmp_path
):
    from routers import results as R
    from services import dirty_state, workflow_tools
    from services.finance import investment_case_runner

    ctx = session_ctx(client)
    monkeypatch.setattr(ctx, "storage_dir", str(tmp_path), raising=False)
    monkeypatch.setattr(ctx, "loaded_project", "P", raising=False)
    monkeypatch.setattr(
        R, "_ics_stored_report", lambda: {"npv_at_wacc": 1.0, "assumptions_hash": "h"}
    )
    monkeypatch.setattr(R, "_ic_current_assumptions", lambda: (("h", {}), None))
    monkeypatch.setattr(
        investment_case_runner, "staleness", lambda *a, **k: {"stale": False}
    )
    monkeypatch.setattr(dirty_state, "is_dirty", lambda c: False)
    monkeypatch.setattr(
        R,
        "_ic_read_campus",
        lambda fin: types.SimpleNamespace(extras=None, digest=None),
    )
    monkeypatch.setattr(workflow_tools, "_network_copy", lambda n: n)
    monkeypatch.setattr(
        workflow_tools, "input_digest_set", lambda c, **k: ("f", frozenset({"f"}))
    )

    def differs(*a, **k):
        raise ics.StepStale(
            "the saved project differs from the open one: save it first"
        )

    monkeypatch.setattr(ics, "saved_base", differs)
    r = client.post(SENS)
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == {
        "error_kind": "ic_sensitivity_unsaved",
        "message": "the saved project differs from the open one: save it first",
    }
    assert S.read_record(str(tmp_path)) is None


def test_a_next_step_the_queue_refuses_makes_the_run_stale(chain, monkeypatch):
    q, calls, rec, sd = chain
    busy = types.SimpleNamespace(id=uuid.uuid4(), kind="solve", status="queued")
    monkeypatch.setattr(ics, "_enqueue", lambda *a, **k: (busy, False))
    job = q.jobs[0]
    assert ics.run_queued(job, threading.Event()) == "completed"
    ics.chain(job)
    got = S.read_record(str(sd))
    assert (
        got["status"] == "stale"
        and "another run of this project" in got["stale_reason"]
    )
    assert got["steps"][S.STEP_KEYS[0]]["status"] == "done"
    assert all(got["steps"][k]["status"] == "stale" for k in S.STEP_KEYS[1:])


@pytest.mark.parametrize(
    "job", [None, {"status": "aborted"}, {"status": "interrupted"}]
)
def test_a_run_whose_step_job_is_gone_reads_stopped_and_frees_the_start(
    chain, monkeypatch, job
):
    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda jid: job)
    got = ics.settle(str(sd))
    assert got["status"] == "aborted" and got["stale_reason"] == ics._GONE_REASON
    assert all(s["status"] == "stopped" for s in got["steps"].values())
    assert (
        ics.start(project_name="P", project_key="o:u", storage_dir=str(sd), base=BASE)[
            "status"
        ]
        == "running"
    )


@pytest.mark.parametrize("status", ["queued", "running", "completed", "failed"])
def test_a_run_whose_step_job_is_live_or_just_done_stays_running(
    chain, monkeypatch, status
):
    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda jid: {"status": status})
    assert ics.settle(str(sd))["status"] == "running"


def test_a_cancelled_step_job_stops_its_run_only(chain):
    q, _calls, rec, sd = chain
    ics.job_cancelled(_job(sd, "another-run"))
    assert S.read_record(str(sd))["status"] == "running"
    ics.job_cancelled(q.jobs[0])
    got = S.read_record(str(sd))
    assert got["status"] == "aborted" and got["stale_reason"] == ics._GONE_REASON


def test_the_queue_stops_the_run_of_a_step_cancelled_before_it_ran(chain, monkeypatch):
    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    monkeypatch.setattr(sq.solve_queue, "_claim", lambda job, ev, lq: "cancelled")
    monkeypatch.setattr(sq.solve_queue, "_finish", lambda job, status, **kw: None)
    monkeypatch.setattr(ics, "evaluate", lambda *a, **k: pytest.fail("evaluated"))
    sq.solve_queue._run_ic_sensitivity_job(q.jobs[0])
    assert S.read_record(str(sd))["status"] == "aborted"


def test_a_chain_that_raises_stops_the_run_and_frees_the_start(chain, monkeypatch):
    from services import solve_queue as sq

    q, _calls, rec, sd = chain
    monkeypatch.setattr(sq.solve_queue, "_claim", lambda job, ev, lq: "claimed")
    monkeypatch.setattr(sq.solve_queue, "_finish", lambda job, status, **kw: None)
    monkeypatch.setattr(sq.solve_queue, "get_job", lambda jid: {"status": "completed"})

    def broken(*a, **k):
        raise RuntimeError("queue down")

    monkeypatch.setattr(ics, "_enqueue", broken)
    sq.solve_queue._run_ic_sensitivity_job(q.jobs[0])
    got = S.read_record(str(sd))
    assert got["status"] == "aborted"
    assert got["stale_reason"] == "the next step could not be queued"
    assert got["steps"][S.STEP_KEYS[0]]["status"] == "done"
    monkeypatch.setattr(ics, "_enqueue", q.enqueue)
    assert (
        ics.start(project_name="P", project_key="o:u", storage_dir=str(sd), base=BASE)[
            "status"
        ]
        == "running"
    )


def test_the_route_reads_a_run_whose_step_job_is_gone_as_stopped(
    client, session_ctx, monkeypatch, tmp_path
):
    ctx = session_ctx(client)
    monkeypatch.setattr(ctx, "storage_dir", str(tmp_path), raising=False)
    rid = S.new_record(str(tmp_path), BASE)["run_id"]
    S.update(str(tmp_path), rid, lambda r: r.__setitem__("job_id", str(uuid.uuid4())))
    r = client.get(SENS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "aborted" and body["stale_reason"] == ics._GONE_REASON
    assert S.read_record(str(tmp_path))["status"] == "aborted"


def test_an_unsaved_project_is_refused_in_the_status_bars_words(client, monkeypatch):
    """Finance-2 walkthrough 04: the refusal reads the flag the status bar reads
    (`unsaved`, which a solve sets with no undoable edit), so it names unsaved
    changes, never "edits" the user did not make."""
    from routers import results as R
    from services import dirty_state
    from services.finance import investment_case_runner as icr
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(R, "_ics_stored_report", lambda: {"npv_at_wacc": 1.0})
    monkeypatch.setattr(R, "_ic_current_assumptions", lambda: (("h", {}), None))
    monkeypatch.setattr(
        icr, "staleness", lambda stored, current, reason=None: {"stale": False}
    )
    ctx = PyPSAService.get_active_context()
    ctx.adoptable = True  # for the session under test
    monkeypatch.setattr(ctx, "storage_dir", "/nonexistent", raising=False)
    monkeypatch.setattr(ctx, "loaded_project", "P", raising=False)
    dirty_state.mark_dirty(ctx)
    try:
        r = client.post(SENS)
    finally:
        dirty_state.clear(ctx)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["error_kind"] == "ic_sensitivity_unsaved"
    assert detail["message"] == (
        "save the project first: the steps solve its saved copy, "
        "and the open project has unsaved changes"
    )


def _solved_with_an_idle_battery():
    """A network shaped like a solve whose battery never dispatches: its
    `p` and `state_of_charge` are all 0.0 (the data-centre template's UPS
    and BESS, finance-2 walkthrough 04)."""
    import pandas as pd

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=10.0)
    n.add("StorageUnit", "bess", bus="b", p_nom=5.0)
    n.add("Load", "l", bus="b", p_set=4.0)
    n.generators_t.p = pd.DataFrame({"g": [4.0, 4.0, 4.0]}, index=n.snapshots)
    n.loads_t.p = pd.DataFrame({"l": [4.0, 4.0, 4.0]}, index=n.snapshots)
    zeros = pd.DataFrame({"bess": [0.0, 0.0, 0.0]}, index=n.snapshots)
    n.storage_units_t.p = zeros.copy()
    n.storage_units_t.state_of_charge = zeros.copy()
    n._objective = 12.0
    return n


def _saved_copy(n, tmp_path):
    path = tmp_path / "network.nc"
    n.export_to_netcdf(path)
    return pypsa.Network(path)


def test_a_solve_matches_its_saved_copy_when_a_unit_never_dispatches(tmp_path):
    # PyPSA writes only the columns that differ from the attribute's default,
    # so the idle battery's all-zero dispatch reloads as no column at all.
    live = _solved_with_an_idle_battery()
    saved = _saved_copy(live, tmp_path)
    assert saved.storage_units_t.p.shape[1] == 0  # the exporter's rule, the cause
    assert ics.same_dispatch(live, saved)


def test_a_saved_copy_missing_a_unit_that_did_dispatch_differs(tmp_path):
    live = _solved_with_an_idle_battery()
    saved = _saved_copy(live, tmp_path)
    live.storage_units_t.p.loc[live.snapshots[1], "bess"] = 1.5
    assert not ics.same_dispatch(live, saved)
    assert not ics.same_dispatch(saved, live)


def test_a_saved_copy_with_another_value_differs(tmp_path):
    live = _solved_with_an_idle_battery()
    saved = _saved_copy(live, tmp_path)
    saved.generators_t.p.loc[saved.snapshots[0], "g"] = 4.5
    assert not ics.same_dispatch(live, saved)


def test_an_idle_asset_only_one_side_has_still_differs(tmp_path):
    # GK B D2: only an asset both networks hold reads as default. A load has
    # no optimised capacity, so its `p` column is the only place it shows.
    import pandas as pd

    live = _solved_with_an_idle_battery()
    saved = _saved_copy(live, tmp_path)
    live.add("Load", "l2", bus="b", p_set=0.0)
    live.loads_t.p["l2"] = pd.Series(0.0, index=live.snapshots)
    assert not ics.same_dispatch(live, saved)
    assert not ics.same_dispatch(saved, live)


def test_a_table_one_side_lacks_is_left_as_it_is():
    live = _solved_with_an_idle_battery()
    a = live.storage_units_t.p
    assert ics._as_saved(live, live, "storage_units_t", "p", a, None) == (a, None)
    assert ics._as_saved(live, live, "storage_units_t", "p", None, a) == (None, a)


def test_a_step_leaves_only_the_binary_check_out(monkeypatch):
    """Its check could reach nobody; besides the stepped input every solver setting is the case's."""
    from services.solver_service import SolverConfig

    cfg = SolverConfig(
        process_uc="binary", mip_gap=0.03, finance={"wacc_nominal": 0.08}
    )
    ctx = types.SimpleNamespace(
        network=pypsa.Network(), solver_state={"solver_config": cfg}
    )
    _fake_saved(monkeypatch)
    monkeypatch.setattr(ics, "_load_saved", lambda sd, name: ctx)
    seen = []

    def solve(conf, *a, **kw):
        seen.append((conf, kw["uc_check"]))
        return "warning", "infeasible"

    with pytest.raises(ics.S.StepRefused, match="found no answer"):
        ics.evaluate(
            "/x",
            "P",
            {"fingerprint": "f", "assumptions_hash": "h"},
            "discount_rate:low",
            threading.Event(),
            solve=solve,
        )
    ((conf, uc_check),) = seen
    assert uc_check is False and conf.finance != cfg.finance
    assert dataclasses.replace(conf, finance=cfg.finance) == cfg
