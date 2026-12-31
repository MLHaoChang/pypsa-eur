"""What an investment case says about its two solves when the site has process units (finance ruling, E1-30)."""

import pytest

from harness import solve_validity as V
from services.finance.baseline_text import starts_notes
from services.results import starts_flags as F
from tests.test_process_uc_solve_path import _process_net


class _Site:
    def __init__(self, n, starts_check=None):
        self.network, self.starts_check = n, starts_check


def _solved(cost, gap=1e-4, mode="binary", on=1.0, **net):
    n = _process_net(**net)
    n._objective = cost
    rec = V.applied_record(
        "highs", {}, {"linearized_unit_commitment": mode == "linearised"}, mode
    )
    if gap is not None:
        rec["reached_gap"] = gap
    n.meta[V.APPLIED_KEY] = rec
    n.links_t.p0 = n.links_t.p0.reindex(n.snapshots).assign(hb=on)
    return n


def test_the_two_gaps_add_up_in_eur():
    """The plan's 10,000 and the site's 40,000: each solve with its own gap (SP20 on 0823886e)."""
    flags = F.flags(_solved(100e6, 1e-4), _Site(_solved(200e6, 2e-4)))
    assert flags == ["plan_precision_eur:50000"]


def test_the_gaps_count_for_every_year_of_the_case():
    """SP20 on 0823886e: the plan's cost covers the year it models, the NPV counts the case's years."""

    def year(cost, gap):
        n = _solved(cost, gap)
        n.snapshot_weightings.loc[:, "objective"] = 8760.0 / len(n.snapshots)
        return n

    plan, site = year(100e6, 1e-4), _Site(year(200e6, 2e-4))
    assert F.flags(plan, site) == ["plan_precision_eur:50000"]
    assert F.flags(plan, site, 20) == ["plan_precision_eur:1000000"]
    # A plan that models as many years as the case counts, or more, is not scaled.
    plan.snapshot_weightings.loc[:, "objective"] *= 25
    assert F.flags(plan, site, 20) == ["plan_precision_eur:810000"]


def test_a_plan_in_periods_covers_the_years_of_its_periods():
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
    n.investment_periods = [2030, 2040]
    n.investment_period_weightings["years"] = [10.0, 5.0]
    assert F._modelled_years(n) == 15.0


@pytest.mark.parametrize("weight", [0.0, float("inf"), float("nan")])
def test_a_plan_whose_years_cannot_be_counted_has_no_figure(weight):
    plan, site = _solved(100e6, 1e-4), _Site(_solved(200e6, 2e-4))
    plan.snapshot_weightings.loc[:, "objective"] = weight
    assert F.flags(plan, site, 20) == [F.PRECISION_UNKNOWN]


def test_an_unknown_gap_is_never_a_figure():
    assert F.flags(_solved(100e6, None), _Site(_solved(200e6))) == [F.PRECISION_UNKNOWN]
    assert F.flags(_solved(100e6, None), _Site(_solved(200e6)), 20) == [
        F.PRECISION_UNKNOWN
    ]


def test_a_cost_shared_between_parties_has_no_figure_for_one_of_them():
    """Finance, 31 December: a gap bounds the site's whole cost, not how it is shared. Never 0."""
    plan, site = _solved(100e6, 1e-4), _Site(_solved(200e6, 2e-4))
    assert F.flags(plan, site, shared=True) == [F.PRECISION_SHARED]
    said = starts_notes([F.PRECISION_SHARED], 5e6, "EUR")
    assert said == [
        "The site's cost is shared between several parties. How much of the solver's remaining gap falls on this "
        "party is not known, so the precision of its NPV is not known either."
    ]
    assert F.reach([F.PRECISION_SHARED]) is None
    # Where a gap itself is not known, that is what the case says.
    assert F.flags(_solved(100e6, None), site, shared=True) == [F.PRECISION_UNKNOWN]


@pytest.mark.parametrize(
    "splits, owners, several",
    [
        ([], ["Owner"], False),
        ([], ["Owner", " owner "], False),
        ([], ["Owner", "Other"], True),
        ([], ["Owner", None], False),
        (["a split"], ["Owner"], True),
    ],
)
def test_a_site_of_several_owners_is_shared_with_or_without_a_split(
    splits, owners, several
):
    """Finance on be05bbc9: a stated owner's case counts only its own assets; the gap bounds the whole site."""
    from types import SimpleNamespace as NS

    from services.results import finance_case as FC

    vf = NS(splits=splits, asset_owners=[NS(owner=o) for o in owners])
    assert FC._several_parties(vf) is several


