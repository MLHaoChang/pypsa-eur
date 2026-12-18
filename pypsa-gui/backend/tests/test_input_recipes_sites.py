"""FP-OLD-1 pins, one per site that compares a recorded solve input fingerprint with the current one
(`.scratch/fingerprint-recipes/sites.md`; GK B ruling UNPINNED-FIX-IS-NOT-OK-1).

Each test stamps the immutable v1 fixture project as master would have (its pinned v1 digests), then puts a
test-only recipe in front (`newer_recipe`), which moves the newest digest. The site must still read the
project as current; a site that compared with the newest digest alone fails here. Where a site's stale branch
is cheap to reach, an input edit is shown to still read stale."""

from __future__ import annotations

import types

import pytest

from services import workflow_tools as W
from services.provenance_graph import runs
from tests.test_input_recipes import PINNED, fixture_ctx, newer_recipe

V1 = (PINNED["plain"], PINNED["exact"])


@pytest.fixture
def stamped(monkeypatch):
    """The fixture project with a v1 solve stamp, under a newer recipe."""
    ctx = fixture_ctx()
    ctx.network.meta[runs._SOLVED] = V1[0]
    ctx.network.meta[runs._SOLVED_EXACT] = V1[1]
    ctx.network_revision = 0
    ctx.input_generation = 0
    newer_recipe(monkeypatch)
    assert W._network_input_fingerprint(ctx) != V1[0]
    return ctx


def edit(ctx):
    ctx.network.generators.loc["gt", "marginal_cost"] = 56.0
    ctx.network_revision += 1


# ── provenance_graph/runs.py ──────────────────────────────────────────────────


@pytest.mark.parametrize("cached", [False, True])
def test_runs_read_finds_a_v1_solve_current(stamped, cached):
    got = runs.read(stamped, cached=cached)
    assert got.solved == V1 and got.current == V1
    edit(stamped)
    assert runs.read(stamped, cached=cached).current[0] != V1[0]


@pytest.mark.parametrize("exact", [False, True])
def test_runs_digest_set_with_one_recipe_and_unreadable_inputs(monkeypatch, exact):
    """`runs._digest_set`: with v1 alone it is master's read, `(fp, {fp})`; an empty or failed hash reads
    `(None, {})` on both the single- and the multi-recipe path."""
    monkeypatch.setattr(W, "INPUT_RECIPES", W.INPUT_RECIPES[-1:])
    ctx = fixture_ctx()
    assert runs._digest_set(ctx, exact=exact) == (V1[exact], frozenset((V1[exact],)))
    assert runs.input_fingerprint(ctx, exact=exact, recorded=V1[exact]) == V1[exact]
    monkeypatch.setattr(W, "_network_input_fingerprint", lambda c, **k: "")
    assert runs._digest_set(ctx, exact=exact) == (None, frozenset())
    assert runs.input_fingerprint(ctx, exact=exact) is None
    newer_recipe(monkeypatch)
    monkeypatch.setattr(W, "input_digest_set", lambda c, **k: ("", frozenset({""})))
    assert runs._digest_set(ctx, exact=exact)[0] is None
    assert runs.input_fingerprint(ctx, exact=exact, recorded="") is None


@pytest.mark.parametrize("exact", [False, True])
def test_runs_wrappers_take_the_recorded_value(stamped, exact):
    recorded = V1[exact]
    assert runs.input_fingerprint(stamped, exact=exact, recorded=recorded) == recorded
    assert (
        runs.cached_input_fingerprint(stamped, exact=exact, recorded=recorded)
        == recorded
    )
    assert runs.settled_input_fingerprint(
        stamped, lambda: 1, exact=exact, recorded=recorded
    ) == (True, recorded)
    # Served from the cache the second time, still matched.
    assert (
        runs.cached_input_fingerprint(stamped, exact=exact, recorded=recorded)
        == recorded
    )
    assert runs.settled_input_fingerprint(
        stamped, lambda: 1, exact=exact, recorded=recorded
    ) == (True, recorded)
    edit(stamped)
    newest = W._network_input_fingerprint(stamped, exact=exact)
    assert runs.input_fingerprint(stamped, exact=exact, recorded=recorded) == newest
    assert (
        runs.cached_input_fingerprint(stamped, exact=exact, recorded=recorded) == newest
    )
    assert runs.settled_input_fingerprint(
        stamped, lambda: 1, exact=exact, recorded=recorded
    ) == (True, newest)


def active(monkeypatch, ctx):
    """`ctx` as the active project's context."""
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))
    monkeypatch.setattr(PyPSAService, "get_network", staticmethod(lambda: ctx.network))


