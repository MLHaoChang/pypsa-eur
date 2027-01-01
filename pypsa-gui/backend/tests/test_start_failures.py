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
from services.adequacy import range_text, start_range, starts
from services.adequacy.enough_draws import draw_plan
from services.adequacy.joint_unit_failures import joint_shares
from services.adequacy.link_supply import sampled_fleet
from services.adequacy.mc import BatchStopped, mc_adequacy, simulate
from services.adequacy.range_certificate import network_at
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
    assert _names(fleet) == {"one": 0.0094, "two": 0.0094}
    worst = start_range.worst(fleet)
    assert _names(worst) == {"one": 0.0188, "two": 0.0188} and worst.starts.high is None
    assert [g.members for g in fleet.starts.groups] == [(0, 1)]
    assert sf.sets_of(_net()) == ["one", "two"]


def test_an_entered_value_counts_at_both_ends():
    n = _net(start_failure_rate={"one": 0.01})
    fleet = sampled_fleet(n)
    assert _names(fleet) == {"one": 0.01, "two": 0.0094}
    assert _names(start_range.worst(fleet)) == {"one": 0.01, "two": 0.0188}


@pytest.mark.parametrize(
    "value", ["", None, float("nan"), "often", float("inf"), [0.1], 10**400]
)
def test_a_value_that_is_no_number_is_an_empty_one(value):
    n = _net()
    n.generators["start_failure_rate"] = pd.Series(
        {"one": value}, dtype=object
    ).reindex(n.generators.index)
    assert _names(sampled_fleet(n)) == {"one": 0.0094, "two": 0.0094}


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


def _an_hour_a_day(rate, **columns):
    """One diesel, 6 MW for one hour a day: the hours short in a year."""
    n = _net(("one",), load=0.0, rate=rate, **columns)
    n.remove("Generator", "sun")
    n.loads_t.p_set["load"] = [6.0 if h % 24 == 12 else 0.0 for h in range(HOURS)]
    fleet = replace(sampled_fleet(n), weights=np.full(HOURS, YEAR / HOURS))
    return mc_adequacy(fleet, draws=20_000, max_draws=20_000, seed=1)["lole_hours"]


@pytest.mark.parametrize("rate", [0.0, 1e-6])
def test_a_set_that_never_fails_while_it_runs_fails_to_start_all_the_same(rate):
    """5 % of 365 calls, and 37.3 h away from the next ones (GK A2)."""
    fleet = sampled_fleet(_net(("one",), rate=rate, start_failure_rate={"one": 0.05}))
    assert _names(fleet) == {"one": 0.05}
    hours = _an_hour_a_day(rate, start_failure_rate={"one": 0.05})
    assert hours == pytest.approx(25.2, abs=2.5)
    assert _an_hour_a_day(rate, start_failure_rate={"one": 0.0}) < 0.1


@pytest.mark.parametrize("rate", [0.0, 0.05])
@pytest.mark.parametrize("hours", [float("nan"), 0.0])
def test_an_outage_rate_without_a_repair_time_still_gives_a_figure(rate, hours):
    """The failed starts then take the time of the assumed data (GK A2)."""
    n = _net(("one",), load=0.0, rate=rate, start_failure_rate={"one": 0.05})
    n.loads_t.p_set["load"] = [6.0 if h % 24 == 12 else 0.0 for h in range(HOURS)]
    n.generators["mttr_hours"] = hours
    fleet = sampled_fleet(n)
    assert fleet.starts.repair == (sf.START_REPAIR_HOURS,)
    got = mc_adequacy(fleet, draws=2_000, max_draws=2_000, seed=1)
    assert np.isfinite(got["lole_hours"]) and got["lole_hours"] > 0


def test_a_profile_that_holds_the_outages_leaves_the_failed_starts():
    n = _net(p_max_pu_includes_outages={"one": True, "two": True})
    n.generators_t.p_max_pu["one"] = [0.9] * HOURS
    assert _names(sampled_fleet(n)) == {"one": 0.0094, "two": 0.0094}
    assert sf.sets_of(n) == ["one", "two"]


def test_the_assumed_chance_holds_at_an_outage_rate_of_zero_too():
    n = _net(rate=0.0)
    fleet = sampled_fleet(n)
    assert _names(fleet) == {"one": 0.0094, "two": 0.0094}
    assert sf.sets_of(n) == ["one", "two"]
    (group,) = fleet.starts.groups
    assert group.starts and not group.running and group.spared == (0, 1)
    assert start_range.events(starts.settled(fleet))


def test_only_the_sets_that_fail_while_running_share_that():
    n = _net(("a", "b", "c"))
    n.generators.loc["b", "outage_rate_value"] = 0.0
    fleet = sampled_fleet(n)
    (group,) = fleet.starts.groups
    assert group.members == (0, 1, 2) and group.failing == (0, 2)
    assert {k for k, _x in group.running} == {2} and group.starts
    struck, count = np.zeros(3), starts.Run.count

    def seen(self, h, *a):
        struck[:] += self.hit.sum(axis=1)
        return count(self, h, *a)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(starts.Run, "count", seen)
        settled = starts.settled(fleet)
    assert struck[1] == 0 and struck[0] > 0 and struck[2] > 0
    going = [e for e in start_range.events(settled) if e.running]
    each = starts.settled(sampled_fleet(_net(("a", "c"))))
    both = [e for e in start_range.events(each) if e.running]
    assert going[0].per_draw == pytest.approx(both[0].per_draw, rel=0.02)


def test_a_set_that_a_case_says_never_fails_does_not_fail_to_start_either():
    """The assumed data's best case (``network_at``): not the same as a rate of 0 % that somebody entered."""
    n = _net(start_failure_rate={"one": 0.05})
    case = network_at(n, {("generators", "one"): None})
    assert _names(sampled_fleet(case)) == {"two": sf.START_FAILURE}
    assert sf.sets_of(case) == ["two"]


