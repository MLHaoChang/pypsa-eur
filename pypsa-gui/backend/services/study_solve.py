# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The solve a Guided study ran (template-e2e 30, owner decision TE2E-30-1).

A study solves a private copy of the network, so the live network carries no
dispatch after it. The study keeps that first (reference-design) solve here,
in the context's `solver_state`, and the results workbook, the dispatch status
and the run state read it when the live network has no dispatch of its own.
The live network's own solve (Run LOPF) always wins: `fallback` answers None
whenever the live network holds dispatch, fresh or stale.

`PREFERRED` is the one place the order sits (study first or live first).
"""

from __future__ import annotations

import math
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

KEY = "eh_study_solve"
PREFERRED = "live"  # "live": the study's solve only when the live network has none
SOURCE_HEADER = "X-Results-Source"  # "study" on a results read served from this solve (template-e2e 58)

# What the current request's results reads were served from. The results-source middleware opens a
# fresh dict per request; `note_study_read` marks it. A copied context (the threadpool a sync route
# runs in) shares the same dict, so the mark reaches the middleware that writes the header.
_SERVED: ContextVar[dict | None] = ContextVar("results_served", default=None)


def open_served() -> tuple[dict, Any]:
    """A fresh per-request record of what results reads were served from, and the token to close it."""
    served: dict = {}
    return served, _SERVED.set(served)


def close_served(token: Any) -> None:
    _SERVED.reset(token)


def note_study_read() -> None:
    """Mark the current request as answered from the study's solve (no-op outside a request)."""
    note_read("study")


def served_source() -> str | None:
    """What the current request's results were served from so far: "study", "snapshot" or None (live)."""
    served = _SERVED.get()
    return None if served is None else served.get("source")


def note_read(source: str) -> None:
    """Mark the current request as answered from ``source``: "study", or "snapshot" for a stale run's
    solve-time copy (`services/solve_snapshot.py`). No-op outside a request."""
    served = _SERVED.get()
    if served is not None:
        served["source"] = source


def keep(
    store: dict | None, network: Any, cfg: Any = None, state: dict | None = None
) -> None:
    """Remember the study's solved network (a copy, so later stages cannot change it) with that
    solve's own state: its solver config and the side-results the solve published (`state`: the
    lost-load capture, adequacy report, solve settings, result snapshots). A reader of this solve
    reads these, never the live `_state` (a different solve's). The run id of the study record in
    ``store`` is kept with it: only that record is served this solve (`_held_for`)."""
    if store is None:
        return
    from services.adequacy.redundancy import _detach_solver_model

    _detach_solver_model(network)
    store[KEY] = {
        "run_id": run_id(store.get("eh_study")),
        "network": network.copy(),
        "objective": _objective(network),
        "cfg": cfg,
        "state": dict(state or {}),
    }


def _objective(network: Any) -> float | None:
    try:
        v = float(getattr(network, "objective", None))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _is_run_of(held: dict, record: dict | None) -> bool:
    """Whether the held solve is the run ``record`` describes: both name the same run id. A missing id
    matches nothing, not even another missing one."""
    rid = run_id(record)
    return rid is not None and held.get("run_id") == rid


def network_of(store: dict | None, record: dict | None) -> Any:
    """The network of the solve that ``record``'s own run kept, or None."""
    held = (store or {}).get(KEY)
    return (
        held["network"] if isinstance(held, dict) and _is_run_of(held, record) else None
    )


def _held_for(state: dict) -> tuple[dict, dict] | None:
    """``(held solve, its study record)`` of a finished study, or None. The held solve must name the
    record's own run: one kept by any other run is no solve
    of this record."""
    held, record = state.get(KEY), state.get("eh_study")
    if (
        not isinstance(held, dict)
        or not isinstance(record, dict)
        or record.get("status") != "done"
    ):
        return None
    return (held, record) if _is_run_of(held, record) else None


def withheld_state(ctx: Any = None) -> str | None:
    """Why a finished study's held solve is not read (template-e2e 58): "out_of_date" when the network
    was edited since the study, "unknown" when that cannot be told (no captured revision); None when
    there is no such solve or it is not withheld for its freshness."""
    from services import study_state
    from services.pypsa_service import PyPSAService

    ctx = ctx or PyPSAService.get_active_context()
    state = getattr(ctx, "solver_state", None) or {}
    found = _held_for(state)
    if found is None:
        return None
    edited = study_state.edited_since(found[1])
    if edited is True:
        return "out_of_date"
    return "unknown" if edited is None else None


