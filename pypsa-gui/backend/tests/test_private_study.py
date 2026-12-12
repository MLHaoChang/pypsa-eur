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
