"""
Dispatch-freshness helpers.

A PyPSA network can be in three states regarding result tables (``*_t.p``,
``*_t.p0`` etc.):

* ``none``     — no solve has ever populated dispatch tables (or they were
                 explicitly cleared). The network is unsolved.
* ``fresh``    — dispatch tables exist AND their column-set matches the
                 current topology. Results are consistent with the model.
* ``stale``    — dispatch tables exist but their column-set differs from
                 the current topology. Typical cause: user added/removed a
                 bus or generator AFTER a solve without re-running. PyPSA
                 does NOT auto-clear ``_t`` tables on topology mutations,
                 so the dispatch lingers under the old shape.

The third case is the foot-gun this module exists to detect. Without it,
``has_dispatch`` (just "not empty") reports True, ``is_solved`` reports
True (it persists across netcdf round-trips), and the UI shows charts
built on an inconsistent solution.
"""
from __future__ import annotations

import threading
from typing import Literal

import pandas as pd
import pypsa

DispatchStatus = Literal["none", "fresh", "stale"]


def network_has_dispatch(n) -> bool:
    """
    True when the network carries ANY result dispatch (generator power, line
    flow, or storage state-of-charge time-series).

    Looser than `dispatch_status` (which also checks topology-consistency) —
    this is the "did a solve ever populate results?" gate the save / load /
    import-bundle / restore-snapshot lifecycle uses to decide whether to mark a
    project 'completed' vs 'idle'. It was an inline copy at each of those 5
    sites (routers/projects.py ×4, routers/snapshots.py ×1); centralised here.
    """
    return (
        (not n.generators.empty    and not n.generators_t.p.empty) or
        (not n.lines.empty         and not n.lines_t.p0.empty)     or
        (not n.storage_units.empty and not n.storage_units_t.state_of_charge.empty)
    )

# The (component_df_attr, t_df_attr, t_col_attr) triples we check.
# Originally only covered generators/lines/storage_units/loads — but stores,
# links, and transformers ALSO carry dispatch tables that survive topology
# mutations (e.g. user renames a link → links_t.p0 columns still reference
# the old name). Without surveying these, `/results/links` / `/store_dispatch`
# could serve stale dispatch on a network that `dispatch_status` reports as
# fresh. Final-QA-flagged 🟡; coverage expanded to mirror the breadth of
# `_CLEARABLE_T_ATTRS` below (which `clear_dispatch` empties on mutation).
_DISPATCH_AXES: tuple[tuple[str, str, str], ...] = (
    ("generators",    "generators_t",    "p"),
    ("lines",         "lines_t",         "p0"),
    ("storage_units", "storage_units_t", "state_of_charge"),
    ("stores",        "stores_t",        "e"),
    ("loads",         "loads_t",         "p"),
    ("links",         "links_t",         "p0"),
    ("transformers",  "transformers_t",  "p0"),
)


# `_DISPATCH_AXES` component attr → PyPSA class name, the key the transient
# registry (`PyPSAService.mark_transient`) uses.
_AXIS_CLASS: dict[str, str] = {
    "generators": "Generator", "lines": "Line", "storage_units": "StorageUnit",
    "stores": "Store", "loads": "Load", "links": "Link",
    "transformers": "Transformer",
}


def _axis_mismatch(comp: str, comp_df, t_df, transient) -> bool:
    """True when the dispatch columns and the component index differ,
    ignoring rows a solve marked transient.

    A solve on the LIVE network (an FMEA sweep, a frontier / coupling loop, a
    foreground run) adds VOLL slack generators / vintage clones for the
    duration of the LP and removes them afterwards, marking them transient
    first. `/simulation/status` reads without the lock, so a poll landing in
    that window saw `__voll_*` in `n.generators` but not in
    `generators_t.p` (or the reverse during `n.remove`) and reported
    'stale' although nothing was edited.
    """
    ignore = transient.get(_AXIS_CLASS.get(comp, ""), ()) if transient else ()
    return set(t_df.columns).difference(ignore) != set(comp_df.index).difference(ignore)


def _transient_rows() -> dict[str, set[str]]:
    """The active context's transient registry, or {} when unavailable."""
    try:
        from services.pypsa_service import PyPSAService
        return {cls: PyPSAService.get_transient_rows(cls)
                for cls in _AXIS_CLASS.values()}
    except Exception:  # noqa: BLE001 — never let freshness crash a read
        return {}


