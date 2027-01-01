"""AC load flow at the campus's hours and transformer sizing (plan
C4a).

``apply_hour(campus, rows)`` puts one hour of ``campus_hourly.csv`` on the
campus net:
* every generating unit gets its P, with Q = 0, and is out of service when
  its status is 0;
* every load gets its P and the Q its power factor implies.

Every campus unit must be in ``rows``. A unit missing from the hour is
refused, because a silently idle unit would size the plant for an hour that
did not happen.

``solve_cases(campus, rows)`` solves that hour on a copy of the net. It
solves the intact case, then, for every group of parallel transformers
(``trafo_groups``: the same two buses), once with each member out
(``N-1:<name>``). It returns ``{case: HourFlow}``. An hour that does not
converge is kept, flagged ``converged=False``; it is reported and never
sized from.

``solve_cases(..., setpoints=...)`` first puts a reactive dispatch on the
hour: ``{"sgen_q": {name: Q}, "shunt_step": {name: step}}``, the form
``ReactiveResult.setpoints`` gives (plan C8), and with taps set by the
study (plan C15) ``"trafo_tap": {name: tap_pos}``. The same Q dispatch is
held in every N-1 case: the case is the steady state right after the
outage, before any controller has re-dispatched Q. Only the on-load tap
changers may act in a case (``retap``, plan C15). Every ``HourFlow`` also carries
each cable's loading (``line``: ``cable``, ``i_ka``, ``loading_pct``) and
(GC-01f) each series capacitor's current (``series_cap``, see
:func:`series_cap_flow`); a capacitor is never a cable row.

``size_transformers(flows, campus, criteria)`` gives, per transformer
group, the unit rating that carries every hour:

    need(hour) = max(total intact S through the group / units,
                     the largest S on a survivor under N-1)
    required   = max over hours of need * (1 + margin)

``required`` is rounded up to the next standard MVA (``STANDARD_MVA``): the
rating of identical units that would carry the group. The N-1 term applies
only to groups of two or more, and only when ``criteria.n_minus_1`` is set
(the default). A single transformer has no N-1 redundancy to size for, and
the report says so (``max_s_n1_mva`` = 0).

A campus whose PCC is a normally open tie (``Campus.tie_normally_open``)
has no group at the PCC in the table (``held_groups``): the selected hours
are islanded, so the tie carries next to nothing in them, and sizing it
from them would replace it with a unit too small to close onto the grid.
It keeps its drafted rating, which is the connection capacity.

**Whether the group is adequate is judged unit by unit** (plan C13), each
against its own rating, because parallel units share a flow in proportion
to ``S_r / uk``, not equally: the unit with the lower impedance carries
more than its share. Each unit's utilisation is ``S_i x (1 + margin) /
S_r,i``, over the intact case and (N-1 on, two or more units) every
survivor in every outage. ``utilisation`` is the worst, ``worst_unit`` the
unit it is on, and the group is ``adequate`` when every unit's ``S_i x (1 +
margin)`` is within its rating. For identical units this is the rule
above, because equal units share equally.

Allowed to import pandapower (``static/``); never pypsa.
"""
import copy
import dataclasses
import math

import pandapower as pp
import pandas as pd
from pandapower.pypower.idx_bus import VA, VM

from gridspine.schema.campus import STANDARD_MVA
from gridspine.schema.contracts import ContractError
from gridspine.schema.switches import refuse_built
from gridspine.static import series_caps as SC
from gridspine.static.branch_years import needs_period, not_there, outside
from gridspine.static.campus_bays import FEEDER_COLUMNS, feeder_currents
from gridspine.static.switches import (SWITCH_COLUMNS, dead_buses, hours_without_result, joined, never_supplied, no_supply,
                                       rated_currents, switch_flow)

#: Q of an idle load, and the tolerance for "a load does not inject".
P_TOL_MW = 1e-6


@dataclasses.dataclass(frozen=True)
class SizingCriteria:
    """``margin`` is the design headroom on top of the worst hour.
    The default of 20 % is an engineering choice, ledgered as assumed.

    ``n_minus_1`` sizes every unit of a parallel group to carry the hour
    alone when a sibling is out. That is the usual data-centre requirement
    and the default. Turned off, each unit is sized for its share of the
    intact flow only."""
    margin: float = 0.2
    n_minus_1: bool = True


