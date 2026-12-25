"""
The EMT pack's network at the dispatch point (DC 50 PR-1).

An EMT engineer builds the campus network in PSCAD from these tables, at the
hour the bundle exports. The branch set is the PSS/E RAW's
(:func:`gridspine.handoff.raw_writer.branch_ids`, ``cap_ids``): every line, every
two-winding transformer, every series capacitor and its bypass breaker, in
that writer's order with its circuit ids, out-of-service rows included with
``in_service`` 0. A bus-bus switch the RAW does not write (one not on a
series capacitor's buses) is a ``bus_tie`` row, so a closed tie is never lost.

Values are ohm and microsiemens, totals over the element (per-km values times
length, divided or multiplied by ``parallel``). A transformer's R and X come
from ``raw_writer.trafo_impedance`` in ohm on the HV winding's rated voltage
``vn_hv_kv`` (never the bus kV); the tap is carried only in the tap and WINDV
columns.

A value an EMT study needs that the network does not hold (zero sequence of a
line, a vector group, a P, Q or vm setpoint) is left empty and listed for
``to_be_supplied.csv``; it is never written as 0. A campus hour sets P and status
only (``campus_flow.apply_hour`` puts 0 in every unit's Q, and a bank keeps the step 0
it was built with), so with ``hour=True`` those cells are empty and listed too, unless the
study's reactive dispatch of the hour is on the network (``emt_pack``'s ``corrected``); a
load's Q, from its power factor, stays. Tap columns are empty for a transformer
without a tap changer, or with one the RAW does not apply (not "Ratio"). A table this export does not model
(:data:`UNMODELLED`, a non-capacitor ``impedance``, a closed bus-bus switch with an
impedance) is refused by name when it
holds an in-service row; its out-of-service rows are listed in
``network/excluded.csv``. So is every element that is dead at the dispatch
point, with every reason joined: out of service, an open line or transformer
switch, a dead bus, an open bypass or bus tie.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import pandas as pd

from gridspine.handoff.emt_workbook import _vector_group, header
from gridspine.handoff.raw_writer import (
    SBASE_MVA,
    _bus_numbers,
    branch_ids,
    cap_ids,
    cap_pu,
    trafo_impedance,
)
from gridspine.schema.contracts import ContractError
from gridspine.static import series_caps as SC

WHAT = "EMT network export"
DIR = "network"
BUSES_CSV = f"{DIR}/buses.csv"
BRANCHES_CSV = f"{DIR}/branches.csv"
INJECTIONS_CSV = f"{DIR}/injections.csv"
SHUNTS_CSV = f"{DIR}/shunts.csv"
EXCLUDED_CSV = f"{DIR}/excluded.csv"
BUILDER = "build_network.py"
SHEET = "network"

#: tables this export does not model: refused by name when one holds an in-service row
UNMODELLED = (
    "trafo3w",
    "dcline",
    "ward",
    "xward",
    "motor",
    "asymmetric_load",
    "asymmetric_sgen",
    "svc",
    "ssc",
    "tcsc",
    "vsc",
)

_TEXT_BRANCH = [
    "kind",
    "name",
    "from_bus",
    "to_bus",
    "ckt",
    "in_service",
    "tap_side",
    "vector_group",
    "note",
]
_NUM_BRANCH = [
    "r_ohm",
    "x_ohm",
    "b_us",
    "g_us",
    "r0_ohm",
    "x0_ohm",
    "b0_us",
    "length_km",
    "parallel",
    "sn_mva",
    "vn_hv_kv",
    "vn_lv_kv",
    "pfe_kw",
    "i0_percent",
    "windv1_pu",
    "windv2_pu",
    "tap_pos",
    "tap_neutral",
    "tap_step_percent",
    "shift_degree",
]
_TEXT_BUS = ["number", "name", "in_service"]
_NUM_BUS = ["vn_kv"]
_TEXT_INJ = ["kind", "name", "bus", "in_service", "note"]
_NUM_INJ = ["p_mw", "q_mvar", "vm_pu", "va_degree", "sn_mva"]
_TEXT_SHUNT = ["name", "bus", "in_service"]
_NUM_SHUNT = ["q_mvar", "p_mw", "vn_kv", "step", "max_step"]
EXCLUDED_COLUMNS = ["table", "name", "why"]

_Z0_WHY = "line zero sequence for unbalanced faults (TRGC 17); the network holds none"
_VG_WHY = (
    "transformer vector group for the EMT model; the campus holds no windings for it"
)
_G_WHY = "line shunt conductance; the network holds none"
_SETPOINT_WHY = (
    "{what} setpoint of this unit at the dispatch point; the network holds none"
)
_HOUR_WHY = "the dispatch hour holds P and status only"
_OOS = "out of service at the dispatch point"
_OPEN = "an open switch at bus {bus} takes it out"
_DEAD_BUS = "its bus {bus} is out of service"
_OPEN_BYPASS = "open bypass breaker: the series capacitor carries the current"
_SLACK = "slack: P balances the network, so none is set"
_GEN_Q = "voltage-controlled: Q follows from vm, so none is set"
_TRAFO_NOTE = (
    "R, X in ohm on the rated HV winding voltage; tap in the tap and WINDV columns"
)
_TAP_NOTE = "; its tap changer (type {kind}) is not applied in the RAW, so its tap columns are empty"
_CAP_Z0 = "series capacitor: zero sequence equals positive (per-phase bank, no mutual coupling)"
_BYPASS = (
    "bypass breaker of the series capacitor on the same buses; in_service 1 = closed"
)
_TIE = "bus-bus switch; in_service 1 = closed"


class NetworkTables(NamedTuple):
    buses: pd.DataFrame
    branches: pd.DataFrame
    injections: pd.DataFrame
    shunts: pd.DataFrame
    excluded: pd.DataFrame
    gaps: list  # to_be_supplied rows: sheet, element, param, why


def _frame(rows, text, numeric) -> pd.DataFrame:
    """Rows keyed by bare field name, written with ``header`` (unit) columns."""
    cols = [*text, *numeric]
    df = pd.DataFrame(rows, columns=cols)
    return df.rename(columns={p: header(p) for p in numeric})


def _num(v):
    """A finite float, else None (never 0 for a value not held)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _refuse_unmodelled(net, excluded) -> None:
    for table in UNMODELLED:
        if (
            table not in net
        ):  # an older pandapower net without the table: nothing to lose
            continue
        df = net[table]
        live = df[df["in_service"].astype(bool)]
        if not live.empty:
            raise ContractError(
                f"{WHAT}: {table} {sorted(map(str, live['name']))} in service; this export "
                f"writes no {table}, so the EMT network would lose it"
            )
        excluded += [{"table": table, "name": str(n), "why": _OOS} for n in df["name"]]
    imp = net.impedance
    if not imp.empty:
        caps = set(SC.series_caps(net, live_only=False).index)
        other = imp.loc[[k for k in imp.index if k not in caps]]
        live = other[other["in_service"].astype(bool)]
        if not live.empty:
            raise ContractError(
                f"{WHAT}: impedance {sorted(map(str, live['name']))} in service and not a "
                "series capacitor; this export writes no other impedance"
            )
        excluded += [
            {"table": "impedance", "name": str(n), "why": _OOS} for n in other["name"]
        ]


