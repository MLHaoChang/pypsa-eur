"""
Drift-guard tests for the ProjectSolverState shape (multi-project Phase A1).

ProjectSolverState (services/project_context.py) is the single source of truth
for the solver lifecycle + result state. `routers.simulation._state` is built
from it and `routers.projects._RESULTS_STATE_KEYS` is aliased to its
RESULT_STATE_KEYS. These tests fail loudly if any of those drift apart — e.g. a
new `_state` key added to the dataclass but not classified, or the persistence
key list diverging from the state shape.
"""
from __future__ import annotations

from dataclasses import fields as dc_fields

from routers import simulation as sim_router
from routers.projects import _RESULTS_STATE_KEYS
from services.adequacy import campaign as C
from services.commercial import market_packs as MP
from services.project_context import (
    HELD_SOLVE_KEYS,
    LIFECYCLE_KEYS,
    OPEN_WORK_KEYS,
    RESULT_STATE_KEYS,
    SOLVE_COPY_KEYS,
    STUDY_KEYS,
    ProjectSolverState,
)


def _field_names() -> set[str]:
    return {f.name for f in dc_fields(ProjectSolverState)}


def test_state_dict_keys_match_solver_state_fields():
    # The live `_state` dict must carry EXACTLY the ProjectSolverState fields:
    # no orphan key (the per-project dispatcher wouldn't reset it) and none
    # missing (an endpoint would KeyError). `_state` is built from
    # ProjectSolverState().as_dict() at import; this also catches a runtime
    # orphan written via `_state_update(orphan=…)` (conftest's reset only
    # re-sets known keys, it doesn't rebuild the dict, so a stray key persists).
    assert set(sim_router._state.keys()) == _field_names()


def test_every_field_is_classified_exactly_once():
    # Every field is exactly one of lifecycle / config / result-state / STUDY —
    # the partition the dispatcher relies on (reset lifecycle, persist
    # result-state).
    #
    # ★ STUDY_KEYS became a fourth group in Phase 10. Before that the study
    # records were in NO group and were not declared fields at all, which is
    # exactly why nothing ever reset them: every reset path iterates a declared
    # group, so a key in none of them survives forever — project A's finished
    # MC study was served for project B, and a study of a discarded network
    # survived "New". They are their own group rather than result-state
    # because they must NOT be persisted: a study measures a network in
    # memory and must not be restored from disk beside a network it may no
    # longer describe.
    #
    # Study records are not persisted — except the finished EH record's
    # mirror, `eh_study_record`, which is result state, compared against
    # `network_revision` at read time and never trusted as current (P33b D-1).
    # The live `eh_study` key itself stays in STUDY_KEYS only.
    #
    # ★ SOLVE_COPY_KEYS (provenance-graph 14) is a fifth group: the solve-time
    # copy of the network is saved as its own `solve_snapshot.nc`, so it must
    # not be result state (that would pickle a network into
    # `results_state.pkl`), yet a project switch or "New" must clear it.
    classified = (set(LIFECYCLE_KEYS) | {"solver_config"}
                  | set(RESULT_STATE_KEYS) | set(STUDY_KEYS)
                  | set(SOLVE_COPY_KEYS) | set(HELD_SOLVE_KEYS)
                  | set(OPEN_WORK_KEYS))
    assert classified == _field_names()
    # Disjoint groups: counts sum to the field total (no key in two groups).
    assert (len(LIFECYCLE_KEYS) + 1 + len(RESULT_STATE_KEYS)
            + len(STUDY_KEYS) + len(SOLVE_COPY_KEYS) + len(HELD_SOLVE_KEYS)
            + len(OPEN_WORK_KEYS)) == len(_field_names())
    # …and the solve copy is in neither persistence group: it has its own file.
    assert not (set(SOLVE_COPY_KEYS) & set(RESULT_STATE_KEYS))
    assert not (set(SOLVE_COPY_KEYS) & set(LIFECYCLE_KEYS))
    # HELD_SOLVE_KEYS: a study's own solve, a network too, so never pickled.
    assert HELD_SOLVE_KEYS == ("eh_study_solve",)
    assert not (set(HELD_SOLVE_KEYS) & set(RESULT_STATE_KEYS))
    # OPEN_WORK_KEYS: session work, never saved with the results.
    assert OPEN_WORK_KEYS == (C._CAMPAIGN_KEY, MP.PENDING_KEY)
    assert not (set(OPEN_WORK_KEYS) & set(RESULT_STATE_KEYS))
    # …and the study keys are in NEITHER persistence group, which is the
    # property that keeps a study off disk.
    assert not (set(STUDY_KEYS) & set(RESULT_STATE_KEYS))
    assert not (set(STUDY_KEYS) & set(LIFECYCLE_KEYS))


def test_results_state_keys_are_single_source():
    # projects._RESULTS_STATE_KEYS must BE the canonical RESULT_STATE_KEYS
    # (same content + order — the save/restore paths iterate it).
    assert tuple(_RESULTS_STATE_KEYS) == tuple(RESULT_STATE_KEYS)


def test_initial_values_match_legacy_literal():
    sentinel = object()
    d = ProjectSolverState(solver_config=sentinel).as_dict()
    assert d["status"] == "idle"
    assert d["solver_config"] is sentinel
    # Every other field initialises to None (matches the old inline `_state` literal).
    for key, val in d.items():
        if key in ("status", "solver_config"):
            continue
        assert val is None, f"{key} should default to None, got {val!r}"
