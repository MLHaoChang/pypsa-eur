"""Which stored networks have hours without a plan (E1-62)."""

import pandas as pd
import pypsa
import pytest

from gridspine.producers.campus import is_solved
from gridspine.producers.unsolved_hours import FINGERPRINT, has_unsolved_hours


def _net(load, served, made):
    """One bus with a load, a generator and a battery; the results as a solve leaves them."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=len(load), freq="h"))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=pd.Series(load, index=n.snapshots, dtype=float))
    n.add("Generator", "g", bus="b", p_nom=50.0)
    n.add("StorageUnit", "s", bus="b", p_nom=50.0)
    n.loads_t.p = pd.DataFrame({"l": served}, index=n.snapshots, dtype=float)
    n.generators_t.p = pd.DataFrame({"g": made}, index=n.snapshots, dtype=float)
    n._objective = 1.0
    return n


@pytest.mark.parametrize(
    "load,served,made,without",
    [
        ([20, 20, 500], [20, 20, 0], [20, 20, 0], True),
        ([20, 20, 500], [20, 20, float("nan")], [20, 20, float("nan")], True),
        # Supplied by the battery alone, or not at all: the load is still written.
        ([20, 20, 20], [20, 20, 20], [40, 0, 0], False),
        ([20, 20, 20], [20, 20, 20], [0, 0, 0], False),
        # No load in the last hour; a load entered anew since the solve, also in hours that had none.
        ([20, 20, 0], [20, 20, 0], [20, 20, 0], False),
        ([70, 70, 70], [20, 20, 20], [20, 20, 20], False),
        ([25, 25, 25], [20, 0, 20], [20, 0, 20], False),
    ],
)
def test_an_hour_without_a_plan(tmp_path, load, served, made, without):
    n = _net(load, served, made)
    n.export_to_netcdf(tmp_path / "network.nc")
    for net in (n, pypsa.Network(str(tmp_path / "network.nc"))):
        assert has_unsolved_hours(net) is without
        assert is_solved(net) is not without


def test_a_plan_with_a_fingerprint_is_not_read():
    n = _net([20, 20, 500], [20, 20, 0], [20, 20, 0])
    n.meta[FINGERPRINT] = "abc"
    assert not has_unsolved_hours(n)


def test_a_network_without_stored_loads_keeps_its_results():
    n = _net([20, 20], [20, 20], [20, 20])
    n.loads_t.p = pd.DataFrame(index=n.snapshots)
    assert not has_unsolved_hours(n)
