# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Room on the grid import for the loss of one source behind it.

When a source behind the import trips, the grid takes its output over at once, so in every hour and for every source:
import + output of that source <= what the import carries. What it carries is the smallest of the transformers and
cables in series from the grid connection, parallel ones summed, as the site's campus description rates them; in MW at
the reactive power the site draws then: sqrt(S² - Q²). Q is the loads' at their power factors in the campus
description, plus what the series elements draw at their rating; the units' own reactive power is left out, as the lost
unit takes it with it. It is an estimate fixed before the solve: the load flow of the grid checks has the last word.

The design engine asks for these rows: it puts ``Part``s on the network under ``ATTR`` (``held``); a solve without them
is as before. ``build_lp_chain`` wraps its rows.
"""

from __future__ import annotations

import contextlib
import dataclasses
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

NO_STUDY = "the grid study is not part of this build"
#: Why no room is kept on a part, as the result says it after "because".
NO_RATING = "the transformer or cable “{name}” between the grid and the site has no rating. Enter it on the page “Grid connection”"
NO_ELEMENT = "the project has no link, line or transformer for the grid connection"
ATTR = "_import_room"
#: MW by which a row counts as reached.
TOUCH_MW = 1e-3
_LISTS = {"Generator": "generators", "StorageUnit": "storage_units", "Link": "links", "Line": "lines", "Transformer": "transformers", "Load": "loads"}  # fmt: skip


@dataclass(frozen=True)
class Flow:
    """One component of the network, and how much of it counts. For an import, ``side`` is the port on the site's side."""

    component: str
    name: str
    share: float = 1.0
    side: int = 1


@dataclass(frozen=True)
class Part:
    """A part of the site behind the grid connection, not joined to another part. ``rating``: MVA of what feeds it.
    ``q``: the Mvar it draws by hour. ``limit``: the MW it can import by hour, NaN while the connection is open."""

    imports: tuple[Flow, ...]
    sources: tuple[Flow, ...]
    rating: float
    q: pd.Series
    limit: pd.Series
    #: The series elements between the grid connection and the site: name, and the MVA of the step it is part of.
    through: tuple[tuple[str, float], ...] = ()


def limit_mw(rating: float, q: pd.Series) -> pd.Series:
    return np.sqrt((rating**2 - q**2).clip(lower=0.0))


def parts_of(n, campus: dict) -> tuple[tuple[Part, ...], tuple[str, ...]]:
    """The parts of the site ``campus`` (the campus description drafted from ``n``), and why any has no row."""
    try:
        from gridspine.ingest.load_pf import load_mvar
    except ImportError:
        return (), (NO_STUDY,)
    c = campus["campus"]
    pcc = str(c["pcc"]["bus"])
    edges = []  # (bus, bus, MVA or None, Mvar drawn at the rating, the element)
    for section, a, b in (("transformers", "hv_bus", "lv_bus"), ("cables", "from_bus", "to_bus")):  # fmt: skip
        for key, element in (c.get(section) or {}).items():
            ends = str(element[a]), str(element[b])
            rating, draw, admittance = _rating(section, element, c, ends[0])
            name = str(element.get("pypsa_name") or key)
            edges.append((*ends, rating, draw, element, name, admittance))
    units = list((c.get("units") or {}).values())
    busy = {str(u["bus"]) for u in units}
    name_of = {str(k): (v or {}).get("pypsa_name") for k, v in (c.get("buses") or {}).items()}  # fmt: skip
    parts, untold = [], []
    for buses in _islands(edges, pcc):
        feeding = [e for e in edges if pcc in e[:2] and (e[0] if e[1] == pcc else e[1]) in buses]  # fmt: skip
        if not feeding:
            continue
        rating, draw, through = _series(edges, pcc, feeding, busy)
        found = [_import(n, e, {name_of.get(x) for x in buses}) for e in feeding]
        imports = tuple(f for x in found for f in x)
        if rating is None:
            untold.append(NO_RATING.format(name=through[0][0]))
        elif not all(found):
            untold.append(NO_ELEMENT)
        else:
            mine = [u for u in units if str(u["bus"]) in buses and u.get("pypsa_name")]
            q = _demand_mvar(n, mine, load_mvar) + draw
            sources = tuple(x for u in mine if (x := _source(n, u)) is not None)
            limit = limit_mw(rating, q).where(~_open(n, imports))
            parts.append(Part(imports, sources, rating, q, limit, through))
    return tuple(parts), tuple(untold)


