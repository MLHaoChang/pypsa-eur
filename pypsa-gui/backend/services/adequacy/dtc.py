"""
DtC stress mode — fixed-plan islanding re-dispatch (Phase 4a).

Spec decision 8; plan Phase 4a. By default critical unmet is reported at
**bus** aggregate (a critical Load promotes its whole bus). P16 (spec §10
amendment, decision Q5): ``attribution="per_load"`` reports it by **Load**,
made non-degenerate by a critical VOLL premium (``CRITICAL_VOLL_PREMIUM_EPS``)
scoped to the stress re-dispatch alone.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import logging
import queue
import threading
from pathlib import Path
from typing import Any, Callable

import numpy as np

from models.energy_hub import DtcConfig

logger = logging.getLogger("pypsa_gui.dtc")

#: The network does not say that a supply on a bus of its own, off the import links' grid side, is a grid too.
UNSEEN_SUPPLY = "second_supply_on_its_own_bus_stays_in_service"

HONESTY_NOTES: tuple[str, ...] = (
    "no_per_load_attribution",
    "stress_on_fixed_plan",
    "islanding_is_planning_contingency",
    UNSEEN_SUPPLY,
)

PLANNING_HONESTY_NOTES: tuple[str, ...] = (
    "no_per_load_attribution",
    "retained_critical_demand",
    "islanding_is_planning_contingency",
    "system_ens_not_per_load",
)

# P16 — opt-in per-Load attribution. Critical Loads' VOLL slacks bid
# VOLL × (1 + ε) in the stress re-dispatch, so the LP sheds non-critical
# Loads first instead of splitting a shared bus arbitrarily.
CRITICAL_VOLL_PREMIUM_EPS = 0.05

PER_LOAD_HONESTY_NOTES: tuple[str, ...] = (
    "per_load_by_voll_priority",
    "stress_on_fixed_plan",
    "islanding_is_planning_contingency",
    UNSEEN_SUPPLY,
)

PER_LOAD_PLANNING_HONESTY_NOTES: tuple[str, ...] = (
    "retained_critical_by_load",
    "retained_critical_demand",
    "islanding_is_planning_contingency",
    "system_ens_not_per_load",
)

#: The name of the contingency that takes out more than one link.
GRID_LOSS = "the whole grid connection"


class DtcPlanningError(ValueError):
    pass


class DtcConfigError(ValueError):
    pass


class DtcStressError(ValueError):
    pass


def load_dtc_config(path: str | Path) -> DtcConfig:
    raw = json.loads(Path(path).read_text())
    try:
        return DtcConfig.model_validate(raw)
    except Exception as exc:
        raise DtcConfigError(str(exc)) from exc


@dataclasses.dataclass(frozen=True)
class IslandingCase:
    """Links that go out together. ``kind`` is ``"grid_loss"`` when no grid import is left, else ``"connection"``."""

    kind: str
    name: str
    links: tuple[str, ...]


def _connection_text(links, link_id) -> str:
    """The Link's ``physical_connection``, "" when it states none: the campus file's reading of it
    (``gridspine.producers.campus._connection_of``), kept here because the desktop app has no gridspine."""
    text = links.at[link_id, "physical_connection"] if "physical_connection" in links.columns else None
    return text.strip() if isinstance(text, str) else ""


def _connections(n, link_ids) -> dict[str, tuple[str, ...]]:
    """The Links of each physical connection that ``link_ids`` name, partners included."""
    connections: dict[str, tuple[str, ...]] = {}
    for link_id in dict.fromkeys(map(str, link_ids)):
        if n.links is None or link_id not in n.links.index:
            raise DtcStressError(f"islanding contingency Link {link_id} not found")
        text = _connection_text(n.links, link_id)
        connections.setdefault(
            text or f"link {link_id}",
            tuple(str(x) for x in n.links.index if text and _connection_text(n.links, x) == text) or (link_id,))
    return connections


def _lost_together(n, connections: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    """The Links a loss of all ``connections`` takes: theirs, every other Link between the same two buses, and every
    Link tagged ``grid_export``."""
    every = tuple(x for links in connections.values() for x in links)
    ends = {frozenset((str(n.links.at[x, "bus0"]), str(n.links.at[x, "bus1"]))) for x in every}
    role = n.links["eh_role"].astype(str) if "eh_role" in n.links.columns else {}
    return every + tuple(str(x) for x in n.links.index if x not in every and (
        role.get(x) == "grid_export"
        or frozenset((str(n.links.at[x, "bus0"]), str(n.links.at[x, "bus1"]))) in ends))


def _hours_in_service(n, comp: str, name, window: tuple[int, int] | None) -> list:
    """The snapshots of ``window`` (start, count; None: all) in which the branch is in service: ``active``, and built
    and not yet retired in the snapshot's investment period."""
    from services.adequacy.site_peak import in_service

    df = getattr(n, comp)
    snaps = n.snapshots if window is None else n.snapshots[window[0]:window[0] + window[1]]
    if "active" in df.columns and not bool(df.at[name, "active"]):
        return []
    if snaps.nlevels == 1:
        return list(snaps)
    on = {year: in_service(df, name, int(year)) for year in snaps.get_level_values(0).unique()}
    return [s for s in snaps if on[s[0]]]


