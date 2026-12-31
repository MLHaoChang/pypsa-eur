"""Detailed-grid -> PyPSA nodal converter + UC dispatch producer.
Nodal = identity region map: every PyPSA element name equals the canonical
detailed-grid name. The only module allowed to import pypsa."""
import re
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import pypsa

from gridspine.handoff import raw_writer as RAW
from gridspine.netcdf_lock import netcdf_lock
from gridspine.producers import inactive_parts
from gridspine.producers.service_years import activity_mask
from gridspine.producers.unsolved_hours import has_unsolved_hours
from gridspine.schema.contracts import ContractError
from gridspine.static import lodf as LODF
from gridspine.static import series_caps as SC

inactive_parts.install()

# Normalised daily load shape (24 h), peak = 1.0 at hour 19. Ledgered
# assumption: synthetic shape for the vertical slice; real studies supply
# measured series.
LOAD_SHAPE = [
    0.62, 0.58, 0.56, 0.45, 0.56, 0.60, 0.68, 0.78, 0.86, 0.90, 0.92, 0.93,
    0.92, 0.90, 0.89, 0.90, 0.93, 0.97, 0.99, 1.00, 0.94, 0.86, 0.76, 0.67,
]

EXT_GRID_P_NOM_MW = 3000.0
EXT_GRID_MARGINAL_COST = 80.0  # EUR/MWh — import priced above all thermal units

# EUR/MWh. Not zero on purpose: a zero-cost renewable makes every curtailment
# pattern that spills the same energy cost-identical, so the solver picks one
# arbitrarily and the dispatch table stops being reproducible run to run. A
# small positive cost breaks that tie while keeping RES below every thermal
# unit (cheapest thermal is 10.0), so merit order is unchanged.
RES_MARGINAL_COST = 0.5

MIN_UP_TIME_H = 2
MIN_DOWN_TIME_H = 2

#: The ``n.meta`` key of the export's notes (GC-01f slice 6): what it assumed
#: or left out for each series capacitor. Set only on a net with one, so a
#: cap-free network, and its netCDF, are unchanged.
NOTES = "gridspine_notes"
_WHAT = "PyPSA nodal export"


def _profile(series, snapshots: int, what: str) -> np.ndarray:
    """Length-checked per-unit profile -> plain array aligned to the snapshots.

    Alignment is POSITIONAL, by way of dropping the index. The profile modules
    index by hour-of-year and the network by `range(snapshots)`, so the two
    agree today; discarding the index rather than reindexing onto it means a
    caller who supplies a shifted or datetime-indexed series still gets hour i
    of the profile at snapshot i, instead of a silently all-NaN column that
    would read downstream as a unit that never generates.
    """
    values = np.asarray(series, dtype=float)
    if values.ndim != 1 or len(values) != snapshots:
        raise ContractError(
            f"{what}: expected {snapshots} values, got {len(values)}"
        )
    if not np.isfinite(values).all():
        raise ContractError(f"{what}: non-finite values")
    return values


def _res_rows(net, res_cf, snapshots: int):
    """(name, bus_idx, p_nom, cf array) per sgen row, or raise.

    A missing key is a ContractError rather than a zero profile: a RES unit that
    silently generates nothing still occupies its bus, still enters the dispatch
    table with status 0, and would push the ranking stage's residual-load and
    curtailment figures the wrong way with nothing in the artifacts to show why.
    An UNKNOWN key is rejected for the same reason from the other side — a
    typo'd `res_cf` key would otherwise be dropped in silence while the sgen it
    was meant for reports missing.
    """
    sgen = getattr(net, "sgen", None)
    have = dict(res_cf or {})
    if sgen is None or len(sgen) == 0:
        if have:
            raise ContractError(
                f"res_cf names units the net has no sgen for: {sorted(have)}"
            )
        return []

    names = list(sgen["name"])
    missing = [u for u in names if u not in have]
    if missing:
        raise ContractError(f"res_cf is missing a profile for sgen: {missing}")
    unknown = sorted(set(have) - set(names))
    if unknown:
        raise ContractError(f"res_cf names units the net has no sgen for: {unknown}")

    return [
        (s["name"], s["bus"], float(s["p_mw"]),
         _profile(have[s["name"]], snapshots, f"res_cf[{s['name']}]"))
        for _, s in sgen.iterrows()
    ]


