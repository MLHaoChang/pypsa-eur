"""Explicit European technology benchmarks in the existing Library lineage.

Offline, pinned reference data only. No default selection, project writes,
database, network access, finance calculations or automatic cost application.
Source scope travels with the native cost part. See the adjacent data README.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from services.library.defaults_pack.loader import CostPart, DefaultsPack, DefaultsPackError, PackValue

_DATA_FILE = Path(__file__).with_name("reference_data") / "eu-dea-2026-08.json"
_EXPECTED_SHA256 = "6135ea4ad612564461db1d516b003a638170fa819a3209d52ad1c1753867c6fa"
#: Earlier pins of this file, and what the correction after each one changed (README, "Corrections"). A cost applied
#: under an earlier pin keeps that pin in its source id: an entry no correction touched is today's entry, and one
#: whose money year was corrected says so wherever the cost is shown. Nothing stored is changed.
_EARLIER_PINS: dict[str, dict] = {
    "902258be6632a18bc050b604eae1275b3c181124e88af6a6e9bcd3f67a18a11c": {
        "money_year": (2020, 2025),
        "technologies": ("electrolysis-aec-100mw", "electrolysis-pem-100mw"),
    },
}
# LG-07: the display-only electrolyser lifecycle boundary has its own file and its own pin, so
# a wrong or missing file refuses only that loader, never the reference above (C3).
_LIFECYCLE_FILE = Path(__file__).with_name("reference_data") / "eu-dea-2026-08-h2-lifecycle.json"
_LIFECYCLE_SHA256 = "b9423023aaac5126621c61d9162293ff563edcb3fa6f1edf679871ff2c00fe23"
# LG-06: the display-only utility Li-ion battery reference; own file, own pin (a wrong or
# missing file refuses only the battery loader).
_BATTERY_FILE = Path(__file__).with_name("reference_data") / "eu-dea-2026-08-storage-battery.json"
_BATTERY_SHA256 = "752e895c74dc1180ed75961acf0e9434e01edd7d387c228d237e30609e90d1d2"

# Typed cost units, one vocabulary with defaults-pack values' `capacity_basis`
# (agreed with GS-2, 2026-10-21). A price per `input_electric` MW is never scaled
# by efficiency; `output_electric_ac` PV is not interchangeable with a DC-rated
# asset. This reference ships only the first three codes; the rest serve pack rows.
CapacityBasisCode = Literal[
    "output_electric", "output_electric_ac", "input_electric", "output_electric_dc",
    "output_product", "storage_energy", "not_applicable",
]
GridConnection = StrictBool | Literal["unknown"]


class EuropeanTechnologyReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_id: str
    reference_hash: str
    technology: str
    projection_year: int
    currency: str
    currency_year: int
    price_basis: str
    capacity_basis: str
    capacity_basis_code: CapacityBasisCode
    includes_grid_connection: GridConnection
    applicability: str
    included_costs: str
    unmapped_terms: list[str]
    source_url: str
    source_hash: str
    source_sheet: str
    source_cells: dict[str, dict[str, Any]]
    licence: str
    attribution: str
    cost_part: CostPart


def _catalogue() -> dict:
    raw = _DATA_FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != _EXPECTED_SHA256:
        raise DefaultsPackError("European technology reference bytes differ from the pinned release")
    return json.loads(raw)


def _earlier_pin(reference_id: str, hash16: str) -> dict | None:
    if reference_id != _DATA_FILE.stem:
        return None
    return next((what for pin, what in _EARLIER_PINS.items() if pin[:16] == hash16), None)


def unchanged_since(reference_id: str, hash16: str, technology: str) -> bool:
    """A cost applied from `technology` under an earlier pin of the reference reads today's entry: no
    correction since that pin touched it."""
    pin = _earlier_pin(reference_id, hash16)
    return pin is not None and technology not in pin["technologies"]


def money_year_correction(reference_id: str, hash16: str, technology: str) -> tuple[int, int] | None:
    """(labelled, right) when `technology` was applied under a pin whose money year was corrected later."""
    pin = _earlier_pin(reference_id, hash16)
    return pin["money_year"] if pin is not None and technology in pin["technologies"] else None


def money_year_corrected_text(labelled: int, right: int) -> str:
    """The one sentence for a cost applied before a money-year correction, wherever that cost is shown."""
    return (f"The reference labelled this price {labelled} money, but its source says {right}. The price is the "
            "same, but the investment case converts it from the wrong year. Apply it again to correct the year.")


def available_europe_technology_references() -> tuple[tuple[str, int], ...]:
    """Explicitly available selectors; no invented/interpolated years."""
    return tuple(sorted((r["technology"], r["projection_year"]) for r in _catalogue()["entries"]))


def load_europe_technology_reference(technology: str, projection_year: int) -> EuropeanTechnologyReference:
    """Return a fresh source-backed native cost part for one explicit selection.

    This is a Danish representative benchmark, not a local EPC/OEM quote or a
    complete project O&M model. Consumers must review the accompanying scope.
    Existing project approvals govern application; this function never applies.
    """
    if not isinstance(technology, str) or type(projection_year) is not int:
        raise DefaultsPackError("Select an explicit technology string and integer projection year")
    data = _catalogue()
    row = next((r for r in data["entries"] if (r["technology"], r["projection_year"]) ==
                (technology, projection_year)), None)
    if row is None:
        raise DefaultsPackError(f"No European technology reference for {technology!r}, {projection_year}")
    cells, source = row["cells"], data["sources"][row["source"]]
    capex_factor = 1000.0 if row["source"] == "fuels" else 1_000_000.0
    capex = cells["overnight"]["value"] * capex_factor
    if capex <= 0 or not math.isfinite(capex):
        raise DefaultsPackError("Invalid benchmark investment denominator")
    scope = f"{row['capacity_basis']}; {row['applicability']}; {row['included_costs']}"

    def value(parameter: str, unit: str, original_unit: str, factor: float, domain: str) -> PackValue:
        cell = cells[parameter]
        original = float(cell["value"])
        normalized = original * factor
        if not math.isfinite(normalized) or normalized < 0:
            raise DefaultsPackError(f"Invalid European reference {parameter}")
        if parameter in ("efficiency", "fom_share") and normalized > 1:
            raise DefaultsPackError(f"European reference {parameter} exceeds one")
        if parameter == "lifetime" and not 1 <= normalized <= 200:
            raise DefaultsPackError("European reference plant lifetime outside admitted range")
        note = scope
        if parameter == "fom_share" and row["source"] == "power":
            note += "; derived as source absolute annual FOM / same-year total investment in EUR/MW"
        return PackValue(
            key=f"{technology}.investment.{parameter}", label=cell["label"],
            technology=technology, part="investment", basis="per_MW",
            source_technology=row["sheet"], parameter=parameter,
            value=normalized, unit=unit, original_value=original,
            original_unit=original_unit, conversion_factor=factor,
            currency="EUR" if parameter == "overnight" else None,
            currency_year=row["currency_year"] if parameter == "overnight" else None,
            price_basis="real", source=f"Danish Energy Agency / Energinet; {row['sheet']}!{cell['cell']}",
            source_year=2026, source_url=source["url"], projection_year=projection_year,
            domain=domain, illustrative=False, note=note,
        )

    native = {
        "overnight": value("overnight", "EUR/MW", "EUR/kW_e" if row["source"] == "fuels"
                           else "MEUR/MW_e", capex_factor, "[0, inf)"),
        "fom_share": value("fom_share", "share/year", "%/year" if row["source"] == "fuels"
                           else "EUR/MW_e/year", 0.01 if row["source"] == "fuels"
                           else 1.0 / capex, "[0, 1]"),
        "lifetime": value("lifetime", "years", "years", 1.0, "[1, inf)"),
    }
    if "efficiency" in cells:
        native["efficiency"] = value("efficiency", "per unit", "% LHV per electrical input", 0.01, "(0, 1]")
    return EuropeanTechnologyReference(
        reference_id=data["reference_id"], reference_hash=_EXPECTED_SHA256,
        **{key: row[key] for key in ("technology", "projection_year", "currency", "currency_year",
                                   "price_basis", "capacity_basis", "capacity_basis_code",
                                   "includes_grid_connection", "applicability", "included_costs",
                                   "unmapped_terms")},
        source_url=source["url"], source_hash=source["sha256"],
        source_sheet=row["sheet"], source_cells=cells,
        licence=data["licence"], attribution=data["attribution"],
        cost_part=CostPart(technology=technology, part="investment", basis="per_MW",
                           source_technology=row["sheet"], **native),
    )


# Pack technology a reference stands beside when it is not the same key. The pack's
# `electrolysis` row is technology-data's AEC; PEM, commercial rooftop PV and the
# rest have no pack counterpart and are compared against nothing.
_PACK_COUNTERPART = {"electrolysis-aec-100mw": "electrolysis"}


class ReferenceComparison(BaseModel):
    """One parameter of a reference beside the value a pack would otherwise give.

    Both sides keep their own source and money year. Nothing is converted, chosen
    or written; `differs` only tells a preview to show both."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    parameter: str
    reference: PackValue
    pack_stamp: str
    pack: PackValue | None
    differs: bool