def _can_carry(n, comp: str, name, nom: str, sizing: bool) -> bool:
    """Whether the branch has any MW: on a solved plan its solved size, else, and when ``sizing`` may still build it,
    the most it may be built to."""
    from services.solver.adequacy import _branch_rated

    df = getattr(n, comp)
    if not sizing and n.is_solved and f"{nom}_opt" in df.columns:
        return float(df.at[name, f"{nom}_opt"]) > 0
    return _branch_rated(n, comp, name, nom)


def grid_still_feeds(n, link_ids, critical=(), window: tuple[int, int] | None = None, *,
                     sizing: bool = False) -> str | None:
    """The way the grid still feeds the site once the connections of the Links ``link_ids`` are lost together
    ("Link feeder_2, Line l1"), or None.

    The grid side is ``bus0`` of an import Link, or its end on an ``eh_poc`` bus when no role names it. From there
    every Line, Transformer and Link left in service is followed in the direction it can deliver, to the site's end
    of an import Link, a bus tagged ``eh_critical`` or one of the buses ``critical``. A branch without any MW, or not
    in service or not available in any hour of ``window``, is no way. A second supply on a bus of its own, with no
    path from the grid side, is not seen: the network does not say that it is a grid."""
    from services.adequacy.archetypes import _poc_buses
    from services.adequacy.site_peak import import_links
    from services.solver.adequacy import _link_value

    out = set(_lost_together(n, _connections(n, link_ids)))
    poc = _poc_buses(n)
    grid, site = set(), {str(b) for b in critical}
    for x in (x for x in import_links(n) if x in out):
        ends = {str(n.links.at[x, "bus0"]), str(n.links.at[x, "bus1"])}
        role = str(n.links.at[x, "eh_role"]) if "eh_role" in n.links.columns else ""
        source = ends & poc if role != "grid_import" and len(ends & poc) == 1 else {str(n.links.at[x, "bus0"])}
        grid |= source
        site |= ends - source
    if "eh_critical" in n.buses.columns:
        site |= {str(b) for b in n.buses.index if str(n.buses.at[b, "eh_critical"]).lower() in ("true", "1", "yes")}
    grid -= site

    ways: dict[str, list[tuple[str, str]]] = {}
    for comp, nom in (("lines", "s_nom"), ("transformers", "s_nom"), ("links", "p_nom")):
        df = getattr(n, comp)
        for name in df.index:
            if (comp == "links" and str(name) in out) or not _can_carry(n, comp, name, nom, sizing):
                continue
            hours = _hours_in_service(n, comp, name, window)
            if not hours:
                continue
            label = f"{comp[:-1].capitalize()} “{name}”"
            a, b = str(df.at[name, "bus0"]), str(df.at[name, "bus1"])
            if comp != "links":
                if _link_value(n, name, "s_max_pu", hours, max, 1.0, comp)[0] <= 0:
                    continue
                ways.setdefault(a, []).append((b, label))
                ways.setdefault(b, []).append((a, label))
                continue
            if _link_value(n, name, "p_max_pu", hours, max, 1.0)[0] > 0:
                for col in (c for c in df.columns if c.startswith("bus") and c[3:].isdigit()):
                    eff = "efficiency" if col == "bus1" else f"efficiency{col[3:]}"
                    if _link_value(n, name, eff, hours, max, 1.0)[0] > 0:
                        ways.setdefault(a, []).append((str(df.at[name, col]), label))
            if _link_value(n, name, "p_min_pu", hours, min, 0.0)[0] < 0:
                ways.setdefault(b, []).append((a, label))
    path: dict[str, tuple[str, ...]] = {b: () for b in grid}
    todo = sorted(grid)
    for bus in todo:
        for there, label in ways.get(bus, ()):
            if there in site:
                return ", then ".join((*path[bus], label))
            if there not in path:
                path[there] = (*path[bus], label)
                todo.append(there)
    return None


def islanding_cases(n, link_ids, critical=(), window: tuple[int, int] | None = None, *,
                    sizing: bool = False) -> list[IslandingCase]:
    """The contingencies for the import Links ``link_ids``: the whole grid lost, then each connection alone, and named
    so, when there is more than one. Links that state the same ``physical_connection`` are one connection, and a
    listed Link takes its partners with it (its export half). A grid loss also takes every other Link between the
    same two buses and every Link tagged ``grid_export``. Fewer than all import Links of ``n`` are no grid loss,
    nor are all of them while the grid still feeds the site another way (``grid_still_feeds``, with ``critical``,
    ``window`` and ``sizing``). A network without an import Link has no grid to lose."""
    from services.adequacy.site_peak import import_links

    connections = _connections(n, link_ids)
    single = [IslandingCase("connection", next(x for x in links if x in set(map(str, link_ids))) + " alone", links)
              for links in connections.values()]
    imports = set(import_links(n))
    if not imports or not imports <= {x for links in connections.values() for x in links}:
        return single
    if grid_still_feeds(n, link_ids, critical, window, sizing=sizing):
        return single
    every = _lost_together(n, connections)
    whole = IslandingCase("grid_loss", GRID_LOSS if len(every) > 1 else every[0], every)
    return [whole, *(single if len(single) > 1 else [])]


def planning_cases(cases: list[IslandingCase]) -> list[IslandingCase]:
    """The cases off-grid sizing solves: the grid loss alone, since a plan that serves it serves the loss of one
    connection too; every case where none is a grid loss."""
    return [c for c in cases if c.kind == "grid_loss"] or cases


