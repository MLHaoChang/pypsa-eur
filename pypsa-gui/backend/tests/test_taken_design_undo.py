"""The stored undo of a taken design, and the shape ``taken`` that reads it."""

# ruff: noqa: F811  (the imported fixture is every test's argument)
from __future__ import annotations

import hashlib
import io
import json
import pathlib
import shutil
import zipfile

import pytest

from services import legacy_import
from services.integrated_design import taken
from services.pypsa_service import PyPSAService
from tests.test_integrated_design_take import (  # noqa: F401  (fixtures)
    CASES,
    edit,
    everything,
    listed,
    opened,
    project,
    same,
    use,
)

ONE = ("eh_datacenter", {"genset_new": 1})


def take_it(client, opened, tid, counts):
    name, ctx, _ = opened(tid, counts)
    save(client, name)  # the files on disk hold the project as it is
    before = held(ctx)
    r = use(client, name, listed(client, name)["seen"])
    assert r.status_code == 200, r.text
    assert r.json()["stored_undo"] is True
    return name, before


def save(client, name):
    r = client.post(f"/api/projects/{name}")
    assert r.status_code < 300, r.text


def held(ctx) -> dict:
    """``everything``, without the record itself, which stays."""
    out = everything(ctx)
    out["files"] = {
        k: v
        for k, v in out["files"].items()
        if k != "metadata.json"  # its save time
    }
    return out


def reopen(client, name):
    """Save, drop the open project with its in-memory undo, and open it again."""
    save(client, name)
    PyPSAService.get_active_context().undo.stack.clear()
    r = client.get(f"/api/projects/{name}")
    assert r.status_code == 200, r.text
    PyPSAService.get_active_context().undo.stack.clear()


def undo(client, name):
    return client.post("/api/network/integrated-design/undo", json={"project": name})


def shape(client, name):
    r = client.get(f"/api/projects/{name}/shapes/taken")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("tid, counts", CASES)
def test_the_stored_undo_brings_all_back_after_a_save_and_a_reopen(
    client, opened, tid, counts
):
    name, before = take_it(client, opened, tid, counts)
    reopen(client, name)
    assert shape(client, name)["undo"] == taken.CAN
    r = undo(client, name)
    assert r.status_code == 200, r.text
    save(client, name)
    assert same(before, held(project(name))) == []
    assert shape(client, name)["undo"] == taken.NOT_TAKEN
    assert undo(client, name).status_code == 422


def test_without_a_reopen_the_stored_undo_takes_the_step_with_it(client, opened):
    tid, counts = ONE
    name, before = take_it(client, opened, tid, counts)
    steps = len(project(name).undo.stack)
    assert undo(client, name).status_code == 200
    save(client, name)
    assert same(before, held(project(name))) == []
    assert len(project(name).undo.stack) == steps - 1


def test_after_a_later_change_nothing_is_undone(client, opened):
    name, _ = take_it(client, opened, *ONE)
    edit(client, "genset_new (unit 1)", mttr_hours=48.0)
    now = everything(project(name))
    assert shape(client, name)["undo"] == taken.CHANGED
    r = undo(client, name)
    assert r.status_code == 422 and "changed since" in r.text
    assert same(now, everything(project(name))) == []


@pytest.mark.parametrize(
    "change",
    [
        lambda ctx: ctx.network.buses.__setitem__("x", ctx.network.buses["x"] + 1),
        lambda ctx: ctx.network.meta.__setitem__("energization", {"a": 1}),
        lambda ctx: ctx.network.loads.__setitem__(
            "p_set", ctx.network.loads["p_set"] + 1
        ),
        lambda ctx: (pathlib.Path(ctx.storage_dir) / "island_config.json").write_text(
            "{}"
        ),
        lambda ctx: ctx.network.generators.__setitem__("control", "Slack"),
        lambda ctx: ctx.network.buses.__setitem__("control", "PV"),
    ],
    ids=["position", "record", "value", "island file", "unit control", "bus control"],
)
def test_what_undo_would_put_back_counts_as_a_change(client, opened, change):
    name, _ = take_it(client, opened, *ONE)
    assert taken.status(project(name), project(name).storage_dir) == taken.CAN
    change(project(name))
    assert taken.status(project(name), project(name).storage_dir) == taken.CHANGED


def test_the_shape_says_what_was_taken(client, opened):
    name, _ = take_it(client, opened, *ONE)
    body = shape(client, name)
    assert body["taken"] is True and body["units"] == [{"name": "genset_new (unit 1)"}]
    assert body["at"] and body["undo"] == taken.CAN


@pytest.mark.parametrize("file", ["record.json", "before.json", "before.nc"])
def test_a_damaged_record_refuses_and_is_no_server_error(client, opened, file):
    name, _ = take_it(client, opened, *ONE)
    path = pathlib.Path(project(name).storage_dir) / taken.FOLDER / file
    path.write_bytes(b"[" * 100)
    now = everything(project(name))
    assert shape(client, name)["undo"] in (taken.DAMAGED, taken.CAN)
    assert undo(client, name).status_code == 422
    assert same(now, everything(project(name))) == []


