"""
The power factor of a project's loads: what the project states, else a default by load kind (LOAD-PF-1).

One rule for everything that needs a load's reactive power, so that two load flows of one project never rest on
different loads. A reactive demand the project gives (``q_set``, a value or a profile) always wins; it is never
replaced by the default. A default is an assumption and is tagged so by the caller.

PyPSA gives every load ``q_set`` 0 and leaves an all-default column out of a saved network, so a 0 says nothing by
itself. It is stated only where ``Q_SET_SOURCE`` has an entry for that load. Another load's demand does not count: a
demand typed on one load must not move the others to power factor 1. An importer that reads demands from a file says so
in that column. A Link that draws power (an electrolyser,
a mill) has no reactive demand in PyPSA, so for it only ``default_load_pf`` applies.
"""

import math

import numpy as np
import pandas as pd

from gridspine.ingest.campus import IT_LOAD
from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import clip
from gridspine.schema.sources import WRITTEN_BY_DRAFT, is_assumed

#: Power factor (lagging) of a load nobody gave one: the corrected value large sites aim for and grids ask of
#: them. Motors without compensation are lower, and so is a thyristor rectifier without filters. Sources:
#: ``.scratch/value-sources/load-pf-table.md``.
LOAD_PF = 0.95
#: The same for an IT load, whose power supplies correct theirs. Only for a load that is IT alone.
IT_LOAD_PF = 0.98
#: Column of ``n.loads`` that says who gave the reactive demand; empty: nobody did, or not recorded.
Q_SET_SOURCE = "q_set_source"
#: Hours at or below this share of a load's peak MW say nothing about its power factor.
PART_LOAD_FROM = 0.1
#: A demand up to this share of the load's peak MW is rounding, not a demand.
ROUNDING = 0.001
#: Two power factors closer than this are the same one.
PF_SAME = 1e-6
#: A Link that never draws more than this (MW) is idle: the solver's rounding.
DRAWS_MW = 1e-3
#: ``Q_SET_SOURCE`` of a demand read from a grid file.
FROM_FILE = "file"
#: Column the RAW reader fills on each load it reads: the proof for a network imported before ``Q_SET_SOURCE``.
RAW_LOAD = "p_constant_power_mw"
#: Where ``load_mvar`` took a load's Mvar from.
STATED, CAMPUS_FILE, DEFAULT = "project", "campus file", "assumed"
CAMPUS_COLUMNS = ("pf", "typed", "kind")
MVAR_TABLE = ("load", "source", "pf", "pf_campus_file", "kind")
DEMAND_COLUMNS = ["p_mw", "q_mvar", "pf", "pf_lowest", "q_leading_mvar"]


def default_load_pf(kind) -> float:
    """
    The assumed power factor of a load of ``kind`` (``ingest.campus.LOAD_KINDS``); a kind nobody stated, or one
    this code does not know, gets the common value.
    """
    return IT_LOAD_PF if kind == IT_LOAD else LOAD_PF


def stated_loads(n, imported=()) -> pd.Series:
    """Per Load of ``n``: whether the project states its reactive demand (module docstring). ``imported`` names loads
    that a grid file gave before ``Q_SET_SOURCE`` was recorded; a RAW load is known by ``RAW_LOAD``."""
    q = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    given = (q != 0.0).any().reindex(n.loads.index, fill_value=False).astype(bool)
    if Q_SET_SOURCE in n.loads:
        given |= n.loads[Q_SET_SOURCE].fillna("").astype(str).str.strip() != ""
    if RAW_LOAD in n.loads:
        given |= n.loads[RAW_LOAD].notna()
    return given | n.loads.index.isin(list(imported))


