"""Stage 2 (minimal): snapshot AC load flow. Dispatch arrives as the
validated table; results leave as plain frames keyed by canonical names."""
import math
from dataclasses import dataclass, field

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.static import q_limits as QL
from gridspine.static import series_caps as SC

#: Column contract of ``LFResult.branch_flow``. The first three are the join
#: key the PowerFactory read-back compares on; see ``_branch_flow`` for why
#: that triple is authored the way it is.
#:
#: Deliberately the same six names, in the same order, as
#: ``gridspine.readback.pf_compare.BRANCH_CSV_COLUMNS`` and as the export
#: header in tests/gridspine/fixtures/powerfactory/README.md — the operator's
#: CSV is meant to drop straight onto this frame. Change one, change all three.
BRANCH_FLOW_COLUMNS = (
    "from_bus", "to_bus", "ckt", "p_from_mw", "q_from_mvar", "loading_percent",
)


def _empty_branch_flow():
    return pd.DataFrame(columns=list(BRANCH_FLOW_COLUMNS))


@dataclass
class LFResult:
    converged: bool
    bus: pd.DataFrame = field(default_factory=pd.DataFrame)
    branch_loading: pd.DataFrame = field(default_factory=pd.DataFrame)
    slack_p_mw: float = float("nan")
    #: Per-branch FROM-end flow keyed by (from_bus, to_bus, ckt) — the same
    #: triple the RAW writer stamps on each branch record, so a PowerFactory
    #: branch export taken off the .raw joins onto this without a translation
    #: table. Appended last so existing positional construction is unaffected.
    branch_flow: pd.DataFrame = field(default_factory=_empty_branch_flow)
    #: What the machines' reactive limits leave open in this hour (``q_limits.limits_note``), or why it is not solved.
    reactive_note: str = ""


def apply_dispatch(net, table, hour, registry) -> None:
    """Set the committable generators from the dispatch table.

    DEPRECATED for driver use — call ``apply_snapshot`` instead. This function
    sets generation and nothing else, so on its own it reproduces the
    increment-1 defect: `net.load` keeps whatever level the source case carried
    (case39's is the hour-19 peak) while the machines move to the requested
    hour, and the slack quietly imports the difference. Kept because it is the
    generator half of ``apply_snapshot`` and several tests drive it directly.
    """
    snap = table[table["hour"] == hour].set_index("unit_id")
    name_to_gen_idx = {net.gen.at[i, "name"]: i for i in net.gen.index}
    for unit_id, rec in registry.iterrows():
        if rec["kind"] != "gen":
            continue  # ext_grid is the slack; it absorbs the residual
        row = snap.loc[unit_id]
        i = name_to_gen_idx[unit_id]
        net.gen.at[i, "p_mw"] = float(row["p_mw"])
        net.gen.at[i, "in_service"] = bool(int(row["status"]))



