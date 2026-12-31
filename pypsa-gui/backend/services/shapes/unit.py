"""Shape "unit": every piece of equipment that makes, stores or converts energy.

A row of generators or storage units is one unit; so is a Store with its charger and discharger Links, and a Link
that turns one kind of energy into another (a Link between buses of one kind is a connection). A row built in steps
is one unit with a size per year; separate rows are separate units. Every figure is read through the function the
engines use, with its source; what is not stored says "not set".
"""

from __future__ import annotations

import math

from services.adequacy.activity import ActivityContext, vintage_breakdown
from services.adequacy.occurrence import (
    RANGE_SOURCE,
    basis_refusal,
    rate_is_usable,
    resolve_outage_params,
)
from services.adequacy.unit_sizes import ONE_UNIT, ROUNDING, UnitSizeError, named_sizes
from services.asset_schema import provenance
from services.asset_schema.derive import has_parts
from services.asset_schema.schema import composite_parts
from services.library.reference_apply import _hand_typed
from services.network_geometry import _bus_coord
from services.results.case_money import _stamp_money, _upkeep_money
from services.shapes.common import (
    CANNOT_BE_READ,
    LIST_ITEMS,
    NOT_SET,
    name,
    number,
    positive,
    sourced,
    text,
)
from services.solver.storage_inventory import SPLIT, list_storages

KIND = "unit"
_FRAMES = {
    "Generator": "generators",
    "StorageUnit": "storage_units",
    "Link": "links",
    "Store": "stores",
}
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
        out.append(
            (
                "Store",
                str(i),
                None
                if e is None
                else {"charger": e.charger, "discharger": e.discharger},
            )
        )
    out += [
        ("Link", str(i), None)
        for i, row in n.links.iterrows()
        if str(i) not in taken and link_converts(n, row)
    ]
    return out


def read(source, *, offset: int = 0, only: str | None = None) -> dict:
    """A page of the units, from ``offset``; ``only`` keeps the units of that name."""
    n = source.network
    rows = [m for m in members(n) if only is None or m[1] == only]
    page = rows[max(offset, 0) : max(offset, 0) + LIST_ITEMS]
    components = {component for component, _row, _parts in page}
    if any(parts for _component, _row, parts in page):
        components.add("Link")
    shared = _Shared(source, components)
    units = []
    for component, row_name, parts in page:
        try:
            units.append(_unit(shared, component, row_name, parts))
        except Exception:  # noqa: BLE001  one damaged row must not hide the others
            units.append(
                {
                    "component": component,
                    "name": name(row_name),
                    "error": CANNOT_BE_READ,
                }
            )
    return {
        "units": units,
        "total": len(rows),
        "offset": max(offset, 0),
        "left_out": max(len(rows) - max(offset, 0) - len(units), 0),
    }


