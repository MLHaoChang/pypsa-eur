"""
The long-running-study mutual-exclusion predicate, in ONE place.

Every adequacy study — the class-B/C contingency sweep, the ε-constraint
frontier, the sequential-MC study and the two planning loops (the energy cap's
and the reserve margin's) — reads the foreground network for minutes, and four
of the five RE-SOLVE it. Two of them at once means one engine is sampling a
network the other is mutating, and the numbers that come out are wrong in a
way nothing downstream can detect.

WHY THIS MODULE EXISTS RATHER THAN A FUNCTION IN A ROUTER. The mesh has to be
enforced from BOTH sides of a router boundary: ``routers/results.py`` owns the
studies, ``routers/simulation.py`` owns the foreground solve entrypoints
(``POST /simulation/run``, ``POST /simulation/run_ac_pf``), and a foreground
solve interleaving between a study's iterates is precisely the corruption the
mesh exists to prevent — worst for the coupling loop, whose ``evaluate`` reads
whatever plan the network happens to be holding. But ``results.py`` already
imports ``_state`` from ``simulation.py``, so the guard cannot live in
``results.py`` without simulation importing it back and closing a cycle, and
putting it in ``simulation.py`` would make the solve router the home of the
adequacy mesh. It belongs to neither: the state it reads is the ACTIVE
PROJECT's solver state, which ``PyPSAService`` already serves to both. Reading
it here directly makes the predicate importable from anywhere, cycle-free, and
identical on every side of the mesh — a guard that differs between callers is
not a guard.
"""

from __future__ import annotations

from services.project_context import (
    ABORTABLE_STUDIES,
    LIVE_NETWORK_STUDIES,
    STUDY_KEYS,
    STUDY_LABELS,
    record_is_running,
)
from services.adequacy.private_study import FRESHNESS_KEY, FRESHNESS_STUDY_BASIS
from services.pypsa_service import PyPSAService

# The keys under the active project's solver state that hold a long-running
# study record, RE-EXPORTED from `project_context` (which owns the list, beside
# RESULT_STATE_KEYS — see the note there). Order is the order a blocked caller
# is told about them, so the cheapest-to-explain blocker comes first.
__all__ = [
    "STUDY_KEYS",
    "STUDY_LABELS",
    "LIVE_NETWORK_STUDIES",
    "record_is_running",
    "study_running",
    "running_study",
    "blocking_study_detail",
    "study_in_flight_detail",
    "refuse_edit_during_live_study",
    "corrected_since",
    "corrected_since_field",
    "edited_since",
    "finished_study_record",
]

# What each study is called in a 409 message. A user who is told "a study is
# running" cannot act; one who is told WHICH can go and abort it.


def study_running(key: str) -> bool:
    """True while the long-running study stored under ``state[key]`` is live.

    Testing ``thread.is_alive()`` and not just the status string matters: a
    crashed worker that never got to write its terminal status would otherwise
    wedge the surface permanently, and the user's only recovery would be a
    process restart.
    """
    try:
        st = PyPSAService.get_solver_state().get(key)
    except Exception:  # noqa: BLE001
        return False
    return record_is_running(st)


def running_study() -> str | None:
    """The key of the first live study, or None. Used by the foreground solve
    entrypoints, which do not care WHICH study is running, only that one is —
    but whose 409 must still name it."""
    for key in STUDY_KEYS:
        if study_running(key):
            return key
    return None


def blocking_study_detail() -> str | None:
    """The 409 detail for a foreground solve blocked by a study, or None.

    Phrased as the study's own sentence so the message reads the same wherever
    the mesh refuses: a solve that interleaves between a study's iterates
    silently corrupts what that study reads, and the user's action is to wait
    or to abort the study by name.
    """
    key = running_study()
    if key is None:
        return None
    return (
        f"{STUDY_LABELS.get(key, key)} is running and re-reads the "
        "network between its own solves — a foreground solve now would "
        "silently change the plan it is measuring. Wait for it to finish, "
        "or abort it."
    )