def fallback(ctx: Any = None) -> dict | None:
    """`{"run_id", "network", "objective", "cfg", "state"}` of the finished, unedited study's solve when the
    live network has no dispatch of its own; None otherwise. ``state`` is the solve's own side results
    plus the study's records (`RECORD_KEYS`), which the study writes to the project's state after the
    solve is kept (dc-expert 08): a reader of this state finds the study's failure modes in it."""
    from services import dirty_state, study_state
    from services.dispatch_status import dispatch_status
    from services.pypsa_service import PyPSAService

    ctx = ctx or PyPSAService.get_active_context()
    state = getattr(ctx, "solver_state", None) or {}
    found = _held_for(state)
    if found is None:
        return None
    held, record = found
    if (
        study_state.edited_since(record, revision=dirty_state.revision(ctx), ctx=ctx)
        is not False
    ):
        return None
    try:
        if PREFERRED == "live" and dispatch_status(ctx.network) != "none":
            return None
        if dispatch_status(held["network"], transient={}) != "fresh":
            return None
    except Exception:  # noqa: BLE001 — no readable dispatch: no fallback
        return None
    records = {k: state[k] for k in RECORD_KEYS if k in state}
    return {**held, "state": {**(held.get("state") or {}), **records, SERVED_KEY: True}}


# ── the adequacy readers: one network, one config, one moment (dc-expert 02) ───────────────────

#: The records a study or a sweep writes to the project's state after the solve is kept.
RECORD_KEYS = ("eh_study", "eh_reference_design_report", "fmea_sweep")
#: Set in the state `fallback` answers, so a reader handed only that state knows it is the study's.
SERVED_KEY = "study_solve_served"
ROWS_MISSING = (
    "The study's own failure modes are not stored with it, so only the generator outages are "
    "screened here. Run the study again to list the link outages too."
)
#: A finished study whose solve is not in memory, as after reopening the project (template-e2e 71).
NOT_LOADED = (
    "The sizes from the last study are no longer loaded, so units it sized may be missing from these "
    "figures. Run the study again to include them."
)
#: What the current rows leave out when the last contingency sweep measured another solve (below).
SWEEP_SET_ASIDE = (
    "The last check of equipment failures (the contingency sweep) was run on an earlier state of this "
    "network, so its rows are left out here. Run it again to include them."
)
#: What a reader says of a record's figures beside those of the solve shown, by study: "other" when the
#: record measured another solve, "unknown" for a record from before it named its solve. A sweep from
#: before the stamp is read as it was, so it has no sentence.
SOLVE_NOTES = {
    "fmea_sweep": {"other": SWEEP_SET_ASIDE},
    "mc": {
        "other": (
            "The last Monte Carlo run was made on an earlier state of this network, so its figures "
            "cannot be compared with the COPT screening's. Run it again to compare them."
        ),
        "unknown": (
            "The last Monte Carlo run does not record which state of this network it was made on, so "
            "its figures cannot be compared with the COPT screening's. Run it again to compare them."
        ),
    },
}
#: The same, for the Monte Carlo panel while there is no COPT result to compare with.
MC_STALE_NOTE = "The last Monte Carlo run was made on an earlier state of this network. Run it again to refresh it."
LIVE = "live"


@dataclass(frozen=True)
class Pair:
    """What an adequacy reader reads: a network, the config and the side results (``state``) of the
    same solve, and (live only) the units an out-of-date study sized, which that network leaves out."""

    network: Any
    cfg: Any
    source: str  # "live" | "study"
    left_out: dict | None = None
    state: dict = field(default_factory=dict)

    def disclosed(self, payload: dict | None) -> dict | None:
        """``payload`` with ``left_out`` when there is something to name; unchanged otherwise."""
        if payload is None or self.left_out is None:
            return payload
        return {**payload, "left_out": self.left_out}