def apply_islanding_contingency(
    n, link_id: str | list[str] | tuple[str, ...], window: tuple[int, int] | None = None,
) -> tuple[Callable[[], None], dict[str, Any]]:
    """``_island_link`` for one Link, or for every Link of a list at once."""
    if isinstance(link_id, str):
        return _island_link(n, link_id, window)
    undos, applied = [], []

    def undo_all() -> None:
        for undo in reversed(undos):
            undo()

    for x in link_id:
        try:
            undo, mutation = _island_link(n, x, window)
        except DtcStressError:
            undo_all()
            raise
        undos.append(undo)
        applied.append(mutation)

    return undo_all, applied[0] if len(applied) == 1 else {
        **{k: v for k, v in applied[0].items() if k not in ("link", "restored_time_series")},
        "links": list(link_id),
        "restored_time_series": {a["link"]: a["restored_time_series"] for a in applied},
    }


def _island_link(
    n, link_id: str, window: tuple[int, int] | None = None,
) -> tuple[Callable[[], None], dict[str, Any]]:
    """Zero import Link availability (Class-B p_*_pu); return undo + mutation.

    Undo restores both static and time-series ``p_max_pu`` / ``p_min_pu``
    (assessor P4a-B1). Prefer calling on a copy when the caller will discard
    the network anyway. ``window`` ``(start, hours)`` (DC 03) zeroes only
    those snapshot positions, as a time series over the static value.
    """
    if n.links is None or link_id not in n.links.index:
        raise DtcStressError(f"islanding contingency Link {link_id} not found")
    if window is not None:
        return _island_window(n, link_id, *window)
    snap_static = n.links.copy(deep=True)
    snap_t: dict[str, Any] = {}
    if "p_max_pu" not in n.links.columns:
        n.links["p_max_pu"] = 1.0
    if "p_min_pu" not in n.links.columns:
        n.links["p_min_pu"] = 0.0
    n.links.at[link_id, "p_max_pu"] = 0.0
    n.links.at[link_id, "p_min_pu"] = 0.0
    for attr in ("p_max_pu", "p_min_pu"):
        ts = getattr(getattr(n, "links_t", None), attr, None)
        if ts is not None and link_id in getattr(ts, "columns", []):
            snap_t[attr] = ts[link_id].copy()
            ts[link_id] = 0.0

    def undo() -> None:
        n.links = snap_static
        for attr, series in snap_t.items():
            ts = getattr(getattr(n, "links_t", None), attr, None)
            if ts is not None and link_id in getattr(ts, "columns", []):
                ts[link_id] = series

    return undo, {
        "action": "island_import",
        "link": str(link_id),
        "method": "p_max_pu_p_min_pu_zero",
        "restored_time_series": sorted(snap_t.keys()),
    }


def _island_window(n, link_id: str, start: int, hours: int
                   ) -> tuple[Callable[[], None], dict[str, Any]]:
    """Zero ``link_id``'s p_max_pu / p_min_pu on snapshot positions
    ``start .. start + hours - 1`` only (DC 03 outage window)."""
    if start + hours > len(n.snapshots):
        raise DtcStressError(
            f"outage window {start}+{hours} h runs past the {len(n.snapshots)} snapshots")
    snap_t: dict[str, Any] = {}
    for attr, default in (("p_max_pu", 1.0), ("p_min_pu", 0.0)):
        ts = n.links_t[attr]
        had = link_id in ts.columns
        snap_t[attr] = ts[link_id].copy() if had else None
        static = n.links.at[link_id, attr] if attr in n.links.columns else default
        col = (ts[link_id].to_numpy(dtype=float).copy() if had
               else np.full(len(n.snapshots), float(static)))
        col[start:start + hours] = 0.0
        ts[link_id] = col

    def undo() -> None:
        for attr, series in snap_t.items():
            ts = n.links_t[attr]
            if series is None:
                ts.drop(columns=[link_id], inplace=True)
            else:
                ts[link_id] = series

    return undo, {
        "action": "island_import",
        "link": str(link_id),
        "method": "p_max_pu_p_min_pu_zero_window",
        "window": {"start": int(start), "hours": int(hours),
                   "first": str(n.snapshots[start]), "last": str(n.snapshots[start + hours - 1])},
        "restored_time_series": sorted(k for k, v in snap_t.items() if v is not None),
    }


def _window_unserved(n, sink: dict, window: tuple[int, int], crit_loads: set[str]
                     ) -> dict[str, Any]:
    """DC 03: the critical Loads' unserved MWh inside the outage window and
    outside it, in physical hours (``stores`` weighting, not the objective's
    annualising weight), from the Load-keyed ``lost_load_t`` capture. None
    when the capture has none."""
    lost = ((sink or {}).get("last_lost_load") or {}).get("lost_load_t")
    if lost is None:
        return {"critical_unserved_window_mwh": None,
                "critical_unserved_outside_window_mwh": None}
    cols = [c for c in lost.columns if str(c) in crit_loads]
    hours = n.snapshot_weightings["stores"].reindex(lost.index).fillna(0.0)
    mwh = (lost[cols].clip(lower=0).sum(axis=1) * hours).reindex(n.snapshots).fillna(0.0)
    start, k = window
    inside = float(mwh.iloc[start:start + k].sum())
    return {"critical_unserved_window_mwh": inside,
            "critical_unserved_outside_window_mwh": float(mwh.sum()) - inside}


