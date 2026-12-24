"""
Price one asset from the generic defaults pack (IC S3 seeds; owner 2026-10-13).

The one way a template or a redundancy scenario turns pack rows into an asset's costs, through the
asset schema (plan §10): investment is overnight parts, annuitised at the pack's discount rate, never
an annualised literal.

  * a battery (StorageUnit) gets the pack's power and energy parts through `derive.apply_parts`, which
    writes the derived two-annuity `capital_cost` and leaves `overnight_cost` empty;
  * any other asset gets one `investment` part on PyPSA's own columns: `overnight_cost`, `lifetime`,
    `fom_cost` (fom_share × overnight) and `discount_rate`, with `capital_cost` 0 (PyPSA annuitises
    `overnight_cost` and would ignore it anyway);
  * the overnight cost is scaled by the ratio from the component's nominal to what the row's
    `capacity_basis` measures (`SCALING_RULES`, one table: component x basis -> scale or refusal).
    A Link's `p_nom` is its input (`bus0`), so a price per kW of electrical OUTPUT (the fuel cell) is
    scaled by the efficiency of the bus that carries the output, a price per kW of electrical INPUT
    (electrolysis) is not, and a price per kW of PRODUCT (Haber-Bosch NH3) is scaled by the product
    bus's efficiency (the static `efficiency`/`efficiencyN` column only; a `links_t.efficiency` series
    is never read). A Generator's `p_nom` is its AC rating, so a price per kW of DC module rating
    (`output_electric_dc`, PV) is scaled by the Generator's declared `dc_ac_ratio` (TC-02); an
    undeclared or invalid ratio refuses, never assumed 1. A scale read from a column is recorded on
    the overnight and FOM costs' provenance (`scaled_by`: column, value, technology, capacity basis),
    so the provenance graph (`provenance_graph.money`) flags the cost when that column or its value changes
    (TCU-05). A pair
    that cannot be converted unambiguously raises `CapacityBasisMismatch` before anything is written,
    never a guess;
  * a version without typed cost units (`LEGACY_VERSIONS`) cannot price: `LegacyPackVersion`.

Each TYPED field it writes is stamped `default` through `asset_schema.provenance.record` (source
`<pack id>@<version>#<hash16>`, the row's source year, money year, range and illustrative flag); a
field the asset schema marks `derived` (`fields.fields_for`) is never recorded. A class the schema does
not describe yet (Link) records everything it writes.
"""
from __future__ import annotations

import math
from typing import Any

from services.carrier_kind import BATTERY, ELECTRICITY, carrier_kind
from services.library.defaults_pack.loader import (
    LegacyPackVersion, load_defaults_pack, typed_successor)

BATTERY = "battery"
#: The technologies priced as investment parts (`asset_schema.schema.COMPOSITE`): the component class and the
#: parts, in the pack's `<technology>.<part>.*` rows. A fuel cell (DC study chain 03) is a stack, re-bought on its
#: own life, and a balance of plant.
COMPOSITE_TECHNOLOGIES: dict[str, tuple[str, tuple[str, ...]]] = {
    BATTERY: ("StorageUnit", ("power", "energy")),
    "sofc": ("Generator", ("stack", "bop")),
    "pemfc": ("Generator", ("stack", "bop")),
}
_CLASS = {"generators": "Generator", "storage_units": "StorageUnit", "links": "Link",
          "stores": "Store"}


class PartsOwnCosts(ValueError):
    """The row prices investment parts, which own its costs (`derive.owned_columns`): a plain pack price
    written over them would be re-derived away at staging (TCU 10). Price the parts, or clear them first."""


class CapacityBasisMismatch(ValueError):
    """The component cannot be priced from this row: what its nominal measures does not convert
    unambiguously to what the row's capacity measures."""


#: The carrier of a product-priced technology's output. A bus whose carrier the app doesn't know, or
#: that has none, is refused, which errs safe: a refusal, never a misprice.
PRODUCT_CARRIER = {"haber-bosch": "NH3",
                   # Electrified heat (refinery gap 2): priced per MW of heat output.
                   "electric-boiler-steam": "heat", "industrial-heat-pump-ht": "heat",
                   "electric-process-heater": "heat"}