def study_in_flight_detail(state, doing: str, *, keys=STUDY_KEYS) -> dict | None:
    """The structured 409 for an action a live study forbids, or None.

    Whole-branch review, findings S5 and M12. Save and activate gated on
    `_solver_in_flight` only — a study's worker is never `state["thread"]` —
    while load, import, template and reset were guarded (Phase 11). A save
    landing between a sweep's lock-free contingency mutations exported the
    CONTINGENCY network, and its `results_state.pkl` with the contingency's
    lost load, as the user's project; and a switch left the study running on
    a project the user could no longer see or abort. Same shape as the
    in-flight refusal so the chat agent and the frontend read one field.

    ``keys`` narrows which studies count (P27a: an edit is refused only by
    ``LIVE_NETWORK_STUDIES``); the order a blocked caller is told about them
    stays STUDY_KEYS' order. Moved here from ``routers/projects.py`` so the
    network-edit handlers can raise the same dict without importing a router.
    """
    if not state:
        return None
    key = None
    for k in STUDY_KEYS:
        if k not in keys:
            continue
        try:
            if record_is_running(state.get(k)):
                key = k
                break
        except Exception:  # noqa: BLE001
            continue
    if key is None:
        return None
    # The #2604 form (`project_context.study_write_refusal`): the cause
    # first, then what to do, ending on the action asked for. One sentence
    # for every study, report generation included.
    label = STUDY_LABELS.get(key, key)
    remedy = (
        "Wait for it to finish, or abort it"
        if key in ABORTABLE_STUDIES
        else "Wait for it to finish"
    )
    return {
        "error_kind": "study_in_flight",
        "study": key,
        "message": (
            f"{label[:1].upper()}{label[1:]} is running on this "
            f"project. {remedy}, then {doing}."
        ),
    }


def refuse_edit_during_live_study() -> None:
    """Raise the `study_in_flight` 409 when a live-network study is running on
    the ACTING context (P27a, A1).

    The chat tools call the network-edit handlers in process, so they never
    meet `main.py`'s middleware; this is their chokepoint. The chat worker
    copies contextvars, so `get_solver_state()` here is the acting project's
    — a chat edit on project X is refused only by X's study.
    """
    from fastapi import HTTPException

    detail = study_in_flight_detail(
        PyPSAService.get_solver_state(), "edit the network", keys=LIVE_NETWORK_STUDIES
    )
    if detail:
        raise HTTPException(status_code=409, detail=detail)


def _storage_dir(ctx=None):
    """``ctx``'s folder (the active project's when None), or None (no
    project, or unsaved)."""
    if ctx is None:
        from services.pypsa_service import PyPSAService

        ctx = PyPSAService.get_active_context()
    return getattr(ctx, "storage_dir", None)


def out_of_date_note(record, *, ctx=None, network=None) -> str | None:
    """Why a finished study is out of date although nobody edited the project: a
    rule it is from before changes its figures (``adequacy.study_rules``). None
    otherwise. ``network`` is the record's own when it is not ``ctx``'s (or the
    active project's)."""
    from services.adequacy import study_rules

    if not isinstance(record, dict) or record.get("status") == "running":
        return None
    if network is None:
        network = getattr(ctx or PyPSAService.get_active_context(), "network", None)
    rule = study_rules.outdated(record, network)
    return rule.note if rule else None


def out_of_date_field(record) -> dict:
    """``out_of_date_note`` as a payload field; empty when there is none, so
    every other payload keeps its keys."""
    found = out_of_date_note(record)
    return {"out_of_date_note": found} if found else {}


def corrected_since(record, *, ctx=None) -> bool:
    """Whether an app update corrected the reliability calculation after this
    energy-hub study ran, so its figures may be wrong although nobody edited
    the project (``engine_revision.outdated``, E4-02 and E4-03). A cause of its
    own beside ``edited_since``, which stays about edits. ``ctx`` is the
    project the record belongs to (the active one when None)."""
    from services.adequacy.engine_revision import outdated

    if not isinstance(record, dict) or record.get("status") == "running":
        return False
    if ctx is None:
        try:
            ctx = PyPSAService.get_active_context()
        except Exception:  # noqa: BLE001  no project proves nothing
            ctx = None
    n = getattr(ctx, "network", None)
    if not outdated(record, n, ctx):
        return n is not None and outdated(record) and _inputs_moved(record, ctx)
    return True