@pytest.mark.parametrize(
    "carrier, park", [("solar", "solar_park"), ("onwind", "wind_farm")]
)
@pytest.mark.parametrize("mw", [0.05, 20.0])
def test_a_park_has_nothing_to_start(carrier, park, mw):
    """Also one of several machines, on which the study broke off (GK A2). The result says so."""
    n = _net(start_failure_rate={"sun": 0.01}, outage_range={"sun": park})
    n.generators.loc["sun", ["carrier", "p_nom"]] = [carrier, mw]
    n.generators.loc["sun", "outage_rate_basis"] = None
    n.generators.loc["sun", ["outage_rate_value", "mttr_hours"]] = np.nan
    fleet = sampled_fleet(n)
    (sun,) = [u for u in fleet.units if u.name == "sun"]
    assert (sun.machines > 1) == (mw > 1)
    assert "sun" not in _names(fleet) and sf.sets_of(n) == ["one", "two"]
    assert mc_adequacy(fleet, draws=200, max_draws=200, seed=1)["n_samples"] == 200
    said = " ".join(range_text.not_counted(n))
    assert (
        "a start entered on “sun” is not counted: solar and wind have nothing" in said
    )
    n.generators["start_failure_rate"] = np.nan
    assert "nothing to start" not in " ".join(range_text.not_counted(n))


def test_a_period_asks_for_as_many_draws_as_the_whole_plan():
    """Never for fewer than were made (GK A2)."""
    fleet = sampled_fleet(_net())
    model = starts.settled(fleet)
    few = start_range.rare(start_range.events(model), 4_000, 30)
    line = start_range.crude(model, few, store=False, draws=4_000, least=30)
    row = {"years": 1.0}
    per = ro._stage_line(line, 0, row, {"n_samples": 4_000})
    assert per["draws_needed"] == line.draws_needed > 4_000
    none = start_range.unknown(fleet)
    assert ro._stage_line(none, 0, row, {"n_samples": 1})["draws_needed"] == 10**9


def test_sets_of_one_fuel_share_causes_and_others_do_not():
    n = _net(("one", "two", "turbine"))
    n.generators.loc["turbine", "carrier"] = "gas"
    assert [g.members for g in sampled_fleet(n).starts.groups] == [(0, 1)]
    n.generators.loc["one", "carrier"] = " Diesel "
    assert [g.members for g in sampled_fleet(n).starts.groups] == [(0, 1)]


def test_the_users_own_group_replaces_the_assumed_one():
    fleet = sampled_fleet(_net(("a", "b", "c", "d")))
    three = sf.without_groups_of(fleet, {1}).starts
    [group] = three.groups
    assert group.members == (0, 2, 3)
    assert group.starts == joint_shares(3, "start").of_one()
    assert three.high.groups[0].starts == joint_shares(3, "start", high=True).of_one()
    assert sf.without_groups_of(fleet, {0, 1, 2}).starts.groups == ()
    assert sf.without_groups_of(fleet, set()).starts == fleet.starts
    off = sampled_fleet(_net(carrier="solar"))
    assert sf.without_groups_of(off, {1}) is off


# ── plants of several units (E4-56) ─────────────────────────────────────────


def _plants(sizes, **kw):
    """``sizes``: MW of one unit per generator, each of 12 MW in all; 0 for one unit."""
    n = _net(tuple(sizes), mw=12.0, **kw)
    n.generators["p_nom_mod"] = pd.Series(sizes).reindex(n.generators.index).fillna(0.0)
    return n


def test_each_unit_of_a_plant_has_to_start_by_itself():
    fleet = sampled_fleet(_plants({"plant": 4.0}))
    assert [i for i, _p in fleet.starts.sets] == [0, 0, 0]
    assert fleet.starts.unit == fleet.starts.high.unit == (0, 1, 2)
    [group] = fleet.starts.groups
    # Its failures while running take several units already (E4-56): once, not twice.
    assert group.starts == joint_shares(3, "start").of_one() and group.running == ()
    assert fleet.units[0].joint == "mean"


def test_a_plant_beside_another_generator_shares_its_causes_with_it():
    fleet = sampled_fleet(_plants({"plant": 6.0, "one": 0.0}))
    assert [i for i, _p in fleet.starts.sets] == [0, 0, 1]
    [group] = fleet.starts.groups
    assert group.running == joint_shares(3, "run").of_one()
    assert fleet.units[0].joint == ""
    # A group of the user for the plant's row leaves its own units theirs.
    own = sf.without_groups_of(fleet, {0})
    [group] = own.starts.groups
    assert group.members == (0, 1) and group.running == ()
    assert own.units[0].joint == "mean"


@pytest.mark.parametrize("load", [3.0, 11.0])
def test_a_plant_is_as_good_as_the_same_units_in_rows_of_their_own(load):
    """The same three machines, entered as one generator or as three."""
    n = _plants({"plant": 4.0}, load=load, rate=0.1)
    rows = _net(("a", "b", "c"), mw=4.0, load=load, rate=0.1)
    hours = []
    for net in (n, rows):
        fleet = start_range.worst(sampled_fleet(net))
        if net is n:
            # The rows' group is at its high shares here, so the plant's own chain too.
            fleet = replace(fleet, units=(replace(fleet.units[0], joint="high"), *fleet.units[1:]))  # fmt: skip
        lole, _ = simulate(fleet, draws=40_000, seed=3)
        hours.append((lole.mean(), lole.std() / 200.0))
    (a, da), (b, db) = hours
    assert abs(a - b) < 4 * (da**2 + db**2) ** 0.5, hours


def test_a_plants_units_have_their_failed_starts_on_top_of_the_stated_rate():
    n = _plants({"plant": 4.0}, load=11.0, rate=0.1)
    fleet = start_range.worst(sampled_fleet(n))
    seen: dict = {}
    from services.adequacy import mc

    mc._run_blocks(
        starts.settled(fleet), draws=20_000, seed=5, starts_seen=seen
    )  # fmt: skip
    kept = seen["kept"] / seen["hours"]
    assert (seen["down"] / seen["hours"] - kept).mean() == pytest.approx(0.1, abs=0.004)
    assert (kept > 0.0).all()


