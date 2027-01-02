# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT

import json
from dataclasses import replace

import pytest

from services.integrated_design import contracts as C
from services.integrated_design import words as W
from tests import test_integrated_design_contracts as M
from tests import test_integrated_design_page_examples as P
from tests import test_integrated_design_words as X


def read(result):
    from services.integrated_design.ways import ways

    report = ways(W._Told(result))
    json.dumps(report, allow_nan=False)
    return report


def test_three_costs_boundary_and_units():
    # The unupgraded set was not simulated. The three stored sets cost 10, 12 and 15 million.
    candidates = (
        M.candidate("b", label="<b>Battery</b>", capex_eur=10e6, max_units=1),
        M.candidate("g", label="Gas", capex_eur=12e6, max_units=1),
        M.candidate("x", label="Extra", capex_eur=15e6, max_units=1),
    )
    rows = tuple(
        M.row(
            C.UnitSet({c.id: 1}),
            M.index(v, v, v, draws=None, proof="exact fixture"),
            capex=c.capex_eur,
        )
        for c, v in zip(candidates, (4.0, 3.0, 1.0))
    )
    base = M.baseline(
        C.FIRST_DIMENSIONED, "its assets", M.row(M.NOTHING, M.index(*M.MISS))
    )
    up = M.upgrade(rows, C.UNDECIDED, 1, of=8, limit=C.SearchLimit(3, "10 s a set"))
    report = read(M.result(up=up, candidates=candidates, baseline=base))
    chosen, other = report["reached"]
    assert chosen["chosen"] and chosen["cost"] == "€ 12 m"
    assert chosen["targets"][0]["figures"][0]["at"] == 3
    assert other["difference"] == {
        "added": [{"name": "Extra", "count": 1}],
        "left_out": [{"name": "Gas", "count": 1}],
        "money": "€ 3 m more",
    }
    (near,) = report["nearly"]
    assert (
        near["units"] == "<b>Battery</b>"
    )  # Literal JSON text, as in the other readers.
    assert near["cost"] == "€ 10 m"
    assert near["miss"]["by"] == 1
    assert near["miss"]["unit"] == "h a year"
    assert near["miss"]["direction"] == "too much"
    assert report["notes"][0] == "3 of 8 possible designs simulated."


def test_good_looking_range_with_held_back_data_is_open(monkeypatch):
    from services.integrated_design.ways import ways

    sets = M.rows(M.MISS, M.MISS, M.HIT, M.HIT, M.HIT, M.HIT)
    # Every number is inside the limit, but the calculation only shows a good case.
    figure = replace(sets[-1].indices[0], held_back=(M.NO_DATA,))
    undecided = M.row(M.GGB, figure)
    told = W._Told(M.result((*sets[:-1], undecided)))

    def rejudge(*args):
        pytest.fail("the reader must use the stored target states")

    monkeypatch.setattr(C, "target_state", rejudge)
    report = ways(told)
    assert len(report["reached"]) == 3
    assert report["open"] == {
        "count": 1,
        "reasons": [{"reason": M.NO_DATA.text, "count": 1}],
    }


@pytest.mark.parametrize("dispatch", [C.NOT_SERVED, C.NOT_SOLVED])
def test_dispatch_excludes_a_set_even_with_good_figures(dispatch):
    sets = M.rows(M.MISS, M.MISS, M.HIT, M.HIT, M.HIT, M.HIT)
    last = replace(sets[-1], dispatch=dispatch, dispatch_reason="no working dispatch")
    report = read(M.result((*sets[:-1], last)))
    assert len(report["reached"]) == 3
    if dispatch == C.NOT_SOLVED:
        assert report["open"]["reasons"] == [
            {"reason": "no working dispatch", "count": 1}
        ]
    else:
        assert report["open"]["count"] == 0


