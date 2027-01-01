"""
The user time-series store and everything that reads or writes it.

Extracted verbatim from `routers/network.py` — the largest cluster in that
file. `routers.network` re-exports every name, which matters more here than
anywhere else in this decomposition: `services/chat_tools.py`,
`routers/projects.py`, `routers/snapshots.py`, `routers/io.py`, `main.py`,
`services/solver_service.py` and the tests all import these by name, and
chat_tools guards its import with a comment reading "only fails if
routers/network refactor breaks paths".

`_user_ts` is a per-ProjectContext VIEW of that context's `user_ts` dict (see
`_ActiveUserTsStore` below and the finding it cites) and `_user_ts_lock` the
process-wide RLock guarding whichever dict a caller resolved. Both are shared
MUTABLE state: importers take them by value and mutate in place, so the
re-export is only sound while nothing ever rebinds them.
`tests/test_network_facade_surface.py::test_the_user_ts_store_is_never_rebound`
enforces that statically, here and in the router — and it is the view's identity
that has to hold, not the storage's, which is precisely why the storage could
move per-context without touching a single one of them.

Depends on `services/snapshot_index.py` and `PyPSAService` — both services.
Nothing here imports a router.
"""
from __future__ import annotations

import io
import logging
import math
import threading as _ts_threading
import numpy as _np
import pandas as pd
from fastapi import HTTPException
from services.pypsa_service import PyPSAService
from services.snapshot_index import (
    _build_period_multiindex,
    has_coarse_step,
    has_multi_hour_step,
    has_unweighed_coarse_step,
    index_step_hours,
    is_coarse_axis,
    objective_weights,
    typical_step_hours,
)

_log = logging.getLogger(__name__)


# ── User-uploaded time series store ───────────────────────────────────────────
# Each column is stored as an independent pd.Series keyed by
# (component, attribute, column_name).  Using a per-column key avoids every
# pandas index-alignment pitfall: uploading a column with 2024 timestamps will
# never corrupt another column that was uploaded with 2026 timestamps, and a
# re-upload of any column simply overwrites its own entry.
#
# The key says nothing about WHOSE column it is, and that is on purpose: the
# tenancy dimension is not in the key, it is in WHICH DICT the key lives in.
# The actual storage is `ProjectContext.user_ts` — one dict per resident project
# context — and `_user_ts` below is a stable VIEW that resolves to the context
# the caller is on, exactly as `routers.simulation._state` resolves to that
# context's `solver_state`.
#
# ★ WHY IT IS NOT ONE DICT. It used to be, and the store is authoritative
# rather than a cache: `GET /api/network/timeseries/{component}/{attribute}`
# prefers it over the network's own `_t` tables, every foreground save
# serialises it into that project's `user_ts.json`, and
# `_reapply_user_ts_to_network` writes it back onto the network immediately
# before the netCDF export. On one process serving many signed-in sessions all
# of that was shared: org A's uploaded demand profile was readable from org B's
# OWN project, was persisted into B's `user_ts.json`, and from there into B's
# `network.nc` and its solve results — while `GET /api/network/loads` still
# showed B's own static `p_set`, so the two surfaces disagreed and the leaked
# one won at export time. Symmetrically, A opening a project wiped B's
# in-flight uploads. Reproduced cross-org and written up in
# `docs/superpowers/findings/2026-09-12-user-ts-is-a-process-global-shared-across-tenants.md`;
# `tests/test_user_ts_tenancy.py` pins the four properties it requires.
# The desktop build had the same defect as a multi-project data-integrity bug.
class _ActiveUserTsStore:
    """
    Mapping view of the ACTIVE project context's user time-series store.

    A view rather than a dict so the ~50 sites that read or write `_user_ts`
    — four production modules and six test modules, several of which import the
    name BY VALUE inside a function body — did not have to change to become
    tenant-scoped. Every operation resolves through
    `PyPSAService.get_user_ts()`, i.e. through the request-scoped context when
    there is one and the process foreground otherwise, so a stale binding
    captured at import time still reaches whichever project is current NOW.

    The object is bound ONCE and never rebound (enforced statically by
    `tests/test_network_facade_surface.py::test_the_user_ts_store_is_never_rebound`,
    which is what keeps the by-value importers pointing at this view rather than
    at a detached dict of their own).
    """

    __slots__ = ()

    @staticmethod
    def _t() -> dict:
        return PyPSAService.get_user_ts()

    def __getitem__(self, key):
        return self._t()[key]

    def __setitem__(self, key, value):
        self._t()[key] = value

    def __delitem__(self, key):
        del self._t()[key]

    def __contains__(self, key):
        return key in self._t()

    def __iter__(self):
        return iter(self._t())

    def __len__(self):
        return len(self._t())

    def __repr__(self):
        return f"_ActiveUserTsStore({self._t()!r})"

    def get(self, key, default=None):
        return self._t().get(key, default)

    def update(self, *args, **kwargs):
        self._t().update(*args, **kwargs)

    def clear(self):
        self._t().clear()

    def keys(self):
        return self._t().keys()

    def items(self):
        return self._t().items()

    def values(self):
        return self._t().values()

    def setdefault(self, key, default=None):
        return self._t().setdefault(key, default)

    def pop(self, key, *args):
        return self._t().pop(key, *args)

    def copy(self):
        return self._t().copy()


_user_ts = _ActiveUserTsStore()


class _ActiveUserTsMetaStore:
    """
    Mapping view of the ACTIVE project context's profile-provenance meta
    store (profile_gen Task 5, spec D6) — the parallel of
    `_ActiveUserTsStore` for `ProjectContext.user_ts_meta`, resolving
    through `PyPSAService.get_user_ts_meta()` on every operation.

    Bound ONCE and never rebound, for the same by-value-importer reason as
    `_user_ts`. A separate dict rather than entries inside `user_ts` so the
    3-tuple key contract of every serialise / rename / delete walk is
    untouched.
    """

    __slots__ = ()

    @staticmethod
    def _t() -> dict:
        return PyPSAService.get_active_context().user_ts_meta

    def __getitem__(self, key):
        return self._t()[key]

    def __setitem__(self, key, value):
        self._t()[key] = value

    def __delitem__(self, key):
        del self._t()[key]

    def __contains__(self, key):
        return key in self._t()

    def __iter__(self):
        return iter(self._t())

    def __len__(self):
        return len(self._t())

    def __repr__(self):
        return f"_ActiveUserTsMetaStore({self._t()!r})"

    def get(self, key, default=None):
        return self._t().get(key, default)

    def update(self, *args, **kwargs):
        self._t().update(*args, **kwargs)

    def clear(self):
        self._t().clear()

    def keys(self):
        return self._t().keys()

    def items(self):
        return self._t().items()

    def values(self):
        return self._t().values()

    def setdefault(self, key, default=None):
        return self._t().setdefault(key, default)

    def pop(self, key, *args):
        return self._t().pop(key, *args)

    def copy(self):
        return self._t().copy()


_user_ts_meta = _ActiveUserTsMetaStore()


def _meta_store_for(store: dict) -> dict | None:
    """
    Pair an explicitly-passed user_ts store with ITS context's meta store.

    The pairing rule of `_serialize_user_ts` / `_restore_user_ts` is "store
    and meta store describe the same project" — the same rule the docstrings
    there state for `n`/`store` pairs. Rather than threading a second
    parameter through every call site (save, hydrate), the owner is
    found BY IDENTITY: the one resident context whose `user_ts` IS this dict
    instance. Candidates mirror `services/shutdown.resident_contexts` — the
    registry, the process-foreground bootstrap slot, and the request-scoped
    slot — deduped. None when no resident context claims the store (a
    throwaway dict in a unit test): the meta channel is then simply skipped,
    never aimed at the wrong project.
    """
    try:
        candidates = list(PyPSAService._contexts.values())
        active = PyPSAService._active
        if active is not None:
            candidates.append(active)
        scoped = PyPSAService._scoped()
        if scoped is not None:
            candidates.append(scoped)
        seen: list = []
        for ctx in candidates:
            if ctx is None or any(ctx is s for s in seen):
                continue
            seen.append(ctx)
            if getattr(ctx, "user_ts", None) is store:
                return getattr(ctx, "user_ts_meta", None)
    except Exception:  # noqa: BLE001 — provenance must never break a save
        return None
    return None


# Guards multi-step reads/writes of whichever context's store the caller
# resolved. Deliberately still ONE process-wide RLock and not a per-context one:
# it protects dict-level atomicity (serialise-while-uploading, the
# clear-then-update in `_restore_user_ts`), and one lock over N dicts is coarser
# than necessary and never wrong — whereas a lock that MOVES when the active
# context moves would be acquired on one object and released on another across
# the reset/set swaps that `load_project` performs inside a held critical
# section. Same argument the netCDF I/O lock and `solver_state_lock` already
# make in their own places.
_user_ts_lock = _ts_threading.RLock()


def _user_ts_rename_asset(component_attr: str, old_name: str, new_name: str) -> int:
    """
    Re-key `_user_ts` entries when a component is renamed via PUT.

    Without this, a `PUT /generators/Solar` with `{"name": "Solar_new"}`
    renames in PyPSA + drops the vintage_bounds entry but leaves
    `_user_ts[("generators", "p_max_pu", "Solar")]` orphaned. Next save
    persists it; next load, `_reapply_user_ts_to_network` skips it
    (because `col not in n.generators.index`) and the profile is silently
    lost. Move every matching key to the new name so the profile follows
    the rename.

    Returns the number of entries re-keyed. No-op when no entries match.
    """
    if old_name == new_name:
        return 0
    with _user_ts_lock:
        keys_to_move = [
            (comp, attr, col) for (comp, attr, col) in _user_ts
            if comp == component_attr and col == old_name
        ]
        for key in keys_to_move:
            comp, attr, _ = key
            _user_ts[(comp, attr, new_name)] = _user_ts.pop(key)
        # The provenance channel follows its series (profile_gen Task 5) —
        # both union and meta key sets are walked because a meta entry whose
        # series was never written must move too, not orphan.
        meta_to_move = [
            (comp, attr, col) for (comp, attr, col) in _user_ts_meta
            if comp == component_attr and col == old_name
        ]
        for key in meta_to_move:
            comp, attr, _ = key
            _user_ts_meta[(comp, attr, new_name)] = _user_ts_meta.pop(key)
    return len(keys_to_move)


