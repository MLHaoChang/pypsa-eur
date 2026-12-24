# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-57: on a plan built in stages the firm floor and the derates come from each period's
own diagram, not from every unit that is ever built at the highest load."""

from types import SimpleNamespace

import pytest
from services.adequacy import coupling, rbd, rbd_stages
from services.adequacy import ram_exchange as X
from services.solver import firm_power
from services.solver_service import SolverConfig
from services.study_chain import feedback as F
from services.study_chain import feedback_store, feedback_template
from services.study_chain import record as R
from tests.test_ram_exchange import _model, _unit
from tests.test_rbd_stages import _site

#: P(more than k of the import, `old` and `g2` out), q 0.01 / 0.1 / 0.1:
#: more than one: 0.1*0.1*0.99 + 2*0.01*0.1*0.9 + 0.01*0.1*0.1 = 0.0118.
TARGET = 0.985


def _exchange(n, target=TARGET):
    model = rbd.template_rbd(n, balance_of_plant=False)
    of = rbd_stages.judged(n, model)
    return X.constraints_out(model, n.generators.index, target, "run#1", of), of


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
    ex, _ = _exchange(n)
    row = _floor(ex)
    assert [r["period"] for r in row["by_period"]] == [2027, 2030, 2035]
    assert [r["n_units"] for r in ex["floor"]["by_period"]] == [3, 3, 2]
    assert [r["critical_peak_mw"] for r in ex["floor"]["by_period"]] == [
        10.0,
        15.0,
        20.0,
    ]
    assert [r["p_exceed"] for r in ex["floor"]["by_period"]] == pytest.approx(
        [0.0118, 0.0118, 0.001]
    )
    strict, _ = _exchange(n, 0.9995)
    assert strict["floor"]["refused"] and strict["floor"]["period"] == 2035
    assert _floor(strict) is None
    # One diagram of all that is ever built hands a floor on, with a unit long gone.
    whole = X.firm_floor(rbd.template_rbd(n), n.generators.index, 0.9995)
    assert whole["refused"] is None and whole["k"] == 2


def test_the_count_is_each_periods_own(monkeypatch):
    """`old` stands to 2035 only: at 0.99 two units may be out while it stands (0.0118 >
    0.01), one afterwards (0.001)."""
    _units(monkeypatch)
    ex, _ = _exchange(_site({2030: 20.0, 2035: 20.0}, old_until=2035), 0.99)
    assert [(r["period"], r["k"], r["value"]) for r in _floor(ex)["by_period"]] == [
        (2030, 2, 40.0),
        (2035, 1, 30.0),
    ]
    assert (_floor(ex)["k"], _floor(ex)["value"]) == (2, 40.0)


def test_the_rows_count_is_the_highest_of_any_period(monkeypatch):
    """Not that of the period with the highest cover: many small units, then few large."""
    rows = [
        {"period": p, "cover_mw": mw, "k": k, "refused": None}
        for p, mw, k in ((2030, 30.0, 3), (2035, 50.0, 1))
    ]
    lead = {**rows[1], "by_period": rows}
    monkeypatch.setattr(X, "_floor_by_period", lambda *a: lead)
    row = _floor(_exchange(_site({2030: 20.0, 2035: 20.0}))[0])
    assert (row["value"], row["k"]) == (50.0, 3)


def test_the_floor_handed_on_is_the_highest_of_any_period():
    """Three units of 5 MW in one period, three of 10 MW in the other: the higher
    cover is the one handed on, first or last."""
    big = [_unit(f"b{i}", 10.0, 0.05) for i in range(3)]
    small = [_unit(f"s{i}", 5.0, 0.05) for i in range(3)]
    names = [u.name for u in (*big, *small)]
    periods = [(2030, _model(small, 5.0)), (2035, _model(big, 5.0))]
    for order in (periods, periods[::-1]):
        floor = X._floor_by_period(order, names, 0.99)
        covers = {r["period"]: r["cover_mw"] for r in floor["by_period"]}
        assert covers[2035] > covers[2030] > 0.0
        assert (floor["period"], floor["cover_mw"]) == (2035, covers[2035])


def test_the_margin_holds_each_periods_cover_against_its_own_peak(monkeypatch):
    """By hand: 2030 40 MW on a peak of 80, 2035 30 MW on 20: 1.5. The highest cover on
    the lowest peak would ask for 2.0."""
    _units(monkeypatch)
    ex, _ = _exchange(_site({2030: 20.0, 2035: 20.0}, old_until=2035), 0.99)
    cfg, applied = coupling.with_ram_floor(
        SolverConfig(), ex["rows"], {2030: 80.0, 2035: 20.0}
    )
    assert applied["derived_margin"] == cfg.reserve_margin == pytest.approx(1.5)
    # A period the row does not name takes the highest cover.
    assert (
        coupling.ram_floor_margin(
            40.0, {2030: 80.0, 2040: 20.0}, _floor(ex)["by_period"]
        )
        == 2.0
    )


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


def test_a_derate_holds_in_every_period(monkeypatch):
    n = _site({2030: 20.0, 2035: 20.0})
    model = rbd.template_rbd(n)
    of = rbd_stages.judged(n, model)
    lows = iter([{"old": 0.9, "g2": 0.8}, {"old": 0.95, "g2": 0.7, "new": 0.95}])
    monkeypatch.setattr(X, "block_derates", lambda m, g: next(lows))
    ex = X.constraints_out(model, n.generators.index, TARGET, "run#1", of)
    assert ex["derates"] == {"old": 0.9, "g2": 0.7, "new": 0.95}


def test_one_stage_is_as_before(monkeypatch):
    n = _site({2030: 20.0, 2035: 20.0})
    model = rbd.template_rbd(n)
    assert X.constraints_out(
        model, n.generators.index, TARGET, "r", rbd_stages.Judged(model)
    ) == (X.constraints_out(model, n.generators.index, TARGET, "r"))
    assert (
        "by_period"
        not in X.constraints_out(model, n.generators.index, TARGET, "r")["rows"][0]
    )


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
    assert said == f"firm floor (in 2035, {X.FLEET_ALL_OUT}; no period gets a floor)"


def test_every_period_without_a_floor_is_named():
    """A unit without outage data (q 1) is named once, though it stands in two periods."""
    old, new = _unit("old", 10.0, 1.0), _unit("new", 10.0, 1.0)
    sound = [_unit(f"s{i}", 10.0, 0.01) for i in range(3)]
    periods = [
        (2027, _model([old], 5.0)),
        (2030, _model([old, new], 5.0)),
        (2033, _model(sound, 5.0)),
        (2035, _model([new], 5.0)),
    ]
    floor = X._floor_by_period(periods, ["old", "new", "s0", "s1", "s2"], 0.99)
    assert floor["refused_in"] == [2027, 2030, 2035]
    assert floor["refused"] == f"{X.FLEET_ALL_OUT} (no outage data for old, new)"
    assert X.refused_periods(floor) == "2027, 2030 and 2035"
    assert X.refused_periods({"refused_in": [2030]}) == "2030"
    assert X.refused_periods({}) == ""


def test_the_periods_reach_the_next_solve_and_the_record():
    firm = _firm(p2030=(40.0, 2), p2035=(20.0, 1))
    (row,) = feedback_template.firm_row(firm, "run")
    assert R._constraint(row)["by_period"] == firm["by_period"]
    (stored,) = feedback_store.constraints_out(
        {"round": 1, "held": {"firm": firm}}, "run"
    )
    assert R._constraint(stored)["by_period"] == firm["by_period"]


def test_a_plan_with_periods_is_staged():
    from services import study_chain

    n = _site({2030: 20.0, 2035: 20.0})
    assert study_chain.staged(SimpleNamespace(network=n))
    n.set_snapshots(n.snapshots[n.snapshots.get_level_values(0) == 2035])
    n.investment_periods = [2035]
    assert not study_chain.staged(SimpleNamespace(network=n))


def test_the_open_project_and_a_saved_scenario_are_both_read_as_staged(
    monkeypatch, tmp_path
):
    from services import ic_sensitivity, study_chain
    from services.provenance_graph import runs
    from services.study_chain import bundle_chain

    ctx = SimpleNamespace(network=_site({2030: 20.0, 2035: 20.0}), solver_state={})
    monkeypatch.setattr(
        runs, "settled_digest_set", lambda *a: (True, ("fp", frozenset({"fp"})))
    )
    assert study_chain.context_probe(ctx).staged

    seen = []
    monkeypatch.setattr(ic_sensitivity, "_load_saved", lambda *a: ctx)
    monkeypatch.setattr(
        runs, "input_digest_set", lambda *a, **kw: ("fp", frozenset({"fp"}))
    )
    monkeypatch.setattr(study_chain, "chain_state", lambda d, probe: seen.append(probe))
    bundle_chain.comparison_state(tmp_path, "fork", None)
    assert seen[0].staged