SERIES_CAP_COLUMNS = ("series_cap", "i_ka", "loading_pct", "state", "flag")
#: Why a capacitor's loading is NaN: the campus input holds no current rating for one.
SERIES_CAP_NOT_EVALUATED = SC.NOT_EVALUATED


@dataclasses.dataclass
class HourFlow:
    converged: bool
    pcc_p_mw: float
    pcc_q_mvar: float
    losses_mw: float
    trafo: pd.DataFrame          # trafo, s_mva, loading_pct
    bus: pd.DataFrame            # bus, vm_pu
    line: pd.DataFrame = dataclasses.field(
        default_factory=lambda: pd.DataFrame(columns=["cable", "i_ka", "loading_pct"]))   # cable loading
    #: What the plant power controller reached (plan GC-02, ``voltage_control.ControlOutcome``);
    #: None when the case ran without one.
    control: object = None
    #: Each series capacitor's current (GC-01f, :func:`series_cap_flow`); empty when the campus has none.
    series_cap: pd.DataFrame = dataclasses.field(
        default_factory=lambda: pd.DataFrame(columns=list(SERIES_CAP_COLUMNS)))
    #: Every feeder's current at its bus (``campus_bays.feeder_currents``), for the switchgear bays.
    feeders: pd.DataFrame = dataclasses.field(default_factory=lambda: pd.DataFrame(columns=FEEDER_COLUMNS))
    #: Units with power on buses without supply (``static/switches.no_supply``). The case then has no figures and
    #: ``converged`` is False; whoever says why reads this first, because no load flow was tried.
    no_supply: str = ""
    #: The buses ``no_supply`` names.
    cut_buses: tuple = ()
    #: The buses without supply that no unit draws from or feeds in this case: not in ``bus``, never judged.
    not_supplied: tuple = ()
    #: Each switch contact's current (``static/switches.switch_flow``); empty when the campus has none.
    switch: pd.DataFrame = dataclasses.field(default_factory=lambda: pd.DataFrame(columns=list(SWITCH_COLUMNS)))


def trafo_groups(campus) -> dict:
    """``{"A+B": ["A", "B"]}``: transformers in service between the same two
    buses. Buses that a closed switch joins count as one."""
    net = campus.net
    node = joined(net)
    groups = {}
    for i in net.trafo.index[net.trafo["in_service"].astype(bool)]:
        key = frozenset((node[int(net.trafo.at[i, "hv_bus"])], node[int(net.trafo.at[i, "lv_bus"])]))
        groups.setdefault(key, []).append(str(net.trafo.at[i, "name"]))
    return {"+".join(sorted(names)): sorted(names) for names in groups.values()}


def held_groups(campus) -> set:
    """The transformer groups at the PCC of a normally open tie: rated at
    the connection capacity, not sized from islanded hours (module
    docstring). Empty for any other campus."""
    if not getattr(campus, "tie_normally_open", False):
        return set()
    net = campus.net
    node = joined(net)
    pcc = node[int(net.ext_grid["bus"].iloc[0])]
    at_pcc = {str(net.trafo.at[i, "name"]) for i in net.trafo.index
              if pcc in (node[int(net.trafo.at[i, "hv_bus"])], node[int(net.trafo.at[i, "lv_bus"])])}
    return {g for g, members in trafo_groups(campus).items() if at_pcc & set(members)}


def held_transformers(campus) -> set:
    """The transformers of ``held_groups``."""
    groups = trafo_groups(campus)
    return {m for g in held_groups(campus) for m in groups[g]}


