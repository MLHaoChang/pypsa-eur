"""A network file is opened only when the values of its time series are numbers and its notes can be read."""

import io
import threading
import zipfile

import pandas as pd
import pypsa
import pytest
import xarray as xr

from services import change_log_service
from services.pypsa_service import PyPSAService
from tests.conftest import build_network
from tests.test_solve_queue import _save_project

ODD = {
    "loads_t_p_set": "text",
    "generators_t_p_max_pu": b"bytes",
}


@pytest.fixture
def saved(client, install_network, tmp_projects_dir, project_storage_dir, session_ctx):
    """A solved project "saved" on disk, another one open; the storage folder of the first."""
    n = build_network()
    n.generators_t.p_max_pu["gas"] = [1.0, 0.9, 1.0, 0.9]
    n.loads_t.p_set[n.loads.index[0]] = [90.0, 80.0, 90.0, 80.0]
    n.optimize(solver_name="highs")
    install_network(n, name="saved")
    _save_project(client, "saved")
    install_network(build_network(), name="open")
    for key in [
        k for k, c in PyPSAService._contexts.items() if c.network.name != "open"
    ]:
        PyPSAService._contexts.pop(key)  # it is read from the disk again
    return project_storage_dir("saved")


def _deep(levels):
    return '{"a": ' * levels + "1" + "}" * levels


NOTES = [
    "x",
    "[1]",
    "null",
    _deep(101),
    _deep(1_000),
    _deep(100_000),
    '{"a": "\\ud800"}',
    '{"\\ud800": 1}',
    '{"a": ' + "9" * 5_000 + "}",
]


def _with_values(path, table, value):
    with xr.open_dataset(path) as ds:
        ds = ds.load()
    if table == "meta":
        ds.attrs[table] = value
        return ds.to_netcdf(path)
    assert table in ds
    ds[table] = ds[table].astype(object)
    ds[table][:] = value
    ds[table].encoding = {}
    ds.to_netcdf(path)


def _open(client):
    """The generators of the open network and the project it belongs to."""
    r = client.get("/api/network/generators")
    assert r.status_code == 200 and r.json()
    return r.json(), PyPSAService.get_binding()


def _refused(answer, why):
    assert answer.status_code == 422, answer.text
    detail = answer.json()["detail"]
    assert detail["error_kind"] == "import_unreadable"
    assert why in detail["message"]


@pytest.mark.parametrize(
    "table, value, why",
    [(t, v, "values that are not numbers") for t, v in ODD.items()]
    + [("meta", v, "the notes saved with the network") for v in NOTES],
    ids=list("abcdefghijk"),
)
def test_a_file_that_cannot_be_read_is_refused_wherever_it_is_opened(
    table, value, why, client, saved
):
    bundle = client.get("/api/projects/saved/bundle").content
    _with_values(saved / "network.nc", table, value)
    data = (saved / "network.nc").read_bytes()

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(bundle)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            if name != "manifest.json":
                new.writestr(name, data if name == "network.nc" else old.read(name))
    before = _open(client)
    _refused(client.post("/api/io/import/netcdf", files={"file": ("n.nc", data)}), why)
    _refused(
        client.post(
            "/api/projects/import_bundle",
            params={"name": "new"},
            files={"file": ("b.zip", out.getvalue())},
        ),
        why,
    )
    assert _open(client) == before
    assert "new" not in {p["name"] for p in client.get("/api/projects/").json()}
    _refused(client.post("/api/projects/saved/activate"), why)
    _refused(client.get("/api/projects/saved"), why)
    assert _open(client) == before