def _inputs_moved(record, ctx) -> bool:
    """Whether the open network is not provably the one the study read, so it
    proves nothing about it: the report's input digest is missing or differs.
    While a write is in flight the last network speaks (as every polled read)."""
    from services.provenance_graph import runs
    from services.study_chain import _quiet

    stamp = (record.get("report") or {}).get("input_stamp")
    digest = stamp.get("digest") if isinstance(stamp, dict) else None
    if not digest:
        return True
    settled, current = runs.settled_input_fingerprint(
        ctx, lambda: _quiet(ctx), recorded=digest
    )
    return settled and current != digest


def corrected_since_field(record, *, ctx=None) -> dict:
    """``{"corrected_since_study": True, "corrected_since_text": …}`` (the
    cause in words) for a payload of that study, or ``{}``: only a study from
    before a correction carries the keys."""
    from services.adequacy.engine_revision import battery_cause, cause_text

    if not corrected_since(record, ctx=ctx):
        return {}
    text = cause_text(record)
    if ctx is None:
        try:
            ctx = PyPSAService.get_active_context()
        except Exception:  # noqa: BLE001  no project proves nothing
            ctx = None
    n = getattr(ctx, "network", None)
    if n is not None and (proven := cause_text(record, n, ctx)) != text:
        # The network proves that the corrected calculation changes nothing here, if it is the study's own.
        if not _inputs_moved(record, ctx):
            text = proven
    if battery := battery_cause(record, n):
        text = f"{text} {battery}"
    return {"corrected_since_study": True, "corrected_since_text": text}


def edited_since(
    record, *, revision: int | None = None, ctx=None, network=None
) -> bool | None:
    """Has an edit seam been crossed since this study STARTED? (P33b 10b)

    The record carries the project's `network_revision`, stored by
    `dirty_state.capture` (the only capture path; a loop's own hold re-captures
    through `dirty_state.hold`): in the study worker, under the ctx lock,
    immediately before the private copy is taken, or for a decision study in
    the caller's thread before its thread starts. This compares it with the
    current counter (`!=`, not `>`: a Saved-snapshot
    restore moves the counter back together with the record it belongs to).

    ``None`` — Unavailable, never ``False`` — when the record is not a dict,
    is running, or has no captured revision (a record from before this phase,
    or restored from an older ``results_state.pkl``).

    A solver-config change counts as an edit (owner decision LC40-COUNTER-1,
    "same counter"): ``update_solver_config``, ``PUT /value_flows`` and the
    margin and coupling loops' ``restore="final"`` holds bump the same
    revision, so a study read after a VoLL, ``reserve_margin`` or value-flow
    change reads True. A loop's own hold re-captures its record's revision
    (its verdict describes the held setting). ``PUT /finance`` is exempt: no adequacy
    or study reader reads the finance inputs. The claim is "edited
    since", never "changed" or "differs": an edit then its undo reads True.

    An EH study record also reads True when a solve sidecar it read (the
    island config, the DC spec, …) has changed since it started, and None
    when it carries no basis to tell (template-e2e 59 G1). So does any
    finished record marked as carrying that basis (``freshness_basis:
    "study_basis"``: the margin, coupling, frontier, FMEA-sweep and MC
    studies, template-e2e 59 (2)); an unmarked record reads by its revision
    alone, and a front record (byte digests, no marker) never meets this
    check. A marked record that read RAM inputs (``ram_inputs_basis``: the
    MC's common-cause groups, DC chain 72) also reads True after they change;
    an MC record from before them read none, so it reads True once a groups
    file exists (GK A (55) Q2-1).

    A record that names the solve it measured (``solve_source``: the sweep and
    the MC) also reads True once the adequacy readers show another solve
    (`study_solve.shown_state`).

    A study from before a rule that changes its figures reads True
    (``out_of_date_note``).

    ``ctx`` names the context the record belongs to, for a caller that reads
    another project's records (with its ``revision``): a record without a
    folder reads that context's groups, never the active project's.
    """
    if not isinstance(record, dict):
        return None
    if record.get("status") == "running":
        return None
    captured = record.get("network_revision")
    if not isinstance(captured, int) or isinstance(captured, bool):
        return None
    if revision is None:
        from services import dirty_state

        revision = dirty_state.revision()
    if int(revision) != captured:
        return True
    # Task 83: a planned stop the study read, moved, added or deleted since (saving one moves no counter).
    from services.adequacy import planned_stops

    if planned_stops.moved(record.get("project_dir"), record.get("planned_stops_read")):
        return True
    # dc-expert 02: a sweep or an MC run names the solve it measured. When the readers now show another
    # one (the study run again, or the user's own solve), it is stale without any edit.
    if record.get("solve_source") is not None:
        from services import study_solve

        shown = study_solve.shown_state(ctx or PyPSAService.get_active_context())
        if record["solve_source"] != study_solve.solve_name(shown):
            return True
    if out_of_date_note(record, ctx=ctx, network=network):
        return True
    # The study record itself, not a campaign log entry of the same study
    # (`campaign.record_entry`), which carries no report and no basis.
    if record.get("study") == "eh_study":
        if "report" in record:
            return _eh_sidecars_changed(record)
        return False
    if record.get(FRESHNESS_KEY) == FRESHNESS_STUDY_BASIS:
        changed = _eh_sidecars_changed(record)
        if changed is True:
            return True
        ram = _ram_record_changed(record)
        if ram is True:
            return True
        # DC chain 72: the RAM inputs (common-cause groups) the run read.
        from services.adequacy.ram_inputs import inputs_changed, record_basis

        # A run made before the project had a folder recorded none; groups
        # can only be saved into a folder since, so the record's own
        # project's is the one to read (GK B (98)), never "no folder, never
        # stale": the named ``ctx``'s, the active one's only when the caller
        # names none (GK B (99)).
        project_dir = record.get("project_dir") or _storage_dir(ctx)
        inputs = inputs_changed(project_dir, record_basis(record))
        if inputs is True:
            return True
        return None if ram is None else changed
    return False


