"""
DC COH 29b, the certification's side (``critical_feeders.bound_undrawn``): a
sampled pocket whose draws held no outage (``pocket_cut_cells_drawn`` 0, the
MC's count, ``test_adequacy_mc_pocket_drawn``) carries its closed form (Π q
over its feeders, independent, over its loaded hours) on the upper end of the
interval, and its rows and the note name the method.
"""

from __future__ import annotations

import numpy as np
import pytest

from services.adequacy import critical_feeders as cf


# ── the certification's bound ─────────────────────────────────────────────


def _sampled(u=0.005**2, load=None, buses=("crit",), feeders=("f1", "f2")):
    p = cf.Pocket(
        list(buses), list(feeders), u, np.full(8760, 1.0) if load is None else load
    )
    p.sampled = True
    return p


def _rows(p):
    return [
        {"name": f, "model": cf.SAMPLED, "buses": list(p.buses), "lole_h": None}
        for f in p.feeders
    ]


def _res(drawn, *, ci=(0.0, 0.0), by_period=None):
    out = {"lole_hours": 0.0, "lole_ci": list(ci), "eue_mwh": 0.0}
    if drawn is not None:
        out["pocket_cut_cells_drawn"] = drawn
    if by_period is not None:
        out["by_period"] = by_period
    return out


def test_an_undrawn_pocket_carries_its_closed_form_on_the_upper_end():
    p = _sampled()
    rows = _rows(p)
    out = cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(8760), periods=(), years=1.0
    )
    assert out["lole_hours"] == 0.0  # the estimate stays the MC's
    assert out["lole_ci"] == pytest.approx([0.0, 0.219])
    for r in rows:
        assert r["method"] == "sampled; closed-form bound where no outage was drawn"
        assert r["lole_h"] is None  # GK A C2: never assigned
        assert r["lole_ci_h"] == pytest.approx([0.0, 0.219])


def test_a_hub_estimate_above_zero_stays_the_mcs():
    # GK A C2: the pocket drew no cut, the hub did fall short: the estimate
    # and the lower end are the MC's, only the upper end rises.
    p = _sampled(u=0.01)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(3.0, 7.0)) | {"lole_hours": 5.0},
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=(),
        years=1.0,
    )
    assert out["lole_hours"] == 5.0
    assert out["lole_ci"] == pytest.approx([3.0, 7.0 + 87.6])


def test_the_bound_is_per_year_on_the_rows_and_per_horizon_on_the_interval():
    p = _sampled(u=0.01, load=np.full(2 * 8760, 1.0))
    rows = _rows(p)
    out = cf.bound_undrawn(
        _res({"crit": 0}),
        [p],
        rows,
        weights=np.ones(2 * 8760),
        periods=(),
        years=2.0,
    )
    assert out["lole_ci"][1] == pytest.approx(175.2)
    assert rows[0]["lole_ci_h"][1] == pytest.approx(87.6)


def test_a_drawn_outage_leaves_the_interval_the_mcs():
    p = _sampled()
    rows = _rows(p)
    res = _res({"crit": 3}, ci=(0.0, 0.1))
    out = cf.bound_undrawn(res, [p], rows, weights=np.ones(8760), periods=(), years=1.0)
    assert out is res
    assert [r["method"] for r in rows] == [cf.SAMPLED, cf.SAMPLED]
    assert rows[0]["lole_h"] is None and "lole_ci_h" not in rows[0]


def test_a_result_without_the_count_is_left_as_it_was():
    p = _sampled()
    rows = _rows(p)
    res = _res(None)
    assert (
        cf.bound_undrawn(res, [p], rows, weights=np.ones(8760), periods=(), years=1.0)
        is res
    )
    assert "method" not in rows[0]


@pytest.mark.parametrize("sampled, bound", [(False, False), (True, True)])
def test_only_sampled_unbounded_pockets_are_bounded_here(sampled, bound):
    # Composed: ``compose`` adds its hours; bounded: ``bounded_verdict``.
    p = _sampled()
    p.sampled, p.bound = sampled, bound
    res = _res({"crit": 0})
    assert (
        cf.bound_undrawn(
            res, [p], _rows(p), weights=np.ones(8760), periods=(), years=1.0
        )
        is res
    )


