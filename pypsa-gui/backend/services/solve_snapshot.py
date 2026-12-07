# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The network a solve solved, kept so a stale run still serves its own figures (provenance-graph 14).

A value edit keeps the last run's dispatch (provenance-graph 13), but the readers combine that dispatch
with the network's static inputs, which the edit moved on: a marginal-cost edit gave a system cost no run
produced. A successful solve therefore keeps a copy of the network it solved (static inputs and dispatch,
`take`). While the run reads stale, the results readers serve that copy (`for_stale_run`), labelled out of
date, instead of withholding their figures (owner decision PG13-STALE-1 was the stopgap).

The copy is tagged with a per-solve id written into both networks' `meta`, so a copy is only ever served for
the solve it was taken from, and carries that solve's solver config, so a reader never pairs it with edited
settings. It lives in the project's solver state, is saved beside `network.nc` as
`FILE_NAME` and read back on open (`save` / `restore`).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import uuid
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

KEY = "solve_snapshot"  # the solver-state key holding the copy
TAG_KEY = "solve_snapshot_tag"  # `meta` key naming the solve, on the live network and its copy
CFG_KEY = "solve_snapshot_solver_config"  # `meta` key of the copy: its solve's solver config (JSON)
FILE_NAME = "solve_snapshot.nc"
FINGERPRINT_KEY = (
    "assistant_solve_input_fingerprint"  # `meta` key `_record_solve_inputs` writes
)


def begin(network: Any, state_update) -> None:
    """A solve starts: the earlier solve's copy goes, and with it the tag on ``network``. Only a successful
    solve keeps a copy again (`take`), so no copy outlives a failed, aborted or refused solve."""
    network.meta.pop(TAG_KEY, None)
    if state_update is not None:
        state_update(**{KEY: None})


def take(network: Any, config: Any, state_update) -> None:
    """Keep a copy of the just-solved ``network`` and the solver ``config`` it solved with, through
    ``state_update`` (the solving project's state). A solve with no state to keep it in (an adequacy runner's
    private copy) drops the tag instead, so no earlier copy is ever served for its dispatch. Never fails the
    solve: without a copy a stale run withholds its figures, as before."""
    begin(network, state_update)
    if state_update is None:
        return
    try:
        tag = uuid.uuid4().hex
        network.meta[TAG_KEY] = tag
        snap = _copy(network)
        snap.meta[CFG_KEY] = json.dumps(dataclasses.asdict(config), default=str)
        state_update(**{KEY: snap})
    except Exception as exc:  # noqa: BLE001 — a missing copy only means withholding later
        network.meta.pop(TAG_KEY, None)
        logger.warning("solve snapshot not kept: %s", exc)


def config_dict(snap: Any) -> dict | None:
    """The solver config the copy's solve used, as saved (`dataclasses.asdict`), or None when unreadable."""
    try:
        data = json.loads(snap.meta[CFG_KEY])
    except Exception:  # noqa: BLE001 — no readable config: the copy is not served
        return None
    return data if isinstance(data, dict) else None


def _copy(network: Any) -> Any:
    """``network.copy()``: PyPSA refuses to copy a network whose LP still holds its solver model, and the
    copy never needs the LP, so the model is set aside for the copy and put back, leaving the live
    network as it was."""
    model = getattr(network, "_model", None)
    if model is None:
        return network.copy()
    network._model = None
    try:
        return network.copy()
    finally:
        network._model = model


def held(ctx: Any) -> Any | None:
    """The copy the project ``ctx`` holds, or None."""
    return (getattr(ctx, "solver_state", None) or {}).get(KEY)


def drop(ctx: Any) -> None:
    state = getattr(ctx, "solver_state", None)
    if state is not None:
        state.pop(KEY, None)


def _tag(n: Any) -> str | None:
    return (getattr(n, "meta", None) or {}).get(TAG_KEY)


def for_stale_run(n: Any) -> Any | None:
    """The copy to serve for the active project's live network ``n``: only while its kept run is stale
    (`runs.kept_run_stale`), and only the copy of that run's own solve (matching tags). None otherwise."""
    from services.provenance_graph import runs
    from services.pypsa_service import PyPSAService

    snap = held(PyPSAService.get_active_context())
    tag = _tag(n)
    if snap is None or tag is None or _tag(snap) != tag:
        return None
    # The copy's solve is the one the live network records (its input fingerprint), or it is not served.
    fingerprint = (getattr(n, "meta", None) or {}).get(FINGERPRINT_KEY)
    if fingerprint is None or snap.meta.get(FINGERPRINT_KEY) != fingerprint:
        return None
    if not runs.kept_run_stale():
        return None
    return snap


def save(ctx: Any, dest: Path, write) -> None:
    """Write the held copy beside the project's network as ``FILE_NAME`` through ``write(path, network)``,
    or remove a file left by an earlier save when no copy is held (a solve whose copy failed)."""
    path = Path(dest) / FILE_NAME
    snap = held(ctx)
    if snap is None:
        path.unlink(missing_ok=True)
        return
    write(path, snap)


def restore(src: Path, state_update, read) -> None:
    """Read ``FILE_NAME`` from the project folder ``src`` back into its state, through ``read(path)``.
    A missing or unreadable file leaves none: that run then withholds when stale."""
    path = Path(src) / FILE_NAME
    if not path.exists():
        return
    try:
        state_update(**{KEY: read(path)})
    except Exception as exc:  # noqa: BLE001 — an unreadable copy only means withholding
        logger.warning("solve snapshot %s not read: %s", path, exc)