def test_project_rules_exclude_broken_and_unjudged_sets():
    statuses = (C.HELD, C.HELD, C.HELD, C.HELD, C.BROKEN, C.NOT_JUDGED)
    checks = tuple(
        M.row(
            u,
            M.index(*v),
            limits=(
                C.LimitCheck("island", state, "" if state == C.HELD else "needs study"),
            ),
        )
        for u, v, state in zip(M.SETS, (M.MISS, M.MISS, *[M.HIT] * 4), statuses)
    )
    report = read(
        M.result(
            up=M.upgrade(checks, C.PROVEN, 2, without_limits=2), limits=(X.ISLAND,)
        )
    )
    assert len(report["reached"]) == 2
    assert report["open"] == {
        "count": 1,
        "reasons": [{"reason": "Island limits: needs study", "count": 1}],
    }


def test_no_price_or_overlapping_lifetime_ranges_gives_no_exact_difference():
    reached = read(P._no_price())["reached"]
    assert reached[1]["cost"] == "at least € 0"
    assert reached[0]["cost"] == "at least € 4"
    assert all(r["difference"]["money"] is None for r in reached)

    costs = (*M.APART[:3], (40.0, 31.0, 42.0), *M.APART[4:])
    rows = M.living(costs, (M.MISS, M.MISS, *[M.HIT] * 4))
    report = read(M.lifetime(rows, C.UNDECIDED, 2))
    assert report["reached"][1]["difference"]["money"] == "not clear which is cheaper"
    assert report["reached"][2]["difference"]["money"] == "€ 20 more"
    assert report["reached"][1]["cost"] == "€ 40, range € 31 to € 42"


@pytest.mark.parametrize(
    ("chosen", "other", "difference"),
    [
        ((30, 28, 32), (40, 32, 42), "not clear which is cheaper"),
        ((30, 30, 30), (40, 30, 42), "not clear which is cheaper"),
        ((30, 30, 30), (30, 30, 30), "same cost"),
    ],
)
def test_lifetime_comparison_at_shared_endpoints(chosen, other, difference):
    costs = (*M.APART[:2], chosen, other, *M.APART[4:])
    rows = M.living(costs, (M.MISS, M.MISS, *[M.HIT] * 4), C.OUTAGES_LEFT_OUT)
    report = read(M.lifetime(rows, C.PROVEN, 2))
    assert report["reached"][1]["difference"]["money"] == difference


def test_unreachable_ranks_close_rows_across_costs_and_limits_the_list():
    ranges = (
        (6.0, 5.9, 6.1),
        (8.0, 7.9, 8.1),
        (4.0, 3.9, 4.1),
        (5.0, 4.9, 5.1),
        (7.0, 6.9, 7.1),
        (9.0, 8.9, 9.1),
    )
    report = read(M.result(M.rows(*ranges), C.UNREACHABLE, 2))
    assert report["reached"] == []
    assert [n["miss"]["by"] for n in report["nearly"]] == [1, 2, 3]
    assert "The goal isn't reached." in report["notes"]


def test_nearly_requires_one_known_miss_and_a_lower_cost():
    second = M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT)
    goal = C.Goal(C.CAPEX, (M.LOLE3, second))
    share_miss, share_open, share_hit = (
        (0.9, 0.88, 0.92),
        (0.97, 0.95, 0.99),
        (0.99, 0.98, 1.0),
    )
    hit, miss = M.HIT, M.MISS
    ranges = (
        (miss, share_miss),
        (miss, share_open),
        (miss, share_hit),
        (hit, share_hit),
        (miss, share_hit),
        (hit, share_hit),
    )
    rows = tuple(
        M.row(u, M.index(*a), M.index(*b, **M.SHARE_OF_CONTRACT), goal=goal)
        for u, (a, b) in zip(M.SETS, ranges)
    )
    report = read(M.result(rows, C.PROVEN, 3, goal=goal))
    assert [r["cost"] for r in report["nearly"]] == ["€ 10"]
    assert [len(r["targets"]) for r in report["reached"]] == [2, 2]


