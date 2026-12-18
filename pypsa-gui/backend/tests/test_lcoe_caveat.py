"""te-24 (owner decision LCOE-CAVEAT-1): an "LCOE (real)" above EUR 300/MWh keeps its
value and gains one sentence that names the bound. The sentence states the backup
cause only when the site has a must-stay-on share and genset capacity in the design."""

import pandas as pd
import pytest

from services.results.lcoe_caveat import (
    LCOE_CAVEAT_BOUND_EUR_PER_MWH,
    RARELY_RUNS_SHARE,
    backup_mw,
    backup_run_share,
    critical_share,
    lcoe_caveat,
)

NBSP = " "
HOSPITAL = {"id": "eh_site", "site_type": "hospital", "params": {"critical_share": 0.5}}
CAUSE = "the figure includes the cost of the backup kept for the critical load"


class _Net:
    """Rows of (carrier, p_nom, p_nom_opt[, capital_cost, marginal_cost]); a row with no
    costs given carries a fuel cost, as a template genset does."""

    def __init__(self, rows):
        cols = ["carrier", "p_nom", "p_nom_opt", "capital_cost", "marginal_cost"]
        self.generators = pd.DataFrame(
            [list(r) + [0.0, 150.0] if len(r) == 3 else list(r) for r in rows],
            columns=cols,
        )


GENSETS = _Net([["diesel", 2.0, 2.0], ["grid", 50.0, 50.0]])
NO_GENSETS = _Net([["solar", 1.0, 1.0], ["grid", 50.0, 50.0]])


def test_the_bound_is_the_owners_and_is_named_in_money_style():
    assert LCOE_CAVEAT_BOUND_EUR_PER_MWH == 300.0
    words = lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=GENSETS)
    assert words == f"Above €{NBSP}300/MWh, high for a hospital: {CAUSE}."


@pytest.mark.parametrize("value", [300.0, 299.9, 120.0, None])
def test_no_caveat_at_or_below_the_bound(value):
    assert lcoe_caveat(value, "EUR/MWh", template=HOSPITAL, n=GENSETS) is None


def test_another_currency_is_not_compared_with_a_euro_bound():
    assert lcoe_caveat(413.0, "USD/MWh", template=HOSPITAL, n=GENSETS) is None


@pytest.mark.parametrize(
    "template, n",
    [
        (HOSPITAL, NO_GENSETS),  # no backup capacity in the design
        ({**HOSPITAL, "params": {"critical_share": 0}}, GENSETS),  # no share
        ({"id": "eh_datacenter"}, GENSETS),  # not a site template
        (None, GENSETS),
    ],
)
def test_the_cause_is_stated_only_when_it_is_true(template, n):
    words = lcoe_caveat(413.0, "EUR/MWh", template=template, n=n)
    assert words is not None and words.startswith(f"Above €{NBSP}300/MWh, high for ")
    assert CAUSE not in words


def test_the_neutral_line_names_the_site_type_or_none():
    assert lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=NO_GENSETS) == (
        f"Above €{NBSP}300/MWh, high for a hospital."
    )
    assert lcoe_caveat(413.0, "EUR/MWh", template=None, n=GENSETS) == (
        f"Above €{NBSP}300/MWh, high for a site like this."
    )


def test_backup_reads_the_optimised_capacity_and_falls_back_to_the_entered_one():
    built_none = _Net([["gas", 2.0, 0.0]])
    assert backup_mw(built_none) == 0.0
    unsolved = _Net([["gas", 2.0, float("nan")]])
    assert backup_mw(unsolved) == 2.0
    assert backup_mw(_Net([])) == 0.0
    assert backup_mw(_Net([["solar", 1.0, 1.0]])) == 0.0  # no gensets among them


def test_backup_is_zero_without_generators_or_carriers():
    class _Bare:
        pass

    assert backup_mw(_Bare()) == 0.0
    no_carrier = _Net([["diesel", 2.0, 2.0]])
    no_carrier.generators = no_carrier.generators.drop(columns="carrier")
    assert backup_mw(no_carrier) == 0.0


def test_critical_share_needs_a_site_type_and_a_positive_share():
    assert critical_share(HOSPITAL) == 0.5
    assert critical_share({"params": {"critical_share": 0.5}}) is None
    assert critical_share({"site_type": "hospital", "params": {}}) is None