class _Shared:
    """What is worked out once per component class for a page."""

    def __init__(self, source, components):
        self.source = source
        n = source.network
        self.periods = [int(p) for p in list(n.investment_periods)[:LIST_ITEMS]] or [
            "ALL"
        ]
        self.failures, self.activity = {}, {}
        for component in components:
            frame = _FRAMES[component]
            try:
                self.failures[component] = resolve_outage_params(n, frame)
            except Exception:  # noqa: BLE001
                self.failures[component] = None
            for period in self.periods:
                try:
                    self.activity[component, period] = ActivityContext(
                        n, frame, ((period, 0, 0),), cls=component
                    )
                except Exception:  # noqa: BLE001
                    self.activity[component, period] = None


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
    # A converting Link stands at its electricity bus, not at the bus its fuel comes from.
    at = next(
        (b for b in buses if bus_energy(n, b) == "AC"), buses[0] if buses else None
    )
    coords = _bus_coord(n, at) if at is not None else None
    out = {
        "name": name(row_name),
        "component": component,
        "kind": name(row.get("carrier") or "") or NOT_SET,
        "buses": [name(b) for b in buses[:LIST_ITEMS]],
        "energy": [name(bus_energy(n, b)) or NOT_SET for b in buses[:LIST_ITEMS]],
        "buses_left_out": max(0, len(buses) - LIST_ITEMS),
        "size": _sizes(shared, component, row_name, row),
        "unit_size": _unit_size(source, component, row_name),
        "years": _years(shared, component, row_name, row),
        "replaced_by": NOT_SET,
        "failures": _failures(shared.failures.get(component), row_name),
        "cost": _cost(source, component, row_name, row),
        "source": sourced("name, kind, buses and place", "imported", "the network")[
            "source"
        ],
        "place": {
            "bus": name(at) if at is not None else NOT_SET,
            "coordinates": list(coords) if coords else NOT_SET,
        },
        "space_per_unit": NOT_SET,
    }
    if parts:
        out["parts"] = {k: name(v) for k, v in parts.items()}
        out["power"] = {}
        for part, link in parts.items():
            row_of = n.links.loc[link]
            delivered = (
                number(row_of.get("efficiency")) if part == "discharger" else None
            )
            out["power"][part] = _sizes(shared, "Link", link, row_of, delivered)
        out["power_measured"] = (
            "charger: taken from the grid; discharger: delivered to it (size times efficiency)"
        )
        out["power_unit_size"] = {
            part: _unit_size(source, "Link", link) for part, link in parts.items()
        }
        out["parts_cost"] = {
            part: _cost(source, "Link", link, n.links.loc[link])
            for part, link in parts.items()
        }
    elif component == "Link":
        out["size_measured"] = "at the input bus"
    return out


def _serves(shared, component: str, row_name: str, row, period) -> bool:
    """Whether any capacity of the row stands in ``period``: its own build, or a later building step, which the
    engines count after the first has retired (``capacity_by_period``)."""
    ctx = shared.activity[component, period]
    if ctx.is_active(row_name, period):
        return True
    if not isinstance(period, int) or not ctx.static_active(row_name):
        return False
    steps = vintage_breakdown(
        shared.source.network, _FRAMES[component], row_name, row, cls=component
    )
    return steps is not None and any(
        built <= period < built + life and size > 0
        for built, size, life in steps["vintages"]
    )


def _sizes(
    shared: _Shared, component: str, row_name: str, row, delivered: float | None = None
) -> list[dict]:
    """The size per year, by the engines' rule (``ActivityContext.capacity_by_period``). ``delivered`` is the
    efficiency a discharger's size is multiplied by."""
    attr = _CAPACITY.get(component, "p_nom")
    unit = _UNIT_OF.get(component, "MW")
    extendable = bool(row.get(f"{attr}_extendable", False))
    frame = _FRAMES[component]
    out = []
    for period in shared.periods:
        item = {"year": period if period != "ALL" else "all", "unit": unit}
        try:
            ctx = shared.activity[component, period]
            if not _serves(shared, component, row_name, row, period):
                item.update(value=0.0, how="not in service")
            elif not extendable and number(row.get(attr)) is None:
                item.update(value=CANNOT_BE_READ, how=None)
            elif extendable and not shared.source.solved:
                item.update(value=NOT_SET, how="calculated by a solve that has not run")
            else:
                size = number(ctx.capacity_by_period(row_name, row)[0])
                if size is not None and delivered is not None:
                    size = number(size * delivered)
                staged = (
                    period != "ALL"
                    and vintage_breakdown(
                        shared.source.network, frame, row_name, row, cls=component
                    )
                    is not None
                )
                item.update(
                    value=size,
                    how="calculated"
                    if extendable or staged
                    else "as stored in the network",
                )
        except Exception:  # noqa: BLE001
            item.update(value=CANNOT_BE_READ, how=None)
        if item["value"] is None:
            item["value"] = CANNOT_BE_READ
        if item["how"] == "calculated" and shared.source.out_of_date:
            item["how"] = "calculated; the solve is out of date"
        if component == "StorageUnit":
            hours = number(row.get("max_hours"))
            if hours is not None and hours < 0:
                hours = None
            item["energy_mwh"] = item["value"]
            if isinstance(item["value"], float):  # a product can overflow
                mwh = None if hours is None else number(item["value"] * hours)
                item["energy_mwh"] = CANNOT_BE_READ if mwh is None else mwh
        out.append(item)
    return out


