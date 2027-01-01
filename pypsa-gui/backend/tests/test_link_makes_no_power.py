import pathlib
import sys

import pandas as pd
import pypsa
import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from services import validation_service as VS
from services.solver_service import SolverConfig


def _network(*, carrier="AC"):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "in", carrier=carrier)
    n.add("Bus", "out", carrier=carrier)
    n.add("Link", "tie", bus0="in", bus1="out", efficiency=1.4, p_nom=10)
    return n


def _same_carrier(n):
    return [i for i in VS.validate_for_run(n, SolverConfig())
            if i.code == "link_same_carrier_efficiency_invalid"]


def test_same_carrier_tie_above_one_is_refused_with_name_and_value():
    issues = _same_carrier(_network())
    assert len(issues) == 1
    assert issues[0].name == "tie"
    assert "tie" in issues[0].message and "1.4" in issues[0].message


def test_same_carrier_multiple_outputs_are_summed():
    n = _network()
    n.add("Bus", "out2", carrier="AC")
    n.links.loc["tie", "bus2"] = "out2"
    n.links.loc["tie", "efficiency2"] = 0.7
    assert _same_carrier(n)


def test_time_varying_efficiency_is_checked_at_each_snapshot():
    n = _network()
    n.links_t.efficiency["tie"] = [0.8, 1.4]
    assert _same_carrier(n)


def test_bidirectional_same_carrier_tie_is_still_bounded():
    n = _network()
    n.links.loc["tie", "p_min_pu"] = -1
    assert _same_carrier(n)


def test_cross_carrier_conversions_remain_valid():
    n = _network()
    n.buses.loc["out", "carrier"] = "heat"
    assert not _same_carrier(n)


def test_existing_conversion_links_remain_valid():
    n = _network(carrier="hydrogen")
    n.buses.loc["out", "carrier"] = "AC"
    n.links.loc["tie", "efficiency"] = 3.5
    assert not _same_carrier(n)


@pytest.mark.parametrize("source, target", [
    ("AC", "heat"),       # heat pump
    ("AC", "hydrogen"),   # electrolyser
    ("hydrogen", "AC"),   # fuel cell
    ("AC", "cooling"),    # chiller
])
def test_cross_carrier_converters_with_cop_above_one_remain_valid(source, target):
    n = _network(carrier=source)
    n.buses.loc["out", "carrier"] = target
    n.links.loc["tie", "efficiency"] = 3.5
    assert not _same_carrier(n)
