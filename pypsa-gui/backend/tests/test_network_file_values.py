"""A network file is opened only when the values of its time series are numbers and its notes can be read."""

import io
import zipfile

import pytest
import xarray as xr

from services.pypsa_service import PyPSAService
from tests.conftest import build_network
from tests.test_solve_queue import _save_project

ODD = {
    "generators_t_p": "text",
    "loads_t_p_set": "text",
    "generators_t_p_max_pu": b"bytes",
    "buses_t_marginal_price": "1.0",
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


NOTES = ["x", "[1]", "null", _deep(101), _deep(1_000), _deep(100_000)]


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


def _refused(answer, why):
    assert answer.status_code == 422, answer.text
    detail = answer.json()["detail"]
    assert detail["error_kind"] == "import_unreadable"
    assert why in detail["message"]


@pytest.mark.parametrize(
    "table, value, why",
    [(t, v, "values that are not numbers") for t, v in ODD.items()]
    + [("meta", v, "the notes saved with the network") for v in NOTES],
    ids=list("abcdefghij"),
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
    before = client.get("/api/network/summary").json()
    _refused(client.post("/api/io/import/netcdf", files={"file": ("n.nc", data)}), why)
    _refused(
        client.post(
            "/api/projects/import_bundle",
            params={"name": "new"},
            files={"file": ("b.zip", out.getvalue())},
        ),
        why,
    )
    assert client.get("/api/network/summary").json() == before
    assert "new" not in {p["name"] for p in client.get("/api/projects/").json()}
    _refused(client.post("/api/projects/saved/activate"), why)


@pytest.mark.parametrize("notes", ["{}", _deep(100)], ids=list("ab"))
def test_a_solved_project_opens_as_before(notes, client, saved):
    _with_values(saved / "network.nc", "meta", notes)
    r = client.post("/api/projects/saved/activate")
    assert r.status_code == 200, r.text
    r = client.get("/api/projects/saved/results_bundle")
    assert r.status_code == 200 and r.json()["available"]
