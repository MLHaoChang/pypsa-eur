"""
The data-centre study chain (DC chain 01, `.scratch/dc-template-study-chain/spec.md`).

One store, one reader. A stage writes its record with ``record_stage`` when it
succeeds and its running or failed state with ``mark_attempt``. The Expert
route (``routers/study_chain.py``) and the Guided project flow
(``services/flow_service.py`` readiness rows) both read ``chain_state`` with
the same ``network_probe``, so the two modes see the same records, statuses
and freshness.

The store is ``metadata.json["study_chain"]``::

    {"schema_version": 1, "records": {stage: record}, "attempts": {stage: attempt},
     "basis": study basis, "design": {"schema_version", "records", "attempts", ...}}

The study basis (DC chain 40, ``basis.py``) lives in the same key, so it
travels with the records. Only ``store_basis`` and ``override_criterion``
write it, both through ``basis.validate``. An absent basis reads as the
template's default; a stored one that does not validate is a problem, never
the default.

The three steps of the integrated design (``record.DESIGN``) have records and
attempts of their own under ``design``, which ``services.integrated_design.store``
reads. The eight stages do not see them: a store with nothing beside ``design``
reads as nothing stored.
"""

from __future__ import annotations

import functools
import logging
import time
from dataclasses import dataclass, field
from typing import Any
from collections.abc import Callable, Iterable, Mapping

from services import project_meta
from services.study_chain import basis as B
from services.study_chain import record as R

logger = logging.getLogger(__name__)

META_KEY = "study_chain"
BASIS_KEY = "basis"
DESIGN_KEY = "design"
SOLVER_FILE = "solver_config.json"

#: Why the network could not be compared (``NetworkProbe.note``).
NOT_OPEN = "project not open"
BUSY = "network busy"
NO_FINGERPRINT = "network fingerprint not computable"


class StudyChainStoreError(RuntimeError):
    """The stored chain cannot be read, so a write would lose it."""


@dataclass(frozen=True)
class NetworkProbe:
    """The network's current input fingerprint, or None with the reason. `digests`: the current inputs' digest
    under every vouching recipe, from the same walk; `matching(pinned)` is the fingerprint a stage's pinned one
    is compared with, `pinned` itself when it is one of them (FP-OLD-1), so no check walks again."""

    fingerprint: str | None = None
    note: str | None = NOT_OPEN
    digests: frozenset = field(default=frozenset(), compare=False)
    #: The network has investment periods (``record.evaluate``'s ``staged``).
    staged: bool = field(default=False, compare=False)
    #: It has one period and a connection schedule (``scheduled`` there).
    scheduled: bool = field(default=False, compare=False)
    #: A connection or feeder is limited below its rating (``limited`` there).
    limited: bool = field(default=False, compare=False)
    #: Its start-up costs carry a weight (`process_uc.counts_starts`).
    start_costs: bool = field(default=False, compare=False)
    #: The network itself, for a stage that pins more of it than its inputs (``study_record.moved``).
    network: Any = field(default=None, compare=False, repr=False)
    #: The network while no write is in flight on it, for a cheap fact of the site (``applies``); else None.
    still: Any = field(default=None, compare=False, repr=False)
    #: The clock of its snapshots, and whether an optimisation matches it now (only called for a battery it sized).
    timezone: str | None = field(default=None, compare=False)
    optimised: Callable[[], bool] = field(default=bool, compare=False)
    #: The solve rules that reach it today (``solve_rules.touching``).
    solve_rules: dict = field(default_factory=dict, compare=False)
    #: The same with the reserve margin that a firm floor adds (``solve_rules.touching_with_a_margin``), worked out
    #: only when it is asked for: it takes seconds on a large network, and few records need it.
    floor_rules: Callable[[], Mapping] = field(default=dict, compare=False)

    def matching(self, pinned: str) -> str | None:
        return (
            pinned
            if self.fingerprint is not None and pinned in self.digests
            else self.fingerprint
        )


def _quiet(ctx) -> int | None:
    """The context's write epoch while no write is in flight on it, else None.

    A write is in flight while the write epoch is odd (a gated chat write) or
    while anyone holds the mutation lock (a REST edit, a save, a gated write;
    this thread included). The lock is only tried, never waited on, and let go
    at once. The epoch changes when a gated write begins, so a token that
    differs before and after a hash means a gated write ran in between. A
    REST edit moves no epoch: its revision bump lands after the response, so
    only the stamp check catches it, once that bump has landed. Residual: a
    REST edit that takes and lets go of the lock wholly inside one hash, read
    before its bump lands, can be cached for that stamp until the bump. Only
    the poll's display can show it; a stage's pin hashes afresh under the
    lock (``current_network_fingerprint``). Closing it needs the edit
    middleware to bump before the route runs (follow-up issue 01b)."""
    epoch = getattr(ctx.write_epoch, "value", 0)
    if epoch % 2:
        return None
    lock = ctx.mutation_lock
    owned = getattr(lock, "_is_owned", None)
    if owned is not None and owned():
        return None
    if not lock.acquire(blocking=False):
        return None
    lock.release()
    return epoch if ctx.write_epoch.value == epoch else None


#: How long one page read waits for the network to hold still, in all (s). A
#: short read that holds the lock, such as ``GET .../dc-load``, lets go well
#: within this.
QUIET_WAIT_S = 1.0
_QUIET_POLL_S = 0.02


class NetworkBusy(Exception):
    """The network never held still for a page read."""


def replacements(ctx) -> int:
    """The count ``superseded`` compares against; take it with ``ctx``."""
    return getattr(getattr(ctx, "write_epoch", None), "replacements", 0)


