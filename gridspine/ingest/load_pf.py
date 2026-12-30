"""
The power factor of a project's loads: what the project states, else a default by load kind (LOAD-PF-1).

One rule for everything that needs a load's reactive power, so that two load flows of one project never rest on
different loads. A reactive demand the project gives (``q_set``, a value or a profile) always wins; it is never
replaced by the default. A default is an assumption and is tagged so by the caller.

PyPSA gives every load ``q_set`` 0 and leaves an all-default column out of a saved network, so a 0 says nothing by
itself. It is stated only where ``Q_SET_SOURCE`` has an entry for that load. Another load's demand does not count: a
demand typed on one load must not move the others to power factor 1. An importer that reads demands from a file says so
in that column. A Link that draws power (an electrolyser, a mill) has no reactive demand in PyPSA: it counts at the
power factor typed in the campus file, else at ``LOAD_PF`` (``link_pf``).
"""

import math

import numpy as np
import pandas as pd

from gridspine.ingest.campus import IT_LOAD, PYPSA_SHARE
from gridspine.schema.contracts import ContractError
from gridspine.schema.refusal import clip
from gridspine.schema.sources import ASSUMED, PROJECT, WRITTEN_BY_DRAFT, is_assumed

#: Power factor (lagging) of a load nobody gave one: the corrected value large sites aim for and grids ask of
#: them. Motors without compensation are lower, and so is a thyristor rectifier without filters. Sources:
#: ``.scratch/value-sources/load-pf-table.md``.
LOAD_PF = 0.95
#: The same for an IT load, whose power supplies correct theirs. Only for a load that is IT alone.
IT_LOAD_PF = 0.98
#: Column of ``n.loads`` that says who gave the reactive demand; empty: nobody did, or not recorded.
Q_SET_SOURCE = "q_set_source"
#: Column of ``n.loads`` with the power factor typed on the load (lagging, above 0 and up to 1; empty: none). Not the
#: billing ``commercial.power_factor``.
CARD_PF = "load_pf"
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
STATED, CARD, CAMPUS_FILE, DEFAULT = "project", "load", "campus file", "assumed"
CAMPUS_COLUMNS = ("pf", "typed", "kind", "given", "one")
MVAR_TABLE = ("load", "source", "pf", "pf_campus_file", "pf_load", "file_zero", "kind")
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


def card_pf(n) -> pd.Series:
    """Per Load of ``n``: the power factor typed on it, NaN for none or for a number no load can have (which
    ``refuse_unusable_demand`` refuses by name)."""
    if CARD_PF not in n.loads:
        return pd.Series(math.nan, n.loads.index)
    pf = pd.to_numeric(n.loads[CARD_PF], errors="coerce").astype(float)
    return pf.where((pf > 0) & (pf <= 1))


def demand_sources(n, campus=None, imported=(), card=True) -> pd.Series:
    """Per Load of ``n``: what its reactive demand is taken from. The one place that holds the order (LOAD-PF-3 to -5):

    1. ``STATED``: the project's Mvar, where any hour has some;
    2. ``CARD``: the power factor typed on the load, also over a 0 Mvar that a grid file gave (LOAD-PF-4);
    3. ``STATED``: the project's 0 Mvar with a source (``stated_loads``);
    4. ``CAMPUS_FILE``: the power factor typed in the campus file (``campus``, from ``campus_pf_of``), so the
       number on the load counts before it (LOAD-PF-5);
    5. ``DEFAULT``: the default of the load's kind.

    ``card=False``: as if no load had a typed number.
    """
    q = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    has_mvar = (q != 0.0).any().reindex(n.loads.index, fill_value=False).astype(bool)
    typed = list(campus.index[campus["typed"].astype(bool)]) if campus is not None else []
    out = pd.Series(DEFAULT, n.loads.index, dtype=object)
    out[n.loads.index.isin(typed)] = CAMPUS_FILE
    out[stated_loads(n, imported)] = STATED
    out[card_pf(n).notna() & card] = CARD
    out[has_mvar] = STATED
    return out