def test_a_unit_of_a_plant_that_stands_still_can_fail_to_start():
    """Three units, one of which carries the night and all three the evening."""
    n = _plants({"plant": 4.0}, rate=0.02, start_failure_rate={"plant": 0.2})
    evening = (np.arange(HOURS) % 24 >= 18) & (np.arange(HOURS) % 24 < 21)
    n.loads_t.p_set["load"] = np.where(evening, 11.0, 3.0)
    n.generators.loc["sun", "p_nom"] = 0.0
    called = simulate(sampled_fleet(n), draws=4000, seed=1)[0].mean()
    n.generators["start_failure_rate"] = 0.0
    assert called > simulate(sampled_fleet(n), draws=4000, seed=1)[0].mean() > 0.0


def test_a_fleet_at_other_ends_is_measured_again():
    """What a set loses to its other outages at the bad end is no figure for the good one."""
    from services.adequacy.assumed_ranges import End
    from services.adequacy.range_certificate import network_at

    n = _net(("one",), rate=0.1)
    assert starts.settled(sampled_fleet(n)).units[0].q > 0.05
    good = sampled_fleet(network_at(n, {("generators", "one"): End(0.01, 5.0)}))
    assert good.units[0].q < 1e-4
    assert starts.settled(good).units[0].q <= good.units[0].q
    worst = start_range.worst(good)
    assert starts.settled(worst).units[0].q <= good.units[0].q


def test_a_failed_start_of_assumed_data_has_the_shorter_repair_time():
    """GK A2: 37.3 h, or the set's own hours at that end; hours the user entered count for both."""
    from services.adequacy import assumed_ranges as ar
    from services.adequacy.range_certificate import network_at

    n = _net(("one",))
    assert starts.repair_hours(sampled_fleet(n)) == [24.0]
    n.generators.loc["one", "mttr_hours"] = 478.0
    assert starts.repair_hours(sampled_fleet(n)) == [478.0]
    n.generators.loc["one", ["outage_rate_value", "mttr_hours"]] = float("nan")
    n.generators["outage_rate_basis"] = None
    n.generators[ar.CLASS_COL] = pd.Series({"one": "diesel_engine"}).reindex(
        n.generators.index
    )
    ends = ar.CLASSES["diesel_engine"].range
    for end, hours in ((ends.good, ends.good.hours_to_repair), (ends.bad, 37.3)):
        case = sampled_fleet(network_at(n, {("generators", "one"): end}))
        assert starts.repair_hours(case) == [hours]
        assert case.units[0].mttr_hours == end.hours_to_repair
    assert starts.repair_hours(sampled_fleet(n)) == [37.3]
    n.generators.loc["one", ar.CLASS_COL] = ar.OWN
    for cols, values in ((ar.GOOD_COLS, (1.0, 30.0)), (ar.BAD_COLS, (2.0, 90.0))):
        for col, x in zip(cols, values):
            n.generators[col] = pd.Series({"one": x}).reindex(n.generators.index)
    case = sampled_fleet(network_at(n, {("generators", "one"): ar.End(2.0, 90.0)}))
    assert starts.repair_hours(case) == [90.0] == starts.repair_hours(sampled_fleet(n))


def test_the_assumptions_count_a_plants_units():
    [chance, shared] = start_rows(_plants({"plant": 4.0}))
    ends = [
        100 * sum(x for _k, x in joint_shares(3, "start", high=high).of_one())
        for high in (False, True)
    ]
    assert f"{ends[0]:.2f} %" in shared["shown"] and "its 3 units" in shared["shown"]
    assert f"{ends[1]:.2f} %" in shared["shown"] and "running" not in shared["shown"]
    assert [r["key"] for r in start_rows(_plants({"plant": 0.0}))] == [chance["key"]]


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


@pytest.mark.parametrize("bad", BAD)
def test_a_study_refuses_such_a_chance_from_a_file(bad):
    """The form refuses it; an uploaded network can carry it. Below 0 the unit counted as never failing to start."""
    from services.adequacy.occurrence import OutageRateError

    with pytest.raises(OutageRateError, match="“one”") as said:
        sampled_fleet(_net(start_failure_rate={"one": bad, "two": 0.02}))
    assert f"“one” ({100 * bad:g} %)." in str(said.value) and "“two”" not in str(
        said.value
    )


def test_the_refusal_is_in_percent_and_names_five_generators():
    """The field is in percent: with "below 1" a reader would type 0.5 and get 0.5 %."""
    from services.adequacy.occurrence import OutageRateError

    sets = tuple(f"g{i}" for i in range(7))
    with pytest.raises(OutageRateError) as said:
        sampled_fleet(_net(sets, start_failure_rate=dict.fromkeys(sets, -0.1)))
    named = ", ".join(f"“g{i}” (-10 %)" for i in range(5))
    assert str(said.value) == (
        "The chance to fail at a start must be at least 0 % and below 100 %. "
        f"It isn't on: {named} and 2 more. Correct the value, or clear it so that the assumed one applies."
    )


def test_the_first_chance_entered_on_the_form_is_kept(client, install_network):
    """The row "Chance to fail at a start" opens this field; the network has no such column yet."""
    live = install_network(_net())
    assert "start_failure_rate" not in live.generators.columns
    [one] = [
        g for g in client.get("/api/network/generators").json() if g["name"] == "one"
    ]
    r = client.put(
        "/api/network/generators/one", json={**one, "start_failure_rate": 0.02}
    )
    assert r.status_code == 200, r.text
    assert live.generators.at["one", "start_failure_rate"] == 0.02
    assert pd.isna(live.generators.at["two", "start_failure_rate"])


def test_the_assumed_values_are_listed():
    chance, shared = start_rows(_net())
    assert "0.94 % per start; a pass must also hold at 1.88 %" in chance["shown"]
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


def _both(site, target=None, *, first=500, seed=1, simulate=None, **kw):
    """The study's own way: the figures at the assumed chance, judged at both."""
    return draw_plan(
        simulate or (lambda hub, _areas, **sampling: mc_adequacy(hub, **sampling)),
        site, target, first=first, seed=seed, worst_starts=True, **kw)  # fmt: skip


def _with_line(site, draws, seed=1):
    return ro.with_rare_outages(
        _run(site, (), draws, seed), site, lambda a, b, d: _run(a, b, d, seed)
    )