def read_pair(ctx: Any, fn: Any, network: Any = None) -> Any:
    """``fn(pair)`` over the solve the FMECA and the COPT stand on: the finished study's own when the
    live network has none (TE2E-30-1, TE2E-30-2), else the live network, always with its own config.

    These readers follow edits, so an out-of-date dispatch solve's kept copy is not read here. A study
    read is checked after ``fn``: when the held solve, the study's records or the edit counter moved
    meanwhile, it is discarded and read again once, then refused (409 ``network_busy``), never mixed.
    ``network``: the live network a caller already resolved."""
    from services.network_read import ATTEMPTS, NetworkBusy

    for _ in range(ATTEMPTS):
        before = _token(ctx)
        held = fallback(ctx)
        if held is None:
            pair = Pair(
                ctx.network if network is None else network,
                ctx.solver_state.get("solver_config"),
                "live",
                left_out(ctx),
                ctx.solver_state,
            )
        else:
            pair = Pair(held["network"], held["cfg"], "study", state=held["state"])
        try:
            out = fn(pair)
        except Exception:
            if held is None or _same(before, _token(ctx)):
                raise
            continue
        if held is None or _same(before, _token(ctx)):
            if held is not None:
                note_study_read()
            return out
    raise NetworkBusy()


def solve_name(state: dict) -> str:
    """The solve ``state`` belongs to: the study run's own name when `fallback` served it, else "live"."""
    return source_of(state.get("eh_study")) if state.get(SERVED_KEY) else LIVE


def solve_match(record: Any, state: dict) -> str | None:
    """Whether a finished study ``record`` measured the solve ``state`` belongs to: "same", "other", or
    "unknown" for a record with no ``solve_source`` (one from before the stamp), which is never taken
    as a match. None for a record with no figures (running, failed, none)."""
    if not isinstance(record, dict) or record.get("status") not in ("done", "aborted"):
        return None
    source = record.get("solve_source")
    if source is None:
        return "unknown"
    return "same" if source == solve_name(state) else "other"


def sweep_of_another_solve(state: dict) -> bool:
    """Whether the finished contingency sweep in ``state`` measured another solve than the one ``state``
    belongs to, so its rows must not be ranked beside that solve's. False for a record with no
    ``solve_source``."""
    return solve_match(state.get("fmea_sweep"), state) == "other"


def shown_state(ctx: Any) -> dict:
    """The state of the solve `read_pair` reads: the finished study's own, else the live one."""
    held = fallback(ctx)
    return ctx.solver_state if held is None else held["state"]


def solve_note(key: str, record: Any, state: dict) -> dict:
    """``{"solve_match", "solve_note"}`` for a study's record whose figures cannot stand beside those of
    the solve ``state`` belongs to: the one sentence (`SOLVE_NOTES`) every screen, file and the
    assistant carry. Empty when they can."""
    match = solve_match(record, state)
    text = SOLVE_NOTES[key].get(match)
    return {} if text is None else {"solve_match": match, "solve_note": text}


def _token(ctx: Any) -> tuple:
    """Everything a study read stands on. Holds the objects themselves, so an id is never reused."""
    from services import dirty_state

    state = ctx.solver_state
    record, sweep = state.get("eh_study") or {}, state.get("fmea_sweep") or {}
    return (
        dirty_state.revision(ctx),
        # The workers finish these two records in place, so their identity alone does not tell.
        (record.get("status"), sweep.get("status"), sweep.get("finished_at")),
        *(state.get(k) for k in (KEY, *RECORD_KEYS)),
    )


def _same(a: tuple, b: tuple) -> bool:
    return a[:2] == b[:2] and all(x is y for x, y in zip(a[2:], b[2:]))


#: The component tables whose size an adequacy reader counts, each with its capacity column and unit.
_SIZED = (
    ("generators", "p_nom", "MW"),
    ("links", "p_nom", "MW"),
    ("lines", "s_nom", "MVA"),
    ("transformers", "s_nom", "MVA"),
)
_SHOWN_UNITS = 5
_SHOWN_SIZE = (
    0.005  # the smallest size that prints as other than 0; solver noise is below it
)