def superseded(ctx, since: int) -> bool:
    """Whether another context has been published in ``ctx``'s place
    (``set_network``, undo). The new one shares the lock and the write epoch,
    so ``_quiet`` on the old one cannot tell. The count sees a replacement
    after ``since``; the registry slot sees one that had already happened when
    ``since`` was taken (undo re-keys the slot after it publishes)."""
    from services.pypsa_service import PyPSAService

    if replacements(ctx) != since:
        return True
    key = getattr(ctx, "registry_key", None)
    current = PyPSAService.get_context(key) if key else None
    return current is not None and current is not ctx


def _may_wait(ctx, deadline: float) -> bool:
    """Whether a page read may sleep for the lock: before ``deadline``, never
    while this thread holds the lock, never behind a solve on the project's own
    solver thread (a reliability loop's solve is not seen, so it is waited out)."""
    from services.commercial.binding import _solve_running

    owned = getattr(getattr(ctx, "mutation_lock", None), "_is_owned", None)
    if time.monotonic() >= deadline or (owned is not None and owned()):
        return False
    return getattr(ctx, "solver_state_lock", None) is None or not _solve_running(ctx)


def quiet_read(ctx, read, *, wait: bool = True):
    """``read()`` while the context's network holds still (``_quiet`` before
    and after, the same token) and ``ctx`` is still the published context, else
    ``NetworkBusy``. ``read`` takes every input it pairs with the network, so
    that none is older than the wait.

    A read holds the mutation lock too, and a page sends its reads together, so
    one refused try is no write: it is tried again until ``QUIET_WAIT_S`` has
    passed, and at least twice. An answer is never kept across a wait: a REST
    edit moves no epoch. What ``read`` raises on a network that held still is
    its own, raised at once. For a page read only, from a plain ``def`` route:
    the flow poll and the pins keep ``_quiet``, which never waits. ``wait=False``
    is for a read that a page polls: two tries, no waiting."""
    deadline = time.monotonic() + (QUIET_WAIT_S if wait else 0)
    since = replacements(ctx)
    tries = 0
    while True:
        epoch = _quiet(ctx)
        if superseded(ctx, since):
            raise NetworkBusy
        if epoch is not None:
            try:
                out = read()
            except Exception:
                if _quiet(ctx) == epoch and not superseded(ctx, since):
                    raise
            else:
                if _quiet(ctx) == epoch and not superseded(ctx, since):
                    return out
        tries += 1
        if _may_wait(ctx, deadline):
            time.sleep(_QUIET_POLL_S)
        elif tries >= 2:
            raise NetworkBusy


def network_probe(name: str, registry_key: str) -> NetworkProbe:
    """The current network fingerprint of project ``name``, compared only on
    its own resident context (``ctx.loaded_project == name``). It never waits
    (the Guided flow polls it) and never reads a write in flight: while one
    is (``_quiet``), it reads the fingerprint already cached for the last
    committed state, else ``network busy``. Otherwise it hashes without a
    lock and keeps the hash only if no write began meanwhile
    (``runs.settled_input_fingerprint``). The fingerprint is the plain form of
    the provenance graph's input fingerprint, the one a stage pins."""
    return context_probe(_resident(name, registry_key))


def stored_probe(project_dir, name: str, registry_key: str) -> NetworkProbe:
    """``network_probe`` when something stored is of a stage that reads the network. Else nothing is compared with it:
    no fingerprint and no note, only what is cheap to say of the network (the Guided flow polls this on every solved
    project, and the compare takes seconds on a large one)."""
    stored, _problem = project_meta.read_key_checked(project_dir, META_KEY)
    records, attempts, _problem = _parse(_without_design(stored))
    # An attempt is what its stage reads as, whatever its record holds.
    if any(
        R.pins_network(records[s])
        for s in R.READS_NETWORK & (records.keys() - attempts.keys())
    ):
        return network_probe(name, registry_key)
    ctx = _resident(name, registry_key)
    if ctx is None:
        return NetworkProbe()
    from services.solver.process_uc import counts_starts

    return NetworkProbe(
        None,
        None,
        **_shape(ctx.network),
        start_costs=counts_starts(ctx.network),
        **_now(ctx),
    )


def _now(ctx) -> dict:
    """What a probe holds beside the network's fingerprint."""
    return {"still": _still(ctx), **live_facts(ctx)}


def live_facts(ctx) -> dict:
    """What the load stage compares beside the network, for any probe built from an open context."""
    from services.profile_gen.apply import commercial_timezone
    from services.workflow_tools import solve_freshness

    return {
        "timezone": commercial_timezone(ctx),
        "optimised": lambda: solve_freshness(ctx)["results_current"],
    }


def _still(ctx) -> Any:
    """The network while nothing is being written to it; a fingerprint can also be the last committed state's."""
    return ctx.network if _quiet(ctx) is not None else None


def _shape(n) -> dict:
    from services.adequacy.energization import has_flat_schedule
    from services.adequacy.rbd import has_limited_branch
    from services.period_utils import is_multi_period

    return {
        "staged": is_multi_period(n),
        "scheduled": has_flat_schedule(n),
        "limited": has_limited_branch(n),
    }


def context_probe(ctx) -> NetworkProbe:
    """``network_probe`` on a context already in hand (a study worker's
    pinned project); ``None`` reads as not open."""
    from services.provenance_graph import runs
    from services.solver.process_uc import counts_starts
    from services.solver import solve_rules

    if ctx is None:
        return NetworkProbe(None, NOT_OPEN)
    settled, (fp, digests) = runs.settled_digest_set(ctx, lambda: _quiet(ctx))
    has = _shape(ctx.network)
    if not settled:
        return NetworkProbe(None, BUSY, **has)
    if not fp:
        return NetworkProbe(None, NO_FINGERPRINT, **has, **_now(ctx))
    return NetworkProbe(
        fp,
        None,
        digests,
        network=ctx.network,
        **_now(ctx),
        solve_rules={
            **solve_rules.touching_in(ctx),
            **solve_rules.cost_touching_in(ctx),
        },
        floor_rules=functools.cache(
            functools.partial(solve_rules.touching_with_a_margin, ctx)
        ),
        **has,
        start_costs=counts_starts(ctx.network),
    )


