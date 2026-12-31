# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""A verdict on a plant of several units holds for both ends of how often they fail together (E4-56)."""

import dataclasses
import threading

import numpy as np
import pypsa
import pytest

from services.adequacy import eh_review, joint_ends, mc, range_certificate, range_text
from services.adequacy.copt import CoptUnit
from services.adequacy.eh_stages import FixedPlanSnapshot
from services.adequacy.link_supply import assemble_fleet, loop_scope, sampled_fleet

H = 8760


def _inputs(load, n=4, **kw):
    u = CoptUnit(
        name="plant",
        capacity_mw=10.0 * n,
        q=0.1,
        mttr_hours=50.0,
        shares=(1 / n,) * n,
        joint="mean",
        **kw,
    )
    return mc.MCInputs(
        units=(u,),
        residual=np.full(H, float(load)),
        weights=np.ones(H),
        periods=(("ALL", 0, H),),
        nyears=1.0,
    )


@pytest.mark.parametrize("load, bad", [(30.0, "high"), (40.0, "low")])
def test_the_bad_end_is_the_one_with_more_hours_short(load, bad):
    """With a spare unit joint failures cost hours; where all four are needed they bunch the outages."""
    inputs = _inputs(load)
    ends = joint_ends.plant_ends(inputs)["plant"]
    assert (ends.bad, ends.units) == (bad, 4)
    assert {ends.good, ends.bad} == {"low", "high"}
    good, mean, worst = (
        joint_ends._hours_short(
            inputs, joint_ends.fleet_with(inputs, {("plants", "plant"): e}).units
        )
        for e in (ends.good, "mean", ends.bad)
    )
    assert good < mean < worst


def _check(goal, inputs, average=False):
    ranged = joint_ends.ranged_plants([inputs])

    def at(ends):
        return mc.mc_adequacy(
            joint_ends.fleet_with(inputs, ends), draws=2000, seed=1, max_draws=2000
        )

    def goal_of(m):
        lo, hi = m["lole_ci"]
        verdict = "pass" if hi <= goal else "miss" if lo > goal else "not_confident"
        return {"verdict": verdict, "confident": verdict != "not_confident"}

    bad = {k: r.bad for k, (r, _key) in ranged.items()}
    return range_certificate.check(
        at(bad),
        at,
        ranged,
        alike={k: k for k in ranged},
        goal_of=goal_of,
        frozen=FixedPlanSnapshot(inputs),
        stop_event=threading.Event(),
        shown=at({}) if average else None,
    )


def test_reached_has_to_survive_the_bad_end():
    inputs = _inputs(30.0)
    ends = joint_ends.plant_ends(inputs)["plant"]
    low, high = (
        joint_ends._hours_short(
            inputs, joint_ends.fleet_with(inputs, {("plants", "plant"): e}).units
        )
        for e in (ends.good, ends.bad)
    )
    _m, goal, said = _check((low + high) / 2, inputs)
    assert goal["verdict"] == "not_confident"
    assert said["text"] == (
        "Reliability goal not decided. It depends on how often several units of “plant” fail at the same time: in the good case the goal "
        "is reached, in the bad case it is not reached. Plan spare supply on the site to settle it."
    )
    assert said["units"] == []
    metrics, goal, said = _check(high * 1.2, inputs)
    assert goal["verdict"] == "pass"
    assert said["text"] == (
        "Reliability goal reached even in the bad case. This rests on an assumption on how often several units of “plant” fail at the "
        "same time."
    )
    assert metrics["lole_ci"][0] < low + 20 and metrics["lole_ci"][1] > high - 20
    assert any(
        "emergency diesel engines" in x and "independently" in x for x in said["notes"]
    )
    assert _check(low * 0.8, inputs)[1]["verdict"] == "miss"


def test_the_hours_shown_are_the_averages_and_the_ends_decide():
    inputs = _inputs(30.0)
    ends = joint_ends.plant_ends(inputs)["plant"]
    low, mean, high = (
        joint_ends._hours_short(
            inputs, joint_ends.fleet_with(inputs, {("plants", "plant"): e}).units
        )
        for e in (ends.good, "mean", ends.bad)
    )
    between = (mean + high) / 2  # the average reaches this goal, the bad end does not
    plain = _check(between, inputs)
    metrics, goal, said = _check(between, inputs, average=True)
    assert goal["verdict"] == plain[1]["verdict"] == "not_confident"
    assert metrics["lole_hours"] == pytest.approx(mean, rel=0.05)
    assert plain[0]["lole_hours"] == pytest.approx(high, rel=0.05)
    assert metrics["lole_ci"][0] <= low <= high <= metrics["lole_ci"][1]
    assert said["average_case"]["lole_h_per_year"] == metrics["lole_hours"]
    # The caption names failure data as an assumption only where there is some.
    for units, named in (([], False), ([{"name": "gas"}], True)):
        read = eh_review._assumed({"assumed_ranges": {**said, "units": units}})
        assert read["average_h_per_year"] == metrics["lole_hours"]
        assert read["failure_data"] is named
    good, bad = (said[k]["lole_h_per_year"] for k in ("good_case", "bad_case"))
    assert said["figure"] == (
        f"{mean_words(metrics['lole_hours'])} h a year ({mean_words(good)} in the good case, "
        f"{mean_words(bad)} in the bad case)"
    )
    assert said["notes"][0] == (
        "Other figures of this study, such as the unserved energy, are for the average of the figures for failures of "
        "several units at the same time."
    )