def left_out(ctx: Any) -> dict | None:
    """``{"state", "units", "text"[, "short_text"]}`` of the units only an out-of-date study sized: the live network
    holds them at no size, so the FMECA and the COPT leave them out. ``state`` is `withheld_state`'s
    word. ``text`` names every unit; ``short_text``, with more than five, is the sentence a screen opens
    with. None when the study is current, the live network has a solve of its own, or it left none.
    A finished study whose solve is not loaded answers ``state`` "not_loaded" with no ``units``: which
    ones it sized is not known, so the sentence says only that some may be missing."""
    from services.adequacy.copt import solved_capacity
    from services.dispatch_status import dispatch_status

    if _not_loaded(ctx) and dispatch_status(ctx.network) == "none":
        return {"state": "not_loaded", "units": [], "text": NOT_LOADED}
    state = withheld_state(ctx)
    if state is None or dispatch_status(ctx.network) != "none":
        return None
    held = ctx.solver_state[KEY]["network"]
    units = []
    for table, nom, unit in _SIZED:
        live, study = getattr(ctx.network, table), getattr(held, table)
        flag = f"{nom}_extendable"
        for name in live.index[live[flag].fillna(False).astype(bool)]:
            if name not in study.index:
                continue
            now = solved_capacity(_as_p_nom(live.loc[name], nom))
            was = solved_capacity(_as_p_nom(study.loc[name], nom))
            if now < _SHOWN_SIZE <= was:
                units.append(
                    {
                        "name": str(name),
                        "component": table,
                        "study_size": was,
                        "unit": unit,
                    }
                )
    if not units:
        return None
    out = {"state": state, "units": units, "text": left_out_text(state, units)}
    if len(units) > _SHOWN_UNITS:
        out["short_text"] = left_out_text(state, units, shown=_SHOWN_UNITS)
    return out


def _not_loaded(ctx: Any) -> bool:
    """Whether a finished study kept a solve that is not in memory, and the live network holds a unit
    at no size that the study could have sized."""
    from services.adequacy.copt import solved_capacity

    record = ctx.solver_state.get("eh_study") or {}
    if (
        record.get("status") != "done"
        or record.get("solve_file") == "no_solve"
        or isinstance(ctx.solver_state.get(KEY), dict)
    ):
        return False
    for table, nom, _unit in _SIZED:
        live = getattr(ctx.network, table)
        for name in live.index[live[f"{nom}_extendable"].fillna(False).astype(bool)]:
            if solved_capacity(_as_p_nom(live.loc[name], nom)) < _SHOWN_SIZE:
                return True
    return False


def _as_p_nom(row: Any, nom: str) -> dict:
    """``row``'s size columns under the ``p_nom`` names `copt.solved_capacity` reads."""
    return {f"p_nom{s}": row.get(f"{nom}{s}") for s in ("", "_opt", "_extendable")}


def _size(v: float) -> str:
    text = f"{v:,.2f}"
    return text.rstrip("0").rstrip(".")


def _label(name: str) -> str:
    """A unit as the FMECA table names it, as a sentence opens."""
    words = asset_label(name)
    return words[:1].upper() + words[1:]


def asset_label(name: str) -> str:
    """The frontend's `assetLabel` of a unit with no display name. Both sides read the shared case table
    `tests/fixtures/asset_label_cases.json`."""
    return name.removeprefix("campus:").replace("_", " ").replace("#", " #")


def left_out_text(state: str, units: list[dict], shown: int | None = None) -> str:
    """The one sentence every screen and file shows for `left_out`; ``shown`` counts the units past it."""
    names = [
        f"{_label(u['name'])} ({_size(u['study_size'])} {u['unit']})"
        for u in units[:shown]
    ]
    if len(names) < len(units):
        names.append(f"{len(units) - len(names)} more")
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    it = "it" if len(units) == 1 else "them"
    why = (
        "the network has changed since"
        if state == "out_of_date"
        else "it could not be checked whether the network has changed since"
    )
    return (
        f"Left out: {listed}. The last study sized {it}, but {why}. "
        f"Run the study again to include {it}."
    )