def _critical_buses(n, dtc: DtcConfig) -> set[str]:
    buses = {str(b) for b in dtc.critical_bus_ids}
    if dtc.critical_load_ids and n.loads is not None and not n.loads.empty:
        for lid in dtc.critical_load_ids:
            if lid in n.loads.index and "bus" in n.loads.columns:
                buses.add(str(n.loads.at[lid, "bus"]))
    if n.buses is not None and not n.buses.empty and "eh_critical" in n.buses.columns:
        for b in n.buses.index:
            val = n.buses.at[b, "eh_critical"]
            if val is True or str(val).lower() in ("true", "1", "yes"):
                buses.add(str(b))
    return buses


def _loads_at(n, buses: set[str]) -> list[str]:
    return [str(i) for i, b in n.loads["bus"].items() if str(b) in buses]


def _refuse_all_off(n, loads, error: type[Exception]) -> None:
    """Every critical load switched off: nothing has to ride the outage."""
    from services.adequacy.demand import NoLoadInService, refuse_no_load

    try:
        refuse_no_load(n, sorted(loads), "critical load")
    except NoLoadInService as exc:
        raise error(str(exc)) from exc


def _name_loads_off(out: dict[str, Any], n) -> None:
    """The table says which loads are switched off: they are not in its demand."""
    from services.adequacy.demand import loads_off

    if off := loads_off(n):
        out["loads_off"] = off
        out["honesty_notes"].append("switched_off_loads_not_counted")


def _critical_loads(n, dtc: DtcConfig) -> set[str]:
    """``per_load`` critical set: named Loads plus every Load on a critical
    bus (``critical_bus_ids`` / ``eh_critical``). A named Load does NOT
    promote its bus here — that is the whole point of per-Load attribution."""
    if n.loads is None or n.loads.empty:
        return set()
    loads = {str(i) for i in n.loads.index}
    out = {str(lid) for lid in dtc.critical_load_ids if str(lid) in loads}
    buses = {str(b) for b in dtc.critical_bus_ids}
    if n.buses is not None and "eh_critical" in n.buses.columns:
        for b in n.buses.index:
            val = n.buses.at[b, "eh_critical"]
            if val is True or str(val).lower() in ("true", "1", "yes"):
                buses.add(str(b))
    if "bus" in n.loads.columns:
        out |= {str(i) for i, b in n.loads["bus"].items() if str(b) in buses}
    return out


def _load_unserved_by_load(n, load_ids: set[str], *,
                           sink: dict | None) -> dict[str, float]:
    """Unserved MWh per Load from the Load-keyed P6(b) capture.

    Refuses (``DtcStressError``) when the capture carries no Load-keyed data:
    a bus roll-up cannot be split into Loads, and ``per_load`` never guesses.
    """
    lost = (sink or {}).get("last_lost_load")
    lost = lost if isinstance(lost, dict) else {}
    known = ({str(i) for i in n.loads.index}
             if n.loads is not None and not n.loads.empty else set())
    by_load = lost.get("lost_load_load_period_mwh")
    if by_load is not None and any(str(c) in known for c in by_load.columns):
        return {lid: (float(by_load[lid].to_numpy().sum())
                      if lid in by_load.columns else 0.0)
                for lid in sorted(load_ids)}
    lost_t = lost.get("lost_load_t")
    if lost_t is not None and any(str(c) in known for c in lost_t.columns):
        weights = _energy_weights(n).reindex(lost_t.index).fillna(0.0)
        return {lid: (float(lost_t[lid].clip(lower=0).mul(weights).sum())
                      if lid in lost_t.columns else 0.0)
                for lid in sorted(load_ids)}
    raise DtcStressError(
        "per_load attribution needs Load-keyed shed data "
        "(lost_load_load_period_mwh / Load-keyed lost_load_t); the capture "
        "has none — use attribution='bus_aggregate_not_per_load'")


def _load_unserved_mwh(n, load_ids: set[str], *, sink: dict | None) -> float:
    return float(sum(_load_unserved_by_load(n, load_ids, sink=sink).values()))


def _priority_caveats(n, cfg, *, exclude: set[str],
                      eps: float = CRITICAL_VOLL_PREMIUM_EPS,
                      ) -> tuple[bool, list[str], bool]:
    """(exact, lossy_links, line_losses) for the per-Load VOLL priority.

    Serving a critical Load through a path of efficiency η costs V/η of
    non-critical shed against (1+ε)·V of critical shed, so the priority is
    exact only where every electrical path is at least 1/(1+ε) efficient.
    Conservative: every electrical↔electrical Link below that threshold is
    named (the islanded contingencies excepted), and LP line losses make
    the claim inexact outright.
    """
    from services.carrier_kind import demand_buses

    threshold = 1.0 / (1.0 + eps) - 1e-9
    lossy: list[str] = []
    links = getattr(n, "links", None)
    if links is not None and not links.empty:
        elec = demand_buses(n)
        eff_t = getattr(getattr(n, "links_t", None), "efficiency", None)
        for lid in links.index:
            if str(lid) in exclude:
                continue
            ends = [str(links.at[lid, "bus0"]), str(links.at[lid, "bus1"])]
            if not elec.issuperset(ends):
                continue
            eff = float(links.at[lid, "efficiency"]) \
                if "efficiency" in links.columns else 1.0
            if eff_t is not None and lid in getattr(eff_t, "columns", []):
                eff = min(eff, float(eff_t[lid].min()))
            if 0.0 < eff < threshold:
                lossy.append(str(lid))
    line_losses = bool(getattr(cfg, "transmission_losses", False))
    return (not lossy and not line_losses), sorted(lossy), line_losses