def _resident(name: str, registry_key: str):
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(registry_key)
    return ctx if ctx is not None and ctx.loaded_project == name else None


def current_network_fingerprint(name: str, registry_key: str) -> str | None:
    """The fingerprint a stage that reads the network pins in its record
    (``record_stage(network_fingerprint=...)``): the network hashed afresh
    under the context's mutation lock, never the probe's cache (a REST edit
    moves the cache stamp only after its response, so a cached value can be
    an older state). The lock is waited on for at most
    ``LOCK_TIMEOUT_SECONDS``. None (the stage then does not record) when the
    project is not open, the fingerprint cannot be computed, the lock stays
    held, or this thread is inside a gated write that may yet be rolled
    back."""
    from harness.runner import LOCK_TIMEOUT_SECONDS
    from services.provenance_graph import runs

    ctx = _resident(name, registry_key)
    if ctx is None or ctx.write_epoch.held_here():
        return None
    lock = ctx.mutation_lock
    if not lock.acquire(timeout=LOCK_TIMEOUT_SECONDS):
        return None
    try:
        return runs.input_fingerprint(ctx, exact=False)
    finally:
        lock.release()


def _marker(project_dir) -> tuple[dict | None, str | None]:
    """(marker, problem): the template marker, ``{}`` for a project with no
    marker; None with the problem named when the marker cannot be read. Only
    a marker that is not there (FileNotFoundError) is absent: one that is
    there but is not a readable file, or a folder that cannot be looked
    into, cannot be read."""
    from services import template_marker

    unreadable = None, "the template marker cannot be read"
    try:
        # A marker path that is there but is not a file, at the project or
        # at a base it reads through, resolves UNREADABLE (read below).
        if template_marker.resolve(project_dir).state == template_marker.NONE:
            return {}, None
    except OSError:
        return unreadable
    marker = template_marker.read_marker(project_dir)
    if marker is None:
        return unreadable
    return marker, None


def _ledger(project_dir) -> tuple[list | None, str | None]:
    """(ledger, problem): the template ledger, ``[]`` for a project with no
    marker; None with the problem named when the marker cannot be read. A
    scenario-bundle fork's ledger carries its overrides
    (``bundle.ledger_for``), and overrides that cannot be read make the
    ledger unreadable too."""
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, problem
    ledger = marker.get("ledger", [])
    if not isinstance(ledger, list):
        return None, "the template marker's ledger is not a list"
    # A scenario-bundle fork reads its overrides as ledger rows (DC chain 31).
    from services.study_chain import bundle

    return bundle.ledger_for(project_dir, ledger)


def _parse(stored: Any) -> tuple[dict, dict, str | None]:
    """(records, attempts, problem) of a stored value, entries as stored. A
    store that is not the documented shape is a problem, read as empty."""
    if stored is None:
        return {}, {}, None
    if not isinstance(stored, Mapping):
        return {}, {}, "the stored study chain is not an object"
    if (own := stored.get("schema_version")) != R.SCHEMA_VERSION or own is True:
        # The text goes to the page: a number as it is, and nothing else of the file.
        known = type(own) is int and abs(own) < 10**6
        said = f"schema version {own}" if known else "no schema version it knows"
        return {}, {}, f"the stored study chain has {said}"
    records, attempts = stored.get("records", {}), stored.get("attempts", {})
    if not isinstance(records, Mapping) or not isinstance(attempts, Mapping):
        return {}, {}, "the stored study chain's records or attempts are not objects"
    return dict(records), dict(attempts), None


def _part(stored: Any, group: R.StageGroup) -> Any:
    """The part of a stored value that holds ``group``'s records, as stored."""
    if group is R.STUDY or not isinstance(stored, Mapping):
        return stored
    return stored.get(DESIGN_KEY)


def _parse_part(stored: Any, group: R.StageGroup) -> tuple[dict, dict, str | None]:
    """``_parse`` of ``group``'s part. A store that cannot be read as a whole
    is a problem for every group."""
    whole, part = _parse(stored), _part(stored, group)
    if part is None and DESIGN_KEY in (stored or {}):
        return {}, {}, "the stored study chain's design is not an object"
    return whole if whole[2] else _parse(part)


def _without_design(stored: Any) -> Any:
    """What the eight stages see of ``stored``: None for a readable store with
    nothing beside the integrated design."""
    if (
        isinstance(stored, Mapping)
        and DESIGN_KEY in stored
        and set(stored) <= {"schema_version", "records", DESIGN_KEY}
        and _parse(stored) == ({}, {}, None)
    ):
        return None
    return stored


def _solver_config(project_dir) -> tuple[dict | None, str | None]:
    """(settings, problem): the project's solver settings, ``{}`` without a
    file; None with the problem named when the file cannot be read."""
    import json
    import pathlib

    path = pathlib.Path(project_dir) / SOLVER_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError):
        return None, "the solver settings cannot be read"
    if not isinstance(raw, dict):
        return None, "the solver settings are not an object"
    return raw, None


def _live_settings(project_dir) -> tuple[dict | None, str | None]:
    """(criteria, problem): the ``B.SETTINGS_CRITERIA`` from the project's
    template marker and solver settings, or None with the problem named."""
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, f"{problem}, so the study basis cannot read its settings"
    config, problem = _solver_config(project_dir)
    if config is None:
        return None, f"{problem}, so the study basis cannot read its settings"
    try:
        return B.validate_settings(B.settings_criteria(marker, config)), None
    except B.BasisError as exc:
        return None, f"{exc}, so the study basis cannot read its settings"