def _open_switches(net) -> dict:
    """``{(et, element index): [bus, ...]}`` of every open line ('l') or transformer ('t') switch."""
    sw = net.switch
    out = {}
    for _, s in sw[sw["et"].isin(["l", "t"]) & ~sw["closed"].astype(bool)].iterrows():
        out.setdefault((s["et"], int(s["element"])), []).append(int(s["bus"]))
    return out


def _status(net, table, name, live, buses, names, excluded, switched=()) -> int:
    """
    1 when the element is live; 0, listed with every reason joined, when it is out of
    service, switched out (``switched``: the buses of its open switches) or on a dead bus.
    """
    why = [] if live else [_OOS]
    why += [_OPEN.format(bus=names[b]) for b in switched]
    why += [
        _DEAD_BUS.format(bus=names[b])
        for b in buses
        if not bool(net.bus.at[b, "in_service"])
    ]
    if why:
        excluded.append({"table": table, "name": name, "why": "; ".join(why)})
    return 0 if why else 1


def _name(v, table, k) -> str:
    """An element's name, or ``<table> <index>`` for an unnamed one."""
    return v if isinstance(v, str) and v else f"{table} {k}"


#: each element table's bus columns
_BUS_COLUMNS = {
    "line": ("from_bus", "to_bus"),
    "trafo": ("hv_bus", "lv_bus"),
    "impedance": ("from_bus", "to_bus"),
    "ext_grid": ("bus",),
    "gen": ("bus",),
    "sgen": ("bus",),
    "storage": ("bus",),
    "load": ("bus",),
    "shunt": ("bus",),
}


