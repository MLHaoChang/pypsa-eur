"""te-24 (owner decision LCOE-CAVEAT-1): an "LCOE (real)" above EUR 300/MWh keeps its
value and gains one sentence that names the bound. The sentence states the backup
cause only when the site has a must-stay-on share and genset capacity in the design."""

import pandas as pd
import pytest

from services.results.lcoe_caveat import (
    LCOE_CAVEAT_BOUND_EUR_PER_MWH,
    backup_mw,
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