def _trio(chance=0.0094):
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
    usual = replace(fleet, starts=replace(fleet.starts, high=None))
    out, own, there = (_both(x) for x in (fleet, usual, start_range.worst(fleet)))
    assert (
        out["lole_hours"] == own["lole_hours"]
        and out["lole_ci"][0] == own["lole_ci"][0]
    )
    assert "worst_starts" not in own
    assert out["worst_starts"]["lole_hours"] == there["lole_hours"]
    assert out["lole_ci"][1] >= there["lole_ci"][1]
    assert "1.88 % of the starts" in out["worst_starts"]["text"]


def test_a_stop_before_the_worst_values_were_simulated_gives_no_verdict():
    from services.adequacy.lole_verdict import STARTS_MISSING, undecided_text

    fleet = sampled_fleet(_net(load=16.0))

    def judge(hub, _areas, **kw):
        if hub.starts == fleet.starts.high:
            raise BatchStopped
        return mc_adequacy(hub, **kw)

    out = _both(fleet, 40.0, simulate=judge)
    assert out["goal"]["verdict"] == "not_confident" and out["goal"]["stopped"]
    assert undecided_text(out, 40.0, 1.0) == (
        f"Reliability goal not decided: {STARTS_MISSING}. Run the study again to the end."
    )
    out = _both(fleet, simulate=judge)
    assert out["stopped"] is True and out["precise"] is False
    # Missed already at the assumed chance: the worst one can't change that.
    assert _both(fleet, 0.01, simulate=judge)["goal"]["verdict"] == "miss"


def test_a_measurement_that_is_stopped_leaves_the_whole_range_open():
    import threading

    fleet = sampled_fleet(_net())
    own = _run(fleet, (), 200)
    stop = threading.Event()
    stop.set()
    fresh = replace(fleet, starts=replace(fleet.starts, measured={}))
    out = ro.with_rare_outages(own, fresh, _run, stop_event=stop)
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


def test_fewer_hours_at_the_worst_values_are_called_chance():
    for worst, usual in ((2.8, 3.1), (3.101, 3.1)):
        said = start_range.worst_text(
            {"lole_h_per_year": worst, "usual_h_per_year": usual}
        )
        assert "make no difference that this simulation can show" in said
        assert "2.8" not in said and "3.1" not in said


@pytest.mark.parametrize(
    "staged, bad_case, start",
    [
        (False, False, "Generators"),
        (True, False, "Over all periods together, generators"),
        (False, True, "In the bad case of the failure data, generators"),
        (
            True,
            True,
            "Over all periods together and in the bad case of the failure data, generators",
        ),
    ],
)
def test_the_hours_at_the_worst_values_stand_beside_their_own_kind(
    staged, bad_case, start
):
    """UX (68): "23 h/yr are expected" stood beside the good case's 2 h, or one period's hours."""
    worst = {"lole_h_per_year": 23.02, "usual_h_per_year": 17.92, "staged": staged}
    assert start_range.worst_text(worst, bad_case=bad_case) == (
        f"{start} that fail to start as often as the worst ones measured (1.88 % of the starts) raise the shortfall "
        "from 17.9 to 23 h/yr. The upper end of the range covers that."
    )
    res = {"worst_starts": {**worst, "text": "old"}}
    assert start_range.in_bad_case(res)["worst_starts"]["text"].startswith(
        "Over all periods together and in the bad case" if staged else "In the bad case"
    )
    assert res["worst_starts"]["text"] == "old" and start_range.in_bad_case({}) == {}


@pytest.mark.parametrize(
    "drawn, need, says",
    [
        (500, 6000, "Run the study again to the end: at least 6,000 draws can settle"),
        (64_000, 27_047, "More draws don't settle it. Enter the chance your generator"),
        (6000, 6000, "More draws don't settle it. Enter the chance your generators ha"),
        (64_000, 82_380, "it would take 82,380, and the limit is 64,000"),
    ],
)
def test_more_draws_are_only_advised_where_the_run_holds_fewer(drawn, need, says):
    line = {"kind": start_range.STARTS, "name": start_range.NAME, "draws_needed": need}
    text = ro.rare_text([{**line, "upper_h_per_year": 0.2}], drawn, 64_000)
    assert says in text and ("Run the study again" in text) == (drawn < need <= 64_000)


@pytest.mark.parametrize(
    "low, says", [(2.9, "make no difference"), (3.1, "That can't be right")]
)
def test_only_ranges_that_meet_are_called_chance(low, says):
    site = sampled_fleet(_net())

    def run(hours, ci):
        block = {"lole_hours": hours, "lole_ci": ci, "eue_mwh": hours, "eue_ci": ci}
        return {
            **block,
            "by_period": {lab: dict(block) for lab, _s, _e in site.periods},
        }

    out = start_range.raised_by(run(3.5, [low, 4.0]), run(2.8, [2.6, 3.0]), site)
    assert says in out["worst_starts"]["text"]


def test_more_hours_with_less_energy_by_chance_keep_each_range_the_right_way_round():
    """The upper end of each figure comes from its own comparison, not from the hours'."""
    site = sampled_fleet(_net())

    def run(hours, mwh):
        block = {
            "lole_hours": hours, "lole_ci": [hours - 1.0, hours + 1.0],
            "eue_mwh": mwh, "eue_ci": [mwh - 5.0, mwh + 5.0],
        }  # fmt: skip
        periods = {lab: dict(block) for lab, _s, _e in site.periods}
        return {**block, "by_period": periods}

    out = start_range.raised_by(run(20.0, 60.0), run(20.5, 40.0), site)
    for block in (out, *out["by_period"].values()):
        assert block["lole_ci"] == [19.0, 21.5]
        assert block["eue_ci"] == [55.0, 65.0]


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
    assert "worst_starts" not in _both(fleet)
    assert start_range.worst(fleet) is None and "fleet_notes" not in own


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_microgrids_upper_end_holds_against_a_long_run(seed):
    """GK A2: many more draws at the worst values, nothing made more frequent."""
    import tests.test_energy_hub_templates_e2e as e2e
    from project_templates import eh_templates

    fleet = sampled_fleet(e2e.build_for_solve(eh_templates, "eh_microgrid"))
    assert len(fleet.starts.sets) == 3

    res = _both(fleet, seed=seed, limit=8000, cov_target=0.0)
    # The draws settle what they hold, so the range ends near the true value: the
    # long run has to be long enough to tell it (10.20 h in 192,000 draws).
    long, _ = simulate(start_range.worst(fleet), draws=60000, seed=99)
    assert res["lole_ci"][1] > long.mean()
    assert res["lole_ci"][1] < 5 * long.mean()


