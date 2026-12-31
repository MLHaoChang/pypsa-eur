"""Shape "unit": every piece of equipment that makes, stores or converts energy.

A row of generators or storage units is one unit; so is a Store with its charger and discharger Links, and a Link
that turns one kind of energy into another (a Link between buses of one kind is a connection). A row built in steps
is one unit with a size per year; separate rows are separate units. Every figure is read through the function the
engines use, with its source; what is not stored says "not set".
"""

from __future__ import annotations

from services.adequacy.activity import active_mask, period_capacities
from services.adequacy.copt import solved_capacity
from services.adequacy.occurrence import RANGE_SOURCE, resolve_outage_params
from services.adequacy.unit_sizes import UnitSizeError, named_sizes
from services.network_geometry import _bus_coord
from services.shapes.common import CANNOT_BE_READ, LIST_ITEMS, NOT_SET, name, number, positive, sourced
from services.solver.storage_inventory import SPLIT, list_storages

KIND = "unit"
_FRAMES = {"Generator": "generators", "StorageUnit": "storage_units", "Link": "links", "Store": "stores"}
_CAPACITY = {"Store": "e_nom"}
_UNIT_OF = {"Store": "MWh"}
_RATE_SOURCE = {"asset": "user", "carrier_default": "library", RANGE_SOURCE: "assumed"}


def bus_energy(n, bus) -> str:
    buses = n.buses
    return str(buses.at[bus, "carrier"]) if bus in buses.index else ""


def link_ports(n, row) -> list[str]:
    """The buses of a Link, in port order."""
    ports = []
    for col in n.links.columns:
        if col.startswith("bus") and col[3:].isdigit():
            bus = row.get(col)
            if isinstance(bus, str) and bus:
                ports.append((int(col[3:]), bus))
    return [bus for _port, bus in sorted(ports)]


def link_converts(n, row) -> bool:
    """Whether a Link is a unit (it turns one kind of energy into another) and not a connection."""
    return len({bus_energy(n, bus) for bus in link_ports(n, row)}) > 1


def members(n) -> list[tuple[str, str, dict | None]]:
    """``(component, row name, the parts of a Store with its Links or None)``, every unit once."""
    stores = {e.name: e for e in list_storages(n) if e.layout == SPLIT}
    taken = {link for e in stores.values() for link in (e.charger, e.discharger)}
    out = [("Generator", str(i), None) for i in n.generators.index]
    out += [("StorageUnit", str(i), None) for i in n.storage_units.index]
    for i in n.stores.index:
        e = stores.get(str(i))
        out.append(("Store", str(i), None if e is None else {"charger": e.charger, "discharger": e.discharger}))
    out += [("Link", str(i), None) for i, row in n.links.iterrows() if str(i) not in taken and link_converts(n, row)]
    return out


def read(source, *, offset: int = 0, only: str | None = None) -> dict:
    """A page of the units, from ``offset``; ``only`` keeps the units of that name."""
    n = source.network
    rows = [m for m in members(n) if only is None or m[1] == only]
    page = rows[max(offset, 0): max(offset, 0) + LIST_ITEMS]
    shared = _Shared(source, {component for component, _row, _parts in page})
    units = []
    for component, row_name, parts in page:
        try:
            units.append(_unit(shared, component, row_name, parts))
        except Exception:  # noqa: BLE001  one damaged row must not hide the others
            units.append({"component": component, "name": name(row_name), "error": CANNOT_BE_READ})
    return {"units": units, "total": len(rows), "offset": max(offset, 0),
            "left_out": max(len(rows) - max(offset, 0) - len(units), 0)}


class _Shared:
    """What is worked out once per component class for a page."""

    def __init__(self, source, components):
        self.source = source
        n = source.network
        self.periods = [int(p) for p in list(n.investment_periods)[:LIST_ITEMS]] or ["ALL"]
        self.failures, self.built, self.active = {}, {}, {}
        for component in components:
            frame = _FRAMES[component]
            try:
                self.failures[component] = resolve_outage_params(n, frame)
            except Exception:  # noqa: BLE001
                self.failures[component] = None
            for period in self.periods:
                try:
                    self.active[component, period] = active_mask(n, frame, period)
                except Exception:  # noqa: BLE001
                    self.active[component, period] = None
                if period != "ALL":
                    attr = _CAPACITY.get(component, "p_nom")
                    try:
                        self.built[component, period] = period_capacities(n, frame, component, attr, period)
                    except Exception:  # noqa: BLE001
                        self.built[component, period] = {}


def _unit(shared: _Shared, component: str, row_name: str, parts: dict | None) -> dict:
    source = shared.source
    n = source.network
    frame = getattr(n, _FRAMES[component])
    row = frame.loc[row_name]
    if component == "Link":
        buses = link_ports(n, row)
    else:
        buses = [str(row.get("bus"))]
        if parts:
            buses.append(str(n.links.loc[parts["charger"]].get("bus0")))
    coords = _bus_coord(n, buses[0]) if buses else None
    out = {
        "name": name(row_name), "component": component, "kind": name(row.get("carrier") or "") or NOT_SET,
        "buses": [name(b) for b in buses], "energy": [name(bus_energy(n, b)) or NOT_SET for b in buses],
        "size": _sizes(shared, component, row_name, row),
        "unit_size": _unit_size(source, component, row_name),
        "years": _years(shared, component, row_name, row),
        "replaced_by": NOT_SET,
        "failures": _failures(shared.failures.get(component), row_name),
        "cost": _cost(source, row),
        "place": {"bus": name(buses[0]) if buses else NOT_SET,
                  "coordinates": list(coords) if coords else NOT_SET},
        "space_per_unit": NOT_SET,
    }
    if parts:
        out["parts"] = {k: name(v) for k, v in parts.items()}
        out["power"] = {k: _sizes(shared, "Link", v, n.links.loc[v]) for k, v in parts.items()}
    return out


