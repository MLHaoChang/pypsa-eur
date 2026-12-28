"""
provenance-graph 04a: runs and results freshness on the graph (`services/provenance_graph/runs.py`).

The scenario table names, per scenario, what each consumer answers now and what it answered before this slice
(GK B V3): the project flow's `freshness_by_kind` (the header's input), `solve_freshness` (the chat stamp,
`chat_tools._with_freshness`, and `run_gates._fresh`) and `edit_card._results_stale`. No row moves toward fresh.
"""

from __future__ import annotations

import pathlib

import pandas as pd
import pypsa
import pytest

from services import workflow_tools
from services.provenance_graph import runs
from services.pypsa_service import PyPSAService

SOLVED, EXACT = (
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
)


@pytest.fixture(autouse=True)
def _no_cache():
    runs._clear_cache_for_tests()
    yield
    runs._clear_cache_for_tests()


def _net():
    n = pypsa.Network()
    n.set_snapshots(range(3))
    n.add("Bus", "b")
    n.add("Generator", "g", bus="b", p_nom=10, marginal_cost=50)
    n.add("Load", "l", bus="b", p_set=5)
    return n


def _solve(n, ctx):
    """What a solve leaves: a dispatch that matches the network, both recorded fingerprints (as
    `workflow_tools._record_solve_inputs` writes them) and an optimal, completed state."""
    n.generators_t.p = pd.DataFrame({"g": [5.0, 5.0, 5.0]}, index=n.snapshots)
    n.meta[SOLVED] = workflow_tools._network_input_fingerprint(ctx)
    n.meta[EXACT] = workflow_tools._network_input_fingerprint(ctx, exact=True)
    ctx.solver_state.update(
        status="completed", condition="optimal", lopf_results=None, ac_pf_results=None
    )


@pytest.fixture
def solved(install_network):
    n = install_network(_net())
    ctx = PyPSAService.get_active_context()
    _solve(n, ctx)
    return n, ctx


def _answers(*, solving=False):
    from harness import edit_card
    from services import flow_service

    by_kind = flow_service._freshness_by_kind(
        flow_service._run_states(solving=solving), has_study=True
    )
    fresh = workflow_tools.solve_freshness()
    return {
        "optimisation": by_kind["optimisation"],
        "loadflow": by_kind["loadflow"],
        "study": by_kind["study"],
        "changed": fresh["inputs_changed_since_solve"],
        "current": fresh["results_current"],
        "edit_card": edit_card._results_stale(),
        "with_freshness": _note_word(),
    }


def _note_word():
    """`chat_tools._with_freshness`'s note on a result read, as a word: stale, not current, or none."""
    from services import chat_tools

    note = chat_tools._with_freshness({}).get("freshness_note") or ""
    return "stale" if note.startswith("stale") else ("not current" if note else "none")


def _value_edit(n, ctx):
    n.generators.at["g", "marginal_cost"] = 60


def _sub_precision_edit(n, ctx):
    """F4: an edit below the plain hash's precision: the plain fingerprint is equal, the exact one differs."""
    fp = workflow_tools._network_input_fingerprint
    plain, exact = fp(ctx), fp(ctx, exact=True)
    n.generators.at["g", "marginal_cost"] = 50 + 1e-11
    # The row's premise, pinned: a precision change must not turn it into a plain value edit.
    assert fp(ctx) == plain
    assert fp(ctx, exact=True) != exact


def _shape_edit(n, ctx):
    n.add("Generator", "g2", bus="b", p_nom=1)