def _refuse_unknown_buses(net) -> None:
    """Refuse by name an element (or a switch) on a bus the network does not hold."""
    known = set(net.bus.index)
    bad = []
    for table, cols in _BUS_COLUMNS.items():
        for k, r in net[table].iterrows():
            missing = [int(r[c]) for c in cols if r[c] not in known]
            if missing:
                bad.append(f"{table} {_name(r['name'], table, k)} (bus {missing})")
    for k, r in net.switch.iterrows():
        ends = [r["bus"]] + ([r["element"]] if r["et"] == "b" else [])
        missing = [int(b) for b in ends if b not in known]
        if missing:
            bad.append(f"switch {_name(r['name'], 'switch', k)} (bus {missing})")
    if bad:
        raise ContractError(
            f"{WHAT}: element(s) on a bus the network does not hold: {bad}"
        )


def _per_km(v, km, factor):
    """A per-km value times length and ``factor``, or None when not held."""
    return None if v is None else v * km * factor


def _lines(net, ids, names, opened, excluded, gaps, f_hz):
    out = []
    w = 2 * math.pi * f_hz
    for (k, ln), (_, _, ckt) in zip(net.line.iterrows(), ids):
        name = _name(ln["name"], "line", k)
        par = float(ln.get("parallel", 1))
        km = float(ln["length_km"])
        z = {
            "r_ohm": ln["r_ohm_per_km"] * km / par,
            "x_ohm": ln["x_ohm_per_km"] * km / par,
            "b_us": w * ln["c_nf_per_km"] * 1e-3 * km * par,  # nF -> uS: 1e-9 F x 1e6
            "g_us": _per_km(_num(ln.get("g_us_per_km")), km, par),
        }
        if z["g_us"] is None:
            gaps.append(
                {"sheet": SHEET, "element": name, "param": "g_us", "why": _G_WHY}
            )
        zero = {
            "r0_ohm": _num(ln.get("r0_ohm_per_km")),
            "x0_ohm": _num(ln.get("x0_ohm_per_km")),
            "b0_us": _num(ln.get("c0_nf_per_km")),
        }
        for p, v in zero.items():
            if v is None:
                gaps.append(
                    {"sheet": SHEET, "element": name, "param": p, "why": _Z0_WHY}
                )
        zero = {
            "r0_ohm": _per_km(zero["r0_ohm"], km, 1 / par),
            "x0_ohm": _per_km(zero["x0_ohm"], km, 1 / par),
            "b0_us": _per_km(zero["b0_us"], km, w * 1e-3 * par),
        }
        out.append(
            {
                "kind": "line",
                "name": name,
                "from_bus": names[ln["from_bus"]],
                "to_bus": names[ln["to_bus"]],
                "ckt": ckt,
                "in_service": _status(
                    net,
                    "line",
                    name,
                    bool(ln["in_service"]),
                    (ln["from_bus"], ln["to_bus"]),
                    names,
                    excluded,
                    opened.get(("l", k), ()),
                ),
                **z,
                **zero,
                "length_km": km,
                "parallel": par,
            }
        )
    return out


def _tap(tr) -> tuple:
    """
    The tap columns and the row's note. A tap the RAW does not apply (a type other than
    "Ratio", as ``raw_writer._tap_ratio`` reads it) leaves the columns empty and is named.
    """
    tap = {
        "tap_side": tr.get("tap_side"),
        "tap_pos": _num(tr.get("tap_pos")),
        "tap_neutral": _num(tr.get("tap_neutral")),
        "tap_step_percent": _num(tr.get("tap_step_percent")),
    }
    kind = tr.get("tap_changer_type", "Ratio")
    if kind == "Ratio" or tap["tap_pos"] is None:
        return tap, _TRAFO_NOTE
    return dict.fromkeys(tap), _TRAFO_NOTE + _TAP_NOTE.format(
        kind=kind if isinstance(kind, str) else "none"
    )