def _load_to_bus(n) -> dict[str, str]:
    if n.loads is None or n.loads.empty or "bus" not in n.loads.columns:
        return {}
    return {str(i): str(b) for i, b in n.loads["bus"].items()}


def _energy_weights(n):
    """Snapshot weights the P6(b) capture uses for MWh (``generators``)."""
    sw = n.snapshot_weightings
    for col in ("generators", "objective"):
        if col in sw.columns:
            return sw[col]
    return sw.iloc[:, 0]


def _bus_unserved_mwh(
    n, bus_ids: set[str], *, sink: dict | None = None,
) -> float:
    """Sum unserved energy on buses (MWh).

    Sources, most authoritative first (P6(b) keys the capture by **Load**):

    1. ``lost_load_bus_period_mwh`` — the capture's own bus roll-up. When it
       is present it is final, including 0 for a bus that shed nothing.
    2. ``lost_load_load_period_mwh`` rolled up by ``loads.bus``.
    3. ``lost_load_t`` (MW, Load-keyed; legacy bus-keyed columns accepted)
       weighted and rolled up the same way.
    4. Residual involuntary slack dispatch on the network, if any survived.
    """
    if not bus_ids:
        return 0.0
    load_bus = _load_to_bus(n)

    def _bus_of(col) -> str:
        return load_bus.get(str(col), str(col))

    if sink:
        lost = sink.get("last_lost_load")
        if isinstance(lost, dict):
            by_bus = lost.get("lost_load_bus_period_mwh")
            if by_bus is not None:
                try:
                    cols = [c for c in by_bus.columns if str(c) in bus_ids]
                    return float(by_bus[cols].to_numpy().sum()) if cols else 0.0
                except Exception:
                    logger.exception("DtC: unreadable lost_load_bus_period_mwh")
            by_load = lost.get("lost_load_load_period_mwh")
            if by_load is not None:
                try:
                    cols = [c for c in by_load.columns if _bus_of(c) in bus_ids]
                    return float(by_load[cols].to_numpy().sum()) if cols else 0.0
                except Exception:
                    logger.exception("DtC: unreadable lost_load_load_period_mwh")
            lost_t = lost.get("lost_load_t")
            if lost_t is not None:
                try:
                    weights = _energy_weights(n).reindex(lost_t.index).fillna(0.0)
                    cols = [c for c in lost_t.columns if _bus_of(c) in bus_ids]
                    if not cols:
                        return 0.0
                    return float(
                        lost_t[cols].clip(lower=0).mul(weights, axis=0)
                        .to_numpy().sum())
                except Exception:
                    logger.exception("DtC: unreadable lost_load_t")
    if n.generators is None or n.generators.empty:
        return 0.0
    if getattr(n, "generators_t", None) is None or n.generators_t.p is None:
        return 0.0
    weights = _energy_weights(n)
    from services.adequacy.slack import involuntary_slack_mask

    invol = involuntary_slack_mask(n.generators)
    total = 0.0
    for g in n.generators.index:
        if not bool(invol.at[g]) or str(n.generators.at[g, "bus"]) not in bus_ids:
            continue
        if g not in n.generators_t.p.columns:
            continue
        series = n.generators_t.p[g].fillna(0.0)
        total += float((series * weights).sum())
    return total


def _plan_is_nameplate(n) -> None:
    """On an unsolved (private) copy, make ``*_nom_opt`` the nameplate."""
    from services.adequacy.sweep import _CAPACITY_ATTRS

    for attr, nom in _CAPACITY_ATTRS:
        df = getattr(n, attr, None)
        opt = f"{nom}_opt"
        if df is None or df.empty or nom not in df.columns:
            continue
        df[opt] = df[nom].astype(float)


def _all_load_buses(n) -> set[str]:
    if n.loads is None or n.loads.empty or "bus" not in n.loads.columns:
        return set()
    return {str(b) for b in n.loads["bus"].tolist()}


def _detach_solver_model(network) -> None:
    model = getattr(network, "model", None)
    if model is not None and getattr(model, "solver_model", None) is not None:
        model.solver_model = None


