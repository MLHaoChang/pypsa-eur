"""
Runs and results freshness on the graph (provenance-graph 04a, spec "Runs and results").

One wrapper reads the input fingerprint (`input_fingerprint`); the readers the spec's survey names that kept their
own copy are aliases of it.
`read` takes what the run verdicts compare in one go (`RunsRead`), and `results_verdicts` answers, per run kind,
whether the results still describe the current inputs:

- `results:optimisation` -computed_in-> `run:optimisation`: the fingerprints the solve recorded (non-exact, exact)
  against the current ones; it also `derived_from` the dispatch shape (a dispatch whose columns no longer match the
  network is stale). No solve recorded its inputs: uncompared, never fresh (#1170).
- `results:loadflow` -computed_in-> `run:loadflow`: the edit counter the load flow recorded against the current one;
  and `derived_from` `results:optimisation`, so a stale dispatch makes the load flow stale through the graph.
- `results:study` -computed_in-> `run:study`: whether an edit seam was crossed since the study started
  (`study_state.edited_since`); a record with no captured revision is uncompared.

- `results:reserves` -computed_in-> `run:reserves` (04b, `reserves_verdict`): the reserve products and floors digest
  the solve recorded against the current one, and `derived_from` the hours and period weights it multiplied by.
  Reserves is not a run kind of the flow (`KINDS`, `freshness_by_kind`): no Run request carries it, so its absence
  from the header's count says nothing about it. The reserves card shows its own "Out of date" state.

An unreadable current fingerprint is stale (fail closed, ADR-0001). Reads only: nothing is written.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import threading
import weakref
from dataclasses import dataclass
from typing import Any, Literal
from collections.abc import Callable

from services.provenance_graph import pins
from services.provenance_graph.types import Edge, Node, Unrecorded, Verdict
from services.solver import partial_dispatch

KINDS = ("optimisation", "study", "loadflow")

#: Why a solve with the island limits on cannot be compared, in words.
ISLAND_UNRECORDED = "the last run did not record its island settings, so the app can't tell whether they changed"

_SOLVED, _SOLVED_EXACT = partial_dispatch.FINGERPRINTS


def results_id(kind: str) -> str:
    return f"results:{kind}"


def run_id(kind: str) -> str:
    return f"run:{kind}"


# ── the one fingerprint wrapper ──────────────────────────────────────────────


def input_fingerprint(
    ctx, *, exact: bool = False, recorded: str | None = None
) -> str | None:
    """The context's input fingerprint (solver outputs excluded), or None when it cannot be read: no context, a
    network the hash cannot read, or an empty digest. None is never a fingerprint, so it never matches one.

    A caller comparing it with a `recorded` fingerprint passes that value: it comes back when the current
    inputs hash to it under any vouching recipe (`workflow_tools.matching_input_fingerprint`, FP-OLD-1)."""
    return _pick(_digest_set(ctx, exact=exact), recorded)


def vouching_versions() -> tuple[int, ...]:
    """The versions of the recipes that may vouch for a recorded fingerprint, newest first: for a record
    that names its recipe version (the EH report's input stamp, template-e2e 52). The recipes stay in
    `workflow_tools`; this is their one read outside it (FP-OLD-1)."""
    from services import workflow_tools

    return tuple(r.version for r in workflow_tools.vouching_recipes())


def input_digest_set(ctx, *, exact: bool = False) -> tuple[str | None, frozenset]:
    """`(newest, every vouching recipe's digest)` of the context's inputs from one walk, `(None, {})` when they
    cannot be read: for a caller matching several recorded values (FP-OLD-1)."""
    return _digest_set(ctx, exact=exact)


def _digest_set(ctx, *, exact: bool) -> tuple[str | None, frozenset]:
    """`(newest, every vouching recipe's digest)` of the context's inputs, from one walk; `(None, {})` when they
    cannot be read. With a single recipe it reads `_network_input_fingerprint` as it always has."""
    from services import workflow_tools

    try:  # no context raises too: None
        if len(workflow_tools.vouching_recipes()) == 1:
            fp = workflow_tools._network_input_fingerprint(ctx, exact=exact) or None
            return fp, frozenset((fp,)) if fp else frozenset()
        fp, digests = workflow_tools.input_digest_set(ctx, exact=exact)
        return fp or None, digests
    except Exception:  # noqa: BLE001 — unreadable inputs are no evidence
        return None, frozenset()


def _pick(found: tuple[str | None, frozenset], recorded: str | None) -> str | None:
    """`recorded` when it is one of the current digests, else the newest (None when unreadable)."""
    fp, digests = found
    return (
        recorded
        if fp is not None and recorded is not None and recorded in digests
        else fp
    )


def active_input_fingerprint(
    *, exact: bool = False, recorded: str | None = None
) -> str | None:
    """`input_fingerprint` of the active project's context."""
    from services.pypsa_service import PyPSAService

    try:
        ctx = PyPSAService.get_active_context()
    except Exception:  # noqa: BLE001
        return None
    return input_fingerprint(ctx, exact=exact, recorded=recorded)


# A full-year hourly network takes about a second to hash (several for the exact form), and the header polls the
# project flow: the flow reads through this cache. An entry is served only for the exact state it was computed
# from (`_stamp`): the context and network objects, the edit counter (`network_revision`, bumped by every edit
# seam), the input generation (`dirty_state.bump_inputs`: the chat seam after its handler, and every writer of a
# hashed input that crosses no edit seam), and a digest of the hashed inputs kept outside the network (the
# goal-free config, the DC spec, island and campus sidecars). One hash per state at a time (single flight): a concurrent
# poll waits for it instead of hashing again. The chat and the edit card read live.
_cache: dict[tuple, tuple[Any, Any, tuple, Any]] = {}
_flights: dict[tuple, threading.Lock] = {}
_cache_lock = threading.Lock()
_MISS = object()


def _stamp(ctx) -> tuple:
    """The state a cached fingerprint stands for, besides the context and network objects (see above)."""
    import hashlib
    import json
    import pathlib

    from services import load_reactive, template_marker
    from services.reliability_goal import goal_free_config

    h = hashlib.sha256()
    try:
        config = (getattr(ctx, "solver_state", None) or {}).get("solver_config")
        h.update(
            json.dumps(goal_free_config(config), sort_keys=True, default=str).encode()
        )
    except Exception:  # noqa: BLE001 — an unreadable config is its own state
        h.update(b"config unreadable")
    d = getattr(ctx, "storage_dir", None)
    # The template marker is the one the project reads (a sensitivity case
    # reads its base's), through the helper the marker guard requires.
    marker = template_marker.source_path(d) if d else None
    for name, path in (
        ("template marker", marker),
        ("island_config.json", pathlib.Path(d, "island_config.json") if d else None),
        # What else the island rows read (`solver.island.fingerprint_part`). LOAD-PF-2: the converter sizing
        # reads the campus file's power factors too.
        ("island cuts", pathlib.Path(d, "island_cuts.json") if d else None),
        ("campus file", pathlib.Path(d, *load_reactive.CAMPUS_PATH) if d else None),
    ):
        h.update(name.encode())
        try:
            if not d:
                h.update(b"no project dir")
            elif path is None:
                h.update(b"absent")
            else:
                h.update(path.read_bytes())
        except OSError:
            h.update(b"absent")
    return (
        _revision(ctx),
        int(getattr(ctx, "input_generation", 0) or 0),
        h.hexdigest(),
    )


def _lookup(key, ctx, network, stamp):
    with _cache_lock:
        hit = _cache.get(key)
    if hit is None:
        return _MISS
    ctx_ref, net_ref, at, fp = hit
    return fp if ctx_ref() is ctx and net_ref() is network and at == stamp else _MISS


def _read_set(ctx, *, exact: bool) -> tuple[str | None, frozenset]:
    """`_digest_set` for the cached and settled reads. With a single recipe it hashes through
    `input_fingerprint`, the one read those reads have always made (and their tests hook); with several,
    through `input_digest_set`, the seam their multi-recipe variants hook (GK B R6)."""
    from services import workflow_tools

    if len(workflow_tools.vouching_recipes()) == 1:
        fp = input_fingerprint(ctx, exact=exact)
        return fp, frozenset((fp,)) if fp else frozenset()
    return input_digest_set(ctx, exact=exact)


def _cached_fingerprint(
    ctx, stamp: tuple, *, exact: bool, recorded: str | None = None
) -> str | None:
    # The entry holds every vouching recipe's digest, so a project stamped under an older recipe is polled
    # like any other (FP-OLD-1).
    return _pick(
        _cached(ctx, stamp, (id(ctx), exact), lambda: _read_set(ctx, exact=exact)),
        recorded,
    )


def _cached(ctx, stamp: tuple, key: tuple, compute: Callable[[], Any]) -> Any:
    network = ctx.network
    fp = _lookup(key, ctx, network, stamp)
    if fp is not _MISS:
        return fp
    with _cache_lock:
        flight = _flights.setdefault(key, threading.Lock())
    with flight:  # single flight: a concurrent poll of the same state waits for this hash, never the mutation lock
        fp = _lookup(key, ctx, network, stamp)
        if fp is not _MISS:
            return fp
        fp = compute()
        # Stored only when nothing moved during the hash: the entry stands for the state it was read from.
        if ctx.network is not network or _stamp(ctx) != stamp:
            return fp
        _store(key, ctx, network, stamp, fp)
        return fp


def _store(key, ctx, network, stamp, fp) -> None:
    try:
        entry = (weakref.ref(ctx), weakref.ref(network), stamp, fp)
    except TypeError:  # an object that takes no weak reference is never cached
        return
    with _cache_lock:
        if len(_cache) > 16:
            _cache.clear()
        _cache[key] = entry


def cached_input_fingerprint(
    ctx, *, exact: bool = False, recorded: str | None = None
) -> str | None:
    """`input_fingerprint` through this module's cache: one hash per network state, the read
    the flow's pollers share. The caller holds no lock this needs."""
    return _cached_fingerprint(ctx, _stamp(ctx), exact=exact, recorded=recorded)


def settled_input_fingerprint(
    ctx, quiet: Callable[[], Any], *, exact: bool = False, recorded: str | None = None
) -> tuple[bool, str | None]:
    """The input fingerprint of `ctx` read without taking any lock, never one of a write still in flight.

    `quiet()` returns a token while no write is in flight on `ctx` (one that changes when a write begins), None
    while one is. A fingerprint already cached for the current state (one read while nothing was written) is
    returned as it is. Otherwise the network is hashed only between two equal tokens with nothing moved, and only
    then cached: a write in flight, or one that began meanwhile, reads `(False, None)` after one more try."""
    settled, found = settled_digest_set(ctx, quiet, exact=exact)
    # A `recorded` fingerprint is matched against every vouching recipe's digest from the same read (FP-OLD-1).
    return (True, _pick(found, recorded)) if settled else (False, None)


def settled_digest_set(
    ctx, quiet: Callable[[], Any], *, exact: bool = False
) -> tuple[bool, tuple[str | None, frozenset]]:
    """`settled_input_fingerprint`'s read before any recorded value is matched: `(True, (newest, every vouching
    recipe's digest))`, or `(False, (None, {}))` while a write is in flight. A caller matching several recorded
    values keeps the set rather than reading again for each (FP-OLD-1)."""
    settled, found = _settled(
        ctx, quiet, (id(ctx), exact), lambda: _read_set(ctx, exact=exact)
    )
    return (True, found) if settled else (False, (None, frozenset()))


def _settled(
    ctx, quiet: Callable[[], Any], key: tuple, compute: Callable[[], Any]
) -> tuple[bool, Any]:
    """`settled_input_fingerprint`'s read of `compute()` under the cache `key`."""
    for _attempt in range(2):
        network, stamp = ctx.network, _stamp(ctx)
        fp = _lookup(key, ctx, network, stamp)
        if fp is not _MISS:
            return True, fp
        token = quiet()
        if token is None:
            return False, None
        fp = compute()
        if ctx.network is network and _stamp(ctx) == stamp and quiet() == token:
            _store(key, ctx, network, stamp, fp)
            return True, fp
    return False, None


def _clear_cache_for_tests() -> None:
    with _cache_lock:
        _cache.clear()
        _flights.clear()


# ── one read ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RunsRead:
    """What the run verdicts compare, read once. `solved` is the solve's recorded `(fingerprint, exact)`, None when
    no solve recorded one; `current` is the current pair, `(fp, None)` when the non-exact one already differs (the
    exact hash is not needed), None when it cannot be read or the network moved during the read."""

    dispatch: str  # none | fresh | stale (`dispatch_status`)
    solved: tuple[str, str | None] | None
    current: tuple[str, str | None] | None
    loadflow_ran: bool
    loadflow_revision: (
        Any  # the edit counter the load flow recorded (`ac_pf_network_revision`)
    )
    study_done: bool
    study_edited: bool | None  # `study_state.edited_since`; None: no captured revision
    study_corrected: bool  # `study_state.corrected_since`
    revision: int
    # The solve ran with the island limits on and recorded no island settings; its other inputs are unchanged.
    island_unrecorded: bool = False
    # The solve rules the stored plan was not made under (`solve_rules.outdated`).
    outdated_rules: tuple[str, ...] = ()
    # The loads' reactive demand the load flow took no longer holds (`load_reactive.outdated`).
    loadflow_load_pf_outdated: bool = False


def _records(ctx) -> dict:
    """The run records, read under the caller's locks: the solve's recorded fingerprints, the dispatch shape, the
    load flow's and the study's records, and the edit counter."""
    from services import load_reactive, study_state
    from services.dispatch_status import dispatch_status

    n = ctx.network
    meta = getattr(n, "meta", None) or {}
    solved = meta.get(_SOLVED) or None
    exact = meta.get(_SOLVED_EXACT)
    try:
        # A running solve's transient rows are the active context's own: another context (a saved one) has none.
        dispatch = dispatch_status(n, transient=None if _is_active(ctx) else {})
    except Exception:  # noqa: BLE001 — as the flow read it: no results to compare
        dispatch = "none"
    if dispatch == "fresh" and partial_dispatch.is_partial(n):
        dispatch = "stale"  # part of it is from a solve that did not finish
    # Lock order: mutation, then solver_state. A context with no solver_state lock has nothing to wait for.
    with getattr(ctx, "solver_state_lock", None) or contextlib.nullcontext():
        state = dict(getattr(ctx, "solver_state", None) or {})
    record = state.get("eh_study")
    revision = _revision(ctx)
    done = isinstance(record, dict) and record.get("status") == "done"
    return {
        "dispatch": dispatch,
        "solved": (solved, exact) if isinstance(solved, str) else None,
        "loadflow_ran": state.get("ac_pf_results") is not None,
        "loadflow_revision": state.get("ac_pf_network_revision"),
        "loadflow_load_pf_outdated": load_reactive.outdated(ctx, state) is not None,
        "study_done": done,
        "study_edited": study_state.edited_since(record, revision=revision, ctx=ctx)
        if done
        else None,
        "study_corrected": done and study_state.corrected_since(record, ctx=ctx),
        "revision": revision,
        "outdated_rules": _outdated_rules(ctx) if isinstance(solved, str) else (),
    }


def _outdated_rules(ctx) -> tuple[str, ...]:
    from services.solver import solve_rules

    return solve_rules.outdated_in(ctx)


def solve_rules_changed(ctx=None) -> bool:
    """Whether the last run is from before a corrected solve rule that reaches this project."""
    from services.pypsa_service import PyPSAService
    from services.solver import solve_rules

    ctx = ctx or PyPSAService.get_active_context()
    if not solve_rules.recorded(ctx.network) and not ctx.network.meta.get(_SOLVED):
        return False  # no solve recorded: nothing the case could have read
    return bool(solve_rules.outdated_in(ctx))


def _is_active(ctx) -> bool:
    from services.pypsa_service import PyPSAService

    try:
        return PyPSAService.get_active_context() is ctx
    except Exception:  # noqa: BLE001
        return False


def _try_locked_records(ctx) -> dict:
    """The run records, under the network's mutation lock when it is free. A freshness read never waits for it
    (as `preflight_validate`): a solve holds it for the whole solve, and other holders (a save, a hand-over) change
    no input. When it is held the records are read as they stand; the edit-counter bracket in `read` still catches an
    edit that lands."""
    lock = getattr(ctx, "mutation_lock", None)
    if lock is None or not lock.acquire(blocking=False):
        return _records(ctx)
    try:
        return _records(ctx)
    finally:
        lock.release()


def read(ctx=None, *, cached: bool = False) -> RunsRead:
    """One read of the run records and the current inputs (#1384 N1): the records (under the mutation lock when it
    is free, never waiting for it; `solver_state` under its own lock), the fingerprint between two reads of the edit
    counter and network object (and, `cached`, the cache stamp). An edit that lands meanwhile is read again once; a
    second move reads the current fingerprint as unreadable (stale)."""
    from services.pypsa_service import PyPSAService

    if ctx is None:
        try:
            ctx = PyPSAService.get_active_context()
        except Exception:  # noqa: BLE001
            ctx = None
    if ctx is None or getattr(ctx, "network", None) is None:
        return RunsRead("none", None, None, False, None, False, None, False, 0)
    for _attempt in range(2):
        network = ctx.network
        stamp = _stamp(ctx) if cached else None
        records = _try_locked_records(ctx)
        current = _current(ctx, records, stamp=stamp)
        unrecorded = _island_unrecorded(ctx, records["solved"], current, stamp=stamp)
        moved = ctx.network is not network or _revision(ctx) != records["revision"]
        if not moved and (stamp is None or _stamp(ctx) == stamp):
            return RunsRead(current=current, island_unrecorded=unrecorded, **records)
    return RunsRead(current=None, **records)


def _revision(ctx) -> int:
    return int(getattr(ctx, "network_revision", 0) or 0)


def _current(
    ctx, records: dict, *, stamp: tuple | None
) -> tuple[str, str | None] | None:
    solved = records["solved"]
    if solved is None:
        return None  # nothing recorded to compare with: the hash is not read

    def fp(exact):
        # The recorded value goes in, so a solve stamped under an older recipe reads current (FP-OLD-1).
        recorded = solved[1 if exact else 0]
        if stamp is not None:
            return _cached_fingerprint(ctx, stamp, exact=exact, recorded=recorded)
        return input_fingerprint(ctx, exact=exact, recorded=recorded)

    plain = fp(False)
    if plain is None:
        return None
    if plain != solved[0]:
        return (plain, None)  # already differs: the exact hash cannot make it match
    exact = fp(True)
    return None if exact is None else (plain, exact)


def _island_unrecorded(ctx, solved, current, *, stamp: tuple | None) -> bool:
    """`workflow_tools.island_inputs_unrecorded` for a solve whose stamp the current inputs do not match."""
    from services import workflow_tools

    if solved is None or current is None or current[0] == solved[0]:
        return False

    def ask() -> bool:
        return workflow_tools.island_inputs_unrecorded(ctx, solved[0])

    try:
        return bool(
            ask()
            if stamp is None
            else _cached(ctx, stamp, (id(ctx), "island", solved[0]), ask)
        )
    except Exception:  # noqa: BLE001 — not established, so the plain verdict stands (stale)
        return False


# ── the run graph ────────────────────────────────────────────────────────────


def _unreadable() -> Any:
    raise ValueError("the current inputs cannot be read")


def add_runs(b, r: RunsRead) -> None:
    """The run nodes and their `computed_in` edges for the read `r` (spec "Node kinds": `run`)."""
    opt, lf = (results_id(k) for k in ("optimisation", "loadflow"))
    b.node(Node("run", run_id("optimisation"), r.solved))
    b.node(Node("derived", opt))
    b.node(Node("input", "input:dispatch_shape", r.dispatch))
    if r.solved is None:
        # No solve recorded its inputs (a loaded network): compared nothing, never fresh.
        b.edge(Edge("computed_in", opt, run_id("optimisation")))
    elif r.island_unrecorded:
        b.edge(
            Edge(
                "computed_in",
                opt,
                run_id("optimisation"),
                Unrecorded(ISLAND_UNRECORDED),
            )
        )
    else:
        current = r.current
        b.edge(
            Edge(
                "computed_in",
                opt,
                run_id("optimisation"),
                pins.Pin(
                    "input fingerprint",
                    r.solved,
                    (lambda: current) if current is not None else _unreadable,
                ),
            )
        )
    dispatch = r.dispatch
    b.edge(
        Edge(
            "derived_from",
            opt,
            "input:dispatch_shape",
            pins.Pin(
                "dispatch matches the network",
                "matches",
                lambda: "differs" if dispatch == "stale" else "matches",
            ),
        )
    )

    rules = r.outdated_rules
    b.node(Node("input", "input:solve_rules", rules))
    b.edge(
        Edge(
            "derived_from",
            opt,
            "input:solve_rules",
            pins.Pin("the app's solve rules", (), lambda: rules),
        )
    )

    b.node(Node("run", run_id("loadflow"), r.loadflow_revision))
    b.node(Node("derived", lf))
    captured = r.loadflow_revision
    valid = isinstance(captured, int) and not isinstance(captured, bool)
    revision = r.revision
    b.edge(
        Edge(
            "computed_in",
            lf,
            run_id("loadflow"),
            # A counter that is missing or not an int (an older save) reads stale, the safe direction.
            pins.Pin("network revision", captured if valid else None, lambda: revision),
        )
    )
    changed = r.loadflow_load_pf_outdated
    b.node(Node("input", "input:load_pf"))
    b.edge(
        Edge(
            "derived_from",
            lf,
            "input:load_pf",
            pins.Pin("the power factor of the loads", False, lambda: changed),
        )
    )
    b.edge(Edge("derived_from", lf, opt))  # the dispatch the load flow read

    add_study(b, r.study_done, r.study_edited, corrected=r.study_corrected)


def add_study(
    b, done: bool, edited: bool | None, unrecorded: Any = None, corrected: bool = False
) -> None:
    """`results:study` -computed_in-> `run:study`, pinned on `study_state.edited_since` (`edited`). None compared
    nothing: the edge records `unrecorded` (an `Unrecorded` reason, or None). `corrected`
    (`study_state.corrected_since`) breaks it by its own name, whatever `edited` says."""
    st = results_id("study")
    b.node(Node("run", run_id("study"), done))
    b.node(Node("derived", st))
    b.edge(
        Edge(
            "computed_in",
            st,
            run_id("study"),
            pins.Pin(
                "reliability calculation corrected since the study ran",
                False,
                lambda: True,
            )
            if corrected
            else unrecorded
            if edited is None
            else pins.Pin("edited since the study ran", False, lambda: edited),
        )
    )


def runs_graph(r: RunsRead, memory=None):
    from services.provenance_graph.queries import Builder

    b = Builder(r, memory)
    add_runs(b, r)
    return b.build()


def locked_read(ctx, fn):
    """`fn()` between two reads of `ctx`'s edit counter and network object (as `read`), under its mutation lock when
    the lock is free. It never waits for the lock (GK B F2): a solve holds it for the whole solve. An edit that lands
    meanwhile is read again once; a second move returns `pins.UNREADABLE`."""
    for _attempt in range(2):
        network, revision = getattr(ctx, "network", None), _revision(ctx)
        lock = getattr(ctx, "mutation_lock", None)
        got = lock is not None and lock.acquire(blocking=False)
        try:
            value = fn()
        finally:
            if got:
                lock.release()
        if getattr(ctx, "network", None) is network and _revision(ctx) == revision:
            return value
    return pins.UNREADABLE


def reserves_verdict(inputs: pins.Pin | None, weights: pins.Pin) -> Verdict:
    """The reserve commitments' verdict (04b): `results:reserves` -computed_in-> `run:reserves`, pinned on the
    products and floors digest the solve recorded (`inputs`; None when the caller does not compare it), and
    `derived_from` the hours and period weights (`weights`). A recorded None never matches; a read that raises is
    stale."""
    from services.provenance_graph.queries import Builder, staleness

    res = results_id("reserves")
    b = Builder(None)
    b.node(Node("derived", res))
    b.node(Node("run", run_id("reserves"), inputs.recorded if inputs else None))
    b.node(Node("input", "input:reserve_weights", weights.recorded))
    if inputs is not None:
        b.edge(Edge("computed_in", res, run_id("reserves"), inputs))
    b.edge(Edge("derived_from", res, "input:reserve_weights", weights))
    return staleness(b.build(), res)


def kept_run_stale(ctx=None) -> bool:
    """True when a value edit kept the last run's dispatch (`dispatch_status.note_edit_kept`) and the
    optimisation's own verdict now says its inputs changed (provenance-graph 13). One predicate for every
    gate that must not act on such a run. An edit of something the dispatch does not depend on (a commercial
    term) leaves no marker, so it never counts. Once the marker stands, a verdict that cannot be read fails
    closed (stale, ADR-0001); a verdict that reads fresh means the edits were undone, so the marker is
    dropped and a later commercial edit is not mistaken for one. A dispatch a solve wrote only in part counts
    without an edit, and is told from the mark alone: that solve may still hold the locks a verdict needs."""
    from services.dispatch_status import EDIT_KEPT_KEY, dispatch_status, edit_kept
    from services.pypsa_service import PyPSAService

    try:
        n = ctx.network if ctx is not None else PyPSAService.get_network()
        if partial_dispatch.is_partial(n):
            return dispatch_status(n) != "none"
        if not edit_kept(n):
            return False
    except Exception:  # noqa: BLE001 — no network to read a marker from: nothing was kept
        return False
    try:
        read = read_runs(ctx)
        state = results_verdicts(read)["optimisation"].state
        if read.dispatch == "none":
            return False
        if state == "fresh" or (
            read.island_unrecorded and state != "stale"
        ):  # nothing the solve recorded has changed, and its rules are the app's
            n.meta.pop(EDIT_KEPT_KEY, None)
            return False
        return state != "fresh"
    except Exception:  # noqa: BLE001
        return True


# ── a saved project's run ────────────────────────────────────────────────────

# Why a saved dispatch is out of date, as the user reads it (`saved_solve` builds the refusal around it).
CHANGED = "the project's inputs changed after the solve"
# No input changed, only a solve rule (`solve_rules`), so the text must not blame an edit.
RULES_CHANGED = "the app now solves this project more accurately"
PARTIAL = "the last solve did not finish after it began to write its dispatch"
SHAPE = "assets were added or removed after the solve"
FAILED = "the last solve did not finish, so the results are an earlier solve's"
UNREADABLE = "the project's inputs could not be checked against the solve"
UNRECORDED = (
    "the project file does not record which inputs its results were solved from"
)

# Conditions that end a solve with a result: a success, or a limit reached with an incumbent.
_WITH_RESULT = (
    "optimal",
    "ok",
    "lopf+ac_pf",
    "ac_pf",
    "time_limit",
    "iteration_limit",
    "terminated_by_limit",
    "suboptimal",
    "imprecise",
)


@dataclass(frozen=True)
class SavedRun:
    """Whether a saved project's dispatch matches its saved inputs. `state`: none (no dispatch), current,
    out_of_date, or unknown (nothing recorded to compare with). `network_sha256` is the `network.nc` judged,
    `solved` the input fingerprints its solve recorded."""

    state: Literal["none", "current", "out_of_date", "unknown"]
    reason: str | None
    network_sha256: str
    solved: tuple[str, str] | None = None


def file_sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def saved_run_state(project_dir, name: str) -> SavedRun:
    """The optimisation's verdict on the project saved in `project_dir`, for a study that reads its dispatch
    (coherence 01). It loads and hashes the whole project: call it when a study starts, never on a polled read.
    A save landing meanwhile raises `ic_sensitivity.StepStale`."""
    from services import ic_sensitivity as ics
    from services.dispatch_status import edit_kept
    from services.project_meta import read_key_checked
    from services.user_timeseries import _reapply_user_ts_to_network

    before = ics._saved_stamp(project_dir)
    sha = file_sha256(f"{project_dir}/network.nc")
    # Every other reader takes a damaged metadata.json as empty; here nothing would vouch for the dispatch.
    if read_key_checked(project_dir, "solver_state")[1]:
        return SavedRun("out_of_date", UNREADABLE, sha)
    ctx = ics._load_saved(str(project_dir), name)
    if ics._saved_stamp(project_dir) != before:
        raise ics.StepStale(
            "the saved project was being saved while it was read: run again"
        )
    n = ctx.network
    r = read(ctx)

    def out(reason):
        return SavedRun("out_of_date", reason, sha)

    if r.dispatch == "none":
        return SavedRun("none", None, sha)
    if partial_dispatch.is_partial(n):
        return out(PARTIAL)
    if r.dispatch == "stale":
        return out(SHAPE)
    if r.solved is None:
        if edit_kept(n):
            return out(CHANGED)
        condition = str(ctx.solver_state.get("condition") or "").lower()
        if condition and not condition.startswith(_WITH_RESULT):
            return out(FAILED)
        return SavedRun("unknown", UNRECORDED, sha)
    if results_verdicts(r)["optimisation"].state != "fresh":
        # A save leaves out a series equal to its default everywhere (a unit uploaded at 100 % availability);
        # opening the project puts it back from `user_ts.json`, so the project is judged as it opens.
        _reapply_user_ts_to_network(n, store=ctx.user_ts)
        r = read(ctx)
    if r.current is None:
        return out(UNREADABLE)
    if results_verdicts(r)["optimisation"].state != "fresh":
        return out(RULES_CHANGED if _rules_alone(r) else CHANGED)
    return SavedRun("current", None, sha, r.solved)


def kept_run_withheld(n) -> bool:
    """`kept_run_stale` for the network ``n``: only the active network has a run verdict here, so another
    run's network (a scenario) is withheld on its marks alone."""
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    if n is PyPSAService.get_network():
        return kept_run_stale()
    return edit_kept(n) or partial_dispatch.is_partial(n)


def read_runs(ctx=None) -> RunsRead:
    return read(cached=True) if ctx is None else read(ctx, cached=True)


def only_rules_changed(ctx=None) -> bool:
    """Whether the optimisation is out of date for one reason alone: the app's solve rules changed, not an input."""
    return _rules_alone(read_runs(ctx))


def _rules_alone(r: RunsRead) -> bool:
    if not r.outdated_rules:
        return False
    rest = dataclasses.replace(r, outdated_rules=())
    state = results_verdicts(rest)["optimisation"].state
    # A solve that did not record its island settings: no input is known to have changed (`island_unrecorded`).
    return state == "fresh" or (r.island_unrecorded and state != "stale")


def results_verdicts(r: RunsRead) -> dict[str, Verdict]:
    """Each run kind's verdict on the read `r` (`queries.staleness` through the run graph)."""
    from services.provenance_graph.queries import staleness

    g = runs_graph(r)
    return {k: staleness(g, results_id(k)) for k in KINDS}