def compare_europe_reference_with_pack(reference: EuropeanTechnologyReference,
                                       pack: DefaultsPack) -> list[ReferenceComparison]:
    """Show `reference` beside `pack` (a `DefaultsPack`, e.g. `load_defaults_pack()`).

    Matching is by the pack's own key for the reference technology (or its listed
    counterpart). The pack is only read. A pack value differs when its value, unit,
    currency, money year or projection year is not the reference's."""
    technology = _PACK_COUNTERPART.get(reference.technology, reference.technology)
    by_key = {v.key: v for v in pack.cost_values}
    rows = []
    for parameter in ("overnight", "fom_share", "lifetime", "efficiency"):
        ref_value = getattr(reference.cost_part, parameter)
        if ref_value is None:
            continue
        pack_value = by_key.get(f"{technology}.investment.{parameter}")
        differs = pack_value is not None and (
            not math.isclose(pack_value.value, ref_value.value, rel_tol=1e-9)
            or (pack_value.unit, pack_value.currency, pack_value.currency_year, pack_value.projection_year)
            != (ref_value.unit, ref_value.currency, ref_value.currency_year, ref_value.projection_year))
        rows.append(ReferenceComparison(parameter=parameter, reference=ref_value,
                                        pack_stamp=pack.stamp, pack=pack_value, differs=differs))
    return rows