def apply_hour(campus, rows: pd.DataFrame) -> None:
    """Put one hour on ``campus.net`` (mutates it). ``rows`` is that hour's
    slice of the hourly table: ``unit_id``, ``p_mw``, ``status``. A campus
    whose branches have build years comes from ``branch_years.at_period``."""
    needs_period(campus)
    net, units = campus.net, campus.units
    hour = rows.set_index("unit_id")
    missing = sorted(set(units.index) - set(hour.index))
    if missing:
        raise ContractError(f"the hour has no row for campus unit(s) {missing}")
    stray = sorted(set(hour.index) - set(units.index))
    if stray:
        raise ContractError(f"the hour has rows for unit(s) not in the campus: {stray}")
    load_idx = dict(zip(net.load["name"], net.load.index))
    sgen_idx = dict(zip(net.sgen["name"], net.sgen.index))
    for uid, u in units.iterrows():
        p, on = float(hour.at[uid, "p_mw"]), int(hour.at[uid, "status"]) == 1
        if u["kind"] == "load":
            draw = -p
            if draw < -P_TOL_MW:
                raise ContractError(f"load {uid} injects {p} MW in the hour; a load only draws")
            i = load_idx[uid]
            net.load.at[i, "p_mw"] = max(draw, 0.0)
            net.load.at[i, "q_mvar"] = max(draw, 0.0) * math.tan(math.acos(float(u["pf"])))
            net.load.at[i, "in_service"] = on
        else:
            i = sgen_idx[uid]
            net.sgen.at[i, "p_mw"] = p
            net.sgen.at[i, "q_mvar"] = 0.0
            net.sgen.at[i, "in_service"] = on


def _not_converged(control=None, no_supply="", cut=()) -> HourFlow:
    empty_t = pd.DataFrame(columns=["trafo", "s_mva", "loading_pct"])
    empty_b = pd.DataFrame(columns=["bus", "vm_pu"])
    return HourFlow(False, math.nan, math.nan, math.nan, empty_t, empty_b, control=control, no_supply=no_supply,
                    cut_buses=cut)


class PreparedFlows:
    """The load flows of one campus over many hours. pandapower spends most of a load flow on its tables; here the
    ones that do not depend on the power are made once per state of the campus (what is in service, taps, steps).

    Every solution starts from the voltages of its state without load and generation, so an hour's result does not
    depend on the other hours. One that is not found from there is solved from nothing by ``pp.runpp``, as without
    this class. The campus must otherwise stay the same."""

    def __init__(self):
        self._ready = {}

    def _prepared(self, net):
        """``(net, its start voltages)`` for the state of ``net``; None where it has no solution without power."""
        key = str([net[t][c].tolist() for t, c in _STATE if c in net[t]])      # as text: a tap without a value is NaN
        if key not in self._ready:
            ready = copy.deepcopy(net)
            for table in ("load", "sgen"):
                ready[table][["p_mw", "q_mvar"]] = 0.0
            try:
                pp.runpp(ready)
            except pp.LoadflowNotConverged:
                self._ready[key] = None
            else:
                parts = ready._ppc, ready._ppc["internal"]
                self._ready[key] = ready, [p["bus"][:, [VM, VA]].copy() for p in parts]
        return self._ready[key]

    def run(self, net):
        """``net`` solved, as a net whose results hold until the next call; ``pp.LoadflowNotConverged`` as usual."""
        prepared = self._prepared(net)
        if prepared is not None:
            ready, start = prepared
            for table in ("load", "sgen"):
                ready[table][["p_mw", "q_mvar"]] = net[table][["p_mw", "q_mvar"]]
            for part, v in zip((ready._ppc, ready._ppc["internal"]), start):
                part["bus"][:, [VM, VA]] = v
            try:
                pp.runpp(ready, recycle={"bus_pq": True, "trafo": False, "gen": False})
                return ready
            except pp.LoadflowNotConverged:
                pass
        pp.runpp(net)
        return net


#: What a study changes on a campus besides the power: a value of its own needs its own tables in ``PreparedFlows``.
_STATE = (("load", "name"), ("load", "in_service"), ("sgen", "name"), ("sgen", "in_service"), ("trafo", "in_service"),
          ("trafo", "tap_pos"), ("shunt", "name"), ("shunt", "step"), ("shunt", "q_mvar"),
          ("switch", "closed"))


