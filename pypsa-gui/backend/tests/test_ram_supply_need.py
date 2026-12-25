"""E6-22: how much of the goal the supply can still give, and what else keeps it out of reach. By hand."""

import math

import pytest
from scipy.optimize import brentq

from services.adequacy import ram_exchange as X
from services.adequacy.rbd import Component, KofN, RBDModel, Series
from services.study_chain import record as R


def comp(name, a, mw=0.0, source="asset"):
    return Component(name, 1.0 - a, 10.0, mw, source)


def site(supply, *others, peak=80.0):
    """Three 40 MW units, two of which carry the peak, with availability ``supply`` together, in series with
    ``others``: 1 - supply = P(two or three out) = 3 q^2 - 2 q^3."""
    q = brentq(lambda x: 3 * x**2 - 2 * x**3 - (1.0 - supply), 0.0, 0.5, xtol=1e-15)
    gens = KofN(
        "Supply at site",
        tuple(Component(g, q, 10.0, 40.0, "asset") for g in GENS),
        threshold_mw=peak,
    )
    return RBDModel(
        Series("System", (gens, *others)), assumptions={"critical_peak_mw": peak}
    )


GENS = ["g1", "g2", "g3"]


def exchange(model, goal, pairs=()):
    ex = X.constraints_out(model, GENS, goal, "r1", pairs=pairs, planned=True)
    return ex, ex["need"], X.floor_row(ex["rows"])


def test_every_block_meets_the_goal_and_the_product_misses_it_so_more_supply_is_the_answer():
    """GK A2's example: goal 99.96 %, supply 99.97 %, the rest 99.98 %: 99.95 % together, 99.98 % needed."""
    ex, need, row = exchange(site(0.9997, comp("switchgear", 0.9998)), 0.9996)
    assert (
        ex["check"]["availability"] == pytest.approx(0.9997 * 0.9998)
        and not ex["check"]["meets_target"]
    )
    assert need["needed"] == pytest.approx(0.9996 / 0.9998)
    assert need["supply"] == pytest.approx(0.9997)
    assert (need["supply_short"], need["out_of_reach"], need["blocks"]) == (
        True,
        False,
        [],
    )
    assert row["key"] == R.FIRM_FLOOR
    # Two units out happen 0.03 % of the time: allowed for the goal (0.04 %), too often for the needed value (0.02 %).
    assert (row["k"], row["value"]) == (2, 80.0)
    assert X.firm_floor(site(0.9997), GENS, 0.9996)["k"] == 1
    assert ex["floor"]["target"] == pytest.approx(0.9996 / 0.9998)


def test_a_single_transformer_that_misses_the_goal_gets_no_cover_and_is_named():
    ex, need, row = exchange(
        site(
            0.99999, comp("site_transformer", 0.995, 79.0), comp("switchgear", 0.99997)
        ),
        0.9996575,
    )
    assert (
        row is None
        and ex["floor"]["cover_mw"] is None
        and ex["floor"]["refused"] is None
    )
    assert need["out_of_reach"] and not need["supply_short"]
    (block,) = need["blocks"]
    assert block["name"] == "site_transformer" and block[
        "availability"
    ] == pytest.approx(0.995)
    assert [r["key"] for r in ex["rows"]] == [R.DERATE] * 3  # the derates still go out


def test_supply_and_transformer_both_too_weak_are_both_named_and_no_cover_is_bought():
    ex, need, row = exchange(
        site(0.99, comp("site_transformer", 0.995, 79.0)), 0.9996575
    )
    assert need["out_of_reach"] and need["supply_short"] and row is None
    assert [b["name"] for b in need["blocks"]] == ["site_transformer"]


@pytest.mark.parametrize("rest, out", [(0.9996, False), (0.9994, True)])
def test_a_goal_just_below_and_just_above_what_the_other_blocks_allow(rest, out):
    _, need, _ = exchange(site(0.99999, comp("switchgear", rest)), 0.9995)
    assert need["out_of_reach"] is out