def _apply_loads(net, loads, hour) -> None:
    """Set `net.load` p/q for `hour` from the validated loads table.

    Both directions of the bus correspondence are checked, and both are the
    same defect wearing different clothes: a `net.load` row the table does not
    cover keeps its NATIVE value, which is exactly the increment-1 residual the
    loads artifact exists to remove, and it would go unnoticed because the flow
    still converges. Failing closed is the point.

    The table is per BUS; `net.load` is per ROW, and a bus may in principle
    carry several load rows (case39 carries exactly one each). The bus total is
    split across its rows in proportion to their native P, so a multi-row bus
    keeps its internal composition. When a bus's native P is zero there is no
    proportion to preserve and the split is equal — an arbitrary but harmless
    choice, since the rows sum to the same bus total either way.

    An empty table is right for a net that has no load at all (a generating
    plant), and only for that.
    """
    from gridspine.schema.dispatch import validate_loads

    tbl = validate_loads(loads)
    if tbl.empty and net.load.empty:
        return
    at_hour = tbl[tbl["hour"] == hour]
    if at_hour.empty:
        raise ContractError(
            f"loads table has no rows for hour {hour}; "
            f"it covers {sorted(tbl['hour'].unique().tolist())[:5]}..."
        )
    target = at_hour.set_index("bus")

    bus_name = net.bus["name"]
    rows_by_bus = {}
    for i in net.load.index:
        rows_by_bus.setdefault(bus_name.at[net.load.at[i, "bus"]], []).append(i)

    uncovered = sorted(set(rows_by_bus) - set(target.index))
    if uncovered:
        raise ContractError(
            f"loads table does not cover net.load buses {uncovered} at hour "
            f"{hour}; leaving them at their native level is the increment-1 "
            "silent-import defect"
        )
    unknown = sorted(set(target.index) - set(rows_by_bus))
    if unknown:
        raise ContractError(
            f"loads table names buses with no net.load row: {unknown}"
        )

    for bus, idxs in rows_by_bus.items():
        p_total = float(target.at[bus, "p_mw"])
        q_total = float(target.at[bus, "q_mvar"])
        native = [float(net.load.at[i, "p_mw"]) for i in idxs]
        denom = sum(native)
        weights = (
            [v / denom for v in native] if denom != 0.0
            else [1.0 / len(idxs)] * len(idxs)
        )
        for i, w in zip(idxs, weights):
            net.load.at[i, "p_mw"] = p_total * w
            net.load.at[i, "q_mvar"] = q_total * w


def _apply_res(net, snap, registry) -> None:
    """Set `net.sgen` p_mw and in_service for the registry's `kind == 'res'` rows.

    A curtailed RES row arrives as status 0 / p_mw 0 (the producer zeroes both
    together), and it is set OUT OF SERVICE here. That is correct FOR LOAD
    FLOW: a zero-injection PQ element and an absent one are the same node
    equation, and taking it out keeps the RAW writer's STAT field agreeing with
    the snapshot being studied.

    `q_mvar` is set as well as `p_mw`, because `net.sgen` is a PQ element and its
    Q is a load-flow INPUT — unlike `net.gen` (a PV bus), where Q is a result and
    the dispatch column is rightly ignored. Leaving it unset dropped a client's
    stated reactive exchange after it had been validated and written into
    `dispatch.csv`: the voltages, branch Q flows, N-1 severities and the `.raw`
    then described a different reactive state than the artifact the client was
    handed. It never showed because `tables_from_network` hardcodes `q_mvar = 0.0`
    and case39_res's sgen rows are natively 0.0 too; `producers.external` is the
    first producer that can carry a value here.

    INCREMENT-3 WARNING — do not reuse this mapping for the short-circuit
    stage. Curtailment is a control state, not a disconnection: a curtailed
    inverter is still energised, still synchronised, and still contributes
    fault current. `in_service=False` deletes it from the fault calculation
    entirely, which would understate the contribution at exactly the buses the
    study is about. Increment 3 needs its own status -> element mapping.
    """
    sgen = getattr(net, "sgen", None)
    if sgen is None or len(sgen) == 0:
        return
    idx_of = {sgen.at[i, "name"]: i for i in sgen.index}
    for unit_id, rec in registry.iterrows():
        if rec["kind"] != "res":
            continue
        if unit_id not in idx_of:
            raise ContractError(f"registry names a res unit with no sgen row: {unit_id}")
        row = snap.loc[unit_id]
        i = idx_of[unit_id]
        net.sgen.at[i, "p_mw"] = float(row["p_mw"])
        net.sgen.at[i, "q_mvar"] = float(row["q_mvar"])
        net.sgen.at[i, "in_service"] = bool(int(row["status"]))


def apply_snapshot(net, dispatch, loads, hour, registry) -> None:
    """Put the whole snapshot on the net: demand, commitment and RES output.

    This is the function the driver calls. `apply_dispatch` moved the machines
    and left the demand behind, so every non-peak hour converged by importing
    the residual through the slack — which is why increment 1 refused them.
    With the loads table applied alongside, any hour is load-consistent and the
    slack carries losses only; `tests/gridspine/test_loads_artifact.py::
    test_driver_slack_no_longer_imports_the_load_residual` is the assertion
    that holds that claim up.

    Order is deliberate: loads first, so that a table that fails its contract
    aborts before any generator has been touched and the net is left as it was
    found rather than half-updated.
    """
    _apply_loads(net, loads, hour)
    apply_dispatch(net, dispatch, hour, registry)
    _apply_res(net, dispatch[dispatch["hour"] == hour].set_index("unit_id"), registry)