def _unit_size(source, component: str, row_name: str) -> dict:
    """The capacity of one unit of the row, from every place that names it; the first one counts."""
    if component == "Store":
        return {"value": NOT_SET, "places": []}
    lost = [p for p in ("solver settings", "island settings") if p in source.problems]
    if lost:
        return {
            "value": CANNOT_BE_READ,
            "places": [],
            "why": f"The {' and '.join(lost)} cannot be read.",
        }
    try:
        found = named_sizes(
            source.network, component, row_name, source.config, source.island
        )
    except UnitSizeError as exc:
        return {"value": CANNOT_BE_READ, "places": [], "why": name(exc)}
    places = [
        {"place": place, "mw": mw, "assumed": assumed} for place, mw, assumed in found
    ]
    if not places:
        return {"value": NOT_SET, "places": [], "assumed": True, "why": ONE_UNIT}
    entered = [p for p in places if not p["assumed"]]
    first = (entered or places)[0]
    if any(
        not math.isclose(p["mw"], first["mw"], rel_tol=ROUNDING) for p in entered[1:]
    ):
        return {
            "value": NOT_SET,
            "places": places,
            "conflict": "Two places name different sizes. A study that needs one refuses until they agree.",
        }
    return {
        "value": first["mw"],
        "unit": "MW",
        "assumed": first["assumed"],
        "counts": first["place"],
        "places": places,
    }


