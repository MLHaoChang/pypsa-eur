"""
The optimal system type map (homer-parity 03b, owner decision HOMER-GAPS-1):
over two sensitivity variables, which supply architecture wins in each cell.

Pure part, built on the 03a comparison (`supply_architectures.compare`):

* **Variables.** A small catalogue (:data:`VARIABLES`): a plain-worded
  multiplier on one field of one group's assets (the genset fuel price, the
  solar resource, the PV capital cost, ...). A cell is a copy of the base
  network with both multipliers applied (:func:`apply_variable`); a variable
  that would change nothing in this network (no such asset, or a zero base
  value) is refused, never a silent no-op (:class:`MapRefused`).
* **Meaning of a multiplier.** It multiplies the project's own value, so a
  zero value stays zero (and a variable with only zero values is refused) and
  a negative one becomes more negative (a grid price of -20 at x1.5 is -30:
  a feed-in revenue grows). A resource multiplier (solar, wind) is clipped at
  1.0 of nameplate, never above the base's own value: the share of the
  resource energy the clip removed is recorded per cell (``clipped``). A
  capital cost counts only on assets the optimiser sizes (extendable): on a
  fixed asset it changes no optimum. Assets come from the 03a groups
  (`SA.classify`), which leave out every shortfall slack, so a fuel price
  never touches the value of lost load.
* **What it moves.** The input the solve reads (E5-22): a fuel curve's fuel
  price, an upfront cost or its parts, the priced fuel supply of a genset Link.
  A column the solve writes again would leave the result unchanged.
* **Cells.** Every pair of the two axes' values, solved by the 03a comparison
  (the other assets omitted, each architecture sized by the LP). A cell's
  winner is the cheapest solved architecture; its gap is the runner-up's cost
  minus the winner's. A cell where nothing solved has no winner and no gap,
  and every architecture keeps its status in it (never dropped, ADR-0001).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from services import fuel_curve
from services.study import supply_architectures as SA
from services.study.engine_adapter import (
    effective_discount_rate,
    scale_purchase_cost,
    upfront_zero_beside_yearly,
)

__all__ = [
    "MAX_VALUES",
    "MIN_VALUES",
    "VARIABLES",
    "MapRefused",
    "Applied",
    "apply_variable",
    "build_map",
    "cell_of",
    "check_axes",
    "solves_refusal",
]

#: Values per axis (a 3 x 3 grid is the default shape).
MIN_VALUES = 2
MAX_VALUES = 5
#: A multiplier is above 0 and at most this (a tenfold change of the base).
MAX_FACTOR = 10.0
DEFAULT_VALUES = (0.5, 1.0, 1.5)


@dataclass(frozen=True)
class Variable:
    variable_id: str
    label: str
    #: A 03a group, or None for every Load.
    group: str | None
    component_field: str
    #: Clip the scaled values at 1.0 (a share of nameplate).
    clipped: bool = False
    #: Count only assets the optimiser sizes.
    extendable_only: bool = False


VARIABLES: dict[str, Variable] = {
    v.variable_id: v
    for v in (
        Variable("genset_fuel_price", "Genset fuel price", "genset", "marginal_cost"),
        Variable("grid_energy_price", "Grid energy price", "grid", "marginal_cost"),
        Variable("solar_resource", "Solar resource", "pv", "p_max_pu", clipped=True),
        Variable("wind_resource", "Wind resource", "wind", "p_max_pu", clipped=True),
        Variable("load", "Load", None, "p_set"),
        Variable(
            "pv_capital_cost",
            "PV capital cost",
            "pv",
            "capital_cost",
            extendable_only=True,
        ),
        Variable(
            "battery_capital_cost",
            "Battery capital cost",
            "battery",
            "capital_cost",
            extendable_only=True,
        ),
        Variable(
            "genset_capital_cost",
            "Genset capital cost",
            "genset",
            "capital_cost",
            extendable_only=True,
        ),
    )
}


class MapRefused(ValueError):
    """The request names something the map cannot compute. ``error`` is the
    detail dict ``{"error_kind": ..., "message": ...}``; ``code`` is its kind
    and ``detail`` the plain-words message."""

    def __init__(self, error: dict) -> None:
        super().__init__(error["message"])
        self.code = error["error_kind"]
        self.detail = error["message"]


def check_axes(
    x: dict, y: dict
) -> tuple[tuple[Variable, list[float]], tuple[Variable, list[float]]]:
    """Validate the two axes ``{"variable": id, "values": [multiplier, ...]}``."""
    out = []
    for axis in (x, y):
        var = VARIABLES.get(str(axis.get("variable")))
        if var is None:
            raise MapRefused(
                {
                    "error_kind": "unknown_variable",
                    "message": "unknown variable; the choices are "
                    + ", ".join(v.label for v in VARIABLES.values()),
                }
            )
        values = axis.get("values")
        if values is None:
            values = list(DEFAULT_VALUES)
        ok = (
            isinstance(values, (list, tuple))
            and MIN_VALUES <= len(values) <= MAX_VALUES
            and all(
                isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isfinite(v)
                and 0 < v <= MAX_FACTOR
                for v in values
            )
            and len(set(values)) == len(values)
        )
        if not ok:
            raise MapRefused(
                {
                    "error_kind": "axis_values_invalid",
                    "message": f"{var.label}: give {MIN_VALUES} to {MAX_VALUES} "
                    f"different multipliers above 0 and at most {MAX_FACTOR:g}",
                }
            )
        out.append((var, [float(v) for v in values]))
    if out[0][0].variable_id == out[1][0].variable_id:
        raise MapRefused(
            {
                "error_kind": "axes_not_different",
                "message": "the two axes need different variables",
            }
        )
    return out[0], out[1]


def _members(n, var: Variable, groups: dict) -> list[tuple[str, str]]:
    if var.group is None:
        return [("Load", str(name)) for name in SA._static(n, "Load").index]
    return list(groups.get(var.group, ()))


@dataclass(frozen=True)
class Applied:
    #: How many non-zero values were scaled (static and time series).
    scaled: int
    #: The share of the (unclipped) resource energy a clip at 1.0 removed;
    #: None for a variable that is not clipped.
    clipped_share: float | None = None


_EXTENDABLE = {
    "Generator": "p_nom_extendable",
    "Link": "p_nom_extendable",
    "StorageUnit": "p_nom_extendable",
    "Store": "e_nom_extendable",
}


#: Any valid rate: see `_scale_purchase_costs`.
_RATE = 0.07


def _weights(n):
    return n.snapshot_weightings["objective"]


def _scale_purchase_costs(n, var: Variable, factor: float, groups: dict) -> int:
    """The sized assets whose purchase cost was multiplied, where the solve reads it (E5-22)."""
    moved = 0
    for component, name in _members(n, var, groups):
        static = n.components[component].static
        flag = _EXTENDABLE.get(component)
        if var.extendable_only and not (
            flag in static.columns and bool(static.at[name, flag])
        ):
            continue
        # The solve prices the parts again at the project's rate, so the rate here only fills the stored column.
        rate = effective_discount_rate(static.loc[name].get("discount_rate"), _RATE)
        moved += scale_purchase_cost(n, component, name, factor, discount_rate=rate)
    return moved


def _scale_curve_fuel(n, var: Variable, factor: float, groups: dict) -> set[str]:
    """The gensets whose marginal cost the solve writes from a fuel curve: their fuel price moves (E5-22)."""
    if var.variable_id != "genset_fuel_price":
        return set()
    gens = n.generators
    names = {
        name
        for component, name in _members(n, var, groups)
        if component == "Generator"
        and "marginal_cost" in fuel_curve.owned(gens.loc[name])
        and gens.at[name, fuel_curve.PRICE]
    }
    for name in names:
        gens.at[name, fuel_curve.PRICE] *= factor
    fuel_curve.apply(n, sorted(names), stamp=False)
    return names


class FactorRefused(ValueError):
    """The factor cannot move the cost it names in this project, with the plain reason."""


def _link_ends(n, bus: str) -> tuple[list[tuple[str, str]], list[str]]:
    """What the Links do at ``bus``: ``(link, the bus it draws from)`` of every one that can deliver there, and the
    names of those that draw there. An output end with a negative efficiency is an input."""
    links = n.links
    ends = [
        c for c in links.columns if c[:3] == "bus" and c[3:].isdigit() and c != "bus0"
    ]
    into, draws = [], []
    for name in links.index:
        first = str(links.at[name, "bus0"])
        if first == bus:
            draws.append(str(name))
            if links.at[name, "p_min_pu"] < 0:
                into.append((str(name), str(links.at[name, "bus1"])))
        for end in ends:
            if links.at[name, end] != bus:
                continue
            attr = "efficiency" if end == "bus1" else f"efficiency{end[3:]}"
            series = n.links_t[attr].get(name) if attr in n.links_t else None
            values = [links.at[name, attr]] if series is None else list(series)
            if any(v > 0 for v in values):
                into.append((str(name), first))
            if any(v < 0 for v in values):
                draws.append(str(name))
    return into, draws


@dataclass
class _Fuel:
    """Where the fuel on one bus comes from: the priced supplies, the buses it passes, and whether some is made
    from electricity."""

    priced: list[str]
    buses: set[str]
    made_on_site: bool = False


def _fuel_behind(n, genset: str) -> _Fuel:
    """The supplies behind a genset Link's fuel bus, back over the Links that feed it and up to an electric bus."""
    from services.adequacy.site_peak import bus_carrier, electric_bus

    start = str(n.links.at[genset, "bus0"])
    power = bus_carrier(n, n.links.at[genset, "bus1"])
    gens, slacks, timed = n.generators, SA.slack_names(n), n.generators_t.marginal_cost
    fuel = _Fuel([], set())
    todo = [start]
    while todo:
        bus = todo.pop()
        if bus in fuel.buses:
            continue
        carrier = bus_carrier(n, bus)
        if (
            bus != start
            and electric_bus(n, bus)
            and (carrier == power or carrier != bus_carrier(n, start))
        ):
            fuel.made_on_site = True
            continue
        fuel.buses.add(bus)
        for g in gens.index[gens["bus"] == bus]:
            if str(g) in slacks:
                continue
            if gens.at[g, "marginal_cost"] or (g in timed and timed[g].any()):
                fuel.priced.append(str(g))
        todo += [source for _link, source in _link_ends(n, bus)[0]]
    return fuel


