"""Shape "need": what the site has to supply or produce, for every energy type, and the goal of each.

A need is the loads of one energy type, under the names the growth factors use (shape "years" holds how they grow).
A product is what the site states it delivers besides power. Targets come from the one goal reader
(``integrated_design/goal.py``) and are only grouped here. Nothing is stored: every part is read from the network,
the solver settings, the project's metadata and the island file, and what none of them holds is named.
"""

from __future__ import annotations

import logging
from dataclasses import asdict

from services import site_facts
from services.adequacy import critical_load, demand
from services.adequacy.dc_backup import critical_loads as island_critical_loads
from services.integrated_design import contracts as C
from services.integrated_design import goal as G
from services.process_products import bus_unit
from services.shapes import unit
from services.shapes.common import (
    CANNOT_BE_READ,
    LIST_ITEMS,
    NOT_SET,
    name,
    number,
    text,
)
from services.solver.assumptions import _canonical_load_carrier_key

KIND = "need"
ELECTRICAL, HEAT = "electrical", "heat"
NOT_STORED = (
    "for each load: whether it can wait and for how long",
    "for each load: whether it can be switched off, and the order of switching off",
    "a study's own list of critical loads: it is given with each run",
    "a sale of a product, and an upper limit on it",
    "the energy content of an energy type",
)
#: The need a load subject of the goal is about.
_ENERGY_OF = {C.ALL_LOAD: ELECTRICAL, C.CRITICAL_LOAD: ELECTRICAL, C.HEAT: HEAT}
_log = logging.getLogger(__name__)


def read(source, *, offset: int = 0, only: str | None = None) -> dict:
    """A page of the needs, from ``offset``; ``only`` keeps the energy type of that name. The products, the targets of
    the whole site and the state of the goal are with every page."""
    n, cannot = source.network, []
    goal = _Goal(source)
    try:
        by_energy = _by_energy(n)
        critical = _critical(n, source.island)
    except Exception as exc:  # noqa: BLE001  a damaged table raises many kinds
        _log.warning("shapes: the loads cannot be read (%s)", type(exc).__name__)
        by_energy, critical = {}, {}
        cannot.append("loads")
    products = {p.id: p for p in goal.offer.products} if goal.offer else {}
    rows = [e for e in sorted(by_energy) if only is None or name(e) == only]
    page = rows[max(offset, 0) : max(offset, 0) + LIST_ITEMS]
    needs = []
    for energy in page:
        try:
            needs.append(
                _need(source, energy, by_energy[energy], critical, goal, products)
            )
        except Exception as exc:  # noqa: BLE001  one damaged load must not hide the other energy types
            _log.warning("shapes: a need cannot be read (%s)", type(exc).__name__)
            needs.append({"energy": name(energy), "error": CANNOT_BE_READ})
    return {
        "needs": needs,
        "total": len(rows),
        "offset": max(offset, 0),
        "left_out": max(len(rows) - max(offset, 0) - len(needs), 0),
        "products": _products(n, goal, products),
        "goal": goal.state(),
        "site_targets": goal.targets((C.WHOLE_SITE, None)),
        "targets_without_a_load": goal.without(by_energy, products),
        "loads_on_links": _link_loads(source),
        "critical_load_share_of_data_centre": _dc_share(source.marker),
        "not_stored": list(NOT_STORED),
        "cannot_be_read_parts": cannot,
    }