def campus_load_pf(spec) -> pd.DataFrame:
    """What a campus file says of the power factor of the project's loads, by project name: ``pf``, ``typed`` and
    ``kind``. Only a number someone put into the file counts; the draft's own come from the project or are assumed, and
    then the default of the kind the file names applies. A load split over several units: their MW and Mvar added up,
    and typed only when every one of them is. A load with neither a typed number nor a kind is left out. A typed
    number no load can have is refused: the file was changed outside the app."""
    parts = {}
    for u in spec["campus"]["units"].values():
        if u.get("kind") == "load" and u.get("pypsa_name") is not None:
            pf, source, kind = u["pf"]["value"], u["pf"].get("source"), u.get("load_kind")
            kind = kind.get("value") if isinstance(kind, dict) else kind
            typed = not is_assumed(source) and source not in WRITTEN_BY_DRAFT
            if not typed:
                pf = default_load_pf(kind)
            elif isinstance(pf, bool) or not (isinstance(pf, (int, float)) and 0 < pf <= 1):
                raise ContractError(f"the power factor of load {clip(str(u['pypsa_name']))} in the campus file must be "
                                    "above 0 and up to 1")
            p = float(u["p_mw"]["value"])
            parts.setdefault(str(u["pypsa_name"]), []).append((p, p * math.tan(math.acos(float(pf))), float(pf), typed, kind))
    rows = {}
    for name, units in parts.items():
        typed, kinds = [u[3] for u in units], {u[4] for u in units}
        if any(typed) or kinds != {None}:
            p, q = sum(u[0] for u in units), sum(u[1] for u in units)
            rows[name] = {"pf": p / math.hypot(p, q) if p > 0 and len(units) > 1 else units[0][2],
                          "typed": all(typed), "kind": kinds.pop() if len(kinds) == 1 else None}
    return pd.DataFrame.from_dict(rows, orient="index", columns=list(CAMPUS_COLUMNS))


def refuse_infinite_mvar(n) -> None:
    """Refuse by name a switched-on load on an AC bus whose reactive demand is infinite in some hour: it states
    something, but nothing a study can use. An empty (NaN) one is no demand."""
    on_ac = _ac(n).reindex(n.loads["bus"], fill_value=True).to_numpy() & n.loads["active"].astype(bool).to_numpy()
    endless = np.isinf(n.get_switchable_as_dense("Load", "q_set").astype(float)).any()
    for name in n.loads.index[on_ac]:
        if endless[name]:
            raise ContractError(f"the reactive demand of load {clip(str(name))} is infinite; correct it in the project")