def _priced_members(n, var: Variable, groups: dict) -> list[tuple[str, str]]:
    """The members whose field holds what the variable names. A genset Link's fuel is priced at the generators
    that supply its fuel bus, directly or over other Links; the Link's own cost is then its upkeep, and each
    supply counts once. Refused (`FactorRefused`) where no supply has a price: nothing in the model says that
    the Link's own cost holds the fuel."""
    members = _members(n, var, groups)
    if var.variable_id != "genset_fuel_price":
        return members
    out: dict[tuple[str, str], None] = {}
    for component, name in members:
        found = [(component, name)]
        if component == "Link":
            fuel = _fuel_behind(n, name)
            if fuel.priced:
                found = [("Generator", g) for g in fuel.priced]
            elif fuel.made_on_site:
                raise FactorRefused(
                    f"the fuel of \u201c{name}\u201d is made on site from electricity, so it has no fuel price to change"
                )
            else:
                raise FactorRefused(
                    f"the fuel of \u201c{name}\u201d has no price at its supply, and the genset's own cost may be its "
                    "upkeep only. Enter the fuel price at the supply"
                )
        out.update(dict.fromkeys(found))
    return list(out)


def notes(n, variables, groups: dict, commercial=None) -> list[str]:
    """What else the factors move, or leave as it is, in sentences for the map."""
    out = []
    ids = {v.variable_id: v for v in variables}
    if fuel_var := ids.get("genset_fuel_price"):
        members = _members(n, fuel_var, groups)
        gensets = {name for component, name in members if component == "Link"}
        found = [_fuel_behind(n, g) for g in sorted(gensets)]
        buses = set().union(*(f.buses for f in found if f.priced))
        ends = [_link_ends(n, bus) for bus in sorted(buses)]
        carriers = {link for into, _draws in ends for link, _source in into}
        loads = n.loads
        others = [str(x) for x in loads.index[loads["bus"].isin(buses)]]
        drawing = dict.fromkeys(x for _into, draws in ends for x in draws)
        others += [x for x in drawing if x not in gensets | carriers]
        if others:
            names = ", ".join(f"\u201c{x}\u201d" for x in others[:5])
            names += f" and {len(others) - 5} more" if len(others) > 5 else ""
            verb = "uses" if len(others) == 1 else "use"
            out.append(
                f"The genset fuel price also changes the fuel cost of {names}, which {verb} the same fuel."
            )
    if "grid_energy_price" in ids and has_energy_tariff(commercial):
        out.append(
            "The grid energy price changes only the market price. The energy charge of the import tariff stays as it is."
        )
        if _sells_at_the_grid(n, _members(n, ids["grid_energy_price"], groups)):
            out.append(
                "What the site earns for power it sells moves with the market price."
            )
    return out