def run_dtc_stress(
    network,
    cfg,
    *,
    lock,
    stop_event: threading.Event,
    log_queue: queue.Queue | None = None,
    dtc: DtcConfig,
    store: dict | None = None,
    pack_hash: str | None = None,
    assumptions_hash: str | None = None,
    max_solves: int | None = None,
    cases: list[IslandingCase] | None = None,
) -> dict[str, Any]:
    """Island each contingency and re-dispatch; report critical vs other unserved.

    ``cases`` are the contingencies to run; the default is every one of
    ``islanding_cases``.

    **Fixed plan** (spec decision 8): extendable capacity is frozen at its
    solved size (``*_nom_opt``) with the same ``sweep.freeze_capacities`` the
    Class-B sweep uses. On a network that has never been solved PyPSA holds
    ``*_nom_opt = 0``, which would stress a brownfield extendable as if it
    did not exist — there the plan IS the nameplate, so ``*_nom_opt`` is set
    to ``*_nom`` on the private copy before freezing. Islanding must not
    buy new capacity, or the stress reports the shortfall a re-plan would
    fix instead of the one the plan has. The ENS cap, zone multiple and
    reserve margin are stripped for the frozen re-dispatch, as in the sweep:
    a surviving margin on pinned capacity is infeasible, and a binding ENS
    cap would read as the target rather than as the islanding damage.

    ``max_solves`` caps the LPs attempted (EH study budget).
    """
    import dataclasses

    from services.adequacy.sweep import freeze_capacities
    from services.solver_service import SolverConfig, run_simulation

    from services.solver.assumptions import voll_load_premium

    if not isinstance(dtc, DtcConfig):
        dtc = DtcConfig.model_validate(dtc)
    log_queue = log_queue or queue.SimpleQueue()
    per_load = dtc.attribution == "per_load"
    if per_load:
        crit_loads = _critical_loads(network, dtc)
        if not crit_loads:
            raise DtcStressError("no critical Loads resolved from DtC config")
        _refuse_all_off(network, crit_loads, DtcStressError)
        noncrit_loads = {str(i) for i in network.loads.index} - crit_loads
        load_bus = _load_to_bus(network)
        critical = {load_bus.get(lid, "") for lid in crit_loads} - {""}
        noncritical = {load_bus.get(lid, "") for lid in noncrit_loads} - {""}
        premium = {lid: 1.0 + CRITICAL_VOLL_PREMIUM_EPS for lid in crit_loads}
    else:
        critical = _critical_buses(network, dtc)
        if not critical:
            raise DtcStressError("no critical buses resolved from DtC config")
        _refuse_all_off(network, _loads_at(network, critical), DtcStressError)
        noncritical = _all_load_buses(network) - critical
        premium = {}

    contingencies: list[dict[str, Any]] = []
    solves = 0
    aborted = False
    budget_exhausted = False
    refused: str | None = None
    out_of = None if dtc.outage_start is None else (dtc.outage_start, dtc.outage_snapshots)
    known = islanding_cases(network, dtc.islanding_contingencies, critical, out_of)
    for case in known if cases is None else cases:
        if stop_event.is_set():
            aborted = True
            break
        if max_solves is not None and solves >= max_solves:
            budget_exhausted = True
            break
        _detach_solver_model(network)
        nn = network.copy()
        window = out_of
        undo, mutation = apply_islanding_contingency(nn, case.links, window)
        if not network.is_solved:
            _plan_is_nameplate(nn)
        unfreeze = freeze_capacities(nn)
        sink: dict = {}
        try:
            cfg_i = dataclasses.replace(
                cfg if cfg is not None else SolverConfig(),
                ens_cap_permyriad=None, ens_zone_cap_multiple=None,
                reserve_margin=None)
            # Reserve obligations lapse with the grid (DC 06).
            from services.solver.reserve_products import without_reserves
            cfg_i = without_reserves(cfg_i)
            if float(getattr(cfg_i, "voll", 0.0) or 0.0) <= 0:
                cfg_i.voll = 500.0
            solves += 1
            # The premium lives only for THIS re-dispatch (R5).
            with voll_load_premium(premium):
                status, condition = run_simulation(
                    cfg_i, nn, lock, stop_event, log_queue,
                    state_update=lambda **kw: sink.update(kw),
                    uc_check=False,
                )
            row: dict[str, Any] = {
                "contingency": case.name,
                "kind": case.kind,
                "links": list(case.links),
                "status": status,
                "condition": condition,
                "critical_buses": sorted(critical),
                "noncritical_buses": sorted(noncritical),
                "applied": mutation,
                "effective_voll": float(cfg_i.voll),
            }
            if per_load:
                solved_ok = status in ("ok", "optimal")
                try:
                    by_load = (_load_unserved_by_load(nn, crit_loads, sink=sink)
                               if solved_ok else None)
                except DtcStressError as exc:
                    # Keep the solve already spent and stop: the capture's
                    # shape does not change between contingencies.
                    refused = str(exc)
                    row.update({"status": "refused", "condition": refused,
                                "critical_unserved_mwh": None,
                                "noncritical_unserved_mwh": None})
                    contingencies.append(row)
                    break
                row.update({
                    "critical_unserved_mwh": (float(sum(by_load.values()))
                                              if by_load is not None else None),
                    "noncritical_unserved_mwh": (
                        _load_unserved_mwh(nn, noncrit_loads, sink=sink)
                        if solved_ok else None),
                    "critical_unserved_by_load": by_load,
                    "critical_loads": sorted(crit_loads),
                    "noncritical_loads": sorted(noncrit_loads),
                })
            else:
                row.update({
                    "critical_unserved_mwh": _bus_unserved_mwh(
                        nn, critical, sink=sink),
                    "noncritical_unserved_mwh": _bus_unserved_mwh(
                        nn, noncritical, sink=sink),
                })
            if window is not None and status in ("ok", "optimal"):
                row.update(_window_unserved(nn, sink, window, crit_loads if per_load else {
                    lid for lid, b in _load_to_bus(nn).items() if b in critical}))
            if status in ("ok", "optimal"):
                # Grid-to-process ticket 08b: the stress re-solve's own lost
                # production per product (the LP curtails the process units
                # there), never a feed-forward on top of it. Only when the
                # network has a product shortfall.
                from services.adequacy.process_loss import lost_production_summary

                lost = lost_production_summary(nn, sink.get("last_lost_load"))
                if lost:
                    row["lost_production"] = lost
            contingencies.append(row)
        finally:
            try:
                unfreeze()
                undo()
            except Exception:
                logger.exception("DtC islanding undo failed for %s", case.name)
            _detach_solver_model(nn)

    solved = [c for c in contingencies if c.get("status") in ("ok", "optimal")]
    out = {
        "mode": "stress_fixed_plan",
        "attribution": dtc.attribution,
        "honesty_notes": list(PER_LOAD_HONESTY_NOTES if per_load
                              else HONESTY_NOTES),
        "voll_premium_eps": CRITICAL_VOLL_PREMIUM_EPS if per_load else None,
        "refused": refused,
        "pack_hash": pack_hash,
        "assumptions_hash": assumptions_hash,
        "contingencies": contingencies,
        "solves_attempted": solves,
        "aborted": aborted,
        "budget_exhausted": budget_exhausted,
        "comparable_solved": len(solved),
        "critical_buses": sorted(critical),
    }
    way = grid_still_feeds(network, dtc.islanding_contingencies, critical, out_of)
    if way:
        out["grid_still_feeds"] = way
    if dtc.outage_start is not None:
        # DC 03: the import is out for the window only; the storage's state
        # of charge entering it is the re-dispatch's own choice.
        out["outage_window"] = {"start": dtc.outage_start, "snapshots": dtc.outage_snapshots}
        out["honesty_notes"].append("outage_window_soc_is_perfect_foresight")
    if per_load:
        exact, lossy, line_losses = _priority_caveats(
            network, cfg, exclude={x for case in known for x in case.links})
        out["priority_exact"] = exact
        out["priority_caveat_links"] = lossy
        out["priority_caveat_line_losses"] = line_losses
        if not exact:
            out["honesty_notes"].append("priority_may_invert_on_lossy_paths")
    _name_loads_off(out, network)
    if store is not None:
        store["eh_dtc_stress"] = out
    return out




