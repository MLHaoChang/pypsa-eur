# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The shared records of the integrated design (P0): a result that contradicts itself cannot be built or read, and the
records have room for every site type the app ships."""

import dataclasses
import itertools
import json
import random
import typing
from types import SimpleNamespace

import pytest

import project_templates.eh_templates as T
from services.integrated_design import contracts as C

R = dataclasses.replace
ASSUMED = C.Source(C.ASSUMED, "template value")
CALC = C.Source(C.CALCULATED, "outage simulation")
DRAWS = C.Draws(4000, 1, 0.95, 3)
FRESH = R(DRAWS, seed=2)
LOLE3 = C.Target("lole", C.CRITICAL_LOAD, "<=", 3.0, "h/yr", ASSUMED)
H2 = C.Product("h2", "Hydrogen", "t", 9000.0, "t/yr", True, ASSUMED)
SITE = C.Site("data centre", C.GRID_CONNECTED, ("it_load",))
GOAL = C.Goal(C.CAPEX, (LOLE3,))
INPUTS = {k: f"{k}-1" for k in C.SITE_INPUTS}
VERSION = C.site_version(INPUTS)
NOTHING, G, B, GB, GG, GGB = (
    C.UnitSet(x)
    for x in ({}, {"g": 1}, {"b": 1}, {"g": 1, "b": 1}, {"g": 2}, {"g": 2, "b": 1})
)
#: Every offered set, cheapest first.
SETS = (NOTHING, B, G, GB, GG, GGB)
PRICE = {"g": 10.0, "b": 4.0}
MISS, HIT, UNSURE = (9.0, 8.0, 10.0), (1.0, 0.5, 2.0), (3.0, 2.0, 4.0)


def refused(words):
    return pytest.raises(C.ContractError, match=words)


def _delivered(subject, share, of, product=None):
    return C.Target(
        "share_delivered",
        subject,
        ">=",
        share,
        "share",
        ASSUMED,
        share_of=of,
        product=product,
    )


def candidate(cid="g", **kw):
    figures = dict(
        unit_size=10.0,
        capex_eur=PRICE.get(cid, 0.0),
        annual_cost_eur=1.0,
        unavailability=0.03,
        repair_h=24.0,
    )
    base = dict(
        id=cid,
        label="Generator",
        component="Generator",
        kind="generator",
        unit="MW",
        max_units=2,
        **figures,
    )
    base.update(kw)
    base.setdefault("sources", {k: ASSUMED for k in figures if base.get(k) is not None})
    return C.Candidate(**base)


OFFER = (candidate("g"), candidate("b", max_units=1))


def index(value, low, high, name="lole", subject=C.CRITICAL_LOAD, unit="h/yr", **kw):
    base = dict(value=value, low=low, high=high, draws=DRAWS, counted=("unit", "grid"))
    return C.Index(name, subject, unit, CALC, **{**base, **kw})


def not_judged(name="lole", subject=C.CRITICAL_LOAD, unit="h/yr", **kw):
    base = dict(state=C.NOT_JUDGED, reason="the model has hourly steps")
    return C.Index(name, subject, unit, CALC, **{**base, **kw})


def design(units, version=VERSION, baseline=C.FIRST_DIMENSIONED, sizes=C.NONE):
    return C.design_version(
        version, baseline, units, [candidate(c) for c in units.counts], sizes
    )


PARTS = {C.CAPITAL: 3.0, C.FIXED_OM: 1.0, C.SALES: -4.0}


def baseline(kind, note, figures, dimensioned=(), reason=None, batteries=(), none=()):
    return C.Baseline(kind, note, figures, batteries, none, dimensioned, reason)


def row(units, *indices, goal=GOAL, site=SITE, **kw):
    capex = kw.pop("capex", sum(k * PRICE.get(c, 0) for c, k in units.counts.items()))
    own = ("version", "baseline", "sizes")
    where = design(units, **{k: kw.pop(k) for k in own if k in kw})
    return C.evaluated(where, site, goal, capex, PARTS, indices, **kw)


def rows(*ranges, sets=SETS, **kw):
    return tuple(row(u, index(*r), **kw) for u, r in zip(sets, ranges))


def steps(**changed):
    status = {**dict.fromkeys(C.STEPS, C.DONE), "outage_load_flow": C.NOT_RUN}
    status.update(changed)
    return tuple(
        C.Step(k, s, "engine", "1", 1.0, reason=None if s == C.DONE else "why")
        for k, s in status.items()
    )


CODE = C.Pinned("a grid code", INPUTS["grid_code"])
STRATEGY = C.Pinned("follows the grid", "s1")
NO_LOAD_FLOW = C.LeftOut("outage_load_flow", "No load flow.", C.WORSE)
UNCOVERED = C.LeftOut(C.COVERAGE, "The share judged is not worked out.", C.EITHER)
NO_DATA = C.LeftOut("g", "The generator has no outage data.", C.WORSE)
OLD = R(NO_DATA, id="old")
GAS, OIL = C.Machine("gas_1", "Generator"), C.Machine("oil_1", "Generator")
MORE_GAS = C.Machine("gas_2", "Generator")


def ranged(machines, cause=None, deciding=(), good_only=None):
    """``good_only``: those the cause names, unless told."""
    if good_only is None:
        named = (m for group in deciding for m in group)
        good_only = tuple(named) if cause == C.NO_BAD_CASE else ()
    return C.AssumedRange(machines, cause, deciding, good_only=good_only)


NO_MODEL = C.Absent("electrical_model", "the project has none")
SHARE_OF_CONTRACT = dict(
    name="share_delivered", subject=C.EXPORT, unit="share", share_of=C.OF_CONTRACT
)


def compliance(where, status=C.PASS, **kw):
    check = C.Check("v", "Voltage", status, "why", "campus study", CALC, assumed=())
    base = dict(checks=(check,), grid_code=CODE, strategy=STRATEGY)
    return C.Compliance(where, status, **{**base, **kw})


def upgrade(sets, outcome, chosen, goal=GOAL, confirm=None, **kw):
    if confirm is None:
        confirm = sets[chosen].fits() is True
    fresh = tuple(R(i, draws=FRESH) if i.draws else i for i in sets[chosen].indices)
    base = dict(
        curves=tuple(C.curve_of(sets, t) for t in goal.targets),
        of=6,
        confirmed=R(sets[chosen], indices=fresh) if confirm else None,
    )
    return C.Upgrade(chosen, tuple(sets), outcome=outcome, **{**base, **kw})


#: What no run counts, without a stated common cause.
SOME_STUDIES = (*C.MUST_STAY_ON, C.MAINTENANCE_SEASON)
ALWAYS = tuple(k for k in C.NOT_MODELLED if k not in (C.OTHER_CAUSES, *SOME_STUDIES))


def result(sets=None, outcome=C.PROVEN, chosen=2, up=None, **kw):
    sets = sets or rows(MISS, MISS, HIT, HIT, HIT, HIT)
    up = up or upgrade(sets, outcome, chosen, kw.get("goal", GOAL))
    base = dict(
        site_version=VERSION,
        site=SITE,
        goal=GOAL,
        candidates=OFFER,
        upgrade=up,
        compliance=compliance(up.row.design),
        steps=steps(),
        verdict=C.Verdict(C.NOT_VALIDATED, ("no load flow of the outage states",)),
        left_out=(NO_LOAD_FLOW, UNCOVERED),
        not_modelled=ALWAYS,
        time=C.TimeBasis(168, True, ()),
        money_year=2025,
        inputs=(C.InputValue("load.it_load", "IT load", 55.0, "MW", source=ASSUMED),),
    )
    if "baseline" not in kw:
        kw["baseline"] = baseline(C.FIRST_DIMENSIONED, "its assets", up.simulated[0])
    return C.Result(**{**base, **kw})


def through_json(r):
    return C.Result.from_dict(json.loads(json.dumps(r.to_dict())))


def test_a_result_survives_json_unchanged():
    assert through_json(result()) == result()


# ── versions ─────────────────────────────────────────────────────────────────


def test_a_row_has_its_own_design_id_and_the_one_site_id():
    r = result()
    ids = [x.design.id for x in r.upgrade.simulated]
    assert len(set(ids)) == 6
    assert {x.design.site_id for x in r.upgrade.simulated} == {VERSION.id}
    assert design(G).id == design(C.UnitSet({"g": 1, "b": 0})).id
    assert design(G).id != design(G, baseline=C.AS_IS).id
    assert design(G).id != design(G, C.site_version({**INPUTS, "network": "n2"})).id
    assert design(G).id != design(G, sizes="s2").id


def test_the_sizes_of_the_baseline_are_in_the_row_and_not_in_the_site():
    assert "baseline_sizes" not in C.SITE_INPUTS
    pv = C.Dimensioned("pv", 5.0, "MW", 1.0, ASSUMED)
    sizes = C.sizes_id((pv,))
    assert C.sizes_id(()) == C.NONE
    assert sizes != C.sizes_id((R(pv, amount=6.0),)) != C.sizes_id((R(pv, unit="kW"),))
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT, sizes=sizes)
    base = baseline(C.FIRST_DIMENSIONED, "x", sets[0], (pv,))
    r = result(sets, baseline=base)
    assert r.upgrade.row.design.site_id == result().upgrade.row.design.site_id
    assert r.upgrade.row.design.id != result().upgrade.row.design.id
    with refused("own sizes"):
        R(base, dimensioned=())
    with refused("starts from"):
        result((*sets[:5], row(GGB, index(*HIT))), baseline=base)
    unsolved = baseline(C.FIRST_DIMENSIONED, "x", None, (pv,), "no solution")
    with refused("starts from"):
        result(outcome=C.UNDECIDED, baseline=unsolved)
    with refused("each dimensioned asset"):
        R(unsolved, dimensioned=(pv, pv))


def test_the_size_of_a_unit_is_in_the_id_of_the_design():
    larger = C.design_version(
        VERSION, C.FIRST_DIMENSIONED, G, [candidate("g", unit_size=20.0)]
    )
    assert larger.id != design(G).id
    assert design(G).unit_sizes == {"g": C.Amount(10.0, "MW")}
    with refused("size of each of its units"):
        R(design(G), unit_sizes={})
    with refused("size on offer"):
        result(candidates=(candidate("g", unit_size=20.0), OFFER[1]))
    with refused("size on offer"):
        result(candidates=(candidate("g", unit="MVA"), OFFER[1]))


def test_an_id_is_checked_against_its_content():
    with refused("site version's id"):
        R(VERSION, id="0")
    for change in (
        dict(id="0"),
        dict(units=GG),
        dict(baseline=C.AS_IS),
        dict(sizes="s2"),
        dict(unit_sizes={"g": C.Amount(20.0, "MW")}),
    ):
        with refused("design version's id"):
            R(design(G), **change)


@pytest.mark.parametrize("name", C.SITE_INPUTS)
def test_a_site_version_names_every_input(name):
    with refused(name):
        C.site_version({k: v for k, v in INPUTS.items() if k != name})
    none = {**INPUTS, name: C.NONE}
    if name in ("island_file", "grid_code"):
        C.site_version(none)
    else:
        with refused(name):
            C.site_version(none)


def test_every_row_is_of_the_one_site_and_starts_from_the_one_baseline():
    other = C.site_version({**INPUTS, "network": "n2"})
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("site version"):
        result((*sets[:5], row(GGB, index(*HIT), version=other)))
    alien = baseline(
        C.AS_IS, "x", row(NOTHING, index(*MISS), version=other, baseline=C.AS_IS)
    )
    with refused("site version"):
        result(other_baselines=(alien,))
    with refused("starts from"):
        result((*sets[:5], row(GGB, index(*HIT), baseline=C.AS_IS)))


def test_compliance_is_of_exactly_the_chosen_set():
    with refused("chosen set"):
        result(compliance=compliance(design(GG)))
    with refused("grid code"):
        result(compliance=compliance(design(G), grid_code=C.Pinned("x", "other")))
    with refused("grid code"):
        result(compliance=compliance(design(G), grid_code=None))
    with refused("strategy"):
        compliance(design(G), strategy=None)


def test_a_connected_site_names_its_grid_code_and_an_island_need_not():
    version = C.site_version({**INPUTS, "grid_code": C.NONE})
    for grid in (C.GRID_ABSENT, C.GRID_CONNECTED):
        kw = dict(site=R(SITE, grid=grid))
        sets = rows(MISS, MISS, HIT, HIT, HIT, HIT, version=version, **kw)
        kw |= dict(site_version=version)
        kw |= dict(compliance=compliance(design(G, version), grid_code=None))
        if grid == C.GRID_ABSENT:
            result(sets, **kw)
        else:
            with refused("names its grid code"):
                result(sets, **kw)


# ── what the search shows ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "ranges,chosen,outcome",
    [
        ((HIT, HIT, HIT, HIT, HIT, HIT), 0, C.NOT_NEEDED),
        ((MISS, MISS, HIT, HIT, HIT, HIT), 2, C.PROVEN),
        ((MISS, MISS, HIT, MISS, UNSURE, HIT), 2, C.PROVEN),
        ((MISS, UNSURE, HIT, HIT, HIT, HIT), 2, C.UNDECIDED),
        ((MISS, MISS, MISS, MISS, MISS, MISS), 5, C.UNREACHABLE),
        ((MISS, MISS, MISS, MISS, MISS, UNSURE), 5, C.UNDECIDED),
        ((MISS, MISS, MISS, UNSURE, MISS, MISS), 3, C.UNDECIDED),
    ],
)
def test_the_outcome_is_the_one_the_rows_show(ranges, chosen, outcome):
    sets = rows(*ranges)
    assert through_json(result(sets, outcome, chosen)).upgrade.outcome == outcome
    for other in set(C.OUTCOMES) - {outcome}:
        with refused(f"show {outcome}"):
            result(sets, other, chosen)


def test_the_chosen_set_is_the_cheapest_answer():
    with refused("cheapest that is an answer"):
        result(rows(MISS, HIT, HIT, HIT, HIT, HIT), C.PROVEN, 2)


def test_without_an_answer_the_chosen_set_is_the_closest():
    far, near = (9.0, 8.0, 10.0), (4.0, 3.5, 5.0)
    sets = rows(far, far, far, near, far, near)
    result(sets, C.UNREACHABLE, 3)
    result(sets, C.UNREACHABLE, 5)
    for chosen in (0, 4):
        with refused("closer to the goal"):
            result(sets, C.UNREACHABLE, chosen)
    unserved = dict(dispatch=C.NOT_SERVED, dispatch_reason="sheds load")
    result([*sets[:3], row(GB, index(*near), **unserved), *sets[4:]], C.UNREACHABLE, 5)
    # What looks closer only because something is not counted shows nothing.
    held = [*rows(*[far] * 5), row(GGB, index(*near, held_back=(NO_DATA,)))]
    result(held, C.UNREACHABLE, 0)
    result(held, C.UNREACHABLE, 5)
    goal = C.Goal(C.CAPEX, (LOLE3, R(LOLE3, subject=C.HEAT)))

    def both(a, b):
        return (
            index(a, a - 0.5, a + 1),
            index(b, b - 0.5, b + 1, subject=C.HEAT),
        )

    values = ((9, 9), (9, 5), (5, 9), (7, 7), (1, 9), (2, 9))
    sets = [row(u, *both(*v), goal=goal) for u, v in zip(SETS, values)]
    for chosen in range(6):
        if chosen in (0, 2):
            with refused("closer to the goal"):
                result(sets, C.UNREACHABLE, chosen, goal=goal)
        else:
            result(sets, C.UNREACHABLE, chosen, goal=goal)


def test_sets_are_left_out_only_above_a_named_limit():
    sets = rows(MISS, MISS, HIT, sets=SETS[:3])
    with refused("measured limit"):
        upgrade(sets, C.PROVEN, 2)
    with refused("measured limit"):
        upgrade(sets, C.PROVEN, 2, limit=C.SearchLimit(6, "10 s a set"))
    limit = C.SearchLimit(5, "10 s a set")
    result(up=upgrade(sets, C.PROVEN, 2, limit=limit))
    with refused("more sets"):
        upgrade(rows(MISS, MISS, HIT, HIT, HIT, HIT), C.PROVEN, 2, of=5)
    with refused("offer does not match"):
        result(up=upgrade(sets, C.PROVEN, 2, limit=limit, of=7))


def test_proven_needs_every_cheaper_set_simulated():
    limit = C.SearchLimit(5, "10 s a set")
    gap = rows(MISS, HIT, HIT, sets=(NOTHING, G, GG))
    with refused("show undecided"):
        result(up=upgrade(gap, C.PROVEN, 1, limit=limit))
    result(up=upgrade(gap, C.UNDECIDED, 1, limit=limit))
    # All that is left out costs more, so nothing was found to be unreachable.
    with refused("show undecided"):
        result(up=upgrade(gap[:1], C.UNREACHABLE, 0, limit=limit))


def test_too_many_cheaper_sets_to_walk_through_leave_it_undecided(monkeypatch):
    monkeypatch.setattr(C, "MAX_SETS", 2)
    up = upgrade(
        rows(MISS, MISS, HIT, sets=SETS[:3]),
        C.PROVEN,
        2,
        limit=C.SearchLimit(5, "10 s a set"),
    )
    with refused("show undecided"):
        result(up=up)


def test_the_sets_come_cheapest_first_and_once():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    for wrong in ((sets[0], sets[2], sets[1], *sets[3:]), (sets[0], *sets[:5])):
        with refused("cheapest first"):
            result(wrong)


def test_equal_cost_is_decided_by_fewer_units_and_then_by_name():
    a, b = C.UnitSet({"a": 1}), C.UnitSet({"b": 1})
    keys = [C.cost_key(u, 5.0) for u in (a, b, C.UnitSet({"a": 2}))]
    assert keys == sorted(keys) and len(set(keys)) == 3
    assert C.cost_key(b, 4.999) == C.cost_key(b, 5.0001)
    assert C.cost_key(b, 4.99) < C.cost_key(a, 5.0)


def test_a_set_costs_the_sum_of_its_units():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("sum of its units"):
        result((*sets[:5], row(GGB, index(*HIT), capex=23.0)))


def test_a_lifetime_goal_orders_by_lifetime_cost_and_needs_every_set():
    goal = C.Goal(C.LIFETIME_COST, (LOLE3,))
    costs = (5.0, 4.0, -3.0, 2.0, 1.0, 0.0)
    sets = [
        row(
            u,
            index(*(MISS if u in (NOTHING, B) else HIT)),
            goal=goal,
            lifetime_cost_eur=c,
            outage_cost=C.OUTAGES_LEFT_OUT,
        )
        for u, c in zip(SETS, costs)
    ]
    order = sorted(sets, key=lambda r: r.lifetime_cost_eur)
    base = baseline(C.FIRST_DIMENSIONED, "x", sets[0])
    result(order, C.PROVEN, 0, goal=goal, baseline=base)
    with refused("cheapest first"):
        result(sets, C.PROVEN, 2, goal=goal, baseline=base)
    with refused("no lifetime cost"):
        result(
            [*order[:5], R(order[5], lifetime_cost_eur=None, outage_cost=None)],
            C.PROVEN,
            0,
            goal=goal,
            baseline=base,
        )
    some = upgrade(order[:3], C.PROVEN, 0, goal, limit=C.SearchLimit(5, "x"))
    with refused("show undecided"):
        result(up=some, goal=goal, baseline=base)


LIFETIME = C.Goal(C.LIFETIME_COST, (LOLE3,))


def living(costs, ranges, outage_cost=C.OUTAGES_COUNTED, annual_of=C.OF_SITE):
    """Sets with a lifetime cost (value, low, high), in the order of ``SETS``."""
    return [
        row(
            u,
            index(*r),
            goal=LIFETIME,
            lifetime_cost_eur=c[0],
            lifetime_cost_low=c[1],
            lifetime_cost_high=c[2],
            outage_cost=outage_cost,
            annual_of=annual_of,
        )
        for u, r, c in zip(SETS, ranges, costs)
    ]


#: Six costs whose ranges do not overlap.
APART = tuple((10.0 * k, 10.0 * k - 2, 10.0 * k + 2) for k in range(1, 7))


def lifetime(sets, outcome, chosen, **kw):
    base = baseline(C.FIRST_DIMENSIONED, "x", sets[0])
    up = upgrade(sets, outcome, chosen, LIFETIME, **kw)
    return result(up=up, goal=LIFETIME, baseline=base)


def test_the_baseline_has_a_lifetime_cost_counted_like_the_others():
    sets = living(APART, (MISS, MISS, HIT, HIT, HIT, HIT))
    assert lifetime(sets, C.PROVEN, 2).baseline.result.lifetime_cost_eur == 10.0
    bare = R(
        sets[0],
        lifetime_cost_eur=None,
        lifetime_cost_low=None,
        lifetime_cost_high=None,
        outage_cost=None,
    )
    with refused("no lifetime cost"):
        lifetime([bare, *sets[1:]], C.PROVEN, 2)
    other = R(sets[0], outage_cost=C.OUTAGES_LEFT_OUT)
    with refused("counts the cost of outages in every row"):
        lifetime([other, *sets[1:]], C.PROVEN, 2)


def test_a_lifetime_cost_says_whether_it_counts_the_cost_of_outages():
    sets = living(APART, [HIT] * 6)
    with refused("whether it counts the cost of outages"):
        R(sets[0], outage_cost=None)
    with refused("whether it counts the cost of outages"):
        row(NOTHING, index(*HIT), outage_cost=C.OUTAGES_COUNTED)
    with refused("whether it counts the cost of outages"):
        R(sets[0], outage_cost="x")
    # Left out is said, and nothing more: it may have no range.
    plain = living([(c, None, None) for c, _, _ in APART], [HIT] * 6, "left_out")
    lifetime(plain, C.NOT_NEEDED, 0)


def test_a_lifetime_cost_with_something_drawn_has_a_range():
    good = living(APART, [HIT] * 6)[0]
    for low, high, words in (
        (None, None, "has a range"),
        (8.0, None, "both ends"),
        (None, 12.0, "both ends"),
        (11.0, 12.0, "must hold its value"),
        (8.0, 9.0, "must hold its value"),
        (8.0, 10.0, "beyond its value"),
        (float("nan"), 12.0, "number"),
        (8.0, float("inf"), "number"),
    ):
        with refused(words):
            R(good, lifetime_cost_low=low, lifetime_cost_high=high)
    with refused("range of a lifetime cost it has"):
        row(NOTHING, index(*HIT), lifetime_cost_low=1.0, lifetime_cost_high=2.0)
    # Nothing drawn: exact figures leave nothing to go beyond.
    exact = index(1.0, 1.0, 1.0, draws=None, proof="closed form")
    R(good, indices=(exact,), lifetime_cost_low=10.0, lifetime_cost_high=10.0)


@pytest.mark.parametrize("fit, outcome", [(HIT, C.UNDECIDED), (MISS, C.PROVEN)])
def test_a_set_whose_lifetime_cost_overlaps_the_answers_blocks_proven(fit, outcome):
    """Also a set after the chosen one. Ranges that only touch do not overlap."""
    wrong = C.PROVEN if outcome == C.UNDECIDED else C.UNDECIDED
    for low in (20.0, 31.99):
        costs = [*APART[:3], (40.0, low, 42.0), *APART[4:]]
        sets = living(costs, (MISS, MISS, HIT, fit, HIT, HIT))
        lifetime(sets, outcome, 2)
        with refused(f"show {outcome}"):
            lifetime(sets, wrong, 2)
    apart = [*APART[:3], (40.0, 32.0, 42.0), *APART[4:]]
    lifetime(living(apart, (MISS, MISS, HIT, fit, HIT, HIT)), C.PROVEN, 2)
    # A cheaper set that is not decided blocks it as with exact costs.
    unsure = living(APART, (MISS, UNSURE, HIT, HIT, HIT, HIT))
    lifetime(unsure, C.UNDECIDED, 2)


def test_the_confirmation_has_the_lifetime_cost_of_its_own_draws():
    sets = living(APART, (MISS, MISS, HIT, HIT, HIT, HIT))
    up = upgrade(sets, C.PROVEN, 2, LIFETIME)
    base = baseline(C.FIRST_DIMENSIONED, "x", sets[0])
    kw = dict(goal=LIFETIME, baseline=base)

    def fresh(value, low, high, **more):
        cost = dict(
            lifetime_cost_eur=value, lifetime_cost_low=low, lifetime_cost_high=high
        )
        return R(up, confirmed=R(up.confirmed, **cost), **more)

    result(up=fresh(31.0, 29.0, 33.0), **kw)
    # The higher of the two high ends counts: 32 of the search, or 39 of the confirmation.
    result(up=fresh(34.0, 30.0, 39.0, outcome=C.UNDECIDED), **kw)
    with refused("show undecided"):
        result(up=fresh(34.0, 30.0, 39.0), **kw)
    near = [*APART[:3], (40.0, 31.0, 42.0), *APART[4:]]
    sets = living(near, (MISS, MISS, HIT, HIT, HIT, HIT))
    up = upgrade(sets, C.UNDECIDED, 2, LIFETIME)
    kw["baseline"] = baseline(C.FIRST_DIMENSIONED, "x", sets[0])
    result(up=fresh(29.0, 28.0, 30.0), **kw)
    # Without the cost of outages nothing in it is drawn, so it stays.
    plain = living(
        [(c, None, None) for c, _, _ in APART],
        (MISS, MISS, HIT, HIT, HIT, HIT),
        C.OUTAGES_LEFT_OUT,
    )
    up = upgrade(plain, C.PROVEN, 2, LIFETIME)
    kw["baseline"] = baseline(C.FIRST_DIMENSIONED, "x", plain[0])
    with refused("only in its figures"):
        result(up=fresh(31.0, None, None), **kw)


def test_the_baseline_has_no_lifetime_cost_as_a_difference():
    """A baseline of 100 beside an upgrade of -3 compares a whole cost with a difference."""
    ranges = [MISS, HIT, HIT, HIT, HIT, HIT]

    def of(first):
        costs = [first, *((-c, -c - 2, -c + 2) for c, _, _ in APART[1:])]
        sets = living(costs, ranges, annual_of=C.OF_DIFFERENCE)
        order = sorted(sets, key=lambda r: r.lifetime_cost_eur)
        return result(
            order,
            C.PROVEN,
            0,
            goal=LIFETIME,
            baseline=baseline(C.FIRST_DIMENSIONED, "x", sets[0]),
        )

    of((0.0, 0.0, 0.0))
    for first in ((100.0, 90.0, 110.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)):
        with refused("does not differ from itself"):
            of(first)
    # Any other set with drawn outages needs its range as before.
    with refused("beyond its value"):
        living([(0.0, 0.0, 0.0)] * 2, ranges, annual_of=C.OF_DIFFERENCE)


def test_the_range_of_a_lifetime_cost_decides_only_a_lifetime_goal():
    wide = [(c, 0.0, 99.0) for c, _, _ in APART]
    sets = living(wide, (MISS, MISS, HIT, HIT, HIT, HIT))
    lifetime(sets, C.UNDECIDED, 2)
    result(sets, C.PROVEN, 2)


def test_every_lifetime_cost_of_a_result_has_a_range_or_none_has():
    """Without the cost of outages a range is allowed, and may end at the value."""
    ends = [(c, low, c) for c, low, _ in APART]
    sets = living(ends, [HIT] * 6, C.OUTAGES_LEFT_OUT)
    lifetime(sets, C.NOT_NEEDED, 0)
    sets[5] = R(sets[5], lifetime_cost_low=None, lifetime_cost_high=None)
    with refused("in every row or in none"):
        lifetime(sets, C.NOT_NEEDED, 0)


def test_a_cut_result_keeps_the_later_set_that_may_cost_less():
    costs = [*APART[:3], (40.0, 39.0, 42.0), (50.0, 31.0, 52.0), APART[5]]
    sets = living(costs, (MISS, MISS, HIT, HIT, HIT, HIT))
    small = C.cut(lifetime(sets, C.UNDECIDED, 2), 4)
    assert sets[4] in small.upgrade.simulated
    assert small.upgrade.cut.cheaper == 3


def test_the_answer_is_the_confirmation_on_fresh_draws():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    up = upgrade(sets, C.PROVEN, 2)
    assert result(up=up).upgrade.answer is up.confirmed and up.row is sets[2]
    with refused("show undecided"):
        result(up=R(up, confirmed=None))
    with refused("fresh draws"):
        result(up=R(up, confirmed=sets[2]))
    exact = index(1.0, 1.0, 1.0, draws=None, proof="same as in the search")
    with refused("fresh draws"):
        result(up=R(up, confirmed=row(G, exact)))
    result(up=R(up, confirmed=row(G, not_judged()), outcome=C.UNDECIDED))
    with refused("of the chosen set"):
        result(up=R(up, confirmed=upgrade(sets, C.PROVEN, 3).confirmed))
    unsure = R(up, confirmed=row(G, index(*UNSURE, draws=FRESH)))
    with refused("show undecided"):
        result(up=unsure)
    assert (
        result(up=R(unsure, outcome=C.UNDECIDED)).upgrade.answer.goal_state
        == C.NOT_DECIDED
    )


def test_only_an_answer_needs_a_confirmation():
    miss = rows(*[MISS] * 6)
    result(up=upgrade(miss, C.UNREACHABLE, 5, confirm=False))
    result(up=upgrade(rows(*[UNSURE] * 6), C.UNDECIDED, 0, confirm=False))
    hit = upgrade(rows(*[HIT] * 6), C.NOT_NEEDED, 0, confirm=False)
    with refused("show undecided"):
        result(up=hit)
    for sets, outcome in ((miss, C.UNREACHABLE), (rows(*[UNSURE] * 6), C.UNDECIDED)):
        with refused("only an answer is confirmed"):
            result(up=upgrade(sets, outcome, 5, confirm=True))
    assert result(up=upgrade(miss, C.UNREACHABLE, 5)).upgrade.answer is miss[5]


def test_the_confirmation_differs_from_the_chosen_row_only_in_its_figures():
    up = upgrade(rows(MISS, MISS, HIT, HIT, HIT, HIT), C.PROVEN, 2)
    for change in (
        dict(annual_cost_eur=5.0, annual_parts={**PARTS, C.SALES: 1.0}),
        dict(dispatch=C.NOT_SOLVED, dispatch_reason="time limit"),
    ):
        with refused("only in its figures"):
            result(up=R(up, confirmed=R(up.confirmed, **change)))


def test_an_exact_figure_is_the_same_in_the_confirmation():
    exact = [
        row(u, index(v, v, v, draws=None, proof="closed form"))
        for u, v in zip(SETS, (9, 9, 1, 1, 1, 1))
    ]
    up = upgrade(exact, C.PROVEN, 2, confirm=True)
    result(up=up)
    was = up.row.indices[0]
    for other in (
        R(was, value=2.5, low=2.5, high=2.5),
        R(was, proof="another formula"),
        index(1.0, 0.5, 2.0, draws=FRESH),
        not_judged(),
    ):
        with refused("exact is the same"):
            result(up=R(up, confirmed=row(G, other)))
    # The load flow may be of the answer alone.
    seen = R(was, covered=0.9, high=1.5, unjudged=REST)
    done = dict(steps=steps(outage_load_flow=C.DONE), left_out=())
    result(up=R(up, confirmed=row(G, seen)), **done)


def test_an_exact_figure_with_something_open_may_change_inside_its_range():
    """The load flow of the answer judges what the search left open, and finds hours in it."""

    def on(before, after, **kw):
        sets = [
            row(
                u,
                before if u == G else R(before, value=v, low=v, high=v + 1, causes=()),
            )
            for u, v in zip(SETS, (9, 9, 1, 1, 1, 1))
        ]
        up = upgrade(sets, C.PROVEN, 2, confirm=True)
        done = dict(steps=steps(outage_load_flow=C.DONE), left_out=())
        result(up=R(up, confirmed=row(G, after)), **done, **kw)

    cause = C.Cause(("unit",), 1.0, 1.0, 1.0, False)
    exact = dict(draws=None, proof="closed form")
    open_ = index(1.0, 1.0, 2.0, unjudged=_unjudged(1.0), causes=(cause,), **exact)
    later = R(cause, value=1.4, low=1.4, high=1.4)
    done = dict(unjudged=(), covered=1)
    found = R(open_, value=1.4, low=1.4, high=1.4, causes=(later,), **done)
    on(open_, found)
    whole = {k: 2.0 for k in ("value", "low", "high")}
    on(open_, R(found, causes=(), **whole))
    for value in (0.9, 2.1):
        ends = {k: value for k in ("value", "low", "high")}
        with refused("exact stays inside its range"):
            on(open_, R(found, causes=(), **ends))
    # What the figure is stays the same.
    with refused("exact is the same"):
        on(open_, R(found, proof="another formula"))
    # An end that differs only by rounding is the same end.
    near = index(0.3, 0.3, 0.1 + 0.2 + 0.7, unjudged=_unjudged(0.7), **exact)
    for value in (1.0 + 1e-12, 0.3 - 1e-13):
        ends = {k: value for k in ("value", "low", "high")}
        on(near, R(near, **ends, **done))


def test_what_a_battery_does_may_change_only_with_what_was_open():
    def on(before, after):
        def at(u, figure):
            return row(u, figure, batteries=(old,))

        old = R(HELD_B, battery="old")
        nine = {k: 9.0 for k in ("value", "low")}
        sets = [at(u, R(before, **nine, high=10.0)) for u in SETS[:2]]
        sets += [at(u, before) for u in SETS[2:]]
        up = upgrade(sets, C.PROVEN, 2, confirm=True)
        base = baseline(C.FIRST_DIMENSIONED, "x", sets[0], batteries=("old",))
        done = dict(steps=steps(outage_load_flow=C.DONE), left_out=())
        result(up=R(up, confirmed=at(G, after)), baseline=base, **done)

    matters = dict(battery_matters=True, beside=(HELP,))
    exact = dict(draws=None, proof="closed form", **matters)
    open_ = index(1.0, 1.0, 2.0, unjudged=_unjudged(1.0), covered=0.9, **exact)
    other = (R(HELP, value=1.2),)
    on(open_, R(open_, beside=other))
    # The load flow can find an overload where the battery would have helped.
    calm = dict(battery_matters=False, beside=())
    on(R(open_, **calm), open_)
    with refused("show the other figure beside"):
        on(R(open_, **calm), R(open_, beside=()))
    # An effect of known size is in the figure, not open.
    closed = R(open_, covered=1, unjudged=(), sized=(BREAKER,))
    on(closed, closed)
    for change in (dict(beside=other), dict(value=1.01), calm):
        with refused("exact is the same"):
            on(closed, R(closed, **change))


@pytest.mark.parametrize("exact", [False, True])
def test_the_confirmation_shows_the_effects_of_known_size_of_the_chosen_set(exact):
    def figure(value, low, high, *sized):
        if not exact:
            return index(value, low, high, sized=sized)
        # An exact figure is as wide as the sizes.
        ends = dict(low=value, high=value + sum(x.adds for x in sized))
        return index(value, **ends, sized=sized, draws=None, proof="closed form")

    ranges = (MISS, MISS, HIT, HIT, HIT, HIT)
    sets = [
        row(u, figure(*r, *([BREAKER] if u == G else []))) for u, r in zip(SETS, ranges)
    ]
    up = upgrade(sets, C.PROVEN, 2, confirm=True)
    result(up=up)
    fresh = {} if exact else dict(draws=FRESH)
    smaller, other = R(BREAKER, adds=0.0), R(BREAKER, id="another")
    for sized in ((), (smaller,), (BREAKER, other)):
        with refused("the effects of known size of the chosen set"):
            result(up=R(up, confirmed=row(G, R(figure(*HIT, *sized), **fresh))))


def test_the_confirmation_may_size_an_effect_where_the_search_judged_nothing():
    late = dict(name="eens", unit="MWh/yr")
    sized, nothing = index(*HIT, sized=(BREAKER,), **late), not_judged(**late)

    def confirm(searched, after):
        ranges = (MISS, MISS, HIT, HIT, HIT, HIT)
        sets = [row(u, index(*r), searched) for u, r in zip(SETS, ranges)]
        up = upgrade(sets, C.PROVEN, 2)
        fresh = up.confirmed.indices[0]
        result(up=R(up, confirmed=row(G, fresh, after)))

    confirm(nothing, nothing)
    confirm(nothing, R(sized, draws=FRESH))
    # A figure the search has does not lose its effects by not being judged.
    with refused("the effects of known size of the chosen set"):
        confirm(sized, nothing)


def test_an_effect_of_known_size_that_the_site_has_is_also_in_the_answer():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    figure = {u: r.indices[0] for u, r in zip(SETS, sets)}
    breaker = R(BREAKER, adds=0.5)

    def sized(**by):
        names = dict(nothing=NOTHING, chosen=G)
        with_ = {names[k]: v for k, v in by.items()}
        return [row(u, R(figure[u], sized=with_.get(u, ()))) for u in SETS]

    # Units bring effects of their own, and make one that is there larger or smaller.
    result(sized(chosen=(breaker,)))
    for adds in (0.0, 0.2, 0.7):
        result(sized(nothing=(breaker,), chosen=(R(breaker, adds=adds),)))
    for lost in ((), (R(breaker, id="another"),)):
        with refused("that the site has"):
            result(sized(nothing=(breaker,), chosen=lost))
    # Another figure, or one that is judged in one of the two only, is not compared.
    late = dict(name="eens", unit="MWh/yr")
    known = index(*MISS, sized=(breaker,), **late)
    for after in (None, not_judged(**late)):
        more = [
            row(u, figure[u], *([known] if u == NOTHING else [after] if after else []))
            for u in SETS
        ]
        result(more)


def test_an_effect_of_the_site_is_also_in_a_figure_only_the_confirmation_has():
    late = dict(name="eens", unit="MWh/yr")
    ranges = (MISS, MISS, HIT, HIT, HIT, HIT)
    sets = [
        row(
            u,
            index(*r),
            index(*r, sized=(BREAKER,), **late) if u == NOTHING else not_judged(**late),
        )
        for u, r in zip(SETS, ranges)
    ]
    up = upgrade(sets, C.PROVEN, 2)

    def confirm(*sized):
        found = index(*HIT, sized=sized, draws=FRESH, **late)
        result(up=R(up, confirmed=row(G, up.confirmed.indices[0], found)))

    confirm(BREAKER)
    with refused("that the site has"):
        confirm()


def test_a_drawn_figure_has_one_confidence_in_every_row():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    weak = index(*MISS, draws=R(DRAWS, count=1, confidence=0.01))
    for at in (0, 1, 5):
        other = [*sets]
        other[at] = row(SETS[at], R(sets[at].indices[0], draws=weak.draws))
        with refused("one confidence"):
            result(other)
    with refused("one confidence"):
        result(sets, baseline=baseline(C.FIRST_DIMENSIONED, "note", row(NOTHING, weak)))
    # Fewer draws are fine, as a search can stop early.
    few = R(weak, draws=R(DRAWS, count=1))
    result([row(NOTHING, few), *sets[1:]])
    # The confirmation can be surer, and each figure has a confidence of its own.
    up = upgrade(sets, C.PROVEN, 2)
    sure = R(up.confirmed.indices[0], draws=R(FRESH, confidence=0.99))
    result(up=R(up, confirmed=row(G, sure)))
    late = dict(name="eens", unit="MWh/yr", draws=R(DRAWS, confidence=0.9))
    result([row(u, x.indices[0], index(*HIT, **late)) for u, x in zip(SETS, sets)])


def test_what_the_project_states_of_a_battery_is_the_same_in_every_row():
    other = C.BatteryUse("b", C.BATTERY_HELD, "control_incomplete", "No time.")

    def on(cheap, chosen, first=(), then=()):
        """Set "b" with ``cheap`` and the control ``first``; set "g, b" with ``chosen`` and ``then``."""
        ranges = (MISS, MISS, HIT, HIT, HIT, HIT)
        ways = {B: (cheap, first), GB: (chosen, then), GGB: (chosen, then)}
        sets = []
        for u, r in zip(SETS, ranges):
            use, controls = ways.get(u, (None, ()))
            figure = index(*r, battery_matters=False if use else None)
            more = dict(batteries=(use,), controls=controls) if use else {}
            sets.append(row(u, figure, **more))
        result(sets, candidates=STORAGE)

    on(BY_CONTROL, BY_CONTROL, (CONTROL,), (CONTROL,))
    for change in (
        dict(failure_chance=1),
        dict(response_s=9.0),
        dict(source=ASSUMED),
    ):
        with refused("the same control in every row"):
            on(BY_CONTROL, BY_CONTROL, (R(CONTROL, **change),), (CONTROL,))
    # It can protect more than one thing.
    on(
        BY_CONTROL,
        BY_CONTROL,
        (CONTROL, R(CONTROL, protects="t2", failure_chance=1)),
        (CONTROL,),
    )
    for code in ("no_control_stated", "no_control"):
        none = R(HELD_B, code=code)
        on(none, none)
        for a, b, c, d in (
            (none, BY_CONTROL, (), (CONTROL,)),
            (BY_CONTROL, none, (CONTROL,), ()),
        ):
            with refused("no control is controlled in none"):
                on(a, b, c, d)
    # Whether a stated control is enough can depend on the set.
    on(other, BY_CONTROL, (), (CONTROL,))


def test_another_battery_without_a_control_says_nothing_about_this_one():
    old = R(HELD_B, battery="old")
    first = row(NOTHING, index(*MISS, battery_matters=False), batteries=(old,))
    base = baseline(C.FIRST_DIMENSIONED, "x", first, batteries=("old",))
    sets = [
        row(u, *first.indices, batteries=(old, BY_CONTROL), controls=(CONTROL,))
        if "b" in u.counts
        else row(u, *first.indices, batteries=(old,))
        for u in SETS
    ]
    result(sets, C.UNREACHABLE, 0, candidates=STORAGE, baseline=base)


def test_every_row_counts_the_same_outages():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    result(sets)
    less = dict(counted=("unit",))
    result(
        [row(u, index(*MISS if k < 2 else HIT, **less)) for k, u in enumerate(SETS)],
        baseline=baseline(
            C.FIRST_DIMENSIONED, "note", row(NOTHING, index(*MISS, **less))
        ),
    )
    # The order says nothing.
    turned = R(sets[5].indices[0], counted=("grid", "unit"))
    result([*sets[:5], row(SETS[5], turned)])
    up = upgrade(sets, C.PROVEN, 2)
    short = R(up.confirmed.indices[0], **less)
    for kw in (
        # The cheaper sets lose only because more is counted against them.
        dict(sets=[*sets[:2], *(row(u, index(*HIT, **less)) for u in SETS[2:])]),
        dict(sets=[row(NOTHING, index(*MISS, **less)), *sets[1:]]),
        dict(up=R(up, confirmed=row(G, short))),
        dict(
            baseline=baseline(
                C.FIRST_DIMENSIONED, "n", row(NOTHING, index(*MISS, **less))
            )
        ),
    ):
        with refused("counts the same outages"):
            result(**kw)


def test_two_figures_and_two_periods_may_count_different_outages():
    """An outage type that is in the inputs of one figure and not of another, such as the export of the site."""
    late = dict(name="eens", unit="MWh/yr", counted=("unit",))
    sets = [
        row(u, index(*r), index(*r, **late))
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]
    result(sets, baseline=baseline(C.FIRST_DIMENSIONED, "note", sets[0]))
    site = R(SITE, periods=(C.Period("a", 3), C.Period("b", 5)))
    ways = dict(a=("unit", "grid"), b=("unit",))
    sets = [
        row(u, *(index(*r, period=p, counted=x) for p, x in ways.items()), site=site)
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]
    passed = (check(period="a"), check(period="b"))
    result(sets, site=site, compliance=compliance(design(G), checks=passed))


def test_the_confirmation_has_no_fewer_draws_and_no_less_confidence():
    up = upgrade(rows(MISS, MISS, HIT, HIT, HIT, HIT), C.PROVEN, 2)

    def on(**kw):
        return R(up, confirmed=row(G, index(*HIT, draws=R(FRESH, **kw))))

    result(up=on(count=4001, confidence=0.99))
    for kw in (dict(count=3999), dict(confidence=0.94), dict(count=1, confidence=0.01)):
        with refused("no fewer draws"):
            result(up=on(**kw))


def test_the_confirmation_may_have_figures_the_search_did_not_work_out():
    late = index(0.1, 0.05, 1, duration=C.LONG, draws=FRESH)
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    more = dict(short_interruption=C.Boundary(3.0, ASSUMED))
    up = upgrade(sets, C.PROVEN, 2)
    result(up=R(up, confirmed=row(G, *up.confirmed.indices, late)), **more)
    sets = [R(r, indices=(*r.indices, not_judged(duration=C.LONG))) for r in sets]
    up = upgrade(sets, C.PROVEN, 2)
    result(up=R(up, confirmed=row(G, up.confirmed.indices[0], late)), **more)


def test_exact_figures_need_no_confirmation():
    exact = [
        row(u, index(v, v, v, draws=None, proof="closed form"))
        for u, v in zip(SETS, (9, 9, 1, 1, 1, 1))
    ]
    result(up=upgrade(exact, C.PROVEN, 2, confirm=False))


def test_a_set_that_cannot_serve_its_load_is_no_answer():
    sets = list(rows(MISS, MISS, HIT, HIT, HIT, HIT))
    for dispatch, outcome in ((C.NOT_SERVED, C.PROVEN), (C.NOT_SOLVED, C.UNDECIDED)):
        sets[2] = row(G, index(*HIT), dispatch=dispatch, dispatch_reason="sheds load")
        up = result(tuple(sets), outcome, 3).upgrade
        assert up.curves == ((0, 3),)
    with refused("not_served"):
        row(G, index(*HIT), dispatch=C.NOT_SERVED)


ISLAND = C.ProjectLimit("island", "Runs 24 h as an island", ASSUMED)


def limited(*states, ranges=(MISS, MISS, HIT, HIT, HIT, HIT)):
    marks = {
        s: (
            C.LimitCheck(
                "island", s, "" if s == C.HELD else "too small", 10.0, 20.0, "MW"
            ),
        )
        for s in C.LIMIT_STATES
    }
    return [row(u, index(*r), limits=marks[s]) for u, r, s in zip(SETS, ranges, states)]


def test_a_set_that_breaks_a_project_limit_is_marked_and_never_proposed():
    broken, held, open_ = C.BROKEN, C.HELD, C.NOT_JUDGED
    sets = limited(broken, broken, broken, broken, held, held)
    up = upgrade(sets, C.PROVEN, 4, without_limits=2)
    r = result(up=up, limits=(ISLAND,))
    assert through_json(r) == r
    assert r.upgrade.simulated[r.upgrade.without_limits].breaks == ("island",)
    with refused("cheapest that is an answer"):
        result(up=upgrade(sets, C.PROVEN, 2, without_limits=2), limits=(ISLAND,))
    for wrong in (None, 3):
        with refused("without the project's limits"):
            result(up=R(up, without_limits=wrong), limits=(ISLAND,))
    with refused("unknown limit"):
        result(up=up)
    with refused("each limit of a set"):
        R(sets[0], limits=sets[0].limits * 2)
    with refused("not held to a limit"):
        result(up=up, limits=(ISLAND, R(ISLAND, id="other")))
    sets = limited(broken, broken, open_, held, held, held)
    with refused("show undecided"):
        result(up=upgrade(sets, C.PROVEN, 3, without_limits=2), limits=(ISLAND,))
    sets = limited(broken, broken, broken, broken, broken, broken)
    sets[5] = R(
        sets[5],
        limits=limited(*[held] * 6)[5].limits,
        dispatch=C.NOT_SERVED,
        dispatch_reason="x",
    )
    with refused("that others hold"):
        result(up=upgrade(sets, C.UNREACHABLE, 4, without_limits=2), limits=(ISLAND,))
    result(up=upgrade(sets, C.UNREACHABLE, 5, without_limits=2), limits=(ISLAND,))
    with refused("why a limit"):
        C.LimitCheck("island", C.BROKEN)


def test_a_baseline_that_only_breaks_a_limit_is_the_answer_without_limits():
    sets = limited(C.BROKEN, C.BROKEN, *[C.HELD] * 4, ranges=[HIT] * 6)
    r = result(up=upgrade(sets, C.PROVEN, 2, without_limits=0), limits=(ISLAND,))
    assert r.upgrade.row.units == G
    assert not r.upgrade.simulated[r.upgrade.without_limits].units.counts
    with refused("show proven"):
        up = upgrade(sets, C.NOT_NEEDED, 2, without_limits=0)
        result(up=up, limits=(ISLAND,))


def test_the_chosen_set_breaks_a_limit_only_when_every_set_does():
    sets = limited(*[C.BROKEN] * 6)
    up = upgrade(sets, C.UNREACHABLE, 2, without_limits=2)
    assert result(up=up, limits=(ISLAND,)).upgrade.row.breaks == ("island",)
    sets = limited(C.HELD, *[C.BROKEN] * 5)
    with refused("that others hold"):
        result(up=upgrade(sets, C.UNREACHABLE, 2, without_limits=2), limits=(ISLAND,))
    result(up=upgrade(sets, C.UNREACHABLE, 0, without_limits=2), limits=(ISLAND,))


def test_the_set_without_upgrades_is_the_baseline():
    base = baseline(C.FIRST_DIMENSIONED, "x", row(NOTHING, index(*HIT)))
    with refused("is the baseline"):
        result(baseline=base)


def test_a_curve_is_the_one_the_rows_give():
    up = upgrade(rows(MISS, MISS, HIT, HIT, HIT, HIT), C.PROVEN, 2)
    assert up.curves == ((0, 2),)
    for wrong in ((), ((2, 0),), ((0, 2, 2),), ((0, 1, 2),)):
        with refused("curve"):
            result(up=R(up, curves=wrong))


def test_a_curve_leaves_out_sets_another_beats():
    def curve(target, values, **kw):
        sets = [row(u, index(v, 0.0, 10.0, **kw)) for u, v in zip(SETS, values)]
        return C.curve_of(sets, target)

    assert curve(LOLE3, (9.0, 4.0, 5.0, 4.0, 1.0)) == (0, 1, 4)
    target = C.Target(
        "share_delivered", C.EXPORT, ">=", 0.9, "share", ASSUMED, share_of=C.OF_CONTRACT
    )
    sets = [
        row(u, index(v, 0.0, 1.0, **SHARE_OF_CONTRACT))
        for u, v in zip(SETS, (0.5, 0.4, 0.8))
    ]
    assert C.curve_of(sets, target) == (0, 2)
    assert C.curve_of([row(G, not_judged())], LOLE3) == ()
    assert C.curve_of([row(G, index(*HIT, duration=C.LONG))], LOLE3) == ()
    two = row(G, index(1, 0, 2, period="a"), index(5, 4, 6, period="b"))
    assert C.curve_of([row(NOTHING, index(4, 3, 5)), two], LOLE3) == (0,)


def test_a_curve_compares_only_sets_held_back_by_the_same():
    held = index(0.1, 0.0, 1.0, held_back=(NO_DATA,))
    sets = [row(NOTHING, index(*MISS)), row(B, held), row(G, index(*HIT))]
    assert C.curve_of(sets, LOLE3) == (0, 1, 2)


def test_without_a_goal_there_is_nothing_to_search_for():
    goal = C.Goal(C.CAPEX)
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT, goal=goal)
    r = result(sets, C.NO_GOAL, 0, goal=goal)
    assert r.upgrade.answer.goal_state == C.NO_GOAL and r.upgrade.curves == ()
    with refused("nothing to add"):
        result(sets, C.NO_GOAL, 2, goal=goal)
    broken = [
        R(r, goal_state=C.NO_GOAL, target_states=())
        for r in limited(C.BROKEN, *[C.HELD] * 5)
    ]
    up = upgrade(broken, C.NO_GOAL, 0, goal)
    result(up=up, goal=goal, limits=(ISLAND,))


# ── a long result, cut ───────────────────────────────────────────────────────


def test_a_cut_result_keeps_what_the_answer_rests_on_and_the_true_numbers():
    whole = result(rows(MISS, MISS, MISS, MISS, HIT, HIT), C.PROVEN, 4)
    assert C.cut(whole, 6) is whole
    small = C.cut(whole, 4)
    up = small.upgrade
    assert [r.units for r in up.simulated] == [NOTHING, B, G, GG]
    assert (up.count, up.cut.cheaper, up.outcome) == (6, 4, C.PROVEN)
    assert up.row == whole.upgrade.row and up.answer == whole.upgrade.answer
    assert through_json(small) == small
    assert C.cut(small, 5) is small
    again = C.cut(R(whole, inputs=()), 5).upgrade
    assert [r.units for r in again.simulated] == [NOTHING, B, G, GB, GG]


def _many(prices, chosen, figures, outcome):
    """27 sets of up to two units of a, b and c: ``figures(place, units, chosen place)`` has the range of each."""
    offer = tuple(
        candidate(k, capex_eur=p, annual_cost_eur=None if p is None else 1.0)
        for k, p in prices.items()
    )
    units = [
        C.UnitSet(dict(zip("abc", k))) for k in itertools.product(range(3), repeat=3)
    ]
    units.sort(key=lambda u: C.capex_key(u, prices))
    place = units.index(C.UnitSet(chosen))
    sets = [
        row(
            u,
            index(*figures(k, dict(u.counts), place)),
            capex=C._capex(u, prices),
            unpriced=tuple(C._missing(u, prices)),
        )
        for k, u in enumerate(units)
    ]
    r = C.cut(result(up=upgrade(sets, outcome, place, of=27), candidates=offer), 4)
    return [dict(x.units.counts) for x in r.upgrade.simulated]


def test_a_cut_result_keeps_the_sets_with_one_unit_fewer():
    kept = _many(
        {"a": 1.0, "b": 1.5, "c": 1.7},
        {"b": 2, "c": 1},
        lambda k, u, chosen: HIT if k >= chosen else MISS,
        C.PROVEN,
    )
    assert kept == [{}, {"b": 2}, {"b": 1, "c": 1}, {"b": 2, "c": 1}]


def test_a_cut_result_keeps_the_set_that_leaves_it_undecided():
    late = {"a": 2, "c": 1}
    kept = _many(
        {"a": None, "b": 1.5, "c": 1.7},
        {"b": 1, "c": 1},
        lambda k, u, chosen: HIT if k == chosen or u == late else MISS,
        C.UNDECIDED,
    )
    assert late in kept
    late = {"a": 1, "b": 2, "c": 1}
    kept = _many(
        {"a": 1.0, "b": 1.5, "c": 1.7},
        {},
        lambda k, u, chosen: (5.0, 2.0, 8.0) if u == late else (4.0, 3.5, 5.0),
        C.UNDECIDED,
    )
    assert late in kept


def test_a_cut_result_keeps_the_undecided_set_and_the_one_without_limits():
    unsure = C.cut(result(rows(MISS, MISS, MISS, UNSURE, HIT, HIT), C.UNDECIDED, 4), 4)
    assert GB in [r.units for r in unsure.upgrade.simulated]
    sets = limited(*[C.BROKEN] * 5, C.HELD)
    up = upgrade(sets, C.PROVEN, 5, without_limits=2)
    small = C.cut(result(up=up, limits=(ISLAND,)), 1).upgrade
    assert len(small.simulated) == 4
    assert small.simulated[small.without_limits].units == G


def test_the_numbers_of_a_cut_result_fit_its_rows():
    up = C.cut(result(rows(MISS, MISS, MISS, MISS, HIT, HIT), C.PROVEN, 4), 4).upgrade
    for simulated, cheaper in ((4, 3), (6, 2), (6, 6)):
        with refused("numbers of a cut result"):
            R(up, cut=C.Cut(simulated, cheaper))
    limit = C.SearchLimit(4, "x")
    left_out = R(up, cut=C.Cut(5, 4), limit=limit)
    result(up=left_out)
    for wrong in (dict(cut=C.Cut(5, 3), limit=limit), dict(cut=C.Cut(6, 5))):
        with refused("show undecided"):
            result(up=R(up, **wrong))


def test_a_cut_result_with_too_many_sets_to_walk_through_is_undecided(monkeypatch):
    whole = result(rows(MISS, MISS, MISS, MISS, HIT, HIT), C.PROVEN, 4)
    up = C.cut(whole, 4).upgrade
    monkeypatch.setattr(C, "MAX_SETS", 2)
    with refused("show undecided"):
        result(up=up)


# ── steps and the verdict ────────────────────────────────────────────────────


def test_a_result_has_every_step_in_order():
    for wrong in ((), steps()[:3], (*steps()[1:], steps()[0]), (*steps(), steps()[0])):
        with refused("steps in order"):
            result(steps=wrong)
    with refused("step's name"):
        C.Step("other", C.DONE, "engine", "1", 1.0)
    with refused("reason"):
        C.Step("upgrade", C.NOT_RUN, "engine", "1", 1.0)
    # A run that was cancelled or failed stores no result.
    for status in ("stopped", "failed"):
        with refused("step's status"):
            C.Step("upgrade", status, "engine", "1", 1.0, reason="x")


@pytest.mark.parametrize("name", ["baseline", "upgrade", "compliance"])
def test_a_stored_result_has_its_steps_done(name):
    words = "compliance was run" if name == "compliance" else f"{name} step done"
    for outcome in (C.PROVEN, C.UNDECIDED):
        with refused(words):
            result(outcome=outcome, steps=steps(**{name: C.NOT_RUN}))


@pytest.mark.parametrize("cause", C.NOT_RUN_CAUSES)
def test_compliance_is_not_run_only_without_a_usable_electrical_model(cause):
    absent = (NO_MODEL,) if cause == C.MODEL_ABSENT else ()
    site = R(SITE, absent=absent)
    none = C.Compliance(design(G), C.NOT_RUN, (), reason="why", cause=cause)
    kw = dict(compliance=none, steps=steps(compliance=C.NOT_RUN))
    r = result(site=site, **kw)
    assert through_json(r) == r
    for half in kw:
        with refused("compliance was run exactly when|exactly when the site has none"):
            result(site=site, **{half: kw[half]})
    with refused("exactly when the site has none"):
        result(site=R(SITE, absent=() if absent else (NO_MODEL,)), **kw)
    with refused("baseline step done"):
        both = steps(compliance=C.NOT_RUN, baseline=C.NOT_RUN)
        result(site=site, compliance=none, steps=both)
    with refused("no load flow without"):
        both = steps(compliance=C.NOT_RUN, outage_load_flow=C.DONE)
        result(site=site, compliance=none, steps=both)
    for wrong in (None, "it crashed"):
        with refused("compliance has a cause|why compliance was not run"):
            R(none, cause=wrong)
    with refused("compliance has a cause"):
        R(compliance(design(G)), cause=cause)


def test_an_outcome_needs_the_baseline():
    none = baseline(C.FIRST_DIMENSIONED, "x", None, reason="no solution")
    empty = row(NOTHING, not_judged())
    sets = [empty, *rows(MISS, HIT, HIT, HIT, HIT, sets=SETS[1:])]
    up = upgrade(sets, C.UNDECIDED, 2)
    result(up=up, baseline=none)
    with refused("show undecided"):
        result(up=R(up, outcome=C.PROVEN), baseline=none)


def test_a_baseline_without_figures_has_none_as_a_simulated_set():
    none = baseline(C.FIRST_DIMENSIONED, "x", None, reason="no solution")
    with refused("has none as a simulated set"):
        result(outcome=C.UNDECIDED, baseline=none)


REST = (C.Unjudged("no solution of the load flow", 0.5),)


def valid(**kw):
    judged = [
        row(u, index(*r, covered=1))
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]
    base = dict(
        up=upgrade(judged, C.PROVEN, 2),
        steps=steps(outage_load_flow=C.DONE),
        verdict=C.Verdict(C.VALIDATED, ()),
        left_out=(),
        time=C.TimeBasis(8760, False, ()),
    )
    return result(**{**base, **kw})


def test_validated_needs_the_goal_every_check_every_step_and_every_state():
    assert valid().verdict.state == C.VALIDATED
    up = valid().upgrade
    part = R(
        up,
        confirmed=row(G, index(1, 0.5, 2, covered=0.9, unjudged=REST, draws=FRESH)),
    )
    unsure = [row(u, index(*UNSURE, covered=1)) for u in SETS]
    for change in (
        dict(compliance=compliance(design(G), C.OPEN)),
        dict(compliance=compliance(design(G), C.FAIL)),
        *(dict(left_out=(R(NO_LOAD_FLOW, effect=e),)) for e in C.EFFECTS),
        dict(time=C.TimeBasis(168, True, ())),
        dict(up=part),
        dict(up=upgrade(unsure, C.UNDECIDED, 0)),
    ):
        with refused("validated only"):
            valid(**change)


BREAKER = C.Sized(
    "breaker_fails", "A breaker or its relay fails to clear a fault.", 0.015, ASSUMED
)


def valid_with(*indices, goal=GOAL, **kw):
    """A validated result whose chosen set has the figures ``indices``."""
    sets = [
        row(u, *(indices if u == G else [R(i, **BAD) for i in indices]), goal=goal)
        for u in SETS
    ]
    return valid(up=upgrade(sets, C.PROVEN, 2, goal), goal=goal, **kw)


BAD = dict(value=9.0, low=8.0, high=10.0)


def test_an_effect_of_known_size_raises_the_bad_end():
    """VALIDATED-1: 2.99 and 0.015 more is not within 3."""
    near = index(1.0, 0.5, 2.99)
    assert C.target_state(LOLE3, near) == C.REACHED
    with refused("must hold what was not judged"):
        index(1.0, 0.5, 1.01, sized=(BREAKER,))
    with refused("beyond its value"):
        index(1.0, 0.5, 1.015, sized=(BREAKER,))
    raised = R(near, high=3.005, sized=(BREAKER,))
    assert C.target_state(LOLE3, raised) == C.NOT_DECIDED
    # Together with what was not judged, and also after every state was judged.
    both = dict(sized=(R(BREAKER, adds=0.5),), unjudged=_unjudged(0.4))
    index(1.0, 0.5, 2.0, **both)
    with refused("beyond its value"):
        index(1.0, 0.5, 1.9, **both)
    index(1.0, 0.5, 2.0, covered=1, sized=(BREAKER,))
    share = R(BREAKER, adds=0.2)
    with refused("must hold what was not judged"):
        index(0.9, 0.8, 0.95, sized=(share,), **SHARE_OF_CONTRACT)
    index(0.9, 0.65, 0.95, sized=(share,), **SHARE_OF_CONTRACT)
    with refused("each effect"):
        index(1.0, 0.5, 2.0, sized=(BREAKER, BREAKER))
    with refused("no value"):
        not_judged(sized=(BREAKER,))


ENERGY = C.Target("eens", C.CRITICAL_LOAD, "<=", 3.0, "MWh/yr", ASSUMED)
CO2 = C.Target("co2", C.WHOLE_SITE, "<=", 3.0, "t/yr", ASSUMED)


def test_a_size_for_the_hours_is_none_for_the_energy():
    one = index(1.0, 0.5, 2.0, covered=1, sized=(BREAKER,))
    valid_with(one)
    two = C.Goal(C.CAPEX, (LOLE3, ENERGY))
    lost = R(one, index="eens", unit="MWh/yr")
    valid_with(one, lost, goal=two)
    with refused("validated only"):
        valid_with(one, R(lost, sized=()), goal=two)
    # A size of 0 is a size.
    valid_with(one, R(lost, sized=(R(BREAKER, adds=0.0),)), goal=two)


def test_a_part_of_the_year_is_validated_only_when_nothing_changes_over_it():
    with refused("validated only"):
        valid(time=C.TimeBasis(168, True, ()))
    valid(time=C.TimeBasis(168, True, (), True, "one flat load, no wind or sun"))
    with refused("stand for the whole year"):
        C.TimeBasis(168, True, (), True)


def test_a_year_of_copied_weeks_is_never_validated():
    valid(time=C.TimeBasis(8760, False, ()))
    with refused("without copies"):
        valid(time=C.TimeBasis(8760, False, ("Load site, p_set",)))
    with refused("changes over the year"):
        C.TimeBasis(168, True, ("Load site, p_set",), True, "one flat load")
    with pytest.raises(TypeError):
        C.TimeBasis(8760, False)  # a run that never looked says so by failing


def test_yearly_figures_from_a_part_of_the_year_are_scaled():
    for hours in (1, 168, 8759):
        with refused("part of the year"):
            C.TimeBasis(hours, False, ())
    C.TimeBasis(8760, False, ())


def test_a_figure_that_is_no_goal_does_not_refuse_validated():
    part = index(1.0, 0.5, 2.0, covered=0.9, unjudged=REST, subject=C.HEAT)
    valid_with(index(1.0, 0.5, 2.0, covered=1), part)
    with refused("validated only"):
        valid_with(R(part, subject=C.CRITICAL_LOAD))


def test_the_co2_of_the_site_needs_no_share_judged_to_be_validated():
    hours = index(1.0, 0.5, 2.0, covered=1)
    air = R(hours, index="co2", subject=C.WHOLE_SITE, unit="t/yr", covered=None)
    valid_with(hours, air, goal=C.Goal(C.CAPEX, (LOLE3, CO2)))
    # With nothing but the CO2 as a goal, the load flow still has to be run.
    kw = dict(goal=C.Goal(C.CAPEX, (CO2,)))
    valid_with(air, **kw)
    with refused("validated only"):
        valid_with(air, steps=steps(), left_out=(UNCOVERED,), **kw)


def test_what_no_run_counts_is_named_in_every_result():
    every = ALWAYS
    for build in (result, valid):
        # The table can grow: an earlier result names fewer.
        build(not_modelled=(C.INDEPENDENT,))
        for wrong in ((), (*every, "more"), ("more",)):
            with refused("what no run counts"):
                build(not_modelled=wrong)
        with refused("each thing no run counts"):
            build(not_modelled=(C.INDEPENDENT,) * 2)
        for wrong in (every[:1], (C.OTHER_CAUSES,), (*every, C.OTHER_CAUSES)):
            with refused("fail independently"):
                build(not_modelled=wrong)
    with refused("has no size"):
        known = C.LeftOut(every[0], "x", C.WORSE)
        result(left_out=(NO_LOAD_FLOW, UNCOVERED, known))
    with refused("has no size"):
        valid_with(index(1.0, 0.5, 2.0, covered=1, sized=(R(BREAKER, id=every[0]),)))


def test_a_stated_common_cause_is_counted_or_refuses_validated():
    plain = index(1.0, 0.5, 2.0, covered=1)
    counted = R(plain, counted=("unit", C.COMMON_CAUSE))
    said = dict(not_modelled=tuple(k for k in C.NOT_MODELLED if k != C.INDEPENDENT))
    valid_with(counted, **said)
    with refused("fail independently"):
        valid_with(counted)
    group = dict(common_cause_group="gas", common_cause_share=0.1, sources=ALL)
    offer = (R(OFFER[0], **group), OFFER[1])
    valid_with(counted, candidates=offer, **said)
    with refused("validated only"):
        valid_with(plain, candidates=offer, **said)
    # Not of a unit the answer does not have.
    other = (OFFER[0], R(OFFER[1], **group))
    valid_with(plain, candidates=other)
    # Counted in one figure of the goal and not in the other. The CO2 of the site has no outages.
    lost = R(counted, index="eens", unit="MWh/yr")
    two = C.Goal(C.CAPEX, (LOLE3, ENERGY))
    valid_with(counted, lost, goal=two, **said)
    with refused("validated only"):
        valid_with(counted, R(lost, counted=("unit",)), goal=two, **said)
    air = R(plain, index="co2", subject=C.WHOLE_SITE, unit="t/yr", counted=())
    valid_with(counted, air, goal=C.Goal(C.CAPEX, (LOLE3, CO2)), **said)


def test_the_number_of_outages_is_not_judged_yet():
    count = dict(name="outage_frequency", unit="1/yr")
    not_judged(**count)
    with refused("no engine can judge"):
        index(1.0, 0.5, 2.0, **count)


def test_compliance_applies_to_every_site_with_a_connection():
    none = C.Compliance(design(G), C.DOES_NOT_APPLY, (), reason="no grid")
    with refused("applies to every site"):
        result(compliance=none)
    kw = dict(site=R(SITE, grid=C.GRID_ABSENT))
    result(rows(MISS, MISS, HIT, HIT, HIT, HIT, **kw), compliance=none, **kw)


def test_validated_needs_the_load_flow_of_the_outage_states():
    with refused("validated only"):
        result(verdict=C.Verdict(C.VALIDATED, ()))


def test_a_reached_goal_may_stand_beside_not_validated():
    r = result()
    assert r.upgrade.answer.goal_state == C.REACHED
    assert r.verdict.state == C.NOT_VALIDATED


def test_a_verdict_has_a_reason_exactly_when_it_is_not_validated():
    for state, reasons in (
        (C.NOT_VALIDATED, ()),
        (C.VALIDATED, ("x",)),
        (C.NOT_VALIDATED, (" ",)),
    ):
        with refused("reason"):
            C.Verdict(state, reasons)


def test_what_is_left_out_says_which_way_it_moves_the_figures():
    with refused("effect"):
        C.LeftOut("x", "X.", "makes it worse")


# ── targets and figures ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "low,high,state",
    [
        (0.1, 3.0, C.REACHED),
        (3.1, 5.0, C.NOT_REACHED),
        (2.0, 4.0, C.NOT_DECIDED),
        (3.0, 4.0, C.NOT_DECIDED),
    ],
)
def test_a_target_is_decided_only_when_the_range_is_on_one_side(low, high, state):
    assert C.target_state(LOLE3, index((low + high) / 2, low, high)) == state


@pytest.mark.parametrize(
    "low,high,state",
    [(0.97, 0.99, C.REACHED), (0.5, 0.96, C.NOT_REACHED), (0.9, 0.97, C.NOT_DECIDED)],
)
def test_a_share_has_to_be_at_least_its_limit(low, high, state):
    target = _delivered(C.EXPORT, 0.97, C.OF_CONTRACT)
    figure = index((low + high) / 2, low, high, **SHARE_OF_CONTRACT)
    assert C.target_state(target, figure) == state


def test_each_scope_has_its_own_outcome():
    """A microgrid: the whole site reaches its goal, the hospital does not."""
    goal = C.Goal(C.CAPEX, (R(LOLE3, subject=C.ALL_LOAD, limit=20.0), LOLE3))
    both = (index(9, 8, 10, subject=C.ALL_LOAD), index(9, 8, 10))
    sets = tuple(row(u, *both, goal=goal) for u in SETS)
    r = through_json(result(sets, C.UNREACHABLE, 0, goal=goal))
    assert r.upgrade.answer.target_states == (C.REACHED, C.NOT_REACHED)
    assert r.upgrade.answer.goal_state == C.NOT_REACHED
    assert len(r.upgrade.curves) == 2
    with refused("does not match its figures"):
        result(
            tuple(R(s, target_states=(C.REACHED,) * 2) for s in sets),
            C.UNREACHABLE,
            0,
            goal=goal,
        )


def test_a_goal_state_that_its_figures_do_not_show_is_refused():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("does not match its figures"):
        result((*sets[:5], R(sets[5], goal_state=C.NOT_DECIDED)))


def test_a_goal_has_one_limit_per_scope():
    with refused("limit for each scope"):
        C.Goal(C.CAPEX, (LOLE3, R(LOLE3, limit=5.0)))
    with refused("minimised"):
        C.Goal("emissions")


def test_a_goal_holds_in_every_period_and_is_never_averaged():
    periods = (C.Period("2027", 3), C.Period("2030", 5))
    good, bad = index(*HIT, period="2027"), index(*MISS, period="2030")
    unsure = index(*UNSURE, period="2030")

    def state(*figures):
        return C.target_states(GOAL, figures, periods)[0]

    assert state(good, bad) == C.NOT_REACHED
    assert state(good, unsure) == C.NOT_DECIDED
    assert state(good) == C.NOT_DECIDED
    assert state(good, R(good, period="2030")) == C.REACHED


def test_a_row_has_a_figure_for_every_target_and_period():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    for other in (
        index(*HIT, subject=C.ALL_LOAD),
        index(*HIT, duration=C.SHORT),
        index(*HIT, name="outage_hours"),
    ):
        with refused("missing for a target"):
            result((*sets[:5], row(GGB, other)))
    result((*sets[:5], row(GGB, not_judged())))
    with refused("not a period"):
        result((*sets[:5], row(GGB, index(*HIT), index(*HIT, period="2040"))))


def test_a_figure_that_was_not_judged_never_reaches_a_goal():
    assert C.target_state(LOLE3, not_judged()) == C.NOT_DECIDED


def test_a_figure_without_a_value_has_a_reason_and_is_never_zero():
    for state in (C.NOT_JUDGED, C.NOT_RUN, C.DOES_NOT_APPLY):
        with refused("reason"):
            not_judged(state=state, reason=None)
        for name in ("value", "low", "high", "covered"):
            with refused("no value"):
                not_judged(state=state, **{name: 0.0})
        for more in (dict(draws=DRAWS), dict(proof="x"), dict(unjudged=REST)):
            with refused("no value"):
                not_judged(state=state, **more)
    with refused("no value"):
        not_judged(causes=(C.Cause(("unit",), 0.0, 0.0, 0.0, True),))
    with refused("number"):
        index(None, None, None)


def test_no_shortfall_seen_is_not_zero():
    with refused("beyond its value"):
        index(0.0, 0.0, 0.0)
    assert C.target_state(LOLE3, index(0.0, 0.0, 4.0)) == C.NOT_DECIDED
    index(0.0, 0.0, 0.0, draws=None, proof="two units each carry the load")
    for kw in (dict(draws=None), dict(proof="both"), dict(draws=None, proof=" ")):
        with refused("exact"):
            index(0.0, 0.0, 1.0, **kw)


def test_a_drawn_range_goes_beyond_its_value_on_the_bad_side():
    for value, low, high, kw in (
        (2.0, 1.0, 2.0, {}),
        (8759.0, 8000.0, 8759.0, {}),
        (0.9, 0.9, 1.0, SHARE_OF_CONTRACT),
        (9000.0, 1.0, 9000.0, dict(name="eens", unit="MWh/yr")),
        (0.0, 0.0, 1.0, dict(unjudged=_unjudged(1.0))),
    ):
        with refused("beyond its value"):
            index(value, low, high, **kw)
    index(1.0, 0.5, 2.0, unjudged=_unjudged(1.0), draws=None, proof="formula")
    with refused("at most 8760 hours"):
        index(8000.0, 7000.0, 8761.0)
    index(9000.0, 8000.0, 9500.0, name="eens", unit="MWh/yr")
    # Nothing is worse than every hour short, or nothing delivered.
    index(8760.0, 8700.0, 8760.0)
    index(0.0, 0.0, 0.1, **SHARE_OF_CONTRACT)
    index(0.0, 0.0, 0.1)
    index(1.0, 0.9, 1.0, **SHARE_OF_CONTRACT)


def test_a_drawn_range_goes_beyond_its_value_on_the_good_side_too():
    """3.01 (3.01 to 9) from draws is no sure miss of 3."""
    for value, low, high, kw in (
        (3.01, 3.01, 9.0, {}),
        (0.9, 0.8, 0.9, SHARE_OF_CONTRACT),
        (0.0, 0.0, 0.0, SHARE_OF_CONTRACT),
    ):
        with refused("on the good side"):
            index(value, low, high, **kw)
    for value in (0.9, 1.1):
        with refused("on the good side"):
            of_reference(value, 0.8, value)
    # Nothing is better than no hour short, or all of a contract delivered.
    index(0.0, 0.0, 1.0)
    index(1.0, 0.9, 1.0, **SHARE_OF_CONTRACT)


def test_a_share_of_1_with_no_failure_seen_is_the_best_of_every_share():
    """What the baseline delivers without a failure is the most it can deliver."""
    seen = of_reference(1.0, 0.99, 1.0)
    target = _delivered(C.EXPORT, 0.97, C.OF_NO_FAILURES)
    assert C.target_state(target, seen) == C.REACHED
    index(1.0, 0.99, 1.0, **SHARE_OF_CONTRACT)
    # An upgraded plant can deliver more, and its range too.
    of_reference(1.0, 0.99, 1.05)


def test_an_exact_figure_has_no_range_and_no_sampled_cause():
    exact = dict(draws=None, proof="closed form")
    index(1.0, 1.0, 1.0, **exact)
    for low, high in ((0.0, 2.0), (0.5, 1.0), (1.0, 2.0)):
        with refused("exact figure with nothing open"):
            index(1.0, low, high, **exact)
        index(1.0, low, high, battery_matters=True, **exact)
    index(1.0, 1.0, 1.5, sized=(R(BREAKER, adds=0.5),), **exact)
    cause = C.Cause(("unit",), 1.0, 0.5, 2.0, True)
    index(1.0, 1.0, 1.0, causes=(R(cause, sampled=False),), **exact)
    with refused("no sampled cause"):
        index(1.0, 1.0, 1.0, causes=(cause,), **exact)


def _unjudged(*amounts):
    return tuple(C.Unjudged(f"reason {k}", a) for k, a in enumerate(amounts))


def test_the_states_not_judged_are_inside_the_range():
    part = index(1.0, 0.5, 2.0, covered=0.9)
    assert C.target_state(LOLE3, part) == C.NOT_DECIDED
    whole = _unjudged(0.4, 0.5)
    assert C.target_state(LOLE3, R(part, unjudged=whole)) == C.REACHED
    assert C.target_state(LOLE3, R(part, unjudged=whole, high=3.5)) == C.NOT_DECIDED
    assert C.target_state(LOLE3, R(part, covered=1)) == C.REACHED
    with refused("must hold what was not judged"):
        R(part, unjudged=_unjudged(0.5, 0.6))
    with refused("nothing is left unjudged"):
        R(part, covered=1, unjudged=_unjudged(0.5))
    share = SHARE_OF_CONTRACT
    index(0.9, 0.65, 0.95, unjudged=_unjudged(0.2), **share)
    index(0.9, 0.0, 0.95, unjudged=_unjudged(1.0), **share)
    index(8000.0, 7000.0, 8760.0, unjudged=_unjudged(900.0))
    # Rounding: 0.3 - 0.1 is just below 0.2, and 0.9 - 0.7 just above.
    exact = dict(unjudged=_unjudged(0.2), draws=None, proof="formula", **share)
    index(0.3, 0.1, 0.4, **exact)
    with refused("beyond what was not judged"):
        index(0.9, 0.7, 0.95, unjudged=_unjudged(0.2), **share)
    index(0.0, 0.0, 1e-7)
    with refused("must hold what was not judged"):
        index(0.9, 0.8, 1.0, unjudged=_unjudged(0.2), **share)


def test_what_was_not_judged_has_its_reason_and_what_it_adds():
    for reason, adds in ((" ", 1.0), ("x", -1.0), ("x", 0.0), ("x", float("nan"))):
        with refused("reason|number|at least 0|adds something"):
            C.Unjudged(reason, adds)
    with refused("each reason"):
        index(1.0, 0.5, 9.0, unjudged=(C.Unjudged("x", 1.0),) * 2)


def test_a_share_judged_needs_the_load_flow_and_the_answer_has_it():
    with refused("named as left out"):
        result(left_out=(NO_LOAD_FLOW,))
    kw = dict(
        name="co2", subject=C.WHOLE_SITE, unit="t/yr", draws=None, proof="dispatch"
    )
    covered = [
        row(u, index(*r, covered=1), index(5, 5, 5, **kw))
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]
    with refused("without a load flow"):
        result(covered)
    done = dict(steps=steps(outage_load_flow=C.DONE), left_out=())
    result(covered, **done)
    plain = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("the answer says which share"):
        result(plain, **done)
    late = not_judged(duration=C.SHORT)
    sets = [R(r, indices=(*r.indices, late)) for r in covered]
    result(sets, short_interruption=C.Boundary(3.0, ASSUMED), **done)
    # The load flow may be of the answer alone.
    up = upgrade(plain, C.PROVEN, 2)
    result(up=R(up, confirmed=row(G, index(*HIT, covered=1, draws=FRESH))), **done)


@pytest.mark.parametrize(
    "effect,missed",
    [(C.WORSE, C.NOT_REACHED), (C.BETTER, C.NOT_DECIDED), (C.EITHER, C.NOT_DECIDED)],
)
def test_a_figure_held_back_decides_a_goal_only_where_it_cannot_change(effect, missed):
    held = dict(held_back=(C.LeftOut("cc", "Common causes are not counted.", effect),))
    assert C.target_state(LOLE3, index(*HIT, **held)) == C.NOT_DECIDED
    assert C.target_state(LOLE3, index(*MISS, **held)) == missed
    worse = C.LeftOut("spare", "Spare parts.", C.WORSE)
    both = index(*MISS, held_back=(worse, *held["held_back"]))
    assert C.target_state(LOLE3, both) == missed
    with refused("each thing a figure is held back by"):
        index(*HIT, held_back=(worse, worse))


def test_a_unit_without_outage_data_is_not_one_that_never_fails():
    offer = (candidate("g", unavailability=None, repair_h=None), OFFER[1])
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("g has no outage data"):
        result(sets, candidates=offer)
    figure = index(*HIT, held_back=(NO_DATA,))
    held = [row(u, figure) if u.counts.get("g") else r for u, r in zip(SETS, sets)]
    with refused("show undecided"):
        result(held, C.PROVEN, 2, candidates=offer)
    result(held, C.UNDECIDED, 2, candidates=offer)
    co2 = index(
        5, 5, 5, "co2", C.WHOLE_SITE, "t/yr", draws=None, proof="from the dispatch"
    )
    held[2] = row(G, figure, co2)
    result(held, C.UNDECIDED, 2, candidates=offer)
    held[2] = row(G, index(*HIT, held_back=(R(NO_DATA, id="b"),)))
    with refused("g has no outage data"):
        result(held, C.UNDECIDED, 2, candidates=offer)
    held[2] = row(G, not_judged())
    result(held, C.UNDECIDED, 0, candidates=offer)


def test_a_unit_of_the_baseline_without_outage_data_holds_every_set_back():
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("g has no outage data"):
        result(sets, baseline=baseline(C.FIRST_DIMENSIONED, "x", sets[0], none=("g",)))
    held = [row(r.units, R(r.indices[0], held_back=(NO_DATA,))) for r in sets]
    base = baseline(C.FIRST_DIMENSIONED, "x", held[0], none=("g",))
    result(held, C.UNDECIDED, 2, baseline=base)
    other = baseline(
        C.AS_IS, "x", row(NOTHING, index(*MISS), baseline=C.AS_IS), none=("g",)
    )
    with refused("g has no outage data"):
        result(sets, other_baselines=(other,))
    for twice in (dict(none=("g", "g")), dict(batteries=("g", "g"))):
        with refused("each unit|each battery"):
            baseline(C.BARE_SITE, "x", None, reason="x", **twice)


CONTROL = C.Control("b", "transformer 1", 0.2, 0.01, C.Source("user", "relay R1"))
HELD_B = C.BatteryUse("b", C.BATTERY_HELD, "no_control_stated", "None is stated.")
BY_CONTROL = C.BatteryUse("b", C.BATTERY_CONTROLLED)
OFF_GRID = C.BatteryUse("b", C.BATTERY_OFF_GRID)
UNKNOWN = C.BatteryUse("b", C.BATTERY_UNKNOWN, "connection_unknown", "Not known.")
UPS = C.BatteryUse("b", C.BATTERY_NOT_COUNTED, "ups", "A UPS serves no hours.")
HELP = C.Beside(C.BATTERY_HELP, "With the battery's help.", 1.0, 0.5, 2.0)
ALONE = C.Beside(C.WITHOUT_CONTROL, "Without the control.", 9.0, 8.0, 10.0)
STORAGE = (OFFER[0], candidate("b", kind="storage", max_units=1))


def with_battery(*uses, matters=False, beside=(), ranges=None, **kw):
    """The six sets, of which each with "b" treats it as ``uses`` say."""
    ranges = ranges or (MISS, MISS, HIT, HIT, HIT, HIT)
    site = kw.get("site", SITE)
    more = dict(controls=(CONTROL,)) if BY_CONTROL in uses else {}
    sets = [
        row(
            u,
            index(*r, battery_matters=matters, beside=beside),
            batteries=uses,
            site=site,
            **more,
        )
        if "b" in u.counts
        else row(u, index(*r), site=site)
        for u, r in zip(SETS, ranges)
    ]
    return result(sets, **{"candidates": STORAGE, **kw})


def test_a_design_says_how_each_of_its_batteries_is_treated():
    with_battery(HELD_B)
    with_battery(BY_CONTROL)
    with_battery(UNKNOWN)
    with refused("how each of its batteries"):
        result(candidates=STORAGE)
    with refused("how each of its batteries"):
        with_battery(HELD_B, candidates=OFFER)
    with refused("how each of its batteries"):
        with_battery(HELD_B, R(HELD_B, battery="g"))
    with refused("each battery"):
        with_battery(HELD_B, HELD_B)
    # Those the baseline has are in every set.
    old = R(HELD_B, battery="old")
    sets = [
        row(r.units, R(r.indices[0], battery_matters=False), batteries=(old,))
        for r in rows(MISS, MISS, HIT, HIT, HIT, HIT)
    ]
    base = baseline(C.FIRST_DIMENSIONED, "x", sets[0], batteries=("old",))
    result(sets, baseline=base)
    with refused("how each of its batteries"):
        result(baseline=R(base, result=result().baseline.result))


def test_one_battery_can_be_held_and_another_count():
    old = R(HELD_B, battery="old")
    first = row(NOTHING, index(*MISS, battery_matters=False), batteries=(old,))
    sets = [
        row(
            u,
            index(*MISS, battery_matters=False),
            batteries=(old, BY_CONTROL),
            controls=(CONTROL,),
        )
        if "b" in u.counts
        else row(u, *first.indices, batteries=(old,))
        for u in SETS
    ]
    base = baseline(C.FIRST_DIMENSIONED, "x", first, batteries=("old",))
    result(sets, C.UNREACHABLE, 0, candidates=STORAGE, baseline=base)


def test_a_battery_is_off_the_grid_exactly_without_a_connection():
    for grid in C.GRIDS:
        site = dict(site=R(SITE, grid=grid))
        good, bad = [HELD_B, BY_CONTROL, UNKNOWN], [OFF_GRID]
        if grid == C.GRID_ABSENT:
            good, bad = bad, good
        for use in good:
            with_battery(use, **site)
        for use in bad:
            with refused("off the grid exactly"):
                with_battery(use, **site)


def test_a_ups_is_the_battery_that_is_not_counted():
    offer = (OFFER[0], candidate("b", kind="ups", max_units=1))
    for grid in C.GRIDS:
        with_battery(UPS, candidates=offer, site=R(SITE, grid=grid))
    with refused("UPS serves no hours"):
        with_battery(HELD_B, candidates=offer)
    with refused("UPS serves no hours"):
        with_battery(UPS)


def test_a_battery_that_does_not_count_for_sure_has_its_reason():
    for use in (HELD_B, UNKNOWN, UPS):
        with refused("why a battery is"):
            R(use, code=None)
        with refused("why a battery is"):
            R(use, reason=" ")
        with refused("why a battery is"):
            R(use, code="x")
    with refused("why a battery is"):
        R(HELD_B, code="ups")
    with refused("how a design treats a battery"):
        R(BY_CONTROL, use="x")
    for use in (BY_CONTROL, OFF_GRID):
        with refused("needs no reason"):
            R(use, code="ups")
        with refused("needs no reason"):
            R(use, reason="x")


def test_a_control_that_is_counted_is_a_requirement_of_the_design():
    counted = index(*HIT, battery_matters=False)
    kw = dict(batteries=(BY_CONTROL,))
    assert row(B, counted, controls=(CONTROL,), **kw).controls == (CONTROL,)
    with refused("names a control for exactly"):
        row(B, counted, **kw)
    with refused("names a control for exactly"):
        row(B, counted, batteries=(HELD_B,), controls=(CONTROL,))
    with refused("each control"):
        row(B, counted, controls=(CONTROL, CONTROL), **kw)
    grid = R(CONTROL, protects="grid connection")
    row(B, counted, controls=(CONTROL, grid), **kw)


def test_a_figure_says_whether_a_battery_matters():
    said, open_ = index(*HIT, battery_matters=False), index(*HIT)
    row(B, said, batteries=(HELD_B,))
    with refused("whether a battery matters"):
        row(B, open_, batteries=(HELD_B,))
    with refused("whether a battery matters"):
        row(B, said)
    # A figure that was not judged and the CO2 of the site say nothing.
    co2 = index(5, 5, 5, "co2", C.WHOLE_SITE, "t/yr", draws=None, proof="dispatch")
    late = not_judged(duration=C.SHORT)
    row(B, said, co2, late, batteries=(HELD_B,))
    with refused("figure of the outages"):
        R(co2, battery_matters=False)
    with refused("no value"):
        R(late, battery_matters=False)
    for use, more in (
        (HELD_B, {}),
        (UNKNOWN, {}),
        (BY_CONTROL, {"controls": (CONTROL,)}),
    ):
        row(B, R(said, battery_matters=True), batteries=(use,), **more)
    for use in (OFF_GRID, UPS):
        with refused("does not matter"):
            row(B, R(said, battery_matters=True), batteries=(use,))


def test_beside_stands_the_other_treatment_and_only_where_it_matters():
    for use, right, wrong in (
        (HELD_B, HELP, ALONE),
        (UNKNOWN, R(HELP, value=8.5, low=8.0, high=9.0), ALONE),
        (BY_CONTROL, ALONE, HELP),
    ):
        kw = dict(batteries=(use,), controls=(CONTROL,) if use is BY_CONTROL else ())
        row(B, index(*MISS, battery_matters=True, beside=(right,)), **kw)
        with refused("the other treatment"):
            row(B, index(*MISS, battery_matters=True, beside=(wrong,)), **kw)
        with refused("the other treatment"):
            row(B, index(*MISS, battery_matters=False, beside=(right,)), **kw)
    with refused("the other treatment"):
        row(G, index(*MISS, beside=(HELP,)))


def test_only_an_unknown_connection_gives_an_exact_figure_a_range():
    spans = index(1.0, 0.5, 2.0, draws=None, proof="formula", battery_matters=True)
    held = R(HELD_B, battery="old")
    row(B, spans, batteries=(UNKNOWN,))
    row(B, spans, batteries=(UNKNOWN, held))
    row(B, R(spans, low=1.0, high=1.0), batteries=(HELD_B,))
    row(B, R(spans, unjudged=REST), batteries=(HELD_B,))
    row(B, R(spans, sized=(BREAKER,)), batteries=(HELD_B,))
    row(B, index(*HIT, battery_matters=True), batteries=(HELD_B,))
    by_control = dict(batteries=(BY_CONTROL,), controls=(CONTROL,))
    for kw in (dict(batteries=(HELD_B,)), by_control):
        with refused("only an unknown connection"):
            row(B, spans, **kw)
    # A size of 0 is a size, and adds nothing.
    with refused("only an unknown connection"):
        row(B, R(spans, sized=(R(BREAKER, adds=0.0),)), batteries=(HELD_B,))


def test_where_the_connection_is_unknown_the_range_spans_both_figures():
    def on(value, *uses, matters=True, **kw):
        beside = (R(HELP, value=value, low=0.0, high=20.0, **kw),)
        figure = index(9.0, 8.0, 10.0, battery_matters=matters, beside=beside)
        return row(B, figure, batteries=uses)

    held = R(HELD_B, battery="old")
    for value in (8.0, 10.0):
        on(value, UNKNOWN)
    for value in (7.9, 10.1):
        with refused("range spans"):
            on(value, UNKNOWN)
        # Another battery is held for sure: its help is beside and not in the range.
        on(value, UNKNOWN, held)
        on(value, HELD_B)
    late = C.Beside(C.BATTERY_HELP, "With its help.", reason="stopped")
    shifted = C.Beside("redispatch", "With shifted output.", 1.0, 0.5, 2.0)
    figure = index(9.0, 8.0, 10.0, battery_matters=True, beside=(late, shifted))
    row(B, figure, batteries=(UNKNOWN,))


def test_the_baseline_and_the_answer_show_the_other_figure_where_it_matters():
    ranges = (MISS, HIT, MISS, MISS, MISS, MISS)
    kw = dict(matters=True, ranges=ranges, chosen=1)
    with_battery(HELD_B, beside=(HELP,), **kw)
    late = C.Beside(C.BATTERY_HELP, "With its help.", reason="stopped")
    with_battery(HELD_B, beside=(late,), **kw)
    with_battery(BY_CONTROL, beside=(ALONE,), **kw)
    for use in (HELD_B, BY_CONTROL):
        with refused("show the other figure beside"):
            with_battery(use, **kw)
    # Another set may leave it out.
    with_battery(HELD_B, matters=True)
    old = R(HELD_B, battery="old")

    def of_old(*beside):
        figure = index(*MISS, battery_matters=True, beside=beside)
        sets = [row(u, figure, batteries=(old,)) for u in SETS]
        sets[5] = row(GGB, R(figure, value=8.5, beside=(HELP,)), batteries=(old,))
        base = baseline(C.FIRST_DIMENSIONED, "x", sets[0], batteries=("old",))
        return result(sets, C.UNREACHABLE, 5, baseline=base)

    of_old(HELP)
    with refused("show the other figure beside"):
        of_old()


def test_the_help_of_a_battery_never_reaches_a_goal():
    helped = index(*MISS, battery_matters=True, beside=(HELP,))
    assert C.target_state(LOLE3, helped) == C.NOT_REACHED
    kw = dict(matters=True, beside=(HELP,), ranges=[MISS] * 6, chosen=0)
    with_battery(HELD_B, outcome=C.UNREACHABLE, **kw)
    with refused("show unreachable"):
        with_battery(HELD_B, outcome=C.PROVEN, **kw)


def test_a_figure_beside_never_decides():
    """BATTERY-RELIEF-1: the figure with the battery's help, where no automatic control is stated."""
    helped = C.Beside("battery", "With the battery's help.", 1.0, 0.5, 2.0)
    figure = index(*MISS, beside=(helped,))
    assert C.target_state(LOLE3, figure) == C.NOT_REACHED
    assert C.curve_of([row(NOTHING, index(8, 7, 9)), row(G, figure)], LOLE3) == (0,)
    with refused("each figure beside"):
        index(*MISS, beside=(helped, helped))
    with refused("no value"):
        not_judged(beside=(helped,))
    with refused("range"):
        R(helped, high=0.7)
    with refused("text"):
        R(helped, text=" ")
    open_ = C.Beside("redispatch", "With shifted output.", reason="not calculated")
    index(*MISS, beside=(helped, open_))
    with refused("why a figure beside"):
        R(open_, reason=" ")
    with refused("number"):
        R(open_, reason=None)
    for name in ("value", "low", "high"):
        with refused("has no value"):
            R(open_, **{name: 1.0})


