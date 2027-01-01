"""
Stage-2 AC power-flow: `run_ac_pf_stage` and its helpers.

Carved out of `services/solver_service.py` (which keeps the LP/SCLOPF build,
myopic foresight, objective-scaling, modelling-assumptions, and the MIP/presolve
+ `_normalise_dynamic_indexes` + `_clear_dispatch_fix` helpers the LOPF path
needs). State flows ONE way at module level: this module imports `SolverConfig`,
`_normalise_dynamic_indexes`, and `_DISPATCH_FIX_ACCESSORS` back from
solver_service, plus `PyPSAService`. solver_service imports `run_ac_pf_stage`
from here LAZILY (inside `run_simulation`'s auto-chain) — so there is NO
import-time cycle; this module is never imported at solver_service's top level.
External callers (`routers.simulation`, `services.chat_tools`) import
`run_ac_pf_stage` from here.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd

from services.adequacy.slack import slack_generator_mask
from services.pypsa_service import PyPSAService
from services.solver.typed_topology import bus_controls, put_back, typed_topology
from services.solver_service import (
    _DISPATCH_FIX_ACCESSORS,
    _normalise_dynamic_indexes,
    SolverConfig,
)


# ── Stage 2: post-solve AC Power Flow ────────────────────────────────────────

# Accessors whose `p_set` the AC PF prep overwrites and restores. Links are
# local to Stage 2: adding them to `_DISPATCH_FIX_ACCESSORS` would make
# `_clear_dispatch_fix` wipe a user's Link p_set before every LOPF.
_PF_FIX_ACCESSORS: tuple[str, ...] = (*_DISPATCH_FIX_ACCESSORS, "links_t")

# Names of the result DataFrames we snapshot before and after AC PF so the
# frontend can flip between LOPF and AC PF result sets via `?source=...`.
# Keep narrow: only the fields the existing /results/* endpoints surface, plus
# voltage fields which become meaningful only after a PF run.
_RESULT_DYNAMIC_ATTRS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # q0/q1 are populated by PyPSA's n.pf() (AC PF stage); LP stage produces
    # only p0/p1. Snapshotting them here keeps the AC PF result-source endpoint
    # consistent — frontend asks for `?source=ac_pf` and gets Q values.
    # mu_upper/mu_lower are populated by the LP solve with assign_all_duals=True;
    # they're the congestion-rent duals (€/MWh per snapshot) that drive the
    # /results/line_duals endpoint.
    ("lines_t",         ("p0", "p1", "q0", "q1", "loss", "mu_upper", "mu_lower")),
    ("transformers_t",  ("p0", "p1", "q0", "q1", "loss", "mu_upper", "mu_lower")),
    # status / start_up / shut_down are MILP outputs populated only when one
    # or more generators has committable=True. Snapshotting them here lets
    # the /results/unit_commitment endpoint serve them after the dispatch-fix
    # cycle of an auto-chained AC PF run.
    ("generators_t",    ("p", "q", "status", "start_up", "shut_down")),
    ("storage_units_t", ("p", "q", "state_of_charge")),
    ("stores_t",        ("p", "q", "e")),
    ("loads_t",         ("p", "q")),
    # p: the Bus "Net injection" metric; the flow's slack bus moves it.
    ("buses_t",         ("p", "q", "marginal_price", "v_mag_pu", "v_ang")),
    ("shunt_impedances_t", ("p", "q")),
    # PF-SAVE-1: every port's flow (p0, p1, p2, ...), read from the network
    # in `_attrs_of`; a multi-port link keeps its LP flow on each port.
    ("links_t",         ()),
)

# Result tables only the AC power flow writes: the LP leaves them unset. The
# LP snapshot holds them empty, so a q or |V| from an earlier flow never
# reads as the LP's or lands back in the live network (GK A F3).
_PF_ONLY_RESULTS = frozenset({
    "generators_t.q", "loads_t.q", "storage_units_t.q", "stores_t.q",
    "lines_t.q0", "lines_t.q1", "transformers_t.q0", "transformers_t.q1",
    "buses_t.q", "buses_t.v_mag_pu",
    "shunt_impedances_t.p", "shunt_impedances_t.q",
})

# LP tables the flow overwrites that a record saved before PF-SAVE-1 lacks:
# on such a project's reload they read as no data, never the flow's values
# under the LP's name (GK A 1).
_NOT_IN_LEGACY_RECORDS = frozenset({"buses_t.p"})


def _attrs_of(accessor_name: str, accessor, attrs: tuple[str, ...]) -> tuple[str, ...]:
    if accessor_name != "links_t":
        return attrs
    import re
    return tuple(sorted(k for k in accessor.keys() if re.fullmatch(r"p\d+", k)))


def _snapshot_result_state(n) -> dict:
    """
    Deep-copy every result DataFrame we serve from /results/* into a dict
    keyed by `'<components>_t.<attr>'`. Used to preserve the LP-stage result
    state before `n.pf()` overwrites the in-memory DataFrames.
    """
    import copy
    out: dict[str, pd.DataFrame] = {}
    for accessor_name, attrs in _RESULT_DYNAMIC_ATTRS:
        try:
            accessor = getattr(n, accessor_name, None)
        except Exception:
            continue
        if accessor is None:
            continue
        for attr in _attrs_of(accessor_name, accessor, attrs):
            try:
                df = getattr(accessor, attr, None)
            except Exception:
                df = None
            if df is None:
                continue
            try:
                out[f"{accessor_name}.{attr}"] = copy.deepcopy(df)
            except Exception:
                # Some PyPSA accessors return non-DataFrame helpers; skip
                # anything that isn't pandas-shaped.
                pass
    return out


def _lp_snapshot(n) -> dict:
    """`_snapshot_result_state` with the PF-only tables emptied: the LP
    writes none of them, so whatever they hold came from an earlier flow."""
    return _empty_pf_only(_snapshot_result_state(n))


def _empty_pf_only(snap: dict) -> dict:
    for key in _PF_ONLY_RESULTS & snap.keys():
        snap[key] = snap[key].iloc[:, :0].copy()
    return snap


def _output_tables(n, skip) -> dict:
    """Deep copies of every time-varying output table of every component
    not in `skip`, keyed `'<list_name>_t.<attr>'`: what the live network must
    hold again after the flow, beyond the record's tables (GK A 1)."""
    import copy
    out: dict[str, pd.DataFrame] = {}
    for c in n.components:
        accessor_name = f"{c.list_name}_t"
        try:
            dynamic = getattr(n, accessor_name)
            d = c.defaults
            names = d.index[d["status"].astype(str).str.startswith("Output") & d["varying"].astype(bool)]
        except Exception:
            continue
        for attr in names:
            key = f"{accessor_name}.{attr}"
            if key not in skip and attr in dynamic:
                out[key] = copy.deepcopy(dynamic[attr])
    return out


def _restore_result_state(n, snapshot: dict) -> None:
    """Put the LP result tables of `snapshot` back into `n`, so the live
    network (and the network.nc saved from it) holds the LP dispatch after
    the AC PF (owner decision PF-SAVE-1), and after a PF that raised midway.
    Columns of a component the stage removed (a stripped VOLL slack) are
    left out. A result table, not an input: no revision, no fingerprint."""
    import copy
    for key, df in snapshot.items():
        accessor_name, attr = key.split(".", 1)
        try:
            static = getattr(n, accessor_name[: -len("_t")], None)
            if isinstance(static, pd.DataFrame):
                df = df.loc[:, df.columns.isin(static.index)]
            setattr(getattr(n, accessor_name), attr, copy.deepcopy(df))
        except Exception:
            pass


def keep_lp_tables(n, lopf_results: dict) -> None:
    """Put a stored LP snapshot's tables back into `n`, the PF-only tables
    emptied. For a project saved before PF-SAVE-1, whose network.nc carries
    the flow's tables (GK A F5)."""
    snap = dict(lopf_results)
    # Every PF-only table is emptied, kept in the record or not, and an LP
    # table the record lacks reads as no data (GK A 1). A record saved before
    # links were kept has no link port: the live one holds the flow's (GK A 29).
    ports = {f"links_t.{p}" for p in _attrs_of("links_t", n.links_t, ())}
    lacking = (_NOT_IN_LEGACY_RECORDS | ports) - snap.keys()
    for key in _PF_ONLY_RESULTS | lacking:
        if key not in snap:
            accessor_name, attr = key.split(".", 1)
            live = getattr(getattr(n, accessor_name, None), attr, None)
            if not isinstance(live, pd.DataFrame):
                continue
            snap[key] = live
        snap[key] = snap[key].iloc[:, :0].copy()
    _restore_result_state(n, snap)


def without_staged_flow(n, state: dict, tables_from_flow: bool) -> dict:
    """What to change in a loaded project's ``state`` whose stored AC power flow ran over investment periods (E3-11):
    that flow counted every branch in every period, so it is no result, and the run says why. Its tables leave ``n``
    too: with ``tables_from_flow``, ``n`` holds nothing else and reads as not solved; otherwise the optimisation's
    own tables stay. Empty when there is nothing to change. The caller holds the network's lock."""
    from services.dispatch_status import clear_dispatch
    from services.solver.pf_stages import counted_every_period
    from services.validation_service import AC_PF_NO_STAGES

    if not counted_every_period(n) or (state.get("ac_pf_results") is None and n.buses_t.v_mag_pu.columns.empty):
        return {}
    flow = {key: None for key in state if str(key).startswith("ac_pf_")}
    flow |= {"lopf_results": None, "ac_pf_error": AC_PF_NO_STAGES}
    if tables_from_flow:
        clear_dispatch(n)
        return flow | {"status": "idle", "condition": None, "objective": None, "solve_time": None}
    for key in _PF_ONLY_RESULTS:
        accessor_name, attr = key.split(".", 1)
        table = getattr(getattr(n, accessor_name), attr)
        setattr(getattr(n, accessor_name), attr, table.iloc[:, :0].copy())
    return flow


# metadata.json key of a save whose network.nc holds the LP's tables after an
# AC power flow (PF-SAVE-1). A save without it predates the restore (GK A 3).
LP_DISPATCH_SAVED = "lp_dispatch_saved"


def saved_from_flow(meta: dict) -> bool:
    """Whether the tables of a saved ``network.nc`` are those of an AC power flow, by its ``metadata.json``: chained,
    on its own, or the settings' power flow alone, whose condition is "ok"."""
    condition = str(meta.get("condition") or "")
    return meta.get(LP_DISPATCH_SAVED) is not True and ("ac_pf" in condition or condition in ("ok", ""))


def drop_saved_staged_flow(n, meta: dict, state: dict) -> dict:
    """`without_staged_flow` for a saved project that is read without opening it, as opening it would do: ``n`` is
    read from its ``network.nc``, ``state`` from its ``results_state.pkl``."""
    lp = state.get("lopf_results")
    has_lp = isinstance(lp, dict) and bool(lp) and bool(state.get("ac_pf_results"))
    changes = without_staged_flow(n, state, not has_lp and saved_from_flow(meta))
    if changes and has_lp:
        keep_lp_tables(n, lp)
    return changes


def _pick_ac_pf_slack_bus(n, cfg: SolverConfig) -> str:
    """
    Resolve the slack bus for the AC PF.

    Order of precedence:
      1. User-specified `cfg.ac_pf_slack_bus` (must exist as a bus).
      2. Bus already marked with `control='Slack'` (smallest index, deterministic).
      3. Auto-pick: bus with the largest aggregate p_nom across the generators that are on.
      4. Bus with the largest mean dispatch (sum of |generators_t.p|).
      5. Fallback: the first bus in n.buses.

    Returns the bus name. Side-effect: sets n.buses.at[bus, 'control'] = 'Slack'
    if not already so. PyPSA's pf() requires exactly one slack per connected
    sub-network; we set it on the resolved bus and trust the caller to pass
    a single-component network for v1 (Phase 7 validation will guard this).
    """
    bus_names = n.buses.index.astype(str).tolist()
    if not bus_names:
        raise ValueError("No buses — cannot pick slack")
    # (1) user override
    chosen = ""
    user_bus = (cfg.ac_pf_slack_bus or "").strip()
    if user_bus and user_bus in bus_names:
        chosen = user_bus
    # (2) existing Slack
    if not chosen and "control" in n.buses.columns:
        already = n.buses[bus_controls(n).str.lower() == "slack"]
        if not already.empty:
            chosen = str(already.index[0])
    # (3) largest aggregate p_nom
    if not chosen and not n.generators.empty:
        on = n.generators[n.generators["active"].fillna(True).astype(bool)]
        gen_by_bus = on.groupby("bus")["p_nom"].sum()
        if not gen_by_bus.empty:
            chosen = str(gen_by_bus.idxmax())
    # (4) largest mean dispatch
    if not chosen and hasattr(n.generators_t, "p") and not n.generators_t.p.empty:
        means = n.generators_t.p.abs().mean()
        if not means.empty:
            gen_bus = str(n.generators.at[str(means.idxmax()), "bus"])
            chosen = gen_bus
    # (5) fallback
    if not chosen:
        chosen = bus_names[0]
    if "control" in n.buses.columns:
        n.buses.loc[chosen, "control"] = "Slack"
    return chosen


def slack_candidates(n, bus: str) -> pd.Index:
    """The generators that can be the slack of `bus`: on it and switched on."""
    gens = n.generators
    return gens.index[(gens["bus"].astype(str) == bus) & gens["active"].fillna(True).astype(bool)]


def no_slack_generator(bus: str) -> str:
    """What to say when the chosen slack bus has no generator to balance the flow."""
    return (f"The chosen slack bus “{bus}” has no generator in service, and a link or a storage unit cannot balance "
            "the flow. Choose a bus with a generator in service, or set it to Auto.")


def slack_bus_gone(bus: str) -> str:
    """What to say when the chosen slack bus was renamed or deleted."""
    return (f"The chosen slack bus “{bus}” is not in the network, so the run uses the automatic choice. Choose another "
            "bus, or set it to Auto.")


def _make_slack(n, bus: str, before_solve: pd.Series | None, phase) -> None:
    """
    Make `bus` the slack bus of its island for the coming `pf()`.

    PyPSA reads the slack from the generators, never from `buses.control`: the one
    marked Slack, else the island's first. So a generator on the bus is marked: the
    one that is Slack already, else the largest. Any other Slack of the island gets
    the control it had before the solve, which marks each island's first generator
    Slack for good. Where that is Slack too, or not known (`before_solve` None), it
    goes on holding its bus voltage (PV), as PyPSA has it for a second one.
    The caller puts the controls back after the flow.
    """
    candidates = slack_candidates(n, bus)
    gens = n.generators
    marked = gens.loc[candidates, "control"] == "Slack"
    chosen = marked.idxmax() if marked.any() else gens.loc[candidates, "p_nom"].idxmax()
    n.determine_network_topology()
    islands = gens["bus"].map(n.buses["sub_network"])
    here = islands == n.buses.at[bus, "sub_network"]
    for name in gens.index[here & (gens["control"] == "Slack") & (gens.index != chosen)]:
        own = None if before_solve is None else before_solve.get(name)
        gens.loc[name, "control"] = "PQ" if own == "PQ" else "PV"
        if own != "PQ":
            volts = float(n.buses.at[gens.at[name, "bus"], "v_mag_pu_set"])
            phase(f"Stage 2: Generator '{name}' was the slack; it now holds its bus at {volts:g} pu.")
    gens.loc[chosen, "control"] = "Slack"


def _strip_voll_slacks(n) -> list[str]:
    """
    Remove VOLL slack generators (added by _apply_modelling_assumptions)
    before AC PF. The restore step in run_simulation already removes them when
    the LP finishes — but if the user re-runs Stage 2 standalone after a
    different LP setup, defensively scan for the same naming convention here.
    Returns the list of removed names.

    Convention: see services/adequacy/slack.py — the single owner of the
    slack naming/carrier convention (created in step 3 of
    _apply_modelling_assumptions), including the legacy `voll_slack`
    spellings kept so a netcdf produced by an older build that crashed
    pre-restore still cleans up here. The shared mask matches on carrier
    OR name prefix — defence in depth against either side drifting.
    """
    if n.generators.empty:
        return []
    mask = slack_generator_mask(n.generators)
    removed = n.generators.index[mask].astype(str).tolist()
    if not removed:
        return []
    n.remove("Generator", removed)
    # Also clear any transient-row marks for these names so the GET
    # filter doesn't keep hiding rows that no longer exist.
    for nm in removed:
        PyPSAService.unmark_transient("Generator", nm)
    return removed



def _snapshot_dispatch_fix_state(n) -> dict:
    """
    Capture state mutated by AC PF prep so it can be restored after the
    `n.pf()` call. Two layers:

    1. `*_t.p_set` (dispatch-fix overrides) — covered by the original
       implementation. `_fix_dispatch_for_ac_pf` writes these from the
       LP solution to constrain PF input.
    2. `buses["control"]` and `generators["control"]` — added later.
       `_pick_ac_pf_slack_bus` silently mutates one bus's control to
       "Slack" when no slack was previously declared, and
       `_fix_dispatch_for_ac_pf` coerces blank/unknown generator
       controls to "PQ". Without snapshotting these the user's
       on-disk network silently gains a synthetic slack bus and
       has all blank generator controls overwritten on every AC PF —
       surprising at save time and undocumented from the user's side.

    Returns a dict suitable for `_restore_dispatch_fix_state(n, snapshot)`.
    """
    snap: dict = {}
    for accessor_name in _PF_FIX_ACCESSORS:
        accessor = getattr(n, accessor_name, None)
        if accessor is None:
            continue
        for attr in ("p_set", "p_dispatch_set", "p_store_set"):
            df = getattr(accessor, attr, None)
            if df is not None:
                snap[f"{accessor_name}.{attr}"] = df.copy()
    # Static-column captures use a distinct key prefix so restore can route
    # them through `.loc[:, col] = series` instead of `setattr`.
    try:
        if not n.buses.empty and "control" in n.buses.columns:
            snap["__col__buses.control"] = n.buses["control"].copy()
    except Exception:
        pass
    try:
        if not n.generators.empty and "control" in n.generators.columns:
            snap["__col__generators.control"] = n.generators["control"].copy()
    except Exception:
        pass
    # The served load written by `_fix_served_load`.
    for attr in ("p_set", "q_set"):
        snap[f"loads_t.{attr}"] = n.loads_t[attr].copy()
    return snap


def _restore_dispatch_fix_state(n, snap: dict) -> None:
    """
    Restore *_t.p_set + static control columns from a snapshot.
    Tolerant of missing accessors / absent columns.
    """
    for key, df in snap.items():
        if key.startswith("__col__"):
            comp_attr = key[len("__col__"):]
            comp_name, _, col = comp_attr.partition(".")
            comp_df = getattr(n, comp_name, None)
            if comp_df is None or col not in comp_df.columns:
                continue
            try:
                # Restrict to the index that existed at capture time — if a
                # row was added during AC PF (shouldn't happen, defensive)
                # the new row keeps its default value.
                shared = comp_df.index.intersection(df.index)
                if len(shared) > 0:
                    comp_df.loc[shared, col] = df.loc[shared]
            except Exception:
                pass
            continue
        accessor_name, _, attr = key.partition(".")
        accessor = getattr(n, accessor_name, None)
        if accessor is None:
            continue
        try:
            setattr(accessor, attr, df)
        except Exception:
            pass


def _fix_dispatch_for_ac_pf(n) -> None:
    """
    Copy the LP-optimal dispatch into the *_t.p_set DataFrames so the AC PF
    treats it as fixed input. Also assign default `control='PQ'` to any
    generator without one (PyPSA's PF needs a control type per generator).

    Notes:
      • Storage units / stores: p_set is the net injection (positive = into
        the bus). PyPSA's storage_units_t.p uses the same sign convention,
        so a direct copy is correct.
      • Links: PyPSA's PF sets p0 = p_set and p_i = -p0 * efficiency_i
        for every further port, the relation the LP enforces, so copying
        the LP's p0 reproduces every port's flow (multi-port and
        time-varying efficiency included). A user-set Link p_set already
        pinned p0 in the LP, so the copy keeps it.
      • Loads: `_fix_served_load`.
      • Generators with control='PV' are left alone on the P side (set p_set
        from LP) but get v_mag_pu_set from the connected bus's existing
        value (PyPSA's PF default). v1: we don't expose voltage setpoints.
    """
    # Generators: control defaults
    if not n.generators.empty and "control" in n.generators.columns:
        # Blank / NaN / unknown → PQ. Leave explicit PV / Slack alone.
        ctrl = n.generators["control"].astype(str).str.strip()
        unknown = ~ctrl.isin(["PQ", "PV", "Slack"])
        n.generators.loc[unknown, "control"] = "PQ"
    # Dispatch fix
    for accessor_name, p_col in (
        ("generators_t",    "p"),
        ("storage_units_t", "p"),
        ("stores_t",        "p"),
        ("links_t",         "p0"),
    ):
        try:
            accessor = getattr(n, accessor_name, None)
            if accessor is None:
                continue
            df = getattr(accessor, p_col, None)
            if df is None or df.empty:
                continue
            setattr(accessor, "p_set", df.copy())
        except Exception:
            # Best-effort — a missing accessor or unwritable attribute should
            # not block the PF call. The PF will diverge loudly if needed.
            pass


#: A bus whose optimised balance is short by less than this (MW) is balanced.
_BALANCE_TOL_MW = 1e-3
#: Below this a machine counts as at its reactive limit, not beyond it.


def _shortage_by_bus(n, load: pd.DataFrame) -> pd.DataFrame:
    """What each bus is short of in the optimisation's own dispatch, in MW: the power that the removed VOLL and
    demand-response slacks stood in for. A bus with too much is negative. Read from the balance and not from the run's
    lost-load record, so a standalone run after a reload has it too."""
    short = pd.DataFrame(0.0, index=n.snapshots, columns=n.buses.index)

    def take(values, buses) -> None:
        nonlocal short
        if values is None or values.empty:
            return
        by_bus = values.T.groupby(buses.reindex(values.columns).astype(str)).sum().T
        short = short.add(by_bus.reindex(columns=short.columns, fill_value=0.0), fill_value=0.0)

    for c in ("Generator", "StorageUnit", "Store", "Load"):
        table, p = n.c[c].static, load if c == "Load" else n.c[c].dynamic["p"]
        take(-p * table["sign"].reindex(p.columns), table["bus"])
    for c in ("Line", "Transformer", "Link"):
        table = n.c[c].static
        for port in [x[3:] for x in table.columns if x.startswith("bus") and x[3:].isdigit()]:
            take(n.c[c].dynamic.get(f"p{port}"), table[f"bus{port}"])
    return short.where(short.abs() > _BALANCE_TOL_MW, 0.0)


def _fix_served_load(n) -> dict:
    """Give the flow the load that the optimisation served, at each load's own power factor, instead of the load as
    entered (E2-05): else the slack generator supplies the rest, above its rating. The optimisation's load is its own
    record, since a scaling of the load is undone before the flow runs. A bus's unserved power is shared between its
    loads by their size.

    Returns two notes. ``unserved``: the hours, the most power (MW) that the buses were short of, and the most of it
    that the flow still carries, because it is no load but the input of a link; None without any. ``no_balance``: the
    hours in which the record of the optimisation also gives a bus too much, so that it is incomplete and says nothing
    about unserved load; the flow then carries the whole load."""
    notes = {"unserved": None, "no_balance": 0}
    if n.loads.empty or n.loads_t.p.empty:
        return notes
    entered = n.get_switchable_as_dense("Load", "p_set")
    load = n.loads_t.p.reindex(index=n.snapshots, columns=n.loads.index)
    load = load.where(load.notna(), entered)
    load.loc[:, ~n.loads["active"].astype(bool)] = 0.0  # a load that is off has a value in the record too
    bus, drawn = n.loads["bus"], load.clip(lower=0.0)
    at_bus = drawn.T.groupby(bus).sum().T
    balance = _shortage_by_bus(n, load)
    incomplete = (balance < 0).any(axis=1)
    notes["no_balance"] = int(incomplete.sum())
    balance[incomplete] = 0.0
    short = balance.reindex(columns=at_bus.columns)
    share = (1.0 - short / at_bus.where(at_bus > 0)).clip(0.0, 1.0).fillna(1.0)
    served = load * share[bus].set_axis(n.loads.index, axis=1).where(load > 0, 1.0)
    changed = ((served - entered).abs() > _BALANCE_TOL_MW) & n.loads["active"].astype(bool)
    if changed.any(axis=None):
        ratio = (served / entered.where(entered != 0)).fillna(1.0)
        n.loads_t.q_set = n.get_switchable_as_dense("Load", "q_set") * ratio
        n.loads_t.p_set = served
    unserved = balance.sum(axis=1)
    if (unserved > 0).any():
        carried = unserved - (load - served).sum(axis=1)
        notes["unserved"] = {"hours": int((unserved > 0).sum()), "peak_mw": float(unserved.max()),
                             "carried_mw": float(carried.where(carried > _BALANCE_TOL_MW, 0.0).max())}
    return notes


def _stage_slack(n, config: SolverConfig, before_solve: pd.Series | None, phase):
    """``mark(period) -> bus``: the slack of one investment period, picked among what stands in it
    (`pf_stages.solve`). A chosen slack bus with no generator in that period leaves it to the automatic choice."""
    asked = (config.ac_pf_slack_bus or "").strip()

    def mark(period: int) -> str:
        own, bus = config, asked if asked in n.buses.index else ""
        if bus and slack_candidates(n, bus).empty:
            phase(f"Stage 2: The chosen slack bus “{bus}” has no generator in service in investment period {period}, "
                  "so that period uses the automatic choice.")
            own, bus = replace(config, ac_pf_slack_bus=""), ""
        picked = _pick_ac_pf_slack_bus(n, own)
        if bus:
            _make_slack(n, bus, before_solve, phase)
        phase(f"Stage 2: Investment period {period}: slack bus = '{picked}'")
        return picked

    return mark


def _slack_by_period(stages) -> str:
    """The slack bus of each period in words; one name where every solved period used the same."""
    used = {one.period: one.slack_bus for one in stages.periods if one.slack_bus is not None}
    if len(set(used.values())) == 1 and len(used) == len(stages.periods):
        return next(iter(used.values()))
    return ", ".join(f"{bus} ({period})" for period, bus in used.items())


def _name_lines_without_size(n, stages, phase) -> None:
    """Say which built lines the flow took at their entered impedance, in the words of the solve report."""
    from services.solver import built_rings
    from services.solver.margin_flow import quoted
    held = [str(name) for name, row in n.lines.iterrows()
            if row["s_nom_extendable"] and row["s_nom_opt"] > 0 and row["active"]
            and built_rings.keeps_its_ohms(n, ("Line", name))
            and any(row["build_year"] <= one.period < row["build_year"] + row["lifetime"] for one in stages.periods)]
    if not held:
        return
    one = len(held) == 1
    phase(f"Stage 2: Line {quoted(held)} {'has' if one else 'have'} no size today, so "
          f"{'it keeps its' if one else 'they keep their'} entered impedance at every size. Enter the size that "
          "the impedance belongs to, or choose a line type, and the flow counts the impedance of the built size.")


def _stage_notes(n, stages, lp_p: pd.DataFrame, converged: list[bool | None]) -> list[dict]:
    """Per investment period: why it was not calculated, and per part of the grid the slack bus and generator, with
    the most MW it added to the optimisation's dispatch and the most Mvar it gave, in the hours that solved."""
    from services.solver import pf_stages

    ok = n.snapshots[np.array([x is True for x in converged])]
    out = []
    for one in stages.periods:
        hours = one.hours[one.hours.isin(ok)]
        slacks = []
        for slack in one.slacks:
            name = slack["generator"]
            # A figure only where the flow wrote one (`pf_stages._most`): a unit may have no column in a table.
            change = None
            if name in n.generators_t.p.columns and len(hours):
                before = lp_p[name].loc[hours] if name in lp_p else 0.0
                change = float((n.generators_t.p[name].loc[hours] - before).abs().max())
            slacks.append({**slack, "max_mw": None if change is None or np.isnan(change) else change,
                           "max_mvar": pf_stages._most(n.generators_t.q, name, hours) if len(hours) else None})
        out.append({"period": one.period, "refused": one.refused, "slacks": slacks})
    return out


def _balancing(n, lp_p: pd.DataFrame, converged: list[bool | None]) -> list[dict]:
    """The generators whose power the flow changed, with the largest change (MW) in a snapshot it solved."""
    p = n.generators_t.p.loc[np.array([x is True for x in converged])]
    if p.empty:
        return []
    change = p - lp_p.reindex(index=p.index, columns=p.columns).fillna(0.0)
    largest = {str(g): float(change.at[change[g].abs().idxmax(), g]) for g in change.columns if change[g].notna().any()}
    return [{"generator": g, "max_mw": mw} for g, mw in largest.items() if abs(mw) > _BALANCE_TOL_MW]


def _above_rating(n, lp_p: pd.DataFrame, converged: list[bool | None]) -> list[dict]:
    """The generators that the flow moved above their rating, in the hours it solved. It balances the network's losses
    on one generator per part, whatever that unit can deliver."""
    ok = np.array([x is True for x in converged])
    p = n.generators_t.p.loc[ok]
    if p.empty:
        return []
    size = n.generators["p_nom_opt"].where(n.generators["p_nom_extendable"].astype(bool), n.generators["p_nom"])
    limit = n.get_switchable_as_dense("Generator", "p_max_pu").loc[ok].mul(size, axis=1)
    moved = (p - lp_p.reindex(index=p.index, columns=p.columns).fillna(0.0)).abs() > _BALANCE_TOL_MW
    over = (p - limit[p.columns]).where(moved).clip(lower=0.0).fillna(0.0)
    out = []
    for name in over.columns[(over > _BALANCE_TOL_MW).any()]:
        worst = over[name].idxmax()
        out.append({"generator": str(name), "hours": int((over[name] > _BALANCE_TOL_MW).sum()),
                    "worst_mw": float(p.at[worst, name]), "limit_mw": float(limit.at[worst, name])})
    return out


def _reactive(n, converged: list[bool | None], kept: dict) -> dict:
    """The machines that hold a voltage, against the reactive power they can give (engine check E2-21).

    ``at_limit``: the buses whose machines stood at a limit, so that the voltage moved, with the voltage that is
    farthest from the set point. ``beyond``: those still outside their limits: the bus that balances the grid, and the
    ``unsettled`` snapshots, which have no answer with the limits. ``not_stated``: the machines that lack a limit on
    one side or both. Machines on one bus are judged together."""
    from services.solver import pf_reactive as limits

    ok = n.snapshots[np.array([x is True for x in converged])]
    # As the flow noted them: it may have run on a copy, or with other lines open in some hours.
    holds = pd.Series(n.generators.index.isin(kept["holds"]), n.generators.index)
    beyond, at_limit, slacks = [], [], kept["slacks"]
    for bus, names, on, q, total in limits.by_bus(n, holds, ok):
        over = pd.concat([q - total["max"], total["min"] - q], axis=1).max(axis=1)
        over = over[on.any(axis=1)]
        machines = {"bus": bus, "generators": [str(g) for g in names]}
        if (over > limits.TOL_MVAR).any():
            worst = over.idxmax()
            side = "max" if q[worst] > total["max"][worst] else "min"
            beyond.append({**machines, "hours": int((over > limits.TOL_MVAR).sum()), "worst_mvar": float(q[worst]),
                           "limit_mvar": float(total[side][worst]), "side": side, "balances": bus in slacks})
        for side in ("max", "min"):
            rows = [sn for sn, pins in kept["at_limit"].items() if pins.get(bus) == side]
            if rows:
                volts = n.buses_t.v_mag_pu.loc[rows, bus]
                worst = volts.idxmin() if side == "max" else volts.idxmax()
                at_limit.append({**machines, "hours": len(rows), "side": side,
                                 "limit_mvar": float(total[side][worst]), "worst_pu": float(volts[worst]),
                                 "set_pu": float(n.get_switchable_as_dense("Bus", "v_mag_pu_set").at[worst, bus])})
    sides = limits.limits(n)
    missing = holds & (sides["max"].isna() | sides["min"].isna())
    return {"beyond": beyond, "at_limit": at_limit, "unsettled": len(kept["unsettled"]),
            "not_stated": [str(g) for g in n.generators.index[missing]]}


def _convergence_rows(pf_result, snapshots) -> list[bool | None]:
    """Per-snapshot AC PF convergence read from `n.pf()`'s result, in snapshot order.

    PyPSA returns `Dict(n_iter, error, converged)`, where `converged` is a bool
    frame of snapshots x sub-networks (older PyPSA returned the frame or a
    Series directly). A snapshot is True only when every sub-network cell is a
    real boolean True, and False when any cell is a real boolean False.
    Otherwise it is None (unknown): no or unreadable result, a frame with no
    columns, a NaN or non-bool cell, or a snapshot the frame does not cover.
    Rows are keyed on `snapshots` (a MultiIndex on multi-period networks), and
    frame rows outside it are ignored. Missing evidence is never converged.
    """
    unknown: list[bool | None] = [None] * len(snapshots)
    try:
        conv = pf_result.get("converged") if isinstance(pf_result, dict) else pf_result
        if isinstance(conv, pd.Series):
            conv = conv.to_frame()
        if not isinstance(conv, pd.DataFrame) or conv.shape[1] == 0:
            return unknown
        rows: list[bool | None] = []
        for cells in conv.reindex(snapshots).itertuples(index=False, name=None):
            known = [bool(c) for c in cells if isinstance(c, (bool, np.bool_))]
            if not all(known):
                rows.append(False)
            elif len(known) == len(cells):
                rows.append(True)
            else:
                rows.append(None)
        return rows if len(rows) == len(snapshots) else unknown
    except Exception:  # noqa: BLE001 — an unreadable result is unknown, not converged
        return unknown


def run_ac_pf_stage(
    network,
    config: SolverConfig,
    log_queue,
    controls_before_solve: pd.Series | None = None,
) -> dict:
    """
    Run Stage 2 (AC PF) on a network that has LP-stage dispatch populated.

    Caller must hold `PyPSAService.get_lock()`. Returns a dict ready to drop
    into `_state` (in routers.simulation) with the convergence map, slack
    bus used, list of stripped VOLL slacks, and snapshots of both result
    states.

    Phase markers are pushed onto `log_queue` so the existing SSE stream
    consumer renders Stage 2 progress in the live log.
    """

    def phase(msg: str) -> None:
        log_queue.put(f"[PHASE] {msg}")

    # The edit counter this PF reads (W4b freshness), taken under the caller's
    # network lock before any work: the SOLVING ctx when a worker bound one
    # (the queue solves a background project), else the request's own.
    from services import dirty_state, load_reactive

    ctx = PyPSAService._transient_target(ensure=False)
    revision = dirty_state.revision(ctx)

    # Two gates, both required:
    #
    #   1. `n.is_solved` covers the genuine "no LP has ever run" case for
    #      freshly-loaded networks.
    #
    #   2. `dispatch_status(network) == 'fresh'` is the load-bearing check:
    #      `n.is_solved` is unreliable post-reload — PyPSA persists the
    #      flag across netcdf round-trips (it's backed by `_objective`).
    #      A network saved post-solve and reloaded reports `is_solved=True`
    #      even when result `_t` tables are empty or carry dispatch for a
    #      topology that no longer matches (user added a bus after the
    #      solve). Running PF on stale dispatch produces garbage flows.
    #
    # The looser `n.generators_t.p.empty` check the old code used here
    # caught only the EMPTY case, not the STALE case. `dispatch_status`
    # catches both: returns 'none' when empty and 'stale' when topology
    # diverged. We accept only 'fresh'.
    from services.dispatch_status import dispatch_status
    if not getattr(network, "is_solved", False):
        raise RuntimeError("Stage 2 requires a solved network (run LOPF first).")
    status = dispatch_status(network)
    if status == "none":
        raise RuntimeError(
            "Stage 2 requires generator dispatch in n.generators_t.p — re-run LOPF."
        )
    if status == "stale":
        raise RuntimeError(
            "Stage 2 cannot run: dispatch tables in n.generators_t.p / lines_t.p0 / "
            "storage_units_t / loads_t carry results for a different topology "
            "(rows or column names diverged from the current network). PyPSA does "
            "not auto-clear `_t` tables on topology mutations — re-run LOPF to "
            "regenerate dispatch consistent with the current model."
        )

    # 0. Normalise dynamic indexes BEFORE any PF work. PyPSA's `n.pf()`
    #    iterates `_t` accessors and calls `.sel(snapshot=…)` internally;
    #    any stale MultiIndex (or missing `index.name = "snapshot"`) left
    #    over from a previous multi-period LP solve makes that fail with
    #    cryptic `dim_0` / `cannot include dtype 'M' in a buffer` errors
    #    that look like a PF divergence but are actually a stale dual
    #    `_t` frame. `run_simulation` already calls this before LOPF; the
    #    standalone `/api/simulation/run_ac_pf` path skipped it and would
    #    silently fail on any network where the user demoted from
    #    multi-period back to flat between LOPF and AC PF. Belt-and-
    #    suspenders: cheap to re-run, idempotent on a healthy network.
    fixed_idx = _normalise_dynamic_indexes(network, phase)
    if fixed_idx:
        phase(f"Stage 2: Normalised {fixed_idx} stale dynamic index/indexes pre-PF.")

    # 1. Snapshot LP results BEFORE n.pf() overwrites them.
    phase("Stage 2: Snapshotting LOPF result state...")
    lopf_snapshot = _lp_snapshot(network)
    # PF-SAVE-1: the live network gets the LP tables back on every outcome
    # (a flow, a non-converged flow, a raise inside or after it), so
    # network.nc and every default reader keep the LP dispatch; the flow's
    # own values live only in `ac_pf_results`. Every output table is put
    # back, not only the record's, the PF-only ones emptied (GK A 1). Still
    # in the caller's lock hold: no reader sees the PF-written frames (GK A
    # F2, F6).
    live_lp = {
        **_empty_pf_only(_output_tables(network, lopf_snapshot.keys())),
        **lopf_snapshot,
    }
    typed = typed_topology(network)
    try:
        # LOAD-PF-2: a load without a stated reactive demand gets the default of its kind, for this flow only
        with load_reactive.applied(network, ctx, phase) as (loads, drawn):
            return {**_flow_and_capture(network, config, phase, lopf_snapshot, revision, typed, controls_before_solve,
                                        drawn), **loads}
    finally:
        put_back(network, typed, {})  # E2-22: a flow that failed leaves what was typed, and no answer
        _restore_result_state(network, live_lp)


def _flow_and_capture(network, config: SolverConfig, phase, lopf_snapshot: dict, revision, typed: dict,
                      controls_before_solve: pd.Series | None = None, drawn: pd.DataFrame | None = None) -> dict:
    """Steps 2-6 of `run_ac_pf_stage`: run the flow and capture its tables. ``drawn``: the Mvar of Links, per bus.
    Leaves the PF values in the live frames; the caller restores the LP's."""

    # 2. Strip VOLL slack generators (defensive — usually already removed
    #    by run_simulation's restore_modelling, but be robust for standalone
    #    invocations or future code paths that skip the restore.)
    stripped = _strip_voll_slacks(network)
    if stripped:
        phase(f"Stage 2: Stripped {len(stripped)} VOLL slack generator(s) "
              f"({', '.join(stripped[:5])}{'...' if len(stripped) > 5 else ''})")

    # A chosen slack bus that cannot balance the flow is refused before anything changes.
    asked = (config.ac_pf_slack_bus or "").strip()
    known = asked in network.buses.index
    if known and slack_candidates(network, asked).empty:
        raise ValueError(no_slack_generator(asked))

    # 3. Fix dispatch from the LP solution into *_t.p_set.
    #    Snapshot the prior p_set first so we can revert in finally — otherwise
    #    these values survive autosave and PyPSA's create_model() adds
    #    Generator-p_set equality constraints on the next solve, making
    #    SCLOPF infeasible (no redispatch room for contingency LODF caps).
    phase("Stage 2: Fixing dispatch from LOPF (generators, storage units, stores, links)...")
    # Study harness #42: the caller holds the lock (see the docstring).
    from services.solver.link_ports import ensure_link_port_frames
    ensure_link_port_frames(network)
    dispatch_fix_snapshot = _snapshot_dispatch_fix_state(network)
    _fix_dispatch_for_ac_pf(network)
    lp_dispatch = network.generators_t.p.copy()
    load_notes = _fix_served_load(network)
    if load_notes["no_balance"]:
        phase(f"Stage 2: The optimisation's record does not balance in {load_notes['no_balance']} snapshots, so the "
              "flow carries the whole load there.")
    if unserved := load_notes["unserved"]:
        phase(f"Stage 2: The optimisation left load unserved in {unserved['hours']} snapshots, up to "
              f"{unserved['peak_mw']:.4g} MW. The flow carries the served load"
              + (f", and up to {unserved['carried_mw']:.4g} MW of the unserved." if unserved["carried_mw"] else "."))

    # 4. Resolve slack bus. A project built in stages has one per investment period: `_stage_slack`.
    from services.solver import pf_stages

    staged = pf_stages.periods(network) is not None
    slack_bus = None
    if asked and not known:
        phase(f"Stage 2: {slack_bus_gone(asked)}")
    if not staged:
        slack_bus = _pick_ac_pf_slack_bus(network, config)
        phase(f"Stage 2: Slack bus = '{slack_bus}'")

    # 5. Run AC PF per snapshot. PyPSA's pf() returns a structure containing
    #    a 'converged' DataFrame indexed by (snapshot, sub_network). For a
    #    single sub-network we collapse to a 1-D mapping; multi-subnet
    #    networks still yield a per-snapshot bool by AND-ing across subnets.
    phase(f"Stage 2: Running AC PF on {len(network.snapshots)} snapshot(s) "
          f"(x_tol={config.ac_pf_x_tol:g})...")
    try:
        try:
            from services.solver import pf_parts, pf_reactive
            from services.solver.pf_seed import run_pf

            kept_limits = pf_reactive.nothing_kept()

            def flow(m, hours):
                return run_pf(m, phase, after_solve=True, kept=kept_limits, snapshots=hours,
                              x_tol=config.ac_pf_x_tol, use_seed=False, distribute_slack=False)

            if staged:
                stages = pf_stages.solve(
                    network, flow, drawn, sized_by_solve=True, converged=_convergence_rows, phase=phase,
                    slack=_stage_slack(network, config, controls_before_solve, phase))
                oks, seeded_by, slack_of = stages.ok, stages.seeded_by, stages.slack_of
                _name_lines_without_size(network, stages, phase)
                parts = [(one.hours, {**part, "period": one.period}) for one in stages.periods for part in one.parts]
            else:
                if known:
                    _make_slack(network, asked, controls_before_solve, phase)
                (pf_result, seeded_by), no_generator, slack_of = pf_parts.solve(
                    network, lambda m: flow(m, m.snapshots), drawn)
                oks = _convergence_rows(pf_result, network.snapshots)
                parts = [(network.snapshots, part) for part in no_generator]
            alone = list(dict.fromkeys(
                p["bus"] for _, p in parts
                if p["buses"] == 1 and network.buses.at[p["bus"], "carrier"] in ("", "AC")))
            fed_by_links = [(hours, p) for hours, p in parts if p["buses"] > 1]
            ok_hours = network.snapshots[np.array([x is True for x in oks])]
            for hours, part in fed_by_links:
                power = part.pop("power").abs()
                power = power[power.index.isin(ok_hours)]
                part["max_mw"] = None if power.empty else float(power.max())
                phase(f"Stage 2: No generator in the part around bus '{part['bus']}' ({part['buses']} buses): "
                      "the flow balances it there"
                      + (f", up to {part['max_mw']:.4g} MW." if not power.empty else "."))
            fed_by_links = [part for _, part in fed_by_links]
        except Exception as exc:
            # Per-snapshot non-convergence shouldn't raise — but bad config (e.g.
            # zero-impedance lines, missing slack) does. Surface and re-raise so
            # the caller's `[PHASE] Failed` branch picks it up.
            phase(f"Stage 2: AC PF errored before completion: {exc}")
            raise
    finally:
        # Revert *_t.p_set so autosave writes a clean network. PyPSA's PF has
        # already consumed p_set as input by this point; the result data
        # lives in *_t.p / *_t.q / buses_t.v_mag_pu etc.
        found = typed_topology(network)  # the flow's own controls, before the typed ones are back
        _restore_dispatch_fix_state(network, dispatch_fix_snapshot)

    # The slack bus the flow used on the picked bus's island. PyPSA takes it from
    # the generators, not from the bus picked above, and never from a unit that
    # is switched off.
    used = None if staged else slack_of[slack_bus]
    if used != slack_bus:
        phase(f"Stage 2: The flow used slack bus '{used}'.")
        slack_bus = str(used)

    # PyPSA's pf() return value: a Dict with 'converged' (DataFrame:
    # snapshots × sub_networks of bool); `_convergence_rows` reads it strictly
    # (missing evidence is unknown, AA-12). Keys are emitted in ISO-T format
    # (e.g. "2026-05-11T00:00:00") to match the format used by
    # `/results/lines.index` etc., so the frontend can correlate
    # convergence to result rows without timestamp normalisation.
    def _iso(ts) -> str:
        """
        ISO format for a snapshot tuple OR Timestamp.

        Multi-period: `ts` is a `(period, timestep)` tuple. Tuples have no
        `.isoformat()` so the previous `str(ts)` fallback produced garbage
        like "(2026, Timestamp('...'))" — the same bug P1 fixed for the
        /results/* TS payloads. Here we just return the timestep ISO; the
        period is carried separately in the parallel `converged_per_snapshot`
        list (see below).
        """
        if isinstance(ts, tuple) and len(ts) == 2:
            t = ts[1]
            return t.isoformat() if hasattr(t, "isoformat") else str(t)
        return ts.isoformat() if hasattr(ts, "isoformat") else str(ts)

    def _period(ts):
        """Period level for a snapshot tuple; None for flat snapshots."""
        if isinstance(ts, tuple) and len(ts) == 2:
            try:
                return int(ts[0])
            except (TypeError, ValueError):
                return str(ts[0])
        return None

    # converged_map is the legacy `{iso: bool | None}` dict, kept for backward
    # compatibility with consumers that don't care about multi-period (the
    # convergence-bar KPI in the status section). We ALSO emit a parallel
    # list `ac_pf_convergence_list` of {snapshot, period, ok} so the
    # multi-period UI can disambiguate same-iso entries from different
    # periods. Frontend should prefer the list and treat the dict as a
    # convenience for sub-renders. `ok` is True, False or None (unknown).
    converged_list: list[dict] = [
        {"snapshot": _iso(sn), "period": _period(sn), "ok": ok}
        for sn, ok in zip(network.snapshots, oks)
    ]
    converged_map: dict[str, bool | None] = {row["snapshot"]: row["ok"] for row in converged_list}

    # While any snapshot is unknown the run has no converged count: a k of n
    # beside unknown rows would claim convergence nobody proved, and the sealed
    # run then carries its total alone (run_evidence: not known to have converged).
    n_total = len(network.snapshots)
    n_unknown = sum(1 for ok in oks if ok is None)
    n_ok = None if n_unknown else sum(1 for ok in oks if ok is True)
    if n_unknown:
        phase(f"Stage 2: AC PF complete — convergence unknown for {n_unknown} of {n_total} snapshot(s).")
    else:
        phase(f"Stage 2: AC PF complete — {n_ok}/{n_total} snapshot(s) converged.")

    # 6. Snapshot AC PF result state.
    ac_pf_snapshot = _snapshot_result_state(network)
    balancing = _balancing(network, lp_dispatch, oks)
    above_rating = _above_rating(network, lp_dispatch, oks)
    pf_reactive.say(kept_limits, phase)
    reactive = _reactive(network, oks, kept_limits)
    periods = _stage_notes(network, stages, lp_dispatch, oks) if staged else None
    if staged:
        slack_bus = _slack_by_period(stages)
    # After every line that reads the flow's sub-networks. A staged flow keeps no answer in the columns: each period
    # had its own.
    put_back(network, typed, {} if staged else found)

    return {
        "lopf_results": lopf_snapshot,
        "ac_pf_results": ac_pf_snapshot,
        "ac_pf_convergence": converged_map,
        "ac_pf_convergence_list": converged_list,
        "ac_pf_slack_bus_used": slack_bus,
        "ac_pf_stripped_voll_slacks": stripped,
        # DGS-SEED-1: transformers whose phase shift made the flow start from
        # lpf() (`pf(use_seed=True)`); empty when it started flat.
        "ac_pf_seeded_by": seeded_by,
        # What the flow did that the optimisation did not (E2-03, E2-05).
        "ac_pf_notes": {**load_notes, "balancing": balancing, "above_rating": above_rating, "reactive": reactive,
                        "without_generator": fed_by_links, "single_buses": alone,
                        **({"periods": periods} if staged else {})},
        "ac_pf_converged_count": n_ok,
        "ac_pf_unknown_count": n_unknown,
        "ac_pf_total_snapshots": n_total,
        "ac_pf_network_revision": revision,
    }