def test_a_genset_with_no_cost_is_not_a_costed_backup():
    """te-e2e 52 (GK nit on #2117): the cause says the figure includes the backup's cost,
    which is false for a genset with neither a capital nor a marginal cost."""
    free = _Net([["diesel", 2.0, 2.0, 0.0, 0.0], ["grid", 50.0, 50.0]])
    assert backup_mw(free) == 0.0
    assert lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=free) == (
        f"Above €{NBSP}300/MWh, high for a hospital."
    )
    assert backup_mw(_Net([["gas", 2.0, 2.0, 40.0, 0.0]])) == 2.0  # capital cost only
    assert backup_mw(_Net([["gas", 2.0, 2.0, 0.0, 90.0]])) == 2.0  # fuel cost only
    mixed = _Net([["gas", 2.0, 2.0, 0.0, 0.0], ["diesel", 3.0, 3.0, 0.0, 120.0]])
    assert backup_mw(mixed) == 3.0


def test_a_network_without_cost_columns_has_no_costed_backup():
    class _NoCosts:
        generators = pd.DataFrame(
            [["diesel", 2.0, 2.0]], columns=["carrier", "p_nom", "p_nom_opt"]
        )

    assert backup_mw(_NoCosts()) == 0.0


def test_a_fuel_price_series_makes_a_genset_costed():
    """GK A C1 on #2662: a static marginal_cost of 0 with a positive series counts; an
    all-zero series does not."""
    from types import SimpleNamespace

    def net(series):
        n = _Net([["diesel", 2.0, 2.0, 0.0, 0.0], ["gas", 3.0, 3.0, 0.0, 0.0]])
        n.generators.index = ["d1", "g1"]
        n.generators_t = SimpleNamespace(marginal_cost=pd.DataFrame(series))
        return n

    assert backup_mw(net({"d1": [0.0, 90.0], "g1": [0.0, 0.0]})) == 2.0
    assert backup_mw(net({"d1": [0.0, 0.0], "g1": [0.0, float("nan")]})) == 0.0
    assert backup_mw(net({})) == 0.0


# TE52-RARE-1 (owner, 2026-12-13): "rarely runs" means the costed gensets produce power
# in under 5 % of solved hours, snapshot-weighted.
RARELY = f"{CAUSE}. The backup runs in under 5% of hours"  # UX (49): its own sentence


def _dispatched(p, weights=None, *, costed=True):
    """A hospital design with one diesel genset (costed or free) and a grid link,
    dispatched as `p` (MW per snapshot) under `weights` (default 1 each)."""
    from types import SimpleNamespace

    cost = [] if costed else [0.0, 0.0]
    n = _Net([["diesel", 2.0, 2.0, *cost], ["grid", 50.0, 50.0]])
    n.generators.index = ["d1", "grid"]
    snaps = pd.RangeIndex(len(p))
    n.generators_t = SimpleNamespace(
        p=pd.DataFrame({"d1": p, "grid": [10.0] * len(p)}, index=snaps)
    )
    if weights is not None:
        n.snapshot_weightings = pd.DataFrame(
            {"objective": weights, "generators": weights}, index=snaps
        )
    return n


def _runs_in(k, of=1000):
    return _dispatched([1.0] * k + [0.0] * (of - k))


def test_the_threshold_is_the_owners():
    assert RARELY_RUNS_SHARE == 0.05


@pytest.mark.parametrize("k, rarely", [(49, True), (50, False), (51, False)])
def test_rarely_runs_means_under_five_percent_of_hours(k, rarely):
    n = _runs_in(k)
    assert backup_run_share(n) == pytest.approx(k / 1000)
    words = lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=n)
    if rarely:
        assert words == f"Above €{NBSP}300/MWh, high for a hospital: {RARELY}."
    else:
        assert words == f"Above €{NBSP}300/MWh, high for a hospital: {CAUSE}."