def _goal(verdict, hours, ci, **more):
    base = {
        "verdict": verdict, "confident": verdict == "pass", "range_h": ci, "event_h": 0.1,
        "settle_draws": 900 if verdict == "not_confident" else None, "settle_reason": None, "limit_draws": 9000,
    }  # fmt: skip
    return {"lole_hours": hours, "n_samples": 500, "goal": base | more}


@pytest.mark.parametrize(
    "usual, worst, verdict, held",
    [
        (("pass", 1.0, [0.8, 1.2]), ("pass", 1.4, [1.1, 1.9]), "pass", False),
        (("pass", 1.0, [0.8, 1.2]), ("miss", 2.6, [2.2, None]), "not_confident", True),
        (("pass", 1.0, [0.8, 1.2]), ("not_confident", 1.9, [1.5, 2.3]), "not_confident", True),
        # Fewer hours at the worst values are chance, so the usual draws count as well ...
        (("not_confident", 1.9, [1.5, 2.3]), ("pass", 1.8, [1.5, 1.9]), "not_confident", False),
        # ... else no more hours are possible at the assumed chance than at the worst.
        (("not_confident", 1.5, [1.4, 2.3]), ("pass", 1.7, [1.6, 1.9]), "pass", False),
        (("not_confident", 1.5, [1.4, 3.3]), ("not_confident", 1.9, [1.8, 2.1]), "not_confident", False),
        # The worst rules a pass out, so the reason isn't what the usual result still lacks.
        (("not_confident", 1.9, [1.5, 2.3]), ("miss", 2.6, [2.2, None]), "not_confident", True),
        (("miss", 2.6, [2.2, None]), ("miss", 3.6, [3.2, None]), "miss", False),
    ],
)  # fmt: skip
def test_a_pass_needs_the_goal_at_the_worst_values_too(usual, worst, verdict, held):
    from services.adequacy.enough_draws import _of_worst_starts
    from services.adequacy.lole_verdict import undecided_text

    a, b = _goal(*usual), _goal(*worst)
    goal = _of_worst_starts(a["goal"], b, 1.0, usual[1])
    assert goal["verdict"] == verdict and goal["confident"] is (verdict == "pass")
    assert goal["range_h"][0] == min(usual[2][0], worst[2][0])
    tops = [usual[2][1], worst[2][1]]
    if worst[1] >= usual[1]:
        assert goal["range_h"][1] == tops[1]
    else:
        assert goal["range_h"][1] == max(tops)
    assert ("held_starts" in goal) is held
    top = usual[0] == worst[0] == "not_confident"
    assert ("top_starts" in goal) is top
    if top:
        said = undecided_text({**a, "goal": goal}, 2.0, 1.0)
        assert "The upper end counts generators that fail to start as often" in said
        assert "where 1.9 h/yr are expected" in said
        near = undecided_text({**a, "goal": goal}, 1.901, 1.0)
        assert "where about 1.9 h/yr are expected" in near
        assert f"where {worst[1]:g} h/yr are expected" in said
        assert "Enter the chance your generators have, plan a little more" in said
    if held:
        said = undecided_text({**a, "goal": goal}, 2.0, 1.0)
        assert f"{worst[1]:g} h/yr without electricity are expected" in said
        assert "the goal is 2 h/yr" in said and said.endswith("or plan more supply.")
        assert ("isn't certain" in said) is (worst[0] == "not_confident")
        assert goal["settle_draws"] == (None if worst[0] == "miss" else 900)
        assert ("holds with the assumed chance" in said) is (usual[0] == "pass")


def test_how_full_the_stores_start_is_the_reason_only_where_it_alone_is():
    """E4-35 beside E4-40: where the run-up was cut, each chance is drawn from empty and from full stores."""
    from services.adequacy.enough_draws import _of_worst_starts
    from services.adequacy.lole_verdict import undecided_text

    why = "with empty storage the goal is missed"
    by_start = _goal(
        "not_confident", 2.4, [1.5, 3.0],
        settle_draws=None, settle_reason=why, undecided_by_start=True)  # fmt: skip

    def judged(a, b):
        goal = _of_worst_starts(a["goal"], b, 1.0, a["lole_hours"])
        return goal, undecided_text({**a, "goal": goal}, 2.0, 1.0)

    goal, said = judged(by_start, {**by_start, "lole_hours": 2.5})
    assert (
        goal["undecided_by_start"] is True
        and said == f"Reliability goal not decided: {why}."
    )
    goal, said = judged(_goal("pass", 1.0, [0.8, 1.2]), by_start)
    assert goal["verdict"] == "not_confident" and "undecided_by_start" not in goal
    assert said.endswith(start_range.UNSURE)
    goal, said = judged(by_start, _goal("miss", 4.0, [3.5, None]))
    assert goal["verdict"] == "not_confident" and "undecided_by_start" not in goal
    assert said.endswith(start_range.HELD_OPEN)
    goal, _ = judged(by_start, _goal("pass", 1.8, [1.5, 1.9]))
    assert goal["verdict"] == "not_confident"  # fewer hours at the worst are chance
    goal, _ = judged({**by_start, "lole_hours": 1.7}, _goal("pass", 1.8, [1.5, 1.9]))
    assert goal["verdict"] == "pass" and "undecided_by_start" not in goal


