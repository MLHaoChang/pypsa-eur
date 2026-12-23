"""The backup/restore write gate (AA 39 (b), owner decision AA39-ROLLBACK-1).

GK B (79) plan GO conditions, by number:
1. one context: a switch between the note and the gate refuses, both unchanged;
2. the epoch's `try` opens right after `begin()`: a backup that raises leaves
   the epoch even, the network unchanged and the lock free;
3. a rollback leaves every context field as before, per tool (the edit counter
   and input generation stay bumped: cache invalidation only, condition 9);
4. the undo step is dropped by identity: only this call's own;
5. a durable read on the gate's own thread refuses at once;
8. over the size cap nothing is backed up: the extra edit reads partial
   `unstaged_size_cap`; the cap is pinned to the undo budget.
"""

# ruff: noqa: F811 - `baseline` is the imported fixture, taken by name

from __future__ import annotations

import hashlib
import pickle
import threading
import time

import pandas as pd
import pytest

from harness import outcomes, write_gate
from services import chat_tools, dirty_state, undo_service
from services.network_read import NetworkBusy, ctx_read
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_raise_and_extra import (
    UPDATE,
    _frames,
    _net,
    _result,
    _wrap,
)
from tests.test_workflow_tools import baseline, helpers_state  # noqa: F401


def _ctx():
    return PyPSAService.get_active_context()


def _set_bus_v_nom():
    _net().buses.at["B1", "v_nom"] = 220.0