#: Component x row capacity basis -> how the overnight cost is scaled (or "refuse"). The `_ac` basis
#: follows `output_electric`; `_dc` has its own rows: only a Generator declares a DC rating
#: (`dc_ac_ratio`). A battery is priced through its parts, not through this table.
SCALING_RULES: dict[tuple[str, str], str] = {
    ("generators", "output_electric"): "unit",
    ("generators", "input_electric"): "refuse",
    ("generators", "output_product"): "unit_on_product_bus",
    ("generators", "storage_energy"): "refuse",
    ("generators", "not_applicable"): "refuse",
    ("generators", "output_electric_dc"): "dc_ac_ratio",
    ("storage_units", "output_electric"): "unit",
    ("storage_units", "input_electric"): "refuse",
    ("storage_units", "output_product"): "refuse",
    ("storage_units", "storage_energy"): "refuse",
    ("storage_units", "not_applicable"): "refuse",
    ("storage_units", "output_electric_dc"): "refuse",
    ("stores", "output_electric"): "refuse",
    ("stores", "input_electric"): "refuse",
    ("stores", "output_product"): "refuse",
    ("stores", "storage_energy"): "unit",
    ("stores", "not_applicable"): "refuse",
    ("stores", "output_electric_dc"): "refuse",
    ("links", "output_electric"): "link_output_electric",
    ("links", "input_electric"): "link_input_electric",
    ("links", "output_product"): "link_output_product",
    ("links", "storage_energy"): "refuse",
    ("links", "not_applicable"): "refuse",
    ("links", "output_electric_dc"): "refuse",
}


def _rule_basis(capacity_basis: str) -> str:
    return "output_electric" if capacity_basis == "output_electric_ac" else capacity_basis


def _carrier(n, bus) -> str:
    return str(n.buses.at[bus, "carrier"]) if bus in n.buses.index else ""


def _kind(carrier: str | None) -> str | None:
    """`carrier_kind`, with an empty carrier unknown here: the price would rest on a guess."""
    kind = carrier_kind(carrier) if carrier and carrier.strip() else None
    return ELECTRICITY if kind == BATTERY else kind


def _link_outputs(n, df, name) -> list[tuple[str, float, str]]:
    """(carrier, efficiency, efficiency column) of each bus a Link delivers to, bus1 upwards. A bus
    with an efficiency of zero or less (e.g. `efficiency2` -0.3) is drawn from, an input, and never
    an output. The static efficiency column only: a `links_t.efficiency` series is not read."""
    out = []
    for i in range(1, 10):
        col = f"bus{i}"
        if col not in df.columns or not str(df.at[name, col]).strip():
            continue
        eff_col = "efficiency" if i == 1 else f"efficiency{i}"
        eff = float(df.at[name, eff_col])
        if eff > 0:
            out.append((_carrier(n, df.at[name, col]), eff, eff_col))
    return out


def _dc_ac_ratio(df, name: str, refuse) -> float:
    """The Generator's declared DC/AC ratio, checked as every write path checks it (an import may
    have stored it unchecked); undeclared or invalid refuses, never 1."""
    from services.adequacy.eh_columns import declared_dc_ac_ratio

    try:
        return declared_dc_ac_ratio(df, name)
    except ValueError as exc:
        refuse("the row is priced per MW of DC module rating, and Capacity is the AC rating: "
               f"set the generator's DC/AC ratio first ({exc})")


def _scale_for(n, component: str, name: str, technology: str, capacity_basis: str) -> float:
    return _scale_input(n, component, name, technology, capacity_basis)[1]


#: The rules whose scale is read from a column of the asset (TCU-05): a cost priced through one
#: records that column and value (`scaled_by`), and reads stale when either changes.
SCALED_RULES = frozenset({"dc_ac_ratio", "link_output_electric", "link_output_product"})


def scale_rule(component: str, capacity_basis: str) -> str:
    return SCALING_RULES.get((component, _rule_basis(capacity_basis)), "refuse")