class _Goal:
    """The goal as ``goal.read`` gives it, or what is stored when it refuses the goal (a deleted load, say)."""

    def __init__(self, source):
        self.offer = self.read = None
        self.stored, self.why = [], None
        settings = _settings(source.config)
        if "solver settings" in source.problems:
            self.why = "the solver settings cannot be read"
            return
        try:
            raw = settings.get(G.FIELD)
            self.stored = [] if raw is None else G.validate(raw).get("targets", [])
            self.offer = G.offer_of(source.marker, source.network, settings)
            self.read = G.read(settings, source.marker, self.offer)
        except G.GoalError as exc:
            self.why = text(exc)
        except Exception as exc:  # noqa: BLE001
            _log.warning("shapes: the goal cannot be read (%s)", type(exc).__name__)
            self.why = CANNOT_BE_READ

    def targets(self, *keys) -> list | str:
        """The targets about ``keys``; "not set" when there is none, which says nothing about whether it is met."""
        if self.read is None:
            return f"{CANNOT_BE_READ}: {self.why}"
        grouped = G.per_need(self.read)
        return [_target(t) for k in keys for t in grouped.get(k, ())] or NOT_SET

    def state(self) -> dict:
        if self.read is None:
            return {
                "error": f"{CANNOT_BE_READ}: {self.why}",
                "stored_targets": [_stored(x) for x in self.stored[:LIST_ITEMS]],
            }
        return {
            "minimise": self.read.goal.minimise,
            "left_out": [
                {"what": name(what), "why": text(why)}
                for what, why in (*self.read.left_out, *self.offer.left_out)[
                    :LIST_ITEMS
                ]
            ],
        }

    def without(self, by_energy: dict, products: dict) -> list:
        """Targets about a need or a product the network has no load for."""
        if self.read is None:
            return []
        out = []
        for (subject, product), targets in G.per_need(self.read).items():
            if subject == C.WHOLE_SITE:
                continue
            found = (
                product in products
                if subject == C.PRODUCT
                else _ENERGY_OF[subject] in by_energy
            )
            if not found:
                out += [_target(t) for t in targets]
        return out


def _settings(config) -> dict:
    return {} if config is None else dict(vars(config))


def _target(t: C.Target) -> dict:
    out = {k: v for k, v in asdict(t).items() if v is not None}
    out["source"] = {"kind": t.source.kind, "text": text(t.source.text)}
    if t.product is not None:
        out["product"] = name(t.product)
    return out


def _stored(x: dict) -> dict:
    return {k: text(x[k]) if isinstance(x[k], str) else x[k] for k in ("index", "subject", "product", "limit", "unit", "off") if k in x}  # fmt: skip


def _by_energy(n) -> dict[str, list]:
    out: dict[str, list] = {}
    for load in demand.loads_in_service(n):
        out.setdefault(
            _canonical_load_carrier_key(n.loads.at[load, "carrier"]), []
        ).append(load)
    return out


def _critical(n, island: dict | None) -> dict[str, set]:
    """The loads each place marks critical."""
    at = critical_load.critical_buses(n)
    return {
        "bus mark": {x for x, bus in n.loads["bus"].items() if str(bus) in at},
        "load mark": critical_load.marked_loads(n),
        "island file": set(island_critical_loads(island)),
    }


def _highest_mw(n, loads: list) -> float | None:
    """The highest sum of the loads at one time, as stored: before growth."""
    series = n.loads_t.p_set
    varying = [x for x in loads if x in series.columns]
    fixed = n.loads.loc[[x for x in loads if x not in series.columns], "p_set"]
    together = series[varying].sum(axis=1, skipna=False) + fixed.sum(skipna=False)
    return number(together.max(skipna=False))


def _need(
    source, energy: str, loads: list, critical: dict, goal: _Goal, products: dict
) -> dict:
    n, config = source.network, source.config
    unknown = "solver settings" in source.problems
    voll = number(getattr(config, "voll", 0.0))
    price = number(getattr(config, "dsr_price_eur_per_mwh", 0.0)) or 0.0
    share = number(getattr(config, "dsr_share_of_load", 0.0)) or 0.0
    reduced = (
        {str(b) for b in (getattr(config, "dsr_buses", None) or [])}
        if price > 0 and share > 0
        else set()
    )
    rows = []
    for load in loads[:LIST_ITEMS]:
        marked = [where for where, names in critical.items() if load in names]
        row = {"name": name(load), "must_stay_on": bool(marked)}
        if marked:
            row["marked_by"] = marked
        if str(n.loads.at[load, "bus"]) in reduced:
            row["may_be_reduced_for_money"] = {
                "share_of_load": share,
                "eur_per_mwh": price,
            }
        if load in products:
            row["is_product"] = True
        rows.append(row)
    named = {w: {x for x in loads if x in s} for w, s in critical.items() if s}
    subjects = {
        ELECTRICAL: ((C.ALL_LOAD, None), (C.CRITICAL_LOAD, None)),
        HEAT: ((C.HEAT, None),),
    }
    targets = goal.targets(*subjects.get(energy, ()))
    if energy not in subjects and any(x in products for x in loads):
        targets = "see the products"
    varying = sum(x in n.loads_t.p_set.columns for x in loads)
    if unknown:
        missed = CANNOT_BE_READ
    elif voll is not None and voll > 0:
        missed = {"may_go_without_supply_at_eur_per_mwh": voll}
    else:
        missed = "must be supplied: a calculation with too little supply fails"
    return {
        "energy": name(energy),
        "type": _type_of(n, loads),
        "loads": len(loads),
        "load_rows": rows,
        "loads_left_out": len(loads) - len(rows),
        "highest_mw_before_growth": _highest_mw(n, loads),
        "with_a_series": varying,
        "with_one_value": len(loads) - varying,
        "growth": "shape 'years', the same energy type",
        "if_missed": missed,
        "same_in_every_year": "if_missed, must_stay_on and may_be_reduced_for_money",
        "critical_marks_differ": len({frozenset(s) for s in named.values()}) > 1,
        "targets": targets,
    }