def _canon(value):
    """Content, not object layout: equal frames pickle differently after a copy."""
    if isinstance(value, pd.DataFrame | pd.Series):
        frame = value.to_frame() if isinstance(value, pd.Series) else value
        return (
            type(value).__name__,
            repr(frame.index),
            repr(frame.columns),
            [str(t) for t in frame.dtypes],
            pickle.dumps(frame.to_numpy().tolist()),
        )
    if isinstance(value, dict):
        return sorted(((repr(k), _canon(v)) for k, v in value.items()))
    if isinstance(value, list | tuple | set | frozenset):
        items = [_canon(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, set | frozenset) else items
    return value


def _digest(value) -> str:
    try:
        return hashlib.sha256(pickle.dumps(_canon(value))).hexdigest()
    except Exception:  # noqa: BLE001 - an unpicklable field reads by repr
        return hashlib.sha256(repr(value).encode()).hexdigest()


# Fields a rollback may move, and why: the counters stay bumped (condition 9),
# the locks and the epoch are the gate's own, and the LRU stamp is no project state.
# (The chat state's session is the record of the call itself, so it is compared
# by identity, below: AA 49 item 4.)
_MOVES = {
    "network_revision",
    "input_generation",
    "edits",  # who changed the context: it only grows, like the two counters
    "mutation_lock",
    "solver_state_lock",
    "transient_lock",
    "write_epoch",
    "last_interacted_at",
}


def _fingerprint(ctx) -> dict:
    """Every context field a row write could touch, as a comparable digest."""
    out = {}
    for name, value in vars(ctx).items():
        if name in _MOVES:
            continue
        if name == "network":
            n = value
            out["network.id"] = id(n)
            out["network.state"] = _digest(
                outcomes.state_map(n, None)  # the user series are their own field
            )
            out["network.attrs"] = _digest(
                {k: v for k, v in vars(n).items() if k not in write_gate._NOT_DATA}
            )
            out["network.model"] = id(getattr(n, "_model", None))
        elif name == "chat_state":
            out["chat_state"] = (id(value), id(value.session), value.persist_path)
        elif name == "undo":
            out["undo"] = (
                len(value.stack),
                value.total_bytes,
                [id(e) for e in value.stack],
                value.pops,
            )
        else:
            out[name] = _digest(value)
    return out


# ── condition 3: every field back, per tool ─────────────────────────────────


def _seed_series():
    from services.user_timeseries import _user_ts

    _user_ts[("loads", "p_set", "L1")] = pd.Series([1.0, 2.0], index=_net().snapshots)


CALLS = [
    ("bulk_update_components", UPDATE),
    (
        "batch_create_components",
        {"component_class": "Load", "components": [{"name": "L2", "bus": "B1"}]},
    ),
    ("delete_component", {"component_class": "Load", "name": "L1"}),
    ("batch_delete_components", {"component_class": "Load", "names": ["L1"]}),
]


@pytest.mark.parametrize("tool, args", CALLS, ids=[c[0] for c in CALLS])
def test_a_rolled_back_write_leaves_every_context_field_as_before(
    baseline, monkeypatch, tool, args
):
    _seed_series()
    _net().meta["kept"] = {"a": 1}
    _net()._pypsa_gui_objective_scale = 2.0
    dirty_state.clear()
    ctx = _ctx()
    before = _fingerprint(ctx)
    revision, generation = ctx.network_revision, ctx.input_generation
    edits = ctx.edits.count
    epoch = ctx.write_epoch.value

    def extra():
        _set_bus_v_nom()
        n = _net()
        n.meta["kept"]["a"] = 2  # an attr the gate must restore (condition 11)
        n._pypsa_gui_objective_scale = 9.0
        n._ic_link_limits = {"new": 1}  # an attribute the handler added
        from services.user_timeseries import _user_ts

        _user_ts[("loads", "p_set", "L1")] = pd.Series([5.0, 5.0], index=n.snapshots)

    _wrap(monkeypatch, tool, after=extra)
    block = _result(_frames(monkeypatch, tool, args))["_outcome"]
    assert (block["outcome"], block["reason"]) == ("denied", "extra_edits"), block
    assert _fingerprint(ctx) == before
    assert not dirty_state.is_dirty(ctx)
    # Condition 9: the counters stay bumped; the epoch ended (even, moved by 2).
    assert ctx.network_revision == revision + 1
    assert ctx.input_generation > generation
    assert ctx.edits.count > edits
    assert ctx.write_epoch.value == epoch + 2


def test_a_clean_write_is_kept_and_marks_dirty(baseline, monkeypatch):
    dirty_state.clear()
    block = _result(_frames(monkeypatch, "bulk_update_components", UPDATE))["_outcome"]
    assert block["outcome"] == "completed"
    assert _net().generators.at["G1", "marginal_cost"] == 61.5
    assert dirty_state.is_dirty()
    assert _ctx().write_epoch.value % 2 == 0


def test_a_write_naming_a_new_carrier_keeps_the_carrier_it_creates(
    baseline, monkeypatch
):
    # Setting `carrier` to a name the network lacks adds that Carrier row
    # (carrier_catalog.ensure_carrier): implied by the call, not an extra edit.
    args = {
        "component_class": "Generator",
        "names": ["G1"],
        "updates": {"carrier": "biogas2"},
    }
    assert "biogas2" not in _net().carriers.index
    block = _result(_frames(monkeypatch, "bulk_update_components", args))["_outcome"]
    assert block["outcome"] == "completed"
    assert _net().generators.at["G1", "carrier"] == "biogas2"
    assert "biogas2" in _net().carriers.index


def test_a_rollback_keeps_the_dirty_flag_when_already_dirty(baseline, monkeypatch):
    dirty_state.mark_dirty()
    _wrap(monkeypatch, "bulk_update_components", after=_set_bus_v_nom)
    _frames(monkeypatch, "bulk_update_components", UPDATE)
    assert dirty_state.is_dirty()


# ── condition 4: the undo step, by identity ─────────────────────────────────


def _two_writes(monkeypatch, first_extra: bool, second_extra: bool):
    from harness.loop import dispatch_tool_call
    from harness.session import ChatSession
    import uuid

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    session = ChatSession()
    real = chat_tools.DISPATCHERS["bulk_update_components"]
    blocks = []
    for extra, value in ((first_extra, 61.5), (second_extra, 62.5)):

        def handler(_extra=extra, **kw):
            out = real(**kw)
            if _extra:
                _set_bus_v_nom()
            return out

        monkeypatch.setitem(chat_tools.DISPATCHERS, "bulk_update_components", handler)
        args = {**UPDATE, "updates": {"marginal_cost": value}}
        for event, data in dispatch_tool_call(
            session,
            {"id": uuid.uuid4().hex, "name": "bulk_update_components", "input": args},
            [],
            guided=True,
        ):
            if event == "tool_pending_confirmation":
                session.record_decision(data["confirmation_token"], "approve")
            if event == "tool_result":
                blocks.append(data["result"]["_outcome"]["outcome"])
    return session, blocks


def test_a_denied_second_write_keeps_the_first_writes_undo_step(baseline, monkeypatch):
    depth = undo_service.depth()
    session, blocks = _two_writes(monkeypatch, False, True)
    assert blocks == ["completed", "denied"]
    assert undo_service.depth() == depth + 1  # the turn's one step survives
    assert _net().generators.at["G1", "marginal_cost"] == 61.5
    netcdf = undo_service.peek()
    assert netcdf is not None  # and it is the state before the first write
    assert _ctx().undo in session._undo_snapshotted


def test_a_denied_first_write_drops_its_own_step_and_the_next_write_pushes(
    baseline, monkeypatch
):
    depth = undo_service.depth()
    session, blocks = _two_writes(monkeypatch, True, False)
    assert blocks == ["denied", "completed"]
    # The denied write's step went; the next write pushed its own.
    assert undo_service.depth() == depth + 1
    assert _net().generators.at["G1", "marginal_cost"] == 62.5


def test_discard_matches_by_identity_never_the_last_entry(baseline):
    first = undo_service.push(b"a", {})
    second = undo_service.push(b"a", {})  # equal payload, another entry
    assert undo_service.discard(first) is True
    assert undo_service.discard(first) is False
    u = _ctx().undo
    assert any(e is second for e in u.stack)
    assert not any(e is first for e in u.stack)


# ── condition 1: one context ────────────────────────────────────────────────


def _loop_seams():
    """What the loop does before the gate: the dirty mark and the undo push."""
    dirty_state.mark_dirty()
    return undo_service.push(b"before", {})


def test_a_project_switch_before_the_gate_refuses_and_changes_neither(
    baseline, monkeypatch
):
    ctx = _ctx()
    other = PyPSAService.build_context()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    dirty_state.clear()
    before, other_before = _fingerprint(ctx), _fingerprint(other)
    token = _loop_seams()
    ran = []

    def handler():
        ran.append(True)
        chat_tools.bulk_update_components("Generator", ["G1"], {"marginal_cost": 61.5})

    monkeypatch.setattr(
        PyPSAService, "get_active_context", classmethod(lambda c: other)
    )
    with pytest.raises(write_gate.ProjectSwitched):
        write_gate.wrap(handler, note, undo_token=token, dirty_before=False)()
    monkeypatch.undo()
    assert ran == []
    assert note["gate"]["refused"] == "project_switched_mid_turn"
    assert _fingerprint(ctx) == before
    assert _fingerprint(other) == other_before
    assert ctx.write_epoch.value % 2 == 0


# ── condition 2: the backup raises ──────────────────────────────────────────


def test_a_backup_that_raises_leaves_the_epoch_even_and_the_lock_free(
    baseline, monkeypatch
):
    ctx = _ctx()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    dirty_state.clear()
    before = _fingerprint(ctx)
    token = _loop_seams()

    def no_memory(_ctx):
        raise MemoryError

    monkeypatch.setattr(write_gate, "backup", no_memory)
    with pytest.raises(MemoryError):
        write_gate.wrap(
            lambda: pytest.fail("ran without a backup"),
            note,
            undo_token=token,
            dirty_before=False,
        )()
    assert ctx.write_epoch.value % 2 == 0
    assert _fingerprint(ctx) == before
    free = []

    def probe():
        got = ctx.mutation_lock.acquire(timeout=1)
        free.append(got)
        if got:
            ctx.mutation_lock.release()

    t = threading.Thread(target=probe)
    t.start()
    t.join()
    assert free == [True]


# ── condition 5: the epoch's own thread ─────────────────────────────────────


def test_a_durable_read_on_the_gate_thread_refuses_at_once(baseline):
    ctx = _ctx()
    note = outcomes.note_write("bulk_update_components", UPDATE)
    seen = []

    def handler():
        t0 = time.monotonic()
        try:
            ctx_read(ctx, lambda n: pytest.fail("read inside its own write"))
        except NetworkBusy:
            seen.append(time.monotonic() - t0)
        chat_tools.bulk_update_components("Generator", ["G1"], {"marginal_cost": 61.5})

    write_gate.wrap(handler, note)()
    assert len(seen) == 1 and seen[0] < 1.0  # never the 5 s wait on itself
    assert ctx.write_epoch.value % 2 == 0


def test_a_reader_on_another_thread_still_reads_after_the_write(baseline):
    ctx = _ctx()
    assert ctx_read(ctx, lambda n: n.generators.at["G1", "marginal_cost"]) == 10


# ── condition 8: the size cap ───────────────────────────────────────────────


def test_over_the_cap_an_extra_edit_reads_partial_unstaged_size_cap(
    baseline, monkeypatch
):
    monkeypatch.setattr(write_gate, "MAX_BACKUP_CELLS", 1)
    _wrap(monkeypatch, "bulk_update_components", after=_set_bus_v_nom)
    block = _result(_frames(monkeypatch, "bulk_update_components", UPDATE))["_outcome"]
    assert (block["outcome"], block["reason"]) == ("partial", "unstaged_size_cap")
    assert block["paths_extra"] == ["/Bus/B1/v_nom"]
    assert _net().buses.at["B1", "v_nom"] == 220.0  # not undone, and it says so


def test_at_the_cap_the_write_is_still_staged(baseline, monkeypatch):
    ctx = _ctx()
    monkeypatch.setattr(
        write_gate, "MAX_BACKUP_CELLS", write_gate.cells(ctx.network, ctx.user_ts)
    )
    _wrap(monkeypatch, "bulk_update_components", after=_set_bus_v_nom)
    block = _result(_frames(monkeypatch, "bulk_update_components", UPDATE))["_outcome"]
    assert block["outcome"] == "denied"


def test_the_cap_is_pinned_to_the_undo_budget():
    assert (
        write_gate.MAX_BACKUP_CELLS * write_gate.BYTES_PER_CELL
        <= undo_service.MAX_BYTES * write_gate.UNDO_BUDGET_SHARE
    )


# ── a delete's disk half waits for the commit (GK B (79), footprint 1a) ─────

_FOOT = {"width_m": 4.0, "depth_m": 2.0, "height_m": 3.0}
_SITE = {
    "id": "campus",
    "name": "Campus",
    "buses": ["B1"],
    "origin": {"lng": 11.58, "lat": 48.14},
    "boundary": [[11.579, 48.139], [11.581, 48.139], [11.581, 48.141]],
    "placements": {"Generator:G1": {"x": 5.0, "y": 5.0, "heading": 90}},
}


@pytest.fixture
def site_project(baseline, client):
    from services import site_service as ss
    from services.site_scene import store

    import pathlib

    project = pathlib.Path(PyPSAService.get_active_context().storage_dir)
    doc = {"version": 1, "sites": [_SITE], "asset_footprints": {"Generator:G1": _FOOT}}
    name = "Tool Baseline"
    assert client.put(f"/api/projects/{name}/sites", json=doc).status_code == 200
    digest = store.legacy_site_digest(ss.read_sites(project), "campus")
    adopt = client.post(
        f"/api/projects/{name}/sites/campus/scene/adopt",
        json={"expected_digest": digest},
    )
    assert adopt.status_code == 200, adopt.text

    def disk():
        scene = client.get(f"/api/projects/{name}/sites/campus/scene").json()
        return (
            (project / ss.SITES_FILE).read_bytes(),
            scene["revision"],
            scene["site"]["placements"],
            scene["asset_footprints"],
        )

    return disk


DELETE_G1 = {"component_class": "Generator", "name": "G1"}


def test_a_denied_delete_keeps_its_footprint_and_placement(site_project, monkeypatch):
    before = site_project()
    assert before[2] and before[3]  # the placement and the footprint exist
    _wrap(monkeypatch, "delete_component", after=_set_bus_v_nom)
    block = _result(_frames(monkeypatch, "delete_component", DELETE_G1))["_outcome"]
    assert (block["outcome"], block["reason"]) == ("denied", "extra_edits")
    assert "G1" in _net().generators.index
    assert site_project() == before  # sites.json byte-equal, the scene unmoved


def test_a_delete_that_raises_keeps_its_footprint_and_placement(
    site_project, monkeypatch
):
    before = site_project()
    _wrap(monkeypatch, "delete_component", raises=True)
    _frames(monkeypatch, "delete_component", DELETE_G1)
    assert "G1" in _net().generators.index
    assert site_project() == before


def test_a_committed_delete_still_drops_its_footprint_and_placement(
    site_project, monkeypatch
):
    block = _result(_frames(monkeypatch, "delete_component", DELETE_G1))["_outcome"]
    assert block["outcome"] == "completed", block.get("paths_extra")
    _bytes, revision, placements, footprints = site_project()
    assert placements == {} and footprints == {}
    assert revision == 2


def test_a_delete_owns_its_own_uid_but_not_a_siblings(baseline):
    from services import component_identity

    chat_tools.batch_create_components("Generator", [{"name": "G2", "bus": "B1"}])
    for name in ("G1", "G2"):
        component_identity.uid_for(_net(), "Generator", name)
    note = outcomes.note_write("delete_component", DELETE_G1)
    chat_tools.delete_component("Generator", "G1")
    assert outcomes.project_write(note)["outcome"] == "completed"

    chat_tools.batch_create_components("Generator", [{"name": "G3", "bus": "B1"}])
    component_identity.uid_for(_net(), "Generator", "G3")
    note = outcomes.note_write("delete_component", {**DELETE_G1, "name": "G3"})
    chat_tools.delete_component("Generator", "G3")
    component_identity.drop(_net(), "Generator", "G2")  # another row's uid
    block = outcomes.project_write(note)
    assert (block["outcome"], block["reason"]) == ("partial", "extra_edits")
    assert block["paths_extra"] == ["/meta/component_ids/uids/Generator/G2"]


def test_a_disk_step_off_the_gates_thread_is_refused(baseline):
    """GK B (79): the queue is a ContextVar; a purge on another thread while a
    gated write is in flight must not run before the verdict."""
    epoch = _ctx().write_epoch
    began = threading.Thread(target=epoch.begin)
    began.start()
    began.join()
    try:
        with pytest.raises(RuntimeError, match="off the gate's thread"):
            write_gate.defer_disk(pytest.fail, "ran early")
    finally:
        epoch.end()
    assert write_gate.defer_disk(lambda: None) is False  # no gate: run it now


def test_a_create_owns_its_new_uid_but_not_a_siblings(baseline):
    from services import component_identity

    args = {"component_class": "Generator", "components": [{"name": "G9", "bus": "B1"}]}
    note = outcomes.note_write("batch_create_components", args)
    chat_tools.batch_create_components("Generator", [{"name": "G9", "bus": "B1"}])
    component_identity.uid_for(_net(), "Generator", "G9")
    assert outcomes.project_write(note)["outcome"] == "completed"

    args = {"component_class": "Generator", "components": [{"name": "G8", "bus": "B1"}]}
    note = outcomes.note_write("batch_create_components", args)
    chat_tools.batch_create_components("Generator", [{"name": "G8", "bus": "B1"}])
    component_identity.uid_for(_net(), "Generator", "G1")  # another row's uid
    block = outcomes.project_write(note)
    assert (block["outcome"], block["reason"]) == ("partial", "extra_edits")
    assert block["paths_extra"] == ["/meta/component_ids/uids/Generator/G1"]