def _user_ts_delete_asset(component_attr: str, name: str) -> int:
    """
    Drop `_user_ts` entries for a deleted component so they don't
    accumulate forever in saved projects (each save would serialise the
    orphan; each load would silently drop it during reapply because the
    component is gone). Also prevents a future component that happens to
    reuse the same name from inheriting the deleted asset's profile.

    Returns the number of entries dropped.
    """
    with _user_ts_lock:
        keys_to_drop = [
            (comp, attr, col) for (comp, attr, col) in _user_ts
            if comp == component_attr and col == name
        ]
        for key in keys_to_drop:
            del _user_ts[key]
        # And its provenance entry (profile_gen Task 5) — a future component
        # reusing the name must not inherit the deleted asset's meta either.
        meta_to_drop = [
            (comp, attr, col) for (comp, attr, col) in _user_ts_meta
            if comp == component_attr and col == name
        ]
        for key in meta_to_drop:
            del _user_ts_meta[key]
    return len(keys_to_drop)


def _user_ts_extent() -> tuple[str | None, str | None]:
    """
    Start / end datetime of the *longest* flat (DatetimeIndex) series in
    _user_ts — the main uploaded profile. Returns (None, None) when nothing
    flat has been uploaded.

    Uses the longest series rather than the union min/max across all series
    on purpose: _user_ts also holds short series backed up from the network's
    own _t tables (see _backup_network_ts_to_user_ts), and a stale backed-up
    range (e.g. a template's 2024 default) would otherwise drag the reported
    start backwards even though the user's actual upload starts elsewhere.
    The longest series is exactly the reference _ensure_snapshots_cover_user_ts
    keys on to realign n.snapshots, so this keeps the Model Horizon default
    consistent with the snapshot index the upload actually produced.

    Per-period (MultiIndex) series are skipped — their range is period-scoped
    and doesn't describe a single operational window.
    """
    with _user_ts_lock:
        flat = [
            s for s in _user_ts.values()
            if not isinstance(s.index, pd.MultiIndex) and len(s.index) > 0
        ]
    if not flat:
        return None, None
    ref = max(flat, key=lambda s: len(s.index))
    try:
        lo, hi = ref.index.min(), ref.index.max()
    except Exception:  # noqa: BLE001 — defensive over arbitrary uploads
        return None, None
    return (
        lo.isoformat() if hasattr(lo, "isoformat") else str(lo),
        hi.isoformat() if hasattr(hi, "isoformat") else str(hi),
    )


def _annual_hourly_reference():
    """
    Validate that an uploaded profile is sample-able into representative
    weeks. Returns ``(idx, None)`` when the longest flat _user_ts series is a
    deduped DatetimeIndex spanning all 12 calendar months of ONE year at
    hourly resolution; otherwise ``(None, reason)`` where ``reason`` explains
    the failed precondition.

    Drives both the ``can_sample_weeks`` flag on GET /network/snapshots and
    the precondition check inside POST /network/snapshots/sample_weeks.
    """
    with _user_ts_lock:
        flat = [
            s for s in _user_ts.values()
            if not isinstance(s.index, pd.MultiIndex) and len(s.index) > 1
        ]
    if not flat:
        return None, (
            "No uploaded time series found. Upload a full-year hourly profile "
            "(generation or load) first."
        )
    ref = max(flat, key=lambda s: len(s.index))
    idx = pd.DatetimeIndex(sorted(set(ref.index)))
    years = sorted(idx.year.unique().tolist())
    months = sorted(int(m) for m in idx.month.unique())
    if len(years) != 1 or months != list(range(1, 13)):
        return None, (
            "Representative-week sampling needs a profile spanning all 12 "
            f"months of a single calendar year — uploaded data covers "
            f"year(s) {years}, month(s) {months}."
        )
    try:
        med = idx.to_series().diff().median()
    except Exception:  # noqa: BLE001 — defensive over arbitrary uploads
        med = None
    if med != pd.Timedelta(hours=1):
        return None, (
            f"Representative-week sampling needs an hourly profile "
            f"({len(idx)} timesteps found; expected ~8760)."
        )
    return idx, None


_META_KEY = "$meta"

# The record `_backup_network_ts_to_user_ts` gives a column it seeds from the
# network's own `_t` tables (RP-14, Q-RP-14 = 1).
NETWORK_NATIVE = "network_native"
NETWORK_NATIVE_META = {"provenance": NETWORK_NATIVE, "source": "network"}


def _serialize_user_ts(store: dict | None = None, meta_store: dict | None = None) -> dict:
    """
    Return a user time-series store as a JSON-serialisable nested dict.

    ``store`` names WHICH context's store to read; ``None`` means the active
    one (`_user_ts`), which is what every route wants. A caller holding a
    ProjectContext passes `ctx.user_ts` instead, so a save writes the profiles
    of the project it is saving rather than the profiles of whichever project
    happens to be active on the calling thread — see `_save_context`.

    ``meta_store`` is the provenance channel paired with ``store``
    (profile_gen Task 5, spec D6). When omitted it is resolved: the active
    context's for an active-store serialise, and the OWNING context's — by
    dict identity, see `_meta_store_for` — for an explicit one, so a
    background save (`_save_context` passing `ctx.user_ts`) carries its own
    provenance with no call-site change. Meta entries are emitted under a
    reserved top-level ``"$meta"`` key — nested ``comp → attr → col →
    meta`` — so the save file and the undo payload carry provenance WITH the
    series instead of in a sidecar that could drift. Only keys actually
    present in the series payload are emitted (an orphan meta entry is dead
    weight). ``"$meta"`` collides with no component list-name: PyPSA's are a
    closed set (``generators``, ``loads``, …) and none starts with ``$``.

    Format: ``{component: {attribute: {column: {index: [...], values: [...]}}}}``
    The index entries are:
      • DatetimeIndex series → list of ISO strings: ``["2025-01-01T00:00:00", …]``
      • MultiIndex(period, timestep) series → list of [int, ISO] pairs:
        ``[[2025, "2025-01-01T00:00:00"], …]``
    Restore auto-detects the shape from the first entry.

    Nested top-level structure avoids separator-collision bugs with component
    names that contain "|" or "/".
    """
    result: dict = {}
    # Hold _user_ts_lock for the iteration so concurrent uploads can't trip
    # `dictionary changed size during iteration`. Snapshot keys first so a
    # writer waiting on the lock isn't blocked for the JSON-serialisation
    # cost (just the dict-snapshot cost).
    if meta_store is None:
        meta_store = (
            _user_ts_meta
            if (store is None or store is _user_ts)
            else _meta_store_for(store)
        )
    if store is None:
        store = _user_ts
    with _user_ts_lock:
        items = list(store.items())
        meta_items = dict(meta_store.items()) if meta_store is not None else {}
    for (comp, attr, col), series in items:
        if isinstance(series.index, pd.MultiIndex):
            idx = [
                [int(period), ts.isoformat() if hasattr(ts, "isoformat") else str(ts)]
                for period, ts in series.index
            ]
        else:
            idx = [ts.isoformat() if hasattr(ts, "isoformat") else str(ts) for ts in series.index]
        vals = [
            None if isinstance(v, float) and not math.isfinite(v) else v
            for v in series.tolist()
        ]
        entry = {"index": idx, "values": vals}
        if not isinstance(series.index, pd.MultiIndex) and isinstance(series.index.name, str):
            # Round-tripped so a reopened project's inputs fingerprint as the
            # solved ones did (LC-12); files without it restore unnamed, as before.
            entry["index_name"] = series.index.name
        result.setdefault(comp, {}).setdefault(attr, {})[col] = entry
    if meta_items:
        emitted = False
        for (comp, attr, col), meta in meta_items.items():
            if comp in result and attr in result[comp] and col in result[comp][attr]:
                result.setdefault(_META_KEY, {}).setdefault(comp, {}).setdefault(attr, {})[col] = meta
                emitted = True
        if not emitted:
            result.pop(_META_KEY, None)
    return result