mean_words = range_text._hours


def test_a_staged_plan_shows_the_averages_hours_in_each_period():
    def stages(*hours, verdict):
        rows = [
            {
                "period": str(p),
                "verdict": verdict,
                "lole_h_per_year": h,
                "lole_ci_h_per_year": [h - 1, h + 1],
            }
            for p, h in zip((2030, 2040), hours)
        ]
        return {"stages": rows, "worst_stage": rows[1]}

    judged = stages(5.0, 9.0, verdict="inconclusive")
    out = range_certificate._hours_of(judged, stages(3.0, 6.0, verdict="pass"))
    assert [s["lole_h_per_year"] for s in out["stages"]] == [3.0, 6.0]
    assert [s["lole_ci_h_per_year"] for s in out["stages"]] == [[2, 6], [5, 10]]
    assert {s["verdict"] for s in out["stages"]} == {"inconclusive"}
    assert out["worst_stage"] == out["stages"][1]
    assert range_certificate._hours_of({"verdict": "pass"}, None) == {"verdict": "pass"}
    # Nothing judged, no periods judged, or none shown: what was judged stands as it is.
    assert range_certificate._hours_of(None, judged) is None
    assert range_certificate._hours_of({"verdict": "pass"}, judged) == {
        "verdict": "pass"
    }
    assert range_certificate._hours_of(judged, {}) == judged


def test_the_average_shown_has_the_other_units_at_their_bad_end(monkeypatch):
    from services.adequacy import assumed_ranges
    from tests import test_adequacy_range_certificate as R

    span = assumed_ranges.Range(R.GOOD, R.BAD)
    monkeypatch.setattr(
        assumed_ranges,
        "CLASSES",
        {"wide": assumed_ranges.MachineClass("Wide", span, "p. 1", "p. 2")},
    )

    def average(**by_unit):
        n = R._hub(**by_unit)
        n.generators.loc["local0", ["outage_rate_value", "mttr_hours"]] = [0.1, 10.0]
        n.generators["p_nom_mod"] = 0.0
        n.generators.loc["local0", "p_nom_mod"] = 25.0
        if not by_unit:
            bad = [R.BAD.out, R.BAD.hours_to_repair]
            n.generators.loc["local1", ["outage_rate_value", "mttr_hours"]] = bad
        return R._certificate(n)["assumed_ranges"]["average_case"]["lole_h_per_year"]

    assert average(local1="wide") == pytest.approx(average()) and average() > 0


def test_the_study_shows_the_average_and_both_ends():
    from tests.test_adequacy_range_certificate import _certificate, _hub

    n = _hub()
    n.generators.loc["local0", ["outage_rate_value", "mttr_hours"]] = [0.1, 10.0]
    n.generators.loc["local1", "p_nom"] = 40.0  # two units out are a shortage
    n.generators.loc["local0", "outage_rate_basis"] = "FOR"
    plain = _certificate(n)
    n.generators["p_nom_mod"] = 0.0
    n.generators.loc["local0", "p_nom_mod"] = n.generators.at["local0", "p_nom"] / 4
    payload = _certificate(n)
    said = payload["assumed_ranges"]
    years = payload["horizon_years"]
    assert "assumed_ranges" not in plain
    assert payload["lole_h_per_horizon"] / years == pytest.approx(
        said["average_case"]["lole_h_per_year"]
    )
    # Worked out exactly the average lies between them; drawn, it can fall just outside.
    good, average, bad = (
        said[k]["lole_h_per_year"] for k in ("good_case", "average_case", "bad_case")
    )
    assert bad > good and average not in (good, bad)
    assert said["plants"] == [
        {"name": "local0", "units": 4, "good": "low", "bad": "high"}
    ]
    assert "_note" not in payload