def _ram_record_changed(record: dict) -> bool | None:
    """Whether the RAM stage record a planning study read (``record["ram"]``,
    DC chain 17) is no longer the project's: a RAM rerun or removal makes
    the study stale (GK A R4). False for a study that read none; None when
    the store cannot be read."""
    ram = record.get("ram")
    project_dir = record.get("project_dir")
    if not isinstance(ram, dict) or not project_dir:
        return False
    from services import project_meta, study_chain
    from services.study_chain import record as R

    try:
        stored, problem = project_meta.read_key_checked(
            project_dir, study_chain.META_KEY
        )
    except OSError:
        return None
    records, _attempts, parse_problem = study_chain._parse(stored)
    if problem or parse_problem:
        return None
    now = study_chain._valid_records(records).get("ram")
    if now is not None and R.from_own_study(now):
        now = None  # as `study_chain.ram_exchange` reads it
    current = R.record_fingerprint(now) if now is not None else None
    return current != ram.get("record_fingerprint")


def _eh_sidecars_changed(record: dict) -> bool | None:
    """Whether a solve input the EH study read (its private snapshot's
    `front_runner.study_basis`, template-e2e 59 G1/A1) has changed in the
    project since it started:
    an island save does not move the edit counter. None when the record has
    no basis (a saved project, or a record from before the snapshot); False
    for an unsaved project, as ``front_runner.sidecars_changed``."""
    if "project_dir" not in record:
        return None
    from services.adequacy.front_runner import study_basis_changed

    return study_basis_changed(record.get("project_dir"), record.get("sidecar_digests"))


def finished_study_record(record) -> dict | None:
    """The on-disk mirror of a FINISHED study record (P33b D-1), or None.

    A deep copy without the worker handle, the stop event and any private
    ``_``-prefixed key, for ``status`` in {done, failed, aborted}; anything
    else (running, absent, malformed) is None. A running record never reaches
    a save anyway (``_refuse_save_during_study``).

    The private keys are process state riding on the record, not the study's
    result: ``_run_evidence`` (``services/run_evidence.py``) is the worker's
    evidence token and holds a ``PosixPath``, which the restricted unpickler
    refuses — so mirroring it lost the WHOLE ``results_state.pkl`` on load.
    """
    import copy

    if not isinstance(record, dict):
        return None
    if record.get("status") not in ("done", "failed", "aborted"):
        return None
    return copy.deepcopy(
        {
            k: v
            for k, v in record.items()
            if k not in ("thread", "stop_event") and not str(k).startswith("_")
        }
    )