def apply_retained_critical_demand(
    n, dtc: DtcConfig,
) -> tuple[Callable[[], None], dict[str, Any]]:
    """Zero non-critical demand for the planning solve; undo restores.

    Spec §10: retained critical demand for P4b planning. Bus aggregate
    (default): every Load on a non-critical bus is zeroed. ``per_load``
    (P16): every non-critical LOAD is zeroed, including one that shares a
    bus with a critical Load.
    """
    if n.loads is None or n.loads.empty:
        raise DtcPlanningError("no loads to apply retained-critical overlay")
    per_load = dtc.attribution == "per_load"
    if per_load:
        keep = _critical_loads(n, dtc)
        if not keep:
            raise DtcPlanningError("no critical Loads resolved for retained demand")
        load_bus = _load_to_bus(n)
        crit = {load_bus.get(lid, "") for lid in keep} - {""}
    else:
        crit = _critical_buses(n, dtc)
        if not crit:
            raise DtcPlanningError("no critical buses resolved for retained demand")
        keep = {str(lid) for lid in n.loads.index
                if "bus" in n.loads.columns and str(n.loads.at[lid, "bus"]) in crit}
    _refuse_all_off(n, keep, DtcPlanningError)
    snap = n.loads.copy(deep=True)
    zeroed: list[str] = []
    for lid in list(n.loads.index):
        if str(lid) not in keep:
            n.loads.at[lid, "p_set"] = 0.0
            zeroed.append(str(lid))
    # Also clear dynamic p_set for zeroed loads when present.
    ts_snap = None
    if getattr(n, "loads_t", None) is not None and getattr(n.loads_t, "p_set", None) is not None:
        ts = n.loads_t.p_set
        cols = [c for c in zeroed if c in ts.columns]
        if cols:
            ts_snap = ts[cols].copy()
            ts[cols] = 0.0

    def undo() -> None:
        n.loads = snap
        if ts_snap is not None:
            for c in ts_snap.columns:
                n.loads_t.p_set[c] = ts_snap[c]

    return undo, {
        "action": "retain_critical_demand",
        "attribution": dtc.attribution,
        "critical_buses": sorted(crit),
        "critical_loads": sorted(keep),
        "zeroed_load_ids": zeroed,
    }