def dispatch_status(n: pypsa.Network, *, transient=None) -> DispatchStatus:
    """
    Classify ``n``'s dispatch state.

    Iterates the dispatch axes. If any axis has a populated dispatch
    DataFrame whose columns don't match its component DataFrame's index,
    the network is stale. If at least one axis has matching dispatch,
    it's fresh. Otherwise none.

    ``transient`` maps a component class ("Generator", …) to row names a
    running solve added temporarily; they are ignored on both sides. When
    None it is read from the active context's transient registry.

    Cheap to call — just shape + index comparison, no data access.
    """
    if transient is None:
        transient = _transient_rows()
    has_any = False
    for comp, t_attr, col_attr in _DISPATCH_AXES:
        comp_df = getattr(n, comp)
        t_df = getattr(getattr(n, t_attr), col_attr)
        if comp_df.empty or t_df.empty:
            continue
        has_any = True
        # `t_df.columns` is the dispatch's view of the components. If it
        # diverges from `comp_df.index`, the dispatch is for a different
        # set of components than the network currently holds.
        if _axis_mismatch(comp, comp_df, t_df, transient):
            return "stale"
    return "fresh" if has_any else "none"


def dispatch_status_detail(n: pypsa.Network, *, transient=None) -> dict:
    """
    Richer sibling of ``dispatch_status`` that ALSO reports WHICH component
    classes carry stale dispatch.

    Returns ``{"state": <none|fresh|stale>, "mismatched_classes": [...]}``.
    The state is classified identically to ``dispatch_status`` (stale if any
    axis's dispatch columns diverge from its component index, else fresh if any
    dispatch exists, else none); ``mismatched_classes`` lists every such stale
    axis (not just the first). The plain string-returning ``dispatch_status`` is
    left untouched so its existing callers are unaffected — this is the shape the
    chat tool's schema promises.
    """
    if transient is None:
        transient = _transient_rows()
    has_any = False
    mismatched: list[str] = []
    for comp, t_attr, col_attr in _DISPATCH_AXES:
        comp_df = getattr(n, comp)
        t_df = getattr(getattr(n, t_attr), col_attr)
        if comp_df.empty or t_df.empty:
            continue
        has_any = True
        if _axis_mismatch(comp, comp_df, t_df, transient):
            mismatched.append(comp)
    state = "stale" if mismatched else ("fresh" if has_any else "none")
    return {"state": state, "mismatched_classes": mismatched}


