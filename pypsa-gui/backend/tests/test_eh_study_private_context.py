"""
template-e2e 59 (1): the EH study solves in a private solving context.

#2091 moved the study's solves onto a private copy under a lock of its own,
but bound no solving context, so ``solve_target_context()`` still named the
live project: its sidecars, its transient registry, its solver config. A bare
``ProjectContext(network=copy)`` was tried and reverted, because it hid the
island config. The study now binds a context that carries a snapshot of the
project's solve sidecars taken in the hold that copies the network, the
study's own (pack-patched) solver config, the revision read in that hold and
the study's private lock (GK A plan GO, G1-G6).
"""

from __future__ import annotations

import filecmp
import os
import pathlib
import queue
import threading

import pytest

from models.energy_hub import AvailabilityTarget, default_strong_grid_pack
from services import solver_service
from services.adequacy import archetypes as arch
from services.adequacy import eh_study as S
from services.adequacy import front_runner
from services.adequacy.island_config import SIDECAR_NAME as ISLAND
from services.pypsa_service import PyPSAService
from services.solver_service import SolverConfig
from services.study_state import edited_since
from tests.test_energy_hub_study import _ens_bind_network

ORIGINAL = b'{"original": true}'


def _pack():
    return default_strong_grid_pack().model_copy(
        update={"availability": AvailabilityTarget(ens_cap_permyriad=1000.0)}
    )


@pytest.fixture
def project(tmp_path):
    """The live project: a network, a storage dir with an island sidecar."""
    n = _ens_bind_network()
    PyPSAService.set_network(n)
    live = PyPSAService.get_active_context()
    d = tmp_path / "project"
    d.mkdir()
    (d / ISLAND).write_bytes(ORIGINAL)
    live.storage_dir = str(d)
    live.network_revision = 7
    yield n, live, d
    live.storage_dir = None


def _run(n, live, **kw):
    kw.setdefault("stages", ("apply_pack", "ens_solve", "assemble"))
    return S.run_eh_study(
        n,
        _pack(),
        SolverConfig(voll=150.0, ens_cap_permyriad=1000.0),
        lock=PyPSAService.get_lock(),
        stop_event=kw.pop("stop_event", threading.Event()),
        log_queue=queue.SimpleQueue(),
        source_ctx=live,
        **kw,
    )


def _snapshots(monkeypatch) -> list:
    made: list = []
    real = front_runner._snapshot_sidecars

    def _spy(project_dir, **kw):
        out = real(project_dir, **kw)
        made.append(out[0])
        return out

    monkeypatch.setattr(front_runner, "_snapshot_sidecars", _spy)
    return made


def test_study_solves_see_a_private_context_with_the_projects_sidecars(
    project, monkeypatch
):
    n, live, d = project
    real = solver_service.run_simulation
    seen: dict = {}

    def _spy(cfg, network, lock, *args, **kwargs):
        ctx = PyPSAService.solve_target_context()
        seen.update(ctx=ctx, cfg=cfg, network=network, lock=lock)
        seen["island"] = pathlib.Path(ctx.storage_dir, ISLAND).read_bytes()
        # (c) an island save on the live project while the study solves
        (d / ISLAND).write_bytes(b'{"edited": true}')
        seen["island_after_edit"] = pathlib.Path(ctx.storage_dir, ISLAND).read_bytes()
        # (d) a transient mark lands on the study's context, not the project's
        PyPSAService.mark_transient("Generator", "te59-probe")
        seen["live_marks"] = PyPSAService.get_transient_rows_for(live, "Generator")
        return real(cfg, network, lock, *args, **kwargs)

    monkeypatch.setattr(solver_service, "run_simulation", _spy)
    _run(n, live)

    ctx = seen["ctx"]
    assert ctx is not live
    assert ctx.network is seen["network"] and ctx.network is not n
    assert ctx.mutation_lock is seen["lock"]
    assert ctx.storage_dir and pathlib.Path(ctx.storage_dir) != d
    assert seen["island"] == ORIGINAL
    assert seen["island_after_edit"] == ORIGINAL
    assert "te59-probe" not in seen["live_marks"]
    assert ctx.network_revision == 7
    # G2: the very cfg every stage solves with, after the pack patch
    assert ctx.solver_state["solver_config"] is seen["cfg"]
    patch, _ = arch.solver_config_patch_with_preflight(
        _pack(), network=n, dsr_buses=None
    )
    assert patch, "the strong-grid pack patches the solver config"
    for k, v in patch.items():
        assert getattr(seen["cfg"], k) == v
    # the binding ends with the study
    assert PyPSAService.solve_target_context() is not ctx


