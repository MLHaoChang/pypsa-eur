"""Every netCDF open, read and write in the process holds the one netCDF lock.

HDF5 is not thread-safe: two threads inside it at once end the API process
with a segmentation fault or a bus error, not an exception. A campus run did
that beside a template create, because gridspine read the project's network
again in each stage without the lock.
"""

from __future__ import annotations

import ast
import pathlib
import subprocess
import sys
import threading

import pytest
import xarray as xr

from services import campus_electrical_service as ce
from services.pypsa_service import PyPSAService
from tests.test_campus_electrical_service import (  # noqa: F401 - fixtures
    hub,
    hub_network,
    user_and_db,
)

BACKEND = pathlib.Path(__file__).resolve().parents[1]
REPO = BACKEND.parents[1]


@pytest.fixture(autouse=True, scope="module")
def reentrant():
    """The nested reads below would hang on a plain Lock: fail at once instead."""
    lock = PyPSAService.get_netcdf_io_lock()
    with lock:
        assert lock.acquire(timeout=1), "the netCDF lock is not re-entrant"
        lock.release()


# ── the paths that crashed ──────────────────────────────────────────────────


@pytest.fixture
def unlocked(monkeypatch):
    """The innermost app or gridspine frame of every netCDF open or write
    made by a thread that does not hold the lock."""
    import traceback

    found = []

    def watch(owner, name):
        real = getattr(owner, name)

        def watched(*args, **kwargs):
            if not PyPSAService.get_netcdf_io_lock()._is_owned():
                frames = [
                    f"{pathlib.Path(f.filename).name}:{f.name}"
                    for f in traceback.extract_stack()[:-1]
                    if "/services/" in f.filename or "/gridspine/" in f.filename
                ]
                found.append(frames[-1] if frames else "test")
            return real(*args, **kwargs)

        monkeypatch.setattr(owner, name, watched)

    watch(xr, "open_dataset")
    watch(xr.Dataset, "to_netcdf")
    return found


def test_a_campus_run_reads_the_network_under_the_lock(hub, unlocked):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {})
    assert unlocked == []


def test_a_campus_run_does_not_keep_the_lock_over_a_stage(hub, monkeypatch):  # noqa: F811
    held = []
    for name in ("rank_campus", "size_campus", "harmonic_scan_campus"):

        def watched(*args, _real=getattr(ce.cs, name), **kwargs):
            held.append(PyPSAService.get_netcdf_io_lock()._is_owned())
            return _real(*args, **kwargs)

        monkeypatch.setattr(ce.cs, name, watched)
    ce.draft(hub)
    ce.run(hub, {})
    assert held == [False] * 3


def test_a_strength_rerun_solves_without_the_lock(tmp_path, monkeypatch):
    from services import control_strategy as strategy

    held = []

    def solves(*args):
        held.append(PyPSAService.get_netcdf_io_lock()._is_owned())
        return None, ["no rerun"]

    monkeypatch.setattr(strategy, "_rerun_key", lambda *a: ("a lock test",))
    monkeypatch.setattr(strategy, "_RERUNS", {})
    monkeypatch.setattr(strategy.gcd, "strength_rerun_campus", solves)
    assert strategy._rerun(tmp_path, [], "pcc") == (None, ["no rerun"])
    assert held == [False]


def test_a_grid_study_reads_its_source_network_under_the_lock(tmp_path, unlocked):
    from gridspine.drivers.year_study import dispatch_from_network
    from gridspine.schema.contracts import ContractError

    path = tmp_path / "network.nc"
    with PyPSAService.get_netcdf_io_lock():
        hub_network().export_to_netcdf(path)
    # Not the study's grid: refused once it has been read, which is enough here.
    with pytest.raises(ContractError):
        dispatch_from_network(path, tmp_path / "out")
    assert unlocked == []


def _save_while(path, content: bytes):
    """Another request's save: a thread that waits for the lock, then writes."""

    def save():
        with PyPSAService.get_netcdf_io_lock():
            path.write_bytes(content)

    thread = threading.Thread(target=save)
    thread.start()
    thread.join(timeout=0.3)  # long enough to write, if nothing holds it back
    return thread