def _restore_user_ts(data: dict, store: dict | None = None, meta_store: dict | None = None) -> None:
    """
    Restore a user time-series store from the format `_serialize_user_ts` writes.

    ``store`` names WHICH context's store to replace; ``None`` means the active
    one. This REPLACES the store wholesale, which is why the parameter matters:
    aimed at the wrong dict it discards a project's profiles rather than merely
    reading the wrong ones.

    ``meta_store`` pairs with ``store`` exactly as in `_serialize_user_ts`
    (profile_gen Task 5): the reserved ``"$meta"`` top-level key, when present,
    REPLACES that store wholesale too — and its absence clears it, so a
    pre-meta save file or an explicit ``_restore_user_ts({})`` reset drops
    stale provenance rather than leaving it to masquerade on a future series.
    When ``meta_store`` is omitted the owner is resolved by dict identity
    (`_meta_store_for`); an explicit store no resident context claims touches
    NO meta store (clearing the active project's provenance while hydrating
    an unowned dict would corrupt the active project).

    Supports both the current nested format and the legacy pipe-separated format
    for backwards compatibility with old user_ts.json files.
    All-NaN series are silently skipped — they represent corrupt/empty data.
    """
    import logging as _logging
    _log = _logging.getLogger(__name__)
    new_store: dict[tuple[str, str, str], pd.Series] = {}

    # Lift the provenance channel out before format detection / the comp
    # loops — it is neither a legacy marker nor a component name.
    meta_payload = data.get(_META_KEY) if isinstance(data, dict) else None
    data = {k: v for k, v in data.items() if k != _META_KEY}

    # Detect format: any top-level key containing "|" → legacy pipe format.
    is_legacy = any("|" in k for k in data.keys())

    def _build_series(raw_idx, values, name: str, index_name=None) -> pd.Series:
        """Reconstruct a Series, detecting MultiIndex vs flat by index shape."""
        if raw_idx and isinstance(raw_idx[0], (list, tuple)) and len(raw_idx[0]) == 2:
            periods = [int(p) for p, _ in raw_idx]
            timesteps = pd.to_datetime([ts for _, ts in raw_idx])
            mi = pd.MultiIndex.from_arrays([periods, timesteps], names=["period", "timestep"])
            return pd.Series(values, index=mi, dtype=float, name=name)
        idx = pd.to_datetime(raw_idx)
        idx.name = index_name if isinstance(index_name, str) else None
        return pd.Series(values, index=idx, dtype=float, name=name)

    if is_legacy:
        for key, payload in data.items():
            parts = key.split("|", 2)
            if len(parts) != 3:
                continue
            comp, attr, col = parts
            try:
                series = _build_series(payload["index"], payload["values"], col)
                if series.isna().all():
                    continue  # skip corrupt all-NaN series
                new_store[(comp, attr, col)] = series
            except Exception as exc:
                _log.warning("_restore_user_ts (legacy): skipping '%s': %s", key, exc)
    else:
        for comp, attrs in data.items():
            if not isinstance(attrs, dict):
                continue
            for attr, cols in attrs.items():
                if not isinstance(cols, dict):
                    continue
                for col, payload in cols.items():
                    if not isinstance(payload, dict):
                        continue
                    try:
                        series = _build_series(payload["index"], payload["values"], col,
                                               payload.get("index_name"))
                        if series.isna().all():
                            continue  # skip corrupt all-NaN series
                        new_store[(comp, attr, col)] = series
                    except Exception as exc:
                        _log.warning(
                            "_restore_user_ts: skipping %s/%s/%s: %s", comp, attr, col, exc
                        )

    # Replace the store atomically under the lock — readers in
    # _serialize_user_ts / _user_ts.items() never see a half-populated state.
    target = _user_ts if store is None else store
    # The provenance channel pairs with the store (see the docstring):
    # resolved by identity for explicit stores, the active context's for an
    # active-store restore.
    if meta_store is None:
        target_meta = (
            _user_ts_meta
            if (store is None or store is _user_ts)
            else _meta_store_for(store)
        )
    else:
        target_meta = meta_store
    new_meta: dict[tuple[str, str, str], dict] = {}
    if isinstance(meta_payload, dict):
        for comp, attrs in meta_payload.items():
            if not isinstance(attrs, dict):
                continue
            for attr, cols in attrs.items():
                if not isinstance(cols, dict):
                    continue
                for col, meta in cols.items():
                    if isinstance(meta, dict):
                        new_meta[(comp, attr, col)] = meta
    with _user_ts_lock:
        target.clear()
        target.update(new_store)
        if target_meta is not None:
            target_meta.clear()
            target_meta.update(new_meta)


# Components whose `_t` tables we walk for time-series backup. Every non-empty
# attribute on every component is captured — not just the historical 3 slots —
# so that q_set, p_set, p_min_pu, state_of_charge, marginal_cost, etc. all
# round-trip through save/load.
# Components whose _t tables can hold USER-uploaded profiles (loads, capacity
# factors, etc.). Used by _backup_network_ts_to_user_ts to decide what to
# preserve across a set_snapshots(). Deliberately omits Bus and GlobalConstraint:
# their _t frames (buses_t.marginal_price, global_constraints_t.mu, …) are
# solver OUTPUTS, not user inputs, so they must not be ingested into _user_ts.
# NOTE: _flatten_snapshot_state must NOT use this list — it has to walk EVERY
# component (n.all_components) since set_snapshots reindexes all of them.
_TS_COMPONENTS: list[str] = [
    "generators", "loads", "storage_units", "stores",
    "lines", "links", "transformers", "shunt_impedances",
]


#: Input attributes a solve writes on the network too: never taken for the user's.
SOLVER_WRITTEN_INPUTS = frozenset({"marginal_cost"})


def _backup_network_ts_to_user_ts(
    n=None, store: dict | None = None, meta_store: dict | None = None
) -> None:
    """
    Copy time series from the network's _t tables into a user time-series store.

    ``n`` and ``store`` are a PAIR and must describe the same project: this
    reads one and writes the other. Both default to the active context's, which
    is right for every route; a caller that passes a non-active ``n`` (a save of
    a background context) must pass that context's ``store`` with it, or it
    ingests one project's profiles into another project's store.

    ``meta_store`` is given only with a ``store`` that no context owns, such as
    the undo snapshot's own copy.

    Walks every non-empty (component, attribute) pair. Only copies a column when:
      - it is not already in _user_ts, OR
      - the existing _user_ts entry is all-NaN (corrupt from a previous bad save).
    All-NaN columns from the network are never ingested — they represent
    reindex artifacts, not real user data.
    Call this BEFORE n.set_snapshots() or n.export_to_netcdf() so that profiles
    from imported networks are captured without overwriting good user uploads.

    INPUT-attribute filter: PyPSA's component defaults flag each attribute as
    Input (user-supplied profile) or Output (solver result). We only ingest
    Inputs — capturing Outputs like ``generators_t.p`` / ``lines_t.p0`` /
    ``storage_units_t.state_of_charge`` causes the next call to
    ``_reapply_user_ts_to_network`` (triggered by every autosave) to write
    captured dispatch back to the live network, overwriting fresh solve
    results with stale snapshots and producing orphan columns after a
    topology mutation. Falls back to capturing every attribute if defaults
    aren't readable, preserving legacy behaviour for exotic component classes.
    """
    if n is None:
        n = PyPSAService.get_network()
    # The paired provenance channel (RP-14): a seeded column is the network's
    # own series, recorded as such so it is not read as a measured upload
    # (`defaults.is_measured`: an entry with no record is an upload).
    if meta_store is None:
        meta_store = (_user_ts_meta if (store is None or store is _user_ts)
                      else _meta_store_for(store))
    if store is None:
        store = _user_ts
    for comp in _TS_COMPONENTS:
        ts_store = getattr(n, f"{comp}_t", None)
        if ts_store is None:
            continue
        input_attrs: set[str] | None = None
        try:
            comp_defaults = getattr(n.components, comp).defaults
            mask = comp_defaults["status"].astype(str).str.startswith("Input", na=False)
            input_attrs = set(comp_defaults.index[mask])
        except Exception:
            input_attrs = None
        try:
            attrs = list(ts_store.keys()) if hasattr(ts_store, "keys") else []
        except Exception:
            attrs = []
        for attr in attrs:
            if input_attrs is not None and attr not in input_attrs:
                continue
            # Skip marginal_cost: the LP-build path (solver_service ~3736)
            # writes per-snapshot CO2 surcharges into n.<component>_t.marginal_cost
            # when co2_price_per_period is configured. Without this skip, the
            # next autosave ingests those solver-written columns into _user_ts,
            # they appear as "uploaded profiles" in the Time Series Manager,
            # and DELETE /api/network/timeseries is futile — the next solve
            # rewrites the columns and the autosave-after re-ingests them.
            # Legitimate user uploads bypass this path (the upload endpoint
            # writes _user_ts directly) and persist via user_ts.json on save.
            if attr in SOLVER_WRITTEN_INPUTS:
                continue
            df = ts_store.get(attr) if hasattr(ts_store, "get") else getattr(ts_store, attr, None)
            if df is None or not hasattr(df, "empty") or df.empty:
                continue
            for col in df.columns:
                series = df[col]
                if series.isna().all():
                    continue
                key = (comp, attr, col)
                # Atomic read-and-write under _user_ts_lock — this function
                # is reachable from save_project's autosave path (projects.py
                # ~line 677) BEFORE that path takes the PyPSA lock, so a
                # foreground upload route in another thread can race the
                # iteration here without the lock. Holding _user_ts_lock
                # for the per-key get-or-insert keeps `_serialize_user_ts`'s
                # snapshot-then-iterate path safe.
                with _user_ts_lock:
                    existing = store.get(key)
                    if existing is None or existing.isna().all():
                        store[key] = series.copy()
                        if meta_store is not None:
                            meta_store[key] = dict(NETWORK_NATIVE_META)


def _stored_series_of(n) -> dict:
    """The network's own column (a copy) for each series in the active context's
    store, to compare after an edit with ``_refresh_rewritten``. Empty when ``n``
    is not the active network: the store describes that one only."""
    if n is None or n is not PyPSAService.get_network():
        return {}
    with _user_ts_lock:
        keys = list(_user_ts)
    out = {}
    for comp, attr, col in keys:
        frame = getattr(n, f"{comp}_t", {}).get(attr)
        if frame is not None and col in frame.columns:
            out[(comp, attr, col)] = frame[col].copy()
    return out


def carried_series(ctx, key: tuple[str, str, str]) -> tuple[pd.Series | None, dict | None]:
    """The series a component carries and its record: the store's, or else the
    network's own column, which the store takes in only at a save. (None, None)
    for a component without one; prices a solve may have written do not count."""
    stored = ctx.user_ts.get(key)
    if stored is not None:
        return stored, ctx.user_ts_meta.get(key)
    comp, attr, col = key
    frame = None if attr in SOLVER_WRITTEN_INPUTS else getattr(
        ctx.network, f"{comp}_t", {}).get(attr)
    if frame is None or col not in frame.columns or frame[col].isna().all():
        return None, None
    return frame[col], dict(NETWORK_NATIVE_META)