def to_pypsa(net, snapshots=24, load_shape=None, res_cf=None) -> pypsa.Network:
    """Detailed grid -> PyPSA nodal network.

    `snapshots` is a COUNT (the network gets `range(count)`, as every study so
    far) or an INDEX — a `DatetimeIndex` for a network that will live in the
    GUI, whose templates and results views expect one. Profiles align
    positionally either way (`_profile`), so the two calls build the same
    numbers under different labels; `tests/gridspine/test_network_source.py`
    holds that.

    `load_shape=None` is the increment-1 default: the 24 h `LOAD_SHAPE`, so the
    two-argument call is unchanged. Supplying a `load_shape` of length
    `snapshots` replaces it (year-long profiles come in this way).

    `res_cf` maps every `net.sgen` canonical name to its per-hour capacity
    factor. The sgen rows become non-committable Generators with `p_max_pu` set
    to the capacity factor, so they are curtailable but never dispatchable
    above the resource.

    Series capacitors (GC-01f slice 6), on `ingest/dgs_import`'s convention for
    an `ElmScap`: each is a Line named after it, `series_cap` True, r and
    x = -Xc in ohm at its bus kV (`raw_writer.cap_pu`), `s_nom` inf (no rating
    in the net, so it never binds). One whose buses a closed bus-bus switch
    joins is its bypass: not written, and its two buses are one bus (the
    lower-indexed one's name, `series_caps.fused`) that their elements move to;
    a 1e-8 pu tie (`raw_writer.BYPASS_X_PU`) would leave about P x 1e-8 rad
    across it. One out of service with its bypass open is left out, since
    PyPSA's optimize keeps an inactive Line in its KVL cycles. Each is named in
    `n.meta[NOTES]`. A capacitor whose loop resonates in DC is refused by name
    before anything solves (`lodf.refuse_resonance`). The `series_cap` column
    and the notes exist only on a net with a capacitor.

    Known edge: a merged bus breaks the identity map for the elements moved
    onto it; `to_loads_table` and `tables_from_network` refuse it by name.
    Known edge (GC-01r): no other bus-bus switch and no `in_service` flag is
    read, so an out-of-service element stays in the LOPF and a closed switch
    that joins no capacitor leaves its buses apart.
    """
    n = pypsa.Network()
    if isinstance(snapshots, (int, np.integer)) and not isinstance(snapshots, bool):
        n.set_snapshots(range(int(snapshots)))
    else:
        n.set_snapshots(pd.Index(snapshots))
    snapshots = len(n.snapshots)
    bus_name = net.bus["name"]

    res = _res_rows(net, res_cf, snapshots)
    caps, merged, notes = _series_caps(net)
    if merged:  # the elements of a merged bus move to the bus it is part of
        bus_name = bus_name.copy()
        for b, rep in merged.items():
            bus_name.at[b] = net.bus.at[rep, "name"]

    for i, b in net.bus.iterrows():
        if merged.get(i, i) == i:
            n.add("Bus", b["name"], v_nom=b["vn_kv"])

    for i, ln in net.line.iterrows():
        vn = net.bus.at[ln["from_bus"], "vn_kv"]
        n.add(
            "Line", f"L_{i:02d}",
            bus0=bus_name.at[ln["from_bus"]], bus1=bus_name.at[ln["to_bus"]],
            r=ln["r_ohm_per_km"] * ln["length_km"] / ln["parallel"],
            x=ln["x_ohm_per_km"] * ln["length_km"] / ln["parallel"],
            s_nom=np.sqrt(3) * vn * ln["max_i_ka"] * ln["parallel"],
        )

    for i, tr in net.trafo.iterrows():
        n.add(
            "Transformer", f"T_{i:02d}",
            bus0=bus_name.at[tr["hv_bus"]], bus1=bus_name.at[tr["lv_bus"]],
            s_nom=tr["sn_mva"], x=tr["vk_percent"] / 100.0,
            r=tr["vkr_percent"] / 100.0, tap_ratio=1.0, model="t",
        )

    for name, a, b, r, x in caps:
        n.add(
            "Line",
            name,
            bus0=bus_name.at[a],
            bus1=bus_name.at[b],
            r=r,
            x=x,
            s_nom=np.inf,
        )
    if caps:
        n.lines["series_cap"] = n.lines.index.isin([c[0] for c in caps])
        _refuse_resonance(n, {c[0] for c in caps})
    if notes:
        n.meta[NOTES] = notes

    per_bus = net.load.groupby("bus")["p_mw"].sum()
    if load_shape is None:
        shape = pd.Series(LOAD_SHAPE[:snapshots], index=n.snapshots)
    else:
        shape = pd.Series(
            _profile(load_shape, snapshots, "load_shape"),
            index=n.snapshots,
        )
    for b, p in per_bus.items():
        n.add(
            "Load",
            f"LD_{net.bus.at[b, 'name']}",
            bus=bus_name.at[b],
            p_set=shape * float(p),
        )

    for i, (_, g) in enumerate(net.gen.iterrows()):
        p_nom = g.get("max_p_mw", np.nan)
        if not np.isfinite(p_nom) or p_nom <= 0:
            p_nom = 1.2 * g["p_mw"]
        n.add(
            "Generator", g["name"], bus=bus_name.at[g["bus"]],
            p_nom=float(p_nom), committable=True, p_min_pu=0.3,
            min_up_time=MIN_UP_TIME_H, min_down_time=MIN_DOWN_TIME_H,
            start_up_cost=1000.0,
            marginal_cost=10.0 + 4.0 * i,
        )

    for _, e in net.ext_grid.iterrows():
        n.add("Generator", e["name"], bus=bus_name.at[e["bus"]],
              p_nom=EXT_GRID_P_NOM_MW, committable=False,
              marginal_cost=EXT_GRID_MARGINAL_COST)

    for name, bus, p_nom, cf in res:
        n.add(
            "Generator", name, bus=bus_name.at[bus],
            p_nom=p_nom, committable=False,
            marginal_cost=RES_MARGINAL_COST,
            # p_min_pu stays at its 0.0 default: the resource is an upper
            # bound, so spilling it is always feasible (curtailable).
            p_max_pu=pd.Series(cf, index=n.snapshots),
        )
    return n


def add_ac_data(n, net) -> None:
    """Give a network of ``to_pypsa`` what an AC power flow reads and a dispatch does not: which machines hold the
    voltage, at what value and with what reactive limits, the loads' Mvar, line charging and transformer taps.

    Separate from ``to_pypsa``, so the planning study's network stays as it is: a tap also shifts the flows of a
    linear dispatch a little. The Mvar follow each load's own MW shape. Known edges: a machine that the dispatch
    switched off still holds its voltage, and PyPSA's flow does not keep to the reactive limits.

    What it cannot give is refused by name: a machine or a load on a bus that ``n`` does not have (a closed switch
    merged it into another), a shunt, and a transformer that shifts the phase.
    """
    name = net.bus["name"]
    used = pd.concat([t["bus"] for t in (net.gen, net.ext_grid, net.load)]).drop_duplicates()
    left_out = [
        f"bus {b} (not in the PyPSA network)" for b in name[used] if b not in n.buses.index
    ]
    left_out += [f"shunt at bus {name.at[b]}" for b in net.shunt.loc[net.shunt["in_service"], "bus"]]
    shift = net.trafo["shift_degree"].fillna(0.0) != 0
    left_out += [f"phase shift of transformer T_{i:02d}" for i in net.trafo.index[shift]]
    if left_out:
        raise ContractError(f"no AC power flow data for: {', '.join(map(str, left_out))}")
    for table, control in ((net.gen, "PV"), (net.ext_grid, "Slack")):
        for _, g in table.iterrows():
            n.generators.at[g["name"], "control"] = control
            for side in ("min", "max"):
                if np.isfinite(limit := g.get(f"{side}_q_mvar", np.nan)):
                    n.generators.at[g["name"], f"q_{side}_mvar"] = float(limit)
            n.buses.at[name.at[g["bus"]], "v_mag_pu_set"] = float(g["vm_pu"])
    for bus, load in net.load.groupby("bus")[["p_mw", "q_mvar"]].sum().iterrows():
        unit = f"LD_{name.at[bus]}"
        if load["p_mw"]:
            n.loads_t.q_set[unit] = n.loads_t.p_set[unit] * load["q_mvar"] / load["p_mw"]
        else:
            n.loads.at[unit, "q_set"] = float(load["q_mvar"])
    for i, ln in net.line.iterrows():
        farad = ln["c_nf_per_km"] * 1e-9 * ln["length_km"] * ln["parallel"]
        n.lines.at[f"L_{i:02d}", "b"] = 2 * np.pi * net.f_hz * farad
    for i, tr in net.trafo.iterrows():
        if np.isfinite(tr["tap_pos"]) and np.isfinite(tr["tap_step_percent"]):
            steps = tr["tap_pos"] - tr["tap_neutral"]
            n.transformers.at[f"T_{i:02d}", "tap_ratio"] = 1.0 + steps * tr["tap_step_percent"] / 100.0
            n.transformers.at[f"T_{i:02d}", "tap_side"] = 1 if tr["tap_side"] == "lv" else 0