# Component class → list of (t_accessor_attr, _t_df_attr) pairs whose dispatch
# tables should be cleared when the component's topology mutates. Built from
# the PyPSA conventions: each component has a `<component>_t` accessor holding
# its time-varying attributes (p, p0, p1, state_of_charge, marginal_price,
# etc.). Adding or deleting a component leaves these tables sized for the OLD
# component set — a foot-gun that the Phase 4 STALE badge detects but doesn't
# prevent. This map is the prevention layer used by `clear_dispatch`.
_CLEARABLE_T_ATTRS: dict[str, tuple[tuple[str, str], ...]] = {
    # Buses output: active + reactive power balance, marginal price, voltage.
    "Bus":         (("buses_t",         "p"),
                    ("buses_t",         "q"),
                    ("buses_t",         "marginal_price"),
                    ("buses_t",         "v_mag_pu"),
                    ("buses_t",         "v_ang")),
    # Generators output: dispatch + UC binary indicators + ramp/p_set dual
    # vars. UC outputs (`status`, `start_up`, `shut_down`) are written by
    # committable-mode runs and would carry stale values across topology
    # mutations.
    "Generator":   (("generators_t",    "p"),
                    ("generators_t",    "q"),
                    ("generators_t",    "status"),
                    ("generators_t",    "start_up"),
                    ("generators_t",    "shut_down"),
                    ("generators_t",    "mu_upper"),
                    ("generators_t",    "mu_lower"),
                    ("generators_t",    "mu_p_set"),
                    ("generators_t",    "mu_ramp_limit_up"),
                    ("generators_t",    "mu_ramp_limit_down")),
    "Line":        (("lines_t",         "p0"),
                    ("lines_t",         "p1"),
                    ("lines_t",         "q0"),
                    ("lines_t",         "q1"),
                    ("lines_t",         "mu_upper"),
                    ("lines_t",         "mu_lower")),
    # Link output: directional flows + UC indicators + dual vars. p2/p3 are
    # multi-bus link outputs (3-bus / 4-bus links). PyPSA exposes p4..pN for
    # higher-port links — getattr returns None for missing axes so we don't
    # need to enumerate every possible port.
    "Link":        (("links_t",         "p0"),
                    ("links_t",         "p1"),
                    ("links_t",         "p2"),
                    ("links_t",         "p3"),
                    ("links_t",         "status"),
                    ("links_t",         "start_up"),
                    ("links_t",         "shut_down"),
                    ("links_t",         "mu_upper"),
                    ("links_t",         "mu_lower"),
                    ("links_t",         "mu_p_set"),
                    ("links_t",         "mu_ramp_limit_up"),
                    ("links_t",         "mu_ramp_limit_down")),
    "Load":        (("loads_t",         "p"),
                    ("loads_t",         "q")),
    # StorageUnit output: power + SoC + spill (hydro reservoir overflow) +
    # dual vars including the SoC target binding constraint.
    "StorageUnit": (("storage_units_t", "p"),
                    ("storage_units_t", "q"),
                    ("storage_units_t", "p_dispatch"),
                    ("storage_units_t", "p_store"),
                    ("storage_units_t", "state_of_charge"),
                    ("storage_units_t", "spill"),
                    ("storage_units_t", "mu_upper"),
                    ("storage_units_t", "mu_lower"),
                    ("storage_units_t", "mu_energy_balance"),
                    ("storage_units_t", "mu_state_of_charge_set")),
    # Store output: power + energy state + reactive + dual vars.
    "Store":       (("stores_t",        "p"),
                    ("stores_t",        "q"),
                    ("stores_t",        "e"),
                    ("stores_t",        "mu_upper"),
                    ("stores_t",        "mu_lower"),
                    ("stores_t",        "mu_energy_balance")),
    "Transformer": (("transformers_t",  "p0"),
                    ("transformers_t",  "p1"),
                    ("transformers_t",  "q0"),
                    ("transformers_t",  "q1"),
                    ("transformers_t",  "mu_upper"),
                    ("transformers_t",  "mu_lower")),
    # ShuntImpedance has output p/q just like Loads. Easy to miss because
    # the GUI doesn't expose shunts via creation UI, but they exist in
    # imported networks and can carry stale dispatch.
    "ShuntImpedance": (("shunt_impedances_t", "p"),
                       ("shunt_impedances_t", "q")),
}


def is_dispatch_output(component_class: str, attr: str) -> bool:
    """Whether ``attr`` is a solver-output series of ``component_class``: what `clear_dispatch` empties."""
    return any(df_attr == attr for _t, df_attr in _CLEARABLE_T_ATTRS.get(component_class, ()))


def affects_dispatch(component_class: str) -> bool:
    """
    Return True iff a topology mutation on this component class can
    invalidate solver dispatch. Excludes ``Carrier`` (no `_t` tables —
    a carrier's CO₂ value can affect the LP but only as a parameter, not as
    a component column-set). ``GlobalConstraint`` is also excluded here
    because constraints are gates on the LP, not dispatch-bearing components;
    the undo middleware handles invalidation for those endpoints separately.
    """
    return component_class in _CLEARABLE_T_ATTRS


EDIT_KEPT_KEY = "assistant_edit_kept_run"
# The classes whose in-place value edit keeps the last run (pg 13): the HTTP middleware's `PATCH /_bulk` rule and
# the chat seam (`harness.loop._settle_kept_run`, pg 15) both read this one set.
VALUE_EDIT_CLASSES = frozenset({"Generator", "Load", "Line", "Link", "StorageUnit", "Store"})


_marks = threading.local()


def marks_in_thread() -> int:
    """How many times `note_edit_kept` ran on this thread: the chat seam tells a handler's own mark from an
    earlier one by it (`harness.loop._settle_kept_run`, pg 15) without lifting the standing marker."""
    return getattr(_marks, "count", 0)


def note_edit_kept(n) -> None:
    """A value edit left the solve's `_t` dispatch in place (provenance-graph 13). The dispatch then still
    has its shape while the static inputs have moved on, so a reader must not combine them: the results
    readers withhold their figures while this marker stands and the run's verdict is stale. It lives in
    `n.meta`, so a save keeps it; a solve (`_record_solve_inputs`) and `clear_dispatch` drop it."""
    _marks.count = marks_in_thread() + 1
    if getattr(n, "is_solved", False) and getattr(n, "meta", None) is not None:
        n.meta[EDIT_KEPT_KEY] = True