def _value(tagged):
    return tagged["value"] if isinstance(tagged, dict) else tagged


#: Under this an element has no impedance to speak of.
_NO_OHM = 1e-6


def _rating(section, element, c, bus) -> tuple[float | None, float, float]:
    """MVA of one series element, the Mvar it draws when it carries that, and how readily it takes a share of the power
    beside others in parallel (its admittance in MVA)."""
    try:
        if section == "transformers":
            sn = float(_value(element["sn_mva"]))
            vk, vkr = float(_value(element["vk_percent"])), float(_value(element["vkr_percent"]))  # fmt: skip
            draw = sn * math.sqrt(max(vk**2 - vkr**2, 0.0)) / 100.0
            return sn, draw, sn * 100.0 / max(vk, _NO_OHM)
        kv = float(c["pcc"]["vn_kv"] if bus == str(c["pcc"]["bus"]) else c["buses"][bus]["vn_kv"])  # fmt: skip
        runs = float(_value(element.get("parallel") or 1))
        ka = float(_value(element["max_i_ka"]))
        x = float(_value(element["x_ohm_per_km"])) * float(_value(element["length_km"]))
        admittance = kv**2 * runs / max(x, _NO_OHM)
        return math.sqrt(3) * kv * ka * runs, 3.0 * ka**2 * x * runs, admittance
    except (KeyError, TypeError, ValueError):
        return None, 0.0, 0.0


def _parallel(each) -> tuple[float, float]:
    """The MVA that elements in parallel, each (MVA, admittance), carry together, and their admittance: they share by
    admittance, so together they are full when the first of them is."""
    together = sum(y for _, y in each)
    return min(mva * together / y for mva, y in each), together


def _islands(edges, pcc) -> list[set]:
    """The sets of buses that stay joined with the grid connection taken out."""
    found, out = set(), []
    for start in [x for e in edges for x in e[:2]]:
        if start == pcc or start in found:
            continue
        island, front = set(), {start}
        while front:
            island |= front
            front = {b for e in edges for a, b in (e[:2], e[1::-1]) if a in front} - island - {pcc}  # fmt: skip
        found |= island
        out.append(island)
    return out


def _series(
    edges, pcc, feeding, busy
) -> tuple[float | None, float, tuple[tuple[str, float], ...]]:
    """The MVA that the ``feeding`` elements and those in series with them carry together, the Mvar they draw, and
    for each of them by name the MVA of the whole at which it is full."""
    draw, paths = 0.0, []
    first = sorted({e[0] if e[1] == pcc else e[1] for e in feeding})
    for bus in first:
        step = [e for e in feeding if bus in e[:2]]
        seen, least, impedance, within = {pcc, bus}, math.inf, 0.0, []
        while True:
            if unrated := sorted(e[5] for e in step if e[2] is None):
                return None, 0.0, ((unrated[0], 0.0),)
            mva, admittance = _parallel([(e[2], e[6]) for e in step])
            least = min(least, mva)
            impedance += 1.0 / admittance
            draw += sum(e[3] for e in step)
            within += [(e[5], e[2] * admittance / e[6]) for e in step]
            onward = {b for e in edges for a, b in (e[:2], e[1::-1]) if a == bus} - seen
            if bus in busy or len(onward) != 1:
                break
            (there,) = onward
            step = [e for e in edges if {bus, there} == set(e[:2])]
            bus = there
            seen.add(bus)
        paths.append((least, 1.0 / impedance, within))
    total, admittance = _parallel([(mva, y) for mva, y, _ in paths])
    through = [(name, full * admittance / y) for _, y, within in paths for name, full in within]  # fmt: skip
    return total, draw, tuple(through)