def copy_net(net):
    """``net`` for one hour: the tables an hour, a tap, a bank or the residual changes are its own, the others shared."""
    out = copy.copy(net)
    for table in {t for t, _c in _STATE}:
        out[table] = net[table].copy()
    return out


def _solve(net, ratings=None, flows=None, absent=None) -> HourFlow:
    """The flow on ``net``; ``ratings`` as ``static/switches.switch_flow`` reads them, ``flows`` as ``solve_cases``."""
    missing, cut = no_supply(net, P_TOL_MW, absent)
    if missing:
        return _not_converged(no_supply=missing, cut=cut)
    try:
        if flows is None:
            pp.runpp(net)
        else:
            net = flows.run(net)
    except pp.LoadflowNotConverged:
        return _not_converged()
    on = net.trafo["in_service"].astype(bool)
    rt = net.res_trafo[on]
    trafo = pd.DataFrame({
        "trafo": net.trafo.loc[on, "name"].astype(str).to_numpy(),
        "s_mva": (rt["p_hv_mw"] ** 2 + rt["q_hv_mvar"] ** 2).pow(0.5).to_numpy(),
        "loading_pct": rt["loading_percent"].to_numpy(),
    })
    bus = pd.DataFrame({"bus": net.bus["name"].astype(str).to_numpy(),
                        "vm_pu": net.res_bus["vm_pu"].to_numpy()})
    laid = net.line["in_service"].astype(bool)
    line = pd.DataFrame({"cable": net.line.loc[laid, "name"].astype(str).to_numpy(),
                         "i_ka": net.res_line.loc[laid, "i_ka"].to_numpy(),
                         "loading_pct": net.res_line.loc[laid, "loading_percent"].to_numpy()})
    dead = dead_buses(net)
    if dead:                       # nothing flows there and nothing is judged there: no voltage, no loading, no current
        trafo.loc[net.trafo.loc[on, "hv_bus"].isin(dead).to_numpy(), ["s_mva", "loading_pct"]] = 0.0, math.nan
        line.loc[net.line.loc[laid, "from_bus"].isin(dead).to_numpy(), ["i_ka", "loading_pct"]] = math.nan
        bus = bus[~net.bus.index.isin(dead)].reset_index(drop=True)
    p_grid = float(net.res_ext_grid["p_mw"].sum())
    injected = float(net.res_sgen["p_mw"].sum()) - float(net.res_load["p_mw"].sum())
    return HourFlow(True, p_grid, float(net.res_ext_grid["q_mvar"].sum()), p_grid + injected, trafo, bus, line,
                    series_cap=series_cap_flow(net), feeders=feeder_currents(net),
                    not_supplied=tuple(sorted(str(net.bus.at[b, "name"]) for b in dead)),
                    switch=switch_flow(net, ratings or {}))


def series_cap_flow(net) -> pd.DataFrame:
    """
    One row per series capacitor of a solved ``net``, in impedance order
    (GC-01f): ``i_ka`` is the larger of pandapower's from- and to-side
    currents. ``loading_pct`` is NaN: the campus holds no current rating
    for a capacitor, so it is never judged, and ``flag`` says so by name.
    ``state`` is ``in_service``; ``bypassed`` when a closed bus-bus switch
    joins its buses (its own current, about 0, with the bypass carrying the
    rest); or ``out_of_service``, with ``i_ka`` NaN, never 0 A.
    """
    caps = SC.series_caps(net, live_only=False)
    switched = SC._switched(net)
    res = net.res_impedance
    rows = []
    for i, c in caps.iterrows():
        live = bool(c["in_service"])
        if frozenset((int(c["from_bus"]), int(c["to_bus"]))) in switched:
            state, flag = "bypassed", "bypassed: a closed switch across it carries the current"
        elif live:
            state, flag = "in_service", SERIES_CAP_NOT_EVALUATED
        else:
            state, flag = "out_of_service", "out_of_service"
        i_ka = max(float(res.at[i, "i_from_ka"]), float(res.at[i, "i_to_ka"])) if state != "out_of_service" else math.nan
        rows.append({"series_cap": str(c["name"]), "i_ka": i_ka, "loading_pct": math.nan, "state": state, "flag": flag})
    return pd.DataFrame(rows, columns=list(SERIES_CAP_COLUMNS))


