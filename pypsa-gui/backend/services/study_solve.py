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
    reads these, never the live `_state` (a different solve's)."""
    if store is None:
        return
    from services.adequacy.redundancy import _detach_solver_model

    _detach_solver_model(network)
    store[KEY] = {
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


def withheld_state(ctx: Any = None) -> str | None:
    """Why a finished study's held solve is not read (template-e2e 58): "out_of_date" when the network
    was edited since the study, "unknown" when that cannot be told (no captured revision); None when
    there is no such solve or it is not withheld for its freshness."""
    from services import study_state
    from services.pypsa_service import PyPSAService

    ctx = ctx or PyPSAService.get_active_context()
    state = getattr(ctx, "solver_state", None) or {}
    record = state.get("eh_study")
    if (
        not isinstance(state.get(KEY), dict)
        or not isinstance(record, dict)
        or record.get("status") != "done"
    ):
        return None
    edited = study_state.edited_since(record)
    if edited is True:
        return "out_of_date"
    return "unknown" if edited is None else None


def fallback(ctx: Any = None) -> dict | None:
    """`{"network", "objective", "cfg", "state"}` of the finished, unedited study's solve when the
    live network has no dispatch of its own; None otherwise."""
    from services import study_state
    from services.dispatch_status import dispatch_status
    from services.pypsa_service import PyPSAService

    ctx = ctx or PyPSAService.get_active_context()
    state = getattr(ctx, "solver_state", None) or {}
    held = state.get(KEY)
    record = state.get("eh_study")
    if (
        not isinstance(held, dict)
        or not isinstance(record, dict)
        or record.get("status") != "done"
    ):
        return None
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