def test_one_figure_per_scope_and_period():
    with refused("a figure for each scope"):
        row(G, index(*HIT), index(*MISS))
    row(G, index(*HIT), index(*HIT, duration=C.LONG), index(*HIT, period="b"))


def test_long_and_short_interruptions_are_together_all():
    for name, unit in (("lole", "h/yr"), ("eens", "MWh/yr"), ("outage_hours", "h/yr")):
        kw = dict(name=name, unit=unit)
        long_ = index(0.3, 0.1, 1, duration=C.LONG, **kw)
        short = index(0.1, 0.05, 1, duration=C.SHORT, **kw)
        row(G, index(0.4, 0.05, 1, **kw), long_, short)
        with refused("together all of them"):
            row(G, index(1, 0.5, 2, **kw), long_, short)
        # Without one of the two, the rest is not known.
        row(G, index(1, 0.5, 2, **kw), long_)
        row(G, index(1, 0.5, 2, **kw), short)
        row(G, index(1, 0.5, 2, **kw), long_, not_judged(duration=C.SHORT, **kw))


def test_long_and_short_interruptions_are_no_more_than_all():
    whole, long_ = index(3, 2, 4), index(2, 1, 4, duration=C.LONG)
    short = index(1, 0.5, 4, duration=C.SHORT)
    row(G, whole, long_, short)
    with refused("no more than all"):
        row(G, index(1, 0.5, 2), index(50, 40, 60, duration=C.LONG))
    with refused("no more than all"):
        row(G, whole, long_, R(short, value=1.1))
    # A share left after the long ones and one left after the short ones do not add up.
    share = [
        index(v, v - 0.01, 0.999, duration=d, **SHARE_OF_CONTRACT)
        for v, d in ((0.97, C.ANY_LENGTH), (0.98, C.LONG), (0.99, C.SHORT))
    ]
    row(G, *share)
    # Rounding: 0.1 and 0.2 are just above 0.3.
    tenth, fifth = (index(v, 0.05, 1, duration=C.LONG) for v in (0.1, 0.2))
    row(G, index(0.3, 0.05, 1), tenth, R(fifth, duration=C.SHORT))
    # In another period, or without the whole, nothing is compared.
    row(G, whole, index(50, 40, 60, duration=C.LONG, period="b"))
    row(G, long_, short)