def test_snapshot_weights_decide_the_share():
    # 1 running snapshot of 10 (10 % unweighted), but it weighs 1 h against 9 x 3 h.
    light = _dispatched([1.0] + [0.0] * 9, [1.0] + [3.0] * 9)
    assert backup_run_share(light) == pytest.approx(1 / 28)
    assert RARELY in lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=light)
    # 1 running snapshot of 30 (3.3 % unweighted), but it weighs 2 h against 29 x 1 h.
    heavy = _dispatched([1.0] + [0.0] * 29, [2.0] + [1.0] * 29)
    assert backup_run_share(heavy) == pytest.approx(2 / 31)
    assert "under 5%" not in lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=heavy)


def test_hours_are_the_generator_weights_never_the_objective_ones():
    # GK A (53) 1: 'objective' carries the period discount, so it is not hours.
    n = _dispatched([1.0] + [0.0] * 9)
    n.snapshot_weightings = pd.DataFrame(
        {
            "objective": [0.5] + [7.0] * 9,
            "stores": [0.25] + [5.0] * 9,
            "generators": [9.0] + [1.0] * 9,
        }
    )
    assert backup_run_share(n) == pytest.approx(9 / 18)
    n.snapshot_weightings = pd.DataFrame(
        {"objective": [9.0] + [1.0] * 9, "stores": [3.0] + [2.0] * 9}
    )
    assert backup_run_share(n) == pytest.approx(1 / 10)  # no generator weights: 1 each


def test_a_two_period_run_weighs_hours_not_discounted_years():
    """GK A (54) 3: periods 2030 and 2040; objective weights carry the discounted
    period years, generator weights the hours of each snapshot."""
    from types import SimpleNamespace

    snaps = pd.MultiIndex.from_product(
        [[2030, 2040], [0, 1]], names=["period", "timestep"]
    )
    n = _Net([["diesel", 2.0, 2.0], ["grid", 50.0, 50.0]])
    n.generators.index = ["d1", "grid"]
    n.generators_t = SimpleNamespace(
        p=pd.DataFrame({"d1": [1.0, 0.0, 0.0, 0.0], "grid": [9.0] * 4}, index=snaps)
    )
    n.snapshot_weightings = pd.DataFrame(
        {
            "objective": [10.0, 10.0, 6.1, 6.1],
            "stores": [4.0, 4.0, 4.0, 4.0],
            "generators": [1.0, 3.0, 2.0, 2.0],
        },
        index=snaps,
    )
    assert backup_run_share(n) == pytest.approx(1 / 8)


def test_output_below_one_kilowatt_is_not_running():
    assert backup_run_share(_dispatched([0.0005, 0.0, 0.0])) == 0.0
    assert backup_run_share(_dispatched([0.001, 0.0, 0.0])) == 0.0  # at the tolerance
    assert backup_run_share(_dispatched([0.0011, 0.0, 0.0])) == pytest.approx(1 / 3)
    assert backup_run_share(_dispatched([0.002, 0.0, 0.0])) == pytest.approx(1 / 3)


def test_any_unsolved_snapshot_claims_nothing():
    """GK A (54) 1: doubtful dispatch reads None, never a share of what remains."""
    assert backup_run_share(_dispatched([1.0, 0.0, float("nan"), float("nan")])) is None
    assert backup_run_share(_dispatched([0.0] * 30 + [float("nan")])) is None


def test_without_dispatch_nothing_is_claimed():
    assert backup_run_share(GENSETS) is None  # no generators_t
    assert backup_run_share(_dispatched([float("nan")] * 3)) is None
    assert backup_run_share(_dispatched([1.0, 0.0], [0.0, 0.0])) is None
    words = lcoe_caveat(413.0, "EUR/MWh", template=HOSPITAL, n=GENSETS)
    assert words == f"Above €{NBSP}300/MWh, high for a hospital: {CAUSE}."


def test_a_free_genset_that_runs_is_not_the_backup():
    assert backup_run_share(_dispatched([1.0, 0.0], costed=False)) is None


def test_a_partly_unsolved_snapshot_claims_nothing():
    """GK A (53) 3, (54) 1: one genset's output missing makes the whole share doubtful."""
    from types import SimpleNamespace

    n = _Net([["diesel", 2.0, 2.0], ["gas", 2.0, 2.0]])
    n.generators.index = ["d1", "g1"]
    n.generators_t = SimpleNamespace(
        p=pd.DataFrame({"d1": [1.0, 0.0, 0.0], "g1": [float("nan"), 0.0, 0.0]})
    )
    assert backup_run_share(n) is None  # a run in the unsolved snapshot would be missed
    n.generators_t.p["g1"] = float("nan")
    assert backup_run_share(n) is None