def _import(n, edge, buses) -> list[Flow]:
    """The components of the project whose flows are what the element ``edge`` brings into ``buses``: every Link of a
    connection that the project draws as several."""
    element = edge[4]
    found = []
    for name in element.get("pypsa_names") or [element.get("pypsa_name")]:
        for component in ("Link", "Line", "Transformer"):
            frame = getattr(n, _LISTS[component])
            if name in frame.index:
                side = 1 if frame.at[name, "bus1"] in buses else 0
                found.append(Flow(component, str(name), 1.0, side))
                break
    return found


def _source(n, unit) -> Flow | None:
    if unit.get("kind") == "load":
        return None
    name, share = unit["pypsa_name"], float(unit.get("pypsa_share", 1.0))
    for component in ("Generator", "StorageUnit", "Link"):
        if name in getattr(n, _LISTS[component]).index:
            return Flow(component, str(name), share)
    return None


def _demand_mvar(n, units, load_mvar) -> pd.Series:
    """The Mvar the ``units``' loads draw, by the rules of the campus study."""
    loads = {u["pypsa_name"]: u for u in units if u.get("kind") == "load"}
    typed = pd.DataFrame(
        [(float(_value(u.get("pf")) or 1.0), False, "load") for u in loads.values()],
        index=list(loads),
        columns=["pf", "typed", "kind"],
    )
    mvar = load_mvar(n, campus=typed)[0]
    total = pd.Series(0.0, index=n.snapshots)
    for name, u in loads.items():
        if name in mvar.columns:
            total += mvar[name] * float(u.get("pypsa_share", 1.0))
        elif name in n.links.index:  # a drawing Link: at what it is drafted with
            pf = min(abs(float(_value(u.get("pf")) or 1.0)), 1.0)
            total += float(_value(u.get("p_mw")) or 0.0) * math.tan(math.acos(pf))
    return total


def _open(n, imports) -> pd.Series:
    """The hours in which no element of the connection can carry anything."""
    out = pd.Series(True, index=n.snapshots)
    for f in imports:
        if f.component != "Link":
            return pd.Series(not getattr(n, _LISTS[f.component]).at[f.name, "active"], index=n.snapshots)  # fmt: skip
        row = n.links.loc[f.name]
        hi = n.get_switchable_as_dense("Link", "p_max_pu")[f.name]
        lo = n.get_switchable_as_dense("Link", "p_min_pu")[f.name]
        out &= (np.maximum(hi.abs(), lo.abs()) * float(row["p_nom"]) <= TOUCH_MW) | (not row["active"])  # fmt: skip
    return out


def lowered(
    part: Part,
    hour: int,
    loading_pct: float,
    carried_mw: float,
    rating: float | None = None,
) -> Part:
    """``part`` with its limit set again from the load flow: at ``hour`` (a position), with ``carried_mw`` on the
    import after a loss, its element stood at ``loading_pct`` of its rating. So that much Mvar was on it, and the
    difference to the estimate holds in every hour."""
    after = loading_pct / 100.0 * (rating or part.rating)
    real = math.sqrt(max(after**2 - carried_mw**2, 0.0))
    more = max(real - float(part.q.iloc[hour]), 0.0)
    q = part.q + more
    limit = limit_mw(part.rating, q).where(part.limit.notna())
    if more <= 0.0:  # the MW alone were over, by the losses
        limit = limit - (after - min(after, part.rating))
    return dataclasses.replace(part, q=q, limit=limit)


def after_loss(n, parts) -> tuple[float, float] | None:
    """(MW imported, MW contracted) of the part that the loss of one source takes furthest above its contracted import
    in the solved ``n``; None where no loss takes one above it. Contracted: what the import links can carry."""
    worst = None
    for part in parts:
        into = [f for f in part.imports if f.side]
        if not part.sources or not into or any(f.component != "Link" for f in into):
            continue
        contracted = sum(
            float(n.links.at[f.name, "p_nom_opt"] or n.links.at[f.name, "p_nom"])
            * n.get_switchable_as_dense("Link", "p_max_pu")[f.name]
            * n.get_switchable_as_dense("Link", "efficiency")[f.name]
            for f in into
        )
        drawn = carried(n, part).max(axis=1)
        # With the connection open nothing comes from the grid, so there is nothing to be above.
        over = (drawn - contracted).where(part.limit.notna(), -math.inf)
        t = over.idxmax()
        if over[t] > TOUCH_MW and (worst is None or over[t] > worst[0] - worst[1]):
            worst = (float(drawn[t]), float(contracted[t]))
    return worst