def _set_grid_code(project_dir, what: str) -> tuple[dict | None, str | None]:
    """(code, problem): the grid code the user has set, ``{id, title,
    profile_dirs}``, or None when none is set; the problem says ``what``
    (the default study basis, the study basis) cannot be built. GRID-04 (GK A G4-4): unlike
    the other readers it does not fall back to the campus study's last run,
    so a project without the setting keeps its basis byte for byte."""
    from services import grid_code_setting

    try:
        set_code = grid_code_setting.stored_dir(project_dir)
    except grid_code_setting.SettingUnreadable as exc:
        return None, f"{exc} {what[0].upper()}{what[1:]} cannot be built until then."
    if set_code is None:
        return None, None
    from services import campus_electrical_service as ce

    if not ce.CAMPUS_AVAILABLE:  # resolve_dir would raise require_engine's 503
        return (
            None,
            "the grid-code profiles need the grid study engine, which this build does not have",
        )
    code = grid_code_setting.resolve_dir(project_dir)
    if code["missing"]:
        return None, (
            f"the project's grid code {code['id']} is not found, so {what} cannot be built"
        )
    return {
        "id": code["id"],
        "title": code["title"],
        "profile_dirs": grid_code_setting.profile_dirs(project_dir),
    }, None


def _grid_code_held(code: dict | None) -> tuple[dict, str | None]:
    """(held, problem): the criteria the set grid code (``_set_grid_code``)
    states, ``basis.study_limits`` of its profile (DC-COH-D3); none when no
    code is set. A limit the profile assumes keeps its user-choice source and
    its note names the profile, so the view shows it assumed (GK A C13b-3)."""
    if not code:
        return {}, None
    try:
        held = B.study_limits(B.load_project_profile(code["id"], code["profile_dirs"]))
    except B.BasisError as exc:
        return {}, str(exc)
    except (OSError, ValueError) as exc:  # a published profile that no longer loads
        return {}, f"the project's grid code {code['id']} cannot be read ({exc})"
    for c in held.values():
        if c["source"] == B.USER_CHOICE:
            c["note"] = f"{code['title']}: {c['note']}"
    return held, None


def held_by_grid_code(project_dir) -> dict[str, str]:
    """Id → the set grid code's title, of each criterion it states: the one
    resolver the view, the router's early gate and the writes read. A code
    that is set but cannot be read raises StudyChainStoreError naming it, so
    no write falls back past it (GK A C13b-1)."""
    code, problem = _set_grid_code(project_dir, "the study basis")
    held, problem = _grid_code_held(code) if problem is None else ({}, problem)
    if problem is not None:
        raise StudyChainStoreError(problem)
    return {cid: code["title"] for cid in held}


def held_for(project_dir, cid: str) -> dict[str, str]:
    """``held_by_grid_code`` when ``cid`` is one a grid code can state."""
    return held_by_grid_code(project_dir) if cid in B.GRID_CODE_FIELDS else {}


def _several_bands(project_dir, held: Mapping) -> bool:
    """The set code states the voltage band per kV level, so it is not held
    (the basis holds no POC kV) and stays the basis's own."""
    if "voltage_band" in held:
        return False
    code, problem = _set_grid_code(project_dir, "the study basis")
    if problem is not None or not code:
        return False
    try:
        profile = B.load_project_profile(code["id"], code["profile_dirs"])
    except (B.BasisError, OSError, ValueError):
        return False
    return len(profile.get("voltage_bands") or []) > 1


def _basis_of(
    project_dir, stored: Any, grid_code: bool = True
) -> tuple[dict | None, str | None, bool]:
    """(basis, problem, is_default) of a stored study-chain value: the stored
    basis validated, or the template's default when none is stored. A stored
    basis that does not validate is None with the problem naming the criterion
    and field; it never reads as the default. The criteria a set grid code
    states read the code's (DC-COH-D3); a write passes ``grid_code=False`` to
    change the basis's own copy, so the code's limits are never stored."""
    if isinstance(stored, Mapping) and BASIS_KEY in stored:
        try:
            basis = B.validate(stored[BASIS_KEY])
        except B.BasisError as exc:
            return None, f"the stored study basis is invalid: {exc}", False
        # DC 40b (owner option (a)): the settings' criteria are read live, never the stored copy.
        live, problem = _live_settings(project_dir)
        if live is None:
            return None, problem, False
        if not grid_code:
            return B.with_settings(basis, live), None, False
        # DC-COH-D3: so are the criteria a set grid code states.
        code, problem = _set_grid_code(project_dir, "the study basis")
        held, problem = _grid_code_held(code) if problem is None else ({}, problem)
        if problem is not None:
            return None, problem, False
        if code and "frequency_band" not in held:
            # GRID-04: the set code states no band. A stored copy of the template's band reads as
            # the default does then (the template's band, assumed, saying the code states none).
            template = _template_default(project_dir)
            default, problem, _ = _basis_of(project_dir, None)
            if problem is not None:
                return None, problem, False
            band = basis["criteria"]["frequency_band"]
            if template is not None and band == template["criteria"]["frequency_band"]:
                held = {**held, "frequency_band": default["criteria"]["frequency_band"]}
        try:
            return B.with_grid_code(B.with_settings(basis, live), held), None, False
        except B.BasisError as exc:
            return None, f"{exc}, so the study basis cannot read its grid code", False
    marker, problem = _marker(project_dir)
    if marker is None:
        return None, f"{problem}, so the default study basis cannot be built", True
    config, problem = _solver_config(project_dir)
    if config is None:
        return None, f"{problem}, so the default study basis cannot be built", True
    code, problem = _set_grid_code(project_dir, "the default study basis")
    if problem is not None:
        return None, problem, True
    held, problem = _grid_code_held(code)
    if problem is not None:
        return None, f"{problem}, so the default study basis cannot be built", True
    # GRID-04 reads the set code's frequency band into the default. A write (grid_code=False) takes
    # only its fallback (the code states no band): a band the code states is the code's, never stored.
    frequency = (
        {"frequency_profile": code["id"], "profile_dirs": code["profile_dirs"]}
        if code and (grid_code or "frequency_band" not in held)
        else {}
    )
    if not grid_code:
        held = {}
    try:
        return (
            B.with_grid_code(B.default_basis(marker, config, **frequency), held),
            None,
            True,
        )
    except B.BasisError as exc:
        return None, f"{exc}, so the default study basis cannot be built", True