def test_energy_is_missing_exactly_when_hours_are_short():
    kw = dict(name="eens", unit="MWh/yr")
    none, some = (0.0, 0.0, 1.0), (1.0, 0.5, 2.0)
    row(G, index(*none), index(*none, **kw))
    row(G, index(*some), index(*some, **kw))
    for hours, energy in ((some, none), (none, some)):
        with refused("energy is missing exactly"):
            row(G, index(*hours), index(*energy, **kw))
    row(G, index(*some), index(*none, subject=C.HEAT, **kw))
    # The outage hours are not compared: they can be too short for the energy to show.
    row(G, index(*some, name="outage_hours"), index(*none, **kw))


def test_the_critical_load_is_no_shorter_than_all_load():
    for kw in ({}, dict(name="eens", unit="MWh/yr")):
        for d in (C.ANY_LENGTH, C.LONG, C.SHORT):
            some = index(1.0, 0.5, 2.0, duration=d, **kw)
            whole = R(some, subject=C.ALL_LOAD)
            row(G, some, whole)
            row(G, some, R(whole, value=1.5))
            row(G, R(some, value=0.1 + 0.2, low=0.1), R(whole, value=0.3, low=0.1))
            # Heat is no part of the electrical load, and another period is compared with its own.
            row(G, R(some, subject=C.HEAT), R(whole, value=0.9))
            row(G, some, R(whole, value=0.9, period="b"))
            if d == C.SHORT:
                row(G, some, R(whole, value=0.9))
                continue
            with refused("critical load is short only while"):
                row(G, some, R(whole, value=0.9))