def test_a_goal_only_a_supply_that_never_fails_would_reach_is_out_of_reach():
    _, need, row = exchange(site(0.99999, comp("switchgear", 0.9995)), 0.9995)
    assert need["needed"] == 1.0 and need["out_of_reach"] and row is None


def test_a_supply_that_holds_the_needed_value_gets_no_cover():
    ex, need, row = exchange(site(0.9999, comp("switchgear", 0.9999)), 0.9996)
    assert ex["check"]["meets_target"] and row is None
    assert (
        not need["supply_short"] and not need["out_of_reach"] and need["blocks"] == []
    )


def test_as_many_blocks_are_named_as_must_change_worst_first():
    others = (
        comp("a", 0.9999),
        comp("b", 0.99),
        comp("c", 0.998, source="library (assumed): rule of thumb"),
    )
    _, need, _ = exchange(site(0.99999, *others), 0.9995)
    assert [(b["name"], b["assumed"]) for b in need["blocks"]] == [
        ("b", False),
        ("c", True),
    ]


def test_a_second_feed_shows_what_is_still_missing():
    """The data centre template's own rates: a second transformer alone does not reach the goal."""
    trip = comp(
        "Protection failure to trip",
        1 - 0.0002672738,
        source="library (assumed): 0.01 per demand",
    )
    feed = KofN(
        "Feeders to it_bus", (comp("site_transformer", 0.995, 79.2),), threshold_mw=30.0
    )
    _, need, _ = exchange(
        site(0.999993, feed, trip, comp("rest", 0.9999317)), 0.9996575342
    )
    first, second = need["blocks"]
    assert first["name"] == "Feeders to it_bus" and first["parts"] == [
        "site_transformer"
    ]
    assert first["second_feed"]["block"] == pytest.approx(1 - 0.005**2)
    assert first["second_feed"]["system"] == pytest.approx(0.999633, abs=1e-6)
    assert first["second_feed"]["verdict"] == "missed"
    assert (
        second["name"] == "Protection failure to trip"
        and second["assumed"]
        and second["second_feed"] is None
    )


def test_two_feeders_are_not_offered_a_second_one():
    feed = KofN(
        "Feeders", (comp("t1", 0.99, 79.0), comp("t2", 0.99, 79.0)), threshold_mw=100.0
    )
    _, need, _ = exchange(site(0.99999, feed), 0.9995)
    assert (
        need["blocks"][0]["parts"] == ["t1", "t2"]
        and need["blocks"][0]["second_feed"] is None
    )


def test_a_block_without_outage_data_puts_the_goal_out_of_reach_by_name():
    blind = Component("busbar", 1.0, float("nan"), 0.0, "missing")
    _, need, row = exchange(site(0.99999, blind), 0.9995)
    assert need["needed"] == math.inf and need["out_of_reach"] and row is None
    assert need["blocks"][0]["name"] == "busbar" and need["blocks"][0]["no_data"]


def test_a_diagram_of_the_supply_alone_needs_the_goal_itself():
    alone = site(0.9999).root.children[0]
    ex = X.constraints_out(
        RBDModel(alone, assumptions={"critical_peak_mw": 80.0}), GENS, 0.99995, "r"
    )
    assert ex["need"]["needed"] == pytest.approx(0.99995)
    assert (
        ex["need"]["supply_short"]
        and not ex["need"]["out_of_reach"]
        and X.floor_row(ex["rows"])["k"] == 2
    )


def test_a_second_branch_that_is_no_transformer_says_that_a_common_cause_is_not_counted():
    ex, need, _ = exchange(site(0.99999, comp("feeder cable", 0.995, 79.0)), 0.9996)
    feed = need["blocks"][0]["second_feed"]
    assert (
        feed["one_cause"] is None
        and feed["system_one_cause"] is None
        and feed["verdict"] == "not decided"
    )
    assert ex["need_text"].endswith(
        "99.9965 % at best, without counting a cause that takes both, so whether that is enough is not decided."
    )