def _overridden(project_dir, basis: dict | None, is_default: bool) -> dict:
    """The criteria of a stored ``basis`` that differ from the template
    default (value, rule, unit, source, cite or note), each with the default's
    criterion, so a view can show the source per criterion and what a change
    departs from. The settings' criteria are never listed (they are read
    live); none when the default cannot be built. A stored copy of the
    template default with no grid code set is no change either (a write never
    stores a code's limit, DC-COH-D3)."""
    if basis is None or is_default:
        return {}
    default, _, _ = _basis_of(project_dir, None)
    if default is None:
        return {}
    template = (_template_default(project_dir) or {}).get("criteria", {})
    return {
        cid: default["criteria"][cid]
        for cid, c in sorted(basis["criteria"].items())
        if cid not in B.SETTINGS_CRITERIA
        and c != default["criteria"].get(cid)
        and c != template.get(cid)
    }


def _grid_code_view(project_dir, stored: Any, basis, is_default) -> dict:
    """DC-COH-D3, for the view: ``held_by_grid_code`` (id → the set code's
    title), ``set_aside`` (the basis's own value of each held criterion that
    differs from the template default, the user's choice: kept, and read again once the code no
    longer states it, GK A C13b-4) and ``grid_code_notes`` (why a criterion
    the code could state stays the basis's own)."""
    out: dict = {"held_by_grid_code": {}, "set_aside": {}, "grid_code_notes": {}}
    if basis is None:
        return out
    try:
        held = held_by_grid_code(project_dir)
    except StudyChainStoreError:  # the basis read names it already
        return out
    out["held_by_grid_code"] = held
    if _several_bands(project_dir, held):
        out["grid_code_notes"]["voltage_band"] = (
            "not set by the grid code: it states one band per voltage level"
        )
    if held and not is_default:
        own, _, _ = _basis_of(project_dir, stored, grid_code=False)
        defaults = [
            _basis_of(project_dir, None, grid_code=False)[0],
            _template_default(project_dir),
        ]
        if own is not None and None not in defaults:
            # A stored copy of a default (with the code's frequency band, GRID-04, or without) is
            # no choice of the user's, so it is not listed.
            out["set_aside"] = {
                cid: own["criteria"][cid]
                for cid in sorted(held)
                if all(
                    B.criterion_fingerprint(own["criteria"][cid])
                    != B.criterion_fingerprint(d["criteria"][cid])
                    for d in defaults
                )
            }
    return out


def _template_default(project_dir) -> dict | None:
    """``basis.default_basis`` with no grid code set, None when it cannot be built."""
    marker, _ = _marker(project_dir)
    config, _ = _solver_config(project_dir)
    if marker is None or config is None:
        return None
    try:
        return B.default_basis(marker, config)
    except B.BasisError:
        return None


def _basis_view(project_dir, basis, problem, is_default, stored: Any = None) -> dict:
    """The basis as GET reads it; ``overridden`` lists the changed criteria
    and ``defaults`` holds the template default of each; the grid code's
    part is ``_grid_code_view``'s."""
    defaults = _overridden(project_dir, basis, is_default)
    return {
        "basis": basis,
        "default": is_default,
        "problem": problem,
        "overridden": list(defaults),
        "defaults": defaults,
        **_grid_code_view(project_dir, stored, basis, is_default),
    }


