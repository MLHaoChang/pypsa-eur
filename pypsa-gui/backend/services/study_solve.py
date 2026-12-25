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
    live network has no dispatch of its own; None otherwise."""
    from services import study_state
    from services.dispatch_status import dispatch_status
    from services.pypsa_service import PyPSAService

    ctx = ctx or PyPSAService.get_active_context()
    state = getattr(ctx, "solver_state", None) or {}
    found = _held_for(state)
    if found is None:
        return None
    held, record = found
    if study_state.edited_since(record) is not False:
        return None
    try:
        if PREFERRED == "live" and dispatch_status(ctx.network) != "none":
            return None
        if dispatch_status(held["network"], transient={}) != "fresh":
            return None
    except Exception:  # noqa: BLE001 — no readable dispatch: no fallback
        return None
    return held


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