def _sizes(shared: _Shared, component: str, row_name: str, row) -> list[dict]:
    """The size per year, as the engines take it: the built steps of a row, else its solved or entered capacity."""
    attr = _CAPACITY.get(component, "p_nom")
    unit = _UNIT_OF.get(component, "MW")
    extendable = bool(row.get(f"{attr}_extendable", False))
    out = []
    for period in shared.periods:
        year = period if period != "ALL" else "all"
        item = {"year": year, "unit": unit}
        active = shared.active.get((component, period))
        built = shared.built.get((component, period), {})
        if active is None:
            item.update(value=CANNOT_BE_READ, how=None)
        elif not bool(active.get(row_name, False)):
            item.update(value=0.0, how="not in service")
        elif extendable and not shared.source.solved:
            item.update(value=NOT_SET, how="calculated by a solve that has not run")
        elif row_name in built:
            item.update(value=number(built[row_name]), how="calculated")
        elif extendable:
            as_power = row if attr == "p_nom" else row.rename(
                {"e_nom": "p_nom", "e_nom_opt": "p_nom_opt", "e_nom_extendable": "p_nom_extendable"})
            item.update(value=number(solved_capacity(as_power)), how="calculated")
        else:
            item.update(value=number(row.get(attr)), how="as stored in the network")
        if item["value"] is None:
            item["value"] = CANNOT_BE_READ
        if item["how"] == "calculated" and shared.source.out_of_date:
            item["how"] = "calculated; the solve is out of date"
        out.append(item)
    return out


def _unit_size(source, component: str, row_name: str) -> dict:
    """The capacity of one unit of the row, from every place that names it; the first one counts."""
    if component == "Store":
        return {"value": NOT_SET, "places": []}
    lost = [p for p in ("solver settings", "island settings") if p in source.problems]
    if lost:
        return {"value": CANNOT_BE_READ, "places": [], "why": f"The {' and '.join(lost)} cannot be read."}
    try:
        found = named_sizes(source.network, component, row_name, source.config, source.island)
    except UnitSizeError as exc:
        return {"value": CANNOT_BE_READ, "places": [], "why": name(exc)}
    places = [{"place": place, "mw": mw, "assumed": assumed} for place, mw, assumed in found]
    if not places:
        return {"value": NOT_SET, "places": []}
    if len({p["mw"] for p in places}) > 1:
        return {"value": NOT_SET, "places": places,
                "conflict": "Two places name different sizes. A study that needs one refuses until they agree."}
    first = places[0]
    return {"value": first["mw"], "unit": "MW", "assumed": first["assumed"],
            "counts": first["place"], "places": places}


def _years(shared: _Shared, component: str, row_name: str, row) -> dict:
    active = {p: shared.active.get((component, p)) for p in shared.periods}
    return {
        "built": sourced(positive(row.get("build_year")), "imported", "build_year in the network"),
        "lifetime": sourced(positive(row.get("lifetime")), "imported", "lifetime in the network"),
        "in_service": [p if p != "ALL" else "all" for p, mask in active.items()
                       if mask is not None and bool(mask.get(row_name, False))],
    }


def _failures(params, row_name: str) -> dict | str:
    """The failure figures a study uses, with both ends where it has a range."""
    if params is None:
        return CANNOT_BE_READ
    if row_name not in params.index:
        return NOT_SET
    p = params.loc[row_name]
    origin = p.get("source")
    if origin not in _RATE_SOURCE:
        return NOT_SET
    rate = number(p.get("rate"))
    if rate is None:
        return CANNOT_BE_READ
    out = {"rate": rate, "basis": name(p.get("basis")), "hours_to_repair": number(p.get("mttr_hours")) or NOT_SET,
           "source": {"kind": _RATE_SOURCE[origin], "text": name(origin)}, "assumed": origin != "asset"}
    ends = p.get("range")
    if origin == RANGE_SOURCE and ends is not None:
        out["ends"] = {label: NOT_SET if end is None else
                       {"rate": number(end.out), "hours_to_repair": number(end.hours_to_repair)}
                       for label, end in (("good", ends.good), ("bad", ends.bad))}
    return out


def _cost(source, row) -> dict:
    finance = getattr(source.config, "finance", None)
    year = finance.get("currency_year") if isinstance(finance, dict) else None
    year = year if isinstance(year, int) and not isinstance(year, bool) and 0 < year < 10000 else None
    out = {field: _amount(row, field)
           for field in ("overnight_cost", "capital_cost", "marginal_cost") if field in row.index}
    out["money_year"] = sourced(year, "user", "the currency year of the finance inputs")
    if "solver settings" in source.problems:
        out["money_year"] = {"value": CANNOT_BE_READ, "source": None}
    out["purchase_year"] = sourced(positive(row.get("build_year")), "imported", "build_year in the network")
    return out


def _amount(row, column: str) -> dict:
    """A cost column: PyPSA fills 0 where nothing was entered, so 0 does not say which."""
    value = number(row.get(column))
    if value == 0:
        return {"value": "0 or not set", "source": None}
    return sourced(value, "imported", f"{column} in the network")