def test_a_study_draws_both_chances_from_empty_and_from_full_stores(monkeypatch):
    from services.adequacy import run_up
    from services.adequacy.mc import StorageSpec

    fleet = sampled_fleet(_net(load=6.0, rate=0.02))
    store = StorageSpec(name="s", p_nom_mw=6.0, e_nom_mwh=60.0, eff_store=1.0, eff_dispatch=1.0)  # fmt: skip
    fleet = replace(
        fleet, storage=(store,), weights=fleet.weights * YEAR / fleet.weights.sum()
    )
    monkeypatch.setattr(run_up, "STEPS_MAX", 1)
    ran = []

    def run(hub, _areas, **sampling):
        worst = {p for _, p in hub.starts.sets} == {0.0188}
        ran.append((worst, sampling.get("initial_soc_frac") == 1.0))
        return mc_adequacy(hub, **sampling)

    res = _both(fleet, 1e4, simulate=run)
    assert ran == [(False, False), (False, True), (True, False), (True, True)]
    assert res["goal"]["verdict"] == "pass" and "from_full" in res
    assert res["worst_starts"]["lole_hours"] >= res["lole_hours"]


@pytest.mark.parametrize("worst", [("miss", 2.6, [2.2, None]), ("pass", 1.8, [1.5, 1.9])])  # fmt: skip
def test_what_a_goal_names_is_among_the_lines_of_its_result(worst):
    """The usual draws lack a rare outage and the worst ones don't: the study of a microgrid broke off."""
    from services.adequacy.enough_draws import _with_worst_starts

    fleet = sampled_fleet(_net())
    held = {"settle_draws": None, "held_by": ["cable"], "held_by_also": ["joint"]}
    usual, high = _goal("not_confident", 1.9, [1.5, 2.3], **held), _goal(*worst)
    lines = [{"name": "cable", "upper_h": 0.6}]
    for x, rare in ((usual, lines), (high, None)):
        block = {"lole_hours": x["lole_hours"], "lole_ci": x["goal"]["range_h"]}
        block |= {
            "eue_mwh": 4.0,
            "eue_ci": [0.0, 9.0],
            **({"rare_outages": rare} if rare else {}),
        }
        x |= {
            **block,
            "by_period": {lab: dict(block) for lab, _s, _e in fleet.periods},
        }

    def once(inputs):
        return usual if inputs.starts.high is None and inputs is not at_worst else high

    at_worst = start_range.worst(fleet)
    out = _with_worst_starts(once, fleet, at_worst)
    if worst[0] == "miss":
        assert "held_by" not in out["goal"] and "held_starts" in out["goal"]
    else:
        assert out["goal"]["held_by"] == ["cable"] and out["rare_outages"] == lines
        assert all(x["rare_outages"] == lines for x in out["by_period"].values())


def test_hours_that_print_like_the_goal_are_told_apart_from_it():
    for why, said in (
        (start_range.HELD, "a little more than 3 h/yr without"),
        (None, "about 3 h/yr without"),
    ):
        goal = {"held_starts": {"h_per_year": 3.001}, "settle_reason": why}
        assert said in start_range.held_text(goal, 3.0)
        more = {**goal, "held_starts": {"h_per_year": 3.2}}
        assert ", 3.2 h/yr without" in start_range.held_text(more, 3.0)


def test_each_stage_needs_the_goal_at_the_worst_values_too():
    from services.adequacy.enough_draws import _of_worst_starts
    from services.adequacy.lole_verdict import undecided_text, worst_stage

    def of(rows, verdict, hours, ci):
        stages = [
            {"period": p, "years": 1.0, "lole_h_per_year": h, "lole_ci_h_per_year": c, "verdict": v}
            for p, v, h, c in rows
        ]  # fmt: skip
        return _goal(verdict, hours, ci, stages=stages, worst_stage=worst_stage(stages))

    usual = of(
        [("2030", "pass", 0.5, [0.3, 0.7]), ("2040", "pass", 1.0, [0.8, 1.2])],
        "pass", 1.5, [1.1, 1.9])  # fmt: skip
    high = of(
        [("2030", "miss", 2.6, [2.1, None]), ("2040", "pass", 1.4, [1.2, 1.6])],
        "miss", 4.0, [3.4, None])  # fmt: skip
    goal = _of_worst_starts(usual["goal"], high, 2.0, usual["lole_hours"])
    assert [s["verdict"] for s in goal["stages"]] == ["not_confident", "pass"]
    assert goal["worst_stage"]["period"] == "2030"
    assert goal["stages"][0]["lole_h_per_year"] == 0.5
    assert goal["stages"][1]["lole_ci_h_per_year"] == [0.8, 1.6]
    said = undecided_text({**usual, "goal": goal}, 4.0, 2.0)
    assert said.startswith(
        "Reliability goal not decided: in the 2030 period, with generators that fail"
    )
    assert "2.6 h/yr without electricity" in said and "goal is 2 h/yr" in said


def test_a_pass_that_the_usual_values_give_is_withheld_in_the_study_itself():
    fleet = sampled_fleet(_net(load=6.0, rate=0.02))
    usual, worst = (
        simulate(x, draws=60_000, seed=9)[0].mean()
        for x in (fleet, start_range.worst(fleet))
    )
    assert usual < 0.8 * worst
    out = _both(fleet, (usual + worst) / 2)
    assert out["goal"]["verdict"] == "not_confident"
    assert out["goal"]["settle_reason"] == start_range.HELD
    assert out["lole_ci"][1] is None  # missed at the worst values
    assert _both(fleet, 1.5 * worst)["goal"]["verdict"] == "pass"
    assert _both(fleet, 0.5 * usual)["goal"]["verdict"] == "miss"


def test_the_line_of_several_units_says_that_failed_starts_are_why():
    from services.adequacy import joint_outages as J

    fleet, why = sampled_fleet(_net(load=6.0)), set()
    J.figures(fleet, roughly=why)
    assert why == {J.STARTS}
    J.figures(replace(fleet, starts=None), roughly=(without := set()))
    assert J.STARTS not in without