def _trafos(net, ids, names, opened, excluded, gaps, windings):
    out = []
    for (k, tr), (_, _, ckt) in zip(net.trafo.iterrows(), ids):
        name = _name(tr["name"], "trafo", k)
        r_pu, x_pu, windv1, windv2 = trafo_impedance(net, tr)
        zbase = (
            float(tr["vn_hv_kv"]) ** 2 / SBASE_MVA
        )  # rated HV winding (GK A (66) E2)
        w = windings.get(name)
        group = _vector_group(w) if w is not None else None
        tap, note = _tap(tr)
        if group is None:
            gaps.append(
                {
                    "sheet": SHEET,
                    "element": name,
                    "param": "vector_group",
                    "why": _VG_WHY,
                }
            )
        out.append(
            {
                "kind": "trafo",
                "name": name,
                "from_bus": names[tr["hv_bus"]],
                "to_bus": names[tr["lv_bus"]],
                "ckt": ckt,
                "in_service": _status(
                    net,
                    "trafo",
                    name,
                    bool(tr["in_service"]),
                    (tr["hv_bus"], tr["lv_bus"]),
                    names,
                    excluded,
                    opened.get(("t", k), ()),
                ),
                "r_ohm": r_pu * zbase,
                "x_ohm": x_pu * zbase,
                "parallel": float(tr.get("parallel", 1)),
                "sn_mva": float(tr["sn_mva"]),
                "vn_hv_kv": float(tr["vn_hv_kv"]),
                "vn_lv_kv": float(tr["vn_lv_kv"]),
                "pfe_kw": _num(tr.get("pfe_kw")),
                "i0_percent": _num(tr.get("i0_percent")),
                "windv1_pu": float(windv1),
                "windv2_pu": float(windv2),
                **tap,
                "shift_degree": _num(tr.get("shift_degree")),
                "vector_group": group,
                "note": note,
            }
        )
    return out


def _caps(net, names, excluded):
    """The series capacitors, then their bypass breakers, as ``cap_ids`` orders them."""
    ids = cap_ids(net, WHAT)
    joined = SC._switched(net)
    caps, bypasses = [], []
    for k, (_, _, ckt, byp) in ids.items():
        sc = net.impedance.loc[k]
        name = _name(sc["name"], "impedance", k)
        a, b = int(sc["from_bus"]), int(sc["to_bus"])
        zbase = float(net.bus.at[a, "vn_kv"]) ** 2 / SBASE_MVA
        r_pu, x_pu = cap_pu(net, k, WHAT)
        live = _status(
            net, "impedance", name, bool(sc["in_service"]), (a, b), names, excluded
        )
        closed = frozenset((a, b)) in joined
        if not closed:
            excluded.append(
                {"table": "bypass", "name": f"{name}~bypass", "why": _OPEN_BYPASS}
            )
        caps.append(
            {
                "kind": "series_cap",
                "name": name,
                "from_bus": names[a],
                "to_bus": names[b],
                "ckt": ckt,
                "in_service": live,
                "r_ohm": r_pu * zbase,
                "x_ohm": x_pu * zbase,
                "r0_ohm": r_pu * zbase,
                "x0_ohm": x_pu * zbase,
                "note": _CAP_Z0,
            }
        )
        bypasses.append(
            {
                "kind": "bypass",
                "name": f"{name}~bypass",
                "from_bus": names[a],
                "to_bus": names[b],
                "ckt": byp,
                "in_service": int(closed),
                "note": _BYPASS,
            }
        )
    return caps + bypasses


def _refuse_switch_impedance(net) -> None:
    """Refuse by name a closed bus-bus switch with an impedance: a tie row would drop it."""
    sw = net.switch
    bad = [
        _name(s["name"], "switch", k)
        for k, s in sw[(sw["et"] == "b") & sw["closed"].astype(bool)].iterrows()
        if (_num(s.get("z_ohm")) or 0.0) > 0
    ]
    if bad:
        raise ContractError(
            f"{WHAT}: closed bus-bus switch(es) {bad} with z_ohm > 0; this export writes "
            "a plain tie, so the EMT network would lose the impedance"
        )


