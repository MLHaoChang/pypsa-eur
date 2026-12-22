"""DC 32: the chain feedback driver on the single-year data-centre template (`build_eh_datacenter`), with the real
sizing loop, RAM exchange and forward checks (`services/study_chain/feedback_template.py`). GK A (64) F8-F10, F12.

The template ships no firm-power settings, so the run assumes a 4 h battery credit and a 10 MW unit rating for
the extendable genset (`firm_power_bess_duration_h`, `firm_power_unit_mw`); the envelope has no swing, so the
smoothing check passes without a smoothing store."""

from __future__ import annotations

import hashlib
import logging
import threading

import pytest

from services.adequacy.portfolio import network_fingerprint
from services.adequacy import sizing_loop_runner as slr
from services.solver_service import SolverConfig
from services.study_chain import feedback as F
from services.study_chain import feedback_template as FT
from tests import test_sizing_loop_commercial as M
from tests import test_sizing_loop_runner as L

ENVELOPE = {
    "phases": [
        {
            "swing_mw": 0.0,
            "oscillation": {"amplitude_mw": 0.0, "period_s": 2.0},
            "checkpoint": {"depth_mw": 0.0, "duration_s": 1.0},
        }
    ],
    "max": {
        "swing_mw": 0.0,
        "oscillation_amplitude_mw": 0.0,
        "oscillation_period_s": 2.0,
        "tan_phi_swing": 0.1,
    },
}


@pytest.fixture(autouse=True)
def _quiet():
    logging.disable(logging.WARNING)
    yield
    logging.disable(logging.NOTSET)


def _setup(target=0.99, **kw):
    n = M._campus()
    cfg = SolverConfig(
        commercial=M._block(n, tariff=True),
        firm_power_bess_duration_h=4.0,
        firm_power_unit_mw={"genset_new": 10.0},
    )
    t = FT.Template(
        n,
        cfg,
        M._inputs(ramp_mw_per_min=1000.0, envelope=ENVELOPE),
        run_id="t",
        target_availability=target,
        **kw,
    )
    return n, t


def _run(t, **kw):
    return F.run_feedback(t.plan, t.checks(), derate_targets=t.derate_targets, **kw)


def _digest(n) -> str:
    h = hashlib.sha256()
    for comp in ("generators", "links", "storage_units", "stores", "loads", "buses"):
        h.update(getattr(n, comp).to_csv().encode())
    for comp in ("generators_t", "loads_t", "links_t", "storage_units_t"):
        for name, df in sorted(getattr(n, comp).items()):
            h.update(name.encode() + df.to_csv().encode())
    h.update(repr(getattr(n, "meta", None)).encode())
    return h.hexdigest()


def _tree(root) -> dict:
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_the_template_converges_within_four_rounds_with_cost_never_falling(tmp_path):
    n, t = _setup(storage_dir=tmp_path)
    before, fingerprint = _digest(n), network_fingerprint(n)
    (tmp_path / "sidecar.json").write_text('{"kept": true}')
    sidecars = _tree(tmp_path)
    out = _run(t)
    assert out["status"] == "converged", out["verdict"]
    assert len(out["rounds"]) <= 4
    costs = [r["plan"]["cost_eur"] for r in out["rounds"]]
    assert costs == sorted(costs)
    assert all("cost_drop" not in r for r in out["rounds"]) and out["warnings"] == []
    # Round 1 is the plain sizing run; the RAM floor and derates re-plan it.
    assert (
        "firm_cover_mw" in out["rounds"][0]["added"]
        and out["rounds"][-1]["added"] == {}
    )
    assert out["firm"]["k"] >= 1 and out["sources"]["firm"].startswith(
        "round 1 ram: RAM run t/r1/ram"
    )
    # GK A F9: the network handed in is the same object, unchanged.
    assert t.network is n and _digest(n) == before
    assert network_fingerprint(n) == fingerprint
    # ... and the plan, reading its sidecars from the project directory, leaves that directory as it was.
    assert _tree(tmp_path) == sidecars


def test_a_target_the_topology_cannot_meet_stops_not_converged_naming_ram():
    _, t = _setup(target=0.9999)
    out = _run(t)
    assert out["status"] == "not_converged" and "ram fails" in out["verdict"]
    assert len(out["rounds"]) <= 4


def test_two_runs_on_the_same_inputs_give_the_same_rounds():
    def table(out):
        return [
            (r["plan"]["cost_eur"], sorted(r["added"].items(), key=str))
            for r in out["rounds"]
        ]

    _, t1 = _setup()
    _, t2 = _setup()
    a, b = _run(t1), _run(t2)
    assert (
        table(a) == table(b) and a["firm"] == b["firm"] and a["derates"] == b["derates"]
    )


def test_a_stop_after_round_one_keeps_it():
    stop = threading.Event()
    _, t = _setup(stop_event=stop)
    saved = []

    def on_round(row):
        saved.append(row["round"])
        stop.set()

    out = _run(t, stop_event=stop, on_round=on_round)
    assert out["status"] == "aborted" and saved == [1] and len(out["rounds"]) == 1


def test_a_stop_inside_the_inner_sizing_loop_aborts_the_run_with_the_finished_rounds():
    stop = threading.Event()
    calls = []

    def sizing(*args, **kw):
        calls.append(1)
        if len(calls) == 2:
            stop.set()  # the stop lands as round 2's inner loop starts
        assert kw["stop_event"] is stop
        return slr.run_sizing(*args, **kw)

    _, t = _setup(stop_event=stop, sizing=sizing)
    out = _run(t)
    assert out["status"] == "aborted" and [r["round"] for r in out["rounds"]] == [1]


def test_a_larger_frozen_transformer_raises_the_plan_cost_and_flags_no_drop():
    """E8-01: each round's cost holds the transformer its full-year solve froze. A derated on-site unit moves the
    plan from 100 to 125 MVA; without the transformer in the cost the dearer round reads cheaper, and the run
    warns of a lost cut."""
    unit_cost = 100_000.0
    n = L._weak_flat_d()
    n.set_snapshots(n.snapshots[:24])
    n.snapshot_weightings.loc[:, "objective"] = 8760 / 24
    n.links.at["trafo", "capital_cost"] = unit_cost
    # Fuel just below the 75 EUR/MWh import, so the derate itself adds little cost.
    n.add("Generator", "onsite", bus="mv", p_nom=5.0, marginal_cost=74.9)
    t = FT.Template(
        n, L._config(), L._inputs(reduce=True), run_id="t", target_availability=0.9
    )
    frozen = []

    def derate_once(_plan, state):
        frozen.append(t.inner["final"]["frozen"]["trafo"])
        check = {"ok": True, "evaluated": 1, "source": "test"}
        if state["round"] == 1:
            check.update(ok=False, derates={"onsite": 0.1})
        return check

    out = F.run_feedback(
        t.plan, [("ram", derate_once)], derate_targets=t.derate_targets
    )
    assert out["status"] == "converged", out["verdict"]
    assert frozen == [100.0, 125.0]
    first, second = (r["plan"]["cost_eur"] for r in out["rounds"])
    assert second - first > 0.9 * 25.0 * unit_cost
    assert "cost_drop" not in out["rounds"][1] and out["warnings"] == []
