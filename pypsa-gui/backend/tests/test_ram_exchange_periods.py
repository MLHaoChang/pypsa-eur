# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-57: on a plan built in stages the firm floor and the derates come from each period's
own diagram, not from every unit that is ever built at the highest load."""

from types import SimpleNamespace

import pytest
from services.adequacy import coupling, rbd
from services.adequacy import ram_exchange as X
from services.adequacy.frontier import prm_peaks
from services.solver import firm_power
from services.solver_service import (
    SolverConfig,
    _wrap_with_reserve_margin,
    reserve_margin_facts,
)
from services.study_chain import feedback as F
from services.study_chain import feedback_store, feedback_template
from services.study_chain import record as R
from tests.test_rbd_stages import _site

#: P(more than k of the import, `old` and `g2` out), q 0.01 / 0.1 / 0.1:
#: more than one: 0.1*0.1*0.99 + 2*0.01*0.1*0.9 + 0.01*0.1*0.1 = 0.0118.
TARGET = 0.985


def _exchange(n, target=TARGET):
    models = rbd.period_rbds(n, balance_of_plant=False)
    return X.constraints_out_by_period(n, models, target, "run#1")


def _units(monkeypatch):
    """The hand sums are for a site without balance of plant."""
    real = rbd.template_rbd
    monkeypatch.setattr(
        rbd,
        "template_rbd",
        lambda n, **kw: real(n, **{**kw, "balance_of_plant": False}),
    )


def _floor(ex):
    return X.floor_row(ex["rows"])


def test_a_unit_that_retires_before_the_load_peaks(monkeypatch):
    """By hand: with both units P(more than one out) = 0.0118 <= 0.015, k 1; from 2035
    only the import and `g2` stand, P(both out) = 0.001, k 1 as well. At 0.9995 it is
    k 2 of 3 (0.0001) before 2035, and every unit out from 2035 on."""
    _units(monkeypatch)
    n = _site({2027: 10.0, 2030: 15.0, 2035: 20.0}, old_until=2035)
    ex = _exchange(n)
    row = _floor(ex)
    assert [r["period"] for r in row["by_period"]] == [2027, 2030, 2035]
    assert [(r["k"], r["n_units"]) for r in ex["floor"]["periods"]] == [
        (1, 3),
        (1, 3),
        (1, 2),
    ]
    strict = _exchange(n, 0.9995)
    assert list(strict["floor"]["refused_periods"]) == [2035]
    assert _floor(strict) is None
    # One diagram of all that is ever built hands a floor on, with a unit long gone.
    whole = X.firm_floor(rbd.template_rbd(n), n.generators.index, 0.9995)
    assert whole["refused"] is None and whole["k"] == 2


def test_the_count_is_each_periods_own(monkeypatch):
    """`old` stands to 2035 only: at 0.99 two units may be out while it stands (0.0118 >
    0.01), one afterwards (0.001)."""
    _units(monkeypatch)
    ex = _exchange(_site({2030: 20.0, 2035: 20.0}, old_until=2035), 0.99)
    assert [(r["period"], r["k"], r["value"]) for r in _floor(ex)["by_period"]] == [
        (2030, 2, 40.0),
        (2035, 1, 30.0),
    ]
    assert (_floor(ex)["k"], _floor(ex)["value"]) == (2, 40.0)


def test_the_margin_holds_each_periods_cover_against_its_own_peak(monkeypatch):
    """By hand: 2030 40 MW on a peak of 80 is 0.5, 2035 30 MW on 20 is 1.5. One margin for
    both would ask for 200 MW in 2030, where 120 hold the floor."""
    _units(monkeypatch)
    ex = _exchange(_site({2030: 20.0, 2035: 20.0}, old_until=2035), 0.99)
    cfg, applied = coupling.with_ram_floor(
        SolverConfig(), ex["rows"], {2030: 80.0, 2035: 20.0}
    )
    assert cfg.reserve_margin == pytest.approx({"2030": 0.5, "2035": 1.5})
    assert applied["margin_by_period"] == cfg.reserve_margin
    assert applied["derived_margin"] == applied["reserve_margin"] == pytest.approx(1.5)
    assert coupling.margin_words(applied) == "0.5 in 2030, 1.5 in 2035"
    # Never below the setting, in any period.
    cfg, _ = coupling.with_ram_floor(
        SolverConfig(reserve_margin=0.7), ex["rows"], {2030: 80.0, 2035: 20.0}
    )
    assert cfg.reserve_margin == pytest.approx({"2030": 0.7, "2035": 1.5})
    # A period the row does not name takes the highest cover.
    assert coupling.ram_floor_margins(
        40.0, {2030: 80.0, 2040: 20.0}, _floor(ex)["by_period"]
    ) == {"2030": 0.5, "2040": 2.0}


def _built(n, reserve_margin):
    """What a plan with a unit to size builds: ``(MW of it, the margin's facts per period)``."""
    n.generators.loc["old", "active"] = False
    n.add(
        "Generator",
        "new",
        bus="mv",
        carrier="gas",
        p_nom_extendable=True,
        p_nom_max=1000.0,
        capital_cost=1.0,
        marginal_cost=500.0,
        outage_rate_value=0.0,
        outage_rate_basis="FOR",
        mttr_hours=24.0,
    )
    cfg = SolverConfig(solver_name="highs", reserve_margin=reserve_margin)
    facts = reserve_margin_facts(n, cfg)["stash"]["periods"]
    n.optimize(
        multi_investment_periods=True,
        extra_functionality=_wrap_with_reserve_margin(n, None, cfg),
        solver_name="highs",
    )
    return float(n.generators.at["new", "p_nom_opt"]), facts


def _flexible(n, mw):
    """A load that is not critical, of ``mw`` in every period."""
    n.add("Load", "flexible", bus="mv", p_set=mw)
    n.loads["eh_critical"] = False
    return n


def test_a_period_without_critical_load_leaves_the_others_margin_alone(monkeypatch):
    """2027 has 5 MW that is not critical and no servers. By hand, 2030 and 2035: k 1, the
    import of 30 MW out, on 25 MW: 1.2. The highest cover on 5 MW would ask for 6."""
    _units(monkeypatch)
    n = _flexible(_site({2027: 0.0, 2030: 20.0, 2035: 20.0}), 5.0)
    ex = _exchange(n)
    assert [(r["period"], r["value"], r["k"]) for r in _floor(ex)["by_period"]] == [
        (2027, 0.0, 0),
        (2030, 30.0, 1),
        (2035, 30.0, 1),
    ]
    peaks = prm_peaks(n, SolverConfig())
    assert peaks == {"2027": 5.0, "2030": 25.0, "2035": 25.0}
    cfg, applied = coupling.with_ram_floor(SolverConfig(), ex["rows"], peaks)
    assert cfg.reserve_margin == pytest.approx({"2027": 0.0, "2030": 1.2, "2035": 1.2})
    assert coupling.margin_words(applied) == "none in 2027, 1.2 in 2030, 1.2 in 2035"
    # Nor does it ask for a unit to be out.
    counted, _ = coupling.with_ram_k(SolverConfig(), ex["rows"])
    assert counted.firm_power_k == {"2027": 0, "2030": 1, "2035": 1}
    # The loop doesn't call it a period whose floor went up.
    assert F._raised(None, _floor(ex)) == [2030, 2035]
    # The solve: 55 MW needed, 29.7 of the import and 9 of `g2` there.
    built, facts = _built(n, cfg.reserve_margin)
    assert [facts[P]["required_mw"] for P in facts] == pytest.approx([0.0, 55.0, 55.0])
    assert built == pytest.approx(55.0 - 29.7 - 9.0)


def test_a_very_small_critical_load_does_not_set_the_others_margin(monkeypatch):
    """1 MW in 2027 asks for the same 30 MW as the 25 MW of 2030, a ratio of 30. By hand:
    31 MW hold it in 2027 and 55 in 2030; one ratio for both would ask for 775."""
    _units(monkeypatch)
    n = _site({2027: 1.0, 2030: 25.0})
    ex = _exchange(n)
    cfg, _ = coupling.with_ram_floor(
        SolverConfig(), ex["rows"], prm_peaks(n, SolverConfig())
    )
    assert cfg.reserve_margin == pytest.approx({"2027": 30.0, "2030": 1.2})
    built, facts = _built(n, cfg.reserve_margin)
    assert [facts[P]["required_mw"] for P in facts] == pytest.approx([31.0, 55.0])
    assert built == pytest.approx(55.0 - 29.7 - 9.0)


def test_a_period_without_any_load_does_not_refuse_the_floor():
    rows = [{"period": 2027, "value": 0.0}, {"period": 2030, "value": 30.0}]
    got = coupling.ram_floor_margins(30.0, {2027: 0.0, 2030: 60.0}, rows)
    assert got == {"2027": 0.0, "2030": 0.5}
    rows[0]["value"] = 5.0
    with pytest.raises(ValueError, match="period.s. 2027"):
        coupling.ram_floor_margins(30.0, {2027: 0.0, 2030: 60.0}, rows)


def test_the_solve_trips_each_periods_own_count():
    rows = [
        {
            **_ROW,
            "by_period": [
                {"period": 2030, "value": 40.0, "k": 3},
                {"period": 2035, "value": 30.0, "k": 1},
            ],
        }
    ]
    cfg, applied = coupling.with_ram_k(SolverConfig(firm_power_k=2), rows)
    # Never below the setting.
    assert applied["k_by_period"] == {"2030": 3, "2035": 2}
    assert firm_power.settings(cfg)["k_by_period"] == {"2030": 3, "2035": 2}
    # Where one count is read, it is the highest, whichever period has it.
    for by in ({"2030": 3, "2035": 2}, {"2030": 2, "2035": 3}):
        assert firm_power.settings(SolverConfig(firm_power_k=by))["k"] == 3
    kept, applied = coupling.with_ram_k(SolverConfig(firm_power_k=3), rows)
    assert kept.firm_power_k == 3 and applied["kept_existing"]


_ROW = {
    "key": R.FIRM_FLOOR,
    "direction": R.FIRM_FLOOR_DIRECTION,
    "value": 40.0,
    "k": 3,
    "source": "RAM run run#1",
    "run": "run#1",
}


def test_the_firm_power_row_reads_the_periods_count():
    """Two units of 20 MW stand to 2035, one more from then on: one may be out in 2030,
    two in 2035, in the row of each period."""
    n = _site({2030: 10.0, 2035: 10.0})
    n.generators.loc[["old", "g2"], "p_nom"] = 20.0
    n.add(
        "Generator",
        "g3",
        bus="mv",
        p_nom=20.0,
        carrier="gas",
        build_year=2035,
        lifetime=20,
    )
    got = firm_power.facts(n, SolverConfig(firm_power_k={"2030": 1, "2035": 2}))[
        "periods"
    ]
    assert {P: (r["k"], r["loss_assumed_mw"]) for P, r in got.items()} == {
        "2030": (1, 20.0),
        "2035": (2, 40.0),
    }
    with pytest.raises(firm_power.FirmPowerRefusal, match="whole number"):
        firm_power.settings(SolverConfig(firm_power_k={"2030": 1, "2035": -1}))


@pytest.mark.parametrize(
    ("bad", "words"),
    [
        ([], "must be a list"),
        ([3], "holds objects"),
        ([{"period": None, "value": 1.0}], "each row's period"),
        ([{"period": 2030, "value": float("nan")}], "a cover in MW"),
        ([{"period": 2030, "value": -1.0}], "a cover in MW"),
        ([{"period": 2030, "value": 1.0, "k": 1.5}], "a whole number"),
        ([{"period": 2030, "value": 1.0}, {"period": "2030", "value": 1.0}], "twice"),
    ],
)
def test_the_record_refuses_a_bad_period_row(bad, words):
    with pytest.raises(R.StageRecordError, match=words):
        R._constraint({**_ROW, "by_period": bad})


def _firm(**by):
    rows = [{"period": int(p[1:]), "value": v, "k": k} for p, (v, k) in by.items()]
    return {
        "value": max(r["value"] for r in rows),
        "k": max(r["k"] for r in rows),
        "by_period": rows,
    }


def test_the_loop_tightens_the_period_that_asks_for_more():
    held = _firm(p2030=(40.0, 2), p2035=(20.0, 1))
    firm, source, changed = F._merge_firm(
        held, "round 1", _firm(p2030=(30.0, 1), p2035=(30.0, 3)), "round 2"
    )
    assert changed and source == "round 2"
    # The highest of each period, though the highest of all did not move.
    assert firm == _firm(p2030=(40.0, 2), p2035=(30.0, 3))
    assert F._raised(held, firm) == [2035]
    assert F._merge_firm(firm, "round 2", held, "round 3") == (firm, "round 2", False)
    # A period that a round proposes no floor for keeps its own.
    later = F._merge_firm(firm, "round 2", _firm(p2035=(35.0, 3)), "round 3")
    assert later == (_firm(p2030=(40.0, 2), p2035=(35.0, 3)), "round 3", True)
    # A floor held without periods holds in each.
    assert F._merge_firm({"value": 35.0, "k": 2}, "a", held, "b")[0] == _firm(
        p2030=(40.0, 2), p2035=(35.0, 2)
    )
    broken = {**held, "by_period": [{"period": 2035, "value": float("nan"), "k": 1}]}
    with pytest.raises(F.FeedbackRefusal, match="2035"):
        F._merge_firm(None, None, broken, "x")


def test_a_round_says_which_periods_floor_it_raised():
    floors = [
        _firm(p2030=(40.0, 2), p2035=(20.0, 1)),
        _firm(p2030=(40.0, 2), p2035=(30.0, 1)),
    ]
    plan = {"status": "converged", "verdict": "converged", "cost_eur": 1.0}
    out = F.run_feedback(
        lambda state: {**plan, "sizes": {}, "cuts": {}, "run_id": "r"},
        [
            (
                "ram",
                lambda p, state: {
                    "ok": True,
                    "evaluated": 1,
                    "source": "fake",
                    "firm": floors[min(state["round"], 2) - 1],
                },
            )
        ],
    )
    added = [r["added"].get("firm_cover_mw") for r in out["rounds"]]
    assert [a and a["periods"] for a in added] == [[2030, 2035], [2035], None]


def test_the_loops_ram_check_hands_on_every_periods_floor(monkeypatch):
    _units(monkeypatch)
    n = _site({2030: 20.0, 2035: 20.0}, old_until=2035)
    me = SimpleNamespace(network=n, caps={}, run_id="run", target=0.99)
    firm = feedback_template.Template.ram(me, {}, {"round": 1})["firm"]
    assert firm == _firm(p2030=(40.0, 2), p2035=(30.0, 1))
    me.target = 0.9995
    (said, *_) = feedback_template.Template.ram(me, {}, {"round": 1})["not_evaluated"]
    assert said == f"firm floor (2035: {X.FLEET_ALL_OUT})"


def test_the_periods_reach_the_next_solve_and_the_record():
    firm = _firm(p2030=(40.0, 2), p2035=(20.0, 1))
    (row,) = feedback_template.firm_row(firm, "run")
    assert R._constraint(row)["by_period"] == firm["by_period"]
    (stored,) = feedback_store.constraints_out(
        {"round": 1, "held": {"firm": firm}}, "run"
    )
    assert R._constraint(stored)["by_period"] == firm["by_period"]


def test_the_infeasible_hint_gives_each_periods_own_margin():
    """The highest margin of all periods beside another period's MW is a wrong sum."""
    import queue

    from services.solver.diagnostics import _diagnose_infeasibility

    def per(peak, required):
        return {"peak_mw": peak, "required_mw": required, "max_achievable_mw": 1e6}

    stash = {
        "margin": 2.0,
        "periods": {
            "2027": per(20.0, 0.0),
            "2030": per(10.0, 30.0),
            "2035": per(20.0, 30.0),
        },
    }
    said: queue.SimpleQueue = queue.SimpleQueue()
    _diagnose_infeasibility(
        _site({2030: 20.0}), SolverConfig(), said, margin_targets=stash
    )
    lines = [str(said.get()) for _ in range(said.qsize())]
    hints = [x for x in lines if "reserve margin requires" in x]
    assert len(hints) == 2
    assert "in period 2030 (200.0% above a 10.0 MW peak)" in hints[0]
    assert "in period 2035 (50.0% above a 20.0 MW peak)" in hints[1]