def _scale_input(n, component: str, name: str, technology: str | None,
                 capacity_basis: str) -> tuple[str | None, float]:
    """(column, scale): the column of the asset the scale is read from (`dc_ac_ratio`, or a Link's
    `efficiency`/`efficiencyN` of the bus carrying the priced output; a Link's static efficiency
    only, never `links_t.efficiency`), None for a unit rule (scale 1). Raises
    `CapacityBasisMismatch` for a pair that cannot be converted."""
    df, basis = getattr(n, component), _rule_basis(capacity_basis)
    rule = SCALING_RULES.get((component, basis), "refuse")

    def refuse(why: str):
        raise CapacityBasisMismatch(
            f"{component[:-1]} {name!r} cannot be priced from {technology!r} "
            f"(capacity_basis {capacity_basis}): {why}")

    if rule == "unit":
        return None, 1.0
    if rule == "refuse":
        refuse("the component's nominal does not measure what the row's capacity measures")
    if rule == "dc_ac_ratio":
        return "dc_ac_ratio", _dc_ac_ratio(df, name, refuse)
    product = PRODUCT_CARRIER.get(technology)
    if rule == "unit_on_product_bus":
        if product is None or _kind(_carrier(n, df.at[name, "bus"])) != _kind(product):
            refuse(f"its bus does not carry the product {product!r}")
        return None, 1.0
    if rule == "link_input_electric":
        if _kind(_carrier(n, df.at[name, "bus0"])) != ELECTRICITY:
            refuse("bus0 is not an electricity bus, so p_nom is not the electrical input")
        return None, 1.0
    wanted = ELECTRICITY if rule == "link_output_electric" else _kind(product)
    if rule == "link_output_product" and product is None:
        refuse("the pack names no product carrier for this technology")
    hits = [(col, eff) for carrier, eff, col in _link_outputs(n, df, name) if _kind(carrier) == wanted]
    if len(hits) != 1:
        refuse(f"{len(hits)} of its output buses carry {wanted}; exactly one must")
    return hits[0]


def current_scale_input(n, component_class: str, name: str, technology: str | None,
                        capacity_basis: str) -> tuple[str | None, float]:
    """`_scale_input` by component class (`Generator`, `Link`), for the provenance graph
    (`provenance_graph.money.compare_priced_through`): the one reader of the current scale input,
    so the check cannot drift from what pricing would do."""
    component = next(c for c, cls in _CLASS.items() if cls == component_class)
    return _scale_input(n, component, name, technology, capacity_basis)


def _refuse_unpriced(pack, key: str) -> None:
    """A regional pack's missing money row: `MissingRegionalRow`, never the EU row."""
    info = pack.region_info
    if info is not None and key in info.unpriced:
        pack.value(key)               # raises MissingRegionalRow


def _row(pack, key: str):
    for row in pack.cost_values:
        if row.key == key:
            return row
    _refuse_unpriced(pack, key)
    raise KeyError(f"defaults pack {pack.version} has no row {key!r}")


def _derived(component_class: str) -> set[str]:
    from services.asset_schema import fields

    try:
        return {f.key for f in fields.fields_for(component_class) if f.derived}
    except KeyError:              # not described yet: record what is written
        return set()


def _stamp(n, component_class: str, name: str, pack, entries: dict, *, money=()) -> None:
    """`entries`: {field: (row or None, range scale)}; a row None is the finance discount rate.
    A regional pack's finance defaults are the EU base's, so that source names the base pack;
    `money` are the fields in the region's currency; a row taken from the EU pack is `eu_fallback`."""
    from services.asset_schema import provenance

    info = pack.region_info
    source = f"{pack.pack_id}@{pack.version}#{pack.hash[:16]}"
    base_source = source if info is None else \
        f"{pack.pack_id}@{info.base_version}#{info.base_hash[:16]}"
    skip = _derived(component_class)
    for field, (row, scale) in entries.items():
        if field in skip:
            continue
        src = pack.finance.discount_rate if row is None else row
        rng = None if src.range is None else (src.range.low * scale, src.range.high * scale)
        fell_back = info is not None and row is not None and \
            info.row_source.get(row.key) == "eu_fallback"
        provenance.record(n, component_class, name, field, status="default",
                          source=base_source if row is None else source,
                          source_year=src.source_year,
                          currency_year=getattr(src, "currency_year", None),
                          range=rng, illustrative=bool(src.illustrative),
                          currency=info.currency if info is not None and field in money else None,
                          fallback="eu_fallback" if fell_back else None)