@pytest.mark.parametrize("draws, pairs", [(2_000, 1), (64_000, 2)])
def test_the_stages_share_the_runs_with_more_failed_starts(draws, pairs):
    """Each stage has the same lines, so the same runs again would only take time. Many draws hold most kinds of
    failed starts often enough: the last look asks once more, about the other kinds alone."""
    from services.adequacy import enough_draws as E

    fleet = sampled_fleet(_net(load=6.0))
    ((_label, start, end),) = fleet.periods
    half = (start + end) // 2
    fleet = replace(fleet, periods=(("2030", start, half), ("2040", half, end)))
    asked, streams = [], []

    def run(hub, _areas, draws, stream=None):
        streams.append(stream)
        asked.append((max(chance for _, chance in hub.starts.sets), draws))
        res = mc_adequacy(hub, draws=draws, max_draws=draws, seed=1)
        # As if more failed starts were short all the time: the line stays, and every stage is undecided.
        end = 0.0 if len(asked) % 2 else 1e6
        ends = {k: {**v, "lole_ci": [0.0, end]} for k, v in res["by_period"].items()}
        return {**res, "by_period": ends}

    plan = E.PlanDraws(fleet, 1.0, run=run, limit=draws)
    # Below the line that so many draws leave.
    goal = 0.5 * min(plan._starts_line(None, None, draws)[0].hours)
    assert goal > 0.0
    stages = E.StageDraws(plan, goal, [1.0, 1.0])
    zeros = np.zeros(draws)
    stages([zeros, zeros])
    assert [s.verdict for s in stages.stages] == [None, None]
    assert len(asked) == 2 * pairs
    assert len(set(asked)) == 1 + pairs  # each pair once without more failed starts
    # Both runs of a pair have the same random numbers, and each pair its own.
    assert streams == [E.STARTS_STREAM + k for k in range(pairs) for _ in range(2)]


def test_the_allowances_of_one_range_share_the_one_error():
    """GK A2: several units out at once and rare failed starts get half each, and the lower of two allowances for the
    starts counts, so each of those has half of that, whether or not the second one is worked out."""
    from services.adequacy import enough_draws as E
    from services.adequacy import joint_outages as J

    with_sets = sampled_fleet(_net())
    plan = E.PlanDraws(with_sets, 1.0)
    looks = len(plan.counts)
    assert plan.joint_error * looks == pytest.approx(J.ERROR / 2)
    assert plan.starts_error == pytest.approx(J.ERROR / 4)
    without = E.PlanDraws(replace(with_sets, starts=None), 1.0)
    assert without.joint_error * looks == pytest.approx(J.ERROR)
    a, b = (
        E._on_stream(E.study_seed(3), E.STARTS_STREAM + k).generate_state(2)
        for k in (0, 1)
    )
    assert list(a) != list(b) != list(E.study_seed(3).generate_state(2))


@pytest.mark.parametrize("mean", [0.02, 3.0])
@pytest.mark.parametrize("beside", [0.0, 0.7])
def test_the_difference_of_two_runs_is_too_low_as_rarely_as_promised(mean, beside):
    """``beside``: hours on the upper end that no draw shows (a feeder it missed). The means are those of 2,000 draws
    with a shortfall in one of ten; a mean of 0.02 h has its lower end cut off at 0."""
    rng, more, n = np.random.default_rng(5), 0.05, 4000
    error, z = 0.025, 1.96
    own = (0.012, 0.03)

    def row(true, sem, line=0.0):
        x = max(rng.normal(true, sem), 0.0)
        return {"h": x, "ci": [max(x - 1.96 * sem, 0.0), x + 1.96 * sem + line]}

    low = sum(
        start_range._most_more(
            row(mean + more, own[1], beside), row(mean, own[0]), "ci", "h", z
        )
        < more + beside
        for _ in range(n)
    )
    assert low / n <= error + 3 * (error / n) ** 0.5
    if beside == 0.0 and mean > 1.0:
        assert low / n >= error - 3 * (error / n) ** 0.5  # and no wider than needed


def _rarely_together(more=1.0, kinds=()):
    """``_trio`` whose shared causes are too rare even for 64,000 draws; those of ``kinds`` ``more`` times as frequent."""
    shares = {False: ((2, 0.05), (3, 0.05)), True: ((2, 0.003), (3, 0.001))}
    grown = {
        run: tuple((k, x * (more if (k, run) in kinds else 1.0)) for k, x in s)
        for run, s in shares.items()
    }
    # The starts that fail alone stay as many.
    total = 0.9 + sum(x for _k, x in grown[False])
    group = starts.Group(
        (0, 1, 2),
        starts=tuple((k, x / total) for k, x in grown[False]),
        running=grown[True],
    )
    units = [_set(x, 6.0, 0.02, 24.0) for x in "abc"]
    return _site(units, _evening(7, 5.0), 0.002 * total, weight=YEAR / 168, groups=[group])  # fmt: skip


def test_the_lower_of_two_allowances_covers_what_the_draws_miss():
    """GK A2: over many seeds, the lower one is at least what the kinds that 64,000 draws hold too few of add."""
    from services.adequacy import enough_draws as E

    site = _rarely_together()
    few = start_range.rare(
        start_range.events(starts.settled(site)), 64_000, ro.DECIDE_DRAWN
    )
    kinds = {(e.size, e.running) for e in few}
    assert {(3, False), (3, True)} <= kinds and (1, False) not in kinds
    now, was = (
        simulate(_rarely_together(k, kinds), draws=200_000, seed=s)[0].mean()
        for k, s in ((15.0, 11), (1.0, 12))
    )
    adds = (now - was) / 14.0
    assert adds > 0.005
    error = E.PlanDraws(site, 1.0, limit=64_000).starts_error
    low = 0
    for seed in range(50):
        ends = []
        for pair, draws in enumerate((2_000, 64_000)):

            def run(hub, _areas, n, pair=pair):
                own = E._on_stream(E.study_seed(seed), E.STARTS_STREAM + pair)
                return mc_adequacy(hub, draws=n, max_draws=n, seed=own)

            got = start_range.line(
                site, run(site, (), 2_000), run, least=ro.DECIDE_DRAWN, draws=draws, error=error)  # fmt: skip
            ends.append(got.hours[0])
        low += min(ends) < adds
    assert low <= 2


def test_a_loop_judges_its_plans_at_the_worst_values():
    """Or it would stop at a plan that the study then can't pass."""
    from services.adequacy.enough_draws import loop_seed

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
    from services.adequacy.enough_draws import PlanDraws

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
        next((k for k in plan.counts if plan([lole[:k]])), None)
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


