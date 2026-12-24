# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-40: which generators of a network can fail to start, and what the rare ones do to a result's upper end."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import rare_outages as ro
from services.adequacy import start_failures as sf
from services.adequacy import start_range, starts
from services.adequacy.joint_unit_failures import joint_shares
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import mc_adequacy, simulate
from services.adequacy.run_assumptions import start_rows
from tests.test_mc_set_starts import YEAR, _evening, _set, _site

HOURS = 48


def _net(
    sets=("one", "two"), *, load=6.0, mw=10.0, rate=0.05, carrier="diesel", **columns
):
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=HOURS, freq="h"))
    n.add("Bus", "site", carrier="AC")
    n.add("Load", "load", bus="site", p_set=load)
    for name in sets:
        n.add("Generator", name, bus="site", p_nom=mw, carrier=carrier)
    n.add("Generator", "sun", bus="site", p_nom=1.0, carrier="solar")
    n.generators["outage_rate_value"] = rate
    n.generators["outage_rate_basis"] = "FOR"
    n.generators["mttr_hours"] = 24.0
    for name, values in columns.items():
        n.generators[name] = pd.Series(values).reindex(n.generators.index)
    return n


def _names(fleet):
    return {fleet.units[i].name: p for i, p in fleet.starts.sets}


# ── which sets, and how often ───────────────────────────────────────────────


def test_every_generator_that_burns_a_fuel_has_to_start():
    fleet = sampled_fleet(_net())
    assert _names(fleet) == {"one": 0.0013, "two": 0.0013}
    worst = start_range.worst(fleet)
    assert _names(worst) == {"one": 0.0188, "two": 0.0188} and worst.starts.high is None
    assert [g.members for g in fleet.starts.groups] == [(0, 1)]
    assert sf.sets_of(_net()) == ["one", "two"]


def test_an_entered_value_counts_at_both_ends():
    n = _net(start_failure_rate={"one": 0.01})
    fleet = sampled_fleet(n)
    assert _names(fleet) == {"one": 0.01, "two": 0.0013}
    assert _names(start_range.worst(fleet)) == {"one": 0.01, "two": 0.0188}


@pytest.mark.parametrize("value", ["", None, float("nan"), "often", float("inf")])
def test_a_value_that_is_no_number_is_an_empty_one(value):
    n = _net()
    n.generators["start_failure_rate"] = pd.Series(
        {"one": value}, dtype=object
    ).reindex(n.generators.index)
    assert _names(sampled_fleet(n)) == {"one": 0.0013, "two": 0.0013}


def test_a_generator_of_another_kind_starts_where_the_user_says_so():
    n = _net(carrier="hydro", start_failure_rate={"two": 0.02})
    assert _names(sampled_fleet(n)) == {"two": 0.02} and sf.sets_of(n) == ["two"]
    assert sampled_fleet(_net(carrier="Fuel oil")).starts is not None


def test_sets_switched_off_give_the_same_draws_as_before():
    n = _net(start_failure_rate={"one": 0.0, "two": 0.0})
    off = sampled_fleet(n)
    assert off.starts is None and start_range.worst(off) is None and sf.sets_of(n) == []
    plain = sampled_fleet(_net(carrier="solar"))
    for a, b in zip(
        simulate(off, draws=400, seed=1), simulate(plain, draws=400, seed=1)
    ):
        assert np.array_equal(a, b)
    assert start_rows(n) == []


def test_a_set_without_a_single_outage_has_no_failed_starts():
    assert sampled_fleet(_net(rate=0.0)).starts is None


def test_sets_of_one_fuel_share_causes_and_others_do_not():
    n = _net(("one", "two", "turbine"))
    n.generators.loc["turbine", "carrier"] = "gas"
    assert [g.members for g in sampled_fleet(n).starts.groups] == [(0, 1)]
    n.generators.loc["one", "carrier"] = " Diesel "
    assert [g.members for g in sampled_fleet(n).starts.groups] == [(0, 1)]