def _series_caps(net):
    """
    ``([(name, from bus, to bus, r ohm, x ohm)] to write, {bus: merged into},
    notes)`` for the series capacitors of ``net``, in impedance order; see
    ``to_pypsa``. Every one is checked as the RAW writer checks it.
    """
    joined = SC._switched(net)
    write, shorts, notes = [], [], []
    for k, sc in SC.series_caps(net, live_only=False).iterrows():
        name, a, b = str(sc["name"]), int(sc["from_bus"]), int(sc["to_bus"])
        r, x = RAW.cap_pu(net, k, _WHAT)  # pu on SBASE
        if frozenset((a, b)) in joined:
            shorts.append((name, a, b, None))
            notes.append(name)  # worded below, once the merged bus is known
        elif bool(sc["in_service"]):
            z_base = float(net.bus.at[a, "vn_kv"]) ** 2 / RAW.SBASE_MVA
            write.append((name, a, b, r * z_base, x * z_base))
            notes.append(
                f"series capacitor {name}: rating assumed: s_nom inf, never binding "
                "(the net gives a capacitor no rating)"
            )
        else:
            notes.append(
                f"series capacitor {name}: out of service with its bypass open, so not written "
                "(PyPSA 1.1's optimize keeps an inactive line in its KVL cycles)"
            )
    merged = SC.fused(shorts)
    names = net.bus["name"]
    for name, a, b, _ in shorts:
        ends = " and ".join(sorted(map(str, (names.at[a], names.at[b]))))
        notes[notes.index(name)] = (
            f"series capacitor {name}: its bypass is closed, so it is not written and buses "
            f"{ends} are one bus {names.at[merged[a]]} (a {RAW.BYPASS_X_PU:g} pu bypass tie "
            f"would leave about P x {RAW.BYPASS_X_PU:g} rad across it)"
        )
    return write, merged, notes


def _refuse_resonance(n: pypsa.Network, caps: set) -> None:
    """
    Refuse by name, before anything solves, each capacitor Line in ``caps``
    whose loop resonates in DC (``lodf.refuse_resonance`` on its ``D[k, k]``
    from the B matrix of its sub-network; NaN when the matrix is exactly
    singular). Works on a copy, so ``n`` gets no topology.
    """
    m = n.copy()
    m.determine_network_topology()
    names, dkk = [], []
    for sn in m.sub_networks["obj"]:
        branches = list(sn.branches_i())
        if not any(t == "Line" and c in caps for t, c in branches):
            continue
        sn.calculate_B_H()
        B, H = sn.B.toarray(), sn.H.toarray()
        b_inv = np.zeros_like(B)  # the slack is bus 0 of buses_o
        try:
            b_inv[1:, 1:] = np.linalg.inv(B[1:, 1:])
        except np.linalg.LinAlgError:
            b_inv[:] = np.nan
        ptdf = H @ b_inv
        pos = {bus: i for i, bus in enumerate(sn.buses_o)}
        for j, (t, c) in enumerate(branches):
            if t == "Line" and c in caps:
                ends = m.lines.loc[c, ["bus0", "bus1"]]
                names.append(c)
                dkk.append(ptdf[j, pos[ends["bus0"]]] - ptdf[j, pos[ends["bus1"]]])
    LODF.refuse_resonance(_WHAT, names, dkk)


def _refuse_merged_away(n: pypsa.Network, net) -> None:
    """
    Refuse, naming them, the loads and units on a bus of ``net`` that
    ``to_pypsa`` merged into another (a series capacitor's closed bypass):
    they sit on a bus ``n`` does not have, so the identity map the planning
    stages key on (load by bus, unit by bus) cannot hold.
    """
    gone = net.bus.index[~net.bus["name"].isin(n.buses.index)]
    if gone.empty:
        return
    names = net.bus["name"]
    loads = sorted(f"LD_{names.at[b]}" for b in set(net.load["bus"]) & set(gone))
    units = sorted(
        str(name)
        for tbl in ("gen", "ext_grid", "sgen")
        if tbl in net
        for name, bus in zip(net[tbl]["name"], net[tbl]["bus"])
        if bus in gone
    )
    if loads or units:
        raise ContractError(
            f"{_WHAT} merged bus(es) {sorted(map(str, names.loc[gone]))} into another bus "
            f"(a series capacitor's closed bypass), so the identity map cannot hold for "
            f"the loads on them {loads}, units on them {units}; open the bypass or move them"
        )


