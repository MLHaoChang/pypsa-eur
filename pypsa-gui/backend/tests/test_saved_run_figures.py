"""What a saved project says of its last run is read as numbers and a text, or as not there."""

import json

import pytest

from services.pypsa_service import PyPSAService
from tests.conftest import build_network
from tests.test_solve_queue import _save_project

HALF = "\ud800"  # half of a surrogate pair: UTF-8 can't write it
CONDITIONS = [HALF, "x" * 10**6, 5, ["optimal"], {"a": 1}]
NUMBERS = [10**400, float("inf"), float("nan"), "text", HALF, [1.0], {"a": 1}, True]
ODD = [
    *(("condition", v) for v in CONDITIONS),
    *((key, v) for key in ("objective", "solve_time") for v in NUMBERS),
]


@pytest.fixture
def saved(client, install_network, tmp_projects_dir, project_storage_dir, session_ctx):
    """A solved project on disk, and one that is open."""
    n = build_network()
    n.optimize(solver_name="highs")
    install_network(n, name="saved")
    _save_project(client, "saved")
    made = client.post("/api/projects/saved/snapshots", json={"label": "s"})
    assert made.status_code == 200, made.text
    install_network(build_network(), name="open")
    for key in [
        k for k, c in PyPSAService._contexts.items() if c.network.name != "open"
    ]:
        PyPSAService._contexts.pop(key)  # it is read from the disk again
    return project_storage_dir("saved")


def _write(path, **values):
    path.write_text(json.dumps(json.loads(path.read_text()) | values))


def _get(client, url):
    r = client.get(url)
    assert r.status_code == 200, (url, r.status_code, r.text[:200])
    assert len(r.content) < 200_000
    return r.json()


@pytest.mark.parametrize("key, odd", ODD, ids=map(str, range(2 * len(ODD))))
def test_a_value_that_is_none_reads_as_not_there(key, odd, client, saved):
    _write(saved / "metadata.json", **{"has_results": True, "objective": 1.0, key: odd})
    for snap in saved.glob("**/snapshot.json"):
        _write(snap, objective=odd)
    shown = _get(client, "/api/projects/saved/results_bundle")
    assert shown["available"]
    if key == "condition":
        assert shown["condition"] is None or len(shown["condition"]) <= 200
    else:
        assert shown[key] is None
    _get(client, "/api/projects/")
    _get(client, "/api/projects/saved/compare-state")
    (row,) = _get(client, "/api/projects/saved/snapshots")
    assert row["label"] == "s"
    r = client.post("/api/projects/saved/activate")
    assert r.status_code == 200, r.text
    status = _get(client, "/api/simulation/status")
    assert status["status"] == "completed"
    assert key == "condition" or status[key] is None


def test_the_figures_of_a_run_stay(client, saved):
    figures = {"objective": 12.5, "solve_time": 3, "condition": "time_limit"}
    _write(saved / "metadata.json", has_results=True, **figures)
    shown = _get(client, "/api/projects/saved/results_bundle")
    assert {k: shown[k] for k in figures} == figures