def edit_kept(n) -> bool:
    """Whether `note_edit_kept` marked ``n`` since its last solve."""
    return bool((getattr(n, "meta", None) or {}).get(EDIT_KEPT_KEY))


SIZES_CLEARED_KEY = "sizes_cleared"
# The size column of each class a solve can size.
NOM_OF_CLASS = {"Generator": "p_nom", "StorageUnit": "p_nom", "Store": "e_nom",
                "Link": "p_nom", "Line": "s_nom", "Transformer": "s_nom"}


def note_size_cleared(n, component_class: str, name: str, solved, was_extendable, extendable) -> None:
    """An edit reset this asset's solved size ``solved`` to PyPSA's 0 (E8-28). Where a solve is to size the
    asset, that 0 is no size the solve chose, so a reader must not fix the asset at it. An asset that was
    fixed until this edit has none either. Lives in `n.meta`; a solve (`_record_solve_inputs`) drops it."""
    had_size = not was_extendable or (pd.notna(solved) and float(solved) > 0)
    if getattr(n, "is_solved", False) and bool(extendable) and had_size:
        n.meta.setdefault(SIZES_CLEARED_KEY, {})[f"{component_class}/{name}"] = True


def size_cleared(n, component_class: str, name: str) -> bool:
    """Whether an edit since the last solve took this asset's solved size away (`note_size_cleared`).
    ``component_class`` or its table ("Generator" or "generators"). An asset that is gone, that has since
    been given a size of its own, or that a solve stopped after its plan has sized is not waiting for one."""
    component_class = _AXIS_CLASS.get(component_class, component_class)
    cleared = (getattr(n, "meta", None) or {}).get(SIZES_CLEARED_KEY) or {}
    if f"{component_class}/{name}" not in cleared:
        return False
    df, nom = n.static(component_class), NOM_OF_CLASS[component_class]
    return (name in df.index and bool(df.at[name, f"{nom}_extendable"])
            and not df.at[name, f"{nom}_opt"] > 0)


ZERO_SIZED_KEY = "assistant_solved_to_zero"
# MW below this is a solver remainder, not a size.
NO_SIZE = 1e-6


def note_zero_sizes(n) -> None:
    """Record the assets this solve sized to 0, by uid: a save drops a dispatch column of zeros, and without it a
    chosen 0 reads like PyPSA's 0 on an asset that no solve has sized. Called at the end of a solve."""
    from services import component_identity

    n.meta.pop(ZERO_SIZED_KEY, None)
    uids = []
    for attr, _t, _col in _DISPATCH_AXES:
        cls = _AXIS_CLASS[attr]
        if (nom := NOM_OF_CLASS.get(cls)) is None:
            continue
        df = getattr(n, attr)
        zero = df.index[df[f"{nom}_extendable"].astype(bool) & (df[f"{nom}_opt"].abs() < NO_SIZE)]
        uids += [component_identity.uid_for(n, cls, str(name)) for name in zero]
    if uids:
        n.meta[ZERO_SIZED_KEY] = uids


def sized_by_solve(n, component_class: str, name: str) -> bool:
    """Whether the last solve chose this extendable asset's stored size, a size of 0 included: not one added
    since, nor one whose solved size an edit took away."""
    if size_cleared(n, component_class, name):
        return False
    attr = next(a for a, cls in _AXIS_CLASS.items() if cls == component_class)
    if getattr(n, attr).at[name, f"{NOM_OF_CLASS[component_class]}_opt"] >= NO_SIZE:
        return True
    t_attr, col = next((t, c) for a, t, c in _DISPATCH_AXES if a == attr)
    if name in getattr(getattr(n, t_attr), col).columns:
        return True
    from services import component_identity

    uid = component_identity.get(n, component_class, name)
    return uid is not None and uid in ((getattr(n, "meta", None) or {}).get(ZERO_SIZED_KEY) or ())