def test_the_run_share_reads_the_same_gensets_as_the_capacity():
    """GK A (53) 2: one selection for both; a fuel-price series makes a genset costed."""
    from types import SimpleNamespace

    n = _Net(
        [
            ["diesel", 2.0, 2.0, 0.0, 0.0],
            ["gas", 3.0, 3.0, 0.0, 0.0],
            ["gas", 4.0, 4.0, 0.0, 0.0],
            ["solar", 5.0, 5.0, 0.0, 9.0],
        ]
    )
    n.generators.index = ["d1", "g1", "free", "pv"]
    n.generators_t = SimpleNamespace(
        marginal_cost=pd.DataFrame({"d1": [0.0, 90.0], "g1": [0.0, 0.0]}),
        p=pd.DataFrame(
            {"d1": [0.0, 0.0], "g1": [1.0, 0.0], "free": [1.0, 1.0], "pv": [1.0, 1.0]}
        ),
    )
    assert backup_mw(n) == 2.0  # d1 only: the series prices it
    assert (
        backup_run_share(n) == 0.0
    )  # g1, free and pv run, but none is the costed backup


def test_a_costed_genset_without_a_dispatch_column_claims_nothing():
    """No output read for the backup is no dispatch, never 0 % of hours."""
    from types import SimpleNamespace

    n = _Net([["diesel", 2.0, 2.0], ["grid", 50.0, 50.0]])
    n.generators.index = ["d1", "grid"]
    n.generators_t = SimpleNamespace(p=pd.DataFrame({"grid": [10.0, 10.0]}))
    assert backup_run_share(n) is None


def _two_gensets(p):
    from types import SimpleNamespace

    n = _Net([["diesel", 2.0, 2.0], ["gas", 2.0, 2.0]])
    n.generators.index = ["d1", "g1"]
    n.generators_t = SimpleNamespace(p=pd.DataFrame(p))
    return n


def test_a_costed_genset_missing_from_the_dispatch_claims_nothing():
    """GK A (54) 1: the share would cover only the gensets that are present."""
    assert backup_run_share(_two_gensets({"d1": [0.0] * 30, "g1": [0.0] * 30})) == 0.0
    assert backup_run_share(_two_gensets({"d1": [0.0] * 30})) is None


@pytest.mark.parametrize(
    "bad", [float("nan"), float("inf"), -1.0], ids=["missing", "infinite", "negative"]
)
def test_a_doubtful_generator_weight_claims_nothing(bad):
    """GK A (54) 1: a weight missing, non-finite or negative is no basis for hours."""
    n = _dispatched([1.0] + [0.0] * 29, [bad] + [1.0] * 29)
    assert backup_run_share(n) is None


def test_a_weight_missing_after_reindex_claims_nothing():
    n = _dispatched([1.0] + [0.0] * 29)
    n.snapshot_weightings = pd.DataFrame(
        {"generators": [1.0] * 29}
    )  # one snapshot short
    assert backup_run_share(n) is None


def test_a_negative_output_does_not_cancel_a_running_genset():
    """GK A (54) 2: one genset at 1 MW and another at -1 MW still means the backup runs."""
    n = _two_gensets({"d1": [1.0] + [0.0] * 9, "g1": [-1.0] + [0.0] * 9})
    assert backup_run_share(n) == pytest.approx(1 / 10)


def test_a_zero_weight_snapshot_is_a_valid_one_of_no_hours():
    n = _dispatched([1.0, 1.0] + [0.0] * 8, [0.0, 1.0] + [1.0] * 8)
    assert backup_run_share(n) == pytest.approx(1 / 9)


@pytest.mark.parametrize("bad", [float("inf"), float("-inf")])
def test_an_infinite_output_claims_nothing(bad):
    """GK A (54) nit on #2699: an infinite output is as doubtful as a missing one."""
    assert backup_run_share(_dispatched([bad] + [0.0] * 29)) is None