def _sells_at_the_grid(n, members: list[tuple[str, str]]) -> bool:
    """Whether a priced grid asset can take power from the site, so that the factor moves the sales too."""
    for component, name in members:
        row = n.components[component].static.loc[name]
        series = n.components[component].dynamic["p_min_pu"].get(name)
        takes = row["p_min_pu"] < 0 or (series is not None and bool((series < 0).any()))
        if row["marginal_cost"] and (
            takes or row.get("eh_role") == "grid_export" or row.get("sign", 1) < 0
        ):
            return True
    return False


def has_energy_tariff(commercial) -> bool:
    """Whether the project's import tariff has an item priced by the energy drawn."""
    tariff = getattr(commercial, "import_tariff", None)
    return any(
        i.unit == "per_kwh" and i.direction == "cost"
        for i in (tariff.items if tariff else ())
    )


def axis_label(var: Variable, commercial=None) -> str:
    if var.variable_id == "grid_energy_price" and has_energy_tariff(commercial):
        return "Market price, without the tariff's energy charge"
    return var.label


def no_effect(n, var: Variable, value: float, groups: dict) -> str | None:
    """Why ``var`` changes nothing in the project, as a sentence; None when it moves its cost."""
    try:
        if apply_variable(n.copy(), var, value, groups).scaled:
            return None
    except FactorRefused as exc:
        return f"{var.label} cannot be varied in this project: {exc}"
    if var.component_field == "capital_cost":
        for component, name in _members(n, var, groups):
            if upfront_zero_beside_yearly(n.components[component].static.loc[name]):
                return (
                    f"{var.label} changes nothing in this project: the upfront cost of \u201c{name}\u201d is 0, "
                    "and the solve then ignores its yearly cost. Enter the upfront cost, or clear it to use the "
                    "yearly cost"
                )
    return (
        f"{var.label} changes nothing in this project: it has no such "
        "asset (or none the optimiser sizes) or its value is zero"
    )