def test_an_exact_figure_is_compared_with_the_range_of_all_load():
    whole = index(1.0, 0.5, 2.0, subject=C.ALL_LOAD)
    exact = dict(draws=None, proof="closed form")
    row(G, index(2.0, 2.0, 2.0, **exact), whole)
    row(G, index(3.0, 1.9, 4.0), index(2.0, 2.0, 2.0, subject=C.ALL_LOAD, **exact))
    near = 0.1 + 0.2
    of_all = index(0.3, 0.3, 0.3, subject=C.ALL_LOAD, **exact)
    row(G, index(near, near, near, **exact), of_all)
    for some, other in (
        (index(2.1, 2.1, 2.1, **exact), whole),
        (index(3.0, 2.1, 4.0), index(2.0, 2.0, 2.0, subject=C.ALL_LOAD, **exact)),
    ):
        with refused("critical load is short only while"):
            row(G, some, other)


def test_one_outage_of_all_load_can_hold_two_of_the_critical_load(monkeypatch):
    # No engine can judge the number yet (issue 04); the rule is there for when one can.
    monkeypatch.setattr(C, "NOT_YET_JUDGED", ())
    kw = dict(name="outage_frequency", unit="1/yr")
    two = index(2.0, 1.0, 3.0, **kw)
    one = index(1.0, 0.5, 2.0, subject=C.ALL_LOAD, **kw)
    none = index(0.0, 0.0, 1.0, subject=C.ALL_LOAD, **kw)
    row(G, two, one)
    row(G, index(0.0, 0.0, 1.0, **kw), none)
    row(G, R(two, duration=C.LONG), R(none, duration=C.LONG))
    with refused("critical load is short only while"):
        row(G, two, none)