#: MW tolerance for "the net carries this hour" — the round trip through the
#: dispatch and loads tables is exact to float precision; 1 kW is generous.
P_TOL_MW = 1e-3


def check_net_carries_hour(net, dispatch, loads, hour, registry) -> None:
    """THE stage-order guard, the inverse check of `apply_snapshot`: refuse a net
    whose load total or any registry unit's p_mw is not the hour's table value.

    One copy, used by the contingency screen (`static/contingency.py`) and the
    handoff bundle (`handoff/bundle.py`) — follow-ups F7; the two private
    copies it replaces could have drifted apart without a test noticing.
    `dispatch`/`loads` are the validated tables; `hour` an int.
    """
    hour = int(hour)
    at_hour = dispatch[dispatch["hour"] == hour].set_index("unit_id")
    load_rows = loads[loads["hour"] == hour]
    if at_hour.empty or (load_rows.empty and not (loads.empty and net.load.empty)):
        raise ContractError(f"dispatch/loads tables have no rows for hour {hour}")
    net_load, table_load = float(net.load["p_mw"].sum()), float(load_rows["p_mw"].sum())
    if abs(net_load - table_load) > P_TOL_MW:
        raise ContractError(
            f"net does not carry hour {hour}: net.load total {net_load:.3f} MW vs "
            f"loads table {table_load:.3f} MW — apply_snapshot first"
        )
    gen_idx = {net.gen.at[i, "name"]: i for i in net.gen.index}
    sgen = getattr(net, "sgen", None)
    sgen_idx = {sgen.at[i, "name"]: i for i in sgen.index} if sgen is not None else {}
    for unit_id, rec in registry.iterrows():
        if rec["kind"] == "gen":
            table, idx = net.gen, gen_idx.get(unit_id)
        elif rec["kind"] == "res":
            table, idx = sgen, sgen_idx.get(unit_id)
        else:
            continue
        if idx is None or unit_id not in at_hour.index:
            raise ContractError(f"unit {unit_id} missing from the net or the dispatch at hour {hour}")
        want, have = float(at_hour.at[unit_id, "p_mw"]), float(table.at[idx, "p_mw"])
        if abs(want - have) > P_TOL_MW:
            raise ContractError(
                f"net does not carry hour {hour}: {unit_id} p_mw {have:.3f} on the net vs "
                f"{want:.3f} in the dispatch — apply_snapshot first"
            )
        if rec["kind"] == "res":
            # Only for sgen: Q is an input there, so an unapplied value is a
            # stage-order defect exactly as an unapplied P is. For `gen` the
            # dispatch's q_mvar is deliberately not applied (PV bus), so checking
            # it would refuse every correctly applied snapshot.
            want_q, have_q = float(at_hour.at[unit_id, "q_mvar"]), float(table.at[idx, "q_mvar"])
            if abs(want_q - have_q) > P_TOL_MW:
                raise ContractError(
                    f"net does not carry hour {hour}: {unit_id} q_mvar {have_q:.3f} on the "
                    f"net vs {want_q:.3f} in the dispatch — apply_snapshot first"
                )


def _bus_numbers(net):
    """Bus numbers exactly as the RAW writer assigns them: bus-table order,
    1-based. Kept as a local reproduction rather than an import so `static/`
    does not reach into `handoff/`; the two are locked together by
    tests/gridspine/test_loadflow.py::
    test_branch_flow_keys_map_1to1_onto_the_raw_branch_records.
    """
    return {net.bus.at[i, "name"]: k + 1 for k, i in enumerate(net.bus.index)}