def load_mvar(n, kinds=None, campus=None, imported=()) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The Mvar of every switched-on load on an AC bus in every hour, and ``MVAR_TABLE`` with where each came from.

    In this order: what the project states (``stated_loads``), the campus file's typed power factor (``campus``, from
    ``campus_load_pf``), the default of the load's kind (``kinds``, by name). The last two follow the load's MW in each
    hour, as the campus study does. ``pf`` is at the peak MW, negative when leading, NaN for a load that never draws;
    ``pf_campus_file`` is the file's number where the project's own wins over it, ``kind`` the load's kind or None.
    ``n`` is not changed.
    """
    kinds, stated, own = kinds or {}, stated_loads(n, imported), stated_demands(n, imported)
    carrier = n.loads["bus"].map(n.buses["carrier"]).fillna("").astype(str)
    names = n.loads.index[carrier.isin(["AC", ""]) & n.loads["active"].astype(bool)]
    p_all = n.get_switchable_as_dense("Load", "p_set").fillna(0.0)
    q_all = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    rows, series = [], {}
    for name in names:
        file = campus.loc[name] if campus is not None and name in campus.index else None
        typed = file is not None and bool(file["typed"])
        if stated[name]:
            series[name], source = q_all[name].astype(float), STATED
            pf = own.at[name, "pf"] if name in own.index else math.nan
        else:
            pf = float(file["pf"]) if file is not None else default_load_pf(kinds.get(name))
            source = CAMPUS_FILE if typed else DEFAULT
            sign = float(n.loads.at[name, "sign"])  # -1: a consumer; +1: the load feeds in where its MW are positive
            drawn = (-sign * p_all[name].astype(float)).clip(lower=0.0)
            series[name] = -sign * drawn * math.tan(math.acos(pf))
        rows.append((name, source, pf, float(file["pf"]) if source == STATED and typed else math.nan,
                     (file["kind"] if file is not None else None) or kinds.get(name)))
    return (pd.DataFrame(series, index=n.snapshots, columns=names, dtype=float),
            pd.DataFrame(rows, columns=list(MVAR_TABLE)))


def _ac(n) -> pd.Series:
    return n.buses["carrier"].fillna("").astype(str).isin(["AC", ""])


def links_off_ac(n) -> list[str]:
    """The Links from an AC bus to another carrier (an electrolyser, a compressor). The campus study drafts each as a
    load at ``LOAD_PF``; PyPSA gives a Link no Mvar, so elsewhere it counts at power factor 1. The charger of a marked
    storage is a converter, not a load."""
    ac = _ac(n)
    chargers = set(n.stores["charger"].dropna()) if "charger" in n.stores else set()
    return [x for x in n.links.index if x not in chargers and ac.get(n.links.at[x, "bus0"], False)
            and not ac.get(n.links.at[x, "bus1"], True)]


def links_at_pf_one(n) -> list[str]:
    """``links_off_ac`` that draw power in the solved dispatch."""
    p0 = n.links_t["p0"]
    return [x for x in links_off_ac(n) if x in p0 and p0[x].max() > DRAWS_MW]


def buses_behind(n, link, connections=()) -> set[str]:
    """The AC buses that ``link`` (bus0 grid, bus1 campus) feeds: reached from its bus1 without passing its bus0, a
    switched-off branch or one of the site's other grid ``connections`` (Links, by name)."""
    ac, grid = _ac(n), n.links.at[link, "bus0"]
    others = n.links.drop(index=[link, *n.links.index.intersection(list(connections)).drop(link, errors="ignore")])
    ends = [(b0, b1) for frame in (n.lines, n.transformers, others)
            for b0, b1, on in zip(frame["bus0"], frame["bus1"], frame["active"]) if on and ac.get(b0, False) and ac.get(b1, False)]
    found, front = set(), {n.links.at[link, "bus1"]}
    while front:
        found |= front
        front = {b for e in ends for a, b in (e, e[::-1]) if a in front} - found - {grid}
    return found


def stated_demands(n, imported=()) -> pd.DataFrame:
    """
    The loads whose reactive demand the project states, by name; a load that never draws MW is left out.

    ``p_mw``, ``q_mvar``, ``pf``: at the load's peak MW (of several equal peaks, the hour with the most Mvar). ``pf``
    is negative for a leading demand. ``pf_lowest``: the lowest lagging power factor of its hours above
    ``PART_LOAD_FROM`` of the peak, below ``pf`` where the Mvar do not follow the MW. ``q_leading_mvar``: the largest
    leading demand of any hour, 0 up to ``ROUNDING`` of the peak MW.
    """
    stated = stated_loads(n, imported)
    p_all = n.get_switchable_as_dense("Load", "p_set")
    q_all = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    rows = {}
    for name in stated.index[stated]:
        p, q = p_all[name].astype(float), q_all[name].astype(float)
        peak = float(p.max())
        if not peak > 0:
            continue
        q = q.where(q.abs() > ROUNDING * peak, 0.0)
        at_peak = q[p == peak]
        demand = float(at_peak.max() if (at_peak >= 0).any() else at_peak.min())
        drawn = p > PART_LOAD_FROM * peak
        rows[str(name)] = {
            "p_mw": peak,
            "q_mvar": demand,
            "pf": math.copysign(peak / math.hypot(peak, demand), demand or 1.0),
            "pf_lowest": float((p / np.hypot(p, q.clip(lower=0.0)))[drawn].min()),
            "q_leading_mvar": max(float(-q.min()), 0.0),
        }
    return pd.DataFrame.from_dict(rows, orient="index", columns=DEMAND_COLUMNS)


def left_out_mvar(n, name, pf) -> float:
    """The largest Mvar of any hour that load ``name`` states above what the constant power factor ``pf`` gives it."""
    p = n.get_switchable_as_dense("Load", "p_set", inds=[name])[name]
    q = n.get_switchable_as_dense("Load", "q_set", inds=[name]).fillna(0.0)[name]
    return max(float((q - p.clip(lower=0.0) * math.tan(math.acos(pf))).max()), 0.0)