def test_a_second_transformer_passes_only_with_the_joint_loss_counted():
    """Alone 99.9975 %: enough at best for a goal of 99.99 %, not with 1.5 h a year of both out (99.98 %). The 1.5 h
    is an assumed bad end, so that is no miss. A goal of 99.97 % is reached either way."""
    model = site(0.999999, comp("t", 0.995, 79.0), comp("rest", 0.9999999))
    feed = exchange(model, 0.9999, {"t"})[1]["blocks"][0]["second_feed"]
    assert (
        feed["system"] > 0.9999 > feed["system_one_cause"]
        and feed["verdict"] == "not decided"
    )
    ex, need, _ = exchange(model, 0.9997, {"t"})
    assert need["blocks"][0]["second_feed"]["verdict"] == "reached" and "which reaches the goal." in ex["need_text"]


def test_a_miss_that_only_the_supply_makes_says_what_it_would_have_to_reach():
    """0.99 -> 0.9999 with a second one. The goal of 99.98 % then needs 0.9998 / 0.9999 of the supply, which has 99.97 %."""
    ex, need, _ = exchange(site(0.9997, comp("t", 0.99, 79.0)), 0.9998, {"t"})
    feed = need["blocks"][0]["second_feed"]
    assert feed["verdict"] == "missed" and feed["supply_needed"] == pytest.approx(0.9998 / 0.9999)
    assert "still below the goal. The supply, at 99.97 %, would then have to reach 99.99 %." in ex["need_text"]


def test_what_is_said_when_supply_is_enough_too_weak_or_not_the_only_reason():
    assert exchange(site(0.9999, comp("s", 0.9999)), 0.9996)[0]["need_text"] == (
        "More firm capacity is not needed: the supply reaches 99.99 % and 99.97 % is enough."
    )
    assert exchange(site(0.9997, comp("s", 0.9998)), 0.9996)[0]["need_text"] == (
        "The supply reaches 99.97 %; the goal needs 99.98 % of it."
    )
    both = exchange(site(0.99, comp("t", 0.995, 79.0)), 0.9996)[0]["need_text"]
    assert (
        "The supply is too weak as well: it reaches 99 %." in both
        and "“t” is available 99.5 %" in both
    )
    blind = Component("busbar", 1.0, float("nan"), 0.0, "missing")
    assert (
        "“busbar” has no outage data, so it counts as always out."
        in exchange(site(0.9999, blind), 0.9996)[0]["need_text"]
    )


def test_an_availability_below_one_never_reads_100_percent():
    assert [X._shown(a) for a in (1.0, 0.99999999, 0.999993, 0.5)] == [
        "100 %",
        "99.9999 %",
        "99.9993 %",
        "50 %",
    ]


def test_a_link_between_two_voltages_is_a_transformer():
    import pypsa

    n = pypsa.Network()
    for bus, kv in (("hv", 110.0), ("mv", 20.0), ("mv2", 20.0)):
        n.add("Bus", bus, v_nom=kv)
    n.add("Link", "site_transformer", bus0="hv", bus1="mv")
    n.add("Link", "cable", bus0="mv", bus1="mv2")
    n.add("Transformer", "t", bus0="hv", bus1="mv", s_nom=10.0, x=0.1)
    assert X.transformers(n) == {"site_transformer", "t"}


def test_planning_that_comes_after_the_check_keeps_the_cover_of_a_supply_that_is_enough_today():
    model = site(0.9999, comp("s", 0.9999))
    ex = X.constraints_out(model, GENS, 0.9996, "r1")
    row = X.floor_row(ex["rows"])
    assert (row["k"], row["value"]) == (1, 40.0) and not ex["need"]["supply_short"]
    assert ex["need_text"] == (
        "The supply reaches 99.99 % and 99.97 % is enough; the firm cover keeps it there when planning changes the sizes."
    )
    out_of_reach = X.constraints_out(
        site(0.9999, comp("t", 0.995, 79.0)), GENS, 0.9996, "r1"
    )
    assert X.floor_row(out_of_reach["rows"]) is None


