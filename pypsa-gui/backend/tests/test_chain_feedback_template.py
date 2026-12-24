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
from services.adequacy import sizing_loop_runner as slr
from services.solver_service import SolverConfig
from services.study_chain import feedback as F
from services.study_chain import feedback_template as FT
from tests import test_sizing_loop_commercial as M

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


# In the bad case the site transformer, without a spare, is out 0.0283 x 3,311 = 93.7 h a year: no plan passes 98.93 %.
def _setup(target=0.98, **kw):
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
    # At the bad case of the engines' failure data each round's larger plan needs more cover, until round 3.
    assert out["firm"]["k"] >= 1 and out["sources"]["firm"].startswith(
        "round 3 ram: RAM run t/r3/ram"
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

    By hand at the bad ends, without the balance-of-plant blocks: the site needs 37.9 MW; gensets of 10 MW are out
    2.26 x 478 = 1,080.3 h a year each (12.33 %), the grid connection 0.0283 x 3,311 + 95 / 24 = 97.7 h (1.11 %), the
    site transformer 0.0283 x 3,311 = 93.7 h (1.07 %).
    With 63 MW: 0.98930 * (1 - 0.01115 * (1 - 0.87668**4)) = 98.48 %. Without a link: 0.98930 * 0.87668**4 = 58.44 %.
    The engine gives that figure for a link too small to carry the load alone as well. It is strict on purpose:
    gensets on one fuel line get no credit beside a partial grid connection (issue 55)."""
    n, t = _setup(target=0.98)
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
    transformer, gensets = 1 - 0.0283 * 3311 / 8760, (1 - 2.26 * 478 / 8760) ** 4
    grid_out = (0.0283 * 3311 + 95 / 24) / 8760
    hand = transformer * (1 - grid_out * (1 - gensets) if meets else gensets)
    # The balance-of-plant library values the hand count leaves out are worth under 0.2 points.
    assert seen["value"] == pytest.approx(hand, abs=0.002)
    assert seen["ok"] is meets
    # The floor the next round has to keep. Two of the four gensets or more are out 7.7 % of the time, three or more
    # 0.7 %: at 98 % the two largest units count as out, the link at 99.5 % of its size and a genset of 10 MW.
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
