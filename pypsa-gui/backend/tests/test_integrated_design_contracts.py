# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The shared records of the integrated design (P0): one design version per result, a source on every figure, and
room for every site type the app ships."""

import dataclasses
import json

import pytest

import project_templates.eh_templates as T
from services.integrated_design import contracts as C

ASSUMED = C.Source(C.ASSUMED, "template value")
CALC = C.Source(C.CALCULATED, "outage simulation")
LOLE3 = C.Target("lole", C.CRITICAL_LOAD, "<=", 3.0, "h/yr", ASSUMED)


def candidate(cid="genset_new", kind="generator", **kw):
    base = dict(
        id=cid,
        label="Gas genset",
        component="Generator",
        kind=kind,
        unit_size=10.0,
        unit="MW",
        max_units=4,
        capex_eur=5_813_949.0,
        annual_cost_eur=602_360.0,
        outage_rate=0.03,
        repair_h=24.0,
        sources={"unit_size": ASSUMED, "capex_eur": C.Source("library", "cost pack")},
    )
    return C.Candidate(**{**base, **kw})


def index(value, lo, hi, name="lole", subject=C.CRITICAL_LOAD, unit="h/yr", **kw):
    base = dict(value=value, low=lo, high=hi, draws=4000, counted=("unit", "feeder"))
    return C.Index(name, subject, unit, CALC, **{**base, **kw})


def not_judged(name="lole", subject=C.CRITICAL_LOAD, unit="h/yr", **kw):
    base = dict(state=C.NOT_JUDGED, reason="the model has hourly steps")
    return C.Index(name, subject, unit, CALC, **{**base, **kw})


SITE = C.Site("data centre", C.GRID_CONNECTED, ("it_load",))
GOAL = C.Goal("capex", (LOLE3,))
TWO = C.UnitSet({"genset_new": 2})
DESIGN = C.design_version({"network": "n1", "goal": "g1"}, TWO)


def row(units, capex, *indices, goal=GOAL, site=SITE, design=DESIGN):
    return C.evaluated(design, site, goal, units, capex, 0.0, indices)


def result(**kw):
    none = row(C.UnitSet(), 0.0, index(18.5, 16.5, 20.5))
    two = row(TWO, 11.6e6, index(0.2, 0.1, 0.3))
    base = dict(
        design=DESIGN,
        site=SITE,
        goal=GOAL,
        candidates=(candidate(),),
        baseline=C.Baseline(C.FIRST_DIMENSIONED, "what the site has", none),
        upgrade=C.Upgrade(two, (none, two), (0, 1), C.PROVEN, of=5),
        compliance=C.Compliance(DESIGN.id, TWO, "fail", ()),
        steps=(),
        verdict=C.Verdict(C.NOT_VALIDATED, ("no load flow of the outage states",)),
        left_out=(),
        time=C.TimeBasis(168, True),
        inputs=(C.InputValue("load.it_load", "IT load", 55.0, "MW"),),
    )
    return C.Result(**{**base, **kw})


def through_json(r):
    return C.Result.from_dict(json.loads(json.dumps(r.to_dict())))


def test_a_result_survives_json_unchanged():
    assert through_json(result()) == result()


def test_every_step_must_name_the_one_design_version():
    r = result()
    other = C.design_version({"network": "n2"}, TWO)
    base = dataclasses.replace(
        r.baseline, result=dataclasses.replace(r.baseline.result, design_id=other.id)
    )
    comp = dataclasses.replace(r.compliance, design_id=other.id)
    alien = dataclasses.replace(r.upgrade.chosen, design_id=other.id)
    up = C.Upgrade(alien, (alien,), (), C.PROVEN, of=5)
    for change in (dict(baseline=base), dict(compliance=comp), dict(upgrade=up)):
        with pytest.raises(C.ContractError, match="design version"):
            result(**change)
    with pytest.raises(C.ContractError, match="design version"):
        result(other_baselines=(dataclasses.replace(base, kind=C.AS_IS),))


def test_compliance_must_be_of_the_chosen_units():
    one = C.Compliance(DESIGN.id, C.UnitSet({"genset_new": 1}), "fail", ())
    with pytest.raises(C.ContractError, match="chosen units"):
        result(compliance=one)


def test_compliance_never_passes_over_a_failed_or_open_check():
    def check(status):
        return C.Check("x", "X", status, "", "campus study", CALC)

    for status in ("pass", "unknown"):
        with pytest.raises(C.ContractError, match="failed check"):
            C.Compliance("d", TWO, status, (check("pass"), check("fail")))
    for checks in ((), (check("pass"), check("unknown")), (check(C.NOT_RUN),)):
        with pytest.raises(C.ContractError, match="every check"):
            C.Compliance("d", TWO, "pass", checks)
    C.Compliance("d", TWO, "pass", (check("pass"), check(C.DOES_NOT_APPLY)))
    for status in (C.NOT_RUN, C.DOES_NOT_APPLY):
        with pytest.raises(C.ContractError, match="reason"):
            C.Compliance("d", TWO, status, ())


def test_the_design_version_changes_with_the_site_and_with_the_units():
    a = C.design_version({"network": "n1"}, C.UnitSet({"g": 2}))
    assert a.id == C.design_version({"network": "n1"}, C.UnitSet({"g": 2, "b": 0})).id
    assert a.id != C.design_version({"network": "n2"}, C.UnitSet({"g": 2})).id
    assert a.id != C.design_version({"network": "n1"}, C.UnitSet({"g": 3})).id


def test_a_design_version_is_checked_against_its_own_content():
    a = C.design_version({"network": "n1"}, C.UnitSet({"g": 2}))
    with pytest.raises(C.ContractError, match="does not match"):
        C.DesignVersion("0" * 64, a.site, a.units)


@pytest.mark.parametrize("bad", [-1, 1.5, True, "2", None])
def test_unit_counts_are_whole_numbers(bad):
    with pytest.raises(C.ContractError):
        C.UnitSet({"g": bad})


def test_a_larger_set_covers_a_smaller_one():
    small, large = C.UnitSet({"g": 1}), C.UnitSet({"g": 1, "b": 2})
    assert large.covers(small) and small.covers(small)
    assert not small.covers(large)
    assert not C.UnitSet({"g": 2}).covers(C.UnitSet({"b": 1}))


@pytest.mark.parametrize(
    "rule,lo,hi,state",
    [
        ("<=", 0.1, 3.0, C.REACHED),
        ("<=", 3.1, 5.0, C.NOT_REACHED),
        ("<=", 2.0, 4.0, C.NOT_DECIDED),
        ("<=", 3.0, 4.0, C.NOT_DECIDED),
        (">=", 3.0, 4.0, C.REACHED),
        (">=", 1.0, 2.9, C.NOT_REACHED),
        (">=", 1.0, 3.0, C.NOT_DECIDED),
    ],
)
def test_a_target_is_decided_only_when_the_range_is_on_one_side(rule, lo, hi, state):
    target = C.Target("share_delivered", C.EXPORT, rule, 3.0, "share", ASSUMED)
    assert C.target_state(target, lo, hi) == state


def test_a_goal_holds_in_every_period_and_is_never_averaged():
    periods = (C.Period("2027", 3), C.Period("2030", 5))
    good, bad = index(1, 0.5, 1.5, period="2027"), index(9, 8, 10, period="2030")
    open_ = index(3, 2, 4, period="2030")
    assert C.goal_state(GOAL, (good, bad), periods) == C.NOT_REACHED
    assert C.goal_state(GOAL, (good, open_), periods) == C.NOT_DECIDED
    assert C.goal_state(GOAL, (good,), periods) == C.NOT_DECIDED
    fine = dataclasses.replace(good, period="2030")
    assert C.goal_state(GOAL, (good, fine), periods) == C.REACHED


def test_a_figure_that_was_not_judged_never_reaches_a_goal():
    assert C.goal_state(GOAL, (not_judged(),), SITE.periods) == C.NOT_DECIDED
    assert C.goal_state(C.Goal("capex"), (), SITE.periods) == C.NO_GOAL


def test_only_a_figure_of_the_same_subject_and_length_answers_a_target():
    for other in (
        index(1, 0, 2, subject=C.ALL_LOAD),
        index(1, 0, 2, duration=C.SHORT),
        index(1, 0, 2, name="outage_hours"),
    ):
        assert C.goal_state(GOAL, (other,), SITE.periods) == C.NOT_DECIDED


def test_a_figure_without_a_value_has_a_reason_and_is_never_zero():
    for state in (C.NOT_JUDGED, C.NOT_RUN, C.DOES_NOT_APPLY):
        with pytest.raises(C.ContractError, match="reason"):
            not_judged(state=state, reason=None)
        with pytest.raises(C.ContractError, match="no value"):
            not_judged(state=state, value=0.0)
    with pytest.raises(C.ContractError):
        index(None, None, None)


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
    with pytest.raises(C.ContractError, match="no meaning|is given in|nobody knows"):
        C.Target(name, subject, "<=", 1.0, unit, ASSUMED)
    with pytest.raises(C.ContractError, match="no meaning|is given in|nobody knows"):
        index(1, 0, 2, name=name, subject=subject, unit=unit)


def test_a_product_target_names_a_product_of_the_goal():
    h2 = C.Product("h2", "Hydrogen", "t", 9000.0, "t/yr", True, ASSUMED)
    lost = ("not_delivered", C.PRODUCT, "<=", 90.0, "t/yr", ASSUMED)
    C.Goal("capex", (C.Target(*lost, product="h2"),), (h2,))
    with pytest.raises(C.ContractError, match="names a product"):
        C.Target(*lost)
    with pytest.raises(C.ContractError, match="names a product"):
        dataclasses.replace(LOLE3, product="h2")
    with pytest.raises(C.ContractError, match="not a product"):
        C.Goal("capex", (C.Target(*lost, product="nh3"),), (h2,))
    ghost = index(
        1, 0, 2, name="not_delivered", subject=C.PRODUCT, unit="t/yr", product="nh3"
    )
    base = row(C.UnitSet(), 0.0, index(18, 16, 20), ghost)
    with pytest.raises(C.ContractError, match="not a product"):
        result(baseline=C.Baseline(C.AS_IS, "as it is", base))


def test_figures_and_candidates_carry_a_known_source():
    with pytest.raises(C.ContractError, match="source"):
        C.Source("guess", "x")
    with pytest.raises(C.ContractError, match="source"):
        C.Source("assumed", " ")
    with pytest.raises(C.ContractError, match="names no field"):
        candidate(sources={"colour": ASSUMED})


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, True, "3"])
def test_figures_are_finite_numbers(bad):
    with pytest.raises(C.ContractError):
        index(bad, 0.0, 1.0)
    with pytest.raises(C.ContractError):
        candidate(unit_size=bad)
    with pytest.raises(C.ContractError):
        C.Cause(("unit",), bad, 0.0, 1.0)


def test_a_range_holds_its_value():
    with pytest.raises(C.ContractError, match="range"):
        index(5.0, 0.0, 1.0)
    with pytest.raises(C.ContractError, match="range"):
        C.Cause(("unit",), 5.0, 0.0, 1.0)


def test_causes_keep_combinations_apart():
    both = C.Cause(("unit", "grid"), 1.0, 0.5, 1.5)
    r = index(3.0, 2.0, 4.0, causes=(C.Cause(("grid",), 2.0, 1.0, 3.0), both))
    assert [c.types for c in r.causes] == [("grid",), ("unit", "grid")]
    for types in ((), ("unit", "unit")):
        with pytest.raises(C.ContractError, match="each once"):
            C.Cause(types, 1.0, 0.5, 1.5)


def test_a_stopped_or_failed_step_says_why_and_a_validated_verdict_has_no_reason():
    for status in (C.STOPPED, C.FAILED):
        with pytest.raises(C.ContractError, match="reason"):
            C.Step("upgrade", status, "outage simulation", 1.0)
    with pytest.raises(C.ContractError, match="reason"):
        C.Verdict(C.NOT_VALIDATED, ())
    with pytest.raises(C.ContractError, match="reason"):
        C.Verdict(C.VALIDATED, ("something",))


def test_a_validated_verdict_needs_the_goal_every_check_and_every_step():
    ok = C.Compliance(
        DESIGN.id, TWO, "pass", (C.Check("x", "X", "pass", "", "campus", CALC),)
    )
    done = C.Step("upgrade", C.DONE, "outage simulation", 1.0)
    valid = C.Verdict(C.VALIDATED, ())
    result(compliance=ok, steps=(done,), verdict=valid)
    with pytest.raises(C.ContractError, match="validated only"):
        result(verdict=valid, steps=(done,))
    with pytest.raises(C.ContractError, match="validated only"):
        failed = C.Step("upgrade", C.STOPPED, "outage simulation", 1.0, reason="stop")
        result(compliance=ok, verdict=valid, steps=(done, failed))
    open_ = row(TWO, 1.0, index(3, 2, 4))
    with pytest.raises(C.ContractError, match="validated only"):
        result(
            compliance=ok,
            verdict=valid,
            upgrade=C.Upgrade(open_, (open_,), (0,), C.UNDECIDED, of=5),
        )


def test_an_outcome_must_fit_the_goal_state_of_the_chosen_set():
    miss = row(TWO, 1.0, index(9, 8, 10))
    hit = row(TWO, 1.0, index(1, 0, 2))
    open_ = row(TWO, 1.0, index(3, 2, 4))
    for chosen, outcome in (
        (miss, C.PROVEN),
        (open_, C.PROVEN),
        (hit, C.UNREACHABLE),
        (open_, C.UNREACHABLE),
        (hit, C.NO_GOAL),
        (hit, C.NOT_NEEDED),
    ):
        with pytest.raises(C.ContractError):
            C.Upgrade(chosen, (chosen,), (), outcome, of=5)
    none = row(C.UnitSet(), 0.0, index(1, 0, 2))
    C.Upgrade(none, (none,), (0,), C.NOT_NEEDED, of=5)


def test_the_chosen_set_and_the_curve_come_from_simulated_sets():
    a, b = row(C.UnitSet(), 0.0, index(9, 8, 10)), row(TWO, 1.0, index(1, 0, 2))
    with pytest.raises(C.ContractError, match="simulated"):
        C.Upgrade(b, (a,), (0,), C.PROVEN, of=5)
    for k in (-1, 2):
        with pytest.raises(C.ContractError, match="curve"):
            C.Upgrade(b, (a, b), (k,), C.PROVEN, of=5)
    with pytest.raises(C.ContractError, match="more sets"):
        C.Upgrade(b, (a, b), (), C.PROVEN, of=1)


def test_the_curve_leaves_out_sets_another_beats():
    sets = [
        row(C.UnitSet({"g": k}), float(k), index(v, v, v))
        for k, v in enumerate((9.0, 4.0, 5.0, 4.0, 1.0))
    ]
    assert C.curve_of(sets, LOLE3) == (0, 1, 4)
    share = C.Target("share_delivered", C.EXPORT, ">=", 0.9, "share", ASSUMED)
    kw = dict(name="share_delivered", subject=C.EXPORT, unit="share")
    sets = [
        row(C.UnitSet({"g": k}), float(k), index(v, v, v, **kw))
        for k, v in enumerate((0.5, 0.4, 0.8))
    ]
    assert C.curve_of(sets, share) == (0, 2)
    assert C.curve_of([row(TWO, 1.0, not_judged())], LOLE3) == ()


def test_a_stored_goal_state_is_checked_against_its_figures():
    r = result()
    liar = dataclasses.replace(r.baseline.result, goal_state=C.REACHED)
    with pytest.raises(C.ContractError, match="does not match its figures"):
        result(baseline=dataclasses.replace(r.baseline, result=liar))


def test_a_baseline_without_figures_says_why_and_each_kind_appears_once():
    with pytest.raises(C.ContractError, match="no figures"):
        C.Baseline(C.BARE_SITE, "nothing built", None)
    bare = C.Baseline(C.BARE_SITE, "nothing built", None, reason="no supply")
    assert through_json(result(other_baselines=(bare,))).other_baselines == (bare,)
    with pytest.raises(C.ContractError, match="once"):
        result(other_baselines=(result().baseline,))


def test_units_nobody_offers_and_more_units_than_offered_are_refused():
    with pytest.raises(C.ContractError, match="not a candidate"):
        result(candidates=(candidate("other"),))
    with pytest.raises(C.ContractError, match="more of genset_new"):
        result(candidates=(candidate(max_units=1),))


def test_a_figure_of_a_period_the_site_does_not_have_is_refused():
    extra = row(C.UnitSet(), 0.0, index(18, 16, 20), index(1, 0, 2, period="2040"))
    with pytest.raises(C.ContractError, match="not a period"):
        result(baseline=C.Baseline(C.AS_IS, "as it is", extra))


def test_a_stored_result_of_another_schema_is_refused():
    raw = result().to_dict()
    with pytest.raises(C.ContractError, match="schema"):
        C.Result.from_dict({**raw, "schema_version": 99})
    with pytest.raises(C.ContractError):
        C.Result.from_dict({k: v for k, v in raw.items() if k != "goal"})
    with pytest.raises(C.ContractError, match="does not know"):
        C.Result.from_dict({**raw, "extra": 1})


# One example per shipped template: the goal its site type counts, how its grid is connected, what it lacks.
H2 = C.Product("h2", "Hydrogen", "t", 9000.0, "t/yr", True, ASSUMED)
NH3 = C.Product("nh3", "Ammonia", "t", 50000.0, "t/yr", True, ASSUMED)
CONC = C.Product("concentrate", "Concentrate", "t", 80000.0, "t/yr", True, ASSUMED)
NO_TRANSFORMER = C.Absent("transformer", "the electrical model has none")
NO_ISLAND = C.Absent("island_data", "the project has no island settings")


def _lost(product):
    return C.Target(
        "not_delivered", C.PRODUCT, "<=", 90.0, "t/yr", ASSUMED, product=product.id
    )


EXPORTED = C.Target("share_delivered", C.EXPORT, ">=", 0.98, "share", ASSUMED)
EXAMPLES = {
    "eh_datacenter": (C.GRID_CONNECTED, (LOLE3,), (), ()),
    "eh_datacenter_staged": (C.GRID_CONNECTED, (LOLE3,), (), ()),
    "eh_microgrid": (C.GRID_ABSENT, (LOLE3,), (), ()),
    "eh_microgrid_staged": (C.GRID_ABSENT, (LOLE3,), (), ()),
    "eh_h2_hub": (C.GRID_CONNECTED, (_lost(H2),), (H2,), ()),
    "eh_h2_hub_staged": (C.GRID_CONNECTED, (_lost(H2),), (H2,), ()),
    "eh_ammonia_staged": (C.GRID_CONNECTED, (_lost(NH3),), (NH3,), (NO_ISLAND,)),
    "eh_concentrator_staged": (
        C.GRID_CONNECTED,
        (LOLE3, _lost(CONC)),
        (CONC,),
        (NO_ISLAND,),
    ),
    "eh_ipp_hybrid": (C.GRID_EXPORT, (EXPORTED,), (), (NO_TRANSFORMER,)),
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
    goal = C.Goal("capex", targets, products)
    design = C.design_version({"network": template}, C.UnitSet())
    figures = [
        C.Index(
            t.index,
            t.subject,
            t.unit,
            CALC,
            value=t.limit,
            low=t.limit,
            high=t.limit,
            period=p.name,
            product=t.product,
            draws=4000,
        )
        for t in targets
        for p in periods
    ]
    none = C.evaluated(design, site, goal, C.UnitSet(), 0.0, 0.0, figures)
    no_grid = grid == C.GRID_ABSENT
    poc = C.Check(
        "poc_voltage",
        "Voltage at the grid connection",
        C.DOES_NOT_APPLY if no_grid else "unknown",
        "",
        "campus study",
        CALC,
    )
    r = result(
        design=design,
        site=site,
        goal=goal,
        candidates=tuple(
            candidate(f"battery_{p.name}", "storage", stage=p.name) for p in periods
        ),
        baseline=C.Baseline(C.FIRST_DIMENSIONED, "what the site has", none),
        upgrade=C.Upgrade(none, (none,), (0,), C.NOT_NEEDED, of=5),
        compliance=C.Compliance(design.id, C.UnitSet(), "unknown", (poc,)),
    )
    assert through_json(r) == r
    assert r.upgrade.chosen.goal_state == C.REACHED
    assert len(figures) == len(targets) * (len(years) or 1)