def test_study_writes_nothing_to_the_project_and_removes_its_snapshot(
    project, monkeypatch
):
    n, live, d = project
    (d / "island_cuts.json").write_bytes(b"[]")
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    import shutil

    ref = d.parent / "ref"
    shutil.copytree(d, ref)
    made = _snapshots(monkeypatch)
    digests: list = []
    _run(n, live, on_sidecars=digests.append)
    # G3: every sidecar in the live project is byte-identical to before
    assert {p.name for p in d.iterdir()} == set(before)
    match, mismatch, errors = filecmp.cmpfiles(d, ref, list(before), shallow=False)
    assert not mismatch and not errors
    # (e) the snapshot is gone once the study ends
    assert made and made[0] and not os.path.exists(made[0])
    assert digests == [front_runner.study_basis(d)]


def test_snapshot_is_removed_when_the_study_fails_before_its_first_stage(
    project, monkeypatch
):
    n, live, _d = project
    made = _snapshots(monkeypatch)

    def _boom(*a, **kw):
        raise RuntimeError("preflight failed")

    monkeypatch.setattr(arch, "solver_config_patch_with_preflight", _boom)
    with pytest.raises(RuntimeError, match="preflight failed"):
        _run(n, live)
    assert made and made[0] and not os.path.exists(made[0])
    assert PyPSAService.solve_target_context() is live


def test_snapshot_is_removed_when_the_study_is_aborted(project, monkeypatch):
    n, live, _d = project
    made = _snapshots(monkeypatch)
    stop = threading.Event()
    stop.set()
    report = _run(n, live, stop_event=stop)
    assert report is not None
    assert made and made[0] and not os.path.exists(made[0])


def test_front_stage_reads_the_studys_snapshot(project, monkeypatch):
    n, live, d = project
    from services.adequacy import front as fr

    seen: dict = {}

    def _front(network, lock, cfg, **kw):
        seen["storage_dir"] = kw.get("storage_dir")
        seen["digests"] = front_runner._digests(kw["storage_dir"])
        seen["island"] = pathlib.Path(kw["storage_dir"], ISLAND).read_bytes()
        return {"solves": 0, "points": [], "aborted": False}

    monkeypatch.setattr(fr, "run_front_study", _front)
    store: dict = {}
    digests: list = []
    _run(
        n,
        live,
        stages=("apply_pack", "ens_solve", "front", "assemble"),
        store=store,
        budget_solves=20,
        on_sidecars=digests.append,
    )
    assert seen, "the front stage ran"
    assert seen["island"] == ORIGINAL
    # G6: the front's basis is the study's
    # the front's bytes are the study's snapshot's; the record's basis is the
    # same inputs with the campus file by its frequency (GK A A1)
    assert (
        seen["digests"]
        == store["eh_front"]["sidecar_digests"]
        == front_runner._digests(d)
    )
    assert digests[0] == front_runner.study_basis(d)


# ── G1: a sidecar the study read, changed since, reads stale ─────────────────


def _record(d, digests, **kw):
    return {
        "study": "eh_study",
        "report": None,
        "status": "done",
        "network_revision": 7,
        "project_dir": str(d) if d is not None else None,
        "sidecar_digests": digests,
        **kw,
    }


def test_eh_record_reads_stale_after_a_sidecar_edit(project):
    _n, _live, d = project
    record = _record(d, front_runner.study_basis(d))
    assert edited_since(record, revision=7) is False
    (d / ISLAND).write_bytes(b'{"edited": true}')
    assert edited_since(record, revision=7) is True
    # an edit of the network still reads True on its own
    assert edited_since(_record(d, front_runner.study_basis(d)), revision=8) is True


def test_eh_record_without_a_basis_never_reads_fresh(project):
    _n, _live, d = project
    assert edited_since(_record(d, None), revision=7) is None  # saved, no basis
    legacy = {
        "study": "eh_study",
        "status": "done",
        "network_revision": 7,
        "report": None,
    }
    assert edited_since(legacy, revision=7) is None  # from before te 59
    assert edited_since(_record(None, None), revision=7) is False  # unsaved project


def test_readiness_input_reads_the_sidecar_edit_as_stale(project):
    from services.adequacy import grid_readiness as gr

    _n, live, d = project
    live.solver_state["eh_study"] = _record(d, front_runner.study_basis(d))
    try:
        assert gr._active_study(d)[1] is False
        (d / ISLAND).write_bytes(b'{"edited": true}')
        assert gr._active_study(d)[1] is True
    finally:
        live.solver_state.pop("eh_study", None)


def test_an_eh_campaign_entry_is_not_read_as_a_study_record(project):
    """A campaign log entry of the EH study carries no basis and no report;
    it reads by its revision alone, as before te 59."""
    entry = {"study": "eh_study", "solves_charged": 3, "at": "t", "network_revision": 7}
    assert edited_since(entry, revision=7) is False
    assert edited_since(entry, revision=8) is True


def test_another_studys_record_with_a_report_reads_by_its_revision(project):
    """The sidecar basis is the EH study's alone: a margin or coupling loop
    record also carries ``report`` but no basis, and reads as before."""
    loop = {"status": "done", "report": {}, "network_revision": 7}
    assert edited_since(loop, revision=7) is False
    assert edited_since({**loop, "study": "margin_loop"}, revision=7) is False