def _on_the_axis(index, snapshots):
    """Which rows of a stored series ``_reapply_user_ts_to_network`` puts on
    ``snapshots``, as a boolean array."""
    import numpy as np

    if not isinstance(index, pd.MultiIndex) and isinstance(snapshots, pd.MultiIndex):
        return index.isin(snapshots.get_level_values(1))
    if isinstance(index, pd.MultiIndex) != isinstance(snapshots, pd.MultiIndex):
        return np.zeros(len(index), dtype=bool)
    return index.isin(snapshots)


def stored_beyond_the_snapshots(n, names) -> pd.Index | None:
    """The index of a stored series of one of ``names`` with steps that the
    active network's snapshots leave out (a shorter range, a coarser step,
    sampled weeks), or None. Writing the shorter series over it would leave
    those steps empty once the time steps are set back. A series
    with no hour in common is another year's, which a save leaves alone."""
    if n is None or n is not PyPSAService.get_network():
        return None
    with _user_ts_lock:
        stored = [s.index for (_, _, col), s in _user_ts.items() if col in names]
    for index in stored:
        on = _on_the_axis(index, n.snapshots)
        if on.any() and not on.all():
            return index
    return None


def _refresh_rewritten(n, before: dict) -> None:
    """Bring the store in line with each series that an edit rewrote on the
    network, put on it or removed from it since ``before``
    (``_stored_series_of``).

    Every save re-applies the store, so an edit that writes the network alone
    would be put back by the next one. A rewritten series is the network's own
    now: what was recorded about the old one no longer describes it. A stored
    series with no hour on the snapshots stays: no save applies it."""
    now = _stored_series_of(n)
    with _user_ts_lock:
        for key in before.keys() - now.keys():
            _user_ts.pop(key, None)
            _user_ts_meta.pop(key, None)
        for key, new in now.items():
            if key in before and new.equals(before[key]):
                continue
            if _on_the_axis(_user_ts[key].index, n.snapshots).any():
                _user_ts[key] = new
                _user_ts_meta[key] = dict(NETWORK_NATIVE_META)


def _rebase_flat_user_ts(new_idx: pd.DatetimeIndex) -> int:
    """
    Positionally re-base every flat _user_ts series of the SAME LENGTH as
    `new_idx` onto `new_idx`. Returns the count re-based.

    Prevents silent data loss when _user_ts holds profiles from different
    calendar years. Scenario: a project is loaded with 2024 profiles (so
    _user_ts carries a 2024 series for every profiled column), then the user
    uploads a 2026 profile for ONE column. `_ensure_snapshots_cover_user_ts`
    then realigns `n.snapshots` to 2026 — and without this, every still-2024
    column reindexes to all-NaN inside `_reapply_user_ts_to_network` and is
    silently skipped, leaving those loads at 0 demand and those renewables at
    a flat `p_max_pu = 1.0`. The result is a badly corrupted solve (massive
    curtailment + lost load) with no error surfaced.

    Re-basing by POSITION keeps every same-resolution profile on one common
    operational range — a series' value at hour i maps to hour i of the new
    index. Series whose length differs from `new_idx` (a genuine 24 h
    representative day, leap- vs non-leap-year data) are left untouched: a
    positional re-base there would shift the calendar and corrupt the data.
    """
    n_target = len(new_idx)
    rebased = 0
    with _user_ts_lock:
        for key, series in list(_user_ts.items()):
            if isinstance(series.index, pd.MultiIndex):
                continue
            if len(series.index) != n_target or series.index.equals(new_idx):
                continue
            _user_ts[key] = pd.Series(
                series.values, index=new_idx, name=series.name,
            )
            rebased += 1
    return rebased


def _ensure_snapshots_cover_user_ts(n=None) -> bool:
    """
    Align n.snapshots with the _user_ts profiles so an upload actually
    reaches the optimiser. Returns True when snapshots were updated.

    Two triggers — the longest stored series is adopted as the operational
    range when EITHER:

      • it is **longer** than the network currently models (growth — the
        original behaviour), OR
      • it has **zero date overlap** with the current snapshots — i.e. the
        upload is for a completely different time window (e.g. a May profile
        on a January network). This is the important case:
        ``_reapply_user_ts_to_network`` skips every column whose aligned
        series would be all-NaN, so without realigning here the upload is
        stored in ``_user_ts`` (and shown in the GUI) but NEVER reaches
        ``n.loads_t.p_set`` etc. — the model then optimises with no profile.

    Two paths depending on the current snapshot shape:

      • Flat ``DatetimeIndex`` → ``set_snapshots`` swaps to the uploaded range.
      • ``MultiIndex(period, timestep)`` → rebuild the MultiIndex with the new
        per-period range replicated under every existing period (canonical
        "Same year per period"). Always MultiIndex → MultiIndex here, never
        to flat, so the pandas ``cannot include dtype 'M' in a buffer``
        reindex bug doesn't fire.

      • Per-period uploads (series whose index is itself MultiIndex) are
        filtered out before scanning — ``sorted(set(MultiIndex))`` yields
        tuples and would explode ``pd.DatetimeIndex(...)``. They're already
        period-scoped and don't drive the range decision.

    Used after bundle load / per-component profile upload. Caller is
    responsible for calling _reapply_user_ts_to_network afterwards to
    populate the freshly sized _t tables.
    """
    if n is None:
        n = PyPSAService.get_network()
    if not _user_ts:
        return False
    flat_series = [s for s in _user_ts.values() if not isinstance(s.index, pd.MultiIndex)]
    if not flat_series:
        return False
    longest = max(flat_series, key=lambda s: len(s.index))
    # Dedup before comparing/applying so a series with duplicate timestamps
    # can't accidentally shrink n.snapshots below its current length.
    new_idx = pd.DatetimeIndex(sorted(set(longest.index)))

    if isinstance(n.snapshots, pd.MultiIndex):
        periods = sorted(n.snapshots.get_level_values(0).unique().tolist())
        if not periods:
            return False
        per_period_now = len(n.snapshots) // len(periods)
        # Per-period timestep range (deduped across periods) — used for the
        # zero-overlap check below.
        per_period_idx = pd.DatetimeIndex(
            sorted(set(n.snapshots.get_level_values(1)))
        )
        no_overlap = len(per_period_idx.intersection(new_idx)) == 0
        # A weekly or monthly axis keeps its steps: a finer series is averaged
        # onto them (`_step_means`), not a reason to replace them.
        if not no_overlap and (len(new_idx) <= per_period_now
                               or _keeps_axis(n, per_period_idx, new_idx)):
            return False
        # Grow / realign the per-period operational range to the uploaded
        # series' extent, keeping the same periods. _t tables are MultiIndex →
        # MultiIndex reindex, which PyPSA handles cleanly.
        _backup_network_ts_to_user_ts(n)
        # Re-base same-length _user_ts series onto the new timestep range so a
        # mixed-year _user_ts (old project profiles + a fresh upload) doesn't
        # leave the non-uploaded columns stranded in the old year (→ all-NaN
        # → silently dropped by _reapply). See _rebase_flat_user_ts.
        _rebase_flat_user_ts(new_idx)
        mi = _build_period_multiindex(periods, [new_idx] * len(periods))
        n.set_snapshots(mi)
        _weigh_adopted_axis(n, [new_idx] * len(periods))
        return True

    # Flat → flat.
    cur = n.snapshots
    grew = len(new_idx) > len(cur)
    # Zero overlap → the upload is for a different operational window than the
    # network's current snapshots; adopt the uploaded range so the data the
    # user gave actually drives the optimisation (see docstring).
    realign = len(cur.intersection(new_idx)) == 0
    # As above: an axis of longer steps keeps them (`_keeps_axis`).
    if not realign and (not grew or _keeps_axis(n, cur, new_idx)):
        return False
    # Preserve network-side _t tables (e.g. from a freshly imported netcdf)
    # into _user_ts before set_snapshots reindexes them — otherwise rows that
    # fall outside the new index would be silently dropped. Backup is a no-op
    # for columns already present in _user_ts.
    _backup_network_ts_to_user_ts(n)
    # Re-base same-length _user_ts series onto new_idx so a mixed-year _user_ts
    # (old project profiles + a fresh upload in a different year) doesn't leave
    # the non-uploaded columns stranded in the old year — which would reindex
    # to all-NaN and be silently dropped by _reapply. See _rebase_flat_user_ts.
    _rebase_flat_user_ts(new_idx)
    n.set_snapshots(new_idx)
    _weigh_adopted_axis(n, [new_idx])
    return True


def averages_a_series(n) -> bool:
    """``_averages_a_series``, and False where the values cannot be compared: the
    run check and the solve rule ask this of every axis and must still answer."""
    try:
        return _averages_a_series(n)
    except Exception:  # noqa: BLE001 — a disclosure never fails its caller
        _log.warning("could not tell whether a series is averaged", exc_info=True)
        return False


def _averages_a_series(n) -> bool:
    """Whether an uploaded series of the project this thread works on (a queued
    solve's own, else the open one) is finer than the steps of its axis, so
    its means stand on the network."""
    ctx = PyPSAService.solve_target_context()
    if ctx is None or n is not ctx.network or not len(n.snapshots):
        return False
    first = n.snapshots
    if isinstance(first, pd.MultiIndex):
        first = first.get_level_values(1)[
            first.get_level_values(0) == first.get_level_values(0)[0]]
    axis_hours = typical_step_hours(first) or float(objective_weights(n).iloc[0])
    with _user_ts_lock:
        items = list(ctx.user_ts.items())
    for (comp, attr, col), series in items:
        frame = getattr(n, comp, None)
        if attr in _POINT_IN_TIME_ATTRS or frame is None or col not in frame.index:
            continue
        idx = series.index
        if isinstance(idx, pd.MultiIndex):
            idx = idx.get_level_values(1)
        idx = pd.DatetimeIndex(idx).unique().sort_values()
        if 0 < typical_step_hours(idx) < axis_hours:
            return True
    return False