def _review(flag) -> bool:
    """`connection_fee_review`: the row includes the connection or does not say."""
    return flag is not False


def _annotate(n, component_class: str, name: str, field: str, row) -> None:
    """The row's typed cost units on the field's provenance: a row that includes the grid
    connection (or does not say) is flagged, so a separately priced connection can be checked
    against a double count (`connection_fee_review`)."""
    from services.asset_schema import provenance

    provenance.annotate(n, component_class, name, field, capacity_basis=row.capacity_basis,
                        includes_grid_connection=row.includes_grid_connection,
                        connection_fee_review=_review(row.includes_grid_connection))


def _value(pack, key: str) -> float:
    for row in pack.cost_values:
        if row.key == key:
            return float("nan") if row.value is None else float(row.value)
    _refuse_unpriced(pack, key)
    raise KeyError(f"defaults pack {pack.version} has no row {key!r}")


def price_from_pack(n, component: str, name: str, technology: str, *,
                    version: str, region: str | None = None, project_rate: float | None = None,
                    inflation: float = 0.0) -> dict[str, Any]:
    """Write `technology`'s pack costs onto `n.<component>.loc[name]`; return what was written with
    the pack's id, version and hash, and the annual charge: `capital_cost` (the annuity alone),
    `fom_cost` and `annualised_cost_eur_per_mw_yr` (their sum, what the LP charges per MW-year). Raises `KeyError` for a technology the pack does not price.
    `region` (explicit; None is the EU pack) prices from that region's pack, `version` being its
    date; a money row the region lacks raises `MissingRegionalRow` before anything is written, the
    EU row is never substituted.
    `project_rate` (the project's real rate) prices the annual charge instead of the pack's rate, and leaves the
    asset's own `discount_rate` blank, so the solve annuitises it at the project's too. `inflation`: the
    project's, when the pack's rate is written as the asset's nominal one; the annual charge is then the real one."""
    from services.asset_schema.derive import Rates

    pack = load_defaults_pack(version, region=region)
    if not pack.typed:
        raise LegacyPackVersion(pack.version, typed_successor(pack.version, region))
    rate = float(pack.finance.discount_rate.value) if project_rate is None else float(project_rate)
    charged = Rates(rate, inflation).real() if project_rate is None else rate
    own_rate = rate if project_rate is None else float("nan")
    rate_source = {"discount_rate": (None, 1.0)} if project_rate is None else {}
    df = getattr(n, component)
    currency = pack.region_info.currency if pack.region_info is not None else pack.finance.currency
    stamp = {"technology": technology, "pack_id": pack.pack_id, "pack_version": pack.version,
             "pack_hash": pack.hash, "discount_rate": rate, "currency": currency}
    annual_key = ("annualised_cost_per_mw_yr" if pack.region_info is not None
                  else "annualised_cost_eur_per_mw_yr")
    if technology in COMPOSITE_TECHNOLOGIES:
        from services.asset_schema.derive import apply_parts

        from services.asset_schema.schema import CLASS_ATTR

        cls, names = COMPOSITE_TECHNOLOGIES[technology]
        if CLASS_ATTR[cls] != component:
            raise ValueError(f"{technology} prices a {cls} ({CLASS_ATTR[cls]}), not {component}")
        parts = {f"inv_{part}_{field}": _value(pack, f"{technology}.{part}.{field}")
                 for part in names for field in ("overnight", "lifetime", "fom_share")}
        rows = {part: _row(pack, f"{technology}.{part}.overnight") for part in names}
        df.at[name, "discount_rate"] = own_rate
        apply_parts(n, cls, name, parts, discount_rate=charged)
        _stamp(n, cls, name, pack,
               {**{f"inv_{part}_{field}": (_row(pack, f"{technology}.{part}.{field}"), 1.0)
                   for part in names for field in ("overnight", "lifetime", "fom_share")},
                **rate_source},
               money=tuple(f"inv_{part}_overnight" for part in rows))
        for part, row in rows.items():
            _annotate(n, cls, name, f"inv_{part}_overnight", row)
        capital, fom = float(df.at[name, "capital_cost"]), float(df.at[name, "fom_cost"])
        flags = [r.includes_grid_connection for r in rows.values()]
        # A figure the pack leaves blank is NaN in the column and None in the disclosure (it goes out as JSON).
        disclosed = {k: None if math.isnan(v) else v for k, v in parts.items()}
        return {**stamp, **disclosed, "capital_cost": capital, "fom_cost": fom,
                "money_year": rows[names[0]].money_year,
                "capacity_basis": {part: r.capacity_basis for part, r in rows.items()},
                "includes_grid_connection": flags[0] if len(set(map(str, flags))) == 1 else "unknown",
                "connection_fee_review": any(_review(f) for f in flags),
                annual_key: capital + fom}
    # Refused before any write, so the frame is untouched (TCU 10). By attribute, `lines` included: `has_parts`
    # is False for a class without parts.
    from services.asset_schema.derive import has_parts
    from services.asset_schema.schema import CLASS_ATTR

    cls = next((c for c, a in CLASS_ATTR.items() if a == component), component)
    if name in df.index and has_parts(cls, df.loc[name]):
        raise PartsOwnCosts(f"{cls} '{name}': its costs are set by its investment parts; "
                            f"pricing it as '{technology}' would be re-derived away")
    over_row = _row(pack, f"{technology}.investment.overnight")
    scale_col, scale = _scale_input(n, component, name, technology, over_row.capacity_basis)
    overnight = _value(pack, f"{technology}.investment.overnight") * scale
    written = {"overnight_cost": overnight,
               "lifetime": _value(pack, f"{technology}.investment.lifetime"),
               "fom_cost": overnight * _value(pack, f"{technology}.investment.fom_share"),
               "discount_rate": own_rate, "capital_cost": 0.0}
    for col, v in written.items():
        df.at[name, col] = v
    _stamp(n, _CLASS.get(component, component), name, pack,
           {"overnight_cost": (over_row, scale),
            "lifetime": (_row(pack, f"{technology}.investment.lifetime"), 1.0),
            # FOM per MW: the overnight cost × the share's range
            "fom_cost": (_row(pack, f"{technology}.investment.fom_share"), overnight),
            **rate_source},   # capital_cost: derived on every class
           money=("overnight_cost", "fom_cost"))
    _annotate(n, _CLASS.get(component, component), name, "overnight_cost", over_row)
    if scale_col is not None:
        from services.asset_schema import provenance

        # The input this price was scaled by, on both money fields it scales, so a later change of
        # the column or its value reads stale (TCU-05). `dc_ac_ratio` is TC-02's key, kept.
        scaled_by = {"column": scale_col, "value": scale, "technology": technology,
                     "capacity_basis": over_row.capacity_basis}
        for field in ("overnight_cost", "fom_cost"):
            provenance.annotate(n, _CLASS.get(component, component), name, field,
                                scaled_by=dict(scaled_by))
        if scale_col == "dc_ac_ratio":
            provenance.annotate(n, _CLASS.get(component, component), name, "overnight_cost",
                                dc_ac_ratio=scale)
    from pypsa.costs import annuity as _annuity   # PyPSA's own; an IC package never imports the solver

    # The disclosure states what the LP charges per MW-year: `capital_cost` the annuity alone
    # (its meaning everywhere in the GUI; the column itself stays 0, PyPSA annuitises
    # `overnight_cost`), `fom_cost` beside it, and their sum. A regional sum is in the region's
    # money, not EUR.
    annuity = overnight * _annuity(charged, written["lifetime"])
    return {**stamp, **written, "discount_rate": rate, "capital_cost": annuity, "scale": scale,
            "money_year": over_row.money_year, "capacity_basis": over_row.capacity_basis,
            "includes_grid_connection": over_row.includes_grid_connection,
            "connection_fee_review": _review(over_row.includes_grid_connection),
            annual_key: annuity + written["fom_cost"]}
