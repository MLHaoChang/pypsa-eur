"""
template-e2e 59 (2), P1: `enter_private_study`, the one hold every study runner
copies its network in (lifted out of the EH study, GK A K6).
"""

from __future__ import annotations

import contextlib
import os
import threading

import pytest

from services.adequacy import front_runner
from services.adequacy.island_config import SIDECAR_NAME as ISLAND
from services.adequacy.private_study import enter_private_study
from services.pypsa_service import PyPSAService
from tests.test_energy_hub_study import _ens_bind_network


@pytest.fixture
def project(tmp_path):
    n = _ens_bind_network()
    PyPSAService.set_network(n)
    live = PyPSAService.get_active_context()
    d = tmp_path / "project"
    d.mkdir()
    (d / ISLAND).write_bytes(b'{"original": true}')
    live.storage_dir = str(d)
    live.network_revision = 11
    yield n, live, d
    live.storage_dir = None


def test_copies_snapshots_and_binds_in_one_hold(project):
    n, live, d = project
    lock = live.mutation_lock
    seen = {}

    def on_copy_locked(obj):
        # Still inside the hold: another thread cannot take the lock now.
        got = []
        t = threading.Thread(target=lambda: got.append(lock.acquire(timeout=0.2)))
        t.start()
        t.join()
        if got[0]:
            lock.release()
        seen["held"] = not got[0]
        seen["live"] = obj

    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=lock, source_ctx=live, cleanup=stack, on_copy_locked=on_copy_locked
        )
        assert seen == {"held": True, "live": n}
        assert p.live is n and p.network is not n
        assert p.revision == 11 and p.ctx.network_revision == 11
        assert p.lock is p.ctx.mutation_lock and p.lock is not lock
        assert p.storage_dir and p.storage_dir != str(d)
        assert os.path.isfile(os.path.join(p.storage_dir, ISLAND))
        assert p.basis == front_runner.study_basis(p.storage_dir)
        assert p.digests and ISLAND in p.digests
        # Bound: solves inside the study see the private context.
        assert PyPSAService.solve_target_context() is p.ctx
        # The shared lock is free again once the hold ends.
        assert lock.acquire(timeout=5)
        lock.release()
        snap = p.storage_dir
    assert not os.path.exists(snap)
    assert PyPSAService.solve_target_context() is not p.ctx


def test_cleans_up_when_the_caller_raises_after_the_hold(project):
    n, live, _ = project
    snap = None
    with pytest.raises(RuntimeError), contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        snap = p.storage_dir
        raise RuntimeError("pack patch failed")
    assert snap and not os.path.exists(snap)


def test_unsaved_project_has_no_snapshot_and_no_basis(project):
    n, live, _ = project
    live.storage_dir = None
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        assert p.storage_dir is None and p.basis is None


def test_no_source_context_reads_revision_zero(project):
    n, live, _ = project
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=None, cleanup=stack
        )
        assert p.revision == 0 and p.storage_dir is None


def test_basis_is_read_only_when_asked(project, monkeypatch):
    # Byte-identical to the inline EH code (GK A K6): the old hold read the
    # basis only for an `on_sidecars` caller.
    n, live, _ = project

    def boom(_):
        raise OSError("read")

    monkeypatch.setattr(front_runner, "study_basis", boom)
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        with pytest.raises(OSError):
            p.basis


# ── DC chain 72 PR 1b: stored common-cause groups are named, not digested ──


def _store_groups(d):
    import json

    from services.adequacy import ram_inputs

    group = {"name": "gas", "kind": "gas_supply", "members": ["a", "b"], "beta": 0.1}
    (d / ram_inputs.CC_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "groups": [group]})
    )


def test_the_hold_reads_the_common_cause_note_and_no_digest_of_it(project):
    from services.adequacy import ram_inputs
    from services.adequacy.private_study import mark_basis

    n, live, d = project
    with contextlib.ExitStack() as stack:
        # Groups saved at the end of the hold, after the copy: the note was
        # read with the copy, so it is still None (GK A (55) C4).
        p = enter_private_study(
            n,
            lock=live.mutation_lock,
            source_ctx=live,
            cleanup=stack,
            on_copy_locked=lambda _live: _store_groups(d),
        )
        assert p.common_cause_note is None
        # No groups: the digests and the record are what they were (C2).
        assert set(p.digests) == {ISLAND}
        record = {}
        live.solver_state["cc_probe"] = record
        mark_basis(record, live, p, "cc_probe")
        assert set(record) == {
            "project_dir",
            "sidecar_digests",
            "freshness_basis",
            "stage_sizes_rule",
        }
    assert (d / ram_inputs.CC_FILE).exists()
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        note = "1 common-cause group stored, not modelled here"
        assert p.common_cause_note == note
        # Never part of the study's basis: a group edit stales no study.
        assert ram_inputs.CC_FILE not in (p.digests or {})
        assert not os.path.exists(os.path.join(p.storage_dir, ram_inputs.CC_FILE))
        record = {}
        live.solver_state["cc_probe"] = record
        mark_basis(record, live, p, "cc_probe")
        assert record["common_cause_note"] == note
    live.solver_state.pop("cc_probe", None)