def _years(shared: _Shared, component: str, row_name: str, row) -> dict:
    in_service = []
    for p in shared.periods:
        try:
            if _serves(shared, component, row_name, row, p):
                in_service.append(p if p != "ALL" else "all")
        except Exception:  # noqa: BLE001
            pass
    return {
        "built": sourced(
            positive(row.get("build_year")), "imported", "build_year in the network"
        ),
        "lifetime": sourced(
            positive(row.get("lifetime")), "imported", "lifetime in the network"
        ),
        "in_service": in_service,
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
    if not rate_is_usable(rate) or basis_refusal(p):
        return {
            "rate": rate,
            "basis": name(p.get("basis")),
            "cannot_be_used": "A study refuses this failure figure.",
        }
    out = {
        "rate": rate,
        "basis": name(p.get("basis")),
        "hours_to_repair": number(p.get("mttr_hours")) or NOT_SET,
        "source": {"kind": _RATE_SOURCE[origin], "text": name(origin)},
        "assumed": origin != "asset",
    }
    if bool(p.get("outages_in_availability")):
        out["why"] = (
            "The availability series already holds the outages, so a study counts the rate as 0."
        )
    ends = p.get("range")
    if origin == RANGE_SOURCE and ends is not None:
        out["ends"] = {
            label: NOT_SET
            if end is None
            else {
                "rate": number(end.out),
                "hours_to_repair": number(end.hours_to_repair),
            }
            for label, end in (("good", ends.good), ("bad", ends.bad))
        }
    return out


def _cost(source, component: str, row_name: str, row) -> dict:
    """What a row costs, each figure with the source and money year recorded for it (the business case's reading,
    ``case_money``). A figure with no recorded year is read by a case in its own money."""
    n = source.network
    record = provenance.get(n, component, row_name)
    finance = getattr(source.config, "finance", None)
    year = finance.get("currency_year") if isinstance(finance, dict) else None
    year = (
        year
        if isinstance(year, int) and not isinstance(year, bool) and 0 < year < 10000
        else None
    )
    out = {}
    for field in ("overnight_cost", "capital_cost", "fom_cost", "marginal_cost"):
        if field in row.index:
            out[field] = _amount(row, field, record.get(field))
            if field != "marginal_cost":
                stamp = (
                    _upkeep_money(record)
                    if field == "fom_cost"
                    else _stamp_money(record.get(field))
                )
                out[field]["money"] = _money(stamp)
    if "marginal_cost" in out:
        varying = _varying(n, component, row_name)
        if varying is not None:
            out["marginal_cost"] = {
                **varying,
                "source": out["marginal_cost"]["source"]
                or {"kind": "imported", "text": "marginal_cost series in the network"},
            }
        out["marginal_cost"]["money"] = _money(
            _stamp_money(record.get("marginal_cost"))
        )
    if has_parts(component, row):
        parts = {}
        for spec in composite_parts(component):
            priced = {}
            for part_field in spec.fields:
                column = spec.column(part_field)
                if column in row.index and number(row.get(column)) is not None:
                    priced[part_field] = _amount(
                        row, column, record.get(column), zero=False
                    )
                    if part_field == "overnight":
                        priced[part_field]["unit"] = spec.stored_unit
                        priced[part_field]["money"] = _money(
                            _stamp_money(record.get(column))
                        )
            if priced:
                parts[spec.name] = priced
        out["priced_in_parts"] = parts
        made = {"kind": "calculated", "text": "calculated from the priced parts"}
        for field in ("capital_cost", "fom_cost"):
            if field in out:
                out[field]["source"] = made
                out[field].pop("money", None)  # the parts carry it
        if "overnight_cost" in out and number(row.get("overnight_cost")) is None:
            out["overnight_cost"] = {"value": "priced in parts", "source": None}
    if "solver settings" in source.problems:
        out["case_money_year"] = {"value": CANNOT_BE_READ, "source": None}
    else:
        out["case_money_year"] = sourced(
            year, "user", "a case reads a cost with no recorded year in this money"
        )
    out["purchase_year"] = sourced(
        positive(row.get("build_year")), "imported", "build_year in the network"
    )
    return out


def _money(stamp) -> dict:
    """The money a recorded cost is in, as ``case_money`` reads the record."""
    out = {"year": stamp.year if stamp.year is not None else "not recorded"}
    if stamp.currency:
        out["currency"] = name(stamp.currency)
    return out


def _origin(entry: dict | None, column: str) -> dict:
    """Who a figure comes from: the record of it, else the network it was imported with."""
    if not entry:
        return {"kind": "imported", "text": f"{column} in the network"}
    status = entry.get("status")
    status = status if isinstance(status, str) else ""
    source = text(entry.get("source")) or "no source named"
    kind = {
        "default": "pack default",
        "customised": "typed by the user",
        "measured": "measured",
    }.get(status, "recorded")
    if status == "customised" and not _hand_typed(entry):
        kind = "applied reference, approved"
    elif status == "customised" and entry.get("source"):
        source = f"before: {source}"  # the person's value is not that source's
    out = {"kind": kind, "text": source}
    ends = entry.get("range")
    if (
        isinstance(ends, (list, tuple))
        and len(ends) == 2
        and all(number(e) is not None for e in ends)
    ):
        out["range"] = [number(e) for e in ends]
    return out


def _amount(row, column: str, entry: dict | None, zero: bool = True) -> dict:
    """A cost column: PyPSA fills 0 where nothing was entered, so an unrecorded 0 does not say which."""
    value = number(row.get(column))
    if value == 0 and zero and not entry:
        return {"value": "0 or not set", "source": None}
    if value is None:
        return {"value": NOT_SET, "source": None}
    return {"value": value, "source": _origin(entry, column)}


def _varying(n, component: str, row_name: str) -> dict | None:
    """The hourly price of a row, which the engines use in place of its fixed one."""
    frame = getattr(n, f"{_FRAMES[component]}_t", {}).get("marginal_cost")
    if frame is None or row_name not in frame.columns:
        return None
    series = [number(v) for v in frame[row_name].tolist()]
    if not series or any(v is None for v in series):
        return {"value": CANNOT_BE_READ}
    return {
        "value": "changes by the hour",
        "mean": number(sum(series) / len(series)),
        "lowest": min(series),
        "highest": max(series),
    }