def apply_variable(
    n, var: Variable, factor: float, groups: dict | None = None
) -> Applied:
    """Multiply the variable's field on its assets of ``n`` in place (static
    values and time series; a resource clipped at 1.0, see the module
    docstring). ``n`` must be a private copy."""
    groups = SA.classify(n) if groups is None else groups
    if var.component_field == "capital_cost":
        return Applied(_scale_purchase_costs(n, var, factor, groups))
    curves = _scale_curve_fuel(n, var, factor, groups)
    scaled = len(curves)
    kept = lost = 0.0
    for component, name in _priced_members(n, var, groups):
        if name in curves:
            continue
        comp = n.components[component]
        static = comp.static
        series = comp.dynamic.get(var.component_field)
        dynamic = series is not None and name in series.columns
        if var.component_field in static.columns and name in static.index:
            old = static.at[name, var.component_field]
            if old == old and old != 0:
                new = old * factor
                if var.clipped:
                    new = min(new, max(old, 1.0))
                    if not dynamic:
                        w = float(_weights(n).sum())
                        kept += w * new
                        lost += w * (old * factor - new)
                static.at[name, var.component_field] = new
                scaled += 1
        if dynamic and bool((series[name].fillna(0) != 0).any()):
            old = series[name]
            new = old * factor
            if var.clipped:
                new = new.clip(upper=old.clip(lower=1.0))
                w = _weights(n).reindex(old.index).fillna(0.0)
                kept += float((w * new).sum())
                lost += float((w * (old * factor - new)).sum())
            series[name] = new
            scaled += 1
    share = None
    if var.clipped:
        total = kept + lost
        share = lost / total if total > 0 else 0.0
    return Applied(scaled, share)