def test_the_number_of_sets_on_offer_is_a_whole_number_a_reader_can_hold():
    up = R(result().upgrade, limit=C.SearchLimit(5, "x"))
    R(up, of=2**53 - 1)
    for of in (2**53, 10**20, 1e20):
        with refused("the sets on offer"):
            R(up, of=of)


def test_causes_add_up_and_name_only_what_is_counted():
    def cause(value, *types, sampled=True):
        return C.Cause(types, value, 0.0, 9.0, sampled)

    grid, both = cause(2.0, "grid", sampled=False), cause(1.0, "unit", "grid")
    assert index(3, 2, 4, causes=(grid, both)).causes[0].sampled is False
    with refused("add up"):
        index(4, 2, 5, causes=(grid, both))
    with refused("does not count"):
        index(2, 1, 4, causes=(cause(2.0, "switch"),))
    with refused("each cause"):
        index(2, 1, 4, causes=(both, cause(1.0, "grid", "unit")))
    with refused("no causes"):
        index(
            0.9,
            0.8,
            1,
            "share_delivered",
            C.EXPORT,
            "share",
            share_of=C.OF_CONTRACT,
            causes=(cause(0.9, "unit"),),
        )
    rest = cause(1.0, C.NOT_SPLIT)
    assert index(3, 2, 4, causes=(grid, rest)).causes[1] is rest
    with refused("add up"):
        index(4, 2, 5, causes=(grid, rest))
    with refused("line of its own"):
        cause(1.0, C.NOT_SPLIT, "grid")
    for types in ((), ("unit", "unit")):
        with refused("outage type"):
            cause(1.0, *types)


