"""DC 32: the chain feedback driver on the single-year data-centre template (`build_eh_datacenter`), with the real
sizing loop, RAM exchange and forward checks (`services/study_chain/feedback_template.py`). GK A (64) F8-F10, F12.

The template ships no firm-power settings, so the run assumes a 4 h battery credit and a 10 MW unit rating for
the extendable genset (`firm_power_bess_duration_h`, `firm_power_unit_mw`); the envelope has no swing, so the
smoothing check passes without a smoothing store."""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import threading

import pytest

from services.adequacy.portfolio import network_fingerprint
from services.adequacy import sizing_loop as sl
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


# In the bad case the site transformer, without a spare, is out 0.0283 x 3,311 = 93.7 h a year and the grid connection
# 97.7 h. Servers and cooling need 51.5 MW, more than all four gensets, so both are needed: no plan passes 97.83 %.
def _setup(target=0.97, **kw):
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
    # At the bad case of the engines' failure data two units count as out, and the plan of round 2 covers them.
    assert out["firm"]["k"] == 2 and out["sources"]["firm"].startswith(
        "round 2 ram: RAM run t/r2/ram"
    )
    # GK A F9: the network handed in is the same object, unchanged.
    assert t.network is n and _digest(n) == before
    assert network_fingerprint(n) == fingerprint
    # ... and the plan, reading its sidecars from the project directory, leaves that directory as it was.
    assert _tree(tmp_path) == sidecars


@pytest.mark.parametrize(
    ("saved_mw", "library_mva", "meets", "firm_mw"),
    [(58.0, 10.0, False, 20.0), (58.0, 30.0, False, 39.85), (0.0, 63.0, True, 72.685)],
)
def test_the_ram_check_judges_the_planned_grid_connection_not_the_saved_one(
    saved_mw, library_mva, meets, firm_mw
):
    """E8-25. The project's last solve left `saved_mw`; the plan freezes the grid transformer at `library_mva`.

    By hand at the bad ends, without the balance-of-plant blocks: servers and cooling need 51.5 MW, more than the four
    gensets of 10 MW, so the grid connection and the site transformer are always needed. A genset is out 2.26 x 478 =
    1,080.3 h a year (12.33 %), the connection 0.0283 x 3,311 + 95 / 24 = 97.7 h (1.11 %), the transformer 0.0283 x 3,311
    = 93.7 h (1.07 %). With 10 MW the site is short even with everything up. With 30 MW (29.85 after losses) three
    gensets are needed too: 0.98930 x 0.98885 x 0.92307 = 90.30 %. With 63 MW none: 97.83 %."""
    n, t = _setup()
    for col, v in (
        ("p_nom_extendable", True),
        ("p_nom", 0.0),
        ("capital_cost", 20000.0),
        ("p_nom_max", 63.0),
        ("pq_s_n_mva", 63.0),
        ("pq_p_cap_mw", 63.0),
        ("p_nom_opt", saved_mw),
    ):
        n.links.at[M.LINK, col] = v
    t.inp = dataclasses.replace(
        t.inp, reduce=True, transformer_library_mva=(library_mva,)
    )
    state = {"round": 1, "cuts": {}, "firm": None, "derates": {}}
    plan = t.plan(state)
    assert plan["sizes"][f"links:{M.LINK}"] == library_mva
    seen = t.ram(plan, state)
    transformer, genset = 1 - 0.0283 * 3311 / 8760, 1 - 2.26 * 478 / 8760
    connection = 1 - (0.0283 * 3311 + 95 / 24) / 8760
    three = genset**4 + 4 * (1 - genset) * genset**3
    hand = transformer * connection * {10.0: 0.0, 30.0: three, 63.0: 1.0}[library_mva]
    # The balance-of-plant library values the hand count leaves out are worth under 0.2 points.
    assert seen["value"] == pytest.approx(hand, abs=0.002)
    assert seen["ok"] is meets
    # The floor the next round has to keep. Two of the four gensets or more are out 7.7 % of the time, three or more
    # 0.7 %: at 97 % the two largest units count as out, the link at 99.5 % of its size and a genset of 10 MW.
    assert seen["firm"]["value"] == pytest.approx(firm_mw)
    handed = {}
    t.sizing = lambda n, cfg, inp, **kw: (
        handed.update(rows=inp.ram_rows) or {"status": "failed"}
    )
    t.plan({**state, "round": 2, "firm": seen["firm"]})
    assert [r["value"] for r in handed["rows"]] == [pytest.approx(firm_mw)]


def test_a_solve_whose_sizes_cannot_be_read_ends_the_run_by_name(monkeypatch):
    _, t = _setup()
    real = slr.solve_once

    def solve_once(*a, **kw):
        res = real(*a, **kw)
        res["network"].remove("Generator", "genset_new")
        return res

    monkeypatch.setattr(slr, "solve_once", solve_once)
    out = _run(t)
    assert out["status"] != "converged" and "genset_new" in out["verdict"]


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


def _scripted_sizing(*runs):
    """The real inner loop on scripted solves: one list of ``(cost, trafo check)`` per planning run."""
    left = list(runs)

    def sizing(*_args, **kw):
        rows = left.pop(0)

        def solve(state):
            cost = rows[state["round"] - 1][0]
            return {"status": "ok", "cost_eur": cost, "sizes": {"trafo": 103.0}}

        def forward(_result, state):
            ok = rows[state["round"] - 1][1]
            cut = {} if ok else {"p_floor_mw": float(state["round"])}
            return [
                {
                    "name": "trafo",
                    "ok": ok,
                    "lever": "cut",
                    "cut": cut,
                    "library": {"trafo": 125.0},
                }
            ]

        return sl.run_sizing_loop(
            solve, forward, max_rounds=9, freeze_after=2, capacity_tol=-1.0
        )

    return sizing


def _two_plans(first, second):
    _, t = _setup(sizing=_scripted_sizing(first, second))
    calls = []

    def check(_plan, _state):
        calls.append(1)
        ok = {"ok": True, "evaluated": 1, "source": "test"}
        return (
            ok if len(calls) > 1 else ok | {"ok": False, "derates": {"genset_new": 0.9}}
        )

    out = F.run_feedback(t.plan, [("ram", check)], derate_targets={"genset_new"})
    assert [r["plan"]["status"] for r in out["rounds"]] == ["converged", "converged"]
    return out


FROZEN = [(1.0e6, False), (1.0e6, False), (1.05e6, False), (1.05e6, True)]
UNFROZEN = [(1.001e6, True)]


@pytest.mark.parametrize(
    "first,second,missing", [(FROZEN, UNFROZEN, 2), (UNFROZEN, FROZEN, 1)]
)
def test_a_cost_without_the_transformer_round_up_is_not_compared(
    first, second, missing
):
    """A plan can settle before its transformer size is frozen. Its cost then lacks the round-up to 125 MVA, and
    next to one that has it, it reads as a fall: "a cut was lost"."""
    out = _two_plans(first, second)
    row = out["rounds"][1]
    assert out["warnings"] == [] and "cost_drop" not in row and "cost_change" not in row
    assert row["cost_note"] == (
        f"The cost is not compared with round 1: the cost of round {missing} does not hold the final transformer sizes."
    )


def test_a_fall_between_two_costs_with_the_round_up_is_still_flagged():
    out = _two_plans(FROZEN, [(c * 0.95, ok) for c, ok in FROZEN])
    assert out["rounds"][1]["cost_drop"]["to"] == pytest.approx(1.05e6 * 0.95)
    assert "a cut was lost" in out["warnings"][0]
