"""One way to ask how many investment periods a network has (task 25, slice 2)."""

from __future__ import annotations

import pandas as pd
import pypsa
import pytest

from services.period_utils import has_stages, is_multi_period, stage_count


def _network(periods=()) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    if periods:
        n.set_investment_periods(list(periods))
    return n


@pytest.mark.parametrize("periods", [(), (2030,), (2030, 2035), (2030, 2035, 2040)])
def test_the_count_is_the_number_of_declared_periods(periods):
    n = _network(periods)
    assert stage_count(n) == len(periods)
    assert bool(stage_count(n)) is is_multi_period(n)


def test_one_period_counts_as_one_although_nothing_changes_in_service():
    """The two questions differ for one period: it is a period to deal with, and no stage changes anything."""
    n = _network((2030,))
    assert (stage_count(n), has_stages(n)) == (1, False)


def test_a_two_level_index_declares_its_periods_itself():
    """So a guard on the index and a guard on the periods refuse the same networks."""
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=2, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], hours]))
    assert (stage_count(n), is_multi_period(n)) == (2, True)


def test_an_index_of_two_levels_counts_also_where_no_period_is_declared(monkeypatch):
    """What a guard on the index refused before, the count refuses too."""
    n = _network()
    two_levels = pd.MultiIndex.from_product([[2030, 2040], n.snapshots])
    monkeypatch.setattr(type(n), "snapshots", property(lambda self: two_levels))
    assert len(n.investment_periods) == 0
    assert (stage_count(n), is_multi_period(n)) == (2, True)


def test_a_network_without_snapshots_has_no_periods():
    assert stage_count(pypsa.Network()) == 0
    assert stage_count(object()) == 0


@pytest.mark.parametrize("periods", [(2030,), (2030, 2035)])
def test_a_point_of_the_cost_and_reliability_curve_is_not_applied_to_a_network_with_periods(
    monkeypatch, periods
):
    """One period included, as before: the guard asks for periods, not for what changes in service."""
    from fastapi import HTTPException

    from services import dirty_state
    from services.adequacy import front_runner
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(front_runner, "front_edited_since", lambda record: False)
    monkeypatch.setattr(
        PyPSAService, "get_network", staticmethod(lambda: _network(periods))
    )
    record = {
        "status": "done",
        "result": {"points": [{"status": "ok", "point": {"capacities": {}}}]},
    }
    with pytest.raises(HTTPException) as refused:
        front_runner._apply_rows(record, 0, dirty_state.revision())
    assert refused.value.status_code == 422 and "multi-period" in refused.value.detail