# ── the study's solve on disk, for the readers of a saved network (DC coherence 04) ────────────
#
# Owner decision DC-STUDY-RUN-1: the investment case and the grid checks follow the study's run when
# the project has no solve of its own, as the results reads above do. The grid checks read a saved
# network file (gridspine takes a path), so the finished study writes its held solve beside the
# project's `network.nc`, only while nothing was edited since the study started. The project's own
# files are never touched. A reader uses the file only when the results selector
# (`routers.results._results_run`) answers this study's run and the file's stamp names that run;
# otherwise the file is ignored, so an edit, a dispatch solve, a restore or an import that brings
# the file along never makes it read.

FILE = "study_solve.nc"
STAMP_FILE = "study_solve.json"


def run_id(record: dict | None) -> str | None:
    """The study run's id, "study:<started_at>" (the run record's own start stamp); None without one."""
    started = (record or {}).get("started_at")
    return f"study:{started}" if isinstance(started, (int, float)) else None


def source_of(record: dict | None) -> str:
    """The study run as a reader names its source (the investment case, the grid checks): its run id,
    or "study" when the record carries none."""
    return run_id(record) or "study"


def _sha256(path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_file(project_dir, record: dict, held: dict, *, lock, io_lock) -> str:
    """Write the held solve as `study_solve.nc` and its stamp (`study_solve.json`: the run id and the
    file's sha256) in ``project_dir``, each atomically, under ``lock`` (the network's) and ``io_lock``
    (the netcdf one). Writes nothing and answers why when the project was edited since the study
    started (`study_state.edited_since` is not False), or when ``held`` is another run's. Answers "written". Raises on an I/O failure;
    the caller records it (never silent)."""
    import json
    import pathlib

    from services import study_state
    from services.atomic_io import atomic_write_text, atomic_write_with

    rid = run_id(record)
    if rid is None:
        return "no_run_id"
    if not _is_run_of(held, record):
        return "another_run"
    d = pathlib.Path(project_dir)
    with lock:
        # Read as the finished run it is about to be (`edited_since` answers None while running).
        if study_state.edited_since({**record, "status": "done"}) is not False:
            return "edited_since_study"
        with io_lock:
            # The stamp goes first: a stamp left without its file, or naming another file, is ignored.
            (d / STAMP_FILE).unlink(missing_ok=True)
            atomic_write_with(
                d / FILE, lambda tmp: held["network"].export_to_netcdf(str(tmp))
            )
            atomic_write_text(
                d / STAMP_FILE, json.dumps({"run_id": rid, "sha256": _sha256(d / FILE)})
            )
    return "written"


def read_file(project_dir, record: dict | None) -> tuple[Any, str | None]:
    """``(path, None)`` of the study's solve file in ``project_dir`` when its stamp names the run
    ``record`` is and its sha256 matches; ``(None, why)`` otherwise, in words."""
    import json
    import pathlib

    d = pathlib.Path(project_dir)
    rid = run_id(record)
    if (record or {}).get("solve_file_error"):
        return (
            None,
            f"the study's solve could not be saved: {record['solve_file_error']}",
        )
    nc, stamp = d / FILE, d / STAMP_FILE
    # Fails closed (GK B (92) blocker 1): only a missing entry is "not saved"; an entry that is not
    # a regular file, or one that cannot be stat'ed or read (PermissionError, any other OSError),
    # is "cannot be read", never absent and never raised.
    kinds = (_entry(nc), _entry(stamp))
    if "unreadable" in kinds:
        return None, "the saved study solve cannot be read"
    if "absent" in kinds:
        return None, "the study's solve is not saved beside the project"
    try:
        meta = json.loads(stamp.read_text())
    except (OSError, ValueError):
        return None, "the study's solve stamp cannot be read"
    if not isinstance(meta, dict):
        return None, "the study's solve stamp cannot be read"
    if rid is None or meta.get("run_id") != rid:
        return None, "the saved study solve is another run's"
    try:
        digest = _sha256(nc)
    except OSError:
        return None, "the saved study solve cannot be read"
    if meta.get("sha256") != digest:
        return None, "the saved study solve does not match its stamp"
    return nc, None


def _entry(path) -> str:
    """What is at ``path``: "file" for a regular file, "absent" when nothing is there (`FileNotFoundError` only), else
    "unreadable" (a directory or another non-regular entry, or any other `OSError`)."""
    import os
    import stat

    try:
        mode = os.stat(path).st_mode
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unreadable"
    return "file" if stat.S_ISREG(mode) else "unreadable"