def branch_keys(net) -> pd.DataFrame:
    """Every branch, keyed the way ``raw_writer.write_raw`` keys its records.

    Columns ``from_bus, to_bus, ckt, element_type, element_index`` — bus NAMES
    plus the pandapower handle. Out-of-service branches are INCLUDED: the
    writer still emits them (STAT=0) and its counter still counts them, so a
    consumer that wants only live branches must filter AFTER keying or every
    later circuit on that bus pair shifts by one.

    This is the single authored copy of the branch identity on the `static/`
    side; ``_branch_flow`` (load-flow results) and
    ``contingency_set.branch_contingencies`` (outages) both call it. The CKT
    convention is the whole point and it is not obvious: the writer runs a
    SEPARATE ``_IdCounter`` for the branch section and the transformer
    section, each keyed on the SORTED bus-number pair — so two circuits
    between the same pair get '1' and '2' even when one is written
    to_bus-first, and a transformer's CKT sequence restarts independently of
    the lines'. Bus names (not numbers) are carried because that is what the
    .raw NAME field and every other gridspine frame use; the numbers only
    ever appear inside the counter key.

    A series capacitor (GC-01b, a marked ``net.impedance`` row) is a
    non-transformer branch: its rows (``element_type`` ``series_cap``,
    ``element_index`` its impedance index) follow the transformers, in
    impedance order, and draw their CKT from the LINE counter after every
    line, which is how the RAW writer must number them too (GC-01f). Dead
    ones are listed, as dead lines are.
    """
    nums = _bus_numbers(net)
    name_of = net.bus["name"]

    def make_next(counter):
        def nxt(a, b):
            key = (min(a, b), max(a, b))
            counter[key] = counter.get(key, 0) + 1
            return str(counter[key])
        return nxt

    next_line_ckt, next_trafo_ckt = make_next({}), make_next({})
    rows = []
    for i in net.line.index:
        f_name = name_of.at[net.line.at[i, "from_bus"]]
        t_name = name_of.at[net.line.at[i, "to_bus"]]
        rows.append({
            "from_bus": f_name,
            "to_bus": t_name,
            "ckt": next_line_ckt(nums[f_name], nums[t_name]),
            "element_type": "line",
            "element_index": i,
        })
    for i in net.trafo.index:
        hv_name = name_of.at[net.trafo.at[i, "hv_bus"]]
        lv_name = name_of.at[net.trafo.at[i, "lv_bus"]]
        rows.append({
            # The writer emits transformers HV-first, so "from" is the HV side.
            "from_bus": hv_name,
            "to_bus": lv_name,
            "ckt": next_trafo_ckt(nums[hv_name], nums[lv_name]),
            "element_type": "trafo",
            "element_index": i,
        })
    for i in SC.series_caps(net, live_only=False).index:
        f_name = name_of.at[net.impedance.at[i, "from_bus"]]
        t_name = name_of.at[net.impedance.at[i, "to_bus"]]
        rows.append({
            "from_bus": f_name,
            "to_bus": t_name,
            "ckt": next_line_ckt(nums[f_name], nums[t_name]),
            "element_type": "series_cap",
            "element_index": i,
        })
    out = pd.DataFrame(
        rows, columns=["from_bus", "to_bus", "ckt", "element_type", "element_index"]
    )
    dupes = out.duplicated(subset=["from_bus", "to_bus", "ckt"], keep=False)
    if dupes.any():
        # Reachable only when a line and a transformer share a bus pair: PSS/E
        # keeps those in different record sections so the .raw stays legal,
        # but this frame has one flat key space and a comparison would join
        # the wrong rows. Fail loudly rather than silently fan out.
        raise ContractError(
            "duplicate branch keys (from_bus, to_bus, ckt): "
            f"{sorted(set(map(tuple, out.loc[dupes, ['from_bus', 'to_bus', 'ckt']].values)))}"
        )
    return out


def _with_series_caps(net, loading: pd.DataFrame) -> pd.DataFrame:
    """
    ``loading`` with one ``S_xx`` row per series capacitor (GC-01f, impedance
    index) after the transformers. A capacitor's loading is NaN: the net
    holds no current rating for one. Only then is a ``flag`` column added,
    naming it not evaluated, so a net without one keeps its frame as it was.
    """
    caps = SC.series_caps(net, live_only=False)
    if caps.empty:
        return loading
    cap_loading = pd.DataFrame(
        {"loading_percent": math.nan, "flag": SC.NOT_EVALUATED},
        index=pd.Index([f"S_{i:02d}" for i in caps.index], name="branch"),
    )
    return pd.concat([loading.assign(flag=None), cap_loading])