def test_the_study_shows_the_averages_hours_in_each_period():
    """`_certify` puts the average's hours on every period; the bad end only decides (second pass of #3377)."""
    from tests.test_adequacy_range_certificate import _certificate, _hub

    n = _hub()
    n.generators.loc["local0", ["outage_rate_value", "mttr_hours"]] = [0.1, 10.0]
    n.generators.loc["local1", "p_nom"] = 40.0
    n.generators["p_nom_mod"] = 0.0
    n.generators.loc["local0", "p_nom_mod"] = n.generators.at["local0", "p_nom"] / 4
    n.investment_periods = [2030, 2040]
    n.investment_period_weightings["years"] = [10.0, 5.0]
    payload = _certificate(n)
    said, years = payload["assumed_ranges"], {"2030": 10.0, "2040": 5.0}
    shown = {str(s["period"]): s["lole_h_per_year"] for s in payload["stages"]}
    assert set(shown) == set(years)
    total = sum(years[p] * h for p, h in shown.items())
    week = 168.0 / H  # the horizon's hours are those of the modelled week
    assert total * week == pytest.approx(payload["lole_h_per_horizon"], rel=1e-6)
    assert total / 15.0 < 0.95 * said["bad_case"]["lole_h_per_year"]


def test_more_units_than_the_survey_knows_are_said():
    big = [{"name": "plant", "units": 12, "good": "low", "bad": "high"}]
    assert "The survey ends at 8 units" in range_text.plant_note(big)
    assert "The survey ends" not in range_text.plant_note([{**big[0], "units": 8}])


def _net(load):
    n = pypsa.Network()
    n.set_snapshots(range(24))
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=load)
    n.add(
        "Generator", "plant", bus="site", carrier="gas", p_nom=40.0, p_nom_mod=10.0, outage_rate_value=0.1,
        outage_rate_basis="FOR", mttr_hours=50.0,
    )  # fmt: skip
    return n


def test_a_loop_sizes_on_the_bad_end_and_says_so():
    n = _net(30.0)
    assert [u.joint for u in assemble_fleet(n, loop_scope(n)).units] == ["mean"]
    site = joint_ends.at_bad_ends(FixedPlanSnapshot(sampled_fleet(n)))
    assert [u.joint for u in site.mc_inputs.units] == ["high"]
    assert range_text.sizing_note(n, site) == (
        " For how often several units of “plant” fail at the same time, the bad case is used throughout."
    )


def test_a_plants_end_and_its_shared_outage_do_not_depend_on_their_order():
    from services.adequacy.common_cause import mc_inputs
    from services.adequacy.ram_inputs import parse_groups

    base = _inputs(30.0)
    other = dataclasses.replace(base.units[0], name="other", shares=(), joint="")
    base = dataclasses.replace(base, units=(*base.units, other))
    group = parse_groups(
        [
            {
                "name": "gas",
                "kind": "gas_supply",
                "members": ["plant", "other"],
                "beta": 0.3,
            }
        ]
    )
    ends = {(joint_ends.PLANTS, "plant"): "high"}
    first = joint_ends.fleet_with(mc_inputs(base, group), ends)
    last = mc_inputs(joint_ends.fleet_with(base, ends), group)
    assert first.units == last.units and first.common_cause == last.common_cause
    assert first.units[0].joint == "high" and first.units[0].q < 0.1


def test_the_study_changes_both_sides_of_its_grid_link():
    @dataclasses.dataclass(frozen=True)
    class Area:
        grid: object

    @dataclasses.dataclass(frozen=True)
    class Zonal:
        hub: object
        areas: tuple

    @dataclasses.dataclass
    class Frozen:
        mc_inputs: object
        zonal_inputs: object

    side = _inputs(30.0)
    frozen = joint_ends.frozen_with(
        Frozen(side, Zonal(side, (Area(side), Area(None)))),
        {("plants", "plant"): "high"},
    )
    found = [
        frozen.mc_inputs,
        frozen.zonal_inputs.hub,
        frozen.zonal_inputs.areas[0].grid,
    ]
    assert [x.units[0].joint for x in found] == ["high"] * 3
    assert frozen.zonal_inputs.areas[1].grid is None


def test_the_ends_of_units_of_half_a_megawatt_are_told_apart():
    """On a 1 MW table the two ends change places here."""
    inputs = _inputs(1.5)
    small = dataclasses.replace(inputs.units[0], capacity_mw=2.0)
    ends = joint_ends.plant_ends(dataclasses.replace(inputs, units=(small,)))
    assert ends["plant"].bad == "high"


def _with_store(site):
    fleet = dataclasses.replace(site.mc_inputs, storage=("a store",))
    return dataclasses.replace(site, mc_inputs=fleet)


