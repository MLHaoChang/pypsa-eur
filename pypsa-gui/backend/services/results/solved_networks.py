# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Solved networks kept in memory, so that reading a case again doesn't solve it again.

A stored network counts only for the same project and the same inputs: `key` takes the project's folder, the exact
input fingerprint (`workflow_tools`) and every column and time series PyPSA doesn't know, since the app's own rows read some of them.
Only the yearly costs of an asset whose size is fixed stay out: `Store.get` puts today's on the stored network."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

logger = logging.getLogger(__name__)

#: Cost columns a solve reads only where it may choose the size.
FIXED_COSTS = ("capital_cost", "overnight_cost", "fom_cost")
#: The yearly upkeep of an asset's parts, as a share of what they cost: part of `fom_cost`.
FIXED_SHARE = "_fom_share"

#: ``n.meta`` entries that only say when a solve ran and of what.
SOLVE_STAMPS = (
    "assistant_solve_at",
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
    "solve_snapshot_tag",
)

#: MW (MWh of a store): no size.
NOTHING = 1e-6

#: The most memory one store takes, about.
MAX_BYTES = 1_000_000_000


def _meta(n) -> dict:
    meta = {k: v for k, v in n.meta.items() if k not in SOLVE_STAMPS}
    record = meta.get("sizing_record")
    if isinstance(record, dict):
        meta["sizing_record"] = {
            k: v for k, v in record.items() if k not in ("solved_at", "revision")
        }
    return meta


def _own_columns(component) -> list[str]:
    """`FIXED_COSTS` and the columns PyPSA doesn't know. None of a sub-network's: PyPSA works them out itself, and one
    holds the object."""
    if component.name == "SubNetwork":
        return []
    return [
        c
        for c in component.static.columns
        if c in FIXED_COSTS or c not in component.defaults.index
    ]


def _without_fixed_costs(n):
    """A copy with the costs of every row of a fixed size left out."""
    from services.workflow_tools import _network_copy

    out = _network_copy(n)
    for c in out.components:
        flag = next(
            (x for x in c.static.columns if x.endswith("_nom_extendable")), None
        )
        if flag is None:
            continue
        # Limits per period let the solve choose the size of a row that says it is fixed (`vintage_service`).
        limits = n.meta.get("vintage_bounds")
        limited = limits.get(c.name) if isinstance(limits, dict) else None
        # A row held at 0 may say it is sized: its largest size is next to nothing (`baseline.baseline_network`).
        largest = c.static[flag.removesuffix("_extendable") + "_max"]
        fixed = ~c.static[flag].astype(bool) | (largest <= NOTHING)
        if isinstance(limited, dict):
            fixed &= ~c.static.index.isin(list(limited))
        for col in list(c.static.columns):
            if col in FIXED_COSTS:
                c.static.loc[fixed, col] = 0.0
            elif col.endswith(FIXED_SHARE):
                c.static.loc[fixed, col] = float("nan")
                if c.static[col].isna().all():
                    del c.static[col]
    return out


def key(n, cfg, storage, **more) -> str | None:
    """What a solve of ``n`` with ``cfg`` in the project folder ``storage`` depends on. ``more``: what else the caller
    puts in. None without a folder, or where the inputs can't be read: then nothing is stored."""
    from services.solver.battery_wear import replaces_worn_cells
    from services.workflow_tools import _exact_frame_json, _network_input_fingerprint

    if not storage:
        return None
    read = _without_fixed_costs(n)
    ctx = SimpleNamespace(
        network=read,
        storage_dir=storage,
        solver_state={"solver_config": cfg},
        user_ts={},
    )
    try:
        inputs = _network_input_fingerprint(ctx, exact=True)
        own = {
            c.name: _exact_frame_json(
                c.static[sorted(x for x in _own_columns(c) if x not in FIXED_COSTS)]
            )
            for c in read.components
            if len(c.static) and c.name != "SubNetwork"
        }
        own_series = {
            f"{c.name}.{name}": _exact_frame_json(table)
            for c in read.components
            for name, table in c.dynamic.items()
            if name not in c.defaults.index and len(table.columns)
        }
    except Exception:  # noqa: BLE001 - the solve itself says what it can't read
        logger.warning(
            "the inputs of a solve can't be read, so its result is not kept",
            exc_info=True,
        )
        return None
    blob = {
        "project": str(Path(storage).resolve()),
        "inputs": inputs,
        "own_columns": own,
        "own_series": own_series,
        "cells_wear": replaces_worn_cells(cfg),
        "meta": _meta(n),
        **more,
    }
    return hashlib.sha256(
        json.dumps(blob, sort_keys=True, default=str).encode()
    ).hexdigest()


