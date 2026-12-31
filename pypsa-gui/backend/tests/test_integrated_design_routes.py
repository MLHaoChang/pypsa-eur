# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""An integrated design travels with its project, shows nowhere else, and is kept by every other writer of the study
chain (P0)."""

import dataclasses
import json
import threading
import time

import pytest

from routers import integrated_design as route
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


def _in_use(ctx, seconds):
    """Another request holds the project's lock for ``seconds``."""
    held = threading.Event()

    def hold():
        with ctx.mutation_lock:
            held.set()
            time.sleep(seconds)

    t = threading.Thread(target=hold, daemon=True)
    t.start()
    assert held.wait(10)
    return t


def _read_as_the_page_does(d, ctx):
    return store.read(d, dataclasses.replace(route._now(ctx, d), inputs=()))


def test_another_read_at_the_same_moment_does_not_make_the_design_unknown(
    designed, ctx_of
):
    name, d, _ = designed
    t = _in_use(ctx_of(name), 0.2)
    assert _read_as_the_page_does(d, ctx_of(name)).state == store.CURRENT
    t.join(30)


def test_a_project_that_stays_in_use_reads_unknown_after_the_wait(
    designed, ctx_of, monkeypatch
):
    monkeypatch.setattr(study_chain, "QUIET_WAIT_S", 0.1)
    name, d, _ = designed
    t = _in_use(ctx_of(name), 3)
    assert _read_as_the_page_does(d, ctx_of(name)).state == store.UNKNOWN
    assert t.is_alive()
    t.join(30)


def test_a_project_replaced_during_the_read_is_not_read_as_the_new_one(
    designed, ctx_of, monkeypatch
):
    monkeypatch.setattr(study_chain, "superseded", lambda ctx, since: True)
    name, d, _ = designed
    assert _read_as_the_page_does(d, ctx_of(name)).state == store.UNKNOWN


def test_a_project_in_use_is_read_again_only_once_it_is_free(
    designed, ctx_of, monkeypatch
):
    name, d, _ = designed
    reads, now = [], inputs.now
    monkeypatch.setattr(inputs, "now", lambda *a: reads.append(a) or now(*a))
    t = _in_use(ctx_of(name), 0.3)
    route._now(ctx_of(name), d)
    t.join(30)
    assert len(reads) == 2


def test_a_project_that_is_not_open_is_not_waited_for(designed, monkeypatch):
    monkeypatch.setattr(route.time, "sleep", lambda s: pytest.fail("it waited"))
    assert _read_as_the_page_does(designed[1], None).state == store.UNKNOWN


def test_a_project_that_nobody_uses_is_read_once(designed, ctx_of, monkeypatch):
    monkeypatch.setattr(route.time, "sleep", lambda s: pytest.fail("it waited"))
    name, d, _ = designed
    assert _read_as_the_page_does(d, ctx_of(name)).state == store.CURRENT


def test_when_a_project_was_busy(designed, ctx_of):
    """Its network said so, or none of its own values could be read. One that cannot be read alone is no such case."""
    name, d, _ = designed
    free = inputs.now(d, ctx_of(name))
    own = (
        inputs.OUTAGE_INPUTS,
        inputs.SOLVED_SIZES,
        inputs.SETTINGS,
        inputs.SOLVE_RULES,
    )
    busy = study_chain.NetworkProbe(None, study_chain.BUSY)
    assert not inputs.was_busy(free)
    assert inputs.was_busy(dataclasses.replace(free, network=busy))
    pins = {**free.pins, **dict.fromkeys(own)}
    assert inputs.was_busy(dataclasses.replace(free, pins=pins))
    pins = {**free.pins, inputs.SETTINGS: None}
    assert not inputs.was_busy(dataclasses.replace(free, pins=pins))