def test_the_bound_adds_to_the_hub_upper_end_by_boole():
    # GK A C1: hi + P, not the independence union.
    p = _sampled(u=0.1)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(10.0, 20.0)),
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=(),
        years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([10.0, 896.0])


def test_the_upper_end_never_exceeds_the_hours_there_are():
    p = _sampled(u=0.9)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 8000.0)),
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=(),
        years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([0.0, 8760.0])


def test_each_period_adds_on_its_own_weights_and_the_total_on_the_mcs_own():
    p = _sampled(u=0.01, load=np.ones(8760))
    w = np.concatenate([np.full(4380, 1.0), np.full(4380, 3.0)])
    by = {
        "a": {"lole_hours": 0.0, "lole_ci": [0.0, 0.0], "x": 1},
        "b": {"lole_hours": 0.0, "lole_ci": [0.0, 1.0]},
    }
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 1.5), by_period=by),
        [p],
        _rows(p),
        weights=w,
        periods=(("a", 0, 4380), ("b", 4380, 8760)),
        years=1.0,
    )
    assert out["by_period"]["a"]["lole_ci"] == pytest.approx([0.0, 43.8])
    assert out["by_period"]["a"]["x"] == 1
    assert out["by_period"]["b"]["lole_ci"] == pytest.approx([0.0, 132.4])
    # 1.5 h is the MC's own upper end of the horizon, not the stages' 0 + 1.
    assert out["lole_ci"] == pytest.approx([0.0, 1.5 + 43.8 + 131.4])


def test_whole_number_period_labels_carry_the_bound_too():
    # e2e 2026-12-22 microgrid 01: a staged project's periods are integers.
    p = _sampled(u=0.01, load=np.ones(8760))
    by = {
        2030: {"lole_hours": 0.0, "lole_ci": [0.0, 0.0]},
        2040: {"lole_hours": 0.0, "lole_ci": [0.0, 1.0]},
    }
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 1.5), by_period=by),
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=((2030, 0, 4380), (2040, 4380, 8760)),
        years=1.0,
    )
    assert set(out["by_period"]) == {2030, 2040}
    assert out["by_period"][2030]["lole_ci"] == pytest.approx([0.0, 43.8])
    assert out["by_period"][2040]["lole_ci"] == pytest.approx([0.0, 44.8])
    assert out["lole_ci"] == pytest.approx([0.0, 1.5 + 87.6])


def test_the_note_says_no_outage_was_drawn_only_then():
    p = _sampled()
    rows = _rows(p)
    assert "drew no hour" not in cf.certification_note(rows)
    cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(8760), periods=(), years=1.0
    )
    assert cf.certification_note(rows) == (
        "Must-stay-on feeders: sampled in the simulation for f1, f2. While "
        "every feeder of a must-stay-on bus is out, the bus runs on its own "
        "units and storage. Each feeder fails at its own outage rate and "
        "repair time. The bus's shortfall is part of the expected value and "
        "its confidence interval. The simulation drew no hour with f1 and f2 "
        "out together, so the upper end of the confidence interval uses their "
        "closed-form figure, 0.22 h/yr, which takes each feeder's outages as "
        "independent."
    )


def test_a_result_with_no_periods_bounds_the_whole_horizon():
    p = _sampled(u=0.01)
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 1.0)),
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=(("a", 0, 8760),),
        years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([0.0, 88.6])
    assert "by_period" not in out


def test_a_stage_the_bound_could_not_reach_says_so():
    # GK A K2: only the total carries the bound, so the stage is hub-only.
    p = _sampled(u=0.01)
    by = {2030: {"lole_hours": 0.0, "lole_ci": [0.0, 1.0]}}
    out = cf.bound_undrawn(
        _res({"crit": 0}, ci=(0.0, 1.0), by_period=by),
        [p],
        _rows(p),
        weights=np.ones(8760),
        periods=((2030, 0, 4380), (2040, 4380, 8760)),
        years=1.0,
    )
    assert out["lole_ci"] == pytest.approx([0.0, 88.6])
    assert out["by_period"] == {
        2030: {**by[2030], "pocket_note": cf.BOUND_NOT_PER_STAGE}
    }