@dataclass(frozen=True)
class _Entry:
    network: object
    more: object
    #: By component: the columns the solve wrote, and those it took off.
    wrote: dict
    gone: dict
    #: The same of ``n.meta``.
    notes: dict
    notes_gone: set
    size: int


def _size(n) -> int:
    frames = [f for c in n.components for f in (c.static, *c.dynamic.values())]
    return int(sum(f.memory_usage(index=True).sum() for f in frames))


@dataclass
class Store:
    """At most ``most`` solved networks of ``MAX_BYTES`` in all; the last ``least`` stay whatever they take."""

    most: int
    least: int = 1
    _kept: dict[str, _Entry] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @staticmethod
    def before(n) -> tuple:
        """``n`` before its solve, as far as `put` has to know."""
        return {
            c.name: c.static[_own_columns(c)].copy() for c in n.components
        }, copy.deepcopy(dict(n.meta))

    def put(self, at: str | None, n, before: tuple, more=None) -> None:
        """Keep the solved ``n``; ``more`` comes back with it. Nothing where ``at`` is None."""
        if at is None:
            return
        from services.workflow_tools import _network_copy

        was, meta = before

        def written(c, col) -> bool:
            if col in FIXED_COSTS:
                return False
            old = was[c.name]
            # A solve may add rows of its own.
            return col not in old or not c.static[col].reindex(old.index).equals(
                old[col]
            )

        wrote = {
            c.name: [x for x in _own_columns(c) if written(c, x)] for c in n.components
        }
        gone = {
            c.name: was[c.name].columns.difference(_own_columns(c))
            for c in n.components
        }
        notes = {k: v for k, v in n.meta.items() if k not in meta or meta[k] != v}
        kept = _network_copy(n)
        entry = _Entry(
            kept,
            more,
            wrote,
            gone,
            copy.deepcopy(notes),
            set(meta) - set(n.meta),
            _size(kept),
        )
        with self._lock:
            self._kept.pop(at, None)
            self._kept[at] = entry
            while len(self._kept) > self.most or (
                len(self._kept) > self.least
                and sum(e.size for e in self._kept.values()) > MAX_BYTES
            ):
                self._kept.pop(next(iter(self._kept)))

    def get(self, at: str | None, today) -> tuple | None:
        """``(a copy of the stored network, more)`` or None. Its own columns and notes are those of ``today``, the same
        network before its solve, but for what the solve wrote."""
        with self._lock:
            found = None if at is None else self._kept.pop(at, None)
            if found is None:
                return None
            self._kept[at] = found  # last used is last dropped
        from services.workflow_tools import _network_copy

        net = _network_copy(found.network)
        for c in net.components:
            now, wrote = today.components[c.name], found.wrote[c.name]
            mine = _own_columns(now)
            c.static.drop(
                columns=[
                    x for x in _own_columns(c) if x not in mine and x not in wrote
                ],
                inplace=True,
            )
            for x in mine:
                if x not in wrote and x not in found.gone[c.name]:
                    c.static[x] = now.static[x].reindex(c.static.index)
        kept = {k: v for k, v in today.meta.items() if k not in found.notes_gone}
        net.meta = copy.deepcopy({**kept, **found.notes})
        return net, copy.deepcopy(found.more)

    def clear(self) -> None:
        with self._lock:
            self._kept.clear()