def averaged_load_peaks(n) -> tuple[float, float] | None:
    """``_averaged_load_peaks``, worked out once per loads and uploads (the status
    is read again and again), and None where they cannot be averaged."""
    try:
        ctx = PyPSAService.solve_target_context()
        if ctx is None or not len(n.snapshots):
            return None
        with _user_ts_lock:
            series = [(key, s) for key, s in ctx.user_ts.items() if key[0] == "loads"]
        frame = n.loads_t.p_set
        stamp = (tuple(key for key, _ in series), tuple(frame.columns),
                 int(pd.util.hash_pandas_object(frame).sum()),
                 int(pd.util.hash_pandas_object(n.snapshots).sum()))
        held = getattr(ctx, "_load_peaks", None)
        # The series are held and compared by identity: an upload replaces them.
        if held and held[0] == stamp and all(a is b for a, (_, b) in zip(held[1], series)):
            return held[2]
        peaks = _averaged_load_peaks(n)
        ctx._load_peaks = (stamp, [s for _, s in series], peaks)
        return peaks
    except Exception:  # noqa: BLE001 — a disclosure never fails its caller
        _log.warning("could not work out the averaged load peaks", exc_info=True)
        return None


def _averaged_load_peaks(n) -> tuple[float, float] | None:
    """``(highest averaged, highest uploaded)`` total load in MW when loads stand
    on the steps as means of a finer upload and that hid a peak, else None.
    Told by the values, so a copy of the project's network says it too."""
    ctx = PyPSAService.solve_target_context()
    if ctx is None or not len(n.snapshots):
        return None
    with _user_ts_lock:
        items = [(col, s) for (comp, attr, col), s in ctx.user_ts.items()
                 if comp == "loads" and attr == "p_set" and col in n.loads_t.p_set.columns]
    loads = {}
    for col, series in items:
        means = _average_onto(n, "p_set", series)
        if means is not None and _np.allclose(means.to_numpy(dtype=float),
                                              n.loads_t.p_set[col].to_numpy(dtype=float),
                                              equal_nan=True):
            loads[col] = series
    if not loads:
        return None
    uploaded = _uploaded_peak(n, loads)
    averaged = n.loads_t.p_set[list(loads)].sum(axis=1).max()
    if not uploaded > averaged * (1 + 1e-9):
        return None
    return float(averaged), float(uploaded)


def _two_loads(low: float, high: float) -> tuple[str, str]:
    """Both figures with one unit and enough digits to tell them apart."""
    unit, scale = ("kW", 1000.0) if high < 1 else ("MW", 1.0)
    for digits in range(1, 7):
        a, b = f"{low * scale:.{digits}f}", f"{high * scale:.{digits}f}"
        if a != b:
            break
    return f"{a} {unit}", f"{b} {unit}"


def averaged_load_note(n) -> str | None:
    """What a reliability result says then: a mean is never above its highest hour."""
    peaks = averaged_load_peaks(n)
    if peaks is None:
        return None
    averaged, uploaded = _two_loads(*peaks)
    return ("Uploaded loads are averaged onto the time steps: the highest total of these "
            f"loads is {averaged}, and {uploaded} as uploaded. The real hours without "
            "supply and the backup needed can be higher.")


def averaged_peak_line(n) -> str | None:
    """The line the Results page shows over a run whose load peak was averaged away."""
    peaks = averaged_load_peaks(n) if hasattr(n, "snapshots") else None
    if peaks is None:
        return None
    averaged, uploaded = _two_loads(*peaks)
    return ("Uploaded loads are averaged onto the time steps, so their peaks are lower here: "
            f"the highest total of these loads is {averaged}, and {uploaded} as uploaded. "
            "These results do not show that the system meets the uploaded peak. To include "
            "it, choose shorter steps in Model Horizon \u203a Snapshot window and run again.")


def _keeps_axis(n, cur: pd.DatetimeIndex, new: pd.DatetimeIndex) -> bool:
    """Whether a longer series must leave the axis as it is and be averaged onto
    it (`_step_means`). Weekly and monthly steps that weigh their real hours
    stay; one that still weighs an hour is from before and grows as it always
    has. Steps of some hours or days stay where the series lies within them: a
    series that runs beyond the axis still replaces it, at its own step."""
    if has_coarse_step(n):
        return not has_unweighed_coarse_step(n)
    step = typical_step_hours(cur)
    if not step > 1.0 or not typical_step_hours(new) < step:
        return False
    return new[0] >= cur[0] and new[-1] < cur[-1] + pd.Timedelta(hours=step)


def _weigh_adopted_axis(n, blocks) -> None:
    """Weigh an axis taken from an uploaded series by its own steps:
    `set_snapshots` keeps a surviving row's weight and gives a new one 1.0, so
    a daily axis weighed one hour a day, and an hourly upload over a 3 h axis
    kept 3 on every third hour."""
    if is_coarse_axis(blocks[0], index_step_hours(blocks[0])):
        hours = _np.concatenate([index_step_hours(blk) for blk in blocks])
    else:  # its typical step, so a gap in the data weighs nothing
        hours = typical_step_hours(blocks[0]) or 1.0
    for col in n.snapshot_weightings.columns:
        n.snapshot_weightings[col] = hours


def _hold_positions(src_index, target) -> _np.ndarray:
    """
    Positions of `target` timestamps in `src_index`, holding a COARSER source
    step across the finer target steps inside it.

    Every time-varying input the GUI writes (p_set, p_max_pu, marginal_cost,
    efficiency …) is an intensive quantity — MW, per-unit, €/MWh — so an
    hourly value is the right value for each of its four quarter-hours. Exact
    matches win; a target inside a source step (target − source < source step)
    takes that step's value; anything else stays unmatched (-1). Without this,
    an hourly upload on a 15-minute axis left 72 of 96 rows NaN — three
    quarters of the demand silently missing (Edge Investment Case WP1.0 review).
    """
    import numpy as _np

    try:
        src = pd.DatetimeIndex(src_index)
        tgt = pd.DatetimeIndex(target)
    except (TypeError, ValueError):
        return pd.Index(src_index).get_indexer(target)  # not a time axis: exact only
    pos = src.get_indexer(tgt)
    if (pos >= 0).all() or len(src) < 2 or not src.is_monotonic_increasing \
            or src.has_duplicates:
        return pos
    src_step = pd.Series(src[1:] - src[:-1]).median()
    if len(tgt) > 1:
        tgt_step = pd.Series(pd.DatetimeIndex(sorted(set(tgt)))[1:]
                             - pd.DatetimeIndex(sorted(set(tgt)))[:-1]).median()
        if not (src_step > tgt_step):
            return pos
    try:
        held = src.get_indexer(tgt, method="ffill")
    except TypeError:  # tz-aware vs naive: exact matches only (re-review C2)
        return pos
    ok = held >= 0
    within = _np.zeros(len(tgt), dtype=bool)
    within[ok] = (tgt[ok] - src[held[ok]]) < src_step
    return _np.where(pos >= 0, pos, _np.where(ok & within, held, -1))


#: Inputs that are a value AT a step, not a mean over it: never averaged.
_POINT_IN_TIME_ATTRS = frozenset({"state_of_charge_set", "e_set"})


def _step_means(series: pd.Series, axis: pd.DatetimeIndex, hours) -> _np.ndarray | None:
    """`series` averaged over each step, so mean power × the step's hours is the
    series' own energy. None where this does not apply (the series is no finer
    than the axis): the caller then
    aligns it label by label.

    A step runs up to the next label; the last one for the hours it weighs. A
    step the series has no value in stays NaN.
    """
    rows = _step_rows(series, axis, hours)
    if rows is None:
        return None
    step_of, inside = rows
    out = _np.full(len(axis), _np.nan, dtype=float)
    means = pd.Series(series.to_numpy(dtype=float)[inside]).groupby(step_of[inside]).mean()
    out[means.index.to_numpy()] = means.to_numpy()
    return out


def _step_rows(series: pd.Series, axis: pd.DatetimeIndex, hours):
    """``(step of each label, whether the axis has that hour)``; None where the
    series is not averaged onto this axis."""
    try:
        src = pd.DatetimeIndex(series.index)
        if len(src) < 2 or len(axis) == 0 or not axis.is_monotonic_increasing:
            return None
        coarse = is_coarse_axis(axis, hours)
        src_step = (src.sort_values()[1:] - src.sort_values()[:-1]).to_series().median()
        last_hours = float(hours[-1])
        # A weight of zero or less, not finite, or longer than a leap year is no
        # duration, and may not even be a time.
        duration = 0 < last_hours <= 366 * 24
        if len(axis) > 1:
            axis_step = (axis[1:] - axis[:-1]).to_series().median()
        else:
            axis_step = (pd.Timedelta(hours=last_hours) if duration
                         else pd.Timedelta(days=7))
        if not src_step < axis_step:
            return None
        # An old project's 1.0 says nothing about where the last step ends.
        usable = (duration and not (_np.asarray(hours) == 1.0).all()
                  and src_step.total_seconds() / 3600 <= last_hours)
        calendar_step = (axis[-1] + pd.offsets.MonthBegin() - axis[-1]
                         if axis[-2:].is_month_start.all() else axis_step)
        last_step = pd.Timedelta(hours=last_hours) if usable else calendar_step
        stop = axis[-1] + last_step
        step_of = axis.searchsorted(src, side="right") - 1
        inside = (step_of >= 0) & (src < stop)
        if not coarse:  # a gap between days is no part of the step before it
            inside &= _np.asarray(src - axis[_np.maximum(step_of, 0)] < axis_step)
    except (TypeError, ValueError):  # not a time axis, or tz-aware vs naive
        return None
    return step_of, inside