def staged(models, **how):
    """The exchange of a plan built in stages with these diagrams."""
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.MultiIndex.from_product([list(models), [pd.Timestamp("2030-01-01")]]))
    n.investment_periods = list(models)
    n.add("Bus", "b")
    n.add("Generator", GENS, bus="b", p_nom=40.0)
    return X.constraints_out_by_period(n, models, 0.9996, "r1", **how)


def test_each_period_is_asked_for_its_own_value_and_one_that_holds_it_for_nothing():
    """2030 lacks supply (99.97 % where 99.98 % is needed), 2035 has enough: 80 MW and 0 MW, never the other's."""
    short, enough = site(0.9997, comp("s", 0.9998)), site(0.9999, comp("s", 0.9998))
    ex = staged({2030: short, 2035: enough}, planned=True)
    row = X.floor_row(ex["rows"])
    assert [(r["period"], r["k"], r["value"]) for r in row["by_period"]] == [(2030, 2, 80.0), (2035, 0, 0.0)]
    assert (row["k"], row["value"]) == (2, 80.0)
    assert ex["need"]["period"] == 2030
    assert ex["need_text"] == "In 2030: The supply reaches 99.97 %; the goal needs 99.98 % of it."
    # Planning after the check keeps the cover of both.
    kept = staged({2030: short, 2035: enough})
    assert [r["value"] for r in X.floor_row(kept["rows"])["by_period"]] == [80.0, 40.0]


def test_one_period_out_of_reach_asks_for_no_cover_in_any_and_is_the_one_named():
    short, never = site(0.9997, comp("s", 0.9998)), site(0.9999, comp("t", 0.995, 79.0))
    ex = staged({2030: short, 2035: never}, planned=True)
    assert X.floor_row(ex["rows"]) is None and ex["floor"]["refused"] is None
    assert ex["need"]["period"] == 2035 and ex["need_text"].startswith("In 2035: More firm capacity cannot reach")
    assert {r["key"] for r in ex["rows"]} == {R.DERATE}


def test_no_period_that_needs_a_cover_hands_none_on_and_a_period_without_load_is_left_out():
    enough = site(0.9999, comp("s", 0.9998))
    ex = staged({2027: None, 2030: enough, 2035: enough}, planned=True)
    assert X.floor_row(ex["rows"]) is None and ex["floor"]["refused"] is None
    assert ex["floor"]["k"] is None and ex["need"]["period"] == 2030
    assert ex["need_text"].startswith("In 2030: More firm capacity is not needed")


def test_the_supplys_transformers_are_named_in_the_period_they_stand_in():
    """The joint loss of two transformers is read in each period's own need."""
    never = site(0.9999, comp("t", 0.995, 79.0))
    alone = X.constraints_out(never, GENS, 0.9996, "r1", pairs=["t"], planned=True)
    ex = staged({2030: never}, pairs=["t"], planned=True)
    assert ex["need"] == {**alone["need"], "period": 2030}
    assert ex["need"]["blocks"][0]["second_feed"]["one_cause"] is not None


def test_a_second_transformer_that_can_go_with_the_first_does_not_hide_the_next_block():
    """With a second `t` the site reaches 0.9999 * 0.99975 = 99.965 % if they fail independently, above 99.96 %;
    with both lost to one cause it does not, so `s` is named too."""
    model = site(0.9999, comp("t", 0.995, 79.0), comp("s", 0.99978, 79.0))
    _, alone, _ = exchange(model, 0.9996)
    _, both, _ = exchange(model, 0.9996, {"t"})
    assert [b["name"] for b in alone["blocks"]] == ["t"]
    assert [b["name"] for b in both["blocks"]] == ["t", "s"]


def test_of_two_periods_out_of_reach_the_one_whose_other_equipment_is_worse_is_named():
    """One period: the rest at 99.5 % with a good supply; the other: the rest at 99.9 % with a supply of 99 %."""
    worse = site(0.9999, comp("t", 0.995, 79.0))
    weak = site(0.99, comp("t", 0.999, 79.0))
    for models, named in (({2030: worse, 2035: weak}, 2030), ({2030: weak, 2035: worse}, 2035)):
        assert staged(models, planned=True)["need"]["period"] == named