def test_the_users_own_group_replaces_the_assumed_one():
    model = sampled_fleet(_net(("a", "b", "c", "d"))).starts
    three = sf.without_groups_of(model, {1})
    [group] = three.groups
    assert group.members == (0, 2, 3)
    assert group.starts == joint_shares(3, "start").of_one()
    assert three.high.groups[0].starts == joint_shares(3, "start", high=True).of_one()
    assert sf.without_groups_of(model, {0, 1, 2}).groups == ()
    assert sf.without_groups_of(model, set()) == model
    assert sf.without_groups_of(None, {1}) is None


def test_a_group_of_the_user_reaches_the_study():
    from services.adequacy import common_cause as cc
    from services.adequacy.ram_inputs import apply_to_fleet

    fleet = sampled_fleet(_net(("a", "b", "c")))
    group = cc.CommonCauseGroup("room", "gas_supply", ("a", "b"), 0.1)
    out, _block = apply_to_fleet(fleet, (group,))
    assert out.common_cause and out.starts.sets == fleet.starts.sets
    assert out.starts.groups == () and out.starts.high.groups == ()
    assert apply_to_fleet(fleet, ())[0].starts == fleet.starts


BAD = [-0.1, 1.0, 1.5]


@pytest.mark.parametrize("bad", BAD)
def test_a_chance_outside_0_to_1_is_refused(client, install_network, bad):
    n = _net(start_failure_rate={"one": 0.01})
    install_network(n)
    whole = {"component_class": "Generator", "names": ["one"]}
    edit = {"updates": {"start_failure_rate": bad}}
    r = client.patch("/api/network/_bulk", json={**whole, **edit})
    assert r.status_code == 422 and "chance per start" in r.text, r.text
    new = {"name": "x", "bus": "site", "carrier": "gas", "p_nom": 1.0}
    r = client.post("/api/network/generators", json={**new, "start_failure_rate": bad})
    assert r.status_code == 422 and "start_failure_rate" in r.text


def test_the_assumed_values_are_listed():
    chance, shared = start_rows(_net())
    assert "0.13 % per start; a pass must also hold at 1.88 %" in chance["shown"]
    assert (
        chance["field"] == "start_failure_rate" and "“one” and “two”" in chance["label"]
    )
    assert "of the failed starts" in shared["shown"]
    [only] = start_rows(_net(("one",)))
    assert only["field"] == "start_failure_rate"
    [left] = start_rows(_net(start_failure_rate={"one": 0.01, "two": 0.02}))
    assert left["key"].startswith("shared_failures")


def test_figures_of_diesels_used_for_another_fuel_are_called_that():
    assert not any("no figures" in r["reason"] for r in start_rows(_net()))
    many = [f"g{k}" for k in range(8)]
    for row in start_rows(_net(many, carrier="biomass")):
        assert (
            "no figures for biomass generators were found, so those of diesels are used"
            in row["reason"]
        )
        assert row["entity"].count(",") == 7 and "“g4” and 3 more" in row["label"]
        assert "sets" not in row["label"] + row["shown"] + row["reason"]


# ── the upper end ───────────────────────────────────────────────────────────


def _run(hub, areas, draws, seed=1):
    return mc_adequacy(hub, draws=draws, max_draws=draws, seed=seed)


def _with_line(site, draws, seed=1):
    return ro.with_rare_outages(
        _run(site, (), draws, seed), site, lambda a, b, d: _run(a, b, d, seed)
    )


def _trio(chance=0.0013):
    """Three sets, two of which carry the load; only a cause that takes two or all of them hurts."""
    units = [_set(x, 6.0, 0.02, 24.0) for x in "abc"]
    group = starts.Group(
        (0, 1, 2), starts=((2, 0.05), (3, 0.05)), running=((2, 0.03), (3, 0.01))
    )
    site = _site(units, _evening(7, 5.0), chance, weight=YEAR / 168, groups=[group])
    return replace(site, starts=replace(site.starts, high=site.starts))


def test_the_upper_end_covers_what_many_more_draws_find():
    site = _trio()
    few = _with_line(site, 500)
    [line] = [x for x in few["rare_outages"] if x["kind"] == start_range.STARTS]
    long, _ = simulate(site, draws=60000, seed=99)
    assert few["lole_ci"][1] > long.mean() + 2 * long.std() / 60000**0.5
    # And not by the crude bound, every hour of a draw that holds one.
    rough = start_range.line(site, few, None, least=ro.MIN_DRAWN, draws=500)
    assert line["upper_h_per_year"] < sum(rough.hours)


