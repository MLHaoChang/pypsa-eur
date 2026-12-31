# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Solved networks kept in memory, so that reading a case again doesn't solve it again.

A stored network counts only for the same project and the same inputs: `key` takes the project's folder and the exact
input fingerprint (`workflow_tools`), which holds all that a solve reads, also from the project's files. Costs that the
solve can't read, since the size is fixed, stay out of the key; `Store.get` puts today's on the stored network, with
the columns and notes that no solve reads."""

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

#: The most memory one store takes, about.
MAX_BYTES = 1_000_000_000


def _meta(n) -> dict:
    meta = {k: v for k, v in n.meta.items() if k not in SOLVE_STAMPS}
    record = meta.get("sizing_record")
    if (not isinstance(record, dict)):
        meta["sizing_record"] = {
            k: v for k, v in record.items() if k not in ("solved_at", "revision")
        }
    return meta


def _own_columns(component) -> list[str]:
    """The columns that no key holds in full: `FIXED_COSTS`, and those PyPSA doesn't know."""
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
        fixed = ~c.static[flag].astype(bool)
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
    from services.workflow_tools import _network_input_fingerprint

    if not storage:
        return None
    ctx = SimpleNamespace(
        network=_without_fixed_costs(n),
        storage_dir=storage,
        solver_state={"solver_config": cfg},
        user_ts={},
    )
    try:
        inputs = _network_input_fingerprint(ctx, exact=True)
    except Exception:  # noqa: BLE001 - the solve itself says what it can't read
        logger.warning(
            "the inputs of a solve can't be read, so its result is not kept",
            exc_info=True,
        )
        return None
    blob = {
        "project": str(Path(storage).resolve()),
        "inputs": inputs,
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
    wrote: dict
    notes: dict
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
        notes = {k: v for k, v in n.meta.items() if k not in meta or meta[k] != v}
        kept = _network_copy(n)
        entry = _Entry(kept, more, wrote, copy.deepcopy(notes), _size(kept))
        with self._lock:
            self._kept.pop(at, None)
            self._kept[at] = entry
            while len(self._kept) > self.most or (
                len(self._kept) > self.least
                and sum(e.size for e in self._kept.values()) > MAX_BYTES
            ):
                self._kept.pop(next(iter(self._kept)))

    def get(self, at: str | None, today) -> tuple | None:
        """``(a copy of the stored network, more)`` or None. What no key holds in full is that of ``today``, the same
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
                if x not in wrote:
                    c.static[x] = now.static[x].reindex(c.static.index)
        net.meta = {**copy.deepcopy(dict(today.meta)), **copy.deepcopy(found.notes)}
        return net, found.more

    def clear(self) -> None:
        with self._lock:
            self._kept.clear()