def _ties(net, names, excluded):
    """Bus-bus switches not on a series capacitor's buses (the bypass rows carry those)."""
    caps = SC.series_caps(net, live_only=False)
    cap_pairs = {
        frozenset((int(a), int(b)))
        for a, b in zip(caps.get("from_bus", []), caps.get("to_bus", []))
    }
    out = []
    sw = net.switch
    for k, s in sw[sw["et"] == "b"].iterrows():
        a, b = int(s["bus"]), int(s["element"])
        if frozenset((a, b)) in cap_pairs:
            continue
        name = _name(s["name"], "switch", k)
        closed = bool(s["closed"])
        if not closed:
            excluded.append(
                {"table": "switch", "name": name, "why": "open bus-bus switch"}
            )
        out.append(
            {
                "kind": "bus_tie",
                "name": name,
                "from_bus": names[a],
                "to_bus": names[b],
                "ckt": None,
                "in_service": int(closed),
                "note": _TIE,
            }
        )
    return out


def _hour_gap(gaps, name, what) -> None:
    """List a value the dispatch hour does not hold; its cell stays empty."""
    gaps.append({"sheet": SHEET, "element": name, "param": what, "why": _HOUR_WHY})


def _injections(net, names, excluded, gaps, hour):
    out = []

    def setpoint(name, what, v):
        v = _num(v)
        if v is None:
            gaps.append(
                {
                    "sheet": SHEET,
                    "element": name,
                    "param": what,
                    "why": _SETPOINT_WHY.format(what=what),
                }
            )
        return v

    for table in ("ext_grid", "gen", "sgen", "storage", "load"):
        df = net[table]
        for k, u in df.iterrows():
            name = _name(u["name"], table, k)
            live = _status(
                net, table, name, bool(u["in_service"]), (u["bus"],), names, excluded
            )
            scal = float(u.get("scaling", 1.0))  # the RAW writes p and q times scaling
            row = {
                "kind": table,
                "name": name,
                "bus": names[u["bus"]],
                "in_service": live,
                "sn_mva": _num(u.get("sn_mva")),
            }
            if table == "ext_grid":
                row.update(
                    vm_pu=setpoint(name, "vm_pu", u.get("vm_pu")),
                    va_degree=setpoint(name, "va_degree", u.get("va_degree")),
                    note=_SLACK,
                )
            elif table == "gen":
                row.update(
                    p_mw=setpoint(name, "p_mw", u["p_mw"] * scal),
                    vm_pu=setpoint(name, "vm_pu", u.get("vm_pu")),
                    note=_GEN_Q,
                )
            else:
                row.update(p_mw=setpoint(name, "p_mw", u["p_mw"] * scal))
                if hour and table != "load":
                    _hour_gap(gaps, name, "q_mvar")
                else:
                    row.update(
                        q_mvar=setpoint(
                            name, "q_mvar", u.get("q_mvar", math.nan) * scal
                        )
                    )
            out.append(row)
    return out


def _shunts(net, names, excluded, gaps, hour):
    out = []
    for k, s in net.shunt.iterrows():
        name = _name(s["name"], "shunt", k)
        live = _status(
            net, "shunt", name, bool(s["in_service"]), (s["bus"],), names, excluded
        )
        if hour:
            _hour_gap(gaps, name, "step")
        out.append(
            {
                "name": name,
                "bus": names[s["bus"]],
                "in_service": live,
                "q_mvar": float(s["q_mvar"]),
                "p_mw": float(s["p_mw"]),
                "vn_kv": _num(s.get("vn_kv")),
                "step": None if hour else _num(s.get("step")),
                "max_step": _num(s.get("max_step")),
            }
        )
    return out