def test_a_result_at_the_worst_values_raises_only_the_upper_end():
    n = _net(load=16.0)
    fleet = sampled_fleet(n)
    own = _run(fleet, (), 2000)
    out = ro.with_rare_outages(own, fleet, _run)
    there = _run(start_range.worst(fleet), (), 2000)
    assert (
        out["lole_hours"] == own["lole_hours"]
        and out["lole_ci"][0] == own["lole_ci"][0]
    )
    assert out["worst_starts"]["lole_hours"] == there["lole_hours"]
    assert out["lole_ci"][1] >= there["lole_ci"][1]
    assert "1.88 % of the starts" in out["worst_starts"]["text"]


def test_a_stop_leaves_the_whole_range_open():
    from services.adequacy.mc import BatchStopped

    fleet = sampled_fleet(_net())
    own = _run(fleet, (), 200)

    def stopped(*_a):
        raise BatchStopped

    out = ro.with_rare_outages(own, fleet, stopped)
    assert out["lole_ci"][1] >= HOURS


def test_a_set_called_once_a_year():
    """GK A2: a backup set that hardly ever runs is missing for its repair with the chance of its start."""
    load = np.zeros(YEAR)
    load[4000:4100] = 5.0
    site = _site([_set("a", 10.0, 1e-9, 24.0)], load, 0.02)
    lole, _ = simulate(site, draws=20000, seed=1)
    lasts = 1 / (1 / 24)
    assert lole.mean() == pytest.approx(0.02 * lasts, rel=0.12)


@pytest.mark.parametrize("draws", [500, 4000])
def test_the_line_is_divided_by_one_less_than_the_factor(draws):
    """GK A2: a kind made twice as frequent adds itself once more to the run before, not half of it."""
    site = _trio(0.02)
    known = starts.settled(site)
    few = start_range.events(known)
    more, factor = start_range.raised(known, few)
    assert min(factor.values()) >= 1.0
    seen, _more, by, _draws = start_range._enough(known, few, draws)
    if seen:
        real = [factor[(e.group, e.alone, e.size, e.running)] for e in seen]
        assert by >= 1.0 / (min(real) - 1.0) - 1e-12 or len(seen) < len(few)


def test_the_raised_run_really_has_that_many_more():
    """The factor of each kind against the draws: starts that find a shared cause, per draw."""
    site = _trio(0.02)
    known = starts.settled(site)
    few = [e for e in start_range.events(known) if e.size == 3 and not e.running]
    more, factor = start_range.raised(known, few)
    [f] = factor.values()
    assert f > 1.5
    # One set carries the load, so an hour is short only when all three are out.
    was, _ = simulate(replace(site, starts=known.starts), draws=40000, seed=5)
    now, _ = simulate(replace(site, starts=more.starts), draws=20000, seed=6)
    own = replace(
        known.starts,
        groups=tuple(
            replace(g, starts=((2, dict(g.starts)[2]),)) for g in known.starts.groups
        ),
    )
    rest, _ = simulate(replace(site, starts=own), draws=40000, seed=7)
    adds = was.mean() - rest.mean()
    noise = 3 * np.hypot(was.std(), rest.std()) / 200
    grown = now.mean() - rest.mean()
    # At least ``1 - OVERLAP`` of what the factor says, or the line would be too low.
    assert grown > f * (adds - noise) * (1 - 2 * start_range.OVERLAP)
    assert grown < f * (adds + noise) * 1.2


def test_a_kind_at_the_cap_is_left_to_the_bound():
    """A set that fails to start every second time can't be made to fail twice as often."""
    units = [_set("a", 10.0, 0.6, 24.0)]
    site = _site(units, _evening(7), 0.45, weight=YEAR / 168)
    known = starts.settled(site)
    seen, *_ = start_range._enough(known, start_range.events(known), 10)
    assert seen == []


