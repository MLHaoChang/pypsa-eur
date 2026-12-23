"""REAL-RATE-1, the birth mark: `metadata.json["real_rate"] = {"born": true}` on a project made from a template that
states its inflation. It travels with the network like the template id, and an older project never gains one
(GK app (9), 22 December). Nothing reads it yet: the correction of saved projects does (REAL-RATE-2)."""

from __future__ import annotations

import json

import pytest

from services.solver_service import SolverConfig
from tests.test_real_rate import NINE

MARK = {"born": True}


@pytest.fixture
def meta(project_storage_dir):
    return lambda name: json.loads(
        (project_storage_dir(name) / "metadata.json").read_text()
    )


def make(client, name, tid="eh_microgrid"):
    r = client.post(f"/api/projects/from_template/{tid}", params={"name": name})
    assert r.status_code in (200, 201), r.text


@pytest.fixture
def born(client, project_storage_dir):
    make(client, "born")
    return "born"


@pytest.fixture
def old(client, project_storage_dir):
    """A template project from before the mark."""
    make(client, "old")
    path = project_storage_dir("old") / "metadata.json"
    data = json.loads(path.read_text())
    data.pop("real_rate", None)
    path.write_text(json.dumps(data))
    return "old"


def save(client, name, **params):
    r = client.post(f"/api/projects/{name}", params=params)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("tid", [*NINE, "eh_site"])
def test_a_project_made_from_a_template_with_an_inflation_is_marked(
    client, meta, project_storage_dir, tid
):
    make(client, "p", tid)
    assert meta("p")["real_rate"] == MARK
    stored = json.loads((project_storage_dir("p") / "solver_config.json").read_text())
    assert stored["inflation_rate"] == 0.02 and stored["annuity_rate_basis"] == "real"


def test_no_inflation_or_the_nominal_basis_gives_no_mark():
    """Never the mark without the inflation it speaks of."""
    from routers.projects import _real_rate_birth_mark

    assert _real_rate_birth_mark(SolverConfig()) == {}
    assert (
        _real_rate_birth_mark(
            SolverConfig(inflation_rate=0.02, annuity_rate_basis="nominal")
        )
        == {}
    )
    assert _real_rate_birth_mark(SolverConfig(inflation_rate=0.02)) == {
        "real_rate": MARK
    }


def copy_save(client, src):
    save(client, src)
    return src


def copy_save_as(client, src):
    save(client, "to", rebind=True)
    return "to"


def copy_save_a_copy(client, src):
    save(client, "to")
    return "to"


def copy_scenario(client, src):
    r = client.post(f"/api/projects/{src}/scenarios", json={"name": "to"})
    assert r.status_code == 201, r.text
    return "to"


def copy_bundle(client, src):
    data = client.get(f"/api/projects/{src}/bundle")
    assert data.status_code == 200, data.text
    r = client.post(
        "/api/projects/import_bundle?name=to",
        files={"file": ("p.zip", data.content, "application/zip")},
    )
    assert r.status_code == 200, r.text
    return "to"


def copy_restore(client, src):
    r = client.post(f"/api/projects/{src}/snapshots", json={"label": "v1"})
    assert r.status_code in (200, 201), r.text
    save(client, src)
    r = client.post(f"/api/projects/{src}/snapshots/{r.json()['id']}/restore")
    assert r.status_code == 200, r.text
    return src


COPIES = [
    copy_save,
    copy_save_as,
    copy_save_a_copy,
    copy_scenario,
    copy_bundle,
    copy_restore,
]


@pytest.mark.parametrize("way", COPIES)
def test_the_mark_travels(client, born, meta, way):
    name = way(client, born)
    assert meta(name)["real_rate"] == MARK
    assert client.post(f"/api/projects/{name}/activate").status_code == 200
    save(client, name)
    assert meta(name)["real_rate"] == MARK


@pytest.mark.parametrize("way", COPIES)
def test_an_older_project_never_gains_a_mark(client, old, meta, way):
    name = way(client, old)
    assert "real_rate" not in meta(name)
    assert client.post(f"/api/projects/{name}/activate").status_code == 200
    save(client, name)
    assert "real_rate" not in meta(name)


def test_a_forced_save_as_takes_the_sources_mark(client, born, old, meta):
    """`old` was made last, so it is open: its network over the marked project clears the mark."""
    save(client, "born", force=True, rebind=True)
    assert "real_rate" not in meta("born")


def test_a_forced_save_as_over_an_older_project_brings_the_mark(
    client, old, born, meta
):
    save(client, "old", force=True, rebind=True)
    assert meta("old")["real_rate"] == MARK


def test_a_save_keeps_a_mark_of_another_type_as_it_is(
    client, born, meta, project_storage_dir
):
    path = project_storage_dir("born") / "metadata.json"
    path.write_text(json.dumps({**meta("born"), "real_rate": "broken"}))
    save(client, "born")
    assert meta("born")["real_rate"] == "broken"