def test_only_three_cheaper_misses_are_listed():
    rows = M.rows(*[M.MISS] * 4, *[M.HIT] * 2)
    report = read(M.result(rows, C.PROVEN, 4))
    assert [r["cost"] for r in report["nearly"]] == ["€ 0", "€ 4", "€ 10"]


def test_no_goal_and_no_upgrades():
    goal = C.Goal(C.CAPEX)
    rows = M.rows(*[M.HIT] * 6, goal=goal)
    assert read(M.result(rows, C.NO_GOAL, 0, goal=goal)) is None
    report = read(M.result(M.rows(*[M.HIT] * 6), C.NOT_NEEDED, 0))
    assert report["reached"][0]["units"] == "As first sized"
    assert report["reached"][0]["chosen"]
    assert len(report["reached"]) == 5
    assert report["reached_more"] == 1
    assert [r["cost"] for r in report["reached"]] == [
        "€ 0",
        "€ 4",
        "€ 10",
        "€ 14",
        "€ 20",
    ]


def test_first_draws_and_stored_range():
    fresh = M.row(M.G, M.index(2.4, 2.0, 2.9, draws=M.FRESH))
    up = M.upgrade(M.rows(*[M.MISS] * 2, *[M.HIT] * 4), C.PROVEN, 2, confirmed=fresh)
    report = read(M.result(up=up))
    (figure,) = report["reached"][0]["targets"][0]["figures"]
    assert (figure["at"], figure["low"], figure["high"]) == (1.0, 0.5, 2.0)
    assert any("first simulation" in n for n in report["notes"])


def test_at_least_share_and_one_period_misses():
    periods = ("2027", "2030")
    site = replace(M.SITE, periods=tuple(C.Period(p, 5.0) for p in periods))
    target = M._delivered(C.EXPORT, 0.97, C.OF_CONTRACT)
    goal = C.Goal(C.CAPEX, (target,))

    def judged(units, shares):
        return M.row(
            units,
            *(
                M.index(
                    v,
                    v,
                    v,
                    draws=None,
                    proof="exact fixture",
                    period=p,
                    **M.SHARE_OF_CONTRACT,
                )
                for p, v in zip(periods, shares)
            ),
            site=site,
            goal=goal,
        )

    rows = (
        judged(M.NOTHING, (0.98, 0.95)),
        judged(M.B, (0.97, 0.98)),
        *(judged(u, (0.99, 0.98)) for u in M.SETS[2:]),
    )
    up = M.upgrade(rows, C.PROVEN, 1, goal)
    checks = M.compliance(up.row.design, C.OPEN, checks=(), reason="not checked")
    report = read(M.result(up=up, goal=goal, site=site, compliance=checks))
    hit = report["reached"][0]["targets"][0]
    assert hit["unit"] == "%"
    assert [f["at"] for f in hit["figures"]] == pytest.approx([97, 98])
    (near,) = report["nearly"]
    assert near["miss"]["period"] == periods[1]
    assert near["miss"]["by"] == pytest.approx(2)
    assert near["miss"]["unit"] == "%"
    assert near["miss"]["direction"] == "too little"


@pytest.mark.parametrize("template", sorted(M.T.BUILDERS))
def test_every_shipped_template(template, monkeypatch):
    result = X.example(template, monkeypatch)
    assert (read(result) is None) == (not result.goal.targets)


def test_worked_curve_and_page_examples(monkeypatch):
    # Take the exact contract passed to each shipped page example without wiring the reader to W.view.
    results = []
    original = W.view

    def view(design, *args, **kwargs):
        results.append(design.result)
        return original(design, *args, **kwargs)

    monkeypatch.setattr(W, "view", view)
    P.examples(monkeypatch)
    assert len(results) >= 20
    for result in filter(None, results):
        assert (read(result) is None) == (not result.goal.targets)