def test_sampled_weeks_beside_a_grid_measure_the_sets_like_a_site_without():
    """Two weeks that stand for a year, with and without the two-area engine and an idle grid."""
    from services.adequacy import mc_zonal

    units = [_set("a", 10.0, 0.05, 24.0), _set("b", 10.0, 0.05, 24.0)]
    site = _site(units, _evening(14), 0.02, weight=YEAR / 336, stretches=(0, 168))
    zonal = mc_zonal.settled(mc_zonal.ZonalInputs(hub=site, areas=()))
    assert zonal.hub.starts == starts.settled(site).starts
    one, _ = simulate(site, draws=3000, seed=2)
    blocks = mc_zonal.simulate_zonal_blocks(zonal, draws=3000, seed=2)
    assert np.array_equal(one, blocks["ALL"][0])


def test_the_way_on_names_only_what_can_decide_the_goal():
    below = start_range.unsure(500, 2000)
    assert "Raise the simulation runs per check, or enter the chance" in below
    at = start_range.unsure(2000, 2000)
    assert "2,000 runs, the most a study can make. Enter the chance" in at
    assert "Raise" not in at
    open_ = {"draws": 2000, "most": 2000}
    said = start_range.undecided_text(3.15, 1.95, 6.93, 3.0, **open_)
    assert "the goal of 3 h/yr lies between the lower and the upper end" in said
    assert "1.95 to 6.93 h/yr" in said and said.endswith("Plan more supply.")
    more = start_range.undecided_text(3.15, 1.95, 6.93, 3.0, draws=500, most=2000)
    assert more.endswith("Raise the simulation runs per check.")


def test_fewer_hours_at_the_worst_values_are_called_chance():
    assert "19 h/yr are expected" in start_range.worst_text(19.0, 3.0)
    said = start_range.worst_text(2.8, 3.1)
    assert (
        "make no difference that this simulation can show" in said and "2.8" not in said
    )


@pytest.mark.parametrize(
    "low, says", [(2.9, "make no difference"), (3.1, "That can't be right")]
)
def test_only_ranges_that_meet_are_called_chance(low, says):
    site = sampled_fleet(_net())

    def run(hours, ci):
        block = {"lole_hours": hours, "lole_ci": ci, "eue_ci": ci}
        return {
            **block,
            "by_period": {lab: dict(block) for lab, _s, _e in site.periods},
        }

    out = start_range.raised_by(run(3.5, [low, 4.0]), run(2.8, [2.6, 3.0]), site)
    assert says in out["worst_starts"]["text"]


def test_the_standing_note_does_not_call_shared_failures_independent():
    from services.adequacy import mc

    alone = sampled_fleet(_net(carrier="solar"))
    assert mc.mc_warning(alone) == mc.MC_WARNING_V1
    said = _run(sampled_fleet(_net()), (), 100)["warning"]
    assert "apart from the failures that units share, unit outages are drawn" in said
    assert "no common-mode" not in said


def test_without_sets_nothing_changes_with_or_without_the_module():
    fleet = sampled_fleet(_net(carrier="solar"))
    own = _run(fleet, (), 300, 7)
    assert "worst_starts" not in ro.with_rare_outages(own, fleet, _run)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_microgrids_upper_end_holds_against_a_long_run(seed):
    """GK A2: many more draws at the worst values, nothing made more frequent."""
    import tests.test_energy_hub_templates_e2e as e2e
    from project_templates import eh_templates

    fleet = sampled_fleet(e2e.build_for_solve(eh_templates, "eh_microgrid"))
    assert len(fleet.starts.sets) == 3

    def run(hub, areas, draws):
        return _run(hub, areas, draws, seed)

    res = ro.with_rare_outages(run(fleet, (), 500), fleet, run)
    long, _ = simulate(start_range.worst(fleet), draws=15000, seed=99)
    assert res["lole_ci"][1] > long.mean() + 2 * long.std() / 15000**0.5
    assert res["lole_ci"][1] < 5 * long.mean()