def test_behind_a_store_the_loop_takes_the_end_that_is_worse_there():
    inputs = _inputs(30.0)
    hours = {"high": 5.0, "low": 7.0}
    ran = []

    def run(x):
        ran.append(x.mc_inputs.units[0].joint)
        return {"lole_hours": hours[ran[-1]]}

    bad = joint_ends.at_bad_ends(FixedPlanSnapshot(inputs))
    fleet, got = joint_ends.worse_end(bad, run)
    assert (ran, got["lole_hours"], fleet) == (["high"], 5.0, bad)
    ran.clear()
    stored = _with_store(bad)
    fleet, got = joint_ends.worse_end(stored, run)
    assert (ran, got["lole_hours"]) == (["high", "low"], 7.0)
    assert fleet.mc_inputs.units[0].joint == "low"
    hours["low"] = 5.0
    assert joint_ends.worse_end(stored, run)[0] is stored


@pytest.mark.parametrize(
    "bad, other, taken",
    [
        # Fewer hours at a miss or an open goal than at a "reached" by chance of the draws.
        ((2.9, "pass"), (2.8, "not_confident"), "low"),
        ((3.1, "miss"), (3.2, "not_confident"), "high"),
        ((2.0, "pass"), (2.1, "pass"), "low"),
        ((4.1, "miss"), (4.0, "miss"), "high"),
    ],
)
def test_a_plan_reaches_its_goal_only_at_both_ends(bad, other, taken):
    """Each end is drawn until it is decided, so their hours alone do not tell which one holds the plan back."""
    stored = _with_store(joint_ends.at_bad_ends(FixedPlanSnapshot(_inputs(30.0))))
    found = {"high": bad, "low": other}

    def run(x):
        hours, verdict = found[x.mc_inputs.units[0].joint]
        return {"lole_hours": hours, "goal": {"verdict": verdict}}

    fleet, got = joint_ends.worse_end(stored, run)
    assert fleet.mc_inputs.units[0].joint == taken
    assert (got["lole_hours"], got["goal"]["verdict"]) == found[taken]


def test_without_a_plant_of_several_units_one_run_is_enough():
    inputs = _inputs(30.0)
    single = dataclasses.replace(inputs.units[0], shares=(), joint="")
    ran = []
    joint_ends.worse_end(
        _with_store(FixedPlanSnapshot(dataclasses.replace(inputs, units=(single,)))),
        lambda x: ran.append(x) or {"lole_hours": 1.0},
    )
    assert len(ran) == 1


@pytest.mark.parametrize("study", ["cap loop", "margin loop", "check"])
def test_the_network_is_free_while_the_ends_are_tried(
    client, install_network, monkeypatch, study
):
    """Trying them out can take a while for large plants, and it needs only the drawn fleet."""
    from services.pypsa_service import PyPSAService
    from tests import test_adequacy_coupling_endpoint as cap
    from tests import test_adequacy_margin_loop as margin
    from tests import test_adequacy_mc_endpoint as check

    free = []

    def held(inputs, real=joint_ends.plant_ends):
        lock = PyPSAService.get_lock()

        def other():
            if got := lock.acquire(timeout=5):
                lock.release()
            free.append(got)

        t = threading.Thread(target=other)
        t.start()
        t.join()
        return real(inputs)

    monkeypatch.setattr(joint_ends, "plant_ends", held)
    if study == "check":
        n = check._ranged()
        n.generators.loc["g1", ["outage_rate_value", "mttr_hours"]] = [0.2, 4.0]
        n.generators["p_nom_mod"] = [30.0, 0.0]
        check._check(client, install_network, n)
    else:
        loop = cap if study == "cap loop" else margin
        n = loop._network()
        n.generators["p_nom_mod"] = [10.0, 0.0]
        loop._setup(client, install_network, n)
        body = {"target_lole_h": 2.0, "draws": 200, "max_solves": 2}
        r = client.post(loop.LOOP_URL, json=body)
        assert r.status_code == 200, r.text
        loop._poll(client, 300.0)
    assert free and all(free)


def test_the_tabs_run_draws_both_ends_of_a_plant_of_several_units(
    client, install_network, monkeypatch
):
    """Each case reads the network anew and takes the plant's end with it."""
    from services.adequacy import site_shortfall
    from tests import test_adequacy_mc_endpoint as check

    ends = set()

    def seen(frozen, *a, real=site_shortfall.draw, **kw):
        ends.update(u.joint for u in frozen.mc_inputs.units if u.shares)
        return real(frozen, *a, **kw)

    monkeypatch.setattr(site_shortfall, "draw", seen)
    n = check._ranged()
    n.generators.loc["g1", ["outage_rate_value", "mttr_hours"]] = [0.2, 4.0]
    n.generators["p_nom_mod"] = [30.0, 0.0]
    check._check(client, install_network, n)
    assert {"low", "high"} <= ends