def to_loads_table(n: pypsa.Network, net, demand: pd.DataFrame = None) -> pd.DataFrame:
    """Solved-or-unsolved PyPSA network + its source grid -> validated LoadsTable.

    Rows are (bus, hour, p_mw, q_mvar) — one per PyPSA Load per snapshot, keyed
    by the canonical BUS name rather than the load name, because that is the
    key stage 2 sets `net.load` on and the key `ranking.metrics` aggregates by.

    Two arguments, not one. `p_mw` comes from the loads' `p_set`, which is the
    whole of what the dispatch model knows about demand: PyPSA solves a real-
    power problem and carries no reactive load at all. Q therefore has to come
    from the detailed grid, and `net` is the only place it exists.

    `demand` replaces `p_set` for a solved project: what the solve served
    (`_solved_demand`), which load growth makes different from what is stated.

    LEDGER ASSUMPTION — CONSTANT POWER FACTOR. `q_mvar` is the bus's native
    pandapower Q scaled by the same factor the hour applies to its P, i.e.
    `q = p * (Q_native / P_native)` per bus. The power factor of every bus is
    thus held at its case39 value for all 8760 hours. Real demand's power
    factor moves with the load mix, so this is an assumption and not a
    measurement; it is recorded in the driver's manifest ledger.

    A bus whose native P is zero has no defined ratio and takes `q = 0.0`
    rather than a division result: the alternative is an inf or a NaN, and
    `validate_loads` would (correctly) refuse the table either way, turning a
    degenerate but harmless input into a hard stop three lines later.
    """
    from gridspine.schema.dispatch import validate_loads

    _refuse_merged_away(n, net)
    bus_name = net.bus["name"]
    native = net.load.groupby("bus")[["p_mw", "q_mvar"]].sum()
    ratio = {}
    for bus_idx, rec in native.iterrows():
        p_native = float(rec["p_mw"])
        ratio[bus_name.at[bus_idx]] = (
            float(rec["q_mvar"]) / p_native if p_native != 0.0 else 0.0
        )

    # A load with one constant value has no column in `loads_t.p_set`.
    p_set = n.get_switchable_as_dense("Load", "p_set") if demand is None else demand
    bus_of = n.loads["bus"]
    missing = sorted(set(bus_of) - set(ratio))
    if missing:
        raise ContractError(
            f"PyPSA loads sit on buses the source grid has no load for: {missing}"
        )
    # And the other direction, which went unchecked: a network that has LOST a
    # load (deleted in the GUI, or never carried) produces a table covering all
    # but that bus. It parses, it validates, and `snapshot_metrics` then ranks
    # the year on a `load_mw` short by that whole bus — until `apply_snapshot`
    # refuses it three stages later, under the `loadflow` stage, for a defect
    # that belongs to this producer. The external producer checks both
    # directions of exactly this correspondence (`_check_load_buses`).
    unmentioned = sorted(set(ratio) - set(bus_of))
    if unmentioned:
        raise ContractError(
            "the source grid carries load at buses the PyPSA network has no load "
            f"for: {unmentioned} — the demand table would be short by them at "
            "every hour"
        )

    rows = []
    for hour, snap in enumerate(n.snapshots):
        for load_name in p_set.columns:
            bus = bus_of.at[load_name]
            p_mw = float(p_set.at[snap, load_name])
            rows.append({
                "bus": bus,
                "hour": hour,
                "p_mw": p_mw,
                "q_mvar": p_mw * ratio[bus],
            })
    return validate_loads(pd.DataFrame(rows))


_STATUS_P_TOL_MW = 1e-4


def _uc_options(n: pypsa.Network) -> dict:
    """HiGHS options for ``n``: with on/off units no presolve, since with it
    HiGHS can report a wrong optimum (E1-39)."""
    switched = n.generators["committable"].any() or n.links["committable"].any()
    return {"presolve": "off"} if switched else {}


def run_uc(n: pypsa.Network) -> pypsa.Network:
    status, condition = n.optimize(solver_name="highs",
                                   solver_options=_uc_options(n))
    if condition != "optimal":
        raise RuntimeError(f"UC solve not optimal: {status}/{condition}")
    return n


def _rounded_status(n: pypsa.Network, sns) -> pd.DataFrame:
    """Solved commitment over `sns`, snapped to exact 0/1.

    Load-bearing, not cosmetic. PyPSA derives the next window's
    `up_time_before` by testing `status.cumsum() == 1, 2, 3, ...` on the frozen
    values, and reads "is this unit up" as `astype(bool)`. A MIP feasibility
    tolerance of 1e-6 means HiGHS may hand back 0.9999999 for a committed unit;
    that compares unequal to 1 in the cumsum test, so the trailing run measures
    as ZERO hours and the seam constraint silently disappears — while
    `astype(bool)` still reads 1e-9 as "up". Rounding once, here, is what makes
    the carried statuses mean what the constraint assumes they mean.
    """
    return n.generators_t.status.loc[sns].round().astype(float)


def _write_status(n: pypsa.Network, frozen: pd.DataFrame) -> None:
    """Publish the frozen statuses where PyPSA's seam logic reads them.

    `define_committable_variables_constraints` looks at
    `n.generators_t.status` for the snapshots BEFORE the window it is solving
    and turns the trailing run into `up_time_before` / `down_time_before`. So
    writing this frame IS the freeze: nothing else carries commitment across a
    window boundary. Hours at or after the window start are written as 0 and
    are re-solved, which is what makes the overlap an overlap.
    """
    full = pd.DataFrame(0.0, index=n.snapshots, columns=n.generators.index)
    if not frozen.empty:
        full.loc[frozen.index, frozen.columns] = frozen
    n.generators_t["status"] = full


# Relative MIP gap for the rolling solve. Measured on case39_res (9 committable
# units, 46 lines), exact solves to proven optimality: 24 h = 6.0 s, 48 h =
# 32.0 s, 72 h = 488.4 s — superlinear, so a 168 h window never finishes. The
# same 168 h window closes to 1 % in 21 s. The gap is an OPTIMALITY tolerance,
# not a feasibility one: min_up_time, min_down_time, p_min_pu and the energy
# balance are hard constraints and hold exactly at any gap, so the seam
# contract is unaffected. `run_uc` (short horizons) stays exact.
DEFAULT_MIP_REL_GAP = 0.01