def test_a_pass_needs_the_goal_at_the_worst_values_too():
    from services.adequacy.lole_verdict import lole_verdict

    def ends(**worst):
        # The range is above the goal of 2 h; one more bad draw is not.
        return lole_verdict(
            0.5, (0.2, 2.5), 2.0, 0.1, 1000, 64000, worst_starts=worst or None
        )

    assert ends()["verdict"] == "pass"
    assert ends(lole_hours=1.0, event_h=0.1)["verdict"] == "pass"
    held = ends(lole_hours=2.2, event_h=0.1)
    assert held["verdict"] == "not_confident" and held["held_starts"] is True
    assert held["settle_draws"] is None and held["settle_reason"] == start_range.HELD
    # There a single draw weighs more, or nothing is known of it.
    assert ends(lole_hours=1.9, event_h=0.1)["verdict"] == "pass"
    assert ends(lole_hours=1.5, event_h=0.6)["verdict"] == "not_confident"
    assert ends(lole_hours=1.0, event_h=None)["verdict"] == "not_confident"


def test_a_loop_judges_its_plans_at_the_worst_values():
    """Or it would stop at a plan that the study then can't pass."""
    from services.adequacy.enough_draws import draw_plan, loop_seed

    fleet = sampled_fleet(_net(load=16.0))

    def judge(hub, areas, **kw):
        assert areas == ()
        return mc_adequacy(hub, **kw)

    out = draw_plan(judge, fleet, 1.0, first=500, seed=1)
    n = out["n_samples"]
    usual, worst = (
        mc_adequacy(x, draws=n, max_draws=n, seed=loop_seed(1))["lole_hours"]
        for x in (fleet, start_range.worst(fleet))
    )
    assert out["lole_hours"] == worst and out["goal"]["verdict"] == "miss"
    assert out["usual_starts"]["lole_hours"] == usual != worst
    own = sampled_fleet(_net(load=16.0, start_failure_rate={"one": 0.0, "two": 0.0}))
    assert "usual_starts" not in draw_plan(judge, own, 1.0, first=500, seed=1)


@pytest.mark.parametrize("battery", [False, True])
def test_what_the_draws_hold_no_longer_counts_as_too_rare(battery):
    """Five sets share causes that 2,000 draws hardly hold. The allowance for them stayed that high after 256,000
    draws, so that no loop could settle a plan at half its goal."""
    from services.adequacy.enough_draws import PlanDraws, draw_plan

    net = _net(tuple("abcde"), load=12.0, mw=5.0, rate=0.03)
    net.snapshot_weightings.loc[:] = YEAR / HOURS
    if battery:
        net.add("StorageUnit", "bat", bus="site", p_nom=2.0, max_hours=2.0)
    fleet = sampled_fleet(net)
    seen = []

    def judge(hub, areas, **kw):
        if isinstance(kw.get("until"), PlanDraws):
            seen.append(kw["until"])
        return mc_adequacy(hub, **kw)

    out = draw_plan(judge, fleet, 30.0, first=500, seed=1)
    assert out["goal"]["verdict"] == "pass" and out["n_samples"] <= 32_000
    [plan] = seen
    at_first = sum(plan._starts_line(None, None)[0].hours)
    left = sum(plan._starts_line(None, None, out["n_samples"])[0].hours)
    assert plan.line_h == left < 0.1 * at_first
    # A noisy run never puts back what the draws have settled.
    plan._sharp, plan._at = False, (2000, 14.0, 2.7, 0.0)
    plan._sharpen()
    assert plan.line_h <= left
    # And the goal it passes at does hold in many more draws.
    long = mc_adequacy(start_range.worst(fleet), draws=60_000, max_draws=60_000, seed=5)
    assert long["lole_ci"][1] < 30.0