@pytest.mark.parametrize(
    "name,subject,unit",
    [
        ("lole", C.EXPORT, "h/yr"),
        ("eens", C.PRODUCT, "MWh/yr"),
        ("hours_below_contract", C.CRITICAL_LOAD, "h/yr"),
        ("co2", C.ALL_LOAD, "t/yr"),
        ("lole", C.CRITICAL_LOAD, "min/yr"),
        ("saidi", C.ALL_LOAD, "h/yr"),
    ],
)
def test_an_index_without_a_meaning_for_its_subject_is_refused(name, subject, unit):
    words = "no meaning|is given in|nobody knows"
    with refused(words):
        C.Target(name, subject, "<=", 1.0, unit, ASSUMED)
    with refused(words):
        index(1, 0, 2, name=name, subject=subject, unit=unit)


def test_every_index_has_its_direction():
    with refused("limit with <="):
        R(LOLE3, rule=">=")
    with refused("limit with >="):
        R(_delivered(C.EXPORT, 0.9, C.OF_CONTRACT), rule="<=")
    with refused("at most 1"):
        index(*HIT, covered=1.1)


REFERENCE = C.Amount(180000.0, "MWh")


def of_reference(value, low, high, reference=REFERENCE, **kw):
    kw = {**SHARE_OF_CONTRACT, "share_of": C.OF_NO_FAILURES, **kw}
    return index(value, low, high, reference=reference, **kw)


def test_a_share_of_a_contract_is_at_most_1_and_one_of_a_reference_need_not_be():
    with refused("at most 1"):
        _delivered(C.EXPORT, 1.1, C.OF_CONTRACT)
    with refused("at most 1"):
        index(1.0, 0.9, 1.1, **SHARE_OF_CONTRACT)
    target = _delivered(C.EXPORT, 1.05, C.OF_NO_FAILURES)
    assert C.target_state(target, of_reference(1.1, 1.06, 1.2)) == C.REACHED


DEMAND = C.Amount(100_000.0, "MWh/yr")


def of_demand(value, low, high, reference=DEMAND, **kw):
    kw = {"name": "eens_share", "unit": "share", "share_of": C.OF_DEMAND, **kw}
    return index(value, low, high, reference=reference, **kw)


def missing_share(limit, subject=C.CRITICAL_LOAD, of=C.OF_DEMAND):
    return C.Target("eens_share", subject, "<=", limit, "share", ASSUMED, share_of=of)


def test_missing_energy_can_be_a_share_of_the_demand():
    target = missing_share(1e-4)
    assert C.target_state(target, of_demand(5e-5, 1e-5, 9e-5)) == C.REACHED
    assert C.target_state(target, of_demand(5e-4, 2e-4, 9e-4)) == C.NOT_REACHED
    assert C.target_state(target, of_demand(5e-5, 1e-5, 2e-4)) == C.NOT_DECIDED
    # Nothing supplied at all is the worst there is.
    of_demand(1.0, 0.9, 1.0)
    # Missing energy adds up over its causes, as in MWh.
    of_demand(5e-5, 1e-5, 9e-5, causes=(C.Cause(("unit",), 5e-5, 1e-5, 9e-5, True),))


def test_a_share_of_the_demand_is_checked():
    with refused("at most 1"):
        missing_share(1.1)
    with refused("at most 1"):
        of_demand(1.0, 0.9, 1.1)
    with refused("share of"):
        missing_share(0.1, of=C.OF_CONTRACT)
    with refused("share of"):
        _delivered(C.EXPORT, 0.9, C.OF_DEMAND)
    with refused("no meaning"):
        missing_share(0.1, C.HEAT)
    with refused("names its reference"):
        of_demand(0.1, 0.0, 0.2, None)
    with refused("MWh/yr"):
        of_demand(0.1, 0.0, 0.2, C.Amount(1.0, "GWh/yr"))


def test_the_share_and_the_energy_are_the_same_figure():
    share = of_demand(5e-5, 1e-5, 9e-5)
    row(G, share, index(5.0, 1.0, 9.0, "eens", unit="MWh/yr"))
    with refused("the same figure"):
        row(G, share, index(6.0, 1.0, 9.0, "eens", unit="MWh/yr"))


def test_the_critical_loads_share_can_be_the_larger_one_but_not_its_energy():
    """10 of 20,000 MWh are a larger share than 12 of 100,000, and less energy."""
    small = C.Amount(20_000.0, "MWh/yr")
    whole = of_demand(1.2e-4, 1e-4, 1.4e-4, subject=C.ALL_LOAD)
    row(G, of_demand(5e-4, 4e-4, 6e-4, small), whole)
    with refused("critical load is short only while"):
        row(G, of_demand(7e-4, 6e-4, 8e-4, small), whole)
    with refused("part of all demand"):
        row(G, of_demand(1e-5, 0.0, 2e-5, C.Amount(2e5, "MWh/yr")), whole)
    exact = dict(draws=None, proof="nothing can fail")
    row(
        G,
        of_demand(4e-4, 4e-4, 4e-4, small, **exact),
        of_demand(1.2e-4, 1.2e-4, 1.2e-4, subject=C.ALL_LOAD, **exact),
    )
    with refused("critical load is short only while"):
        row(
            G,
            of_demand(0.01, 0.01, 0.01, small, **exact),
            of_demand(1e-4, 1e-4, 1e-4, subject=C.ALL_LOAD, **exact),
        )


def test_a_share_names_its_reference_the_same_in_every_row_of_a_period():
    with refused("names its reference"):
        of_reference(0.9, 0.8, 1.0, None)
    with refused("names its reference"):
        index(0.9, 0.8, 1.0, reference=REFERENCE, **SHARE_OF_CONTRACT)
    for value, unit in ((0.0, "MWh"), (-1.0, "MWh"), (1.0, " ")):
        with refused("amount"):
            C.Amount(value, unit)
    periods = (C.Period("a", 1), C.Period("b", 1))
    kw = dict(
        goal=C.Goal(C.CAPEX, (_delivered(C.EXPORT, 0.97, C.OF_NO_FAILURES),)),
        site=R(SITE, periods=periods),
    )
    done = dict(
        compliance=compliance(
            design(NOTHING), checks=(check(period="a"), check(period="b"))
        )
    )
    later = of_reference(0.9, 0.8, 0.95, R(REFERENCE, value=170000.0), period="b")
    good = [row(u, of_reference(0.9, 0.8, 0.95, period="a"), later, **kw) for u in SETS]
    result(good, C.UNREACHABLE, 0, **kw, **done)
    for other in (R(REFERENCE, value=1.0), R(REFERENCE, unit="GWh")):
        wrong = row(GGB, of_reference(0.9, 0.8, 0.95, other, period="a"), later, **kw)
        with refused("the same reference"):
            result([*good[:5], wrong], C.UNREACHABLE, 0, **kw, **done)


def test_a_share_says_what_it_is_a_share_of():
    base = ("share_delivered", C.EXPORT, ">=", 0.97, "share", ASSUMED)
    with refused("share of"):
        C.Target(*base)
    with refused("share of"):
        C.Target(*base, share_of="last year")
    with refused("share of"):
        R(LOLE3, share_of=C.OF_CONTRACT)
    target = C.Target(*base, share_of=C.OF_NO_FAILURES)
    assert not index(0.9, 0.8, 1, **SHARE_OF_CONTRACT).answers(target)


def test_a_product_target_names_its_product_and_when_it_can_be_made_up():
    lost = ("not_delivered", C.PRODUCT, "<=", 90.0, "t/yr", ASSUMED)
    target = C.Target(*lost, product="h2")
    assert target.make_up.days == 30 and target.make_up.source.kind == C.ASSUMED
    week = C.MakeUp(7.0, C.Source("user", "contract"))
    assert R(target, make_up=week).make_up == week
    C.Goal(C.CAPEX, (target,), (H2,))
    with refused("made up later"):
        R(LOLE3, make_up=week)
    with refused("make-up period"):
        C.MakeUp(-1.0)
    with refused("names a product"):
        C.Target(*lost)
    with refused("names a product"):
        R(LOLE3, product="h2")
    with refused("not a product"):
        C.Goal(C.CAPEX, (R(target, product="nh3"),), (H2,))
    with refused("contract's unit"):
        C.Goal(C.CAPEX, (R(target, unit="kg/yr"),), (H2,))
    with refused("each product"):
        C.Goal(C.CAPEX, (), (H2, H2))
    figure = index(1, 0, 2, "not_delivered", C.PRODUCT, "kg/yr", product="h2")
    assert not figure.answers(target) and R(figure, unit="t/yr").answers(target)
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("not a product"):
        result((*sets[:5], row(GGB, index(*HIT), figure)))


def test_long_and_short_interruptions_need_their_boundary():
    sets = [
        row(u, index(*r), not_judged(duration=C.SHORT))
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]
    with refused("boundary"):
        result(sets)
    r = result(sets, short_interruption=C.Boundary(3.0, ASSUMED))
    assert through_json(r) == r
    long = C.Goal(C.CAPEX, (R(LOLE3, duration=C.LONG),))
    with refused("boundary"):
        result(
            [row(u, index(*MISS, duration=C.LONG), goal=long) for u in SETS],
            C.UNREACHABLE,
            0,
            goal=long,
        )


def test_a_range_holds_its_value():
    for value in (5.0, 0.5):
        with refused("range"):
            index(value, 1.0, 2.0)
        with refused("range"):
            C.Cause(("unit",), value, 1.0, 2.0, True)


def test_draws_say_how_the_range_was_made():
    for change in (
        dict(count=0),
        dict(looks=0),
        dict(seed=-1),
        dict(confidence=1),
        dict(confidence=0),
        dict(count=1.5),
    ):
        with refused("draws|looks|seed|confidence"):
            R(DRAWS, **change)


# ── candidates and costs ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "name",
    [
        "unit_size",
        "capex_eur",
        "annual_cost_eur",
        "unavailability",
        "repair_h",
        "common_cause_share",
    ],
)
def test_every_figure_of_a_candidate_has_its_source(name):
    full = candidate(
        common_cause_group="gas supply", common_cause_share=0.1, sources=ALL
    )
    with refused(f"no source for {name}"):
        R(full, sources={k: v for k, v in ALL.items() if k != name})


ALL = dict.fromkeys(
    (
        "unit_size",
        "capex_eur",
        "annual_cost_eur",
        "unavailability",
        "repair_h",
        "common_cause_share",
    ),
    ASSUMED,
)


def test_a_failure_rate_says_what_it_is():
    a_year = dict(unavailability=None, failures_per_year=2.0)
    sources = {
        **dict.fromkeys(("unit_size", "capex_eur", "annual_cost_eur"), ASSUMED),
        "repair_h": ASSUMED,
        "failures_per_year": ASSUMED,
    }
    assert candidate(**a_year, sources=sources).failures_per_year == 2.0
    candidate(unavailability=None, repair_h=None)
    with refused("one failure rate"):
        candidate(failures_per_year=2.0)
    with refused("repair time"):
        candidate(repair_h=None)
    with refused("repair time"):
        candidate(unavailability=None)
    with refused("at most 1"):
        candidate(unavailability=1.5)
    for kw in (dict(common_cause_group="gas"), dict(common_cause_share=0.1)):
        with refused("common-cause group"):
            candidate(**kw)
    with refused("names no figure"):
        candidate(sources={**candidate().sources, "colour": ASSUMED})


def test_a_source_is_known_and_has_words():
    for kind, text in (("guess", "x"), ("assumed", " ")):
        with refused("source"):
            C.Source(kind, text)


@pytest.mark.parametrize("bad", [-1, 1.5, True, "2", None, 2**53])
def test_unit_counts_are_whole_numbers(bad):
    with refused("whole number"):
        C.UnitSet({"g": bad})
    with refused("whole number"):
        candidate(max_units=bad)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, True, "3", 10**400])
def test_figures_are_finite_numbers(bad):
    for build in (
        lambda: index(bad, 0.0, 1.0),
        lambda: candidate(unit_size=bad),
        lambda: C.Cause(("unit",), bad, 0.0, 1.0, True),
        lambda: row(G, capex=bad),
    ):
        with refused("number|at least 0"):
            build()


def test_a_yearly_cost_is_the_sum_of_its_parts_and_says_whose_it_is():
    r = row(G, index(*HIT))
    sold = R(r, annual_cost_eur=-5.0, annual_parts={C.CAPITAL: 3.0, C.SALES: -8.0})
    assert sold.annual_cost_eur == -5.0
    # A battery that saves energy cost, as the difference to the baseline.
    saved = {C.CAPITAL: 1.0, C.OPERATION: -2.0}
    R(r, annual_cost_eur=-1.0, annual_parts=saved, annual_of=C.OF_DIFFERENCE)
    for change, words in (
        (dict(annual_parts={}), "says what it contains"),
        (dict(annual_parts={"tips": -5.0}), "a part of"),
        (dict(annual_parts={C.CAPITAL: -5.0}), "is not negative"),
        (dict(annual_parts={C.FIXED_OM: -5.0}), "is not negative"),
        (dict(annual_parts={C.SALES: float("nan")}), "finite"),
        (dict(annual_parts={C.SALES: -4.0}), "add up"),
        (dict(annual_of="nobody"), "whose yearly cost"),
        (dict(annual_cost_eur=float("nan")), "number"),
        (
            dict(lifetime_cost_eur=float("nan"), outage_cost=C.OUTAGES_LEFT_OUT),
            "number",
        ),
    ):
        with refused(words):
            R(sold, **change)
    with refused("at least 0"):
        candidate(annual_cost_eur=-1.0)
    sets = rows(MISS, MISS, HIT, HIT, HIT, HIT)
    for change in (
        dict(annual_parts={C.CAPITAL: 0.0}),
        dict(annual_of=C.OF_DIFFERENCE),
    ):
        with refused("the same parts"):
            result((*sets[:5], R(sets[5], **change)))
    result([R(x, annual_of=C.OF_DIFFERENCE) for x in sets])
    wrong = dict(annual_cost_eur=3.0, annual_parts={**PARTS, C.SALES: -1.0})
    result([R(x, **wrong) for x in sets])
    with refused("differ from itself"):
        result([R(x, annual_of=C.OF_DIFFERENCE, **wrong) for x in sets])


# ── a unit without a price ───────────────────────────────────────────────────

FREE = (candidate("g", capex_eur=None, annual_cost_eur=None), OFFER[1])


def test_a_unit_has_both_its_prices_or_neither():
    for kw in (dict(capex_eur=None), dict(annual_cost_eur=None)):
        with refused("both its prices or neither"):
            candidate(**kw)
    C.Dimensioned("transformer", 1.0, "1", None, ASSUMED)


def unpriced(*ranges):
    """The sets of ``FREE``, those without a missing price first."""
    sets = (NOTHING, B, G, GB, GG, GGB)
    return tuple(
        row(
            u,
            index(*r),
            capex=4.0 * u.counts.get("b", 0),
            unpriced=("g",) if "g" in u.counts else (),
        )
        for u, r in zip(sets, ranges)
    )


def test_a_sum_with_a_missing_price_says_so():
    good = unpriced(MISS, MISS, HIT, HIT, HIT, HIT)
    r = result(good, candidates=FREE)
    assert through_json(r) == r and r.upgrade.row.unpriced == ("g",)
    for wrong in ((), ("b", "g")):
        with refused("names the units without a price"):
            result((*good[:5], R(good[5], unpriced=wrong)), candidates=FREE)


def test_a_missing_price_is_not_0_in_the_order_of_the_sets():
    good = unpriced(MISS, MISS, HIT, HIT, HIT, HIT)
    with refused("cheapest first"):
        result((good[0], good[2], good[1], *good[3:]), candidates=FREE)
    # The curve compares a set only with those that lack the same prices.
    better = unpriced(MISS, (8, 7, 9), (5, 4, 6), HIT, (4, 3.5, 5), HIT)
    assert C.curve_of(better, LOLE3) == (0, 1, 2, 3, 4, 5)