def _uploaded_peak(n, loads: dict) -> float:
    """The highest total of the stored series over the hours the axis has. Each
    value holds until its series' next label (not over a gap), so a slower
    upload counts beside the hours of a finer one."""
    sns = n.snapshots
    weights = objective_weights(n).to_numpy(dtype=float)
    multi = isinstance(sns, pd.MultiIndex)
    periods = sns.get_level_values(0) if multi else _np.zeros(len(sns))
    peak = 0.0
    for period in pd.unique(periods):
        at = _np.flatnonzero(periods == period)
        axis = pd.DatetimeIndex(sns.get_level_values(-1)[at] if multi else sns)
        held = []
        for series in loads.values():
            if isinstance(series.index, pd.MultiIndex):
                if period not in series.index.get_level_values(0):
                    continue
                series = series.xs(period, level=0)
            series = series.sort_index()
            rows = _step_rows(series, axis, weights[at])
            if rows is None:  # as coarse as the axis: its value on each step
                pos = _hold_positions(series.index, axis)
                own = pd.Series(series.to_numpy(dtype=float)[pos[pos >= 0]], index=axis[pos >= 0])
            else:
                own = series[rows[1]].astype(float)
            if len(own):
                held.append(own)
        if not held:
            continue
        union = held[0].index
        for own in held[1:]:
            union = union.union(own.index)
        total = _np.zeros(len(union))
        for own in held:
            gaps = own.index[1:] - own.index[:-1]
            step = gaps.to_series().median() if len(gaps) else pd.Timedelta(1, "ns")
            pos = own.index.searchsorted(union, side="right") - 1
            last = own.index[_np.maximum(pos, 0)]
            value = own.to_numpy()[_np.maximum(pos, 0)]
            total += _np.where((pos >= 0) & (union - last < step), _np.nan_to_num(value), 0.0)
        peak = max(peak, float(total.max()))
    return peak


def _sub_hourly(series: pd.Series) -> bool:
    """Whether a stored series starts in steps shorter than an hour, so even an
    hourly axis takes its means. A look at two labels: an hourly project pays
    nothing more."""
    idx = series.index
    if isinstance(idx, pd.MultiIndex):
        idx = idx.get_level_values(1)
    if len(idx) < 2 or not isinstance(idx, pd.DatetimeIndex):
        return False
    return 0 < (idx[1] - idx[0]).total_seconds() < 3600


def _average_onto(n, attr: str, series: pd.Series) -> pd.Series | None:
    """`_step_means` of a stored series onto the network's snapshots, period by
    period; None where it does not apply (`_reapply_user_ts_to_network` then
    aligns label by label)."""
    if attr in _POINT_IN_TIME_ATTRS or series.dtype.kind not in "fiu":
        return None
    sns = n.snapshots
    weights = objective_weights(n).to_numpy(dtype=float)
    series_is_multi = isinstance(series.index, pd.MultiIndex)
    if not isinstance(sns, pd.MultiIndex):
        if series_is_multi:
            return None
        means = _step_means(series, pd.DatetimeIndex(sns), weights)
        return None if means is None else pd.Series(means, index=sns)
    periods = sns.get_level_values(0)
    steps = sns.get_level_values(1)
    out = _np.full(len(sns), _np.nan, dtype=float)
    averaged = False
    for period in periods.unique():
        rows = _np.flatnonzero(periods == period)
        own = series
        if series_is_multi:
            if period not in series.index.get_level_values(0):
                continue
            own = series.xs(period, level=0)
        means = _step_means(own, pd.DatetimeIndex(steps[rows]), weights[rows])
        if means is not None:
            averaged = True
        else:  # this period is finer: align it label by label
            pos = (own.index.get_indexer(steps[rows]) if series_is_multi
                   else _hold_positions(own.index, steps[rows]))
            means = _np.full(len(rows), _np.nan, dtype=float)
            means[pos >= 0] = own.to_numpy()[pos[pos >= 0]]
        out[rows] = means
    return pd.Series(out, index=sns) if averaged else None


def _reapply_user_ts_to_network(n=None, store: dict | None = None) -> None:
    """
    Re-apply a store's profiles to the network's _t tables, aligned to the
    current snapshot index.

    ``n`` and ``store`` are a PAIR and must describe the same project — this
    writes the store's series onto that network. Both default to the active
    context's. Passing a non-active ``n`` without its own ``store`` overlays one
    project's uploaded profiles onto another project's network wherever an asset
    name collides, which corrupts its LP and its exported netCDF; that is the
    mismatch `_save_context` and `solver_service` used to have to gate around.

    Call this after n.set_snapshots() or after a project load so that the network
    uses the correct time series for simulation.

    If a stored series has zero overlap with the current snapshots (e.g. the
    user uploaded 2024 hourly data but the network still uses 2013 daily
    snapshots), the column is skipped rather than overwriting the network table
    with all-NaN.  Update the network's snapshots first, then call this again.

    Implementation note: aligned series are grouped by (component, attribute)
    and written back in a single concat per group. The previous per-column
    `existing.copy(); merged[col] = aligned; ts_store[attr] = merged` loop was
    O(R·N²) per group (each iteration re-copied the full DataFrame), which
    pushed bundle imports past axios' 30 s timeout for year-of-hourly-data
    projects. The grouped path is O(R·N).
    """
    import logging as _logging
    from collections import defaultdict

    import numpy as _np
    _log = _logging.getLogger(__name__)
    if n is None:
        n = PyPSAService.get_network()
    if store is None:
        store = _user_ts

    # Three cases for aligning a stored _user_ts series with n.snapshots:
    #   1) series.index is MultiIndex (per-period upload) AND n.snapshots is
    #      MultiIndex → direct reindex (PyPSA matches tuples).
    #   2) series.index is MultiIndex AND n.snapshots is flat → skip; the
    #      stored data is scoped to specific periods that no longer exist.
    #   3) series.index is DatetimeIndex AND n.snapshots is MultiIndex →
    #      broadcast via level-1 lookup (canonical "same operational year").
    #      reindex() rejects duplicate-target labels (level-1 has duplicates
    #      across periods), so we lookup positionally via get_indexer.
    #   4) series.index is DatetimeIndex AND n.snapshots is flat → plain
    #      reindex (the original code path).
    is_multi = isinstance(n.snapshots, pd.MultiIndex)
    target_lookup = n.snapshots.get_level_values(1) if is_multi else None

    # Defensive pre-pass: align any stale `_t` DataFrame whose index doesn't
    # match the current `n.snapshots`. Without this, a frame written under
    # a previous snapshot regime (e.g. flat DatetimeIndex from a single-period
    # solve) silently leaks into the next solve via PyPSA's `_t` access —
    # the LP either reindexes to all-NaN (broken) or the table grows in
    # subsequent concats (rows from BOTH old and new indexes coexist,
    # 35040-row mixed-index frames observed in live state).
    #
    # Strategy mirrors the per-column reapply logic below:
    #   • flat → multi: broadcast each column by level-1 timestep match
    #   • multi → flat: drop entirely (period scope no longer exists; if
    #     the data is preserved in `_user_ts`, the main loop re-injects)
    #   • multi → multi or flat → flat with different bounds: reindex
    #     (fills missing snapshots with NaN; PyPSA's default-fallback
    #     handles those at solve time)
    for comp in ("generators", "loads", "storage_units", "stores", "links",
                 "lines", "transformers"):
        ts_store = getattr(n, f"{comp}_t", None)
        if ts_store is None:
            continue
        for attr in list(ts_store.keys()):
            ts_df = ts_store[attr]
            if ts_df is None or ts_df.empty:
                continue
            if ts_df.index.equals(n.snapshots):
                continue  # already aligned, no-op
            df_is_multi = isinstance(ts_df.index, pd.MultiIndex)
            if df_is_multi and is_multi:
                ts_store[attr] = ts_df.reindex(n.snapshots)
            elif df_is_multi and not is_multi:
                ts_store[attr] = pd.DataFrame(index=n.snapshots)
            elif is_multi:
                # Flat existing → broadcast to MultiIndex by level-1 lookup.
                positions = ts_df.index.get_indexer(target_lookup)
                rebroadcast = pd.DataFrame(index=n.snapshots)
                mask = positions >= 0
                for c in ts_df.columns:
                    out = _np.full(len(target_lookup), _np.nan, dtype=float)
                    out[mask] = ts_df[c].values[positions[mask]]
                    rebroadcast[c] = out
                ts_store[attr] = rebroadcast
            else:
                ts_store[attr] = ts_df.reindex(n.snapshots)

    # Input-attribute filter, mirroring the gate in
    # _backup_network_ts_to_user_ts. Older user_ts.json files (saved before
    # the backup-side filter landed) may carry OUTPUT keys like
    # ("generators", "p", "Solar2"); writing those back to the network would
    # clobber freshly-solved dispatch with the captured snapshot. Cache the
    # per-component Input set so the .defaults lookup is paid once per call.
    input_attrs_by_comp: dict[str, set[str] | None] = {}

    def _is_input_attr(comp_name: str, attr_name: str) -> bool:
        if comp_name not in input_attrs_by_comp:
            try:
                comp_defaults = getattr(n.components, comp_name).defaults
                mask = comp_defaults["status"].astype(str).str.startswith("Input", na=False)
                input_attrs_by_comp[comp_name] = set(comp_defaults.index[mask])
            except Exception:
                input_attrs_by_comp[comp_name] = None
        cached = input_attrs_by_comp[comp_name]
        return cached is None or attr_name in cached

    grouped: dict[tuple[str, str], dict[str, pd.Series]] = defaultdict(dict)
    long_steps = has_multi_hour_step(n)  # once, for the series gate below
    for (comp, attr, col), series in store.items():
        ts_store = getattr(n, f"{comp}_t", None)
        if ts_store is None:
            continue
        if not _is_input_attr(comp, attr):
            _log.debug("_reapply: skipping %s/%s/%s — output attribute", comp, attr, col)
            continue
        component_df = getattr(n, comp, None)
        if component_df is None or col not in component_df.index:
            _log.debug("_reapply: skipping %s/%s/%s — component not in network", comp, attr, col)
            continue
        series_is_multi = isinstance(series.index, pd.MultiIndex)
        averaged = _average_onto(n, attr, series) if long_steps or _sub_hourly(series) else None
        if averaged is not None:
            aligned = averaged
        elif series_is_multi and is_multi:
            # Case 1 — both MultiIndex: direct tuple reindex.
            aligned = series.reindex(n.snapshots)
        elif series_is_multi and not is_multi:
            # Case 2 — stored per-period data on flat snapshots: skip rather
            # than guess which period to project. User must rebuild snapshots
            # to MultiIndex (or re-upload as DatetimeIndex) to use this data.
            _log.debug(
                "_reapply: skipping per-period %s/%s/%s — network is flat",
                comp, attr, col,
            )
            continue
        elif is_multi:
            # Case 3 — DatetimeIndex series + MultiIndex snapshots: broadcast
            # (holding a coarser series across finer steps — _hold_positions).
            positions = _hold_positions(series.index, target_lookup)
            out = _np.full(len(target_lookup), _np.nan, dtype=float)
            mask = positions >= 0
            out[mask] = series.values[positions[mask]]
            aligned = pd.Series(out, index=n.snapshots)
        else:
            # Case 4 — reindex, holding a coarser series across finer steps.
            positions = _hold_positions(series.index, n.snapshots)
            out = _np.full(len(n.snapshots), _np.nan, dtype=float)
            mask = positions >= 0
            out[mask] = series.values[positions[mask]]
            aligned = pd.Series(out, index=n.snapshots)
        if aligned.isna().all() and not series.isna().all():
            _log.warning(
                "_reapply: %s/%s/%s has no overlap with current snapshots "
                "(%s … %s) — skipping to avoid writing all-NaN. "
                "Set network snapshots to match the uploaded profile first.",
                comp, attr, col,
                n.snapshots[0] if len(n.snapshots) else "?",
                n.snapshots[-1] if len(n.snapshots) else "?",
            )
            continue
        grouped[(comp, attr)][col] = aligned

    for (comp, attr), col_dict in grouped.items():
        ts_store = getattr(n, f"{comp}_t", None)
        if ts_store is None:
            continue
        new_block = pd.DataFrame(col_dict, index=n.snapshots)
        existing = getattr(ts_store, attr, None)
        if existing is None or (hasattr(existing, "empty") and existing.empty):
            ts_store[attr] = new_block
        else:
            # Drop overlapping columns from `existing` first, then concat once.
            # Single O(R·(N+M)) pass instead of N copies of an N-column frame.
            overlap = [c for c in col_dict.keys() if c in existing.columns]
            base = existing.drop(columns=overlap) if overlap else existing
            # Re-align `base` to `n.snapshots` BEFORE the concat. Without this
            # guard, a flat-DatetimeIndex `base` from a previous single-period
            # solve unions with the MultiIndex `new_block` — producing a
            # mixed-index DataFrame whose flat rows don't match
            # `n.snapshots`, so PyPSA's LP silently falls back to the scalar
            # default for every column the base owns (e.g. `Solar2` p_max_pu).
            # Symptom: renewable dispatch flat at p_nom while vintages still
            # honour the profile, because vintage columns were written with
            # the correct MultiIndex.
            #
            # Case-by-case re-alignment mirrors the `_user_ts` path above:
            #   • flat base + multi snapshots → broadcast by level-1 timestep
            #   • multi base + flat snapshots → drop (period scope no longer
            #     exists)
            #   • same-shape index → no-op (reindex is identity)
            if not base.empty and not base.index.equals(n.snapshots):
                base_is_multi = isinstance(base.index, pd.MultiIndex)
                if base_is_multi and is_multi:
                    base = base.reindex(n.snapshots)
                elif base_is_multi and not is_multi:
                    # Multi-period base, flat target — period scope is gone,
                    # drop the entire base; user-uploaded data lives in
                    # `_user_ts` and will be re-broadcast by the loop above.
                    base = pd.DataFrame(index=n.snapshots)
                elif is_multi:
                    # Flat base, multi target — broadcast by level-1 timestep
                    # so each period gets the same operational profile.
                    base_target_lookup = n.snapshots.get_level_values(1)
                    positions = base.index.get_indexer(base_target_lookup)
                    rebroadcast = pd.DataFrame(index=n.snapshots)
                    for c in base.columns:
                        out = _np.full(len(base_target_lookup), _np.nan, dtype=float)
                        mask = positions >= 0
                        out[mask] = base[c].values[positions[mask]]
                        rebroadcast[c] = out
                    base = rebroadcast
                else:
                    base = base.reindex(n.snapshots)
            ts_store[attr] = pd.concat([base, new_block], axis=1)