def _away(hub, area):
    from services.adequacy import mc_zonal

    out = mc_zonal.settled(mc_zonal.ZonalInputs(hub=hub, areas=(area,))).hub
    return out.starts.blocked[0]


def test_each_grid_is_measured_as_itself(monkeypatch):
    from services.adequacy import mc_zonal

    # As if every new area got the address of one that is gone.
    monkeypatch.setattr(mc_zonal, "id", lambda _x: 1, raising=False)
    hub, _ = _behind_a_grid(0.0)
    got = [_away(hub, _behind_a_grid(q)[1]) for q in (0.5, 0.3, 0.1, 0.05, 0.02)]
    alone = []
    for q in (0.5, 0.3, 0.1, 0.05, 0.02):
        fresh_hub, area = _behind_a_grid(q)
        alone.append(_away(fresh_hub, area))
    assert got == alone and got == sorted(got, reverse=True) and got[0] > got[-1]


@pytest.mark.parametrize("where", ["grid", "common_mode"])
def test_the_sets_are_measured_without_the_outage_that_a_run_brings_about(where):
    hub, area = _behind_a_grid(0.001)
    marked = ro._with_certain(hub, (area,), (where, 0, 0))[1][0]
    want = _away(hub, area)
    assert _away(_behind_a_grid(0.001)[0], marked) == want
    assert len(hub.starts.measured) == 1
    _away(hub, marked)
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


@pytest.mark.parametrize(
    "name, shown", [("x" * 200_000, "x" * 79 + "…"), ("a\ud800b", "a?b")]
)
def test_the_texts_hold_a_name_of_any_kind(name, shown):
    from services.adequacy.occurrence import OutageRateError

    row = start_rows(_net((name,)))[0]
    assert f"“{shown}”" in row["label"] and len(row["label"]) < 300
    with pytest.raises(OutageRateError, match="fail at a start") as said:
        sampled_fleet(_net((name,), start_failure_rate={name: 1.5}))
    assert f"“{shown}” (150 %)" in str(said.value) and len(str(said.value)) < 400


@pytest.mark.parametrize("bad", BAD)
def test_the_reliability_tab_refuses_such_a_chance_from_a_file(
    client, install_network, bad
):
    install_network(_net(start_failure_rate={"one": bad}))
    r = client.post("/api/results/mc", json={"draws": 500, "seed": 1})
    assert r.status_code == 422 and "“one”" in str(r.json()["detail"])


@pytest.mark.parametrize("hours", [2_000.0, 1e300])
def test_a_week_is_not_repeated_without_end_for_a_long_repair(hours):
    """The repeats grew with the repair time: a week with 100,000 h gave no result in nine minutes (Security (15)).
    The cut changes nothing that the draws show, since each run also begins with the share that failed starts take."""
    n = _net(("one", "two"), load=0.0, rate=0.02)
    n.loads_t.p_set["load"] = [6.0 if h % 24 >= 12 else 0.0 for h in range(HOURS)]
    n.generators["start_failure_rate"] = pd.Series({"one": 0.1, "two": 0.1})
    n.generators["mttr_hours"] = hours
    n.snapshot_weightings.loc[:] = YEAR / HOURS
    fleet = sampled_fleet(n)
    assert starts.without_stores(fleet) * HOURS <= starts.STEPS <= YEAR
    got = mc_adequacy(fleet, draws=500, max_draws=500, seed=1)
    assert np.isfinite(got["lole_hours"])
    if hours == 2_000.0:
        low, high = got["lole_ci"]  # 3,568 h with 1,000,000 steps and 4,000 draws
        assert low - 60.0 < 3_568.0 < high + 60.0


@pytest.mark.parametrize("stored", [0.0, 500.0, "a text"])
def test_the_repair_time_of_a_case_cannot_come_in_with_a_file(tmp_path, stored):
    """Nobody sees the column, so it would change the hours without a word (Security (15))."""
    n = _net()
    usual = sampled_fleet(n).starts
    n.generators[sf.REPAIR_COL] = stored
    n.export_to_netcdf(tmp_path / "n.nc")
    got = sampled_fleet(pypsa.Network(tmp_path / "n.nc")).starts
    assert got.repair == usual.repair and got.sets == usual.sets
    # Nor does a case lose its own by it, also in a copy of its network.
    case = network_at(n, {("generators", "one"): None}).copy()
    assert sf.sets_of(case) == ["two"]


@pytest.mark.parametrize("missed, held", [("2030", False), ("2035", True)])
def test_a_miss_at_the_worst_chance_holds_the_goal_only_in_the_period_it_is_about(
    missed, held
):
    """Both periods are open at the assumed chance, and 2035 has the most hours. A miss in 2030 alone is no reason for
    2035 (second pass (18))."""
    from services.adequacy.enough_draws import _of_worst_starts

    def goal(words, hours, why):
        stages = [
            {"period": p, "years": 5.0, "verdict": w, "lole_h_per_year": h,
             "lole_ci_h_per_year": [h - 2.0, h + 2.0]}
            for p, w, h in zip(("2030", "2035"), words, hours)
        ]  # fmt: skip
        worst = max(stages, key=lambda s: (s["verdict"] == "miss", s["lole_h_per_year"]))  # fmt: skip
        return {"verdict": worst["verdict"], "range_h": [20.0, 60.0], "settle_draws": None, "settle_reason": why,
                "stages": stages, "worst_stage": worst}  # fmt: skip

    open_ = "not_confident"
    words = [("miss" if p == missed else open_) for p in ("2030", "2035")]
    at_worst = {"lole_hours": 50.0, "goal": goal(words, (5.0, 6.0), None)}
    out = _of_worst_starts(
        goal((open_, open_), (3.0, 4.0), "its own"), at_worst, 10.0, 35.0
    )
    assert out["verdict"] == open_ and out["worst_stage"]["period"] == "2035"
    assert ("held_starts" in out) is held
    assert out["settle_reason"] == (start_range.HELD_OPEN if held else "its own")