@pytest.mark.parametrize(
    "ranges,chosen,outcome",
    [
        # Two of the unit cost no less than one, whatever it costs.
        ((MISS, MISS, HIT, HIT, HIT, HIT), 2, C.PROVEN),
        # The battery reaches the goal, but the unit without a price may cost less.
        ((MISS, HIT, HIT, HIT, HIT, HIT), 1, C.UNDECIDED),
        ((MISS, HIT, UNSURE, HIT, MISS, HIT), 1, C.UNDECIDED),
        # All that may cost less than the battery misses; the unit beside a battery costs no less.
        ((MISS, HIT, MISS, HIT, MISS, HIT), 1, C.PROVEN),
        # One unit and a battery, or two units: nobody knows which costs less.
        ((MISS, MISS, MISS, HIT, HIT, HIT), 3, C.UNDECIDED),
        ((MISS, MISS, MISS, HIT, MISS, HIT), 3, C.PROVEN),
        ((HIT, HIT, HIT, HIT, HIT, HIT), 0, C.NOT_NEEDED),
        ((MISS, MISS, MISS, MISS, MISS, MISS), 0, C.UNREACHABLE),
    ],
)
def test_proven_needs_every_set_that_may_cost_less(ranges, chosen, outcome):
    sets = unpriced(*ranges)
    r = result(sets, outcome, chosen, candidates=FREE)
    assert through_json(r) == r
    small = C.cut(r, 4)
    assert len(small.upgrade.simulated) == 4 and through_json(small) == small


def test_the_outcome_is_what_every_value_of_the_missing_prices_shows():
    """Against an own answer: proven only when every offered set that would cost less for some prices was simulated and
    misses. The missing prices are tried at nearly nothing and at very much."""
    draw, seen = random.Random(1), set()
    for _ in range(300):
        prices = {c: draw.choice((None, None, 0.1, 1.0, 1.0, 2.0)) for c in "abc"}
        offer = [
            candidate(
                c, capex_eur=p, annual_cost_eur=None if p is None else 1.0, max_units=1
            )
            for c, p in prices.items()
        ]
        offered = [
            C.UnitSet(dict(zip("abc", k))) for k in itertools.product((0, 1), repeat=3)
        ]
        offered.sort(key=lambda u: C.capex_key(u, prices))
        chances = draw.choice(((6, 1, 0), (6, 2, 0), (5, 2, 1)))
        found = draw.choices((MISS, HIT, UNSURE), chances, k=8)
        left_out = {k for k in range(8) if draw.random() < draw.choice((0, 0.1))}
        kept = [k for k in range(8) if k not in left_out]
        if HIT not in [found[k] for k in kept]:
            continue
        mine = next(k for k in kept if found[k] == HIT)

        def cost(u, missing):
            return round(
                sum(
                    k * (missing[c] if prices[c] is None else prices[c])
                    for c, k in u.counts.items()
                ),
                6,
            )

        def before(k):
            """Whether set ``k`` costs less than the chosen one for some prices, or as much and is first by the rule."""
            u, v = offered[k], offered[mine]
            tries = [
                dict(zip("abc", x)) for x in itertools.product((1e-3, 1e3), repeat=3)
            ]
            same = all(cost(u, x) == cost(v, x) for x in tries)
            return any(cost(u, x) < cost(v, x) for x in tries) or (same and k < mine)

        open_ = [
            k
            for k in range(8)
            if k != mine and (k in left_out or found[k] != MISS) and before(k)
        ]
        want = C.UNDECIDED if open_ else C.PROVEN if mine else C.NOT_NEEDED
        sets = [
            row(
                offered[k],
                index(*found[k]),
                capex=C._capex(offered[k], prices),
                unpriced=tuple(C._missing(offered[k], prices)),
            )
            for k in kept
        ]
        up = upgrade(
            sets, want, kept.index(mine), of=8, limit=C.SearchLimit(1, "10 s a set")
        )
        assert C.search_outcome(GOAL, tuple(offer), up) == want, (prices, found, kept)
        seen.add((want, any(p is None for p in prices.values())))
    assert len(seen) == 6


def test_a_lifetime_cost_may_be_missing_only_beside_a_missing_price():
    goal = C.Goal(C.LIFETIME_COST, (LOLE3,))

    def of(*ranges, first=5.0):
        sets = unpriced(*ranges)
        cost = {0: first, 1: 6.0}
        said = {k: C.OUTAGES_LEFT_OUT for k, c in cost.items() if c is not None}
        sets = [
            R(x, lifetime_cost_eur=cost.get(k), outage_cost=said.get(k))
            for k, x in enumerate(sets)
        ]
        # Nothing is known of the others, so fewer units come first.
        return [*sets[:2], *(sets[k] for k in (2, 3, 4, 5))]

    kw = dict(goal=goal, candidates=FREE)
    result(of(MISS, HIT, MISS, MISS, MISS, MISS), C.PROVEN, 1, **kw)
    result(of(MISS, MISS, HIT, MISS, MISS, MISS), C.PROVEN, 2, **kw)
    result(of(MISS, MISS, HIT, MISS, MISS, HIT), C.UNDECIDED, 2, **kw)
    result(of(MISS, HIT, MISS, MISS, MISS, HIT), C.UNDECIDED, 1, **kw)
    with refused("no lifetime cost"):
        result(of(*[MISS] * 6, first=None), C.UNREACHABLE, 0, **kw)


def test_the_second_transformer_without_a_price_is_still_proven():
    """The data centre: only sets with the transformer reach the goal, and those without it miss."""
    sets = unpriced(MISS, MISS, HIT, HIT, HIT, HIT)
    assert result(sets, C.PROVEN, 2, candidates=FREE).upgrade.row.unpriced == ("g",)


def test_a_set_that_may_cost_less_is_not_left_out_of_a_proof():
    sets = unpriced(MISS, MISS, MISS, HIT, MISS, HIT)
    limit = C.SearchLimit(5, "10 s a set")
    result(up=upgrade(sets[:5], C.PROVEN, 3, limit=limit), candidates=FREE)
    with refused("show undecided"):
        result(up=upgrade(sets[:4], C.PROVEN, 3, limit=limit), candidates=FREE)


def test_only_offered_units_and_one_candidate_per_id():
    with refused("not a candidate"):
        result(candidates=OFFER[:1])
    with refused("more of g"):
        result(candidates=(R(OFFER[0], max_units=1), OFFER[1]))
    with refused("each candidate"):
        result(candidates=(OFFER[0], OFFER[0]))


@pytest.mark.parametrize("field", ["inputs", "left_out", "limits"])
def test_nothing_is_named_twice(field):
    twice = {
        "inputs": C.InputValue("a", "A", 1.0, source=None),
        "left_out": UNCOVERED,
        "limits": ISLAND,
    }
    with refused("appears once"):
        result(**{field: (twice[field],) * 2})


def test_amounts_have_one_currency_and_money_year():
    for change in (dict(currency="USD"), dict(money_year=25)):
        with refused("currency|money year"):
            result(**change)


# ── baselines, site, checks ──────────────────────────────────────────────────


def test_a_baseline_without_figures_says_why_and_each_kind_appears_once():
    with refused("no figures"):
        baseline(C.BARE_SITE, "nothing built", None)
    bare = baseline(C.BARE_SITE, "nothing built", None, reason="no supply")
    as_is = baseline(C.AS_IS, "as it is", row(NOTHING, index(*MISS), baseline=C.AS_IS))
    assert through_json(result(other_baselines=(bare, as_is))).other_baselines == (
        bare,
        as_is,
    )
    with refused("kind of baseline"):
        result(other_baselines=(result().baseline,))
    with refused("own kind"):
        R(as_is, kind=C.BARE_SITE)
    with refused("adds no unit"):
        baseline(C.FIRST_DIMENSIONED, "x", row(G, index(*HIT)))


def test_a_site_names_only_known_parts_and_periods_once():
    with refused("absent part"):
        C.Absent("garden", "none")
    gone = C.Absent("transformer", "none in the model")
    with refused("each absent part"):
        R(SITE, absent=(gone, gone))
    with refused("periods"):
        R(SITE, periods=(C.Period("a", 1), C.Period("a", 2)))
    with refused("at least one period"):
        R(SITE, periods=())
    assert R(SITE, type=None).type is None


def check(status=C.PASS, **kw):
    kw.setdefault("assumed", ())
    return C.Check(
        "v", "Voltage", status, kw.pop("detail", "why"), "campus study", CALC, **kw
    )


def test_a_check_does_not_pass_beyond_its_limit():
    check(value=1.0, low_limit=0.97, high_limit=1.03)
    check(value=-5.0, high_limit=-5.0)
    check(value=0.97, low_limit=0.97)
    with refused("has its value"):
        check(low_limit=1.0)
    check(C.FAIL, value=2.0, high_limit=1.0)
    for value, words in ((0.96, "beyond"), (1.04, "beyond"), (None, "has its value")):
        with refused(words):
            check(value=value, low_limit=0.97, high_limit=1.03)
    with refused("has its value"):
        check(high_limit=1.0)
    for status in (C.OPEN, C.NOT_RUN, C.DOES_NOT_APPLY):
        with refused("reason"):
            check(status, detail="")
        # Its value may stand on either side: it was not decided on it.
        for value in (0.5, 2.0):
            check(status, value=value, high_limit=1.0)


def test_a_check_does_not_fail_inside_its_limits():
    for kw in (dict(low_limit=0.9), dict(high_limit=1.1)):
        with refused("does not fail inside"):
            check(C.FAIL, value=1.0, **kw)
    with refused("does not fail inside"):
        check(C.FAIL, value=1.0, low_limit=0.9, high_limit=1.1)
    # Without a value or a limit there is nothing to compare.
    check(C.FAIL, low_limit=0.9)
    check(C.FAIL, value=1.0)


def test_the_lowest_value_of_a_check_is_not_above_its_highest():
    check(value=1.0, low_limit=1.0, high_limit=1.0)
    for status in C.CHECK_STATUSES:
        with refused("not above its highest"):
            check(status, value=1.0, low_limit=1.1, high_limit=0.9)


def test_compliance_passes_only_with_a_passed_check_in_each_period():
    periods = (C.Period("2030", 5.0), C.Period("2035", 5.0))
    site = R(SITE, periods=periods)
    sets = [
        row(u, *(index(*r, period=p.name) for p in periods), site=site)
        for u, r in zip(SETS, (MISS, MISS, HIT, HIT, HIT, HIT))
    ]

    def of(*found):
        checks = tuple(check(s, period=p) for s, p in found)
        return result(sets, site=site, compliance=compliance(design(G), checks=checks))

    of((C.PASS, "2030"), (C.PASS, "2035"))
    for found in (
        [(C.PASS, "2030")],
        [(C.PASS, "2030"), (C.DOES_NOT_APPLY, "2035")],
    ):
        with refused("in each period"):
            of(*found)


def test_compliance_never_passes_over_a_failed_or_open_check():
    def of(status, *found):
        checks = tuple(R(check(s), id=str(k)) for k, s in enumerate(found))
        return compliance(design(G), status, checks=checks)

    of(C.PASS, C.PASS, C.DOES_NOT_APPLY)
    of(C.FAIL, C.PASS, C.FAIL)
    for status, found in (
        (C.PASS, (C.PASS, C.FAIL)),
        (C.OPEN, (C.FAIL,)),
        (C.FAIL, (C.PASS,)),
    ):
        with refused("failed check"):
            of(status, *found)
    for found in ((), (C.PASS, C.OPEN), (C.NOT_RUN,), (C.DOES_NOT_APPLY,)):
        with refused("every check"):
            of(C.PASS, *found)
    with refused("each check"):
        compliance(design(G), checks=(check(), check()))
    for status, cause in ((C.NOT_RUN, C.MODEL_ABSENT), (C.DOES_NOT_APPLY, None)):
        with refused("reason"):
            C.Compliance(design(G), status, (), cause=cause)
        with refused("has no checks"):
            C.Compliance(design(G), status, (check(),), reason="x", cause=cause)
    for found in ((), (C.PASS,)):
        with refused("because of an open check"):
            of(C.OPEN, *found)
    of(C.OPEN, C.PASS, C.OPEN)
    of(C.OPEN, C.NOT_RUN)
    compliance(
        design(G), C.OPEN, checks=(check(),), reason="part of the code is unread"
    )
    with refused("unknown period"):
        result(compliance=compliance(design(G), checks=(check(period="2040"),)))


def _bad():
    """(record, field, a value it refuses): the plain rules of single fields."""
    r = rich()
    word, amount, count = (" ",), (-1.0, float("nan"), 1e15), (-1, 2**53)
    first, target, figure = r.upgrade.row, r.goal.targets[0], r.upgrade.row.indices[0]
    rules = [
        (r.site, dict(type=word, grid=("x",))),
        (r.site.absent[0], dict(reason=word, part=("x",))),
        (r.site.periods[0], dict(name=word, years=(0.0, *amount))),
        (H2, dict(id=word, label=word, unit=word, contract_unit=word, contract=amount)),
        (target, dict(limit=amount, duration=("x",))),
        (
            R(target, index="not_delivered", subject=C.PRODUCT, product="h2"),
            dict(unit=word),
        ),
        (
            OFFER[0],
            dict(
                id=word,
                label=word,
                component=word,
                unit=word,
                kind=("x",),
                unit_size=(None, 0.0, *amount),
                max_units=count,
            ),
        ),
        (first.design, dict(site_id=word, baseline=("x",), sizes=word)),
        (DRAWS, dict(count=(0, *count), confidence=(*amount, 0.0, 1.0))),
        (figure, dict(period=word, state=("x",))),
        (figure.beside[0], dict(id=word, text=word, high=(float("inf"),))),
        (
            CONTROL,
            dict(
                battery=word,
                protects=word,
                response_s=amount,
                failure_chance=(*amount, 1.1),
            ),
        ),
        (NO_DATA, dict(id=word, text=word, effect=("x",))),
        (BREAKER, dict(id=word, text=word, adds=amount)),
        (HELD_B, dict(battery=word, use=("x",))),
        (
            first,
            dict(
                dispatch=("x",),
                lifetime_cost_eur=(float("nan"), -1e15, 1e15),
            ),
        ),
        (
            first.limits[0],
            dict(
                limit=word, state=("x",), value=(float("nan"),), needed=(float("nan"),)
            ),
        ),
        (r.baseline, dict(kind=("x",), note=word)),
        (
            r.baseline.dimensioned[0],
            dict(asset=word, unit=word, amount=amount, capex_eur=amount),
        ),
        (result().upgrade, dict(of=(1e20, 0, 10**20))),
        (C.SearchLimit(5, "x"), dict(sets=(0, *count), reason=word)),
        (C.Cut(5, 4), dict(simulated=(0, *count), cheaper=count)),
        (
            r.upgrade,
            dict(outcome=("x",), chosen=(-1, 6), without_limits=(-1, 6)),
        ),
        (r.compliance, dict(status=("x",))),
        (
            r.compliance.checks[0],
            dict(
                id=word,
                label=word,
                engine=word,
                period=word,
                status=("x",),
                value=(float("nan"),),
                low_limit=(float("nan"),),
                high_limit=(float("nan"),),
            ),
        ),
        (CODE, dict(name=word, fingerprint=word)),
        (r.steps[0], dict(engine=word, version=word, seconds=amount)),
        (r.verdict, dict(state=("x",))),
        (r.time, dict(hours=(0, *count))),
        (r.inputs[0], dict(id=word, label=word)),
        (r.short_interruption, dict(minutes=amount)),
        (ISLAND, dict(id=word, label=word)),
    ]
    return [(x, k, bads) for x, fields in rules for k, bads in fields.items()]


def test_every_field_refuses_what_makes_no_sense():
    accepted = []
    for record, name, bads in _bad():
        for bad in bads:
            try:
                R(record, **{name: bad})
            except C.ContractError:
                continue
            accepted.append((type(record).__name__, name, bad))
    assert not accepted
    # Where another rule would refuse the first try as well.
    for build in (
        lambda: design(G, baseline="x"),
        lambda: design(G, sizes=" "),
        lambda: design(G, SimpleNamespace(id=" ")),
        lambda: index(*HIT, covered=-0.5),
        lambda: candidate(unavailability=-0.5),
        lambda: R(REFERENCE, value=1e15),
        lambda: C.Unjudged("x", 1e15),
        lambda: not_judged(state="x"),
        lambda: C.LimitCheck("island", "x", "why"),
        lambda: row(G, index(*HIT), dispatch="x", dispatch_reason="why"),
        lambda: baseline("x", "x", None, reason="why"),
        lambda: C.Verdict("x", ()),
        lambda: check(C.FAIL, value=float("nan")),
        lambda: check(C.FAIL, low_limit=float("nan")),
    ):
        with pytest.raises(C.ContractError):
            build()
    with refused("a candidate id"):
        C.UnitSet({" ": 1})
    for wrong in ({" ": "x"}, {"more": " "}):
        with refused("site input|fingerprint"):
            C.site_version({**INPUTS, **wrong})
    assert C.UnitSet({"g": 2**53 - 1}).counts["g"] == 2**53 - 1


# ── reading ──────────────────────────────────────────────────────────────────


def _leaves(raw, tp, path=()):
    """(path, type) of every place in a stored result, from the type hints."""
    yield path, tp
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if raw is None:
        return
    if dataclasses.is_dataclass(tp):
        for k, hint in C._hints(tp).items():
            yield from _leaves(raw[k], hint, (*path, k))
    elif origin is tuple:
        for k in sorted({0, len(raw) - 1} if raw else ()):
            yield from _leaves(raw[k], args[0], (*path, k))
    elif type(None) in args:
        if len(args) == 2:
            yield from _leaves(raw, args[0], path)
    elif isinstance(raw, dict):
        for k in list(raw)[:1]:
            yield from _leaves(raw[k], args[1], (*path, k))


def rich():
    """A result with something in every field."""
    cause = C.Cause(("unit",), 1.0, 0.5, 2.0, True)
    more = dict(
        causes=(cause,),
        unjudged=REST,
        held_back=(NO_DATA, OLD),
        assumed=("y",),
        beside=(HELP,),
        battery_matters=True,
        sized=(BREAKER,),
        assumed_range=ranged((OIL, GAS), C.ONE_ALONE, ((OIL, GAS),), (GAS,)),
    )
    product = C.Target(
        "not_delivered", C.PRODUCT, "<=", 90.0, "t/yr", ASSUMED, product="h2"
    )
    sold = _delivered(C.EXPORT, 0.97, C.OF_NO_FAILURES)
    goal = C.Goal(C.CAPEX, (LOLE3, sold, product), (H2,))
    lost = dict(name="not_delivered", subject=C.PRODUCT, unit="t/yr", product="h2")
    lost["held_back"] = (OLD,)
    mark = (C.LimitCheck("island", C.HELD, "", 1.0, 2.0, "MW"),)
    pv = C.Dimensioned("pv", 1.0, "MW", 1.0, ASSUMED)
    sets = [
        row(
            u,
            index(1, 0.5, 2, **more),
            index(1, 0.5, 2, battery_matters=False, **lost),
            of_reference(0.99, 0.98, 1.02, battery_matters=False, held_back=(OLD,)),
            controls=(CONTROL,),
            batteries=(R(HELD_B, battery="old"), BY_CONTROL),
            lifetime_cost_eur=1.0,
            lifetime_cost_low=0.5,
            lifetime_cost_high=2.0,
            outage_cost=C.OUTAGES_COUNTED,
            goal=goal,
            limits=mark,
            sizes=C.sizes_id((pv,)),
        )
        for u in SETS
    ]
    cc = dict(common_cause_group="gas", common_cause_share=0.1, sources=ALL)
    seen = check(value=1.0, low_limit=0.9, high_limit=1.1, unit="pu", remedy="tap")
    seen = R(seen, assumed=("y",))
    return result(
        sets,
        C.UNDECIDED,
        0,
        goal=goal,
        site=R(SITE, absent=(C.Absent("island_data", "none"),)),
        candidates=(R(OFFER[0], **cc), OFFER[1]),
        baseline=baseline(
            C.FIRST_DIMENSIONED,
            "x",
            sets[0],
            (pv,),
            batteries=("old", "b"),
            none=("old",),
        ),
        limits=(ISLAND,),
        compliance=compliance(sets[0].design, checks=(seen,)),
        short_interruption=C.Boundary(3.0, ASSUMED),
    )