def test_an_older_take_cannot_be_undone(client, opened):
    name, _ = take_it(client, opened, *ONE)
    taken.drop(project(name).storage_dir)
    assert shape(client, name)["undo"] == taken.NEVER
    assert undo(client, name).status_code == 422


def test_a_record_that_cannot_be_written_does_not_stop_the_take(
    client, opened, monkeypatch
):
    from services import undo_service

    name, ctx, _ = opened(*ONE)
    seen = listed(client, name)["seen"]
    monkeypatch.setattr(taken, "fingerprint", lambda *a: None)
    r = use(client, name, seen)
    assert r.status_code == 200 and r.json()["stored_undo"] is False
    assert not (pathlib.Path(project(name).storage_dir) / taken.FOLDER).exists()
    assert (
        undo_service is not None and client.post("/api/network/undo").status_code == 200
    )


def test_copies_of_the_project_carry_no_record(client, opened):
    name, _ = take_it(client, opened, *ONE)
    r = client.get(f"/api/projects/{name}/bundle")
    assert r.status_code == 200, r.text
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert not [n for n in names if taken.FOLDER in n]
    org = pathlib.Path(project(name).storage_dir).parent
    records = sorted(org.rglob(taken.FOLDER))
    r = client.post(f"/api/projects/{name}/scenarios", json={"name": "child"})
    assert r.status_code < 300, r.text
    assert sorted(org.rglob(taken.FOLDER)) == records


@pytest.mark.parametrize("tid, counts", CASES)
def test_a_solve_does_not_count_as_a_change(client, opened, tid, counts):
    from tests.test_ic_sensitivity_e2e import _solve

    name, before = take_it(client, opened, tid, counts)
    _solve(client)
    reopen(client, name)
    assert taken.status(project(name), project(name).storage_dir) == taken.CAN
    assert undo(client, name).status_code == 200
    save(client, name)
    assert held(project(name))["meta"] == before["meta"]


def test_after_the_memory_undo_it_is_not_taken(client, opened):
    name, _ = take_it(client, opened, *ONE)
    assert client.post("/api/network/undo").status_code == 200
    assert shape(client, name)["undo"] == taken.NOT_TAKEN


def test_a_run_that_starts_after_the_first_look_stops_the_undo(
    client, opened, monkeypatch
):
    from services import solve_queue

    name, _ = take_it(client, opened, *ONE)
    now = everything(project(name))
    real, jobs = taken.undo, []
    monkeypatch.setattr(solve_queue.solve_queue, "list_jobs", lambda: jobs)

    def and_then_a_run(ctx, directory, idle):
        jobs.append({"project_key": ctx.registry_key, "status": "running"})
        return real(ctx, directory, idle)

    monkeypatch.setattr(taken, "undo", and_then_a_run)
    r = undo(client, name)
    assert r.status_code == 409 and "under way" in r.text, r.text
    assert same(now, everything(project(name))) == []


@pytest.mark.parametrize(
    "where, wrong",
    [
        (("user_ts",), ["x"]),
        (("template_meta",), 3),
        (("profile_cutouts",), ["x"]),
        (("candidate_config",), {"nope": {}}),
        (("candidate_config",), {"finance": 3}),
        (("unit_sizes",), ["x"]),
        (("taken",), ["x"]),
        (("taken", "new"), 3),
        (("taken", "gone"), [1]),
        (("taken", "id"), 3),
        (("taken", "config"), ["x"]),
        (("taken", "island"), "WyJ4Il0="),  # ["x"]
    ],
)
def test_a_field_of_the_wrong_kind_cannot_be_read_and_changes_nothing(
    client, opened, where, wrong
):
    name, _ = take_it(client, opened, *ONE)
    folder = pathlib.Path(project(name).storage_dir) / taken.FOLDER
    before = json.loads((folder / "before.json").read_bytes())
    inner = before
    for key in where[:-1]:
        inner = inner[key]
    inner[where[-1]] = wrong
    data = json.dumps(before).encode()
    (folder / "before.json").write_bytes(data)
    record = json.loads((folder / "record.json").read_text())
    record["before.json"] = hashlib.sha256(data).hexdigest()
    (folder / "record.json").write_text(json.dumps(record))
    now = everything(project(name))
    r = undo(client, name)
    assert r.status_code == 422 and "cannot be read" in r.text, r.text
    assert same(now, everything(project(name))) == []


def test_the_import_of_a_folder_leaves_the_record_behind(tmp_path):
    source, staged = tmp_path / "source", tmp_path / "staged"
    for folder in (source, source / "child"):
        (folder / taken.FOLDER.upper()).mkdir(parents=True)
        (folder / taken.FOLDER.upper() / "record.json").write_text("{}")
        (folder / "network.nc").write_bytes(b"n")
    shutil.copytree(source, staged, ignore=legacy_import._skip_report_locks(source))
    assert not [p for p in staged.rglob("*") if p.name.casefold() == taken.FOLDER]
    assert legacy_import._verify_copy(source, staged) is None
    kept = tmp_path / "kept"
    ignore = legacy_import._skip_report_locks(source, keep_undo=True)
    shutil.copytree(source, kept, ignore=ignore)
    assert (kept / taken.FOLDER.upper() / "record.json").is_file()