def _type_of(n, loads: list) -> dict:
    buses = [
        b
        for b in dict.fromkeys(str(n.loads.at[x, "bus"]) for x in loads)
        if b in n.buses.index
    ]
    carriers = list(dict.fromkeys(unit.bus_energy(n, b) for b in buses))
    co2 = {}
    if "co2_emissions" in n.carriers.columns:
        for c in carriers[:LIST_ITEMS]:
            if c in n.carriers.index:
                co2[name(c)] = number(n.carriers.at[c, "co2_emissions"])
    units = list(dict.fromkeys(filter(None, (bus_unit(n, b) for b in buses))))
    stores = set(n.stores.bus) | set(n.storage_units.bus)
    return {
        "bus_carriers": [name(c) for c in carriers[:LIST_ITEMS]],
        "counted_in": units or ["MWh"],
        "co2_t_per_mwh": co2 or NOT_SET,
        "has_a_store": bool(stores & set(buses)),
    }


def _products(n, goal: _Goal, products: dict) -> list | str:
    if goal.offer is None:
        return f"{CANNOT_BE_READ}: {goal.why}"
    at: dict[str, dict[str, list]] = {}
    for product in products:
        bus = str(n.loads.at[product, "bus"])
        at[product] = {
            "made_by": [
                str(x) for x, row in n.links.iterrows() if bus in _outputs(n, row)
            ],
            "generators_on_its_bus": [
                str(x) for x in n.generators.index[n.generators.bus == bus]
            ],
            "stored_in": [str(x) for x in n.stores.index[n.stores.bus == bus]]
            + [str(x) for x in n.storage_units.index[n.storage_units.bus == bus]],
        }
    return [
        {
            "id": name(p.id),
            "label": name(p.label),
            "counted_in": name(p.unit),
            "contract": p.contract,
            "contract_unit": name(p.contract_unit),
            "contract_by_period": dict(p.contract_by_period or {})
            or "the same in every period",
            "store_may_bridge": p.store_may_bridge,
            "bought_in_counts": p.bought_in_counts,
            **{k: [name(x) for x in v[:LIST_ITEMS]] for k, v in at[p.id].items()},
            "source": {"kind": p.source.kind, "text": text(p.source.text)},
            "targets": goal.targets((C.PRODUCT, p.id)),
        }
        for p in list(products.values())[:LIST_ITEMS]
    ]


def _outputs(n, row) -> set[str]:
    return set(unit.link_ports(n, row)[1:])


def _link_loads(source) -> list | str:
    try:
        facts = site_facts.load_facts(source.marker, source.network)
    except Exception:  # noqa: BLE001
        return CANNOT_BE_READ
    return [name(f.name) for f in facts if f.component == "Link"][:LIST_ITEMS]


def _dc_share(marker: dict | None) -> dict | str:
    spec = (marker or {}).get("dc_load")
    spec = spec.get("spec") if isinstance(spec, dict) else None
    share = number(spec.get("critical_share")) if isinstance(spec, dict) else None
    if share is None:
        return NOT_SET
    return {
        "share_of_the_whole_facility_load": share,
        "note": "as stored; the load profile says whether it is used",
    }