# ── LG-07: electrolyser lifecycle boundary (display only) ────────────────────
# Cells the existing `EuropeanTechnologyReference` rows do not carry: stack versus
# stack+BOP electricity, LHV/HHV, stack life, cost split, compression note. Nothing here
# is applied, scaled or turned into a load; see the adjacent README.

class LifecycleValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cell: str
    label_cell: str
    label: str
    unit: str
    value: float


class LifecycleNote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cell: str
    text: str


class LifecycleVariableOM(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cell: str
    label: str
    source_value: str
    established: StrictBool


# The references that have a lifecycle section; a static set so a missing file is reported, not hidden.
LIFECYCLE_TECHNOLOGIES = frozenset({"electrolysis-aec-100mw", "electrolysis-pem-100mw"})

_NOT_STATED = [
    "compression electricity is not stated separately from the stack+BOP figure; no parasitic demand is derived",
    "cooling-water flow and cooling load are not stated; only ultrapure water per MWh is",
    "stack replacement cost is not published (note P)",
    "pressure above 80 bar and storage are outside the source boundary",
]


class ElectrolyserLifecycleBoundary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_id: str
    reference_hash: str
    technology: str
    projection_year: int
    source_release: str
    currency: str
    currency_year: int
    price_basis: str
    source_url: str
    source_hash: str
    source_sheet: str
    licence: str
    attribution: str
    cells: dict[str, LifecycleValue]
    variable_om: LifecycleVariableOM
    source_notes: dict[str, LifecycleNote]
    stack_replacement_cost: Literal["not_established"]
    stack_share_note: str
    not_stated: list[str]


def _lifecycle_catalogue() -> dict:
    try:
        raw = _LIFECYCLE_FILE.read_bytes()
    except OSError:
        raise DefaultsPackError("Electrolyser lifecycle reference file is missing") from None
    if hashlib.sha256(raw).hexdigest() != _LIFECYCLE_SHA256:
        raise DefaultsPackError("Electrolyser lifecycle reference bytes differ from the pinned release")
    return json.loads(raw)


def available_electrolyser_lifecycle_boundaries() -> tuple[tuple[str, int], ...]:
    return tuple(sorted((e["technology"], e["projection_year"]) for e in _lifecycle_catalogue()["entries"]))


def load_electrolyser_lifecycle_boundary(technology: str, projection_year: int) -> ElectrolyserLifecycleBoundary:
    data = _lifecycle_catalogue()
    rows = [e for e in data["entries"]
            if e["technology"] == technology and e["projection_year"] == projection_year]
    if len(rows) != 1:
        raise DefaultsPackError(f"No electrolyser lifecycle boundary for {technology} {projection_year}")
    row, source = rows[0], data["source"]
    try:
        return ElectrolyserLifecycleBoundary(
            reference_id=data["reference_id"], reference_hash=_LIFECYCLE_SHA256,
            technology=technology, projection_year=projection_year,
            source_release=data["source_release"], currency=row["currency"],
            currency_year=row["currency_year"], price_basis=row["price_basis"],
            source_url=source["url"], source_hash=source["sha256"], source_sheet=row["sheet"],
            licence=data["licence"], attribution=data["attribution"],
            cells=row["cells"], variable_om=row["variable_om"], source_notes=row["source_notes"],
            stack_replacement_cost="not_established",
            stack_share_note=(f"Stack share of the {projection_year} investment (EUR{row['currency_year']}/kW input); "
                              "not a replacement quote; DEA publishes no replacement cost (note P)"),
            not_stated=list(_NOT_STATED))
    except ValidationError:
        raise DefaultsPackError("Electrolyser lifecycle reference file is malformed") from None


def h2_output_mw_to_input_mw(boundary: ElectrolyserLifecycleBoundary, output_mw: float, basis: str | None) -> float:
    """Electrical input (MW) that makes `output_mw` of H2 on the stated heating-value basis,
    at the source's stack+BOP efficiency. A same-number copy is never the answer: the basis is
    required and the efficiency is the source's own cell."""
    if basis not in ("LHV", "HHV"):
        raise DefaultsPackError("H2 output cannot be turned into electrical input without a "
                                "heating-value basis: say LHV or HHV")
    if not isinstance(output_mw, (int, float)) or not math.isfinite(output_mw) or output_mw <= 0:
        raise DefaultsPackError("H2 output must be a positive finite number of MW")
    pct = boundary.cells["lhv_efficiency_pct" if basis == "LHV" else "hhv_efficiency_pct"].value
    return output_mw / (pct / 100.0)


# ── LG-06: utility-scale Li-ion battery reference (display only) ─────────────
# DEA energy-storage data sheet 180. Cost is published as energy, power and "other project
# cost" (EPC) components in MEUR2020; nothing here is applied, repriced, inflated or converted
# to another year. See the adjacent README.

BATTERY_TECHNOLOGIES = frozenset({"li-ion-utility"})
BATTERY_SOURCE_YEARS = (2025, 2030, 2035, 2040, 2050)   # a test pins these to the file
_MONEY_NOTE = ("EUR 2020, real (source note: 2024 prices deflated by 0.84, ECB HICP); "
               "no conversion to nominal or to another year")
_INVERTER_LIFE_YEARS = 10.0     # note L (B53): "Inverter replacement is expected every 10 years"


class BatteryReferenceRefusal(DefaultsPackError):
    """A typed refusal; `kind` is the literal a caller or test matches."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class BatteryValue(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cell: str
    label_cell: str
    label: str
    unit: str
    value: float
    source_text: str | None = None       # a few source cells hold a number as text


class BatteryReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reference_id: str
    reference_hash: str
    technology: str
    projection_year: int
    source_release: str
    currency: str
    currency_year: int
    price_basis: str
    money_note: str
    source_url: str
    source_hash: str
    source_sheet: str
    licence: str
    licence_url: str
    attribution: str
    cells: dict[str, BatteryValue]
    source_notes: dict[str, LifecycleNote]
    aggregate_investment_scope: str
    cycle_life_status: Literal["reference_only_conditions_unstated"]
    not_stated: list[str]


_BATTERY_NOT_STATED = [
    "cycle life states no depth of discharge, temperature or C-rate (note S); no degradation or failure law is derived",
    "aggregate specific investment holds only at the source unit's energy/power ratio; no other split or duration is published",
    "fixed O&M is stated at the source unit's ratio and not re-derived for other durations (note N)",
    "replacement and maintenance are inside the fixed O&M (note O); no separate augmentation cost is published",
]


def _battery_catalogue() -> dict:
    try:
        raw = _BATTERY_FILE.read_bytes()
    except OSError:
        raise DefaultsPackError("Battery reference file is missing") from None
    if hashlib.sha256(raw).hexdigest() != _BATTERY_SHA256:
        raise DefaultsPackError("Battery reference bytes differ from the pinned release")
    return json.loads(raw)


def available_battery_references() -> tuple[tuple[str, int], ...]:
    return tuple(sorted((e["technology"], e["projection_year"]) for e in _battery_catalogue()["entries"]))


def check_battery_selector(technology: str, projection_year: int) -> None:
    """The selector checks that need no file, so a missing file never hides a bad year."""
    if technology not in BATTERY_TECHNOLOGIES:
        raise DefaultsPackError(f"No battery reference for {technology}")
    if projection_year not in BATTERY_SOURCE_YEARS:
        raise BatteryReferenceRefusal(
            "year_not_in_source", f"{technology} has source years {list(BATTERY_SOURCE_YEARS)}; "
            f"{projection_year} is not one of them and is never interpolated or snapped")


def load_battery_lifecycle_reference(technology: str, projection_year: int) -> BatteryReference:
    check_battery_selector(technology, projection_year)
    data = _battery_catalogue()
    rows = [e for e in data["entries"]
            if e["technology"] == technology and e["projection_year"] == projection_year]
    if len(rows) != 1:
        years = sorted(e["projection_year"] for e in data["entries"])
        raise BatteryReferenceRefusal(
            "year_not_in_source", f"{technology} has source years {years}; {projection_year} is not one "
            "of them and is never interpolated or snapped")
    row, source = rows[0], data["source"]
    try:
        ref = BatteryReference(
            reference_id=data["reference_id"], reference_hash=_BATTERY_SHA256,
            technology=technology, projection_year=projection_year,
            source_release=data["source_release"], currency=row["currency"],
            currency_year=row["currency_year"], price_basis=row["price_basis"], money_note=_MONEY_NOTE,
            source_url=source["url"], source_hash=source["sha256"], source_sheet=row["sheet"],
            licence=data["licence"], licence_url=data["licence_url"], attribution=data["attribution"],
            cells=row["cells"], source_notes=row["source_notes"],
            aggregate_investment_scope=(f"{row['cells']['unit_energy_mwh']['value']} MWh / "
                                        f"{row['cells']['unit_power_mw']['value']} MW unit only"),
            cycle_life_status="reference_only_conditions_unstated",
            not_stated=list(_BATTERY_NOT_STATED))
    except (ValidationError, KeyError, TypeError):
        raise DefaultsPackError("Battery reference file is malformed") from None
    return ref


class BatteryCost(BaseModel):
    """EUR 2020 real, whole euros (MEUR x 1e6). `epc_eur` is counted once, inside `total_eur`."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    unit: Literal["EUR2020"] = "EUR2020"
    money_note: str
    power_mw: float
    energy_mwh: float
    power_eur: float
    energy_eur: float
    epc_eur: float
    total_eur: float
    fixed_om_eur_per_year: float | None
    flags: list[str]


def _positive(x: float, what: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
        raise BatteryReferenceRefusal("invalid_size", f"{what} must be a positive finite number")
    return float(x)


def _on_unit_ratio(ref: BatteryReference, power_mw: float, energy_mwh: float) -> bool:
    unit = ref.cells["unit_energy_mwh"].value / ref.cells["unit_power_mw"].value
    return math.isclose(energy_mwh / power_mw, unit, rel_tol=1e-9)


def battery_system_cost(ref: BatteryReference, power_mw: float, energy_mwh: float, *,
                        include_fom: bool = False) -> BatteryCost:
    """Energy, power and other-project (EPC) components for a system of the stated size.

    energy x energy component + power x power component + energy x other costs (the source's
    own per-MWh other costs, counted once). Components are the source's; the sum equals the
    published specific investment at the unit ratio and is a scaling of components elsewhere.
    Flags: `duration_outside_source_unit` when E/P differs from the source unit's;
    `fom_not_rescaled` when fixed O&M is asked for at such a duration (note N)."""
    p, e = _positive(power_mw, "power"), _positive(energy_mwh, "energy")
    c = ref.cells
    power_eur = p * c["power_component_meur_per_mw"].value * 1e6
    energy_eur = e * c["energy_component_meur_per_mwh"].value * 1e6
    epc_eur = e * c["other_costs_meur_per_mwh"].value * 1e6
    flags: list[str] = []
    on_unit = _on_unit_ratio(ref, p, e)
    if not on_unit:
        flags.append("duration_outside_source_unit")
    fom = None
    if include_fom:
        fom = p * c["fixed_om_keur_per_mw_year"].value * 1e3
        if not on_unit:
            flags.append("fom_not_rescaled")
    return BatteryCost(money_note=ref.money_note, power_mw=p, energy_mwh=e, power_eur=power_eur,
                       energy_eur=energy_eur, epc_eur=epc_eur,
                       total_eur=power_eur + energy_eur + epc_eur, fixed_om_eur_per_year=fom, flags=flags)


def battery_aggregate_investment_eur(ref: BatteryReference, power_mw: float, energy_mwh: float) -> float:
    """The published aggregate specific investment x energy, only at the source unit's ratio."""
    p, e = _positive(power_mw, "power"), _positive(energy_mwh, "energy")
    if not _on_unit_ratio(ref, p, e):
        raise BatteryReferenceRefusal(
            "aggregate_off_unit_ratio", "The aggregate specific investment is published only for the "
            f"source unit ({ref.aggregate_investment_scope}); it is neither split nor scaled to another duration")
    return e * ref.cells["specific_investment_meur_per_mwh"].value * 1e6


def battery_cycle_life_use(ref: BatteryReference, *, dod: float | None = None,
                           temperature_c: float | None = None, c_rate: float | None = None) -> dict:
    """The cycle-life cell is reference only: the source states no DoD, temperature or C-rate
    (note S), so no site condition can be shown compatible and no degradation law is derived."""
    return {"cycle_life": ref.cells["cycle_life"].value, "unit": "cycles",
            "status": "incompatible_conditions_unstated", "degradation_law": None,
            "site": {"dod": dod, "temperature_c": temperature_c, "c_rate": c_rate},
            "reason": ref.source_notes["S_cycle_life"].text}


def battery_replacement_parts(ref: BatteryReference, power_mw: float, energy_mwh: float, *,
                              fom: Literal["dea", "own"]) -> list[dict]:
    """Replaceable parts (EUR 2020 real, lifetime years) for a finance `part_lifetimes` case.
    The DEA fixed O&M already carries all replacement and maintenance (note O), so asking for
    parts while using it is a refusal; with the caller's own fixed O&M the parts are returned."""
    if fom != "own":
        raise BatteryReferenceRefusal(
            "replacement_already_in_fom", "The DEA fixed O&M includes all replacement and maintenance "
            "(note O); replacement parts on top would count it twice. Use your own fixed O&M to model them")
    cost = battery_system_cost(ref, power_mw, energy_mwh)
    return [{"part": "power", "cost_eur": cost.power_eur, "lifetime_years": _INVERTER_LIFE_YEARS,
             "source": "note L (B53) inverter replacement every 10 years"},
            {"part": "energy", "cost_eur": cost.energy_eur,     # EPC is a one-off; the source gives no re-spend
             "lifetime_years": ref.cells["technical_lifetime_years"].value,
             "source": f"{ref.cells['technical_lifetime_years'].cell} technical lifetime"}]
