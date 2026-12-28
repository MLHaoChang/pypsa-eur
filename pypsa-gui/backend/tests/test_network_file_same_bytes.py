"""E6-16: a save that changes nothing writes the same `network.nc`, so what was calculated on it stays current.

PyPSA writes its components in the order of a set, which differs from one process to the next: after a restart the
first save gave the same network other bytes, and every study that compares the file's hash read out of date.
"""

import os
import pathlib
import subprocess
import sys

import netCDF4
import pandas as pd
import pypsa
import pytest

from services import campus_electrical_service as ce
from services import project_registry
from services.pypsa_service import PyPSAService
from tests.test_campus_electrical_service import (  # noqa: F401  (fixtures)
    hub,
    hub_network,
    user_and_db,
)

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _network():
    n = pypsa.Network(snapshots=pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Carrier", ["AC", "wind"])
    n.add("Bus", ["b", "a"], carrier="AC", v_nom=110.0)
    n.add("Generator", "g", bus="a", p_nom=5.0, carrier="wind", p_max_pu=[0.1, 0.5, 1])
    n.generators["z_own"] = 1.5  # columns of the app's own, not in alphabetical order
    n.generators["eh_own"] = "x"
    n.add("Generator", ["first", "second"], bus="a", carrier="wind", p_nom=1.0)
    # a result in the order it came in, not the components'; an input the user gave in an order of its own
    n.generators_t.p = pd.DataFrame(
        [[1.0, 2.0, 3.0]] * 3, columns=["second", "g", "first"], index=n.snapshots
    )
    n.generators_t.marginal_cost = pd.DataFrame(
        [[1.0, 2.0]] * 3, columns=["second", "g"], index=n.snapshots
    )
    n.add("Load", "l", bus="b", p_set=[1.0, 2.0, 3.0])
    n.add("Link", "k", bus0="a", bus1="b", p_nom=4.0, efficiency=0.9)
    n.add("StorageUnit", "s", bus="a", p_nom=2.0)
    n.meta = {"b": 1, "a": 2}
    return n


def _write(n, path):
    PyPSAService.export_network_to_netcdf(n, path)
    return path.read_bytes()


def _load(path):
    n = pypsa.Network()
    PyPSAService.import_network_from_netcdf(n, path)
    return n


class _Ordered(set):
    """A set that is walked in the order it was given."""

    def __init__(self, names):
        super().__init__(names)
        self.names = names

    def __iter__(self):
        return iter(self.names)


@pytest.fixture(params=["sorted", "reversed"])
def other_order(request, monkeypatch):
    """PyPSA's own order of the components, as another process might have it."""
    names = sorted(pypsa.Network().all_components, reverse=request.param == "reversed")
    return lambda: monkeypatch.setattr(
        pypsa.Network, "all_components", property(lambda self: _Ordered(names))
    )


def test_a_save_that_changes_nothing_keeps_the_bytes(tmp_path, other_order):
    first = _write(_network(), tmp_path / "a.nc")
    other_order()
    assert _write(_load(tmp_path / "a.nc"), tmp_path / "b.nc") == first


@pytest.mark.parametrize("change", ["value", "series", "removed", "order", "meta"])
def test_a_changed_network_gets_other_bytes(tmp_path, change):
    n = _network()
    first = _write(n, tmp_path / "a.nc")
    if change == "value":
        n.generators.loc["g", "p_nom"] = 5.001
    elif change == "series":
        n.loads_t.p_set.iloc[1, 0] = 2.5
    elif change == "removed":
        n.remove("StorageUnit", "s")
    elif change == "order":
        n.buses = n.buses.iloc[::-1]
    else:
        n.meta = {"b": 1, "a": 3}
    assert _write(n, tmp_path / "b.nc") != first


def test_the_file_holds_what_pypsa_writes_and_keeps_the_order_of_the_columns(tmp_path):
    n = _network()
    _write(n, tmp_path / "ours.nc")
    n.export_to_netcdf(str(tmp_path / "pypsa.nc"))
    ours, theirs = _load(tmp_path / "ours.nc"), _load(tmp_path / "pypsa.nc")
    assert ours.equals(theirs) and ours.meta == theirs.meta
    for name in ("generators", "links", "buses"):
        pd.testing.assert_frame_equal(getattr(ours, name), getattr(theirs, name))
    pd.testing.assert_frame_equal(ours.generators_t.p, theirs.generators_t.p)
    for x in (n, ours):  # the user's order stays; the live network is not touched
        assert list(x.generators_t.marginal_cost.columns) == ["second", "g"]
    assert list(n.generators_t.p.columns) == ["second", "g", "first"]
    own = [c for c in ours.generators.columns if c in ("eh_own", "z_own")]
    assert own == ["z_own", "eh_own"]
    with (
        netCDF4.Dataset(tmp_path / "ours.nc") as a,
        netCDF4.Dataset(tmp_path / "pypsa.nc") as b,
    ):
        assert set(a.variables) == set(b.variables) and set(a.ncattrs()) == set(
            b.ncattrs()
        )
        for v in ("generators_t_p_max_pu", "generators_t_p", "generators_p_nom"):
            assert a[v].filters() == b[v].filters() and a[v].dtype == b[v].dtype


def test_two_processes_write_the_same_file(tmp_path):
    """The real cause: another hash seed, as after a restart of the app."""
    code = (
        "import pathlib, sys\n"
        "from tests.test_network_file_same_bytes import _network, _write\n"
        "_write(_network(), pathlib.Path(sys.argv[1]))\n"
    )
    files = []
    for seed in ("0", "1", "2"):
        files.append(tmp_path / f"{seed}.nc")
        subprocess.run(
            [sys.executable, "-c", code, str(files[-1])],
            cwd=BACKEND,
            check=True,
            timeout=300,
            env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": os.pathsep.join([str(BACKEND), str(BACKEND.parents[1])])},
        )  # fmt: skip
    assert len({f.read_bytes() for f in files}) == 1


def test_a_grid_study_stays_current_after_a_save_that_changes_nothing(
    hub,  # noqa: F811
    other_order,
):
    """Solve, save, study; then a restart, and switching the project saves it again."""
    nc = project_registry.project_dir(hub) / "network.nc"
    _write(hub_network(priced=True), nc)
    ce.draft(hub)
    ce.run(hub, {"k": 1, "n_minus_1": False})
    assert ce.get_state(hub)["stale"] is False
    other_order()
    _write(_load(nc), nc)
    assert ce.get_state(hub)["stale"] is False
    ce.cs._unchanged_project(ce.campus_dir(hub) / "run")  # the later steps still run

    changed = _load(nc)
    changed.loads_t.p.iloc[3, 0] += 0.5  # a result alone: what the study reads
    _write(changed, nc)
    assert ce.get_state(hub)["stale"] is True
    with pytest.raises(ce.ContractError):
        ce.cs._unchanged_project(ce.campus_dir(hub) / "run")