def study_basis(project_dir) -> dict:
    """``{"basis", "default", "problem", "overridden"}``: the project's study
    basis (the template default when none is stored), or None with the problem
    named; ``overridden`` lists the criteria that differ from the default."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    if problem is None:
        problem = _parse(stored)[2]
    if problem is not None:
        return _basis_view(project_dir, None, problem, False)
    basis, problem, default = _basis_of(project_dir, stored)
    return _basis_view(project_dir, basis, problem, default, stored)


def _valid_records(records: Mapping, group: R.StageGroup = R.STUDY) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for stage, rec in records.items():
        try:
            valid = R.validate(rec, group)
        except R.StageRecordError:
            continue
        if valid["stage"] == stage:
            out[stage] = valid
    return out


def stored_records(project_dir) -> dict[str, dict]:
    """The valid stored records by stage."""
    records, _, _ = _parse(project_meta.read_key(project_dir, META_KEY))
    return _valid_records(records)


def stored_state(project_dir) -> str:
    """``"none"`` when nothing is stored, ``"unreadable"`` when the store
    cannot be read, else ``"readable"``: one metadata read, no network
    probe (``chain_state``'s ``started`` and ``readable``)."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    stored = _without_design(stored)
    if stored is None and problem is None:
        return "none"
    if problem is not None or _parse(stored)[2] is not None:
        return "unreadable"
    return "readable"


def applies(project_dir, network) -> dict[str, str]:
    """``record.evaluate``'s ``applies``, the one place that says which stage the site does not need: without a
    data-centre load there is no load with fast changes to study. ``network``: None when it cannot be read now."""
    from services import site_facts

    try:
        has = site_facts.project_has_data_centre(project_dir, network)
    except Exception:  # noqa: BLE001 - a damaged network, or one changed meanwhile: it is not known
        logger.warning("the site's loads cannot be read", exc_info=True)
        has, network = None, None
    if has:
        return {}
    if has is None:
        return {"load": R.UNREAD if network is None else R.UNDECIDED}
    return {"load": R.ABSENT}


def chain_state(project_dir, probe: NetworkProbe | None = None) -> dict:
    """Every stage with its status, freshness, stored record and attempt.

    ``started`` is whether anything is stored. ``problems`` names what cannot
    be read: a malformed store reads as every stage ``unreadable`` plus one
    problem, a malformed entry as that stage ``unreadable``, an unreadable
    template marker as a problem with its ledger compares ``unknown``. Never
    writes."""
    from services.study_chain import load_record, study_record

    probe = probe or NetworkProbe()
    load = load_record.Now(project_dir, probe)
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    stored = _without_design(stored)
    records, attempts, parse_problem = _parse(stored)
    problem = problem or parse_problem
    ledger, ledger_problem = _ledger(project_dir)
    if problem:
        basis, basis_problem, basis_default = None, None, False
    else:
        basis, basis_problem, basis_default = _basis_of(project_dir, stored)
    stages = R.evaluate(
        records,
        ledger,
        network_fingerprint=probe.fingerprint,
        network_match=probe.matching,
        attempts=attempts,
        store_problem=problem,
        basis=basis,
        staged=probe.staged,
        scheduled=probe.scheduled,
        limited=probe.limited,
        solve_rules=probe.solve_rules,
        floor_rules=probe.floor_rules,
        study=lambda pinned: study_record.moved(project_dir, probe.network, pinned),
        load=load.moved,
        lost=study_record.lost_tables(project_dir, records),
        applies=applies(project_dir, probe.still),
    )
    for row in stages:
        if found := _verdict_of(row, load):
            row["verdict"] = found
    if problem:
        problems = [problem]
    else:
        problems = [ledger_problem] if ledger_problem else []
        # A default basis that cannot be built for want of the marker is the
        # marker's problem, already named.
        if basis_problem and not (basis_default and ledger_problem):
            problems.append(basis_problem)
        problems += [f"{s['stage']}: {s['problem']}" for s in stages if s["problem"]]
    return {
        "schema_version": R.SCHEMA_VERSION,
        "started": stored is not None or problem is not None,
        "readable": problem is None,
        "problems": problems,
        "network": {
            "compared": probe.fingerprint is not None,
            "note": probe.note,
            **({"staged": True} if probe.staged else {}),
            **({"scheduled": True} if probe.scheduled else {}),
            **({"limited": True} if probe.limited else {}),
            **({"start_costs": True} if probe.start_costs else {}),
        },
        "ledger": {"compared": ledger is not None, "note": ledger_problem},
        "basis": _basis_view(project_dir, basis, basis_problem, basis_default, stored),
        "stages": stages,
    }


def _verdict_of(row: Mapping, load) -> dict | None:
    """The answer of a done stage on its goal: stored with the reliability study, worked out now for the load."""
    if row["status"] != R.DONE:
        return None
    if row["record"]["inputs"].get(R.LOAD_PINS) is not None:
        return load.verdict()
    return row["record"].get("verdict")


#: ``ram_exchange``'s state when the project holds no RAM record.
RAM_NONE = "none"


def ram_exchange(project_dir, probe: NetworkProbe | None = None) -> dict:
    """The RAM stage's ``constraints_out`` as planning may read them (DC
    chain 17, GK A R3): ``{"state", "because", "rows", "run",
    "record_fingerprint"}``.

    ``state`` is the RAM stage's freshness, ``fresh``, ``stale`` or
    ``unknown``, or ``RAM_NONE`` when it has no record. ``rows`` are the
    stored rows only when fresh; stale or unknown hands on none, and
    ``because`` says why, so a reader can name what it left out. The record of
    the project's own study counts as none: no planning reads its floor yet
    (issue 78), and a study that did would change with the order of the runs."""
    row = next(
        s for s in chain_state(project_dir, probe)["stages"] if s["stage"] == "ram"
    )
    record = row.get("record")
    if record is None or R.from_own_study(record):
        return {
            "state": RAM_NONE,
            "because": "no RAM record",
            "rows": [],
            "run": None,
            "record_fingerprint": None,
        }
    rows = list(record.get("constraints_out") or [])
    runs = sorted({r["run"] for r in rows if r.get("run")})
    fresh = row["freshness"] == R.FRESH
    return {
        "state": row["freshness"],
        "because": row.get("stale_because") or row.get("problem"),
        "rows": rows if fresh else [],
        "run": runs[0] if len(runs) == 1 else None,
        "record_fingerprint": R.record_fingerprint(record),
    }


def _write(
    project_dir, stage: str, change, also=None, group: R.StageGroup = R.STUDY
) -> Any:
    """``group``'s part of the store as written."""
    if stage not in group.stages:
        raise R.StageRecordError(
            f"stage must be one of {', '.join(group.stages)}, not {stage}"
        )

    def write(stored: Any) -> dict:
        records, attempts, problem = _parse_part(stored, group)
        if problem:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        change(records, attempts, stored)
        # Keys a later schema adds are kept as stored.
        out = {
            **(_part(stored, group) or {}),
            "schema_version": R.SCHEMA_VERSION,
            "records": records,
        }
        if attempts:
            out["attempts"] = attempts
        else:
            out.pop("attempts", None)
        if also is not None:
            out.update(also(stored, out))
        if group is R.STUDY:
            return out
        whole = stored or {"schema_version": R.SCHEMA_VERSION, "records": {}}
        return {**whole, DESIGN_KEY: out}

    return _part(project_meta.update_key(project_dir, META_KEY, write), group)


def stage_limits(project_dir, stage: str) -> dict[str, dict]:
    """The limits ``stage`` judges (``basis.limits_for``), read from the
    project's effective study basis: the one ``study_basis`` returns, which
    the Expert table and ``chain_state`` read too (DC 40c). A basis that
    cannot be read is refused by name (StudyChainStoreError)."""
    view = study_basis(project_dir)
    if view["basis"] is None:
        raise StudyChainStoreError(
            f"{view['problem']}; the {stage} stage cannot read its limits"
        )
    return B.limits_for(stage, view["basis"])


def _same_as_read(basis: Mapping, judged: Mapping[str, Mapping]) -> None:
    """Refuse when a criterion the stage read fingerprints differently in
    ``basis`` (re-read under the metadata lock): the basis changed during
    the run."""
    criteria = basis["criteria"]
    changed = [
        cid
        for cid in judged
        if B.criterion_fingerprint(criteria.get(cid))
        != B.criterion_fingerprint(judged[cid])
    ]
    if changed:
        raise StudyChainStoreError(
            f"the study basis changed during the run ({', '.join(sorted(changed))}): "
            "run the stage again; nothing recorded"
        )


def record_stage(
    project_dir,
    stage: str,
    *,
    status: str = R.DONE,
    ledger_keys: Iterable[str] = (),
    network_fingerprint: str | None = None,
    artefacts: Iterable[Mapping] = (),
    assumptions: Iterable[Mapping] = (),
    constraints_out: Iterable[Mapping] = (),
    reason: str | None = None,
    criteria: Iterable[str] = (),
    judged: Mapping[str, Mapping] | None = None,
    solve_rules: Mapping[str, int] | None = None,
    guard=None,
    also=None,
    by_period: Mapping | None = None,
    schedule_counted: bool = False,
    limits_counted: bool = False,
    group: R.StageGroup = R.STUDY,
    files: Mapping[str, str] | None = None,
    pins: Mapping[str, str] | None = None,
    all_rows: list | None = None,
    study: Mapping | None = None,
    verdict: Mapping | None = None,
    load: Mapping | None = None,
    network=None,
) -> dict:
    """Write ``stage``'s record on its success (done, or skipped with a
    reason), pinned to the ledger rows, the network and the upstream records
    as they are now, and clear its attempt. Other stages' entries are kept as
    stored; ``evaluate`` marks the downstream ones out of date. A stage that
    reads the network pins ``current_network_fingerprint``. An upstream stage
    with no valid record is left out of the pins, so a stage recorded before
    its upstream reads out of date until the upstream runs and it runs again.
    A stage that pins ledger rows while the template marker cannot be read
    is refused (StudyChainStoreError): it has nothing true to pin.
    ``criteria`` are the study-basis criteria the stage judged: they are
    pinned from the basis as stored at write time, under the metadata lock
    (the template default when none is stored); a basis that cannot be read
    refuses the write. ``judged`` is what a runner read (``stage_limits``):
    its keys are the criteria pinned (a key outside ``STAGE_CRITERIA[stage]``,
    or a ``criteria`` that names others, is refused), and a criterion whose fingerprint changed since the read is
    refused, so a pin is never taken from a basis the runner did not see
    (DC 40c); with ``study`` the pin is taken from ``judged`` itself. ``solve_rules`` are the rules that reached the solve of a stage
    that solves (``evaluate``). ``guard(stored)``, under the same lock, refuses the write by
    raising; ``also(stored, out)`` returns top-level keys written in the
    same write, beside the records (DC 32's round log, so a round and its
    record land together or not at all). ``by_period`` is a staged network's
    availability per investment period (``record.validate``);
    ``schedule_counted`` marks one that counted the connection schedule of a
    network with one period (``record.SCHEDULE_KEY``), ``limits_counted`` one
    that counted a limited connection (``record.LIMITS_KEY``). A step of the
    integrated design (``group``) is written to its own part, with the
    ``files`` and ``pins`` it read. ``all_rows`` is the whole ledger as a run
    read it at its start: every row is pinned from it and not from the ledger
    as it is now, and a stored record that already says the same stays as it
    is, its time included, so the stages after it stay current. ``study`` is what the
    project's own reliability study read beside its network (``record.STUDY_PINS``) and
    ``verdict`` its answer on the goal; ``load`` names the load profile's run (``record.LOAD_PINS``). ``network`` is the one the stage read: an upstream stage that its site does
    not need is pinned as that (``applies``)."""
    absent = []
    if group is R.STUDY and set(R.MAY_NOT_APPLY) & set(group.upstream.get(stage, ())):
        absent = [k for k, v in applies(project_dir, network).items() if v == R.ABSENT]
    ledger_keys = list(ledger_keys)
    ledger, ledger_problem = (
        _ledger(project_dir) if all_rows is None else (all_rows, None)
    )
    if ledger is None and ledger_keys:
        raise StudyChainStoreError(f"{ledger_problem}; nothing recorded")
    artefacts, assumptions, constraints_out, criteria = (
        list(artefacts),
        list(assumptions),
        list(constraints_out),
        list(criteria),
    )
    if judged is not None:
        table = B.STAGE_CRITERIA if group is R.STUDY else B.DESIGN_CRITERIA
        extra = sorted(set(judged) - set(table.get(stage, ())))
        if extra:
            raise StudyChainStoreError(
                f"the {stage} stage does not judge {', '.join(extra)}; nothing recorded"
            )
        if criteria and set(criteria) != set(judged):
            raise StudyChainStoreError(
                "the criteria named differ from the criteria the stage read; "
                "nothing recorded"
            )
        criteria = list(judged)

    def change(records: dict, attempts: dict, stored: Any) -> None:
        if guard is not None:
            guard(stored)
        basis = None
        if criteria:
            basis, problem, _ = _basis_of(project_dir, stored)
            if basis is None:
                raise StudyChainStoreError(f"{problem}; nothing recorded")
            if (study or load) is not None and judged is not None:
                # What the study or the load profile read at its start; a goal changed since then leaves the stage out of date.
                held = {
                    cid: {k: v for k, v in c.items() if k != "label"}
                    for cid, c in judged.items()
                }
                basis = {**basis, "criteria": {**basis["criteria"], **held}}
            elif judged is not None:
                _same_as_read(basis, judged)
        built = R.build_record(
            stage,
            status=status,
            ledger=ledger,
            records=_valid_records(records, group),
            ledger_keys=ledger_keys,
            network_fingerprint=network_fingerprint,
            artefacts=artefacts,
            assumptions=assumptions,
            constraints_out=constraints_out,
            reason=reason,
            basis=basis,
            criteria=criteria,
            by_period=by_period,
            schedule_counted=schedule_counted,
            limits_counted=limits_counted,
            solve_rules=solve_rules,
            group=group,
            files=files,
            pins=pins,
            all_rows=all_rows is not None,
            study=study,
            verdict=verdict,
            load=load,
            absent=absent,
        )
        held = _valid_records(records, group).get(stage)
        if all_rows is None or not R.same_content(held, built):
            records[stage] = built
        attempts.pop(stage, None)

    return _write(project_dir, stage, change, also, group)["records"][stage]


def mark_attempt(
    project_dir,
    stage: str,
    status: str,
    *,
    reason: str | None = None,
    group: R.StageGroup = R.STUDY,
    guard=None,
    next_runs: list[str] | None = None,
) -> dict:
    """Mark ``stage`` running, or failed with a reason. Its last successful
    record, artefacts included, is kept (STAMP-AT-SUCCESS-1). ``guard`` as in
    ``record_stage``; ``next_runs`` as in ``record.build_attempt``."""
    attempt = R.build_attempt(status, reason=reason, next_runs=next_runs)

    def change(records: dict, attempts: dict, stored: Any) -> None:
        if guard is not None:
            guard(stored)
        attempts[stage] = attempt

    _write(project_dir, stage, change, group=group)
    return attempt


def _write_basis(project_dir, fn) -> dict:
    """Set the stored basis to ``fn(current basis)``, validated, under the
    metadata lock. Records and attempts are kept as stored."""

    def write(stored: Any) -> dict:
        _, _, problem = _parse(stored)
        if problem:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        basis = B.validate(fn(stored))
        return {
            **(stored or {}),
            "schema_version": R.SCHEMA_VERSION,
            "records": (stored or {}).get("records", {}),
            BASIS_KEY: basis,
        }

    return project_meta.update_key(project_dir, META_KEY, write)[BASIS_KEY]


def store_basis(project_dir, basis: Mapping) -> dict:
    """Store ``basis`` whole (BasisError when it does not validate, nothing
    written). It replaces a stored basis that does not validate too."""
    B.validate(basis)
    return _write_basis(project_dir, lambda stored: basis)


def override_criterion(project_dir, cid: str, value: Any, note: str) -> dict:
    """Set criterion ``cid`` to ``value`` as a user choice (``basis.override``:
    unit and pass rule stay, the result validates) on the current basis, the
    template default when none is stored. A stored basis that cannot be read
    is refused (StudyChainStoreError), never replaced by the default."""

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored, grid_code=False)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        return B.override(current, cid, value, note, held_for(project_dir, cid))

    return _write_basis(project_dir, fn)