def _capture_snapshot_weights_per_timestep(n):
    """
    Snapshot ``n.snapshot_weightings`` so it survives a subsequent
    ``n.set_snapshots(mi)`` reset.

    PyPSA's ``set_snapshots`` reindexes ``_snapshots_data`` with
    ``fill_value=default_snapshot_weightings``, so custom weights (a
    representative-week factor of 52.14, half-hour resolution 0.5, …) are
    silently lost across a reshape and the LP's ``n.nyears`` collapses.

    Returns:
      • MultiIndex network → ``{period: frame}``, each frame indexed by that
        period's own timesteps. Capturing only period 0 and broadcasting it was
        correct only while a now-fixed bug forced every period onto period 0's
        calendar; with distinct calendars survivable, a broadcast wipes every
        period whose dates differ.
      • Flat network → a single frame indexed by timestep.
      • ``None`` when every weight is the PyPSA default 1.0 — nothing to
        preserve, and skipping saves a needless write.
    """
    sw = n.snapshot_weightings.copy()
    if sw.empty:
        return None
    if (sw == 1.0).all().all():
        return None
    if isinstance(sw.index, pd.MultiIndex):
        captured: dict[int, pd.DataFrame] = {}
        level0 = sw.index.get_level_values(0)
        for p in level0.unique():
            block = sw[level0 == p].copy()
            # Drop the period level so the frame is keyed by timestep alone —
            # the reapply path reindexes it against the NEW index's timesteps.
            block.index = pd.DatetimeIndex(block.index.get_level_values(1))
            block.index.name = "snapshot"
            captured[int(p)] = block
        return captured
    sw.index.name = "snapshot"
    return sw


def _reapply_snapshot_weights(n, captured, fill=1.0) -> None:
    """
    Write captured weights back onto ``n.snapshot_weightings`` after
    ``set_snapshots`` has rebuilt the index. Must run AFTER the reshape. Holds
    no lock — caller's responsibility.

    Per period, in order:
      1. that period survived the reshape → reindex ITS OWN captured frame
      2. genuinely new period → reindex the FIRST captured period's frame as a
         template, matching how ``set_investment_periods`` templates a new
         period's operational range from the first existing one
      3. anything still unmatched → ``fill`` (a float, or a Series aligned to
         ``n.snapshots`` — the per-row step length in hours; default 1.0)

    Accepts either capture shape: ``{period: frame}`` from a MultiIndex source
    or a single frame from a flat one.
    """
    if captured is None:
        return
    if isinstance(captured, dict) and not captured:
        return
    idx = n.snapshots
    if isinstance(idx, pd.MultiIndex):
        if isinstance(captured, dict):
            template = captured[sorted(captured)[0]]
        else:
            # Flat source promoted to MultiIndex: one frame for every period.
            template = captured
            captured = {}
        chunks = []
        for p in idx.get_level_values(0).unique():
            mask = idx.get_level_values(0) == p
            ts_slice = idx[mask].get_level_values(1)
            source = captured.get(int(p), template)
            aligned = source.reindex(ts_slice)
            aligned.index = idx[mask]
            chunks.append(aligned)
        new_sw = pd.concat(chunks)
    else:
        # MultiIndex source demoted to flat: use the first captured period.
        flat_source = captured[sorted(captured)[0]] if isinstance(captured, dict) else captured
        new_sw = flat_source.reindex(idx)
        new_sw.index = idx
    if isinstance(fill, pd.Series):
        fill_vals = fill.reindex(idx).fillna(1.0).to_numpy(dtype=float)
        for col in new_sw.columns:
            miss = new_sw[col].isna().to_numpy()
            if miss.any():
                vals = new_sw[col].to_numpy(dtype=float).copy()
                vals[miss] = fill_vals[miss]
                new_sw[col] = vals
    else:
        new_sw = new_sw.fillna(float(fill))
    # The setter validates df.index.equals(n.snapshots); we built new_sw against
    # n.snapshots so it passes. Assign per column in case a future PyPSA adds a
    # weight column we did not capture.
    for col in new_sw.columns:
        if col in n.snapshot_weightings.columns:
            try:
                n.snapshot_weightings[col] = new_sw[col].values
            except Exception:
                # Column-level failure must not break the whole solve; the 1.0
                # default is an acceptable fallback for that column.
                pass