def test_a_period_the_network_does_not_have_is_refused():
    p = _sampled(u=0.01)
    with pytest.raises(cf.PeriodMismatch, match="period x does not match"):
        cf.bound_undrawn(
            _res({"crit": 0}, ci=(0.0, 1.0), by_period={"x": {}}),
            [p],
            _rows(p),
            weights=np.ones(8760),
            periods=(("a", 0, 8760),),
            years=1.0,
        )


def test_no_periods_given_is_the_whole_horizon():
    p = _sampled(u=0.01)
    out = cf.bound_undrawn(
        _res({"crit": 0}), [p], _rows(p), weights=np.ones(8760), periods=None, years=1.0
    )
    assert out["lole_ci"] == pytest.approx([0.0, 87.6])


@pytest.mark.parametrize("expected, held", [(9.9, True), (10.0, False)])
def test_a_pocket_drawn_too_rarely_carries_its_closed_form_too(expected, held):
    p = _sampled(u=0.0001)
    rows = _rows(p)
    out = cf.bound_undrawn(
        _res({"crit": 2}, ci=(0.0, 1.0)),
        [p],
        rows,
        weights=np.ones(8760),
        periods=(),
        years=1.0,
        expected={"crit": expected},
    )
    assert out["lole_ci"][1] == pytest.approx(1.876 if held else 1.0)
    assert {r["method"] for r in rows} == {
        cf.RARELY_DRAWN_METHOD if held else cf.SAMPLED
    }


def test_a_zero_year_horizon_states_the_rows_per_horizon():
    p = _sampled(u=0.01)
    rows = _rows(p)
    cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(8760), periods=(), years=0.0
    )
    assert rows[0]["lole_ci_h"] == pytest.approx([0.0, 87.6])


def test_the_note_names_a_single_feeder_without_and():
    p = _sampled(feeders=("f1",))
    rows = _rows(p)
    cf.bound_undrawn(
        _res({"crit": 0}), [p], rows, weights=np.ones(8760), periods=(), years=1.0
    )
    assert cf.certification_note(rows).endswith(
        "The simulation drew no hour with f1 out, so the upper end of the "
        "confidence interval uses its closed-form figure, 0.22 h/yr."
    )


def test_the_note_has_one_sentence_per_pocket_with_its_own_figure():
    a = _sampled(u=0.01, buses=("a",), feeders=("fa",))
    b = _sampled(u=0.0001, buses=("b",), feeders=("fb1", "fb2"))
    rows = _rows(a) + _rows(b)
    cf.bound_undrawn(
        _res({"a": 0, "b": 0}),
        [a, b],
        rows,
        weights=np.ones(8760),
        periods=(),
        years=1.0,
    )
    note = cf.certification_note(rows)
    # Never one "together" across pockets; every figure through the review's
    # h/yr formatter (two decimals, never an exponent: UX 53).
    assert (
        "The simulation drew no hour with fa out, so the upper end of the "
        "confidence interval uses its closed-form figure, 87.6 h/yr. "
        "The simulation drew no hour with fb1 and fb2 out together, so the "
        "upper end of the confidence interval uses their closed-form figure, "
        "0.88 h/yr, which takes each feeder's outages as independent."
    ) in note


def test_a_drawn_outage_clears_an_earlier_bound_on_its_rows():
    p = _sampled()
    rows = _rows(p)
    w = np.ones(8760)
    cf.bound_undrawn(_res({"crit": 0}), [p], rows, weights=w, periods=(), years=1.0)
    cf.bound_undrawn(_res({"crit": 2}), [p], rows, weights=w, periods=(), years=1.0)
    assert rows[0]["method"] == cf.SAMPLED and "lole_ci_h" not in rows[0]