@pytest.mark.parametrize(
    "table, value",
    [("generators_t_p", "text"), ("buses_t_marginal_price", "1.0")],
    ids=["a", "b"],
)
def test_results_that_cannot_be_read_are_left_out_and_said_once(
    table, value, client, saved
):
    _with_values(saved / "network.nc", table, value)
    change_log_service.clear()
    for _ in range(2):
        r = client.post("/api/projects/saved/activate")
        assert r.status_code == 200, r.text
        PyPSAService._contexts.clear()
    assert client.get("/api/projects/saved").status_code == 200
    n = PyPSAService.read_network_file(saved / "network.nc")
    assert n.generators_t.p.empty and n.buses_t.marginal_price.empty
    assert list(n.loads_t.p_set.iloc[:, 0]) == [90.0, 80.0, 90.0, 80.0]
    said = [e for e in change_log_service.get_all() if "left out" in e["description"]]
    assert len(said) == 1
    assert n._objective is None and not n.generators.p_nom_opt.any()
    r = client.get("/api/projects/saved/results-summary")
    assert r.status_code == 200 and r.json()["has_solve"] is False


@pytest.mark.parametrize("notes", ["{}", _deep(100)], ids=list("ab"))
def test_a_solved_project_opens_as_before(notes, client, saved):
    _with_values(saved / "network.nc", "meta", notes)
    r = client.post("/api/projects/saved/activate")
    assert r.status_code == 200, r.text
    r = client.get("/api/projects/saved/results_bundle")
    assert r.status_code == 200 and r.json()["available"]


@pytest.mark.parametrize(
    "name, old, new, why",
    [
        ("generators-p_max_pu.csv", "0.9", "abc", "values that are not numbers"),
        ("meta.json", "{}", _deep(101), "the notes saved with the network"),
    ],
    ids=["a", "b"],
)
def test_a_folder_of_tables_that_cannot_be_read_is_refused(
    name, old, new, why, client, saved, tmp_path
):
    n = pypsa.Network(saved / "network.nc")
    n.meta = {}
    n.export_to_csv_folder(tmp_path / "csv")
    text = (tmp_path / "csv" / name).read_text()
    assert old in text

    def zipped(content):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as zf:
            for path in (tmp_path / "csv").iterdir():
                zf.writestr(
                    path.name, content if path.name == name else path.read_bytes()
                )
        return client.post(
            "/api/io/import/csv", files={"file": ("n.zip", out.getvalue())}
        )

    _refused(zipped(text.replace(old, new)), why)
    assert zipped(text).status_code == 200


def test_a_saved_version_is_restored_over_a_file_that_cannot_be_read(client, saved):
    r = client.post("/api/projects/saved/snapshots", json={"label": "good"})
    good = r.json()["id"]
    _with_values(saved / "network.nc", "loads_t_p_set", "text")
    _refused(client.post("/api/projects/saved/activate"), "values that are not numbers")
    r = client.post("/api/projects/saved/snapshots", json={"label": "bad"})
    bad = r.json()["id"]

    r = client.post(f"/api/projects/saved/snapshots/{good}/restore")
    assert r.status_code == 200, r.text
    assert client.get("/api/projects/saved/results_bundle").json()["available"]
    kept = (saved / "network.nc").read_bytes()
    before = _open(client)
    r = client.post(f"/api/projects/saved/snapshots/{bad}/restore")
    _refused(r, "values that are not numbers")
    assert (saved / "network.nc").read_bytes() == kept
    assert _open(client) == before


@pytest.fixture
def during_the_read(monkeypatch):
    """Runs what it is given while the next network file is read, before or after its content."""

    def install(before=None, after=None):
        read = PyPSAService.import_network_from_netcdf

        def reads(n, path):
            monkeypatch.setattr(
                PyPSAService, "import_network_from_netcdf", staticmethod(read)
            )
            if before:
                before(path)
            read(n, path)
            if after:
                after()

        monkeypatch.setattr(
            PyPSAService, "import_network_from_netcdf", staticmethod(reads)
        )

    return install


@pytest.fixture
def worker():
    """A thread that works until the test ends it."""
    end = threading.Event()
    thread = threading.Thread(target=end.wait, args=(60,), daemon=True)
    thread.start()
    thread.end = lambda: (end.set(), thread.join(10))
    yield thread
    thread.end()


@pytest.fixture
def edited(client, saved):
    """The project "saved", open with one edit that can be undone; its context."""
    assert client.post("/api/projects/saved/activate").status_code == 200
    row = {"name": "gas", "bus": _open(client)[0][0]["bus"], "p_nom": 123.0}
    r = client.put("/api/network/generators/gas", json=row)
    assert r.status_code == 200, r.text
    assert _steps(client) == 1 and _p_nom(client) == 123.0
    (ctx,) = [c for c in PyPSAService._contexts.values() if c.loaded_project == "saved"]
    return ctx


