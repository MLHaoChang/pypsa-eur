# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""An integrated design travels with its project, shows nowhere else, and is kept by every other writer of the study
chain (P0)."""

import dataclasses
import json

import pytest

from services import study_chain
from services.integrated_design import inputs, store
from services.study_chain import feedback_store, pq_record
from services.study_chain import record as R
from tests import test_integrated_design_contracts as made
from tests import test_study_chain_routes as chain

key_of, ctx_of, net_of = chain.key_of, chain.ctx_of, chain.net_of
RESULT = made.result(inputs=())


def _stored(d):
    return json.loads((d / "metadata.json").read_text())["study_chain"]


@pytest.fixture
def designed(client, api_project, project_storage_dir, ctx_of, tmp_path):
    """An open, saved project with a stored design: its name and its folder."""
    name = api_project("designed")
    assert client.post(f"/api/projects/{name}").status_code == 200
    d = project_storage_dir(name)
    before = client.get(f"/api/projects/{name}/flow").json(), chain._chain(client, name)
    taken = inputs.take(ctx_of(name), d, tmp_path / "run")
    kw = dict(
        network_fingerprint=taken.network_fingerprint,
        files=taken.files,
        pins=taken.pins,
    )
    goal = {"upgrade": dict(judged=study_chain.stage_limits(d, "upgrade"))}
    records = {
        s: store.record_step(d, s, **kw, **goal.get(s, {})) for s in R.DESIGN.stages
    }
    store.store_result(d, RESULT, records)
    return name, d, before


def _read(d, ctx=None):
    return store.read(d, dataclasses.replace(inputs.now(d, ctx), inputs=()))


def test_a_design_is_current_right_after_its_run_and_after_a_save(
    client, designed, ctx_of
):
    name, d, _ = designed
    assert (_read(d, ctx_of(name)).state, _read(d).state) == (
        store.CURRENT,
        store.UNKNOWN,
    )
    before = json.dumps(_stored(d))
    assert client.post(f"/api/projects/{name}").status_code == 200
    assert json.dumps(_stored(d)) == before
    got = _read(d, ctx_of(name))
    assert (got.state, got.because) == (store.CURRENT, ())


def test_a_design_run_shows_in_no_study_step(client, designed):
    name, _, (flow, stages) = designed
    assert client.get(f"/api/projects/{name}/flow").json() == flow
    assert chain._chain(client, name) == stages and stages["started"] is False


@pytest.mark.parametrize("rebind", [False, True], ids=["save-a-copy", "save-as"])
def test_a_copy_carries_the_design(client, project_storage_dir, designed, rebind):
    name, d, _ = designed
    copy = f"designed_copy_{int(rebind)}"
    r = client.post(f"/api/projects/{copy}", params={"force": True, "rebind": rebind})
    assert r.status_code == 200, r.text
    assert _stored(project_storage_dir(copy)) == _stored(d)
    assert _read(project_storage_dir(copy)).result == RESULT


def test_export_and_import_carry_the_design(client, project_storage_dir, designed):
    name, d, _ = designed
    blob = client.get(f"/api/projects/{name}/bundle").content
    r = client.post(
        "/api/projects/import_bundle?name=designed_import",
        files={"file": ("d.pypsaproj.zip", blob, "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    back = r.json().get("imported") or r.json().get("name") or "designed_import"
    assert _stored(project_storage_dir(back)) == _stored(d)
    assert _read(project_storage_dir(back)).result == RESULT


def test_every_other_writer_of_the_chain_keeps_the_design(designed, monkeypatch):
    monkeypatch.setattr(pq_record, "validate", dict)
    _, d, _ = designed
    design = _stored(d)["design"]
    for write in (
        lambda: study_chain.record_stage(d, "inputs"),
        lambda: study_chain.mark_attempt(d, "load", R.FAILED, reason="x"),
        lambda: study_chain.store_basis(d, study_chain.study_basis(d)["basis"]),
        lambda: feedback_store.start(d, "run-1"),
        lambda: pq_record.write(d, {"any": 1}),
    ):
        write()
        assert _stored(d)["design"] == design
    assert study_chain.stored_state(d) == "readable"