def campus_load_pf(spec) -> pd.DataFrame:
    """What a campus file says of the power factor of the project's loads, by project name: ``pf``, ``typed`` and
    ``kind``. Only a number someone put into the file counts; the draft's own come from the project or are assumed, and
    then the default of the kind the file names applies. A load split over several units: their MW and Mvar added up,
    and typed only when every one of them is. A load with neither a typed number nor a kind is left out. A typed
    number no load can have is refused: the file was changed outside the app. For ``campus_pf_of``: ``given``, a number
    is typed on any of its units; ``one``, its units are one load for certain (a single one, or a share on each)."""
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
            parts.setdefault(str(u["pypsa_name"]), []).append(
                (p, p * math.tan(math.acos(float(pf))), float(pf), typed, kind, PYPSA_SHARE in u))
    rows = {}
    for name, units in parts.items():
        typed, kinds = [u[3] for u in units], {u[4] for u in units}
        if any(typed) or kinds != {None}:
            p, q = sum(u[0] for u in units), sum(u[1] for u in units)
            rows[name] = {"pf": p / math.hypot(p, q) if p > 0 and len(units) > 1 else units[0][2],
                          "typed": all(typed), "kind": kinds.pop() if len(kinds) == 1 else None,
                          "given": any(typed), "one": len(units) == 1 or all(u[5] for u in units)}
    return pd.DataFrame.from_dict(rows, orient="index", columns=list(CAMPUS_COLUMNS))


def campus_pf_of(n, campus) -> tuple[pd.DataFrame | None, list[str]]:
    """What of ``campus`` (``campus_load_pf``) counts in the project ``n``, and the names whose typed number does not.

    The file names an element by its name alone. A name that a load and a Link share takes nothing from it, neither the
    load nor the Link, where both draw from an AC bus, or where the file has two loads of that name without shares."""
    both = [] if campus is None else [x for x in campus.index if x in n.loads.index and x in n.links.index]
    if not both:
        return campus, []
    draws = set(drawing_links(n)) & set(_drawing_on_ac(n))
    unsure = [x for x in both if x in draws or not campus.at[x, "one"]]
    return campus.drop(index=unsure), [x for x in unsure if campus.at[x, "given"]]


def _drawing_on_ac(n) -> pd.Index:
    """The switched-on loads on an AC bus."""
    on_ac = _ac(n).reindex(n.loads["bus"], fill_value=True).to_numpy()
    return n.loads.index[on_ac & n.loads["active"].astype(bool).to_numpy()]


def endless_demand(n) -> list[str]:
    """The loads of ``_drawing_on_ac`` whose reactive demand is infinite in some hour."""
    endless = np.isinf(n.get_switchable_as_dense("Load", "q_set").astype(float)).any()
    return [name for name in _drawing_on_ac(n) if endless[name]]


def refuse_unusable_demand(n) -> None:
    """Refuse by name a switched-on load on an AC bus whose reactive demand is infinite in some hour, or whose typed
    power factor no load can have: it states something, but nothing a study can use. Empty (NaN) is neither."""
    usable, endless = card_pf(n), endless_demand(n)
    for name in _drawing_on_ac(n):
        if name in endless:
            raise ContractError(f"the reactive demand of load {clip(str(name))} is infinite; correct it in the project")
        if CARD_PF in n.loads and math.isnan(usable[name]) and n.loads.at[name, CARD_PF] not in ("", None) \
                and pd.notna(n.loads.at[name, CARD_PF]):
            raise ContractError(f"the power factor of load {clip(str(name))} must be above 0 and up to 1; "
                                "correct it in the project")