def _store_windows(d, windows=None):
    import json

    from services.adequacy import ram_inputs

    if windows is None:
        windows = [{"component": "a", "start_h": 0, "end_h": 24}]
    (d / ram_inputs.MW_FILE).write_text(
        json.dumps({"schema": ram_inputs.SCHEMA, "version": 1, "windows": windows})
    )


def test_the_hold_reads_the_maintenance_note_and_no_digest_of_it(project):
    """DC chain 72 2b: the private study's engines never model the stored
    maintenance windows, so the hold reads their note with the copy and the
    record carries it; never a digest, never in the snapshot."""
    from services.adequacy import ram_inputs
    from services.adequacy.private_study import mark_basis

    n, live, d = project
    with contextlib.ExitStack() as stack:
        # Windows saved at the end of the hold, after the copy: still None.
        p = enter_private_study(
            n,
            lock=live.mutation_lock,
            source_ctx=live,
            cleanup=stack,
            on_copy_locked=lambda _live: _store_windows(d),
        )
        assert p.maintenance_note is None
        record = {}
        live.solver_state["mw_probe"] = record
        mark_basis(record, live, p, "mw_probe")
        assert set(record) == {
            "project_dir",
            "sidecar_digests",
            "freshness_basis",
            "stage_sizes_rule",
        }
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        note = "1 maintenance window stored, not modelled here"
        assert p.maintenance_note == note
        assert ram_inputs.MW_FILE not in (p.digests or {})
        assert not os.path.exists(os.path.join(p.storage_dir, ram_inputs.MW_FILE))
        record = {}
        live.solver_state["mw_probe"] = record
        mark_basis(record, live, p, "mw_probe")
        assert record["maintenance_note"] == note
        assert set(record) == {
            "project_dir",
            "sidecar_digests",
            "freshness_basis",
            "stage_sizes_rule",
            "maintenance_note",
        }
    live.solver_state.pop("mw_probe", None)


def test_a_saved_empty_windows_file_adds_no_note(project):
    n, live, d = project
    _store_windows(d, [])
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
        )
        assert p.maintenance_note is None


def test_the_maintenance_note_is_the_runs_project_never_the_active_one(
    project, tmp_path
):
    """GK A (56) G2: the note reads the study's own project folder. The
    active project stores windows; a study of another project gets none."""
    from services.project_context import ProjectContext

    n, live, d = project
    _store_windows(d)
    other = tmp_path / "other"
    other.mkdir()
    src = ProjectContext(network=n, storage_dir=str(other), network_revision=3)
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=src, cleanup=stack
        )
        assert p.maintenance_note is None
    _store_windows(other, [])
    (other / "adequacy_maintenance.json").write_bytes(b"{")
    with contextlib.ExitStack() as stack:
        p = enter_private_study(
            n, lock=live.mutation_lock, source_ctx=src, cleanup=stack
        )
        # An unreadable file (real bytes): named, never dropped (GK B (100) 3).
        assert p.maintenance_note == (
            "maintenance windows stored, not modelled here "
            "(the saved windows cannot be read)"
        )


def test_a_windows_edit_leaves_the_record_basis_byte_identical(project):
    """GK A (56) G1: the note sits beside the basis, never in it; the whole
    basis dict is the same with and without a windows file."""
    from services.adequacy.private_study import mark_basis

    n, live, d = project
    records = []
    for windows in (None, [{"component": "a", "start_h": 0, "end_h": 24}]):
        if windows is not None:
            _store_windows(d, windows)
        with contextlib.ExitStack() as stack:
            p = enter_private_study(
                n, lock=live.mutation_lock, source_ctx=live, cleanup=stack
            )
            record = {}
            live.solver_state["mw_basis"] = record
            mark_basis(record, live, p, "mw_basis")
            records.append(record)
    live.solver_state.pop("mw_basis", None)
    plain, noted = records
    assert noted.pop("maintenance_note") == (
        "1 maintenance window stored, not modelled here"
    )
    assert noted == plain