def run_dtc_planning(
    network,
    cfg,
    *,
    lock,
    stop_event: threading.Event,
    log_queue: queue.Queue | None = None,
    dtc: DtcConfig,
    store: dict | None = None,
    pack_hash: str | None = None,
    assumptions_hash: str | None = None,
    max_solves: int | None = None,
) -> dict[str, Any]:
    """ENS-capped expansion under islanded + retained-critical overlay (P4b).

    ``max_solves`` caps the LPs attempted (EH study budget).
    """
    from services.solver_service import SolverConfig, run_simulation

    ens_cap = getattr(cfg, "ens_cap_permyriad", None) if cfg is not None else None
    try:
        ens_cap_f = float(ens_cap) if ens_cap is not None else None
    except (TypeError, ValueError):
        ens_cap_f = None
    if ens_cap_f is None or ens_cap_f <= 0:
        raise DtcPlanningError(
            "dtc planning requires ens_cap_permyriad > 0 "
            "(ENS-capped expansion; refuse uncapped VoLL-only sizing)"
        )
    log_queue = log_queue or queue.SimpleQueue()
    contingencies: list[dict[str, Any]] = []
    solves_attempted = 0
    aborted = False
    budget_exhausted = False

    for case in planning_cases(islanding_cases(
            network, dtc.islanding_contingencies, _critical_buses(network, dtc), sizing=True)):
        if stop_event.is_set():
            aborted = True
            break
        if max_solves is not None and solves_attempted >= max_solves:
            budget_exhausted = True
            break
        _detach_solver_model(network)
        nn = network.copy()
        _detach_solver_model(nn)
        try:
            undo_island, island_mut = apply_islanding_contingency(nn, case.links)
            undo_ret, ret_mut = apply_retained_critical_demand(nn, dtc)
        except Exception as exc:
            contingencies.append({
                "contingency": case.name,
                "kind": case.kind,
                "links": list(case.links),
                "status": "error",
                "condition": str(exc),
                "cost_at_target_eur": None,
                "built_p_nom_mw": None,
            })
            continue
        sink: dict = {}
        try:
            cfg_i = copy.copy(cfg) if cfg is not None else cfg
            status, condition = run_simulation(
                cfg_i, nn, lock, stop_event, log_queue,
                state_update=lambda **kw: sink.update(kw),
                uc_check=False,
            )
            solves_attempted += 1
            cost = None
            built = None
            ens_mwh = None
            ar = sink.get("adequacy_report")
            if isinstance(ar, dict):
                cost = (ar.get("cost") or {}).get("total_system_cost_eur")
                system = (ar.get("target") or {}).get("system") or {}
                ens_mwh = system.get("achieved_ens_mwh")
            # Built capacity: extendable gens that gained p_nom_opt > p_nom.
            try:
                if nn.generators is not None and not nn.generators.empty:
                    built = 0.0
                    for g in nn.generators.index:
                        row = nn.generators.loc[g]
                        if "p_nom_extendable" in nn.generators.columns and not bool(row.get("p_nom_extendable", False)):
                            continue
                        p0 = float(row["p_nom"]) if "p_nom" in nn.generators.columns else 0.0
                        p1 = float(row["p_nom_opt"]) if "p_nom_opt" in nn.generators.columns else p0
                        if p1 > p0 + 1e-6:
                            built += p1 - p0
            except Exception:
                built = None
            contingencies.append({
                "contingency": case.name,
                "kind": case.kind,
                "links": list(case.links),
                "status": status,
                "condition": condition,
                "cost_at_target_eur": cost,
                "achieved_ens_mwh": ens_mwh,
                "built_p_nom_mw": built,
                "applied_island": island_mut,
                "retained_critical": ret_mut,
                "retained_critical_buses": ret_mut["critical_buses"],
            })
        finally:
            try:
                undo_ret()
            except Exception:
                logger.exception("retained-critical undo failed")
            try:
                undo_island()
            except Exception:
                logger.exception("island undo failed")
            _detach_solver_model(nn)

    out = {
        "mode": "planning",
        "attribution": dtc.attribution,
        # No premium in planning: only critical demand remains in the solve.
        "honesty_notes": list(PER_LOAD_PLANNING_HONESTY_NOTES
                              if dtc.attribution == "per_load"
                              else PLANNING_HONESTY_NOTES),
        "pack_hash": pack_hash,
        "assumptions_hash": assumptions_hash,
        "contingencies": contingencies,
        "solves_attempted": solves_attempted,
        "aborted": aborted,
        "budget_exhausted": budget_exhausted,
    }
    _name_loads_off(out, network)
    if store is not None:
        store["eh_dtc_planning"] = out
    return out


def _unsolved_detail(table: dict[str, Any], *, planning: bool) -> str:
    """Why no contingency solved: each one's condition, plus the likely fix
    for an infeasible re-solve (P20 — the bare "none solved" gave no reason)."""
    parts = [f"{c.get('contingency')}: {c.get('condition') or c.get('status')}"
             for c in (table.get("contingencies") or [])]
    detail = f" ({'; '.join(parts)})" if parts else ""
    if any("infeasible" in str(c.get("condition") or "")
           for c in (table.get("contingencies") or [])):
        detail += (
            " — islanded, the candidate set cannot meet the ENS target: raise "
            "candidate p_nom_max, add firm/storage candidates, or relax the "
            "ENS target" if planning else
            " — islanded on the fixed plan the re-dispatch is infeasible; "
            "check VOLL > 0 and the islanded buses' supply")
    return detail


def dtc_planning_section_status(table: dict[str, Any]) -> tuple[str, str | None]:
    if table.get("aborted"):
        return "not_established", "DtC planning aborted mid-loop"
    if table.get("budget_exhausted"):
        return ("not_established",
                "budget_solves exhausted before every contingency was solved")
    solved = [
        c for c in (table.get("contingencies") or [])
        if c.get("status") in ("ok", "optimal")
    ]
    if len(solved) < 1:
        return ("not_established", "no DtC planning contingency solved"
                + _unsolved_detail(table, planning=True))
    return "ok", None


def dtc_section_status(table: dict[str, Any]) -> tuple[str, str | None]:
    if table.get("refused"):
        return "not_established", str(table["refused"])
    if table.get("aborted"):
        return "not_established", "DtC stress aborted mid-loop"
    if table.get("budget_exhausted"):
        return ("not_established",
                "budget_solves exhausted before every contingency was solved")
    solved = [
        c for c in (table.get("contingencies") or [])
        if c.get("status") in ("ok", "optimal")
    ]
    if len(solved) < 1:
        return ("not_established", "no DtC contingency solved"
                + _unsolved_detail(table, planning=False))
    return "ok", None