def clear_dispatch(n: pypsa.Network) -> bool:
    """
    Empty every solver-output `_t` DataFrame on ``n``. Returns True iff
    anything was cleared.

    Why "clear everything" rather than "clear only the affected axis":
    PyPSA's solver populates a web of inter-dependent `_t` tables — clearing
    only `generators_t.p` after a generator add would leave a stale
    `buses_t.marginal_price` whose values were computed against the old
    generator set. Easier to nuke the lot and force a re-solve than to
    surgically maintain consistency.

    Note on `n.is_solved`: PyPSA exposes this as a read-only @property on
    modern versions (≥0.35) — backed by `n._objective is not None`. We
    don't try to set it directly (would AttributeError). The `_dispatch_ready`
    gate in routers/simulation.py also checks `dispatch_status(n) == 'fresh'`,
    so once the `_t` frames are emptied here, the gate flips to 'none' and
    Results endpoints correctly return 204 — regardless of the `is_solved`
    flag's value.

    Thread-safety: this function is NOT atomic. Callers MUST hold
    `PyPSAService.get_lock()` for the duration. All current call sites
    (the undo middleware in `main.py` + CRUD helpers in `routers/network.py`)
    satisfy this.
    """
    if n is None:  # defensive — `getattr(None, ...)` would crash
        return False
    if getattr(n, "meta", None) is not None:
        n.meta.pop(EDIT_KEPT_KEY, None)
    cleared = False
    # Iterate every dispatch-bearing component and zero its `_t` frames.
    # The DataFrames are shape (snapshots, components); we replace with the
    # empty (snapshots, 0)-shaped frame PyPSA expects post-reset.
    for _comp, axes in _CLEARABLE_T_ATTRS.items():
        for t_attr, df_attr in axes:
            t_accessor = getattr(n, t_attr, None)
            if t_accessor is None:
                continue
            df = getattr(t_accessor, df_attr, None)
            if df is None or df.empty:
                continue
            # Replace with an empty DataFrame of the same row-index (snapshots)
            # so consumers that read `n.<comp>_t.<attr>.index` still see the
            # network's snapshot axis, not an empty index. Preserve column.name
            # = "name" to match PyPSA's stock empty-`_t` shape (per CLAUDE.md's
            # "xarray `dim_0`" entry — axis-name loss has caused LP errors
            # before).
            setattr(
                t_accessor, df_attr,
                pd.DataFrame(
                    index=df.index,
                    columns=pd.Index([], name="name"),
                    dtype=float,
                ),
            )
            cleared = True
    return cleared


# ── dispatch digest (IC P4 WP4.6b) ───────────────────────────────────────────
#
# The investment-case report is valued on ONE solve: its staleness key carries a
# digest of the result tables it read, so a re-solve (or a restore of another
# solve's results) marks the stored report stale. What the finance adapter reads:
# the dispatch, the optimised capacities (capex), the prices and the weights.
_DIGEST_T_TABLES: tuple[tuple[str, str], ...] = (
    ("generators_t", "p"), ("storage_units_t", "p"), ("storage_units_t", "state_of_charge"),
    ("stores_t", "p"), ("stores_t", "e"), ("links_t", "p0"), ("links_t", "p1"),
    ("lines_t", "p0"), ("loads_t", "p"), ("buses_t", "marginal_price"),
)
_DIGEST_STATIC: tuple[tuple[str, str], ...] = (
    ("generators", "p_nom_opt"), ("storage_units", "p_nom_opt"), ("stores", "e_nom_opt"),
    ("links", "p_nom_opt"), ("lines", "s_nom_opt"),
)


def output_default(n, accessor: str, attr: str):
    """The PyPSA default of a time-varying attribute (`generators_t`, `p` → 0.0), or None when the
    component does not declare it. A save writes only the columns that differ from it
    (`Network.export_to_netcdf`), so a unit that never left it reloads with no column."""
    comp = accessor.removesuffix("_t")
    try:
        defaults = n.components[comp].defaults
    except (AttributeError, KeyError, TypeError):
        return None
    return defaults.at[attr, "default"] if attr in defaults.index else None


def _as_saved_frame(n, accessor: str, attr: str, obj):
    """`obj` as a save then reload gives it back: the columns the exporter leaves out (every value
    the attribute's default; with a NaN default, every value NaN) dropped, the rest sorted, and
    −0.0 read as +0.0."""
    if obj is None or getattr(obj, "empty", True):
        return obj
    if isinstance(obj, pd.DataFrame):
        default = output_default(n, accessor, attr) if accessor.endswith("_t") else None
        if default is not None:
            keep = obj.notna().any() if pd.isnull(default) else (obj != default).any()
            obj = obj.loc[:, keep]
        obj = obj.reindex(columns=sorted(obj.columns, key=str))
        num = obj.select_dtypes("number").columns
        if len(num):
            obj[num] = obj[num] + 0.0
        return obj
    if pd.api.types.is_numeric_dtype(obj):
        return obj.astype(float) + 0.0
    return obj