# ── A1/A3: the campus file enters the basis by its effective frequency ──────

CAMPUS = "campus_electrical/campus_input.yaml"


def _campus(d, text):
    (d / "campus_electrical").mkdir(exist_ok=True)
    (d / CAMPUS).write_text(text)


def test_a_campus_redraft_that_keeps_the_frequency_leaves_the_study_current(project):
    _n, _live, d = project
    record = _record(d, front_runner.study_basis(d))  # no campus file: 50 Hz
    _campus(d, "campus:\n  name: A\n  f_hz: 50\n")
    assert edited_since(record, revision=7) is False  # no file == a file stating 50
    _campus(d, "campus:\n  name: B redrafted\n  f_hz: 50\n  pcc: {bus: GRID}\n")
    assert edited_since(record, revision=7) is False


def test_a_campus_frequency_change_reads_stale(project):
    _n, _live, d = project
    _campus(d, "campus:\n  name: A\n  f_hz: 50\n")
    record = _record(d, front_runner.study_basis(d))
    _campus(d, "campus:\n  name: A\n  f_hz: 60\n")
    assert edited_since(record, revision=7) is True


def test_an_unreadable_campus_file_reads_unknown(project):
    _n, _live, d = project
    record = _record(d, front_runner.study_basis(d))
    _campus(d, "campus: [not, a, mapping")
    assert edited_since(record, revision=7) is None
    # and a study that started on an unreadable campus file is never current
    unreadable = _record(d, front_runner.study_basis(d))
    assert front_runner.STUDY_BASIS_UNREADABLE in unreadable["sidecar_digests"].values()
    _campus(d, "campus:\n  name: A\n  f_hz: 50\n")
    assert edited_since(unreadable, revision=7) is None


# ── A2: no solve-path reader of the campus file other than `campus_f_hz` ────

# (module, enclosing function) allowed to name the campus file. Any other
# reader on the solve path must fail here and widen `study_basis` first.
_CAMPUS_READERS_ALLOWED = {
    ("services/solver/island.py", "campus_f_hz"),
    # the steady limits it holds differently from the settings: `study_basis`
    # holds them (test_island_settled_rows.py,
    # test_a_limit_the_campus_file_holds_differently_is_an_input_of_the_solve)
    ("services/solver/island.py", "steady_limits_with_two_values"),
    # the refusal of a build without the grid study engine: it only names the file, it opens nothing
    ("services/solver/island.py", "_no_engine_to_read"),
    # its module-level error-message mapping, not a read of the file
    ("services/adequacy/front.py", None),
    # the basis itself: it names the campus file to put its f_hz in its place
    ("services/adequacy/front_runner.py", "study_basis"),
    # the grid-readiness page's readers (the PoC S_k'' row, the campus run's
    # after-rows): they read the project, never a study's solve
    ("services/adequacy/grid_readiness.py", "_poc_sk_min"),
    ("services/adequacy/grid_readiness.py", "_campus_after_run"),
    # the note on frequency cuts of an earlier site: it hashes the file after the solve, for the words beside a result;
    # no row, size or figure depends on it
    ("services/solver/cut_origin.py", "campus_digest"),
}


def _campus_mentions(path: pathlib.Path):
    import ast

    tree = ast.parse(path.read_text())
    out = []

    def visit(node, fn):
        for child in ast.iter_child_nodes(node):
            name = fn
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                name = child.name if fn is None else fn
            hit = (
                (isinstance(child, ast.Name) and child.id == "CAMPUS_FILE")
                or (isinstance(child, ast.Attribute) and child.attr == "CAMPUS_FILE")
                or (isinstance(child, ast.alias) and child.name == "CAMPUS_FILE")
                or (
                    isinstance(child, ast.Constant)
                    and isinstance(child.value, str)
                    and "campus_input.yaml" in child.value
                )
            )
            if hit:
                out.append((name, child.lineno))
            visit(child, name)

    visit(tree, None)
    return out


def test_the_campus_file_has_no_solve_path_reader_but_campus_f_hz():
    root = pathlib.Path(__file__).resolve().parents[1]
    files = sorted(
        [
            *(root / "services" / "solver").rglob("*.py"),
            *(root / "services" / "results").rglob("*.py"),
            # GK A (52) 2: every adequacy module, so the study runners that
            # now read `study_basis` (sweep, stress, coupling, frontier, the
            # four runners and mc) are covered too.
            *(root / "services" / "adequacy").glob("*.py"),
            root / "services" / "solver_service.py",
            root / "services" / "solve_snapshot.py",
        ]
    )
    found = []
    for f in files:
        rel = f.relative_to(root).as_posix()
        for fn, line in _campus_mentions(f):
            if (rel, fn) in _CAMPUS_READERS_ALLOWED:
                continue
            found.append(f"{rel}:{line} ({fn})")
    assert not found, (
        "a solve-path module reads the campus file outside campus_f_hz; widen "
        f"front_runner.study_basis to what it reads: {found}"
    )