@contextlib.contextmanager
def held(n, parts):
    """``n`` carries ``parts`` for one solve."""
    setattr(n, ATTR, tuple(parts))
    try:
        yield n
    finally:
        delattr(n, ATTR)


def wrap_lp(network, extra_fn):
    if not getattr(network, ATTR, None):
        return extra_fn

    def wrapped(n, snapshots):
        if extra_fn is not None:
            extra_fn(n, snapshots)
        add_rows(n, snapshots, getattr(network, ATTR))

    return wrapped


def add_rows(n, snapshots, parts) -> None:
    """Import + output of one source <= limit, for every source of every part, in every hour with a limit."""
    m = n.model
    for k, part in enumerate(parts):
        limit = part.limit.loc[snapshots].dropna()
        if limit.empty or not part.sources:
            continue
        sns = limit.index
        imported = sum((_into(n, m, f, sns) for f in part.imports), start=0)
        for i, f in enumerate(part.sources):
            out = _out(n, m, f, sns)
            if out is not None:
                lhs = imported + out
                m.add_constraints(lhs <= _along(lhs.coords["snapshot"], limit), name=f"ImportRoom-{k}-{i}")  # fmt: skip


def _along(snapshot, values):
    """``values``, in the hours of ``snapshot``, as a term of the model."""
    return snapshot.copy(data=values.to_numpy(dtype=float))


def _var(m, key, name, sns):
    return m.variables[key].sel(snapshot=sns, name=name)


def _into(n, m, f: Flow, sns):
    if f.component != "Link":
        s = _var(m, f"{f.component}-s", f.name, sns)
        return s if f.side else -1.0 * s
    p = _var(m, "Link-p", f.name, sns)
    if not f.side:
        return -1.0 * p
    return p * _efficiency(n, f.name, p, sns)


def _efficiency(n, name, p, sns):
    values = n.get_switchable_as_dense("Link", "efficiency")[name].loc[sns]
    return _along(p.labels.coords["snapshot"], values)


def _out(n, m, f: Flow, sns):
    """What one source puts into the site, as an expression; None where the solve has nothing of it."""
    key = {"Generator": "Generator-p", "StorageUnit": "StorageUnit-p_dispatch", "Link": "Link-p"}[f.component]  # fmt: skip
    if key not in m.variables or f.name not in m.variables[key].indexes["name"]:
        return None
    p = _var(m, key, f.name, sns)
    if f.component == "StorageUnit":
        return (p - _var(m, "StorageUnit-p_store", f.name, sns)) * f.share
    if f.component == "Link":
        return p * (_efficiency(n, f.name, p, sns) * f.share)
    return p * f.share


def carried(n, part: Part) -> pd.DataFrame:
    """In the solved ``n``: import + output of each source of ``part``, one column per source, by name."""
    imported = sum(
        (-_solved(n, f, f"p{f.side}") for f in part.imports),
        start=pd.Series(0.0, index=n.snapshots),
    )
    out = {}
    for f in part.sources:
        sign, attr = (-1.0, "p1") if f.component == "Link" else (1.0, "p")
        out[f.name] = imported + sign * _solved(n, f, attr) * f.share
    return pd.DataFrame(out, index=n.snapshots)


def _solved(n, f: Flow, attr) -> pd.Series:
    """One flow of the solved ``n``. A network read back from a file has no column for one that is 0 in every hour."""
    frame = getattr(n, f"{_LISTS[f.component]}_t")[attr]
    return frame[f.name] if f.name in frame else pd.Series(0.0, index=n.snapshots)


def reached(n, parts) -> bool:
    """Whether some row of ``parts`` holds the solved ``n`` back: without one, the same solve without them is the same."""
    for part in parts:
        over = carried(n, part).sub(part.limit, axis=0)
        if bool((over >= -TOUCH_MW).to_numpy().any()):
            return True
    return False