def _flatten_snapshot_state(n=None) -> None:
    """
    Collapse any MultiIndex(period, timestep) snapshot structure on the
    network down to a flat DatetimeIndex, in place — so a subsequent
    ``n.set_snapshots(flat)`` is a safe flat→flat operation.

    A direct ``set_snapshots(flat)`` on a MultiIndexed network trips pandas'
    "cannot include dtype 'M' in a buffer" bug (``MultiIndex._wrap_reindex_result``
    → ``tuples_to_object_array``) for every non-empty MultiIndexed frame PyPSA
    reindexes, and a length mismatch for the empty ones. To pre-empt both we
    walk EXACTLY the frames ``set_snapshots`` touches — every component's
    ``dynamic`` dict plus ``_snapshots_data`` — and demote each MultiIndexed one
    to its first period's timesteps. (The earlier version walked a
    hand-maintained component list that omitted Bus / GlobalConstraint, so their
    solved ``_t`` frames survived as MultiIndex and still tripped the bug.)

    No-op when everything is already flat. Rows from non-first periods are
    discarded — the caller should ``_backup_network_ts_to_user_ts(n)`` before
    and ``_reapply_user_ts_to_network(n)`` after so uploaded profiles survive.
    Must be called under ``PyPSAService.get_lock()``.
    """
    if n is None:
        n = PyPSAService.get_network()
    snaps_multi = isinstance(n.snapshots, pd.MultiIndex)

    if snaps_multi:
        first_p = n.snapshots.get_level_values(0).unique()[0]
        base_idx = pd.DatetimeIndex(
            n.snapshots[n.snapshots.get_level_values(0) == first_p].get_level_values(1)
        )
    else:
        base_idx = pd.DatetimeIndex(n.snapshots)
    base_idx.name = "snapshot"

    # Collapse one MultiIndexed frame to flat by keeping its FIRST period's rows
    # and relabelling the index with that period's own timestep values. Safe for
    # empty frames too — a boolean-mask slice works on a 0-column frame — and the
    # result is always length-consistent, so set_snapshots() is then flat→flat.
    def _demote(df):
        lvl0 = df.index.get_level_values(0)
        mask = lvl0 == lvl0.unique()[0]
        out = df[mask].copy()
        out.index = pd.DatetimeIndex(df.index[mask].get_level_values(1))
        out.index.name = "snapshot"
        return out

    # Walk every component's dynamic dict — the exact set ``set_snapshots``
    # iterates (``n.c[component].dynamic`` for ``component in n.all_components``)
    # — so nothing PyPSA will later reindex is left MultiIndexed.
    for component in n.all_components:
        try:
            dynamic = n.c[component].dynamic
        except (KeyError, AttributeError, TypeError):
            continue
        for k in list(dynamic.keys()):
            df = dynamic[k]
            if df is None or not isinstance(df.index, pd.MultiIndex):
                continue
            dynamic[k] = _demote(df)

    if isinstance(n.snapshot_weightings.index, pd.MultiIndex):
        # Direct write to the private backing — PyPSA's public setter validates
        # df.index == self.snapshots, which is still MultiIndex at this point.
        n._snapshots_data = _demote(n.snapshot_weightings)

    if snaps_multi:
        n.set_snapshots(base_idx)


def _parse_upload(content: bytes, filename: str) -> pd.DataFrame:
    """
    Parse an uploaded Excel or CSV file, returning a DataFrame with a
    timezone-naive DatetimeIndex.  Raises HTTPException on failure.
    """
    fname = (filename or "").lower()
    try:
        if fname.endswith(".xlsx") or fname.endswith(".xls"):
            from gridspine.ingest import xlsx_safe

            if fname.endswith(".xlsx") or content.startswith(b"PK"):
                try:
                    xlsx_safe.check_xlsx(content)
                except xlsx_safe.NotXlsxArchiveError as exc:
                    if content.startswith(b"PK\x03\x04"):
                        raise exc.__cause__ from None
                    # Pandas still classifies non-ZIP input, including legacy .xls.
            df = pd.read_excel(io.BytesIO(content), index_col=0)
        else:
            df = pd.read_csv(io.BytesIO(content), index_col=0, parse_dates=False)
    except Exception as exc:
        raise HTTPException(400, f"Could not parse file: {exc}") from exc

    from services.text_times import TextTimeError, read_times

    try:
        idx = read_times(df.index)
    except TextTimeError as exc:
        raise HTTPException(400, f"Could not parse file: {exc}") from exc
    df.index = idx.tz_localize(None) if idx.tz is not None else idx
    df = df[df.index.notna()]          # drop rows that didn't parse
    df.index.name = "timestamp"
    return df


def _attribute_default_is_finite(component: str, attribute: str) -> bool:
    """Whether PyPSA's class default for ``attribute`` is a finite number —
    the rule that decides if a NaN there is corrupt (refuse) or the documented
    "not set at this hour" (pass). ``component`` may be the list name
    (``generators``) or the class name (``Generator``); PyPSA's component
    registry resolves both. Unknown component or attribute → True, so an
    attribute the metadata does not describe is still refused.
    """
    try:
        n = PyPSAService.get_network()
        d = n.components[component].defaults
        if attribute not in d.index:
            return True
        return math.isfinite(float(d.at[attribute, "default"]))
    except Exception:                                         # noqa: BLE001
        return True


def _unchanged_cells(new, old):
    """Per cell of ``new``: True when the stored ``old`` holds the same value at
    that timestamp. A multi-period store (period, timestep) is read on its
    timestep level: a flat upload cell is unchanged only when every period
    stores it, and a period upload is matched on its own (period, timestep)."""
    def close(a, b):
        return _np.isclose(a, b, rtol=1e-9, atol=1e-12) | (_np.isnan(a) & _np.isnan(b))

    v = new.to_numpy(dtype=float)
    o = old.astype(float)
    try:
        new_multi = isinstance(new.index, pd.MultiIndex)
        old_multi = isinstance(o.index, pd.MultiIndex)
        if new_multi == old_multi:
            return close(v, o.reindex(new.index).to_numpy(dtype=float))
        if old_multi:  # flat upload over a multi-period store
            steps = o.index.get_level_values(-1)
            wanted = pd.Series(v, index=new.index).reindex(steps).to_numpy(dtype=float)
            every = pd.Series(close(o.to_numpy(dtype=float), wanted), index=steps)
            every = every.groupby(level=0).all().reindex(new.index)
            return every.fillna(False).to_numpy(dtype=bool)
        steps = new.index.get_level_values(-1)  # period upload over a flat store
        return close(v, o.reindex(steps).to_numpy(dtype=float))
    except (TypeError, ValueError):
        return _np.zeros(len(v), dtype=bool)  # cannot align: check every cell


def _reject_out_of_range_timeseries(df, component: str, attribute: str, stored=None) -> None:
    """Refuse (422 ``value_out_of_range``) a series cell the catalogue's hard
    range (``asset_schema.ranges.problem``) refuses, with the same kind and text
    as a static write. ``component`` is the list name or the class name.

    ``stored`` is the DataFrame the write replaces. A cell equal to the stored
    cell at the same timestamp is no change and is never refused (C8, R4).
    Restores (``_restore_user_ts``) never call this (R5)."""
    from services.asset_schema import ranges

    if df is None or not len(getattr(df, "columns", [])) or not df.columns.is_unique:
        return
    cls = next((c for c, lst in ranges._LISTS.items() if component in (c, lst)), None)
    if cls is None:
        return
    for col in df.columns:
        try:
            vals = df[col].to_numpy(dtype=float)
        except (TypeError, ValueError):
            continue
        if stored is not None and col in getattr(stored, "columns", []):
            vals = vals[~_unchanged_cells(df[col], stored[col])]
        seen = set()
        for v in vals:
            key = "nan" if v != v else float(v)
            if key in seen:
                continue
            seen.add(key)
            message = ranges.problem(cls, attribute, float(v))
            if message is not None:
                raise ranges.refuse(cls, attribute, float(v), message)


def _reject_nonfinite_timeseries(df, component: str, attribute: str) -> None:
    """Phase 12f: a time series with a non-finite cell is corrupt input, and it
    is refused here rather than repaired later.

    A NaN or ±inf in a `_pu` bound does not clamp anything — linopy MASKS that
    constraint row out of the LP, so a 100 MW unit can dispatch 500 MW, and a
    NaN `p_min_pu` hour will run a generator as a −900 MW load. There is no
    honest repair value: `p_max_pu`'s default is 1.0 but an asset's own static
    ceiling may be 0.4, and picking either silently rewrites the user's model.

    Scoped by the SAME rule as the preflight: refuse where the attribute's
    PyPSA class default is finite, because there NaN has no meaning — and
    that is not only the five bounds: `Load.p_set` defaults to 0.0 and a NaN
    demand hour masks that snapshot's nodal balance. Where the class default
    IS NaN, NaN is the documented way to say "not fixed here" and must pass:
    `ramp_limit_*` ("no ramp limit"), `Generator.p_set`/`Link.p_set` ("fix
    dispatch at the other hours only"), `StorageUnit.state_of_charge_set`. The
    first version refused every column and so blocked all three; the
    shipped-code review measured each solving `optimal` with the NaN hours in
    place. An attribute the component metadata does not know is refused, as
    before. JSON carries both `null` (→ NaN via pandas) and the `Infinity`
    literal, which is why the test is `isfinite` and not `isnan`.

    Raises 422 naming the column and the first offending row labels, so the
    user can find them. Called from the handler BODY at every write path
    rather than as a dependency: the chat tools invoke these handlers directly,
    and a FastAPI `Depends()` would be bypassed.
    """

    if df is None or not len(getattr(df, "columns", [])):
        return
    # A duplicated column label makes `df[col]` a DataFrame, and the row
    # lookup below would then raise IndexError — a 500 where the user is owed
    # a 422. `read_csv` mangles duplicates, so only the JSON PUT can send one.
    if not df.columns.is_unique:
        dups = sorted({str(c) for c in df.columns[df.columns.duplicated()]})
        raise HTTPException(
            422,
            f"{component}.{attribute}: duplicate column label(s) "
            f"{', '.join(dups)}. Each asset may appear once.")
    if not _attribute_default_is_finite(component, attribute):
        return
    for col in df.columns:
        try:
            vals = df[col].to_numpy(dtype=float)
        except (TypeError, ValueError):
            continue
        bad = ~_np.isfinite(vals)
        if not bad.any():
            continue
        labels = [str(x) for x in df.index[bad][:5]]
        more = " …" if int(bad.sum()) > 5 else ""
        raise HTTPException(
            422,
            f"{component}.{attribute}: column '{col}' has {int(bad.sum())} "
            f"non-finite value(s) (null, NaN or Infinity) at {', '.join(labels)}"
            f"{more}. A time series must be finite at every snapshot: PyPSA "
            "does not fall back to a default for a missing hour, it drops the "
            "constraint, leaving the asset unbounded there. Supply a value for "
            "every snapshot, or shorten the series and the horizon to match.")