class _Unchanged(Exception):
    """Raised inside a basis write to leave metadata.json as it is."""

    def __init__(self, basis: dict):
        super().__init__("unchanged")
        self.basis = basis


def reset_criterion(project_dir, cid: str) -> dict:
    """Put criterion ``cid`` back to the template default (``basis.reset``),
    read and written under the metadata lock. A criterion already at its
    default (never overridden, or a cited code left as it is) is a no-op that
    writes no bytes. A stored basis, or a default, that cannot be read is
    refused (StudyChainStoreError) and nothing is stored."""

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored, grid_code=False)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        default, problem, _ = _basis_of(project_dir, None, grid_code=False)
        if default is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        out = B.reset(current, default, cid, held_for(project_dir, cid))
        if out == current:
            raise _Unchanged(current)
        return out

    try:
        return _write_basis(project_dir, fn)
    except _Unchanged as same:
        return same.basis


def stored_basis(project_dir) -> Any:
    """The basis as stored, or None when none is stored (a read: the template default is not filled in)."""
    stored, problem = project_meta.read_key_checked(project_dir, META_KEY)
    if problem is not None:
        raise StudyChainStoreError(problem)
    return (stored or {}).get(BASIS_KEY) if isinstance(stored, dict) else None


def restore_basis(project_dir, before: Any, cid: str, wrote: Mapping) -> bool:
    """Undo a write of criterion ``cid``: put that one criterion back as it was
    in ``before`` (None: no basis was stored, so the template default's), under
    the metadata lock, only while ``cid`` still holds ``wrote``. Every other
    part of the basis stays as it is now, so a write made since is never
    reverted; when nothing else differs from the default, nothing stays stored.
    Whether it undid the write."""

    def write(stored: Any) -> dict:
        current = (stored or {}).get(BASIS_KEY) if isinstance(stored, dict) else None
        if ((current or {}).get("criteria") or {}).get(cid) != wrote:
            raise _Unchanged(current)
        default, problem, _ = _basis_of(project_dir, None, grid_code=False)
        if default is None:
            raise StudyChainStoreError(f"{problem}; not put back")
        old = (before or default)["criteria"].get(cid)
        criteria = {k: v for k, v in current["criteria"].items() if k != cid}
        if old is not None:
            criteria[cid] = old
        basis = B.validate({**current, "criteria": criteria})
        out = dict(stored)
        if before is None and basis == default:
            out.pop(BASIS_KEY, None)
        else:
            out[BASIS_KEY] = basis
        return out

    try:
        project_meta.update_key(project_dir, META_KEY, write)
    except _Unchanged:
        return False
    return True


def set_boundary(project_dir, boundary: Mapping, note: str) -> dict:
    """Replace the system boundary on the current basis (the template default
    when none is stored, the settings' criteria read live), validated, in one
    write under the metadata lock. A stored basis that cannot be read is
    refused (StudyChainStoreError), never replaced by the default."""

    if not (isinstance(note, str) and note.strip()):
        # Refused before the store is read; with_boundary words it the same.
        raise B.BasisError("the boundary: a change says why (note)")

    def fn(stored: Any) -> dict:
        current, problem, _ = _basis_of(project_dir, stored, grid_code=False)
        if current is None:
            raise StudyChainStoreError(f"{problem}; not overwritten")
        return B.with_boundary(current, boundary, note)

    return _write_basis(project_dir, fn)