def test_a_gap_of_nothing_prints_nothing_moved():
    flags = F.flags(_solved(100e6, 0.0), _Site(_solved(200e6, 0.0)))
    assert flags == ["plan_precision_eur:0"]
    assert "by about 0 EUR, before tax." in starts_notes(flags, 5e6, "EUR")[0]


def test_a_relaxed_plan_says_so_and_names_no_figure():
    assert F.flags(_solved(1e6, None, "linearised"), _Site(_solved(1e6))) == [F.RELAXED]


def test_no_process_unit_and_no_comparison_say_nothing():
    n = _solved(1e6)
    assert F.flags(n, None) == []
    n.links["eh_process"] = False
    assert F.flags(n, _Site(n)) == []


@pytest.mark.parametrize(
    "load, code", [(1.0, F.IDLE_LOAD), (2.0, F.IDLE_COST), (3.0, F.IDLE_COST)]
)  # it makes 2 at its minimum load
def test_a_plant_the_site_never_runs_is_named_with_the_reason(load, code):
    site = _solved(1e6, on=0.0, load=load)
    assert F.idle_flags(site, _solved(1e6)) == [f"{code}:hb|0"]
    assert (
        F.idle_flags(site, _solved(1e6, on=0.0)) == []
    )  # the plan does not run it either


def test_the_words():
    flags = ["plan_precision_eur:20000", "site_plant_below_minimum:hb|2027", "other:x"]
    precise, plant = starts_notes(flags, 5e6, "EUR")
    assert "about 20,000 EUR, before tax." in precise and "at most" not in precise
    assert "does not decide" not in precise
    assert plant.startswith(
        "The site as it stands does not run “hb” in 2027: on average the delivery"
    )
    for near_zero in (15000.0, -15000.0):
        assert (
            "does not decide whether the project pays"
            in starts_notes(flags[:1], near_zero, "EUR")[0]
        )
    assert "does not decide" not in starts_notes(flags[:1], None, "EUR")[0]
    assert "is not known" in starts_notes([F.RELAXED], 1.0, "EUR")[0]


@pytest.mark.parametrize(
    "check, found, words",
    [
        ({"status": "ok", "flagged": False}, "ok", "at most 2 % more to run"),
        ({"status": "unverified", "flagged": True}, "flagged", "over 2 % more to run"),
        ({"status": "unverified", "flagged": False}, "unverified", "no answer"),
    ],
)
def test_the_check_of_a_site_solved_without_real_starts_is_said(check, found, words):
    site = _Site(_solved(1e6, None, "linearised"), check)
    flags = F.flags(_solved(1e6, None, "linearised"), site)
    assert flags == [F.RELAXED, f"{F.SITE_CHECK}:{found}"]
    assert words in starts_notes(flags, 1.0, "EUR")[1]


def test_an_idle_unit_is_named_beside_a_relaxed_plan_too_without_blaming_the_delivery():
    """A plan without real starts could run it below its minimum load, so that is no reason there."""
    site = _Site(_solved(1e6, None, "linearised", on=0.0, load=1.0))
    assert F.flags(_solved(1e6, None, "linearised"), site) == [
        F.RELAXED,
        f"{F.IDLE_COST}:hb|0",
    ]


def test_an_unknown_precision_is_said():
    assert "not known" in starts_notes([F.PRECISION_UNKNOWN], 1.0, "EUR")[0]


def test_the_period_a_unit_stands_still_in_is_the_one_named():
    """Only 2040 is idle there, and its delivery (1) is too small; 2030 asks for 4 and runs."""
    import pandas as pd

    def staged(on):
        n = _process_net()
        n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], n.snapshots[:4]]))
        n.investment_periods = [2030, 2040]
        n.loads_t.p_set["offtake"] = [4.0] * 4 + [1.0] * 4
        n.links_t.p0 = pd.DataFrame({"hb": on}, index=n.snapshots)
        return n

    plan, site = staged([5.0] * 8), staged([5.0] * 4 + [0.0] * 4)
    assert F.idle_flags(site, plan) == [f"{F.IDLE_LOAD}:hb|2040"]


def test_a_unit_the_plan_does_not_have_is_not_named():
    plan = _solved(1e6)
    plan.remove("Link", "hb")
    assert F.idle_flags(_solved(1e6, on=0.0), plan) == []


def test_how_far_the_gaps_reach_is_read_back_from_the_flags():
    from services.results import starts_flags as F

    assert F.reach(["x", f"{F.PRECISION}:26992"]) == 26992.0
    assert F.reach([F.PRECISION_UNKNOWN]) is None and F.reach(None) is None