def _branch_flow(net) -> pd.DataFrame:
    """FROM-end flows on the ``branch_keys`` identity."""
    # Out-of-service branches are still written to the .raw (STAT=0), so they
    # must still get a row here or the key sets stop matching.
    #
    # An earlier version of this comment claimed pandapower DROPS them from
    # res_*. It does not. Probed on pandapower 3.1.2 with one line and one
    # transformer forced out of service: res_line/res_trafo keep full-length
    # indexes equal to net.line/net.trafo, and the out-of-service rows carry
    # p/q == 0.0 — NOT NaN, and not absent. (Asymmetry worth knowing: the
    # dead line's loading_percent is 0.0 while the dead transformer's is
    # NaN.) The reindex below is therefore a NO-OP on this version; it is
    # kept only as a cheap alignment assertion so that a future pandapower
    # which does drop rows degrades to NaN flows rather than silently
    # shortening the frame and breaking the key contract.
    res_line = net.res_line.reindex(net.line.index)
    res_trafo = net.res_trafo.reindex(net.trafo.index)
    res_imp = net.res_impedance.reindex(net.impedance.index)

    keys = branch_keys(net)
    rows = []
    for key in keys.itertuples(index=False):
        if key.element_type == "line":
            res, p, q = res_line, "p_from_mw", "q_from_mvar"
        elif key.element_type == "trafo":
            res, p, q = res_trafo, "p_hv_mw", "q_hv_mvar"
        else:  # series_cap: a bank's rating is not in the net, so its loading is NaN
            res, p, q = res_imp, "p_from_mw", "q_from_mvar"
        idx = key.element_index
        rows.append({
            "from_bus": key.from_bus,
            "to_bus": key.to_bus,
            "ckt": key.ckt,
            "p_from_mw": float(res.at[idx, p]),
            "q_from_mvar": float(res.at[idx, q]),
            "loading_percent": float(res.at[idx, "loading_percent"]) if "loading_percent" in res else math.nan,
        })
    return pd.DataFrame(rows, columns=list(BRANCH_FLOW_COLUMNS))


def run_lf(net) -> LFResult:
    """Solve the snapshot, every machine within its reactive limits
    (``q_limits.solve``), and package the results.

    Non-convergence is a RESULT, not an error: it comes back as
    ``LFResult(converged=False)`` with empty frames. The one case that does
    raise is ``ContractError``, from ``_branch_flow``, when a line and a
    transformer share a bus pair and therefore collide on
    (from_bus, to_bus, ckt) — see ``_branch_flow`` for why that is ambiguous
    rather than merely unusual.
    """
    if QL.solve(net) is None:
        return LFResult(converged=False, reactive_note=QL.no_solution_note(net))
    bus = pd.DataFrame(
        {"vm_pu": net.res_bus["vm_pu"].values, "va_degree": net.res_bus["va_degree"].values},
        index=pd.Index(net.bus["name"].values, name="bus"),
    )
    line_loading = pd.DataFrame(
        {"loading_percent": net.res_line["loading_percent"].values},
        index=pd.Index([f"L_{i:02d}" for i in net.line.index], name="branch"),
    )
    trafo_loading = pd.DataFrame(
        {"loading_percent": net.res_trafo["loading_percent"].values},
        index=pd.Index([f"T_{i:02d}" for i in net.trafo.index], name="branch"),
    )
    return LFResult(
        converged=bool(net.converged),
        bus=bus,
        branch_loading=_with_series_caps(net, pd.concat([line_loading, trafo_loading])),
        slack_p_mw=float(net.res_ext_grid["p_mw"].sum()),
        branch_flow=_branch_flow(net),
        reactive_note=QL.limits_note(net),
    )