def _two_networks(tmp_path):
    """The bytes of a saved network, and of one saved with another load."""
    out = []
    for load in (40.0, 41.0):
        n = hub_network()
        n.loads_t.p["dc_load"] = load
        with PyPSAService.get_netcdf_io_lock():
            n.export_to_netcdf(tmp_path / "saved.nc")
        out.append((tmp_path / "saved.nc").read_bytes())
    return out


def test_a_save_cannot_land_between_a_campus_runs_check_and_its_read(
    tmp_path, monkeypatch
):
    import hashlib
    import json

    from gridspine.drivers import campus_study as cs

    old, new = _two_networks(tmp_path)
    path = tmp_path / "network.nc"
    path.write_bytes(old)
    (tmp_path / cs.CAMPUS_MANIFEST).write_text(
        json.dumps(
            {
                "network_path": str(path),
                "network_sha256": hashlib.sha256(old).hexdigest(),
            }
        )
    )
    saves, real = [], cs._sha256_file

    def checked(p):
        digest = real(p)
        saves.append(_save_while(path, new))
        return digest

    monkeypatch.setattr(cs, "_sha256_file", checked)
    n = cs._unchanged_project(tmp_path)
    saves[0].join()
    assert set(n.loads_t.p["dc_load"]) == {40.0}
    assert path.read_bytes() == new  # the save waited, and was not lost


def test_a_grid_study_names_the_file_it_read_not_one_saved_since(tmp_path, monkeypatch):
    import hashlib

    import pandas as pd

    from gridspine.drivers import year_study as ys

    old, new = _two_networks(tmp_path)
    path = tmp_path / "network.nc"
    path.write_bytes(old)
    saves, real = [], ys.load_solved_network

    read_bytes = []

    def hashed(p, _real=ys._sha256):
        digest = _real(p)
        if not saves:
            saves.append(_save_while(path, new))
        return digest

    def read(p):
        saves[0].join(timeout=0.3)  # the save goes first, if the lock is free
        read_bytes.append(path.read_bytes())
        return real(p)

    monkeypatch.setattr(ys, "load_solved_network", read)
    monkeypatch.setattr(ys, "_sha256", hashed)
    table = pd.DataFrame({"hour": [0]})
    record = {
        "commitment": "solved",
        "balance": {"checked": True, "largest_gap_mw": 0.0, "hour": 0},
        "notes": [],
        "unchecked": [],
    }
    monkeypatch.setattr(ys, "tables_from_network", lambda *a: (table, table, record))
    source = ys.dispatch_from_network(path, tmp_path / "out")[-1]
    saves[0].join()
    assert read_bytes == [old]
    assert source["network_sha256"] == hashlib.sha256(old).hexdigest()
    assert path.read_bytes() == new


# ── the lock itself ─────────────────────────────────────────────────────────


def test_the_app_and_gridspine_hold_the_same_lock(client):
    from gridspine import netcdf_lock

    assert netcdf_lock.netcdf_lock() is PyPSAService.get_netcdf_io_lock()


def test_a_second_different_lock_is_refused():
    from gridspine import netcdf_lock

    netcdf_lock.use_lock(PyPSAService.get_netcdf_io_lock())  # the same one: fine
    with pytest.raises(RuntimeError, match="another netCDF lock"):
        netcdf_lock.use_lock(threading.RLock())
    assert netcdf_lock.netcdf_lock() is PyPSAService.get_netcdf_io_lock()


