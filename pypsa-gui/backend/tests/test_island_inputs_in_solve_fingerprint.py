"""The island settings and the applied cuts are inputs of a solve with the island rows on
(microgrid walkthrough issue 04), so an edit of either makes that solve out of date."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pypsa
import pytest

from services.solver_service import SolverConfig
from services.workflow_tools import _network_input_fingerprint


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(range(2))
    n.add("Bus", "b")
    n.add("Load", "l", bus="b", p_set=0.1)
    return n


def _digest(project, exact, **config) -> str:
    ctx = SimpleNamespace(
        network=_network(),
        solver_state={"solver_config": SolverConfig(**config)},
        storage_dir=str(project),
        user_ts={},
        network_revision=0,
    )
    return _network_input_fingerprint(ctx, exact=exact)


def _write(project, redundancy=1, indent=None):
    (project / "island_config.json").write_text(
        json.dumps({"requirements": {"genset_redundancy_n": redundancy}}, indent=indent)
    )


def _cut(project, required):
    cut = {"period": 2027, "hour": 5, "kind": "headroom_up", "required": required}
    (project / "island_cuts.json").write_text(json.dumps({"cuts": [cut], "trials": []}))


@pytest.mark.parametrize("exact", [False, True])
def test_an_island_edit_moves_the_digest_and_its_undo_restores_it(tmp_path, exact):
    _write(tmp_path)
    before = _digest(tmp_path, exact, island_constraints=True)
    _write(tmp_path, redundancy=3)
    edited = _digest(tmp_path, exact, island_constraints=True)
    assert edited != before
    _write(tmp_path, indent=2)  # the same settings, laid out otherwise
    assert _digest(tmp_path, exact, island_constraints=True) == before
    _cut(tmp_path, 0.014)
    small = _digest(tmp_path, exact, island_constraints=True)
    _cut(tmp_path, 0.015)
    assert len({before, small, _digest(tmp_path, exact, island_constraints=True)}) == 3


def test_the_campus_frequency_is_an_input_too(tmp_path):
    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    _write(tmp_path)
    before = _digest(tmp_path, True, island_constraints=True)
    (tmp_path / SUBDIR).mkdir()
    (tmp_path / SUBDIR / CAMPUS_FILE).write_text("campus: {f_hz: 60}\n")
    assert _digest(tmp_path, True, island_constraints=True) != before


def test_a_solve_without_the_island_rows_keeps_its_digest(tmp_path):
    before = _digest(tmp_path, True)
    _write(tmp_path)
    _cut(tmp_path, 0.014)
    assert _digest(tmp_path, True) == before


@pytest.mark.parametrize("name", ["island_config.json", "island_cuts.json"])
def test_an_unreadable_file_reads_as_a_change(tmp_path, name):
    _write(tmp_path)
    before = _digest(tmp_path, True, island_constraints=True)
    (tmp_path / name).write_text("{")
    assert _digest(tmp_path, True, island_constraints=True) != before