def apply_setpoints(net, setpoints) -> None:
    """Put a dispatch on ``net`` (mutates it): Q on named sgens, steps on
    named shunts and (plan C15) tap positions on named transformers
    (``trafo_tap``). A name the net does not have is refused."""
    for table, col, key in (("sgen", "q_mvar", "sgen_q"), ("shunt", "step", "shunt_step"),
                            ("trafo", "tap_pos", "trafo_tap")):
        idx = dict(zip(net[table]["name"].astype(str), net[table].index))
        for name, v in (setpoints.get(key) or {}).items():
            if name not in idx:
                raise ContractError(f"the dispatch names {name!r}, which is not a {table} of the campus")
            net[table].at[idx[name], col] = v


def _solve_controlled(net, campus, control, equivalent) -> HourFlow:
    """One case under the plant power controller (plan GC-02): the outer
    loop on the PoC, then the flow read as ``_solve`` reads it, with the PCC
    exchange taken at the PoC end of the grid equivalent and its source bus
    left out."""
    from gridspine.static.voltage_control import control_case

    imp, z_ohm, c = equivalent
    outcome = dataclasses.replace(control_case(net, campus, imp, control), z_ohm=z_ohm, c=c)
    if not outcome.converged:
        return _not_converged(outcome)
    flow = _solve(net)
    if not flow.converged:                                         # pragma: no cover - the loop just solved it
        return dataclasses.replace(flow, control=outcome)
    src = int(net.impedance.at[imp, "from_bus"])
    p_grid, q_grid = -outcome.p_poc_mw, -outcome.q_poc_mvar
    injected = float(net.res_sgen["p_mw"].sum()) - float(net.res_load["p_mw"].sum())
    bus = flow.bus[flow.bus["bus"] != str(net.bus.at[src, "name"])].reset_index(drop=True)
    return dataclasses.replace(flow, pcc_p_mw=p_grid, pcc_q_mvar=q_grid, losses_mw=p_grid + injected, bus=bus,
                               control=outcome)


def solve_cases(campus, rows: pd.DataFrame, setpoints=None, inspect=None, retap=None, control=None,
                flows=None) -> dict:
    """``{"intact": HourFlow, "N-1:<trafo>": HourFlow, ...}`` for one hour,
    with an optional reactive dispatch in place (module docstring). Works on
    a copy; ``campus.net`` is not changed. ``inspect(case, net)``, if given,
    is called on the solved net of every converged case (the MILP reads its
    Jacobian there, ``campus_milp``).

    ``retap(case, net)``, if given (plan C15, ``campus_taps.Taps.hook``), is
    called on each case's net before it is solved, and may set its taps:
    the case is then solved, and inspected, at those taps. Every N-1 case
    starts from the intact case's taps, which are put back after it.

    ``control`` (plan GC-02, ``voltage_control.PlantControl``), if given,
    puts the grid behind its Thevenin equivalent and runs the plant power
    controller's outer loop in every case, the N-1 ones too: a PPC is a
    continuous controller and re-dispatches Q after an outage. Each
    ``HourFlow`` then carries its ``control`` outcome. A reactive dispatch
    on the units (``setpoints["sgen_q"]``) cannot also be given, since the
    PPC sets their Q, nor ``retap``, since the source no longer sits on the
    PCC bus a tap hook reads.

    ``flows`` (``PreparedFlows``), if given, solves the cases; for many hours of one campus. Not with ``inspect``
    or ``control``."""
    if flows is not None and (inspect is not None or control is not None):
        raise ContractError("prepared load flows take no inspection and no plant controller")
    if control is not None:                    # its outer loop moves the grid source off the PCC bus
        refuse_built(campus)
    work = copy.copy(campus)
    work.net = copy.deepcopy(campus.net) if flows is None else copy_net(campus.net)
    apply_hour(work, rows)
    net = work.net
    ratings = rated_currents(campus) if getattr(campus, "switches", None) else None
    if control is not None and retap is not None:
        raise ContractError("a tap hook and a plant controller cannot run together: the controller moves the grid "
                            "source off the PCC bus, which a PCC tap hook reads")
    if setpoints:
        if control is not None and setpoints.get("sgen_q"):
            raise ContractError("a reactive dispatch on the units and a plant controller cannot both set their Q")
        apply_setpoints(net, setpoints)
    absent = not_there(work)
    equivalent = None
    if control is not None:
        from gridspine.static.voltage_control import grid_equivalent

        equivalent = grid_equivalent(net, control.grid)

    def run(case):
        if retap is not None:
            retap(case, net)
        out[case] = (_solve(net, ratings, flows, absent) if control is None
                     else _solve_controlled(net, work, control, equivalent))
        if inspect is not None and out[case].converged:
            inspect(case, net)

    out = {}
    run("intact")
    idx = dict(zip(net.trafo["name"].astype(str), net.trafo.index))
    for members in trafo_groups(work).values():
        if len(members) < 2:
            continue
        for name in members:
            taps = net.trafo["tap_pos"].copy() if retap is not None else None
            net.trafo.at[idx[name], "in_service"] = False
            run(f"N-1:{name}")
            net.trafo.at[idx[name], "in_service"] = True
            if taps is not None:
                net.trafo["tap_pos"] = taps
    return out