def solves_refusal(cells: int, architectures: int, limit: int) -> str | None:
    """The refusal text when ``cells`` x ``architectures`` solves exceed the
    campaign ``limit``, naming the count; None when it fits (the limit itself
    is allowed)."""
    solves = cells * architectures
    if solves <= limit:
        return None
    return (
        f"{cells} cells x {architectures} architectures is {solves} solves; "
        f"the most one campaign allows is {limit}: use fewer values or name "
        "fewer architectures"
    )


def cell_of(i: int, j: int, table: dict, clipped: list[dict] | None = None) -> dict:
    """One cell of the map from its 03a comparison ``table``."""
    rows = [
        {
            "architecture_id": r["architecture_id"],
            "label": r["label"],
            "status": r["status"],
            "total_cost_eur_per_year": r["total_cost_eur_per_year"],
        }
        for r in table["rows"]
    ]
    winner_id = table["best_architecture_id"]
    solved = [
        r
        for r in rows
        if r["status"] == "ok" and r["total_cost_eur_per_year"] is not None
    ]
    winner = next((r for r in rows if r["architecture_id"] == winner_id), None)
    gap = None
    if winner is not None and len(solved) >= 2:
        # `rows` are ranked: the first two solved rows are winner and runner-up.
        gap = (
            solved[1]["total_cost_eur_per_year"] - solved[0]["total_cost_eur_per_year"]
        )
    return {
        "i": i,
        "j": j,
        "winner_architecture_id": winner_id,
        "winner_label": winner["label"] if winner else None,
        "runner_up_gap_eur_per_year": gap,
        # Every architecture solved (a winner is then the best of all of them).
        "all_solved": bool(rows) and all(r["status"] == "ok" for r in rows),
        "clipped": clipped or [],
        # The architectures whose cost is within the plans' precision of the winner's.
        **({"undecided_with": close} if (close := table.get("undecided_with")) else {}),
        "rows": rows,
    }


def build_map(
    n,
    x: tuple[Variable, list[float]],
    y: tuple[Variable, list[float]],
    solve: SA.SolveFn,
    *,
    archs: list[SA.SupplyArchitecture],
    progress: Callable[..., None] | None = None,
) -> dict[str, Any]:
    """The cells of the map: ``x`` runs along ``i``, ``y`` along ``j``.
    Raises :class:`MapRefused` when a variable changes nothing in ``n``."""
    groups = SA.classify(n)
    for var, values in (x, y):
        if not apply_variable(n.copy(), var, values[0], groups).scaled:
            raise MapRefused(
                {
                    "error_kind": "variable_not_in_network",
                    "message": f"{var.label} changes nothing in this project: it "
                    "has no such asset (or none the optimiser sizes) or its value is zero",
                }
            )
    cells = []
    total = len(x[1]) * len(y[1])
    for i, fx in enumerate(x[1]):
        for j, fy in enumerate(y[1]):
            if progress is not None:
                progress(current=f"cell {i * len(y[1]) + j + 1} of {total}")
            m = n.copy()
            clipped = []
            for var, factor in ((x[0], fx), (y[0], fy)):
                share = apply_variable(m, var, factor, groups).clipped_share
                if share:
                    clipped.append(
                        {
                            "variable": var.variable_id,
                            "label": var.label,
                            "share": share,
                        }
                    )
            cells.append(cell_of(i, j, SA.compare(m, solve, archs=archs), clipped))
    return {
        "axes": [
            {"variable": v.variable_id, "label": v.label, "values": vals}
            for v, vals in (x, y)
        ],
        "cells": cells,
    }
