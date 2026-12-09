"""Section 7's split rule (commercial-finance.md §2.0, slice K1): every money
field is either read by the optimisation (`lp_input`) or commercial and
finance proper (`commercial`).

- An `lp_input` field stays shown while Capacity is on, whatever the
  Commercial group's state.
- A `commercial` field follows the group: it is `in_scope: false` when the
  group is off.

The class is declared here, once, next to the model definitions. The UI
never declares it. `tests/test_commercial_field_tags.py` fails on an
untagged field, and on an input the LP reads that is not tagged `lp_input`.

A collection whose class depends on its element is tagged `by_item`:
- tariff items follow `lp_bindings._lp_reason`, so a bill-only item (fixed,
  per kVA-year) is `commercial`;
- contracts follow `lp_bindings.dispatch_ppas`, so a PPA with
  `changes_dispatch` is `lp_input`.

`home` is the field's one input home (design §2.2): a section-7 block
(`7a`–`7e`), or another flow section that section 7 shows read only
(`1` site, `3` connection & grid).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from models.commercial import CommercialConfig, ConnectionAgreement, TariffItem
from models.finance import FinanceInputs

FieldClass = Literal["lp_input", "commercial", "by_item"]
Home = Literal["1", "3", "7a", "7b", "7c", "7d", "7e"]


@dataclass(frozen=True)
class FieldTag:
    cls: FieldClass
    home: Home


def _lp(home: Home) -> FieldTag:
    return FieldTag("lp_input", home)


def _com(home: Home) -> FieldTag:
    return FieldTag("commercial", home)


# `SolverConfigSchema.commercial` (`CommercialConfig`).
COMMERCIAL_CONFIG_TAGS: dict[str, FieldTag] = {
    "poc_link": _lp("3"),
    "import_tariff_id": FieldTag("by_item", "7a"),
    "import_tariff": FieldTag("by_item", "7a"),
    "import_tariff_ref": FieldTag("by_item", "7a"),
    "export_price_ref": _lp("7a"),
    "import_price_ref": _lp("7a"),
    "export_link": _lp("3"),
    "timezone": _lp("1"),
    "connection": FieldTag("by_item", "3"),
    "contracts": FieldTag("by_item", "7b"),
    # Settlement input for the post-solve CFE score (`settlement_inputs`).
    "grid_cfe_share_ref": _com("7c"),
    "site_party": _lp("7e"),
    "group_contract": _lp("7a"),
    "group_members": _lp("7a"),
    "group_cap_mw": _lp("7a"),
    "demand_items": _lp("7a"),
    # Ratchet and peak seeds the demand terms read (WP1.5b, P6).
    "meter_history_peaks_kw": _lp("7a"),
    "meter_history_energy_kwh": _lp("7a"),
    "initial_peak_lower_bound": _lp("7a"),
    # Per-kVA-year items only, which the LP refuses; its home is section 3.
    "power_factor": _com("3"),
    "value_flows": _com("7e"),
    "reference_purchases": _com("7c"),
    "provenance": _com("7a"),
    # The path is valuation; the solve derives its dispatch CO2 price from it
    # (`solver/assumptions.py`), so it stays shown with the group off.
    "co2_price": _lp("7c"),
    "reserve_products": _lp("7c"),
    "reserve_no_backup_storages": _lp("7c"),
}

# `CommercialConfig.connection`: the fence values live in section 3 and show
# read only in 7a; the capacity fee is what `connection.add_fee_term` reads.
CONNECTION_TAGS: dict[str, FieldTag] = {
    "kind": _lp("3"),
    "import_cap_mw": _lp("3"),
    "export_cap_mw": _lp("3"),
    "envelope": _lp("3"),
    "curtailment_hours_per_year": _lp("3"),
    "curtailment_compensation_eur_per_mwh": _com("3"),
    "capacity_fee": _lp("7a"),
    "available_from": _lp("3"),
    "group": _lp("3"),
    "library_ref": _com("3"),
}

# `FinanceInputs`: commercial and finance proper, all of it (the LP discount
# rate is `SolverConfig.discount_rate`, below).
FINANCE_TAGS: dict[str, FieldTag] = {
    name: _com("7e" if name == "participants" else "7d")
    for name in FinanceInputs.model_fields
}

# Fields outside the commercial models that section 7 is the home of.
SOLVER_TAGS: dict[str, FieldTag] = {
    "discount_rate": _lp("7d"),
}

MODEL_TAGS: dict[type, dict[str, FieldTag]] = {
    CommercialConfig: COMMERCIAL_CONFIG_TAGS,
    ConnectionAgreement: CONNECTION_TAGS,
    FinanceInputs: FINANCE_TAGS,
}


def tariff_item_class(item: TariffItem) -> FieldClass:
    """`lp_input` when the LP binds the item, `commercial` when it is bill
    only. Same predicate as the binding (`_lp_reason`)."""
    from services.commercial.lp_bindings import _lp_reason
    return "commercial" if _lp_reason(item) is not None else "lp_input"


def contract_class(contract) -> FieldClass:
    """`lp_input` for a PPA that changes dispatch, else `commercial` (it
    settles after the solve). Asks `lp_bindings.dispatch_ppas` itself."""
    from types import SimpleNamespace

    from services.commercial.lp_bindings import dispatch_ppas
    return "lp_input" if dispatch_ppas(SimpleNamespace(contracts=[contract])) else "commercial"


def untagged(model: type) -> list[str]:
    """The fields of `model` with no declared tag."""
    tags = MODEL_TAGS.get(model, {})
    return sorted(f for f in model.model_fields if f not in tags)