def _standard_up(s):
    for size in STANDARD_MVA:
        if size >= s - 1e-9:
            return size
    return math.nan


#: The columns of ``size_transformers``; a campus without a transformer gets
#: them too, with no rows.
SIZING_COLUMNS = ["group", "units", "unit_rating_mva", "max_s_intact_mva", "max_s_n1_mva", "required_unit_mva",
                  "recommended_unit_mva", "adequate", "utilisation", "worst_unit", "worst_period", "worst_hour",
                  "unconverged_hours", "margin", "n_minus_1"]


#: Another column, only when a group has units of different size: their ratings ("63 + 5"), "" for equal ones.
UNIT_RATINGS = "unit_ratings_mva"


def units_text(ratings) -> str:
    """The units of a group in words: "2 × 40 MVA", or "63 + 5 MVA" when they differ."""
    if len(set(ratings)) == 1:
        return f"{len(ratings)} × {ratings[0]:g} MVA"
    return f"{' + '.join(f'{r:g}' for r in ratings)} MVA"


#: A last column of ``size_transformers``, only for a campus with switches: why a group has no verdict.
SIZING_REASON = "not_judged"


def case_words(case) -> str:
    """The case of a load flow in words: ``intact``, or what is out."""
    return f"with “{case[4:]}” out" if case.startswith("N-1:") else case


def _supply_reason(members, flows, absent) -> str:
    """Why the group ``members`` cannot be judged on ``flows``, or "": no
    studied period has it (``absent``: those each period leaves out), an hour
    has units without supply, or the group is without supply in every hour."""
    if all(set(members) <= gone for gone in absent.values()):
        return f"Not judged: {'+'.join(members)} is in service in no studied period."
    cut = [((*key, case), f.no_supply) for key, cases in flows.items() for case, f in cases.items() if f.no_supply]
    if cut:
        return hours_without_result(len({first[:2] for first, _ in cut}), len(flows), *cut[0])
    seen = [f.trafo.loc[f.trafo["trafo"].isin(members), "loading_pct"] for cases in flows.values()
            for f in cases.values() if f.converged]
    return never_supplied("transformer", members) if seen and not any(s.notna().any() for s in seen) else ""