def _hash_frame(h, label: str, obj) -> None:
    h.update(label.encode())
    if obj is None or getattr(obj, "empty", True):
        h.update(b"\x00empty")
        return
    if isinstance(obj, pd.DataFrame):
        h.update("\x1f".join(map(str, obj.columns)).encode())
    h.update(pd.util.hash_pandas_object(obj, index=True).to_numpy().tobytes())


# The digest's recipes, newest first (FP-OLD-1's shape, dispatch-digest-save-roundtrip 01). `as_saved`
# hashes the tables as a save writes them, so a reopened project reads the digest its solve had;
# `bytes` is the first recipe, the tables' bytes as they are, which the digests stored before it carry.
# Never change a recipe in place: add a newer one in front.
DIGEST_RECIPES: tuple[str, ...] = ("as_saved", "bytes")


def _digest(n, result_df, recipe: str, *, unsolved: bool = False) -> str:
    """`unsolved`: the network has no result a save keeps (`_has_results` False), so each digested
    table is hashed as the save gives it back (its all-default columns dropped) under `recipe`'s
    bytes; a template's truly empty tables hash as before (GK B (107))."""
    import hashlib

    as_saved = recipe == "as_saved"

    def norm(acc, attr, obj):
        return _as_saved_frame(n, acc, attr, obj) if as_saved else obj

    h = hashlib.sha256()
    if as_saved:
        h.update(b"dispatch-digest/as_saved\x00")
    obj = getattr(n, "objective", None)
    value = None if obj is None else float(obj)
    h.update(repr(value + 0.0 if as_saved and value is not None else value).encode())
    _hash_frame(h, "snapshot_weightings",
                norm("snapshot_weightings", "", getattr(n, "snapshot_weightings", None)))
    for acc, attr in _DIGEST_T_TABLES:
        if result_df is not None:
            df = result_df(n, acc, attr)
        else:
            df = getattr(getattr(n, acc, None), attr, None)
        if unsolved and df is not None and not getattr(df, "empty", True):
            df = _as_saved_frame(n, acc, attr, df)
        _hash_frame(h, f"{acc}.{attr}", norm(acc, attr, df))
    for comp, col in _DIGEST_STATIC:
        frame = getattr(n, comp, None)
        ser = frame[col] if frame is not None and col in frame.columns else None
        _hash_frame(h, f"{comp}.{col}", norm(comp, col, ser))
    return h.hexdigest()[:32]


def _has_results(n, result_df) -> bool:
    """A solve a save keeps: an objective, or a digested table with a column the exporter writes (a
    table of all-default columns reloads as none, so it counts as none here too; GK B (107))."""
    if getattr(n, "objective", None) is not None:
        return True
    for acc, attr in _DIGEST_T_TABLES:
        df = result_df(n, acc, attr) if result_df is not None else getattr(getattr(n, acc, None), attr, None)
        df = _as_saved_frame(n, acc, attr, df)
        if df is not None and not getattr(df, "empty", True):
            return True
    return False


def older_digests(n, result_df=None):
    """The digest under each older recipe, newest of them first (lazily: a caller stops at a match).
    For a stored record that keeps only a key built on the digest, not the digest itself."""
    return (_digest(n, result_df, recipe) for recipe in DIGEST_RECIPES[1:])


def dispatch_digest(n, result_df=None, *, recorded: str | None = None) -> str:
    """A digest of the solve's result tables (dispatch, optimised capacities,
    prices, snapshot weights and the objective). `result_df(n, accessor,
    attr)` reads a table the way the results router does (the stored LOPF
    snapshot first); default: the live network. Deterministic across
    processes; an unsolved network has a digest too (its empty tables').

    The newest recipe's digest, or `recorded` when the tables still give it
    under an older recipe (a stored report taken before the newest recipe
    stays current while its solve does; FP-OLD-1). The older recipes are
    hashed only when the newest does not match."""
    # No solve (no objective, every table empty): a save changes nothing, so the digest stays the
    # first recipe's, as every unsolved project's and template's key was (GK B (107)).
    # Its tables then hash as a save gives them back: every column all-default, so none.
    if _has_results(n, result_df):
        newest = _digest(n, result_df, DIGEST_RECIPES[0])
    else:
        newest = _digest(n, result_df, DIGEST_RECIPES[-1], unsolved=True)
    if recorded is None or recorded == newest:
        return newest
    for recipe in DIGEST_RECIPES[1:]:
        if _digest(n, result_df, recipe) == recorded:
            return recorded
    return newest