def network_tables(net, windings=None, hour=False) -> NetworkTables:
    """
    The EMT network tables of ``net`` at its dispatch point (see the module doc).

    ``windings`` maps a transformer name to its campus windings (``Campus.windings``)
    for its vector group. ``hour`` says that ``net`` is a campus with an hour's P and
    status on it: a unit's Q and a shunt's step are then the builder's zeros, not
    setpoints, so they are left empty and listed.
    """
    excluded = []
    _refuse_unknown_buses(net)
    _refuse_switch_impedance(net)
    _refuse_unmodelled(net, excluded)
    names = net.bus["name"].astype(str)
    nums = _bus_numbers(net)
    gaps = []
    opened = _open_switches(net)
    line_ids, trafo_ids = branch_ids(net)
    buses = [
        {
            "number": nums[net.bus.at[i, "name"]],
            "name": names[i],
            "in_service": int(bool(b["in_service"])),
            "vn_kv": float(b["vn_kv"]),
        }
        for i, b in net.bus.iterrows()
    ]
    for i, b in net.bus.iterrows():
        if not bool(b["in_service"]):
            excluded.append({"table": "bus", "name": names[i], "why": _OOS})
    branches = (
        _lines(net, line_ids, names, opened, excluded, gaps, float(net.f_hz))
        + _trafos(net, trafo_ids, names, opened, excluded, gaps, windings or {})
        + _caps(net, names, excluded)
        + _ties(net, names, excluded)
    )
    return NetworkTables(
        _frame(buses, _TEXT_BUS, _NUM_BUS),
        _frame(branches, _TEXT_BRANCH, _NUM_BRANCH),
        _frame(_injections(net, names, excluded, gaps, hour), _TEXT_INJ, _NUM_INJ),
        _frame(_shunts(net, names, excluded, gaps, hour), _TEXT_SHUNT, _NUM_SHUNT),
        pd.DataFrame(excluded, columns=EXCLUDED_COLUMNS),
        gaps,
    )


def _csv(df: pd.DataFrame) -> str:
    return df.to_csv(index=False, lineterminator="\n")


def network_texts(net, windings=None, hour=False) -> tuple:
    """``({pack path: text}, to_be_supplied rows)``: the network CSVs and the builder stub."""
    t = network_tables(net, windings, hour)
    texts = {
        BUSES_CSV: _csv(t.buses),
        BRANCHES_CSV: _csv(t.branches),
        INJECTIONS_CSV: _csv(t.injections),
        SHUNTS_CSV: _csv(t.shunts),
        EXCLUDED_CSV: _csv(t.excluded),
        BUILDER: builder_text(),
    }
    return texts, t.gaps


README_NOTE = f"""
Network: `{DIR}/` holds the campus network at this bundle's dispatch hour, the PSS/E RAW's
branch set (lines, transformers, series capacitors and their bypass breakers, with the RAW's
circuit ids) plus bus-bus switches as `bus_tie` rows. Every row dead at the hour (out of
service, switched out, on a dead bus, an open bypass or tie) carries `in_service` 0 and is listed
with its reasons in `{EXCLUDED_CSV}`; the RAW does not read switches, so a row an open line or
transformer switch takes out is still live there. Values are ohm and microsiemens totals per
element; a transformer's R and X are in ohm on its rated HV winding voltage (`vn_hv_kv`), and
its tap is given only in the tap and WINDV columns; its magnetising data are `pfe_kw` and
`i0_percent`. Its `sn_mva` and `pfe_kw` are for one of its `parallel` units, not the total.
{{hour}}
Injections use pandapower signs (load P consumed positive,
generation P produced positive) times `scaling`, as the RAW writes them; a shunt's Q is per step,
absorbed positive, at its `vn_kv`. Harmonic filters are in `filters.csv`, not here. A
combined-cycle plant is one unit here, split into its machines only in the RAW. Empty tap columns
mean no tap changer, or one the RAW does not apply (the row's `note` names it). `{BUILDER}` reads these tables into a PSCAD project; it has not been run
against PSCAD here. {{chain}}
"""
UNTIED = """The manifest's `chain_fingerprint` ties the pack to a study-chain record when
the exporter is given one (`chain_fingerprint=`); a pack without it was not tied to a chain record."""
TIED = """The manifest's `chain_fingerprint` ties the pack to the project's {stage} record
(`chain_stage`) in its study chain; it says nothing about a later stage."""


def tied_to(chain_stage) -> str:
    """The README's sentence on the study-chain record cited, naming its stage; without one, how to cite one."""
    if chain_stage is None:
        return UNTIED
    return TIED.format(stage=chain_stage.replace("_", " "))


HOUR_ONLY = """The dispatch hour holds P and status only: each unit's Q and each shunt's step is an empty
cell, listed in `to_be_supplied.csv`, and is not 0; a load's Q comes from its power factor."""
HOUR_CORRECTED = """The hour is after the study's reactive correction: each unit's Q and each shunt's step is
the one of the study's reactive check; a load's Q comes from its power factor."""