def solved_dispatch(ctx):
    """Solver outputs the fingerprint leaves out, with a completed optimal solve; the v1 stamp still matches."""
    import pandas as pd

    n = ctx.network
    n.generators_t.p = pd.DataFrame(1.0, index=n.snapshots, columns=n.generators.index)
    ctx.solver_state.update(status="completed", condition="optimal")
    assert W.matching_input_fingerprint(ctx, V1[0]) == V1[0]


# ── services/assistant_tools.py ───────────────────────────────────────────────


def test_create_chart_charts_results_of_a_v1_solve(stamped, monkeypatch, tmp_path):
    import uuid

    from fastapi import HTTPException

    from services import assistant_tools, chat_tools

    stamped.project_uuid = uuid.uuid4()
    solved_dispatch(stamped)
    active(monkeypatch, stamped)
    monkeypatch.setattr(
        assistant_tools,
        "_project",
        lambda: (types.SimpleNamespace(id=stamped.project_uuid), tmp_path, None),
    )
    monkeypatch.setattr(chat_tools, "dispatch_status", lambda: {"state": "fresh"})
    monkeypatch.setattr(
        chat_tools,
        "_publish_sealed_export",
        lambda root, record, data, name, mime: ({"file_id": "f"}, record),
    )
    chart = assistant_tools.create_chart("Generator", "p", ["gt"], "result")
    assert chart["provenance"]["input_fingerprint"] == V1[0]
    edit(stamped)
    with pytest.raises(HTTPException) as failure:
        assistant_tools.create_chart("Generator", "p", ["gt"], "result")
    assert failure.value.detail["error_kind"] == "chart_results_unavailable"


def _chart_setup(stamped, monkeypatch, tmp_path):
    import uuid

    from services import assistant_tools, chat_tools

    stamped.project_uuid = uuid.uuid4()
    solved_dispatch(stamped)
    active(monkeypatch, stamped)
    monkeypatch.setattr(
        assistant_tools,
        "_project",
        lambda: (types.SimpleNamespace(id=stamped.project_uuid), tmp_path, None),
    )
    monkeypatch.setattr(chat_tools, "dispatch_status", lambda: {"state": "fresh"})
    monkeypatch.setattr(
        chat_tools,
        "_publish_sealed_export",
        lambda root, record, data, name, mime: ({"file_id": "f"}, record),
    )
    return assistant_tools


@pytest.mark.parametrize("race", ["edit", "swap"])
def test_create_chart_refuses_a_change_while_rendering(
    stamped, monkeypatch, tmp_path, race
):
    """The re-check after rendering (~l.981): an input edit, or another active context, between the first
    check and the publish is refused; with neither, a v1 stamp publishes (the pin above)."""
    import copy

    from fastapi import HTTPException
    from matplotlib.figure import Figure

    tools = _chart_setup(stamped, monkeypatch, tmp_path)
    real = Figure.savefig

    def savefig(self, *a, **k):
        if race == "edit":
            edit(stamped)
        else:
            active(monkeypatch, copy.copy(stamped))  # same inputs, another context
        return real(self, *a, **k)

    monkeypatch.setattr(Figure, "savefig", savefig)
    with pytest.raises(HTTPException) as failure:
        tools.create_chart("Generator", "p", ["gt"], "result")
    assert (
        failure.value.status_code == 409
        and failure.value.detail["error_kind"] == "chart_source_changed"
    )


# ── services/energy_flows_read.py / services/load_shape_read.py ───────────────


@pytest.mark.parametrize("module", ["energy_flows_read", "load_shape_read"])
def test_reads_find_v1_inputs_unchanged(stamped, monkeypatch, module):
    import importlib

    read = importlib.import_module(f"services.{module}")
    active(monkeypatch, stamped)
    assert read._inputs_changed() is False
    edit(stamped)
    assert read._inputs_changed() is True


# ── services/loadflow_summary.py ──────────────────────────────────────────────


def test_loadflow_reads_a_v1_exact_stamp_as_current(stamped, monkeypatch):
    import uuid

    from services import loadflow_summary, run_evidence

    stamped.project_uuid = uuid.uuid4()
    monkeypatch.setattr(
        run_evidence, "_authority", lambda: (None, str(stamped.project_uuid), None)
    )
    monkeypatch.setattr(loadflow_summary, "_gate", lambda *a, **k: None)

    def read():
        return loadflow_summary._loadflow(
            "lopf", 12, None, None, None, view=True, context=stamped
        )

    assert read().get("unavailable_kind") != "solve_inputs_changed"
    edit(stamped)
    assert read().get("unavailable_kind") == "solve_inputs_changed"


# ── routers/operational_gap.py + services/solver/operational_gap.py ───────────