def _steps(client):
    return client.get("/api/network/undo/info").json()["depth"]


def _p_nom(client):
    return next(g for g in _open(client)[0] if g["name"] == "gas")["p_nom"]


def test_an_undo_that_cannot_be_read_changes_nothing(client, edited, during_the_read):
    during_the_read(before=lambda path: _with_values(path, "loads_t_p_set", "text"))
    _refused(client.post("/api/network/undo"), "values that are not numbers")
    assert (_steps(client), _p_nom(client)) == (1, 123.0)
    assert client.post("/api/network/undo").status_code == 200
    assert (_steps(client), _p_nom(client) == 123.0) == (0, False)


@pytest.mark.parametrize("what", ["a study", "a solve"])
def test_an_undo_is_refused_when_a_run_starts_meanwhile(
    what, client, edited, during_the_read, worker
):
    started = (
        {"fmea_sweep": {"status": "running", "thread": worker}}
        if what == "a study"
        else {"status": "running", "thread": worker}
    )
    during_the_read(after=lambda: edited.solver_state.update(started))
    r = client.post("/api/network/undo")
    assert r.status_code == 409 and "Nothing to undo" not in r.text
    worker.end()
    edited.solver_state.update(status="completed", fmea_sweep=None)
    assert (_steps(client), _p_nom(client)) == (1, 123.0)
    # The run ends where the page looks.
    assert client.get("/api/simulation/status").json()["status"] == "completed"
    assert client.post("/api/network/undo").status_code == 200


def test_an_undo_keeps_a_study_that_ends_meanwhile(client, edited, during_the_read):
    study = {"status": "completed", "result": {"value": 1}}
    during_the_read(after=lambda: edited.solver_state.update(eh_study=study))
    assert client.post("/api/network/undo").status_code == 200
    (ctx,) = [c for c in PyPSAService._contexts.values() if c.loaded_project == "saved"]
    assert ctx is not edited and ctx.solver_state["eh_study"] == study


def test_a_restore_is_refused_before_it_writes_when_a_study_starts_meanwhile(
    client, saved, edited, during_the_read, worker
):
    _save_project(client, "saved")  # nothing left that the restore would save first
    made = client.post("/api/projects/saved/snapshots", json={"label": "s"}).json()
    n = pypsa.Network(saved / "network.nc")
    n.generators.loc["gas", "p_nom"] = 7.0
    path = next(saved.glob(f"**/{made['id']}/network.nc"))
    n.export_to_netcdf(path)
    running = {"fmea_sweep": {"status": "running", "thread": worker}}
    during_the_read(after=lambda: edited.solver_state.update(running))
    r = client.post(f"/api/projects/saved/snapshots/{made['id']}/restore")
    assert r.status_code == 409, r.text
    assert pypsa.Network(saved / "network.nc").generators.p_nom["gas"] != 7.0
    worker.end()
    edited.solver_state.update(fmea_sweep=None)
    r = client.post(f"/api/projects/saved/snapshots/{made['id']}/restore")
    assert r.status_code == 200, r.text
    assert _p_nom(client) == 7.0


def test_a_load_names_the_change_when_a_study_starts_meanwhile(
    client, edited, during_the_read, worker
):
    running = {"fmea_sweep": {"status": "running", "thread": worker}}
    during_the_read(after=lambda: edited.solver_state.update(running))
    r = client.get("/api/projects/saved")
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_changed_while_opening"


def test_true_and_false_with_missing_values_are_numbers(client, saved):
    n = pypsa.Network(saved / "network.nc")
    marks = pd.Series([True, None, False, True], index=n.snapshots, dtype=object)
    n.generators_t["on"] = pd.DataFrame({"gas": marks})
    n.export_to_netcdf(saved / "network.nc")
    assert client.post("/api/projects/saved/activate").status_code == 200