def test_gridspine_alone_reads_without_a_lock(tmp_path):
    path = tmp_path / "network.nc"
    with PyPSAService.get_netcdf_io_lock():
        hub_network().export_to_netcdf(path)
    code = (
        "import sys\n"
        "from gridspine.producers.pypsa_nodal import load_solved_network\n"
        "from gridspine import netcdf_lock\n"
        "assert netcdf_lock._lock is None and 'services' not in sys.modules\n"
        "print(len(load_solved_network(sys.argv[1]).loads))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(path)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.stdout.strip() == "1", done.stderr


def test_the_holder_reads_again_while_another_thread_waits(tmp_path):
    from gridspine.producers.pypsa_nodal import load_solved_network

    path = tmp_path / "network.nc"
    lock = PyPSAService.get_netcdf_io_lock()
    read = threading.Event()

    def other():
        load_solved_network(path)
        read.set()

    thread = threading.Thread(target=other, daemon=True)
    with lock:
        hub_network().export_to_netcdf(path)
        load_solved_network(path)
        thread.start()
        assert not read.wait(0.5)
    assert read.wait(30)
    thread.join()


# ── every other path ────────────────────────────────────────────────────────

# What reaches the netCDF library, and the app helpers that do so for a caller
# that holds the lock.
TOUCHES = {
    "export_to_netcdf",
    "import_from_netcdf",
    "to_netcdf",
    "open_dataset",
    "open_mfdataset",
    "open_dataarray",
    "open_datatree",
    "netCDF4",
    "h5netcdf",
    "h5py",
    "load_dataset",
    "load_dataarray",
    "Cutout",
    "HDFStore",
    "read_hdf",
    "to_hdf",
    "export_to_hdf5",
    "import_from_hdf5",
    "export_network_to_netcdf",
    "import_network_from_netcdf",
    "reserved_buses_in_netcdf",
    "invalid_names_in_netcdf",
    "_network_from_bytes",
}
LOCKS = {
    "PyPSAService.get_netcdf_io_lock()",
    "_netcdf_lock()",
    "ce._netcdf_lock()",
    "pending_io_lock()",
    "netcdf_lock()",
    "io_lock",
}
HELPER = (
    "a helper: every caller holds the lock, which this test checks by the helper's name"
)
CHILD = "runs in a spawned child process, which has its own HDF5 state"
BUILD = "a build script, never run by the server"
# {(file, function, what it calls): why it takes no lock itself}
ALLOWED = {
    (
        "services/pypsa_service.py",
        "export_network_to_netcdf",
        "export_to_netcdf",
    ): HELPER,
    ("services/pypsa_service.py", "export_network_to_netcdf", "to_netcdf"): HELPER,
    (
        "services/pypsa_service.py",
        "import_network_from_netcdf",
        "import_from_netcdf",
    ): HELPER,
    (
        "services/commercial/settlement_inputs.py",
        "reserved_buses_in_netcdf",
        "open_dataset",
    ): HELPER,
    ("services/component_names.py", "invalid_names_in_netcdf", "open_dataset"): HELPER,
    ("routers/compare.py", "_network_from_bytes", "import_from_netcdf"): HELPER,
    ("routers/compare.py", "_read_network_nowait", "_network_from_bytes"): (
        "takes the lock with acquire(blocking=False), never waiting"
    ),
    ("services/campus_electrical_service.py", "_saved_link", "open_dataset"): (
        "takes the lock with acquire(blocking=False), never waiting"
    ),
    ("services/profile_gen/atlite_source.py", "generate_frame", "Cutout"): (
        "given data already in memory, it opens no file"
    ),
    (
        "services/profile_gen/cutout_cache.py",
        "_atlite_month_downloader",
        "Cutout",
    ): CHILD,
    ("routers/io.py", "_excel_child", "Network"): CHILD,
    ("services/model_import_worker.py", "run", "export_network_to_netcdf"): CHILD,
    ("services/solver/process_uc.py", "_init_worker", "Network"): CHILD,
    ("project_templates/_build.py", "_export", "export_to_netcdf"): BUILD,
    ("project_templates/_build.py", "build_belgium", "Network"): BUILD,
}


PAUSES = (ast.Await, ast.Yield, ast.YieldFrom, ast.AsyncFor, ast.AsyncWith)


def scan(source: str) -> tuple[set, set]:
    """`{(function, what, line)}` of every netCDF touch outside a lock block, and
    `{(function, line)}` of every `await` or `yield` inside one. A lambda keeps
    the block it is written in; a nested function does not."""
    found, pauses = set(), set()

    def visit(node, function, held):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function, held = node.name, False
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            if held and isinstance(node, ast.AsyncWith):
                pauses.add((function, node.lineno))
            for item in node.items:  # in order: `with lock, open_dataset(p):`
                visit(item.context_expr, function, held)
                held = held or ast.unparse(item.context_expr) in LOCKS
            for child in node.body:
                visit(child, function, held)
            return
        name = getattr(node, "attr", None) or getattr(node, "id", None)
        opens = (
            isinstance(node, ast.Call)
            and (node.args or node.keywords)
            and (getattr(node.func, "attr", None) or getattr(node.func, "id", None))
            == "Network"
        )
        if not held and (name in TOUCHES or opens):
            found.add((function, "Network" if opens else name, node.lineno))
        if held and (isinstance(node, PAUSES) or getattr(node, "is_async", 0)):
            pauses.add((function, getattr(node, "lineno", 0)))
        for child in ast.iter_child_nodes(node):
            visit(child, function, held)

    visit(ast.parse(source), "<module>", False)
    return found, pauses


def runtime_files():
    # Tests and command-line scripts: the server runs none of them.
    skip = {"tests", "smoke", "tools", ".venv", "node_modules"}
    for root in (BACKEND, REPO / "gridspine"):
        for path in sorted(root.rglob("*.py")):
            rel = path.relative_to(root if root == BACKEND else REPO)
            if not skip & set(rel.parts):
                yield rel.as_posix(), path


def test_every_netcdf_path_holds_the_lock_or_says_why_not():
    sites, pauses = {}, []
    for rel, path in runtime_files():
        found, paused = scan(path.read_text(encoding="utf-8"))
        for function, what, line in found:
            sites.setdefault((rel, function, what), []).append(line)
        pauses += [f"{rel}:{line} in {function}" for function, line in paused]
    new = sorted(
        f"{rel}:{lines} {what} in {function}"
        for (rel, function, what), lines in sites.items()
        if (rel, function, what) not in ALLOWED or len(lines) > 1  # a row is one call
    )
    assert not new, (
        "netCDF work outside the process-wide lock can crash the API. Take "
        f"PyPSAService.get_netcdf_io_lock() (gridspine: netcdf_lock()) at: {new}"
    )
    stale = sorted(set(ALLOWED) - set(sites))
    assert not stale, f"ALLOWED rows that no longer match any code: {stale}"
    assert not pauses, (
        "an await or a yield while holding the netCDF lock lets another coroutine "
        f"of the same thread in: {pauses}"
    )


@pytest.mark.parametrize(
    ("body", "found"),
    [
        ("return pypsa.Network(str(p))", {"Network"}),
        ("return pypsa.Network()", set()),
        ("n.import_from_netcdf(p)", {"import_from_netcdf"}),
        ("return atlite.Cutout(path=p)", {"Cutout"}),
        ("with xr.open_dataset(p) as ds:\n  pass", {"open_dataset"}),
        ("with pending_io_lock(), xr.open_dataset(p) as ds:\n  pass", set()),
        ("with xr.open_dataset(p) as ds, pending_io_lock():\n  pass", {"open_dataset"}),
        ("with netcdf_lock():\n  w(p, lambda t: n.export_to_netcdf(t))", set()),
        ("with netcdf_lock():\n  def g():\n   n.to_netcdf(p)", {"to_netcdf"}),
        ("with netcdf_lock():\n  pass\n return xr.load_dataset(p)", {"load_dataset"}),
        ("return netCDF4.Dataset(p)", {"netCDF4"}),
        ("with other():\n  return xr.open_mfdataset(p)", {"open_mfdataset"}),
    ],
)
def test_the_check_sees_a_path_outside_the_lock(body, found):
    assert {what for _, what, _ in scan(f"def f(n, p):\n {body}")[0]} == found


@pytest.mark.parametrize(
    ("body", "paused"),
    [
        ("with netcdf_lock():\n  await x()", True),
        ("with netcdf_lock():\n  yield p", True),
        ("with netcdf_lock():\n  return [i async for i in x()]", True),
        ("with netcdf_lock():\n  async with x():\n   pass", True),
        ("with netcdf_lock():\n  pass\n await x()", False),
        ("with other():\n  await x()", False),
    ],
)
def test_the_check_sees_a_pause_inside_the_lock(body, paused):
    assert bool(scan(f"async def f(p):\n {body}")[1]) == paused