def test_operational_gap_live_fingerprint_is_the_v1_stamp(stamped, monkeypatch):
    from routers import operational_gap

    active(monkeypatch, stamped)
    # `_flag` reads STALE on `solved != live_fingerprint`; the v1 stamp comes back, so it does not.
    assert (
        operational_gap._live_fingerprint()
        == stamped.network.meta[runs._SOLVED]
        == V1[0]
    )
    edit(stamped)
    assert operational_gap._live_fingerprint() not in (None, V1[0])


# ── services/run_evidence.py ──────────────────────────────────────────────────


def test_capture_retained_keeps_sections_of_a_v1_solve(stamped, monkeypatch):
    from services import retained_results, run_evidence

    captured = {"section": {"rows": 1}}
    monkeypatch.setattr(retained_results, "capture", lambda ctx, token: (captured, []))
    assert run_evidence._capture_retained(stamped, {}) == (captured, V1[0], [])
    edit(stamped)
    kept, fingerprint, warnings = run_evidence._capture_retained(stamped, {})
    assert (
        kept == {}
        and fingerprint == V1[0]
        and "inputs_changed_before_publish" in warnings
    )


# ── services/retained_results.py ──────────────────────────────────────────────


def test_run_binding_binds_a_v1_run(stamped, monkeypatch):
    from services import retained_results, run_evidence

    active(monkeypatch, stamped)
    monkeypatch.setattr(
        run_evidence,
        "get_run_evidence",
        lambda run_id: {
            "status": "completed",
            "fingerprint": V1[0],
            "finished_at": "t",
        },
    )
    monkeypatch.setattr(
        run_evidence, "list_project_runs", lambda **k: {"items": [{"run_id": "r1"}]}
    )
    assert retained_results.run_binding("r1")[1] == {
        "run_is_current": True,
        "inputs_changed_since_run": False,
    }
    edit(stamped)
    assert retained_results.run_binding("r1") == (
        None,
        {"run_is_current": False, "inputs_changed_since_run": True},
    )


# ── harness/calculations.py ───────────────────────────────────────────────────


def test_calculations_find_a_v1_solve_valid(stamped):
    from harness import calculations

    solved_dispatch(stamped)
    assert calculations.solve_matches_inputs(stamped) is True
    raw = calculations.source(stamped, "gt")
    assert (
        raw["input_fingerprint"] == raw["solved_fingerprint"] == V1[0]
        and raw["valid_solve"] is True
    )
    edit(stamped)
    assert calculations.solve_matches_inputs(stamped) is False
    assert calculations.source(stamped, "gt")["input_fingerprint"] != V1[0]


# ── harness/branch_calculations.py / harness/storage_calculations.py ──────────


def test_branch_source_finds_a_v1_solve_valid(stamped, monkeypatch):
    from harness import branch_calculations

    solved_dispatch(stamped)
    # The fixture has no branch, and adding one moves its inputs: a generator stands in for one.
    monkeypatch.setattr(branch_calculations, "BRANCH_CLASSES", ("Generator",))
    monkeypatch.setattr(branch_calculations, "_branch", lambda comp, name, index: {})

    def source():
        return branch_calculations.source(stamped, "gt", False, "Generator")

    assert source()["valid_solve"] is True
    edit(stamped)
    assert source()["valid_solve"] is False


def test_storage_raw_carries_the_v1_fingerprint(stamped):
    from harness import storage_calculations

    solved_dispatch(stamped)
    raw = storage_calculations._raw(stamped, "s", {}, 1.0, 2.0, True, 0.0)
    assert (
        raw["input_fingerprint"] == raw["solved_fingerprint"] == V1[0]
        and raw["valid_solve"] is True
    )
    edit(stamped)
    assert (
        storage_calculations._raw(stamped, "s", {}, 1.0, 2.0, True, 0.0)[
            "input_fingerprint"
        ]
        != V1[0]
    )


# ── harness/run_lifecycle.py ──────────────────────────────────────────────────


def test_saved_project_matches_a_v1_solve(stamped, monkeypatch):
    import contextlib

    from harness import run_lifecycle
    from services import chat_tools, project_registry

    stamped.project_uuid = "p"
    saved = fixture_ctx()
    saved.network_revision = 0
    monkeypatch.setattr(
        chat_tools, "_acting", contextlib.contextmanager(lambda: (yield (None, None)))
    )
    monkeypatch.setattr(
        project_registry, "resolve_project", lambda db, user, uuid: uuid
    )
    monkeypatch.setattr(W, "_load_context", lambda project: saved)
    assert run_lifecycle._saved_matches_solve(stamped) is True
    edit(saved)
    assert run_lifecycle._saved_matches_solve(stamped) is False