def readme_note(chain_stage=None, corrected=False) -> str:
    """The network's README note, with what `tied_to` says and whether the hour holds its reactive correction."""
    return README_NOTE.format(
        chain=tied_to(chain_stage), hour=HOUR_CORRECTED if corrected else HOUR_ONLY
    )


def builder_text() -> str:
    """The mhi.pscad network builder stub. Generated text, never executed here."""
    return f'''"""
PSCAD network builder, generated by gridspine (EMT pack).

Generated, never executed in CI and not run against a PSCAD install here.
Reads {BUSES_CSV}, {BRANCHES_CSV}, {INJECTIONS_CSV} and {SHUNTS_CSV} (next to this file)
and places one component per row on the project's Main canvas.

Every PSCAD call is from the MHI PSCAD Automation Library documentation, cited per call
(https://www.pscad.com/webhelp-v5-al/). The component definitions and their parameter names
depend on your library: fill DEFN and KEYS. A kind left as None is printed as TODO and not
placed. Wiring the components to their buses is left to the engineer (TODO).

Usage: python {BUILDER} <workspace.pswx> <project>
"""
import argparse
import csv
from pathlib import Path

import mhi.pscad

HERE = Path(__file__).resolve().parent

#: branch/injection kind -> component definition (TODO: set from your library)
DEFN = {{"line": None, "trafo": None, "series_cap": None, "bypass": None, "bus_tie": None,
        "ext_grid": None, "gen": None, "sgen": None, "storage": None, "load": None, "shunt": None}}
#: breakers: placed open when in_service is 0, never skipped
SWITCHES = ("bypass", "bus_tie")
#: kind -> {{CSV column: component parameter}} (TODO: set from your component definitions)
KEYS = {{kind: {{}} for kind in DEFN}}


def _rows(name):
    with open(HERE / name, newline="") as f:
        return list(csv.DictReader(f))


def _place(canvas, kind, row, x, y):
    if row.get("in_service") == "0" and kind not in SWITCHES:
        print(f"skipped {{kind}} {{row.get('name')}}: dead at the dispatch hour (see excluded.csv)")
        return
    defn = DEFN.get(kind)
    if defn is None:
        print(f"TODO {{kind}} {{row.get('name')}}: no component definition set in DEFN")
        return
    params = {{}}
    for c, p in KEYS[kind].items():
        if row.get(c) in (None, ""):  # not held by the pack: left unset, never 0
            print(f"TODO {{kind}} {{row.get('name')}}: {{c}} is blank, {{p}} left unset (see to_be_supplied.csv)")
        else:
            params[p] = row[c]
    # Canvas.create_component(defn, x, y, orient, **parameters):
    # https://www.pscad.com/webhelp-v5-al/reference/canvas.html#mhi.pscad.Canvas.create_component
    canvas.create_component(defn, x, y, **params)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the EMT pack's network in a PSCAD project.")
    ap.add_argument("workspace", help="the PSCAD workspace (.pswx)")
    ap.add_argument("project", help="the project (case) in that workspace")
    args = ap.parse_args(argv)
    # mhi.pscad.launch(): https://www.pscad.com/webhelp-v5-al/reference/launching.html#mhi.pscad.launch
    pscad = mhi.pscad.launch()
    # PSCAD.load(*filenames): https://www.pscad.com/webhelp-v5-al/reference/pscad.html#mhi.pscad.PSCAD.load
    pscad.load(args.workspace)
    # PSCAD.project(name): https://www.pscad.com/webhelp-v5-al/reference/pscad.html#mhi.pscad.PSCAD.project
    project = pscad.project(args.project)
    # Project.canvas(name): https://www.pscad.com/webhelp-v5-al/reference/project.html#mhi.pscad.Project.canvas
    canvas = project.canvas("Main")
    y = 2
    for name in ("{BRANCHES_CSV}", "{INJECTIONS_CSV}"):
        for row in _rows(name):
            _place(canvas, row["kind"], row, 2, y)
            y += 4
    for row in _rows("{SHUNTS_CSV}"):
        _place(canvas, "shunt", row, 2, y)
        y += 4
    # TODO: wire each component to its bus (from_bus/to_bus/bus columns); not automated here.
    # PSCAD.quit(): https://www.pscad.com/webhelp-v5-al/reference/pscad.html#mhi.pscad.PSCAD.quit
    pscad.quit()


if __name__ == "__main__":
    main()
'''