def run_uc_rolling(
    n: pypsa.Network,
    window: int = 168,
    overlap: int = 24,
    mip_rel_gap: float = DEFAULT_MIP_REL_GAP,
    on_window=None,
    on_start=None,
) -> pypsa.Network:
    """Solve committable UC over `n.snapshots` in overlapping windows.

    Window k covers `[t0, t0 + window)` and the solve advances by
    `window - overlap`, so the last `overlap` hours of every window are thrown
    away and re-solved with the next window's lookahead behind them. Only the
    pre-overlap hours are frozen, and the freeze is carried into the next solve
    through `n.generators_t.status` (see `_write_status`) — which is where
    PyPSA reads the min-up/min-down history from.

    Why the overlap exists: a window that ends at hour T has no idea what
    happens at T+1, so it shuts units down towards its own horizon end to avoid
    paying for fuel it cannot use. Discarding those hours and re-deciding them
    with a fresh window behind them removes that end-of-horizon artefact.

    A window is a real MILP over its own snapshots, so the seam is the only
    place commitment can go wrong; `tests/gridspine/test_producer_year.py`
    asserts run lengths over the ASSEMBLED series for exactly that reason.

    `on_window(done, total)` is called after each window is solved and frozen —
    the only progress this loop can honestly report, since a window is one
    MILP. A caller that wants to stop raises from it (the driver's `Progress`
    does exactly that): the next window is never started and nothing partial
    is written, because the dispatch table is assembled only at the end.

    `on_start(n_windows)` is called once, before the first window is solved, so
    a caller knows the total while that first MILP runs; it is not progress,
    and `on_window` is still called exactly `n_windows` times.
    """
    if window <= 0 or window % 24 != 0:
        raise ContractError(
            f"window must be a positive whole number of days, got {window}"
        )
    if overlap < 0 or overlap >= window:
        raise ContractError(
            f"overlap must satisfy 0 <= overlap < window={window}, got {overlap}"
        )
    if not (0.0 <= mip_rel_gap < 1.0):
        raise ContractError(
            f"mip_rel_gap must satisfy 0 <= gap < 1, got {mip_rel_gap}"
        )

    sns = n.snapshots
    step = window - overlap
    n_windows = 1 + -(-max(0, len(sns) - window) // step)   # ceil division
    frozen_status, dispatch = [], []
    t0 = 0
    solved = 0
    if on_start is not None:
        on_start(n_windows)
    while True:
        w_sns = sns[t0:t0 + window]
        status, condition = n.optimize(
            w_sns, solver_name="highs",
            solver_options={"mip_rel_gap": mip_rel_gap, **_uc_options(n)},
        )
        if condition != "optimal":
            raise RuntimeError(
                f"UC solve not optimal in window [{t0}, {t0 + len(w_sns)}) "
                f"of {len(sns)}: {status}/{condition}"
            )
        last = t0 + window >= len(sns)
        # Keep the whole window only when there is no next window to re-solve
        # its tail; otherwise keep the pre-overlap hours and drop the rest.
        keep = w_sns if last else sns[t0:t0 + step]
        frozen_status.append(_rounded_status(n, keep))
        dispatch.append(n.generators_t.p.loc[keep])
        solved += 1
        if on_window is not None:
            on_window(solved, n_windows)
        if last:
            break
        t0 += step
        _write_status(n, pd.concat(frozen_status))

    # Assemble explicitly rather than trusting whatever the last window left in
    # the network: every hour comes from the window that owned it.
    n.generators_t["status"] = pd.concat(frozen_status).reindex(sns)
    n.generators_t["p"] = pd.concat(dispatch).reindex(sns)
    return n


def _saved(n: pypsa.Network, component: str, attr: str) -> pd.DataFrame:
    """A solved series as the file has it, for every element and snapshot. An
    element without a column, and a series that was emptied, read as 0; a NaN
    stays."""
    c = n.c[component]
    p = c.dynamic.get(attr, pd.DataFrame())
    if p.empty:
        p = pd.DataFrame(0.0, index=n.snapshots, columns=c.static.index)
    return p.reindex(columns=c.static.index, fill_value=0.0)


def _solved(n: pypsa.Network, component: str, attr: str) -> pd.DataFrame:
    """`_saved`, and 0 where the element is not in service. PyPSA writes only the
    elements a solve had, so one switched off since an earlier solve still
    carries that solve's values."""
    return _saved(n, component, attr).where(activity_mask(n, component), 0.0)


def to_dispatch_table(n: pypsa.Network) -> pd.DataFrame:
    """Solved network -> validated DispatchTable.

    `q_mvar = 0.0` for every row: generators enter the load flow as PV nodes,
    so Q is a load-flow RESULT, not a dispatch decision (ledgered assumption).
    Non-committable units carry no `status` variable, so their commitment is
    inferred from output: status 1 iff |p| exceeds the tolerance. A unit that is
    not in service in an hour has status 0 there, whatever an earlier solve left.
    """
    from gridspine.schema.dispatch import validate_dispatch

    rows = []
    in_service = activity_mask(n, "Generator")
    p = n.generators_t.p.where(in_service, 0.0)
    committable = n.generators["committable"]
    status_t = getattr(n.generators_t, "status", pd.DataFrame())
    for hour, snap in enumerate(n.snapshots):
        for unit in n.generators.index:
            p_mw = float(p.at[snap, unit])
            if not in_service.at[snap, unit]:
                st = 0
            elif committable.at[unit] and unit in status_t.columns:
                st = int(round(float(status_t.at[snap, unit])))
            else:
                st = 1 if abs(p_mw) > _STATUS_P_TOL_MW else 0
            if st == 0:
                p_mw = 0.0  # zero out solver residuals below tolerance
            rows.append({"unit_id": unit, "hour": hour, "p_mw": p_mw,
                         "q_mvar": 0.0, "status": st})
    return validate_dispatch(pd.DataFrame(rows))


# --------------------------------------------------------------------------
# A solved network as the dispatch source (increment 5, D3)
# --------------------------------------------------------------------------

#: Recorded in the manifest's `dispatch_source.commitment`. Measured 2026-09-08
#: on a netcdf round-trip: PyPSA writes `generators_t.status` when at least one
#: unit ever departs from the default (1), and writes NOTHING when every unit
#: is on at every hour — then the saved project carries no commitment column
#: and `to_dispatch_table` infers it from output. Exact for these units: a
#: committed case39 machine runs at >= 30 % of p_nom (`p_min_pu=0.3`), so
#: "producing" and "committed" coincide.
COMMITMENT_SOLVED = "from generators_t.status of the solved network"
COMMITMENT_INFERRED = (
    "inferred from p_mw (status = 1 iff |p_mw| > 1e-4 MW): the saved network "
    "carries no commitment status; exact for case39 units (p_min_pu = 0.3)"
)


def _commitment_note(n: pypsa.Network) -> str:
    status = getattr(n.generators_t, "status", pd.DataFrame())
    committable = [u for u in n.generators.index if bool(n.generators.at[u, "committable"])]
    inferred = [u for u in committable if u not in status.columns]
    if not inferred:
        return COMMITMENT_SOLVED
    if len(inferred) == len(committable):
        return COMMITMENT_INFERRED
    return f"{COMMITMENT_SOLVED} for {sorted(set(committable) - set(inferred))}; {COMMITMENT_INFERRED} for {inferred}"


def load_solved_network(path) -> pypsa.Network:
    """Read a saved network. Existence is a ContractError here rather than a
    FileNotFoundError three frames down, because the path came from a config."""
    path = Path(path)
    if not path.is_file():
        raise ContractError(
            f"dispatch source network not found: {path} (expected a saved network.nc)"
        )
    with netcdf_lock():
        return pypsa.Network(str(path))


# What the tables cannot carry (GridSpine coherence 10). The study knows
# machines and per-bus demand; a battery, a store or a process link has a row
# in neither table and no fault, outage or RAW/DYR data further on. One that
# exchanges power is refused by name, one that does not is named as left out.

#: MW: the largest exchange of an element that still counts as none, and the
#: largest hourly gap that still counts as balanced.
UNMAPPED_TOL_MW = 0.1
BALANCE_TOL_MW = 0.1

#: MW: the largest difference between the demand a load states and the demand it
#: was solved with that still counts as none (rounding in the saved file).
DEMAND_TOL_MW = 0.001

#: Elements a message names before it counts the rest.
NAMED_AT_MOST = 5

#: Component -> (what the user reads, the attribute that holds its size, unit).
_UNMAPPED = {
    "StorageUnit": ("Storage unit", "p_nom", "MW"),
    "Store": ("Store", "e_nom", "MWh"),
    "Link": ("Link", "p_nom", "MW"),
}


def hour_label(n: pypsa.Network, hour: int) -> str:
    """The table's running hour, with the project's own snapshot beside it."""
    snap = n.snapshots[hour]
    if isinstance(snap, tuple):
        period, step = snap
        return f"hour {hour} (period {period}, snapshot {step})"
    return f"hour {hour} (snapshot {snap})"


def _ac_grid(n: pypsa.Network, net) -> set:
    """The detailed grid's buses and all that Lines and Transformers join to them."""
    names = set(net.bus["name"].astype(str))
    joined = nx.connected_components(n.graph(["Line", "Transformer"]))
    return set().union(*(c for c in joined if c & names))


def _unmapped_elements(n: pypsa.Network, net) -> list:
    """Every StorageUnit, Store and Link with a terminal on the AC grid.

    `mw` is the solved injection per grid bus, bus-side, so efficiency is
    already in it: +p of a StorageUnit or Store, -p_i at port i of a Link. A
    saved network keeps no column for an all-zero series, so zero here means
    "no solved power" and cannot be told from "added after the solve". `left`
    is the same for the hours the element is not in service: what a solve
    before that left in the file.
    """
    on_grid = _ac_grid(n, net)
    found = []
    for component, (kind, size_attr, unit) in _UNMAPPED.items():
        static, in_service = n.c[component].static, activity_mask(n, component)
        if component == "Link":
            ports = [m[1] for c in static.columns if (m := re.fullmatch(r"bus(\d+)", c))]
            terminals = [(f"bus{i}", f"p{i}", -1.0) for i in ports]
        else:
            terminals = [("bus", "p", 1.0)]
        solved = {p_attr: _saved(n, component, p_attr) for _, p_attr, _ in terminals}
        for name, rec in static.iterrows():
            mw, left = {}, {}
            for bus_attr, p_attr, direction in terminals:
                bus = rec[bus_attr]
                if bus not in on_grid:
                    continue
                p = direction * float(rec.get("sign", 1.0)) * solved[p_attr][name]
                mw[bus] = mw.get(bus, 0.0) + p.where(in_service[name], 0.0)
                left[bus] = left.get(bus, 0.0) + p.mask(in_service[name], 0.0)
            if mw:
                built = rec[f"{size_attr}_opt" if rec[f"{size_attr}_extendable"] else size_attr]
                found.append({
                    "name": str(name), "label": f"{kind} “{name}”", "mw": mw, "left": left,
                    "size": float(built), "unit": unit, "active": bool(rec["active"]),
                    "in_service": bool(in_service[name].any()),
                })
    return found


def _refuse_unmapped(n: pypsa.Network, elements: list) -> None:
    """Refuse, by name, every element that exchanges power and has no row."""
    said, ids = [], []
    for e in elements:
        parts = []
        for bus, mw in e["mw"].items():
            mw = mw.to_numpy(dtype=float)
            if np.isnan(mw).any():
                hour = int(np.isnan(mw).argmax())
                parts.append(f"on {bus} has no solved value at {hour_label(n, hour)}")
            elif np.abs(mw).max(initial=0.0) > UNMAPPED_TOL_MW:
                hour = int(np.abs(mw).argmax())
                verb = "injects" if mw[hour] > 0 else "draws"
                parts.append(f"on {bus} {verb} {abs(mw[hour]):.1f} MW at {hour_label(n, hour)}")
        if parts:
            said.append(f"{e['label']} " + " and ".join(parts))
            ids.append(e["name"])
    if not said:
        return
    refusal = ContractError(
        "The planning study cannot carry these elements of the project, which exchange "
        "power with the grid. The largest value of each is given. "
        + " ".join(f"{sentence}." for sentence in said[:NAMED_AT_MOST])
        + (f" And {len(said) - NAMED_AT_MOST} more." if len(said) > NAMED_AT_MOST else "")
        + " The study has generators and loads only. Without these elements their "
        "power would appear as import from the external grid. Study a project "
        "without them, solved and saved again."
    )
    refusal.element_ids = ids
    raise refusal


def _left_behind(n: pypsa.Network, elements: list) -> int:
    """How many elements, units and loads still have saved power while they are
    out of service."""
    count = sum(any((mw.abs() > UNMAPPED_TOL_MW).any() for mw in e["left"].values()) for e in elements)
    for component in ("Generator", "Load"):
        left = _saved(n, component, "p").mask(activity_mask(n, component), 0.0)
        count += int((left.abs() > UNMAPPED_TOL_MW).any().sum())
    return count


def _solve_unknown(e: dict, balance: dict, alone: bool) -> float:
    """MW saved for an element while it is out of service, when that may have
    been part of the saved solve; else 0.

    The balance settles it for an element that would have left a gap: the tables
    balance without it, so the project was solved again since. A link between
    two grid buses leaves none. Nor may several together, such as the two links
    of a DC line, so the balance settles only the one that is `alone`.
    """
    left = [np.nan_to_num(mw.to_numpy(dtype=float)) for mw in e["left"].values()]
    largest = max(float(np.abs(mw).max(initial=0.0)) for mw in left)
    settled = alone and balance["checked"] and np.abs(np.sum(left, axis=0)).max(initial=0.0) > BALANCE_TOL_MW
    return 0.0 if settled or largest <= UNMAPPED_TOL_MW else largest


def _first_few(sentences: list, one_more: str, more: str) -> list:
    """The first `NAMED_AT_MOST` sentences and one that counts the rest."""
    rest = len(sentences) - NAMED_AT_MOST
    if rest <= 0:
        return sentences
    return [*sentences[:NAMED_AT_MOST], one_more if rest == 1 else more.format(rest)]


def _left_out(n: pypsa.Network, elements: list, balance: dict) -> tuple:
    """`(notes, unchecked)` for the elements that `_refuse_unmapped` let pass."""
    notes, unchecked = [], []
    alone = _left_behind(n, elements) == 1
    for e in elements:
        where = f"{e['label']} on {' and '.join(e['mw'])}"
        if left := _solve_unknown(e, balance, alone):
            state = (
                "switched off in the project" if not e["active"]
                else "outside its build year and lifetime in at least one period"
            )
            unchecked.append(
                f"Not checked: {where} is {state}, but the saved project still has up to {left:.1f} MW "
                "through it then. The study cannot tell whether the project was solved again since. If it was "
                "not, solve it, save it and run the study again."
            )
            if not e["in_service"]:
                continue
        if not e["active"]:
            notes.append(f"{where} is switched off in the project, so it has no part in the study.")
        elif not e["in_service"]:
            notes.append(
                f"{where} is outside its build year and lifetime in every period, so it has no "
                "part in the study."
            )
        elif e["size"] <= 0:
            notes.append(f"{where} has a size of 0 {e['unit']} in the saved solve, so it has no part in the study.")
        else:
            largest = max(float(mw.abs().max()) for mw in e["mw"].values())
            power = f"exchanges at most {largest:.2g} MW" if largest else "has no solved power"
            notes.append(
                f"{where} ({e['size']:g} {e['unit']}) {power} in the saved project. The "
                "study leaves out its fault contribution and its outage."
            )
    return (
        _first_few(
            notes,
            "The study leaves out 1 more storage unit, store or link for reasons like these.",
            "The study leaves out {} more storage units, stores or links for reasons like these.",
        ),
        _first_few(
            unchecked,
            "Not checked: 1 more storage unit, store or link, for the same reason.",
            "Not checked: {} more storage units, stores or links, for the same reason.",
        ),
    )


def _sentence_case(text: str) -> str:
    return text[:1].upper() + text[1:]


def _load_names(n: pypsa.Network, names: list) -> str:
    if len(names) == 1:
        return f"load “{names[0]}”"
    carriers = sorted({str(c) for c in n.loads.loc[names, "carrier"]} - {""})
    shown = ", ".join(f"“{name}”" for name in names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"{len(names)} loads" + (f" of carrier {', '.join(carriers)}" if carriers else "") + f" ({shown})"


def _solved_demand(n: pypsa.Network) -> tuple:
    """`(demand, notes)`: MW per load and snapshot as the project was solved.

    The app scales a load's demand series for the solve, by one factor per
    investment period, and puts the stated series back afterwards. So a factor
    that is constant over a period is accepted and named; the saved file cannot
    tell growth from a uniform edit after the solve. Any other difference from
    the stated demand is such an edit, and is refused: on a project without
    periods, and on a load with one constant value, nothing is ever scaled.
    """
    in_service = n.c["Load"].get_activity_mask()
    unsolved = sorted(set(n.loads.index[in_service.any()]) - set(n.loads_t.p.columns))
    if unsolved:
        refusal = ContractError(
            f"The project is not solved for {_load_names(n, unsolved)}. The saved solve "
            "holds no demand there. Solve the project again and save it."
        )
        refusal.element_ids = unsolved
        raise refusal
    solved = _solved(n, "Load", "p")
    stated = n.get_switchable_as_dense("Load", "p_set").where(in_service, 0.0)
    expected, grown = stated.copy(), {}
    if n.has_investment_periods:
        for period in n.investment_periods:
            for name in n.loads.index.intersection(n.loads_t.p_set.columns):
                s, d = stated[name].loc[period], solved[name].loc[period]
                ratio = (d[s != 0] / s[s != 0]).median()  # NaN when nothing is stated
                if ratio > 0 and ((ratio - 1) * s).abs().max() > DEMAND_TOL_MW:
                    expected.loc[[period], name] *= ratio
                    grown.setdefault((period, f"{ratio:.7g}"), []).append(str(name))

    off = (solved - expected).abs()
    bad = ~(off <= DEMAND_TOL_MW)  # a NaN is a difference
    if bad.to_numpy().any():
        worst = np.where(bad, off.fillna(np.inf), -1.0)
        hour, col = np.unravel_index(int(worst.argmax()), worst.shape)
        name, s, d = str(solved.columns[col]), stated.iat[hour, col], solved.iat[hour, col]
        ratio = f", {d / s:.4g} times that" if s else ""
        others = int(bad.any().sum()) - 1
        period = n.snapshots[hour][0] if n.has_investment_periods else None
        if period is not None and s and not solved[name].loc[period].any():
            cause = (
                "it was edited after the solve, or its growth factor for the period is 0, "
                "which the study cannot carry"
            )
            remedy = "Set a factor above 0 if there is one, solve the project again and save it."
        else:
            cause, remedy = "it was edited after the solve", "Solve the project again and save it."
        refusal = ContractError(
            f"The project's demand is not the demand it was solved with, so {cause}. "
            f"Load “{name}” states {s:.4g} MW at {hour_label(n, hour)} and was solved "
            f"with {d:.4g} MW{ratio}"
            + (f". {others} more load{'s differ' if others > 1 else ' differs'}" if others else "")
            + f". {remedy}"
        )
        refusal.element_ids = [str(c) for c in solved.columns[bad.any()]]
        raise refusal
    return solved, _first_few([
        f"{_sentence_case(_load_names(n, names))} in period {period}: the project was solved with {ratio} times the "
        "stated demand. That is load growth, or a uniform change made after the solve. The saved "
        "file cannot tell them apart. The study uses the demand the project was solved with."
        for (period, ratio), names in grown.items()
    ], "1 more group of loads was solved with another multiple of its stated demand.",
       "{} more groups of loads were solved with another multiple of their stated demand.")


def _grid_losses(n: pypsa.Network, net) -> tuple:
    """`(MW per hour, known)`: what the plan's own branches lost.

    From PyPSA's `loss` series, which only a solve with losses writes and which
    does not depend on generation or load. Not from `p0 + p1`: PyPSA (1.1.2)
    adds the losses of Lines there and not those of Transformers. Not from
    `buses_t.p` either: that is generation minus load, so it closes every gap.
    A later solve without losses leaves the series behind: all NaN when the app
    cleared it, the old values otherwise. The flows of Lines then show none, and
    neither does the series count.
    `known` is False when the flows show losses that no `loss` series records.
    An AC power flow leaves the same trace, and has replaced the dispatch: its
    losses count as a gap.
    """
    on_grid = _ac_grid(n, net)
    none = np.zeros(len(n.snapshots))

    def total(component, attr):
        static = n.c[component].static
        mine = static.index[static["bus0"].isin(on_grid)]
        return _solved(n, component, attr)[mine].sum(axis=1, skipna=False).to_numpy()

    def lost(mw):
        return bool(np.abs(mw).max(initial=0.0) > BALANCE_TOL_MW)

    branches = ("Line", "Transformer")
    loss = {
        c: total(c, "loss")
        for c in branches
        if n.c[c].dynamic.get("loss", pd.DataFrame()).notna().to_numpy().any()
    }
    across = {c: total(c, "p0") + total(c, "p1") for c in branches}
    if lost(loss.get("Line", none)) and not lost(across["Line"]):
        return none, True  # an earlier solve's
    losses = sum(loss.values(), none)
    ac_flow = any(_solved(n, c, "q0").to_numpy().any() for c in branches)
    known = bool(loss) or ac_flow or not lost(sum(across.values()))
    return losses, known


def check_balance(n: pypsa.Network, net, dispatch: pd.DataFrame, loads: pd.DataFrame) -> dict:
    """Generation against load plus the plan's own grid losses, per hour, over
    the two tables. Refuses a gap above `BALANCE_TOL_MW`; returns the largest.

    `checked` is False when the solve had losses that the file does not hold:
    the surplus is then only reported. A deficit is refused all the same.
    """
    hours = range(len(n.snapshots))
    generation = dispatch.groupby("hour")["p_mw"].sum().reindex(hours).to_numpy()
    load = loads.groupby("hour")["p_mw"].sum().reindex(hours).to_numpy()
    losses, known = _grid_losses(n, net)
    gap = generation - load - losses
    bad = ~((gap >= -BALANCE_TOL_MW) & ((gap <= BALANCE_TOL_MW) | (not known)))  # a NaN is a gap
    size = np.where(np.isnan(gap), np.inf, np.abs(gap))
    # A refusal names a refused hour: a surplus that is only reported can be larger.
    hour = int((np.where(bad, size, -1.0) if bad.any() else size).argmax())
    if bad.any():
        raise ContractError(
            f"The saved project does not balance at {hour_label(n, hour)}: "
            f"generation {generation[hour]:.1f} MW, load {load[hour]:.1f} MW, grid "
            f"losses in the solve {round(losses[hour], 1) + 0.0:.1f} MW, gap {gap[hour]:+.1f} MW "
            f"({int(bad.sum())} of {len(hours)} hours do not balance; this is the largest "
            "gap). The load flow would take the gap from the external grid. Possible "
            "causes: the project was edited after the solve, the solve did not serve "
            "all demand (load shedding, demand response), the file still holds grid losses "
            "of an earlier solve, or the saved dispatch is that of an AC power flow and not "
            "of the solve. Solve the project again, save it and run the study again. If "
            "demand was not served, add capacity first."
        )
    return {"checked": known, "largest_gap_mw": round(float(gap[hour]), 6), "hour": hour}


def tables_from_network(n: pypsa.Network, net, registry):
    """Solved PyPSA network -> (DispatchTable, LoadsTable, record).

    The record is what the manifest keeps of the source: `commitment` (how it
    was obtained), `balance` (`check_balance`), `notes`, one for each thing the
    tables do not carry or carry differently from the project, and `unchecked`,
    what could not be checked about them.

    The spec's IDENTITY MAP, checked rather than assumed. Everything after the
    dispatch is the detailed grid `net`, so the network is a source exactly
    when its generators are that grid's units:

    - the same unit ids in BOTH directions — a unit the network lacks would
      leave a machine with no dispatch row for `apply_snapshot` to set, and a
      unit the grid lacks has no machine to be; both are named;
    - each on the bus the grid says — a unit moved to another bus would enter
      the load flow at a node it does not feed;
    - solved: `generators_t.p` covers every unit with no NaN. An unsolved
      project is the most likely mistake and gets the clearest message.

    A PyPSA-Eur clustered network fails the first check by construction. That
    is the point: disaggregating a clustered dispatch onto the detailed grid is
    the spec's "clustered producer", a later item, not a silent best effort.

    Loads take the detailed grid's constant power factor, exactly as a
    generated dispatch does (`to_loads_table`), and the demand that was solved
    (`_solved_demand`); commitment comes from the
    status column for the units that have one and is inferred from output for
    the rest (`_commitment_note`, recorded in the manifest).

    A battery, store or link that exchanges power is refused by name first, so
    that no later refusal hides it, and the finished tables have to balance.
    """
    if has_unsolved_hours(n):
        raise ContractError(
            "network is not solved: the stored results cover only some of its hours — "
            "solve the project and save it, then pick it as the dispatch source"
        )
    elements = _unmapped_elements(n, net)
    _refuse_unmapped(n, elements)
    units = set(n.generators.index)
    expected = set(registry.index)
    missing = sorted(expected - units)
    extra = sorted(units - expected)
    if missing or extra:
        raise ContractError(
            "network is not the detailed grid's unit set (identity map): "
            f"missing {missing}, unknown {extra}"
        )
    wrong_bus = [
        (u, str(n.generators.at[u, "bus"]), str(registry.at[u, "bus"]))
        for u in registry.index
        if str(n.generators.at[u, "bus"]) != str(registry.at[u, "bus"])
    ]
    if wrong_bus:
        raise ContractError(
            "units sit on a different bus than the detailed grid: "
            + "; ".join(f"{u} on {got}, grid has it on {want}" for u, got, want in wrong_bus)
        )
    p = n.generators_t.p
    if p.empty or set(p.columns) != units or _solved(n, "Generator", "p").isna().any().any():
        raise ContractError(
            "network is not solved: generators_t.p does not cover every unit — "
            "solve the project and save it, then pick it as the dispatch source"
        )
    demand, notes = _solved_demand(n)
    dispatch, loads = to_dispatch_table(n), to_loads_table(n, net, demand)
    balance = check_balance(n, net, dispatch, loads)
    left_out, unchecked = _left_out(n, elements, balance)
    if not balance["checked"]:
        unchecked.append(
            "Not checked: the project was solved with grid losses, and the saved file does not hold them, so the "
            "study could not check that generation and load balance. At "
            f"{hour_label(n, balance['hour'])}, where the two differ most, generation is "
            f"{balance['largest_gap_mw']:.1f} MW above load."
        )
    return dispatch, loads, {
        "commitment": _commitment_note(n),
        "balance": balance,
        "notes": left_out + notes,
        "unchecked": unchecked,
    }