def load_mvar(n, kinds=None, campus=None, imported=(), card=True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The Mvar of every switched-on load on an AC bus in every hour, and ``MVAR_TABLE`` with where each came from.

    ``demand_sources`` holds the order; the default is that of the load's kind (``kinds``, by name). Mvar from a power
    factor follow the load's MW in each hour, as the campus study does. ``pf`` is at the peak MW, negative when leading,
    NaN for a load that never draws; ``pf_campus_file`` and ``pf_load`` are the numbers typed in the campus file and on
    the load where another source counts before them; ``file_zero``: a grid file's 0 Mvar is not used, because of the
    number on the load; ``kind`` the load's kind or None. ``n`` is not changed.
    """
    kinds, sources, own = kinds or {}, demand_sources(n, campus, imported, card), stated_demands(n, imported, card)
    typed_on, stated = card_pf(n), stated_loads(n, imported)
    carrier = n.loads["bus"].map(n.buses["carrier"]).fillna("").astype(str)
    names = n.loads.index[carrier.isin(["AC", ""]) & n.loads["active"].astype(bool)]
    p_all = n.get_switchable_as_dense("Load", "p_set").fillna(0.0)
    q_all = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    rows, series = [], {}
    for name in names:
        file = campus.loc[name] if campus is not None and name in campus.index else None
        typed = file is not None and bool(file["typed"])
        source = sources[name]
        if source == STATED:
            series[name] = q_all[name].astype(float)
            pf = own.at[name, "pf"] if name in own.index else math.nan
        else:
            pf = float(file["pf"]) if file is not None else default_load_pf(kinds.get(name))
            pf = float(typed_on[name]) if source == CARD else pf
            sign = float(n.loads.at[name, "sign"])  # -1: a consumer; +1: the load feeds in where its MW are positive
            drawn = (-sign * p_all[name].astype(float)).clip(lower=0.0)
            series[name] = -sign * drawn * math.tan(math.acos(pf))
        rows.append((name, source, pf, float(file["pf"]) if source in (STATED, CARD) and typed else math.nan,
                     typed_on[name] if source == STATED else math.nan, bool(source == CARD and stated[name]),
                     (file["kind"] if file is not None else None) or kinds.get(name)))
    return (pd.DataFrame(series, index=n.snapshots, columns=names, dtype=float),
            pd.DataFrame(rows, columns=list(MVAR_TABLE)))


def _ac(n) -> pd.Series:
    return n.buses["carrier"].fillna("").astype(str).isin(["AC", ""])


def link_draws(n) -> dict[str, list[tuple[str, pd.Series]]]:
    """
    What each switched-on Link that joins an AC bus to another carrier (an electrolyser, a compressor) takes from AC
    buses, by name: per port the bus and the MW there for 1 MW at its bus0, by snapshot. Above 0 times the Link's power
    is drawn; below is delivered (a fuel cell), and what the machine can do for the voltage there is not counted.

    Between two AC buses a Link carries power on: only a further port counts. The charger of a marked storage is a
    converter, not a load.
    """
    ac, links = _ac(n), n.links
    chargers = set(n.stores["charger"].dropna()) if "charger" in n.stores else set()
    ports = [c[3:] for c in links.columns if c.startswith("bus") and c[3:].isdigit()]
    share = {k: -n.get_switchable_as_dense("Link", "efficiency" if k == "1" else f"efficiency{k}").astype(float).fillna(0.0)
             for k in ports if k != "0"}
    out = {}
    for name in links.index[links["active"].astype(bool)]:
        at = {k: links.at[name, f"bus{k}"] for k in ports}
        between = ac.get(at["0"], False) and ac.get(at["1"], False)
        mine = [(at[k], share[k][name] if k != "0" else pd.Series(1.0, n.snapshots)) for k in ports
                if ac.get(at[k], False) and not (between and k in ("0", "1"))]
        if mine and name not in chargers:
            out[name] = mine
    return out


def drawing_links(n) -> dict[str, list[tuple[str, pd.Series]]]:
    """``link_draws`` of the ports where the Link's limits let it draw: not a fuel cell's."""
    low, high = (n.get_switchable_as_dense("Link", c) for c in ("p_min_pu", "p_max_pu"))
    out = {}
    for name, ports in link_draws(n).items():
        if can := [(bus, share) for bus, share in ports if max((share * x[name]).max() for x in (low, high)) > 0]:
            out[name] = can
    return out


def link_pf(name, campus=None) -> tuple[float, str]:
    """The power factor a drawing Link counts at and its source: typed in the campus file (``campus_pf_of``), else
    ``LOAD_PF``, at which the campus study drafts it."""
    if campus is not None and name in campus.index:
        return float(campus.at[name, "pf"]), CAMPUS_FILE if campus.at[name, "typed"] else DEFAULT
    return LOAD_PF, DEFAULT


def link_mvar(n, campus=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The Mvar that the Links of ``link_draws`` take from each AC bus in the solved dispatch, one column per bus, and
    the rows of ``MVAR_TABLE`` for those that draw at all. An hour without drawn power has 0 Mvar."""
    p0, by_bus, rows = n.links_t["p0"], {}, []
    for name, ports in link_draws(n).items():
        if name not in p0:
            continue
        pf, source = link_pf(name, campus)
        drawn = [(bus, (share * p0[name].astype(float).fillna(0.0)).clip(lower=0.0)) for bus, share in ports]
        if max(mw.max() for _, mw in drawn) <= DRAWS_MW:
            continue
        rows.append({"load": name, "source": source, "pf": pf, "file_zero": False})
        for bus, mw in drawn:
            by_bus[bus] = by_bus.get(bus, 0.0) + mw * math.tan(math.acos(pf))
    return (pd.DataFrame(by_bus, index=n.snapshots, dtype=float),
            pd.DataFrame(rows, columns=list(MVAR_TABLE)))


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


def stated_demands(n, imported=(), card=True) -> pd.DataFrame:
    """
    The loads whose reactive demand the project states, as Mvar or as a typed power factor (``CARD_PF``), by name; a
    load that never draws MW is left out.

    ``p_mw``, ``q_mvar``, ``pf``: at the load's peak MW (of several equal peaks, the hour with the most Mvar). ``pf``
    is negative for a leading demand. ``pf_lowest``: the lowest lagging power factor of its hours above
    ``PART_LOAD_FROM`` of the peak, below ``pf`` where the Mvar do not follow the MW. ``q_leading_mvar``: the largest
    leading demand of any hour, 0 up to ``ROUNDING`` of the peak MW.
    """
    sources, typed_on = demand_sources(n, imported=imported, card=card), card_pf(n)
    p_all = n.get_switchable_as_dense("Load", "p_set")
    q_all = n.get_switchable_as_dense("Load", "q_set").fillna(0.0)
    rows = {}
    for name in sources.index[sources.isin([STATED, CARD])]:
        p, q = p_all[name].astype(float), q_all[name].astype(float)
        peak = float(p.max())
        if not peak > 0:
            continue
        if sources[name] == CARD:
            pf = float(typed_on[name])
            rows[str(name)] = {"p_mw": peak, "q_mvar": peak * math.tan(math.acos(pf)), "pf": pf, "pf_lowest": pf,
                               "q_leading_mvar": 0.0}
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


def pf_on_loads(n) -> dict[str, float | None]:
    """The power factor typed on each Load whose typed number counts, and None for a Load of which the project says
    nothing. A Load with its own Mvar is left out."""
    sources, card = demand_sources(n), card_pf(n)
    return {str(name): float(card[name]) if source == CARD else None for name, source in sources.items() if source != STATED}


def with_project_pf(spec, on_loads):
    """``spec`` (a parsed campus file) with the power factors the study counts, for the ``on_loads`` of ``pf_on_loads``;
    the same object when nothing changes. A number typed on a load counts before the file's, and is tagged as the
    project's. One the draft took from the project, which gives none any more, becomes the default of the load's kind;
    a number a person put into the file stays. What is no campus is returned as it is, for its reader to refuse."""
    campus = spec.get("campus") if isinstance(spec, dict) else None
    given, units = campus.get("units") if isinstance(campus, dict) else None, {}
    for uid, u in given.items() if isinstance(given, dict) else ():
        if not isinstance(u, dict):
            continue
        name = str(u.get("pypsa_name"))
        if u.get("kind") != "load" or name not in on_loads:
            continue
        if on_loads[name] is not None:
            units[uid] = {**u, "pf": {"value": on_loads[name], "source": PROJECT}}
        elif isinstance(u.get("pf"), dict) and u["pf"].get("source") == PROJECT:
            kind = u.get("load_kind")
            kind = kind.get("value") if isinstance(kind, dict) else kind
            units[uid] = {**u, "pf": {"value": default_load_pf(kind), "source": ASSUMED}}
    return {**spec, "campus": {**campus, "units": {**given, **units}}} if units else spec