JUNK = (
    "no",
    7,
    1.5,
    True,
    None,
    [],
    {},
    [[]],
    float("nan"),
    float("inf"),
    10**400,
    "\ud800",
)
RAW = rich().to_dict()
#: One place per field of each record, under the record it is in: the last one, which has the optional records in it.
PLACES = {}
for _path, _tp in {
    (tuple(k for k in p if isinstance(k, str))[-2:], str(tp)): (p, tp)
    for p, tp in _leaves(RAW, C.Result)
    if p
}.values():
    _owner = max(
        (
            (p, tp)
            for p, tp in _leaves(RAW, C.Result)
            if dataclasses.is_dataclass(tp) and p == _path[: len(p)] and p != _path
        ),
        key=lambda x: len(x[0]),
    )
    PLACES.setdefault(_owner, []).append(_path)


def _with(raw, path, value):
    """``raw`` with ``value`` at ``path``; only what is on the way is copied."""
    if not path:
        return value
    new = raw.copy()
    new[path[0]] = _with(raw[path[0]], path[1:], value)
    return new


def _at(raw, path):
    for k in path:
        raw = raw[k]
    return raw


@pytest.mark.parametrize("owner", PLACES, ids=lambda o: ".".join(map(str, o[0])))
def test_reading_fails_only_with_a_contract_error(owner):
    """The record the junk is in is read first. One it refuses is refused in the whole result too, since that is read
    record by record; one it lets through is read in the whole result."""
    where, record = owner
    stored = json.loads(json.dumps(RAW))
    C._build(record, _at(stored, where), "x")
    for path in PLACES[owner]:
        for junk in JUNK:
            raw = _with(stored, path, junk)
            try:
                C._build(record, _at(raw, where), "x")
                back = C.Result.from_dict(raw)
            except C.ContractError:
                continue
            except Exception as err:
                raise AssertionError(f"{junk!r} at {path}: {err!r}") from err
            # What was let through is of the type the record promises.
            _typed(back, C.Result)


def _typed(value, tp):
    origin, args = typing.get_origin(tp), typing.get_args(tp)
    if dataclasses.is_dataclass(tp):
        assert isinstance(value, tp)
        for k, hint in C._hints(tp).items():
            _typed(getattr(value, k), hint)
    elif origin is tuple:
        assert isinstance(value, tuple)
        for v in value:
            _typed(v, args[0])
    elif isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str)
            _typed(v, args[1])
    elif type(None) in args:
        if value is not None:
            kinds = [a for a in args if a is not type(None)]
            if len(kinds) == 1:
                _typed(value, kinds[0])
            else:
                assert type(value) in (str, float, int)
                str(value).encode()
    else:
        assert type(value) in ((float, int) if tp is float else (tp,))
        str(value).encode()


def test_the_walk_over_stored_places_reaches_every_record():
    names = {
        f"{t.__name__}"
        for p, t in _leaves(RAW, C.Result)
        if dataclasses.is_dataclass(t)
    }
    known = {k for k, v in vars(C).items() if dataclasses.is_dataclass(v)}
    assert known - names == {"SearchLimit", "Cut"}


@pytest.mark.parametrize("raw", [None, [], "x", 7, {}])
def test_something_that_is_no_result_is_refused(raw):
    with pytest.raises(C.ContractError):
        C.Result.from_dict(raw)


def test_a_stored_result_of_another_schema_is_refused():
    """The version is what is wrong, whatever else differs in it."""
    raw = result().to_dict()
    for other in (99, 0, True, 1.0, "1", None):
        with refused("another schema version"):
            C.Result.from_dict({**raw, "schema_version": other})
    with refused("another schema version"):
        C.Result.from_dict({"schema_version": 99, "extra": 1})
    with refused("another schema version"):
        C.Result.from_dict({k: v for k, v in raw.items() if k != "schema_version"})
    with refused("does not know"):
        C.Result.from_dict({**raw, "extra": 1})


def test_a_stored_result_that_lacks_a_field_is_refused():
    """A default could read as the good answer: no ``dispatch`` as served, no ``assumed`` as nothing assumed."""

    def without(raw, *path):
        raw = json.loads(json.dumps(raw))
        at = raw
        for key in path[:-1]:
            at = at[key]
        del at[path[-1]]
        return raw

    raw = result().to_dict()
    first = ("upgrade", "simulated", 0)
    for path in (
        ("goal",),
        ("currency",),
        (*first, "dispatch"),
        (*first, "indices", 0, "assumed"),
        ("candidates", 0, "stage"),
    ):
        with refused(f"missing {path[-1]}"):
            C.Result.from_dict(without(raw, *path))


def test_the_texts_of_a_list_are_neither_blank_nor_doubled():
    for texts in ((" ",), ("x", "x")):
        with refused("each critical load"):
            R(SITE, critical_loads=texts)
        with refused("each outage type"):
            index(*HIT, counted=texts)
        with refused("each assumed input"):
            index(*HIT, assumed=texts)
        with refused("each assumed input"):
            not_judged(assumed=texts)
        with refused("each of a verdict's reasons"):
            C.Verdict(C.NOT_VALIDATED, texts)
    open_ = compliance(design(G), checks=(check(C.OPEN),), status=C.OPEN)
    with refused("beside a compliance status"):
        R(open_, reason=" ")


def test_a_candidate_is_bought_in_a_period_of_the_site():
    offer = (R(OFFER[0], stage=C.SINGLE_PERIOD), OFFER[1])
    assert result(candidates=offer).candidates == offer
    with refused("a period of the site"):
        result(candidates=(R(OFFER[0], stage="2030"), OFFER[1]))


@pytest.mark.parametrize(
    "by_period, message",
    [
        ({}, "names its periods"),
        ({"2030": float("nan")}, "contract in 2030"),
        ({"2030": "9"}, "contract in 2030"),
        ({"2030": 9000.0, "2035": 0.0}, "without a contract in 2035"),
        ({"": 9000.0}, "a period of a product's contract"),
    ],
)
def test_a_contract_by_period_that_is_refused(by_period, message):
    with pytest.raises(C.ContractError, match=message):
        R(H2, contract_by_period=by_period)


def test_a_contract_by_period_names_the_sites_periods():
    given = {"2030": 9000.0, "2035": 12000.0}
    product = R(H2, contract_by_period=given)
    given["2035"] = 1.0
    assert product.contract_by_period["2035"] == 12000.0
    assert product != H2 and len({product, H2}) == 2


# ── one example per shipped template ─────────────────────────────────────────

NH3 = C.Product("nh3", "Ammonia", "t", 50000.0, "t/yr", True, ASSUMED)
CONC = C.Product("concentrate", "Concentrate", "t", 80000.0, "t/yr", True, ASSUMED)
NO_TRANSFORMER = C.Absent("transformer", "the electrical model has none")
NO_ISLAND = C.Absent("island_data", "the project has no island settings")


#: Its contract grows with the periods.
STAGED_H2 = R(H2, contract_by_period={"2027": 9000.0, "2030": 9500.0, "2035": 12000.0})


def _sold(product):
    return _delivered(C.PRODUCT, 0.99, C.OF_CONTRACT, product.id)


SITE_LOAD = R(LOLE3, subject=C.ALL_LOAD, limit=20.0)
#: The goal the site type counts, how its grid is connected, what it lacks.
EXAMPLES = {
    "eh_datacenter": (C.GRID_CONNECTED, (LOLE3,), (), ()),
    "eh_datacenter_staged": (C.GRID_CONNECTED, (LOLE3,), (), ()),
    "eh_microgrid": (C.GRID_ABSENT, (SITE_LOAD, LOLE3), (), ()),
    "eh_microgrid_staged": (C.GRID_ABSENT, (SITE_LOAD, LOLE3), (), ()),
    "eh_h2_hub": (C.GRID_CONNECTED, (_sold(H2),), (H2,), ()),
    "eh_h2_hub_staged": (C.GRID_CONNECTED, (_sold(H2),), (STAGED_H2,), ()),
    "eh_ammonia_staged": (C.GRID_CONNECTED, (_sold(NH3),), (NH3,), (NO_ISLAND,)),
    "eh_concentrator_staged": (
        C.GRID_CONNECTED,
        (LOLE3, _sold(CONC)),
        (CONC,),
        (NO_ISLAND,),
    ),
    "eh_ipp_hybrid": (
        C.GRID_EXPORT,
        (_delivered(C.EXPORT, 0.97, C.OF_NO_FAILURES),),
        (),
        (NO_TRANSFORMER, NO_ISLAND),
    ),
}


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_the_records_hold_an_example_of_every_shipped_template(template):
    """A new template without a row here fails: ``EXAMPLES`` is looked up by every name the app ships."""
    grid, targets, products, absent = EXAMPLES[template]
    n = T.BUILDERS[template]()
    years = n.investment_periods
    periods = tuple(C.Period(str(y), 5.0) for y in years) or SITE.periods
    crit = n.buses.index[n.buses.get("eh_critical", False) == True]  # noqa: E712
    loads = tuple(n.loads.index[n.loads.bus.isin(crit)])
    site = C.Site(template, grid, loads, periods, absent)
    goal = C.Goal(C.CAPEX, targets, products)
    figures = [
        index(
            t.limit * (1.005 if t.rule == ">=" else 0.7),
            t.limit * (1 if t.rule == ">=" else 0.5),
            t.limit if t.rule == "<=" else 1.0,
            t.index,
            t.subject,
            t.unit,
            period=p.name,
            product=t.product,
            share_of=t.share_of,
            reference=REFERENCE if t.share_of == C.OF_NO_FAILURES else None,
        )
        for t in targets
        for p in periods
    ]
    offer = tuple(
        candidate(f"battery_{p.name}", kind="storage", stage=p.name, max_units=1)
        for p in periods
    )
    none = row(NOTHING, *figures, goal=goal, site=site)
    connection = R(
        check(C.DOES_NOT_APPLY if grid == C.GRID_ABSENT else C.OPEN),
        id="connection",
        period=periods[0].name,
    )
    up = upgrade(
        (none,),
        C.NOT_NEEDED,
        0,
        goal,
        of=2 ** len(periods),
        limit=C.SearchLimit(1, "10 s a set"),
    )
    r = result(
        up=up,
        site=site,
        goal=goal,
        candidates=offer,
        compliance=compliance(
            none.design, C.OPEN, checks=(connection,), reason="not checked yet"
        ),
    )
    assert through_json(r) == r
    assert r.upgrade.answer.target_states == (C.REACHED,) * len(targets)
    assert len(figures) == len(targets) * (len(years) or 1)
    first = periods[0].name
    for product in products:
        for bad, message in (
            ({"1999": product.contract}, "names every period of the site"),
            (
                {p.name: product.contract + 1 for p in periods},
                "the one of the site's first period",
            ),
        ):
            wrong = R(product, contract_by_period=bad)
            with pytest.raises(C.ContractError, match=message):
                R(r, goal=R(goal, products=(wrong,)))
        same = {p.name: product.contract + 1 for p in periods} | {
            first: product.contract
        }
        R(r, goal=R(goal, products=(R(product, contract_by_period=same),)))


def test_the_lines_for_some_studies_are_named_only_where_they_apply():
    assert result().not_modelled == ALWAYS
    for some in (SOME_STUDIES, *((k,) for k in SOME_STUDIES)):
        named = result(not_modelled=(*ALWAYS, *some))
        assert C.Result.from_dict(named.to_dict()) == named


def test_an_input_names_its_source_or_says_that_it_is_not_known():
    with pytest.raises(TypeError, match="source"):
        C.InputValue("a", "A", 1.0)
    known = C.InputValue("a", "A", 1.0, source=ASSUMED)
    kept = result(inputs=(known, R(known, id="b", source=None)))
    back = C.Result.from_dict(json.loads(json.dumps(kept.to_dict())))
    assert [x.source for x in back.inputs] == [ASSUMED, None]


def test_the_ids_that_the_pages_read_stay_as_they_are():
    assert C.SWITCHGEAR == "switchgear_faults"
    assert SOME_STUDIES == (
        "must_stay_on_return",
        "must_stay_on_one_way",
        "maintenance_season",
    )
    # Each stands alone: one can go when the engine changes.
    assert not any("such" in C.NOT_MODELLED[k] for k in SOME_STUDIES)


def test_a_check_names_its_assumed_inputs_or_says_that_they_are_not_known():
    with pytest.raises(TypeError, match="assumed"):
        C.Check("v", "Voltage", C.PASS, "why", "campus study", CALC)
    for wrong in (("",), ("a", "a")):
        with refused("each assumed input behind a check"):
            check(assumed=wrong)
    said = (("Cable length", "Fault level"), (), None)
    checks = tuple(R(check(assumed=x), id=str(k)) for k, x in enumerate(said))
    kept = result(compliance=compliance(design(G), checks=checks))
    back = C.Result.from_dict(json.loads(json.dumps(kept.to_dict())))
    assert tuple(x.assumed for x in back.compliance.checks) == said


def test_the_causes_are_those_of_the_reliability_engine():
    assert C.RANGE_CAUSES == ("units", "several", "no_bad_end", "draws", "not_looked")


def test_an_assumed_range_names_deciding_machines_exactly_when_they_are_the_cause():
    three = (GAS, MORE_GAS, OIL)
    for cause in (C.ONE_ALONE, C.NO_BAD_CASE):
        ranged(three, cause, ((GAS, MORE_GAS), (OIL,)))
        with refused("exactly when they are the cause"):
            ranged(three, cause)
    for cause in (None, C.SEVERAL_TOGETHER, C.CASE_NOT_DECIDED, C.NOT_ALL_TRIED):
        ranged(three, cause)
        with refused("exactly when they are the cause"):
            ranged(three, cause, ((GAS,),))
    with refused("why an assumed range"):
        ranged(three, "something else")


def test_an_assumed_range_names_each_machine_once():
    with refused("names its machines"):
        ranged(())
    with refused("each machine with"):
        ranged((GAS, GAS))
    for deciding, words in (
        (((),), "not empty"),
        (((GAS,), (GAS,)), "each deciding machine"),
        (((MORE_GAS,),), "one with an assumed range"),
        # The same name on another component is another machine.
        (((C.Machine("gas_1", "Link"),),), "one with an assumed range"),
    ):
        with refused(words):
            ranged((GAS, OIL), C.ONE_ALONE, deciding)
    for wrong in (("",), ("gas_1", "")):
        with refused("a machine's"):
            C.Machine(*wrong)


def test_a_range_that_leaves_the_answer_open_decides_no_goal():
    target = GOAL.targets[0]
    for figure, decided in ((index(*HIT), C.REACHED), (index(*MISS), C.NOT_REACHED)):
        assert C.target_state(target, figure) == decided
        agree = R(figure, assumed_range=ranged((GAS,)))
        assert C.target_state(target, agree) == decided
        for cause in C.RANGE_CAUSES:
            named = ((GAS,),) if cause in (C.ONE_ALONE, C.NO_BAD_CASE) else ()
            open_ = R(figure, assumed_range=ranged((GAS,), cause, named))
            assert C.target_state(target, open_) == C.NOT_DECIDED


def test_a_figure_that_was_not_judged_has_no_assumed_range():
    with refused("has no value"):
        not_judged(assumed_range=ranged((GAS,)))


def test_an_assumed_range_names_only_units_that_the_set_has():
    offered = SETS[2]
    own = C.Machine(next(iter(offered.counts)))
    absent = C.Machine("not in this set")

    def of(machine):
        sets = list(rows(MISS, MISS, HIT, HIT, HIT, HIT))
        both = ranged((GAS, machine))
        sets[2] = row(offered, index(*HIT, assumed_range=both))
        return result(sets)

    kept = of(own)
    assert C.Result.from_dict(json.loads(json.dumps(kept.to_dict()))) == kept
    with refused("a unit on offer that the set does not have"):
        of(absent)


def _good_case_only(units, machine=GAS, cause=C.NO_BAD_CASE):
    """3.0, but ``machine`` stands at its good case: no bad one is published."""
    named = ((machine,),) if cause in (C.ONE_ALONE, C.NO_BAD_CASE) else ()
    only = ranged((machine,), cause, named, (machine,))
    return row(units, index(3.0, 2.0, 4.0, assumed_range=only))


@pytest.mark.parametrize("cause", [None, *C.RANGE_CAUSES])
def test_a_figure_without_a_bad_case_drops_no_other_from_the_curve(cause):
    cheap, dear = SETS[1], SETS[2]
    honest = row(dear, index(4.0, 3.5, 4.5))
    assert C.curve_of([row(cheap, index(3.0, 2.0, 4.0)), honest], LOLE3) == (0,)
    assert C.curve_of([_good_case_only(cheap, cause=cause), honest], LOLE3) == (0, 1)
    # Two that lack it for the same machine are compared; for different machines not.
    for machine, places in ((GAS, (0,)), (OIL, (0, 1))):
        pair = [
            _good_case_only(cheap, cause=cause),
            _good_case_only(dear, machine, cause),
        ]
        assert C.curve_of(pair, LOLE3) == places


@pytest.mark.parametrize("cause", [None, *C.RANGE_CAUSES])
def test_a_figure_without_a_bad_case_is_not_closer_than_one_that_has_it(cause):
    goal = C.Goal(C.CAPEX, (R(LOLE3, limit=1.0),))
    honest = row(SETS[2], index(4.0, 3.5, 4.5))
    assert C.closer(row(SETS[1], index(3.0, 2.0, 4.0)), honest, goal)
    good = _good_case_only(SETS[1], cause=cause)
    assert not C.closer(good, honest, goal)
    # The other way round it can be: an honest figure below a good case is better.
    assert C.closer(row(SETS[2], index(2.0, 1.5, 2.5)), good, goal)


def test_with_a_bad_case_for_every_machine_the_sets_stay_comparable():
    honest = row(SETS[2], index(4.0, 3.5, 4.5))
    for cause in (None, *C.RANGE_CAUSES):
        if cause != C.NO_BAD_CASE:
            of = ranged((GAS,), cause, ((GAS,),) if cause == C.ONE_ALONE else ())
            sets = [row(SETS[1], index(3.0, 2.0, 4.0, assumed_range=of)), honest]
            assert C.curve_of(sets, LOLE3) == (0,)


def test_a_figure_without_a_bad_case_can_miss_a_goal_but_not_reach_it():
    target, of = GOAL.targets[0], ranged((GAS,), good_only=(GAS,))
    for figure, state in ((HIT, C.NOT_DECIDED), (MISS, C.NOT_REACHED)):
        assert C.target_state(target, index(*figure, assumed_range=of)) == state


def test_the_machines_without_a_bad_case_are_always_said():
    with pytest.raises(TypeError, match="good_only"):
        C.AssumedRange((GAS,))
    for wrong, words in (((GAS, GAS), "each machine without"), ((OIL,), "is one with")):
        with refused(words):
            ranged((GAS,), good_only=wrong)
    for wrong in ((), (GAS, OIL)):
        with refused("are the deciding ones"):
            ranged((GAS, OIL), C.NO_BAD_CASE, ((GAS,),), wrong)


def test_a_goal_has_a_bounded_number_of_limits_and_products():
    products = tuple(R(H2, id=f"p{i}") for i in range(C.MAX_PRODUCTS + 1))
    limits = tuple(R(_sold(H2), product=p.id) for p in products[:-1])
    more = R(_sold(H2), product="p0", duration=C.LONG)
    C.Goal(C.CAPEX, limits, products[:-1])
    with refused("at most 50 limits"):
        C.Goal(C.CAPEX, (*limits, more), products[:-1])
    with refused("at most 50 products"):
        C.Goal(C.CAPEX, limits, products)