def size_transformers(flows: dict, campus, criteria: SizingCriteria = SizingCriteria()) -> pd.DataFrame:
    """One row per transformer group, from ``flows`` = ``{(period, hour):
    solve_cases(...)}``. See the module docstring for the rule. A campus
    without a transformer gets the columns and no rows; a normally open
    tie's groups (``held_groups``) are left out.

    Only the units in service in an hour's period share its flow: a group of
    two in 2040 with one of them in 2030 is one unit in 2030. ``units`` counts
    all, and a group that no studied period has is not judged.

    With switches, or a branch some studied period does not have, the table has
    the column ``not_judged``. A group with a
    reason there is not adequate and is never recommended smaller than it is:
    an hour with units without supply counts and has no figures, and a
    transformer without supply in every hour was not tested.

    ``unconverged_hours`` counts the hours in which the load flow has no
    solution, intact or with a unit of the group out. Such a group is not
    adequate either and is never recommended smaller than it is: as much in
    all, and so also as much with its largest unit out. ``unit_rating_mva``
    is the smallest unit's; where the units differ, ``UNIT_RATINGS`` has all."""
    absent = {p: outside(campus, p) for p, _ in flows}
    partly = bool(getattr(campus, "switches", None)) or any(absent.values())
    net = campus.net
    rating = dict(zip(net.trafo["name"].astype(str), net.trafo["sn_mva"].astype(float)))
    m = criteria.margin
    rows = []
    held = held_groups(campus)
    for group, members in trafo_groups(campus).items():
        if group in held:
            continue
        n = len(members)
        best = {"need": -1.0, "period": None, "hour": None}
        max_intact = max_n1 = 0.0
        unsolved = set()
        worst = {"util": 0.0, "unit": None, "excess": -math.inf}

        def judge(s_by_unit):
            for name, s in s_by_unit.items():
                util = s * (1.0 + m) / rating[name]
                if util > worst["util"]:
                    worst.update(util=util, unit=name)
                worst["excess"] = max(worst["excess"], s * (1.0 + m) - rating[name])

        for (period, hour), cases in flows.items():
            here = [x for x in members if x not in absent[period]]
            if not here:
                continue
            redundant = len(here) >= 2 and criteria.n_minus_1
            intact = cases["intact"]
            counted = [f"N-1:{x}" for x in here] if redundant else []
            lost = [cases[c] for c in ("intact", *counted) if c in cases and not cases[c].converged]
            if any(not f.no_supply for f in lost):
                unsolved.add((period, hour))
            if not intact.converged:
                continue
            t = intact.trafo.set_index("trafo")["s_mva"].reindex(here).fillna(0.0)
            total = float(t.sum())
            judge(t.to_dict())
            n1 = 0.0
            if redundant:
                for name in here:
                    case = cases.get(f"N-1:{name}")
                    if case is None or not case.converged:
                        continue
                    surv = case.trafo.set_index("trafo")["s_mva"].reindex([x for x in here if x != name])
                    n1 = max(n1, float(surv.max()))
                    judge(surv.fillna(0.0).to_dict())
            need = max(total / len(here), n1)
            max_intact, max_n1 = max(max_intact, total), max(max_n1, n1)
            if need > best["need"]:
                best = {"need": need, "period": int(period), "hour": int(hour)}
        ratings = [rating[x] for x in members]
        unit_rating = min(ratings)
        required = max(best["need"], 0.0) * (1.0 + m)
        reason = _supply_reason(members, flows, absent) if partly else ""
        recommended = _standard_up(required)
        if (reason or unsolved) and not math.isnan(recommended):          # NaN: no standard size is large enough, which stays said
            mean = sum(ratings) / n
            up = _standard_up(mean)
            recommended = max(recommended, mean if len(set(ratings)) == 1 or math.isnan(up) else up)
        rows.append({
            "group": group, "units": n, "unit_rating_mva": unit_rating,
            "max_s_intact_mva": max_intact, "max_s_n1_mva": max_n1,
            "required_unit_mva": required, "recommended_unit_mva": recommended,
            "adequate": bool(worst["excess"] <= 1e-9) and not reason and not unsolved,
            "utilisation": worst["util"], "worst_unit": worst["unit"],
            "worst_period": best["period"], "worst_hour": best["hour"],
            "unconverged_hours": len(unsolved), "margin": m,
            "n_minus_1": bool(criteria.n_minus_1 and n >= 2),
            UNIT_RATINGS: units_text(ratings).removesuffix(" MVA") if len(set(ratings)) > 1 else "",
            SIZING_REASON: reason,
        })
    unequal = any(r[UNIT_RATINGS] for r in rows)
    return pd.DataFrame(rows, columns=SIZING_COLUMNS + [UNIT_RATINGS] * unequal + [SIZING_REASON] * partly)