def test_a_plan_exactly_at_the_goal_is_rarely_called_either_way():
    """GK A2: also where the allowance for rare failures shrinks with the draws. The draws are taken again and again
    from one long run whose mean is the goal. Allowed: 2.5 % each side, 4.9 % with the scatter of 400 plans."""
    from services.adequacy.enough_draws import PlanDraws

    net = _net(tuple("abcde"), load=12.0, mw=5.0, rate=0.03)
    net.snapshot_weightings.loc[:] = YEAR / HOURS
    worst = start_range.worst(sampled_fleet(net))
    pool, _ = simulate(worst, draws=200_000, seed=8)
    verdicts = {"pass": 0, "miss": 0, None: 0}
    allowed = []
    for seed in range(400):
        plan = PlanDraws(worst, pool.mean(), limit=32_000)
        lole = np.random.default_rng(seed).choice(pool, plan.limit)
        allowed.append(plan.line_h)
        next((k for k in plan.counts if plan(lole[:k])), None)
        verdicts[plan.verdict] += 1
        allowed[-1] -= plan.line_h
    assert max(allowed) > 0.0  # it did shrink
    assert verdicts["pass"] <= 0.049 * 400 and verdicts["miss"] <= 0.049 * 400


def test_a_plant_of_more_sets_than_the_source_has_says_so():
    said = "the source ends at eight units; above that, its largest event takes the whole plant"
    assert said in str(start_rows(_net(tuple("abcdefghi"))))
    assert said not in str(start_rows(_net(tuple("abcdefgh"))))


def _behind_a_grid(grid_rate):
    """Two sets that start only while the import is short, so the grid says how often."""
    from services.adequacy import mc_zonal

    H = 24 * 60  # noqa: N806
    poc = _set("link:poc", 10.0)
    hub = _site(
        [poc, _set("a", 10.0, 0.05, 24.0), _set("b", 10.0, 0.05, 24.0)],
        np.full(H, 10.0),
        [None, 0.05, 0.05],
    )
    grid = _site([_set("grid", 20.0, grid_rate, 24.0)], np.full(H, 5.0), [None])
    area = mc_zonal.GridArea(
        grid=grid,
        import_idx=(0,),
        firm_import_mw=np.zeros(H),
        delivery_ratio=np.ones(H),
        common_mode=(mc_zonal.CommonMode("poc", 1e-4, 24.0, 0),),
    )
    return hub, area


def _own_rate(hub, area):
    from services.adequacy import mc_zonal

    out = mc_zonal.settled(mc_zonal.ZonalInputs(hub=hub, areas=(area,))).hub
    return out.units[1].q


def test_each_grid_is_measured_as_itself(monkeypatch):
    from services.adequacy import mc_zonal

    # As if every new area got the address of one that is gone.
    monkeypatch.setattr(mc_zonal, "id", lambda _x: 1, raising=False)
    hub, _ = _behind_a_grid(0.0)
    got = [_own_rate(hub, _behind_a_grid(q)[1]) for q in (0.5, 0.3, 0.1, 0.05, 0.02)]
    alone = []
    for q in (0.5, 0.3, 0.1, 0.05, 0.02):
        fresh_hub, area = _behind_a_grid(q)
        alone.append(_own_rate(fresh_hub, area))
    assert got == alone and got == sorted(got) and got[0] < got[-1]


@pytest.mark.parametrize("where", ["grid", "common_mode"])
def test_the_sets_are_measured_without_the_outage_that_a_run_brings_about(where):
    hub, area = _behind_a_grid(0.001)
    marked = ro._with_certain(hub, (area,), (where, 0, 0))[1][0]
    want = _own_rate(hub, area)
    assert _own_rate(_behind_a_grid(0.001)[0], marked) == want
    assert len(hub.starts.measured) == 1
    _own_rate(hub, marked)
    assert len(hub.starts.measured) == 1  # the same grid: not measured again


def test_a_shared_cause_that_a_run_brings_about_is_not_measured_either():
    from services.adequacy import mc

    n = _net()
    n.add("Generator", "wind", bus="site", p_nom=1.0, carrier="onwind")
    n.generators.loc["wind", ["outage_rate_value", "mttr_hours"]] = 0.05, 24.0
    fleet = sampled_fleet(n)
    event = SimpleNamespace(
        name="fire", q=0.01, mttr_hours=24.0, members=(0, 1)
    )  # fmt: skip
    plain = replace(fleet, common_cause=(event,))
    marked = replace(plain, common_cause=(mc.with_certain_outage(event),))
    marked = replace(marked, starts=replace(fleet.starts, measured={}))
    assert starts.settled(marked).units[0].q == starts.settled(plain).units[0].q