def _raising(n, ctx, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("unreadable")

    monkeypatch.setattr(workflow_tools, "input_digest_set", boom)


def _unrecorded(n, ctx):
    n.meta.pop(SOLVED)
    n.meta.pop(EXACT)


def _plain_only(n, ctx):
    n.meta.pop(EXACT)  # an older save: the exact fingerprint was never recorded


def _loadflow(n, ctx, *, captured=None):
    ctx.solver_state["ac_pf_results"] = {}
    ctx.solver_state["ac_pf_load_mvar"] = {
        "rows": [],
        "error": None,
        "campus_file": False,
        "links": [],
    }  # what every flow records (LOAD-PF-2)
    ctx.solver_state["ac_pf_network_revision"] = (
        ctx.network_revision if captured is None else captured
    )


def _study(n, ctx, *, revision="now"):
    record = {"status": "done"}
    if revision == "now":
        record["network_revision"] = int(ctx.network_revision or 0)
    elif revision is not None:
        record["network_revision"] = revision
    ctx.solver_state["eh_study"] = record


#: scenario → (now, today on master `8ea2ed90f`) per consumer, each its own column (V3): header (the flow's
#: optimisation word, `freshness_by_kind`), with_freshness (`chat_tools._with_freshness`'s note), current
#: (`results_current`, which `run_gates._fresh` returns), changed (`inputs_changed_since_solve`), edit_card
#: (`_results_stale`). "raise" was an exception out of `solve_freshness`. Today's values were read by running these
#: scenarios on master.
_COLS = ("optimisation", "with_freshness", "current", "changed", "edit_card")


def _row(*values):
    return dict(zip(_COLS, values))


SCENARIOS = {
    "solved, untouched": (
        [],
        _row("fresh", "none", True, False, False),
        _row("fresh", "none", True, False, False),
    ),
    "value edit, same dispatch shape": (
        [_value_edit],
        _row("stale", "stale", False, True, True),
        _row("fresh", "stale", False, True, True),
    ),
    "sub-precision value edit (plain equal, exact differs)": (
        [_sub_precision_edit],
        _row("stale", "stale", False, True, True),
        _row("fresh", "stale", False, True, False),
    ),
    "shape edit": (
        [_shape_edit],
        _row("stale", "stale", False, True, True),
        _row("stale", "stale", False, True, True),
    ),
    "current fingerprint unreadable": (
        [_raising],
        _row("stale", "stale", False, True, True),
        _row("fresh", "raise", "raise", "raise", True),
    ),
    "no solve recorded its inputs (a loaded network)": (
        [_unrecorded],
        _row("uncompared", "none", False, None, False),
        _row("fresh", "none", False, None, False),
    ),
    "exact fingerprint never recorded": (
        [_plain_only],
        _row("stale", "stale", False, True, True),
        _row("fresh", "stale", False, True, False),
    ),
}

#: Worse is larger; a consumer may move up the order, never down (V3).
RANK = {"fresh": 0, False: 0, None: 1, "uncompared": 1, "stale": 2, True: 2, "raise": 2}
#: For `current` (results_current), True is the fresh end; and a note's words.
RANK_CURRENT = {True: 0, False: 2, "raise": 2}
RANK_NOTE = {"none": 0, "not current": 1, "stale": 2, "raise": 2}


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_every_consumer_agrees_with_the_optimisation_verdict(solved, monkeypatch, name):
    n, ctx = solved
    steps, now, before = SCENARIOS[name]
    for step in steps:
        step(n, ctx, monkeypatch) if step is _raising else step(n, ctx)
    got = _answers()
    assert {k: got[k] for k in now} == now, name
    verdict = runs.results_verdicts(runs.read())["optimisation"].state
    assert got["optimisation"] == (
        verdict if verdict in ("fresh", "stale") else "uncompared"
    )
    # The chat stamp and the header agree: stale exactly when the verdict is.
    assert (
        (got["changed"] is True) == (got["optimisation"] == "stale") == got["edit_card"]
    )
    # `run_gates._fresh` reads `results_current`: never current unless the verdict is fresh (V3: None is not fresh).
    assert got["current"] is (got["optimisation"] == "fresh")
    for key in now:
        rank = {"current": RANK_CURRENT, "with_freshness": RANK_NOTE}.get(key, RANK)
        assert rank[now[key]] >= rank[before[key]], (name, key)


def test_run_gates_fresh_treats_no_recorded_inputs_as_not_fresh(solved):
    from services import run_gates

    n, ctx = solved
    env = run_gates.Env.__new__(run_gates.Env)
    object.__setattr__(env, "ctx", ctx)
    # An LP-only profile: `_fresh` reads the run's profile (study harness 15).
    object.__setattr__(env, "task", {"run": {"profile": "eh_microgrid@1"}})
    assert run_gates._fresh(env) is True
    _unrecorded(n, ctx)
    assert workflow_tools.solve_freshness()["inputs_changed_since_solve"] is None
    assert run_gates._fresh(env) is False


# ── the load flow and the study ─────────────────────────────────────────────


def test_the_load_flow_reads_its_own_counter(solved):
    n, ctx = solved
    _loadflow(n, ctx)
    assert _answers()["loadflow"] == "fresh"
    ctx.network_revision = int(ctx.network_revision or 0) + 1
    assert _answers()["loadflow"] == "stale"


def test_a_load_flow_whose_loads_changed_power_factor_is_stale(solved, monkeypatch):
    """LOAD-PF-2: neither the counter nor the dispatch tells; the edge to the loads' power factor does."""
    from services import load_reactive

    n, ctx = solved
    _loadflow(n, ctx)
    monkeypatch.setattr(load_reactive, "outdated", lambda ctx, state: "changed")
    got = runs.results_verdicts(runs.read())["loadflow"]
    assert got.state == "stale" and [(b.edge, b.dst) for b in got.broken] == [
        ("derived_from", "input:load_pf")
    ]


@pytest.mark.parametrize("captured", ["7", True, 1.0])
def test_a_load_flow_counter_that_is_not_an_int_reads_stale(solved, captured):
    n, ctx = solved
    ctx.network_revision = 1
    _loadflow(n, ctx, captured=captured)
    assert _answers()["loadflow"] == "stale"


def test_the_load_flow_on_a_stale_dispatch_is_stale_through_the_graph(solved):
    """No edit seam was crossed (the counter still matches), but the dispatch it read no longer describes the
    inputs: the load flow is stale through `derived_from` to the optimisation, not by its own counter."""
    n, ctx = solved
    _loadflow(n, ctx)
    _value_edit(n, ctx)
    got = runs.results_verdicts(runs.read())["loadflow"]
    assert got.state == "stale"
    assert [b.edge for b in got.broken] == ["computed_in"]
    assert got.broken[0].src == runs.results_id("optimisation")
    assert _answers()["loadflow"] == "stale"


def test_a_load_flow_on_a_loaded_network_is_uncompared(solved):
    n, ctx = solved
    _loadflow(n, ctx)
    _unrecorded(n, ctx)
    assert _answers()["loadflow"] == "uncompared"


@pytest.mark.parametrize(
    "revision, want", [("now", "fresh"), (-1, "stale"), (None, "uncompared")]
)
def test_the_study_reads_edited_since(solved, revision, want):
    n, ctx = solved
    _study(n, ctx, revision=revision)
    assert _answers()["study"] == want


def test_nothing_ran_reads_not_run_and_hashes_nothing(install_network, monkeypatch):
    install_network(_net())
    calls = []
    real = workflow_tools.input_digest_set
    monkeypatch.setattr(
        workflow_tools,
        "input_digest_set",
        lambda *a, **k: calls.append(1) or real(*a, **k),
    )
    got = _answers()
    assert (got["optimisation"], got["loadflow"], got["study"]) == ("not_run",) * 3
    assert got["changed"] is None and got["edit_card"] is False
    assert calls == []


def test_the_one_word_takes_the_worst_kind():
    from services import flow_service as F

    word = F._freshness
    assert word({"optimisation": "fresh", "study": "stale"}, running=False) == "stale"
    assert (
        word({"optimisation": "uncompared", "study": "fresh"}, running=False)
        == "uncompared"
    )
    assert word({"optimisation": "fresh", "study": "not_run"}, running=False) == "fresh"
    assert (
        word({"optimisation": "not_run", "study": "not_run"}, running=False)
        == "not_run"
    )
    assert word({"optimisation": "stale", "study": "stale"}, running=True) == "running"


# ── V1, V2: one wrapper; None never matches ─────────────────────────────────


def test_every_alias_returns_the_one_wrapper_s_bytes(solved, monkeypatch):
    from harness import edit_card
    from services import assistant_tasks, run_envelope, run_evidence, run_gates

    _, ctx = solved
    plain = runs.input_fingerprint(ctx)
    exact = runs.input_fingerprint(ctx, exact=True)
    assert plain == workflow_tools._network_input_fingerprint(ctx)
    assert exact == workflow_tools._network_input_fingerprint(ctx, exact=True)
    assert run_gates.fingerprint(ctx) == run_envelope._fingerprint(ctx) == plain
    assert run_evidence._input_fingerprint(ctx) == plain
    assert assistant_tasks._fingerprint() == edit_card._fingerprint() == plain
    assert run_envelope._exact(ctx) == exact
    # An empty digest and no context are no fingerprint (V1).
    monkeypatch.setattr(
        workflow_tools, "input_digest_set", lambda *a, **k: ("", frozenset({""}))
    )
    for got in (
        run_gates.fingerprint(ctx),
        run_envelope._fingerprint(ctx),
        run_envelope._exact(ctx),
        run_evidence._input_fingerprint(ctx),
        assistant_tasks._fingerprint(),
        edit_card._fingerprint(),
        runs.input_fingerprint(None),
    ):
        assert got is None


def test_the_fingerprint_bytes_are_pinned(install_network):
    """P4: the digest every stored record holds is unchanged by this slice."""
    install_network(_net())
    ctx = PyPSAService.get_active_context()
    assert runs.input_fingerprint(ctx) == PINNED
    assert runs.input_fingerprint(ctx, exact=True) == PINNED_EXACT


#: `_net()`'s fingerprints on master `e264eecbf`, before this slice.
PINNED = "c561840daf49d3d23c8883389725934c1e5250d805a01222accb9e725f20304b"
PINNED_EXACT = "1d5934ea55ff7a5f1e0ad35f45fa7404f5e84fad7601bc0c8991cfc114b541b5"


def test_a_recorded_none_against_a_current_none_is_never_fresh(solved, monkeypatch):
    """V2: no recorded fingerprint and no readable current one compare nothing: the verdict is uncompared, the
    chat says None (no claim), and nothing reads fresh or current."""
    n, ctx = solved
    _unrecorded(n, ctx)
    _raising(n, ctx, monkeypatch)
    # The premise: the current fingerprint is unreadable (None) for real, so this is None against None.
    assert runs.input_fingerprint(ctx) is None
    r = runs.read()
    assert r.solved is None and r.current is None
    assert runs.results_verdicts(r)["optimisation"].state == "uncompared"
    got = _answers()
    assert got["optimisation"] == "uncompared" and got["changed"] is None
    assert got["current"] is False


def test_an_empty_recorded_fingerprint_is_no_record(solved, monkeypatch):
    n, ctx = solved
    n.meta[SOLVED] = ""
    monkeypatch.setattr(
        workflow_tools, "input_digest_set", lambda *a, **k: ("", frozenset({""}))
    )
    # The premise: an empty digest is no fingerprint, on the current side as on the recorded one.
    assert runs.input_fingerprint(ctx) is None
    assert runs.read().solved is None
    assert _answers()["optimisation"] == "uncompared"


# ── V4: one read ────────────────────────────────────────────────────────────


def test_an_edit_right_after_the_read_is_never_read_as_fresh(solved, monkeypatch):
    """#1384 N1: an edit (with its seam's counter bump) that lands right after the fingerprint was read: the read
    is taken again, and the verdict describes the edited network."""
    n, ctx = solved
    real = runs._current
    landed = []

    def then_edit(*a, **k):
        out = real(*a, **k)
        if not landed:
            landed.append(1)
            _value_edit(n, ctx)
            ctx.network_revision = int(ctx.network_revision or 0) + 1
        return out

    monkeypatch.setattr(runs, "_current", then_edit)
    assert runs.results_verdicts(runs.read())["optimisation"].state == "stale"


def test_a_network_that_keeps_moving_reads_unreadable(solved, monkeypatch):
    n, ctx = solved
    real = runs._current

    def always(*a, **k):
        out = real(*a, **k)
        ctx.network_revision = int(ctx.network_revision or 0) + 1
        return out

    monkeypatch.setattr(runs, "_current", always)
    r = runs.read()
    assert r.current is None
    assert runs.results_verdicts(r)["optimisation"].state == "stale"


# ── V5: the flow's cache ────────────────────────────────────────────────────


def test_the_flow_hashes_once_per_edit(solved, monkeypatch):
    n, ctx = solved
    calls = []
    real = workflow_tools.input_digest_set
    monkeypatch.setattr(
        workflow_tools,
        "input_digest_set",
        lambda *a, **k: calls.append(k.get("exact", False)) or real(*a, **k),
    )
    for _ in range(3):
        assert (
            runs.results_verdicts(runs.read(cached=True))["optimisation"].state
            == "fresh"
        )
    assert calls == [False, True]
    # An edit through a seam bumps the counter: the next read hashes again and sees it.
    _value_edit(n, ctx)
    ctx.network_revision = int(ctx.network_revision or 0) + 1
    assert (
        runs.results_verdicts(runs.read(cached=True))["optimisation"].state == "stale"
    )
    assert calls == [False, True, False]
    # A new network object on the same context is never served the old one's hash.
    other = n.copy()
    other.meta = dict(n.meta)
    ctx.network = other
    runs.read(cached=True)
    assert calls == [False, True, False, False]


# ── what the mutants asked for (V9) ─────────────────────────────────────────


def test_an_unreadable_current_fingerprint_is_named_as_such(solved, monkeypatch):
    n, ctx = solved
    _raising(n, ctx, monkeypatch)
    (broke,) = runs.results_verdicts(runs.read())["optimisation"].broken
    assert broke.edge == "computed_in" and broke.reason.startswith("cannot be read now")


def test_no_context_or_no_network_reads_nothing(monkeypatch):
    import types

    def boom():
        raise RuntimeError("no active project")

    monkeypatch.setattr(PyPSAService, "get_active_context", boom)
    for r in (runs.read(), runs.read(types.SimpleNamespace(network=None))):
        assert (r.dispatch, r.solved, r.current) == ("none", None, None)
        assert runs.results_verdicts(r)["optimisation"].state == "uncompared"
    assert runs.active_input_fingerprint() is None


def test_a_bare_context_is_read_with_its_defaults():
    """A context with no solver state, edit counter or lock: read, never raised."""
    import types

    r = runs.read(
        types.SimpleNamespace(network=_net(), solver_state=None, network_revision=None)
    )
    assert r.solved is None and r.revision == 0 and r.study_done is False
    assert r.loadflow_ran is False


def test_a_context_with_no_solver_state_lock_still_reads_its_records():
    import types

    r = runs.read(
        types.SimpleNamespace(
            network=_net(),
            solver_state={"ac_pf_results": {}, "ac_pf_network_revision": 3},
            network_revision=3,
        )
    )
    assert r.loadflow_ran is True and r.loadflow_revision == 3


def test_the_lock_is_released_after_the_read(solved):
    import threading

    _, ctx = solved
    runs.read()
    got = []

    def other():
        ok = ctx.mutation_lock.acquire(timeout=2)
        got.append(ok)
        if ok:
            ctx.mutation_lock.release()

    t = threading.Thread(target=other)
    t.start()
    t.join()
    assert got == [True]


def test_only_the_active_context_reads_the_transient_rows(solved, monkeypatch):
    import copy

    from services import dispatch_status as D

    _, ctx = solved
    seen = []
    real = D.dispatch_status
    monkeypatch.setattr(
        D,
        "dispatch_status",
        lambda n, *, transient=None: (
            seen.append(transient) or real(n, transient=transient)
        ),
    )
    runs.read(ctx)
    runs.read(copy.copy(ctx))
    assert seen == [None, {}]


def test_a_network_swapped_during_the_read_is_unreadable(solved, monkeypatch):
    n, ctx = solved
    real = runs._current

    def swap(*a, **k):
        out = real(*a, **k)
        other = n.copy()
        other.meta = dict(n.meta)
        ctx.network = other  # no counter bump: the object identity alone moved
        return out

    monkeypatch.setattr(runs, "_current", swap)
    assert runs.read().current is None


@pytest.mark.parametrize("status", ["running", "failed"])
def test_a_study_that_is_not_done_reads_not_run(solved, status):
    n, ctx = solved
    ctx.solver_state["eh_study"] = {"status": status, "network_revision": 0}
    assert _answers()["study"] in ("not_run", "running")
    assert runs.read().study_done is False


def test_the_flow_s_study_is_null_without_a_study_and_the_load_flow_needs_results(
    solved,
):
    from services import flow_service as F

    n, ctx = solved
    states = F._run_states(solving=False)
    assert F._freshness_by_kind(states, has_study=False)["study"] is None
    assert F._freshness_by_kind(states, has_study=True)["study"] == "not_run"
    assert states["loadflow"] == "not_run"  # results, but no load flow ran
    _loadflow(n, ctx)
    n.generators_t.p = n.generators_t.p.iloc[:, :0]  # an edit cleared the dispatch
    assert F._run_states(solving=False)["loadflow"] == "not_run"


def test_results_current_still_needs_check_answers_guard(solved):
    """A fresh verdict is not enough: a solve that did not finish optimal is never current."""
    _, ctx = solved
    ctx.solver_state["condition"] = "infeasible"
    got = workflow_tools.solve_freshness()
    assert got == {"inputs_changed_since_solve": False, "results_current": False}


def test_loadflow_current_is_the_flow_s_load_flow_word(solved):
    """`run_lifecycle.loadflow_current` (the chat's re-run check, `project_readiness`) says what the flow's
    `freshness_by_kind.loadflow` says."""
    from harness import run_lifecycle

    n, ctx = solved
    assert run_lifecycle.loadflow_current(ctx) is False  # no load flow ran
    _loadflow(n, ctx)
    assert run_lifecycle.loadflow_current(ctx) is True
    assert _answers()["loadflow"] == "fresh"
    kept = n.generators_t.p
    n.generators_t.p = kept.iloc[:, :0]  # the dispatch cleared, nothing else moved
    assert run_lifecycle.loadflow_current(ctx) is False
    n.generators_t.p = kept
    _value_edit(n, ctx)  # the dispatch it read no longer describes the inputs
    assert run_lifecycle.loadflow_current(ctx) is False
    # The seam's counter bump, which the flow's cache keys on.
    ctx.network_revision = int(ctx.network_revision or 0) + 1
    assert _answers()["loadflow"] == "stale"


# ── locks (#1384 N1) ─────────────────────────────────────────────────────────


def _held(ctx):
    """Another thread holds the mutation lock until the returned `release` is called."""
    import threading

    held, done = threading.Event(), threading.Event()

    def holder():
        with ctx.mutation_lock:
            held.set()
            done.wait(10)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(5)

    def release():
        done.set()
        t.join()

    return release


@pytest.mark.parametrize("solving", [False, True])
def test_a_freshness_read_never_waits_for_the_mutation_lock(
    solved, monkeypatch, solving
):
    """F2: another thread holding the mutation lock (a save, a hand-over, or a solve) neither stalls the header or the
    chat read nor makes it stale: they read what they read with the lock free."""
    from services import flow_service

    _, ctx = solved
    if solving:  # a solve holds the lock for its whole run; the flow reports it running
        monkeypatch.setattr(
            flow_service, "_solver_in_flight", lambda: True, raising=False
        )
    release = _held(ctx)
    real_lock = ctx.mutation_lock
    waits = []

    class Spy:
        def acquire(self, blocking=True, timeout=-1):
            waits.append((blocking, timeout))
            return real_lock.acquire(blocking, timeout)

        def release(self):
            real_lock.release()

    ctx.mutation_lock = Spy()
    try:
        cached = runs.results_verdicts(runs.read(cached=True))["optimisation"].state
        live = runs.results_verdicts(runs.read())["optimisation"].state
        chat = workflow_tools.solve_freshness()
    finally:
        ctx.mutation_lock = real_lock
        release()
    assert cached == live == "fresh"
    assert chat["inputs_changed_since_solve"] is False
    assert waits and all(w == (False, -1) for w in waits), (
        waits
    )  # never a blocking acquire


def test_a_held_lock_still_reads_an_edit_as_stale(solved):
    """F2: never waiting is not reading blind: an edit made before the read is stale with the lock held."""
    n, ctx = solved
    _value_edit(n, ctx)
    release = _held(ctx)
    try:
        assert runs.results_verdicts(runs.read())["optimisation"].state == "stale"
    finally:
        release()


# ── F1: every writer of a hashed input invalidates the cache ────────────────


def _hashes(monkeypatch):
    calls = []
    real = workflow_tools.input_digest_set
    monkeypatch.setattr(
        workflow_tools,
        "input_digest_set",
        lambda *a, **k: calls.append(k.get("exact", False)) or real(*a, **k),
    )
    return calls


def _agree():
    """The cached verdict is the live one (the property: never served for another state)."""
    cached = runs.results_verdicts(runs.read(cached=True))["optimisation"].state
    live = runs.results_verdicts(runs.read())["optimisation"].state
    assert cached == live, (cached, live)
    return cached


def test_a_finance_edit_reaches_the_cache(solved):
    """F1(a): PUT /api/simulation/finance writes `solver_config.finance`, which the fingerprint hashes, and bumps
    nothing. The stamp digests the goal-free config."""
    _, ctx = solved
    assert _agree() == "fresh"
    import dataclasses

    config = ctx.solver_state["solver_config"]
    # As the route writes it: the config rebuilt with the new finance, no bump.
    ctx.solver_state["solver_config"] = dataclasses.replace(
        config, finance={"discount_rate": 0.0731}
    )
    assert _agree() == "stale"


@pytest.mark.parametrize("name", ["eh_template.json", "island_config.json"])
def test_a_sidecar_write_reaches_the_cache(solved, monkeypatch, tmp_path, name):
    """F1(c): `dc_backup.save_backup` (PUT dc-backup) writes the DC spec in `eh_template.json`; PUT island and POST
    island/preset write `island_config.json`. The reserve floors and the DC curtailment terms the fingerprint hashes
    come from them, and neither write bumps. The stamp digests both files, so the next read hashes again."""
    _, ctx = solved
    monkeypatch.setattr(ctx, "storage_dir", tmp_path, raising=False)
    (tmp_path / name).write_text('{"v": 1}')
    calls = _hashes(monkeypatch)
    runs.read(cached=True)
    runs.read(cached=True)
    first = len(calls)
    (tmp_path / name).write_text('{"v": 2}')
    runs.read(cached=True)
    assert len(calls) > first


def test_a_case_stamp_digests_the_marker_it_reads(solved, monkeypatch, tmp_path):
    """A sensitivity case reads its base's marker (`template_marker.source_path`), so the stamp digests that file,
    not the case folder's absent own one: an edit to the base's marker reaches the cache."""
    from services import template_marker

    _, ctx = solved
    case_dir, base_dir = tmp_path / "case", tmp_path / "base"
    case_dir.mkdir()
    base_dir.mkdir()
    base_marker = base_dir / template_marker.MARKER_FILE
    base_marker.write_text('{"v": 1}')
    monkeypatch.setattr(ctx, "storage_dir", case_dir, raising=False)
    monkeypatch.setattr(
        template_marker,
        "source_path",
        lambda d: base_marker if pathlib.Path(d) == case_dir else None,
    )
    calls = _hashes(monkeypatch)
    runs.read(cached=True)
    runs.read(cached=True)
    first = len(calls)
    base_marker.write_text('{"v": 2}')
    runs.read(cached=True)
    assert len(calls) > first


def test_the_chat_seam_moves_the_input_generation_after_its_handler(
    solved, monkeypatch
):
    """F1(b): the chat seam bumps the edit counter before the handler; a poll in between caches the pre-edit hash
    at the new counter. The handler is wrapped so the input generation moves once it returns, or raises."""
    from harness import loop

    n, ctx = solved
    calls = _hashes(monkeypatch)
    ctx.network_revision = int(ctx.network_revision or 0) + 1  # the seam's bump
    assert (
        _agree() == "fresh"
    )  # a poll before the handler runs caches the pre-edit hash

    def handler():
        _value_edit(n, ctx)
        return {"ok": True}

    assert loop._bump_inputs_after(handler, ctx)() == {"ok": True}
    assert _agree() == "stale"

    def raising():
        raise RuntimeError("part-way")

    before = ctx.input_generation
    with pytest.raises(RuntimeError):
        loop._bump_inputs_after(raising, ctx)()
    assert ctx.input_generation == before + 1
    assert calls


def test_a_profile_apply_reaches_the_cache(install_network):
    """F1: the profile apply routes (/api/projects/{name}/profiles/...) and their chat tools write `user_ts` and the
    network through `assign_profile`, crossing no edit seam; it moves the input generation after the write."""
    from services.profile_gen.apply import assign_profile
    from tests.test_profile_gen_load_family import NOW, _gen

    n = pypsa.Network()
    idx = pd.date_range("2023-01-01", "2023-12-31T23:00", freq="h", name="snapshot")
    n.set_snapshots(idx)
    n.add("Bus", "B1")
    n.add("Load", "L1", bus="B1")
    install_network(n)
    ctx = PyPSAService.get_active_context()
    stamp = runs._stamp(ctx)
    res = _gen("commercial", {"peak_mw": None, "annual_mwh": 8000.0})
    assign_profile(
        ctx,
        "L1",
        res.series["L1"],
        res.meta,
        component_type="loads",
        attribute="p_set",
        now=NOW,
    )
    assert runs._stamp(ctx) != stamp


def test_a_profile_apply_moves_the_stamp_after_its_write(install_network, monkeypatch):
    """M4: a poll while `assign_profile` writes (here: once the profiles are on the network) caches at the stamp of
    that moment; the bump lands after, so the cache never serves that entry. A raising reapply still bumps."""
    from services.profile_gen import apply
    from tests.test_profile_gen_load_family import NOW, _gen

    n = pypsa.Network()
    idx = pd.date_range("2023-01-01", "2023-12-31T23:00", freq="h", name="snapshot")
    n.set_snapshots(idx)
    n.add("Bus", "B1")
    n.add("Load", "L1", bus="B1")
    install_network(n)
    ctx = PyPSAService.get_active_context()
    res = _gen("commercial", {"peak_mw": None, "annual_mwh": 8000.0})
    seen = []
    real = apply._reapply_user_ts_to_network

    def polled(*a, **k):
        out = real(*a, **k)
        runs.read(cached=True)
        seen.append(runs._stamp(ctx))
        return out

    monkeypatch.setattr(apply, "_reapply_user_ts_to_network", polled)
    kw = dict(component_type="loads", attribute="p_set", now=NOW)
    apply.assign_profile(ctx, "L1", res.series["L1"], res.meta, **kw)
    assert seen and runs._stamp(ctx) != seen[-1]

    def raising(*a, **k):
        raise RuntimeError("part-way")

    monkeypatch.setattr(apply, "_reapply_user_ts_to_network", raising)
    before = runs._stamp(ctx)
    with pytest.raises(RuntimeError):
        apply.assign_profile(ctx, "L1", res.series["L1"], res.meta, **kw)
    assert runs._stamp(ctx) != before


def _poll_in_the_reapply_window(monkeypatch):
    """Poll once the restored `user_ts` are back on the network: the last moment before the route's bump."""
    from routers import network as network_router

    seen = []
    real = network_router._reapply_user_ts_to_network

    def polled(*a, **k):
        out = real(*a, **k)
        ctx = PyPSAService.get_active_context()
        runs.read(cached=True)
        seen.append((ctx, runs._stamp(ctx)))
        return out

    monkeypatch.setattr(network_router, "_reapply_user_ts_to_network", polled)
    return seen


def test_a_snapshot_restore_moves_the_stamp_after_the_user_ts(
    client, api_project, monkeypatch
):
    """F1: `restore_snapshot` sets the revision with the results state, then restores and reapplies `user_ts`. A
    poll in that window caches the network without them; the stamp moves once they are in."""
    name = api_project("pgrestore")
    r = client.post(f"/api/projects/{name}/snapshots", json={"label": "v1"})
    assert r.status_code in (200, 201), r.text
    seen = _poll_in_the_reapply_window(monkeypatch)
    r = client.post(f"/api/projects/{name}/snapshots/{r.json()['id']}/restore")
    assert r.status_code == 200, r.text
    assert seen
    ctx, stamp = seen[-1]
    assert runs._stamp(ctx) != stamp


def test_a_project_load_moves_the_stamp_after_the_user_ts(
    client, api_project, monkeypatch
):
    """F1: `load_project` has the same order as the restore (results state, then `user_ts`)."""
    name = api_project("pgload")
    seen = _poll_in_the_reapply_window(monkeypatch)
    r = client.get(f"/api/projects/{name}")
    assert r.status_code == 200, r.text
    assert seen
    ctx, stamp = seen[-1]
    assert runs._stamp(ctx) != stamp


def test_the_chat_seam_polled_inside_the_handler_never_serves_the_pre_edit_hash(
    client, solved, monkeypatch
):
    """F1(b) at the seam: drive `_dispatch_real_tool_call` with an editing tool and poll from inside its handler,
    before the write. The seam's `bump_revision` has landed, so that poll caches the pre-edit hash at the new
    revision; the input generation must move after the handler (not before it, and not never)."""
    from harness import loop
    from services import chat_service, chat_tools

    n, ctx = solved
    name = "update_component"
    real = chat_tools.DISPATCHERS[name]
    polled = []

    def handler(*a, **k):
        polled.append(_agree())
        return real(*a, **k)

    monkeypatch.setitem(chat_tools.DISPATCHERS, name, handler)
    chat_service._reset_sessions_for_tests()
    session = chat_service.ChatSession()
    args = {
        "component_class": "Generator",
        "name": "g",
        "attrs": {"marginal_cost": 60.0},
    }
    for event, data in loop._dispatch_real_tool_call(
        session, {"id": "tu-1", "name": name, "input": args}, []
    ):
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    assert polled == ["fresh"]
    assert n.generators.at["g", "marginal_cost"] == 60.0
    assert _agree() == "stale"


def _a_write_that_mutates_then(monkeypatch, fail):
    """Patch the generator PUT's handler: it swaps in another context mid-request (as undo, "New" and import do),
    changes that context's network in place, then fails with `fail`. The context the request started on (the
    active one in the middleware) and the one it ended on differ, so a bump of the active context is told apart
    from a bump of the request's own (W2). Records both, with their input generations before the write."""
    from routers import network as network_router
    from services.project_context import ProjectContext

    seen = {}

    def handler(component, list_name, name, attrs, cost_basis=None):
        started = PyPSAService.get_active_context()
        ended = ProjectContext(network=_net())
        PyPSAService._note_request_ctx(ended)
        seen["started"], seen["started_before"] = (
            started,
            int(started.input_generation or 0),
        )
        seen["ctx"], seen["before"] = ended, int(ended.input_generation or 0)
        ended.network.generators.at[name, "marginal_cost"] = 77.0
        raise fail

    monkeypatch.setattr(network_router, "_update_component", handler)
    return seen


def _only_the_request_s_context_moved(seen):
    assert seen["ctx"] is not seen["started"]
    assert seen["ctx"].network.generators.at["g", "marginal_cost"] == 77.0
    assert int(seen["ctx"].input_generation or 0) == seen["before"] + 1
    assert int(seen["started"].input_generation or 0) == seen["started_before"]


def test_a_refused_network_write_still_moves_the_stamp(
    client, install_network, monkeypatch
):
    """A route under /api/network may change the network in place and then fail; the middleware's revision bump
    is 2xx-only, so on a 4xx/5xx it moves the request's own inputs stamp instead (W2)."""
    from fastapi import HTTPException

    install_network(_net())
    seen = _a_write_that_mutates_then(
        monkeypatch, HTTPException(409, "refused part-way")
    )
    r = client.put(
        "/api/network/generators/g", json={"name": "g", "bus": "b", "p_nom": 10.0}
    )
    assert r.status_code == 409, r.text
    _only_the_request_s_context_moved(seen)


def test_a_network_write_that_raises_still_moves_the_stamp(
    client, install_network, monkeypatch
):
    """G1: a write that changes the network and then raises never reaches either status branch; the middleware
    moves the request's inputs stamp and re-raises."""
    install_network(_net())
    seen = _a_write_that_mutates_then(monkeypatch, RuntimeError("part-way"))
    with pytest.raises(RuntimeError, match="part-way"):
        client.put(
            "/api/network/generators/g", json={"name": "g", "bus": "b", "p_nom": 10.0}
        )
    _only_the_request_s_context_moved(seen)


def test_a_bundle_import_moves_the_stamp_after_the_user_ts(
    client, api_project, monkeypatch
):
    """G2: `import_bundle` restores and reapplies `user_ts` like a load; a bundle without `network_revision`
    leaves the revision where it was, so the stamp moves after the reapply."""
    import io
    import json
    import zipfile

    name = api_project("pgbundle")
    raw = zipfile.ZipFile(
        io.BytesIO(client.get(f"/api/projects/{name}/bundle").content)
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for item in raw.infolist():
            data = raw.read(item)
            if item.filename.endswith("metadata.json"):
                meta = json.loads(data)
                meta.pop("network_revision", None)
                data = json.dumps(meta).encode()
            z.writestr(item, data)
    assert any(i.filename.endswith("metadata.json") for i in raw.infolist())
    from tests.bundle_util import refresh_manifest

    bundle = refresh_manifest(
        out.getvalue()
    )  # the edit changes members, so the manifest is rebuilt (project-io 02)
    seen = _poll_in_the_reapply_window(monkeypatch)
    r = client.post(
        "/api/projects/import_bundle",
        files={"file": ("pg.zip", bundle, "application/zip")},
        params={"name": "pgbundle_imported"},
    )
    assert r.status_code in (200, 201), r.text
    assert seen
    ctx, stamp = seen[-1]
    assert runs._stamp(ctx) != stamp


def test_the_cache_hashes_once_per_state_for_concurrent_polls(solved, monkeypatch):
    """F3: single flight. Concurrent polls of one state hash once (one plain, one exact), not once each."""
    import threading
    import time

    calls = []
    real = workflow_tools.input_digest_set

    def slow(*a, **k):
        calls.append(k.get("exact", False))
        time.sleep(0.2)
        return real(*a, **k)

    monkeypatch.setattr(workflow_tools, "input_digest_set", slow)
    out = []
    threads = [
        threading.Thread(
            target=lambda: out.append(
                runs.results_verdicts(runs.read(cached=True))["optimisation"].state
            )
        )
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert out == ["fresh"] * 4
    assert sorted(calls) == [False, True]


def test_an_entry_is_not_stored_when_the_state_moved_during_the_hash(
    solved, monkeypatch
):
    """A hash during which the stamp moved is returned, never stored for the stamp read before it."""
    _, ctx = solved
    real = workflow_tools.input_digest_set
    moved = []

    def moving(*a, **k):
        if not moved:
            moved.append(1)
            ctx.input_generation += 1
        return real(*a, **k)

    monkeypatch.setattr(workflow_tools, "input_digest_set", moving)
    stamp = runs._stamp(ctx)
    runs._cached_fingerprint(ctx, stamp, exact=False)
    assert runs._lookup((id(ctx), False), ctx, ctx.network, stamp) is runs._MISS


def test_solver_state_is_read_under_its_lock_inside_the_mutation_lock(solved):
    """Lock order: the mutation lock, then `solver_state_lock` (as `loadflow_current` took it)."""
    _, ctx = solved
    seen = []
    real_state = ctx.solver_state_lock

    class Spy:
        def __enter__(self):
            # An RLock held by this thread can be taken again; another thread's cannot.
            seen.append(ctx.mutation_lock._is_owned())
            return real_state.__enter__()

        def __exit__(self, *exc):
            return real_state.__exit__(*exc)

    ctx.solver_state_lock = Spy()
    try:
        runs.read()
    finally:
        ctx.solver_state_lock = real_state
    assert seen == [True]


# ── V2: a recorded None against a current None (the touched comparers) ───────


def test_the_edit_card_never_reads_none_against_none_as_unchanged(solved, monkeypatch):
    """`edit_card._results_stale`: no recorded fingerprint compares nothing (uncompared, not claimed stale, as
    before); a recorded one against an unreadable current one is stale."""
    from harness import edit_card

    n, ctx = solved
    _raising(n, ctx, monkeypatch)
    assert edit_card._fingerprint() is None
    assert edit_card._results_stale() is True  # recorded vs None
    _unrecorded(n, ctx)
    assert edit_card._results_stale() is False  # None vs None: no claim either way
    assert runs.results_verdicts(runs.read())["optimisation"].state == "uncompared"


def test_the_envelope_chain_never_reads_none_against_none_as_no_drift(
    solved, monkeypatch
):
    """`run_envelope.chain_head`: a chain whose last link holds None and a current None is unreadable, not 'no
    drift'."""
    from services import run_envelope

    n, ctx = solved
    _raising(n, ctx, monkeypatch)
    monkeypatch.setattr(run_envelope, "live", lambda _p: True)
    monkeypatch.setattr(
        run_envelope,
        "_load",
        lambda _p: {"id": "e", "state": "granted", "chain": [], "fingerprint": None},
    )
    assert run_envelope.chain_head("unused", ctx) == (None, "fingerprint_unreadable")


def test_a_brief_never_reads_none_against_none_as_current(solved, monkeypatch):
    """`assistant_tasks._stale`: a brief recorded on None against a current None is stale (fail closed)."""
    from services import assistant_tasks

    n, ctx = solved
    _raising(n, ctx, monkeypatch)
    # The premise: the current fingerprint is unreadable (None) for real, so this is None against None.
    assert assistant_tasks._fingerprint(None) is None
    task = {"id": "t", "brief": {"x": 1}, "status": "ready", "fingerprint": None}
    assert assistant_tasks._stale(task) is True


def test_run_evidence_never_keeps_captures_on_none_against_none(solved, monkeypatch):
    """V2: `run_evidence._capture_retained` keeps the retained sections only when the current fingerprint matches
    the solved one; no recorded one and no readable current one compare nothing, so nothing is kept."""
    from services import retained_results, run_evidence

    n, ctx = solved
    monkeypatch.setattr(
        retained_results, "capture", lambda _ctx, _token: ({"x": {"v": 1}}, [])
    )
    kept, _fp, _w = run_evidence._capture_retained(ctx, {})
    assert kept == {"x": {"v": 1}}  # matching: kept
    _unrecorded(n, ctx)
    _raising(n, ctx, monkeypatch)
    kept, fp, _w = run_evidence._capture_retained(ctx, {})
    assert fp is None and kept == {}


def test_an_entry_is_never_served_to_another_context(solved):
    """The key holds `id(ctx)`; an id reused by a later context never serves the earlier one's entry."""
    import types

    _, ctx = solved
    stamp = runs._stamp(ctx)
    runs._cached_fingerprint(ctx, stamp, exact=False)
    key = (id(ctx), False)
    assert runs._lookup(key, ctx, ctx.network, stamp) is not runs._MISS
    other = types.SimpleNamespace(network=ctx.network)
    assert runs._lookup(key, other, ctx.network, stamp) is runs._MISS


def test_a_network_swapped_during_the_hash_is_not_stored(solved, monkeypatch):
    """The hash read the swapped-in network: storing it under the old network would serve it once that returns."""
    n, ctx = solved
    other = n.copy()
    other.meta = dict(n.meta)
    other.generators.at["g", "marginal_cost"] = 99
    real = workflow_tools.input_digest_set

    def swapping(*a, **k):
        ctx.network = other
        return real(*a, **k)

    monkeypatch.setattr(workflow_tools, "input_digest_set", swapping)
    stamp = runs._stamp(ctx)
    try:
        runs._cached_fingerprint(ctx, stamp, exact=False)
    finally:
        ctx.network = n
    assert runs._lookup((id(ctx), False), ctx, n, stamp) is runs._MISS


def test_a_stamp_that_moves_during_a_cached_read_is_read_again(solved, monkeypatch):
    """The cached read brackets the stamp too: a config write during the hash reads again."""
    import dataclasses

    _, ctx = solved
    real = workflow_tools.input_digest_set
    moved = []

    def moving(*a, **k):
        if not moved:
            moved.append(1)
            config = ctx.solver_state["solver_config"]
            ctx.solver_state["solver_config"] = dataclasses.replace(
                config, finance={"x": 1}
            )
        return real(*a, **k)

    monkeypatch.setattr(workflow_tools, "input_digest_set", moving)
    runs.read(cached=True)
    assert len(moved) == 1
    # The first attempt's hash is not stored (the stamp moved during it); only a second attempt stores one.
    assert (
        runs._lookup((id(ctx), False), ctx, ctx.network, runs._stamp(ctx))
        is not runs._MISS
    )


def test_an_input_generation_of_none_reads_as_zero(solved):
    _, ctx = solved
    ctx.input_generation = None
    assert runs._stamp(ctx)[1] == 0
    assert (
        runs.results_verdicts(runs.read(cached=True))["optimisation"].state == "fresh"
    )


def test_the_study_record_is_judged_against_its_own_context(monkeypatch):
    """GK A (55), DC 72 1c: the runs read names the context it reads, so a
    folderless record never borrows the active project's folder."""
    import types

    from services import study_state

    seen = {}

    def edited_since(record, *, revision=None, ctx=None):
        seen.update(record=record, revision=revision, ctx=ctx)
        return False

    monkeypatch.setattr(study_state, "edited_since", edited_since)
    record = {"status": "done"}
    ctx = types.SimpleNamespace(
        network=types.SimpleNamespace(meta={}),
        solver_state={"eh_study": record},
        network_revision=4,
    )
    assert runs._records(ctx)["study_edited"] is False
    assert seen == {"record": record, "revision": 4, "ctx": ctx}
