"""
Energy Hub project templates (plan 2026-09-26 P19).

Three ready-to-run hubs — one per archetype pack — so an EH study needs no
hand-parameterisation. Each network already carries the P14 tags
(``eh_poc`` / ``eh_critical`` / ``eh_sk_mva`` / ``eh_ibr_mva`` / ``eh_role``),
occurrence data on the thermal fleet and on the Links the archetype needs,
and a small extendable candidate set so the ENS-capped expansion has
something to size. ``TEMPLATE_META`` is written beside each ``network.nc``
as ``eh_template.json`` together with the template's stress-scenario
registry, and both are copied into a project created from the template.

Data are SYNTHETIC and illustrative: representative-week profiles with the
right shape and order of magnitude, costs in the range of public cost
catalogues. They are for learning and demonstrating the workflow, not for a
real project decision — ``TEMPLATE_META[...]["provenance"]`` says so.

Horizon: one representative 168 h week weighted 8760/168 per snapshot for
cost and energy (``objective``, ``generators``), so ``nyears ≈ 1`` (no CAPEX
scaling warning) and every MTTR here (at most 1,178.5 h, the site transformer) fits
the MC's MTTR floor (P11, decision Q2), which compares it with the weighted year. The ``stores`` weighting stays 1: PyPSA reads it as the hours
each snapshot lasts in the state-of-charge balance, and a snapshot here lasts
one hour (plan 2026-10-07 campus island, S0). Weighting it 52.14 made every
hourly dispatch move 52 hours of stored energy.
"""
from __future__ import annotations

import logging
import math
from datetime import date
from typing import NamedTuple

import numpy as np
import pandas as pd
import pypsa

_log = logging.getLogger(__name__)

HOURS = 168
SNAPSHOTS = pd.date_range("2030-07-01", periods=HOURS, freq="h")
WEIGHT = 8760.0 / HOURS

_H = np.arange(HOURS)
_HOD = _H % 24
_DAY = _H // 24

PROVENANCE = ("synthetic illustrative data (P19 template) — representative "
              "week, public-catalogue-range costs; replace with project data "
              "before any decision")


def _island_breakeven_item() -> str:
    """The ledger row's item: the one display name, lowercase like its neighbours."""
    from services.finance.breakeven import LABEL

    return LABEL.lower()


def _cpu_stable(x):
    """Round a synthetic profile to 9 decimals, right after its np.exp/np.sin.

    Array ``np.exp``/``np.sin`` use SIMD kernels whose last bit depends on the
    CPU (AVX512 vs AVX2 runners). The exact input fingerprint hashes
    ``float.hex``, so one ulp moved it between CI runners. 9 decimals is far
    below any physical meaning here and far above an ulp, so every CPU rounds
    to the same value.
    """
    return np.round(x, 9)


def _solar(peak_hour: float = 13.0, width: float = 3.2,
           cloud: tuple[float, ...] = (1.0, 0.9, 0.55, 0.8, 1.0, 0.95, 0.7)
           ) -> np.ndarray:
    """Per-unit PV availability: a daylight bell times a daily cloud factor."""
    bell = _cpu_stable(np.exp(-((_HOD - peak_hour) ** 2) / (2 * width ** 2)))
    bell[(_HOD < 6) | (_HOD > 20)] = 0.0
    return np.clip(bell * np.array(cloud)[_DAY], 0.0, 1.0)


def _wind(mean: float = 0.38, seed: int = 7) -> np.ndarray:
    """Per-unit wind availability: a slow synoptic swing plus gusts."""
    rng = np.random.default_rng(seed)
    synoptic = mean + 0.25 * _cpu_stable(np.sin(2 * np.pi * _H / 96.0 + 0.8))
    gust = rng.normal(0.0, 0.07, HOURS)
    return np.clip(synoptic + gust, 0.02, 0.98)


def _day_shape(base: float, peak: float, peak_hour: float = 15.0,
               width: float = 4.5) -> np.ndarray:
    return base + (peak - base) * _cpu_stable(np.exp(-((_HOD - peak_hour) ** 2) / (2 * width ** 2)))


def _base(name: str, snapshots=SNAPSHOTS) -> pypsa.Network:
    n = pypsa.Network()
    n.name = name
    n.set_snapshots(snapshots.copy())  # never the caller's index object (see `_week`)
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = WEIGHT
    n.snapshot_weightings.loc[:, "stores"] = 1.0          # hours per snapshot (S0)
    return n


def _outage(n, component: str, name: str, rate: float, mttr_h: float) -> None:
    """Forced-outage rate (FOR basis) and MTTR on one asset."""
    df = getattr(n, component)
    for col, default in (("outage_rate_value", float("nan")),
                         ("mttr_hours", float("nan"))):
        if col not in df.columns:
            df[col] = default
    df.at[name, "outage_rate_value"] = rate
    df.at[name, "mttr_hours"] = mttr_h


def _assume(n, component: str, names, machine_class: str) -> None:
    """The good and bad case of a kind of machine on assets without failure data (``assumed_ranges.CLASSES``)."""
    df = getattr(n, component)
    if "outage_range" not in df.columns:
        df["outage_range"] = ""
    df["outage_range"] = df["outage_range"].fillna("")
    df.loc[[names] if isinstance(names, str) else list(names), "outage_range"] = machine_class


# ── The upstream grid's outage data, assumed (DC 01, DC01-OUTAGE-1) ─────────
#
# Generic public data for the transmission grid behind the data-centre PoC, so
# the reserve margin and the MC can judge the grid supply instead of refusing
# it as unpriceable. Source: CEER-ECRB 7th Benchmarking Report on the Quality
# of Electricity and Gas Supply (2022), Table 2-18, the one TSO-level SAIDI and
# SAIFI pair in the report (Slovenia, HV and EHV, excluding exceptional events,
# 2011-2018). They count interruptions on the TSO's network up to its delivery
# points, so the site's own PoC Link (``grid_import``, with its own outage
# data) is not in them and nothing is counted twice. The median year is used:
# one ice-storm year (2014, 3,678.61 min) puts the mean over a hundred times
# above the typical year.
_CEER_TSO_SAIDI_MIN = (2.11, 3.07, 6.35, 3678.61, 4.82, 1.67, 73.40, 0.99)
_CEER_TSO_SAIFI = (0.06, 0.19, 0.11, 0.25, 0.16, 0.05, 0.22, 0.04)
#: Median minutes per year without supply, and interruptions per year.
GRID_SUPPLY_SAIDI_MIN = float(np.median(_CEER_TSO_SAIDI_MIN))
GRID_SUPPLY_SAIFI = float(np.median(_CEER_TSO_SAIFI))
#: FOR = SAIDI / (60 * 8760); MTTR = SAIDI / (60 * SAIFI), in hours.
GRID_SUPPLY_FOR = round(GRID_SUPPLY_SAIDI_MIN / (60.0 * 8760.0), 9)
GRID_SUPPLY_MTTR_H = round(GRID_SUPPLY_SAIDI_MIN / (60.0 * GRID_SUPPLY_SAIFI), 4)
_GRID_SUPPLY_SOURCE = (
    "CEER-ECRB 7th Benchmarking Report on the Quality of Electricity and Gas "
    "Supply (2022), Table 2-18, TSO SAIDI and SAIFI excluding exceptional "
    "events, 2011-2018, median year")


#: DC chain 04 (GK A Q1): what the load-side battery role costs the hourly study.
BESS_ROLE_LEDGER_ROW = {
    "item": "load-side BESS", "value": "no hourly discharge credited",
    "source": "assumed",
    "note": "ride-through is sub-hourly; issue 07. The UPS and the smoothing battery are load-side: the "
            "hourly plan and the adequacy Monte Carlo give them no discharge until the smoothing "
            "schedule sets one. Ride-through comes from the UPS: the smoothing battery is grid-following "
            "and does not carry the island"}


#: LG-13a (LG13A-GRIDRATE): SAIDI/SAIFI are customer-weighted service indices.
_GRID_SUPPLY_PROXY_CAVEAT = (
    "This is a screening proxy from a service index, not a forced rate. SAIDI "
    "and SAIFI are customer-weighted, not one asset's forced-outage hours or "
    "repair times.")


def grid_supply_outage_ledger() -> list[dict]:
    """The two `assumed` rows for the grid supply's outage data."""
    def row(item, label, value, unit, field, how):
        return {"item": item, "label": label, "value": value, "unit": unit,
                "source": "assumed",
                "note": f"Assumed from generic public data, not this site's. {how}. "
                        f"Source: {_GRID_SUPPLY_SOURCE}. {_GRID_SUPPLY_PROXY_CAVEAT} "
                        "The PoC Link's own outage data "
                        "is separate and not in these figures.",
                "section": "connection", "panel": None, "component": "Generator",
                "entity": "grid_supply", "field": field}
    return [
        row("grid_supply_outage_rate", "Grid supply outage rate (screening proxy, not a forced rate)",
            GRID_SUPPLY_FOR, "p.u. (FOR)", "outage_rate_value",
            f"SAIDI {GRID_SUPPLY_SAIDI_MIN:g} min/yr / (60 x 8760)"),
        row("grid_supply_mttr", "Grid supply mean time to repair (screening proxy from a service index)",
            GRID_SUPPLY_MTTR_H, "h", "mttr_hours",
            f"SAIDI {GRID_SUPPLY_SAIDI_MIN:g} min/yr / (60 x SAIFI "
            f"{GRID_SUPPLY_SAIFI:g} per yr)"),
    ]


# ── The failure data of the site's own links (OUTAGE-DATA-1 to -3) ──────────
#
#: What stands for a grid connection without a record of its own (``assumed_ranges.CLASSES``): one transformer without a
#: spare and its breaker, or the breaker alone where the plant is connected at its own voltage (OUTAGE-DATA-4).
GRID_CONNECTION = "grid_connection"
GRID_CONNECTION_WITHOUT_TRANSFORMER = "grid_connection_without_transformer"
#: The hospital feeder's length (km). Assumed: the template has no drawing to read it from.
HOSPITAL_FEEDER_KM = 1.0


def site_transformer_range():
    """The data centre's transformer (80 MW, above 10 MVA) with no spare on site: its good and its bad case, those of
    the transformer in the grid connection (``assumed_ranges``)."""
    from services.adequacy.assumed_ranges import TRANSFORMER, Range

    return Range(*TRANSFORMER)


#: The feeder's bad case, as (failures a year, hours): cable per km and one termination
#: (``.scratch/assumed-ranges/other-lines.md``, chosen by GK A2).
_FEEDER_CABLE_BAD, _FEEDER_TERMINATION_BAD = (1 / 33.4, 168.0), (1 / 1130, 451.0)


def hospital_feeder_range(length_km: float = HOSPITAL_FEEDER_KM):
    """The hospital feeder, a buried cable and its two terminations: its good case from the balance-of-plant library
    and its bad case."""
    from services.adequacy.assumed_ranges import End, Range, together
    from services.adequacy.bop import cable_feeder

    per_year, hours = _FEEDER_CABLE_BAD
    end = End(*_FEEDER_TERMINATION_BAD)
    return Range(End(*cable_feeder(length_km)), together(End(per_year * length_km, hours), end, end))


def _enter_range(n, component: str, name: str, found) -> None:
    """Both cases typed on one asset, so that each of the four numbers can be edited."""
    from services.adequacy.assumed_ranges import BAD_COLS, GOOD_COLS, OWN

    _assume(n, component, name, OWN)
    df = getattr(n, component)
    for cols, end in ((GOOD_COLS, found.good), (BAD_COLS, found.bad)):
        for col, value in zip(cols, (end.failures_per_year, end.hours_to_repair)):
            if col not in df.columns:
                df[col] = float("nan")
            df.at[name, col] = round(value, 9)


def _link_range_row(link: str, name: str, mark: str, found, section: str, note: str) -> list[dict]:
    """The `assumed` ledger row of one link whose good and bad case are typed on it."""
    good, bad = (f"{e.failures_per_year * e.hours_to_repair:.1f}" for e in (found.good, found.bad))
    return [{"item": f"{link}_failure_data", "label": f"{name} failure data ({mark})",
             "value": f"out {good} h/yr in the good case, {bad} h/yr in the bad case", "unit": "", "source": "assumed",
             "note": note, "section": section, "panel": None, "component": "Link", "entity": link,
             "field": "outage_range"}]


def grid_connection_ledger(link: str = "grid_import", name: str = "Grid connection",
                           section: str = "connection", machine_class: str = GRID_CONNECTION) -> list[dict]:
    """The row that says what the grid connection's good and bad case assume."""
    from services.adequacy.assumed_ranges import CLASSES

    c = CLASSES[machine_class]
    good, bad = (f"{e.failures_per_year * e.hours_to_repair:.1f}" for e in (c.range.good, c.range.bad))
    return [{
        "item": f"{link}_failure_data", "label": f"{name} failure data (assumed)", "value": c.label, "unit": "",
        "source": "assumed", "section": section, "panel": None, "component": "Link", "entity": link,
        "field": "outage_range",
        "note": f"Out {good} h/yr in the good case and {bad} h/yr in the bad case. Good case: {c.good_source}. Bad case: "
                f"{c.bad_source}. {c.note} Ask the network operator for the connection's outage record."}]


#: What the simulation's weekly restart does to the staged campus's figure (GK A O2): measured on 4,000 and
#: 8,000 draws by emptying the store behind the transformer in weeks that begin with it out.
_FULL_STORE_NOTE = (
    " The simulation starts every modelled week with full batteries, even while the transformer is out. That does "
    "not change the result of the template as shipped, because the battery its plan builds behind the transformer is "
    "about 1 MW. If other years or loads build one large enough to carry the IT load, the figure would read about "
    "0.7 h/yr too low.")


def _site_transformer_ledger(template_id: str) -> list[dict]:
    from services.adequacy.assumed_ranges import CLASSES

    found = site_transformer_range()
    repair = found.good.hours_to_repair
    return _link_range_row(
        "site_transformer", "Site transformer", "survey averages, no spare", found, "assets",
        "Assumed for this site from surveys, not its own record. Good case: one failure in 65 years for a transformer "
        f"above 10 MVA, repaired in {repair:,.1f} h with no spare on site. The survey's range of 35 to 400 years gives "
        f"about 33.5 to 2.9 h/yr. The {repair:,.1f} h is the survey's estimate for work around the clock, not a measured "
        "time; replacing with a spare is estimated at 192 h. Source: 1979 IEEE survey, as reported in M.H.J. Bollen, TU "
        "Eindhoven report 93-E-276 (1993), Table 3, p. 7. Bad case: "
        f"{CLASSES[GRID_CONNECTION].bad_source.split(' Breaker of')[0].removeprefix('One transformer without a spare: ')}"
        + (_FULL_STORE_NOTE if template_id == "eh_datacenter_staged" else ""))


def _hospital_feeder_ledger() -> list[dict]:
    return _link_range_row(
        "hospital_feeder", "Hospital feeder", f"{HOSPITAL_FEEDER_KM:g} km of buried cable assumed",
        hospital_feeder_range(), "assets",
        f"Assumed from surveys, not its own record: {HOSPITAL_FEEDER_KM:g} km of buried cable and two terminations. Good "
        "case: one failure in 49.4 years per km, 95.5 h each, and one in 3,300 years per termination, 25 h. For another "
        "length: 1.93 h/yr per km, plus 0.02 h/yr for the terminations, so a goal of 3 h/yr is missed above about "
        "1.5 km. Bad case: one failure in 33.4 years per km, 168 h, and one in 1,130 years per termination, 451 h; for "
        "another length 5.03 h/yr per km, plus 0.80 h/yr, so 3 h/yr is missed above about 0.4 km. The feeder's breakers "
        "are not counted; each would add about 0.30 h/yr (MV switchgear). Sources, as reported in M.H.J. Bollen, TU "
        "Eindhoven report 93-E-276 (1993): IEEE Gold Book 1991 and 1972 IEEE survey for the cable, Tables 42 and 44, "
        "pp. 94 and 98; 1972 IEEE survey for the terminations, Table 46, p. 99.")


#: The templates' links to the grid with failure data: template → (link, its name, its section[, its class]).
_GRID_CONNECTION_LINKS = {
    **{tid: (("grid_import", "Grid connection", "connection"),) for tid in (
        "eh_datacenter", "eh_datacenter_staged", "eh_h2_hub", "eh_h2_hub_staged", "eh_ammonia_staged",
        "eh_concentrator_staged")},
    "eh_ipp_hybrid": (("grid_import", "Grid import", "connection", GRID_CONNECTION_WITHOUT_TRANSFORMER),
                      ("grid_export", "Grid export", "assets", GRID_CONNECTION_WITHOUT_TRANSFORMER)),
}


def outage_ledger(template_id: str) -> list[dict]:
    """The rows saying where the template's own links' failure data come from. ``template_meta`` adds them, so
    they are there for the example's years and for entered ones."""
    rows: list[dict] = []
    if template_id in ("eh_datacenter", "eh_datacenter_staged"):
        rows += _site_transformer_ledger(template_id)
    if template_id in ("eh_microgrid", "eh_microgrid_staged"):
        rows += _hospital_feeder_ledger()
    for link in _GRID_CONNECTION_LINKS.get(template_id, ()):
        rows += grid_connection_ledger(*link)
    return rows


def _tag_columns(n) -> None:
    """Typed EH tag columns (P14) with their defaults on every row."""
    n.buses["eh_poc"] = False
    n.buses["eh_critical"] = False
    n.buses["eh_sk_mva"] = float("nan")
    n.buses["eh_ibr_mva"] = float("nan")
    n.links["eh_role"] = ""


# ── Investment costs from the generic defaults pack (IC S3 seeds) ─────────
# Owner 2026-10-13: every candidate is priced from the pack through the asset
# schema (overnight parts; PyPSA or `derive.apply_parts` annuitises them at
# the pack's discount rate), never from an annualised literal.
TEMPLATE_PACK_VERSION = "2026-12-25"
#: What every template's finance block and solve take off its nominal 7 % (`with_inflation`).
INFLATION = 0.02


def _price(n, component: str, name: str, technology: str) -> None:
    """Price one candidate from the pack (`defaults_pack.pricing.price_from_pack`)."""
    from services.library.defaults_pack.pricing import price_from_pack

    price_from_pack(n, component, name, technology, version=TEMPLATE_PACK_VERSION, inflation=INFLATION)
    # DC 21 M1: the pack technology it was priced as, for the mix classifier
    # (`services.study_chain.mix.TECHNOLOGY`). Label only: no solve reads it.
    # The column starts blank, never NaN, so a row reads the same whichever
    # order the template added it in.
    df = getattr(n, component)
    if "eh_technology" not in df.columns:
        df["eh_technology"] = ""
    df.at[name, "eh_technology"] = technology


# ── Data Center Energy Hub (weak_flexible) ─────────────────────────────────


#: Grid carbon intensity of the supply (t CO2 per MWh el) by period. Assumed, not
#: sourced: a flat 0.35 t/MWh as the template always carried, declining across the
#: staged plan's periods; a period not listed reads ``DC_GRID_CO2_DEFAULT``.
DC_GRID_CO2_DEFAULT = 0.35
DC_GRID_CO2_T_PER_MWH = {2027: 0.35, 2030: 0.30, 2035: 0.22}
_GRID_CO2_ATTR = "eh_co2_t_per_mwh"


def _pack_efficiency(technology: str) -> float:
    """Electric efficiency of a fuel unit priced as ``technology``. The carrier's ``co2_emissions`` is per MWh of
    fuel, so a unit without one counts its CO2 as if it were 100 % efficient (E5-34)."""
    from services.library.defaults_pack.loader import load_defaults_pack

    return float(load_defaults_pack(TEMPLATE_PACK_VERSION).value(f"{technology}.investment.efficiency").value)


def genset_efficiency_row(technology: str) -> dict:
    """The ledger row for gensets, standing and new, at the pack's efficiency."""
    return {"item": "genset efficiency", "value": f"{_pack_efficiency(technology):.0%} of the fuel's energy",
            "source": "assumed",
            "note": f"defaults pack {TEMPLATE_PACK_VERSION}, {technology}: a new unit's figure, used for the units that "
                    "already stand too. It sets their fuel use and CO2, "
                    + ("and their running cost with the gas price" if technology == "gas-genset" else
                       "not their running cost, which is given per MWh of electricity")}


def _genset_efficiency(load_spec) -> float:
    """Electric efficiency of a gas genset = 1 / heat rate (MWh fuel per MWh el).
    The heat rate is the load spec's first genset entry, else the defaults pack's
    ``gas-genset.investment.efficiency`` (the row the candidates are priced from
    and the backup costing reads, ``services.adequacy.dc_backup``), else the
    ``GensetSpec`` default (assumed). The carrier's ``co2_emissions`` is per MWh
    of fuel, so t/MWh_el = intensity x heat rate; the marginal cost is the gas price
    at the same efficiency (``genset_marginal_cost``)."""
    from models.flex_archetypes import GensetSpec
    from services.adequacy.dc_backup import EFFICIENCY_KEY
    from services.library.defaults_pack.loader import load_defaults_pack

    gensets = getattr(load_spec, "gensets", None)
    if gensets:
        return 1.0 / gensets[0].heat_rate_mwh_fuel_per_mwh_el
    row = next((r for r in load_defaults_pack(TEMPLATE_PACK_VERSION).cost_values
                if r.key == EFFICIENCY_KEY), None)
    if row is not None and row.value:
        return float(row.value)
    return 1.0 / GensetSpec.model_fields["heat_rate_mwh_fuel_per_mwh_el"].default


# ── The committable CCGT candidate (DC study chain 02, owner decision DC-CHAIN-D4) ──

#: The pack technology the CCGT reads every row from (`ccgt.investment.*`).
CCGT_TECH = "ccgt"
#: One CCGT module, MW. Assumed: a small combined cycle for a campus of this size; the candidate is
#: built as 0 or 1 module (``p_nom_mod`` = ``p_nom_max``), so the size is a template input.
CCGT_UNIT_MW = 20.0
#: The gas price, EUR per MWh of fuel (lower heating value), of every gas unit. Assumed: the 165 EUR/MWh_el the
#: gensets were typed with, at the gas turbine's 0.41 they were priced as until pack 2026-12-25 (GAS-PRICE-ANCHOR-1).
GAS_PRICE_EUR_PER_MWH = 67.65


def genset_marginal_cost(load_spec=None) -> float:
    """The gas gensets' marginal cost, EUR/MWh_el: the gas price over the efficiency their CO2 is counted with
    (``_genset_efficiency``: the load spec's heat rate, else the pack's), plus the pack's variable O&M."""
    return round(GAS_PRICE_EUR_PER_MWH / _genset_efficiency(load_spec) + _genset_vom(), 4)


def _genset_vom() -> float:
    """The gas engine's variable O&M, EUR/MWh_el."""
    from services.library.defaults_pack.loader import load_defaults_pack

    return float(load_defaults_pack(TEMPLATE_PACK_VERSION).value("gas-genset.investment.vom").value)


def gas_price_row(load_spec=None, *, standing: bool = True, other_gas_units: bool = True) -> dict:
    """The ledger row that says where the gas price comes from and what the gensets run at. ``standing``: the site
    has existing gensets, whose efficiency is a new engine's unless the load spec types a heat rate.
    ``other_gas_units``: the template offers a gas turbine or a combined cycle too."""
    typed = bool(getattr(load_spec, "gensets", None))
    of = ("the heat rate you entered" if typed else
          f"the {100 * _genset_efficiency(load_spec):.0f} % efficiency of a new gas engine (defaults pack "
          f"{TEMPLATE_PACK_VERSION})")
    return {
        "item": "gas price",
        "value": f"{GAS_PRICE_EUR_PER_MWH:g} EUR/MWh of gas (lower heating value); the gensets run at "
                 f"{genset_marginal_cost(load_spec):.4g} EUR/MWh of electricity",
        "source": "assumed",
        # 1.11 = 1 / 0.9: "1 NCV = 0.9 GCV" for natural gas (OECD/IEA/Eurostat, Energy Statistics Manual,
        # Table A3.12, p. 183).
        "note": "Not a published price: it follows from the 165 EUR/MWh of electricity that these templates assumed "
                "before, at 41 % efficiency. To use your own contract price, divide it by the efficiency, add the "
                "upkeep and enter the result as each genset's marginal cost. If your bill is per MWh on the higher "
                "heating value, multiply the price by 1.11 first. The running cost here is this price at "
                f"{of}"
                + (", assumed for the existing gensets too" if standing and not typed else "")
                + f", plus {_genset_vom():.2f} EUR/MWh of variable upkeep."
                + (" An offered gas turbine or combined cycle does not carry its upkeep yet, so the gensets look "
                   "5 to 6 EUR/MWh too expensive beside it." if other_gas_units else "")}


#: Methane that a gas engine leaves unburnt, g per GJ of fuel (Danish Energy Agency, sheet 51, "CH4"; a gas turbine
#: has 1.7, sheet 52), and its warming as CO2 over 100 years (IPCC AR5). In no CO2 figure of the app.
GENSET_CH4_G_PER_GJ = 315.0
CH4_CO2_FACTOR = 28.0
GAS_CO2_T_PER_MWH = 0.20  # of fuel: the "gas" carrier's


def genset_methane_row(load_spec=None) -> dict:
    """The ledger row that says what the CO2 figures leave out for a gas engine."""
    fuel = 1.0 / _genset_efficiency(load_spec)
    methane = GENSET_CH4_G_PER_GJ * 3.6 * CH4_CO2_FACTOR / 1e3 * fuel
    co2 = 1e3 * GAS_CO2_T_PER_MWH * fuel
    return {
        "item": "methane of the gas gensets",
        "value": f"not counted: about {methane:.0f} kg of CO2-equivalent per MWh of electricity",
        "source": "assumed",
        "note": f"The CO2 figures count CO2 only: about {co2:.0f} kg per MWh of electricity for the gensets. A gas "
                "engine also lets some methane through unburnt, 315 g per GJ of fuel (Danish Energy Agency), counted "
                f"here as 28 times its weight in CO2. Together that is about {co2 + methane:.0f} kg; a gas turbine at "
                "41 % efficiency has about 488 kg."}


def _ccgt_row(param: str) -> float:
    from services.library.defaults_pack.loader import load_defaults_pack

    return float(load_defaults_pack(TEMPLATE_PACK_VERSION).value(f"{CCGT_TECH}.investment.{param}").value)


def ccgt_fuel_price() -> float:
    """EUR per MWh of gas: every gas unit's (``GAS_PRICE_EUR_PER_MWH``, assumed)."""
    return GAS_PRICE_EUR_PER_MWH


def ccgt_heat_rate() -> tuple[float, float]:
    """The two-segment heat rate (``fuel_curve_no_load``, ``fuel_curve_slope``) through the pack's full-load and
    minimum-stable-load efficiencies: fuel = no_load × p_nom_mod × on + slope × p. At full load (a + b) = 1/η_full;
    at min load m: a + b·m = m/η_min. So the CO2 per MWh_el is co2/η_full at full load and rises at part load."""
    m, eta_full, eta_min = _ccgt_row("min_load"), _ccgt_row("efficiency"), _ccgt_row("efficiency_min_load")
    slope = (1.0 / eta_full - m / eta_min) / (1.0 - m)
    return 1.0 / eta_full - slope, slope


def _add_ccgt(n, name: str, *, build_year: int | None = None) -> None:
    """One modular committable extendable CCGT on the MV bus: built as 0 or 1 module of ``CCGT_UNIT_MW``, with
    the pack's minimum stable load and start cost (EUR/MW × module, per start), and its fuel through the fuel
    curve (`services.fuel_curve`), so its cost and CO2 follow the two-segment heat rate.

    No ramp or start-up ramp limit is set (owner decision DC-CHAIN-D4-RAMP). PyPSA 1.1.2's
    ``define_ramp_limit_constraints``, with a plain extendable generator in the same component, drops a
    committable unit's status terms and uses another generator's p_nom (on this template the 4 MW rooftop PV,
    under the 8 MW minimum load), so with ramp rows set the unit is never built or started. The pack's
    15 %/min reaches full load within one 1 h snapshot; without a start-up ramp the start hour may run at full
    output, which is optimistic (a 0.5 h hot start caps it at about half). Follow-up: issue 53. The ramp and
    start times are ledger rows (`ccgt_ledger`).

    Off by default (`_ccgt_offered`). With it on, the CO2 limit goal is refused (the cap counts CO2 from the
    efficiency, not the fuel curve; `fuel_curve.co2_cap_refusal`), and the solve is mixed-integer, so it has
    no duals."""
    from services import fuel_curve

    no_load, slope = ccgt_heat_rate()
    kw = {"build_year": build_year} if build_year is not None else {}
    n.add("Generator", name, bus="dc_mv", carrier="gas", p_nom=0.0, p_nom_extendable=True,
          p_nom_mod=CCGT_UNIT_MW, p_nom_max=CCGT_UNIT_MW, committable=True,
          p_min_pu=_ccgt_row("min_load"), up_time_before=0,
          start_up_cost=_ccgt_row("start_cost") * CCGT_UNIT_MW,
          efficiency=_ccgt_row("efficiency"), **kw)
    gens = n.generators
    for col, val in ((fuel_curve.SLOPE, slope), (fuel_curve.NO_LOAD, no_load),
                     (fuel_curve.PRICE, ccgt_fuel_price())):
        if col not in gens.columns:
            gens[col] = np.nan
        gens.at[name, col] = val
    fuel_curve.apply(n, [name], stamp=False)
    _price(n, "generators", name, CCGT_TECH)
    _assume(n, "generators", name, "combined_cycle")


def _ccgt_offered(load_spec) -> bool:
    """Off by default (GK A on #2310): only ``ccgt_candidate=True`` offers it, so every default DC study keeps
    master's results and stays a linear solve (duals for the island study and the risk views)."""
    return getattr(load_spec, "ccgt_candidate", None) is True


def ccgt_ledger(entity: str = "ccgt_new") -> list[dict]:
    """The CCGT candidate's `assumed` rows (DC study chain 02; GK A C7): what the template chose, what the pack
    marks illustrative, and the rows the LP does not read, each with its reason."""
    no_load, slope = ccgt_heat_rate()
    pack = f"defaults pack {TEMPLATE_PACK_VERSION}"

    def row(item, label, value, unit, field, note):
        return {"item": item, "label": label, "value": value, "unit": unit, "source": "assumed",
                "note": f"assumed: {note}", "section": "assets", "panel": None, "component": "Generator",
                "entity": entity, "field": field}

    return [
        row("ccgt_unit_mw", "CCGT module size", CCGT_UNIT_MW, "MW", "p_nom_mod",
            "a small combined cycle for a campus of this size; the candidate is built as 0 or 1 module"),
        row("ccgt_fuel_price", "CCGT gas price", round(ccgt_fuel_price(), 4), "EUR/MWh fuel", "fuel_price",
            "the one gas price of every gas unit here, not a published one (see the gas price row). Enter your own "
            "contract price in this field"),
        row("ccgt_heat_rate", "CCGT two-segment heat rate", f"{no_load:.4f} + {slope:.4f}",
            "MWh fuel per MW on + per MWh", "fuel_curve_slope",
            f"no-load fuel per MW while on plus a slope, through the {pack} full-load efficiency and the "
            "efficiency at minimum stable load, so CO2 per MWh_el is co2/efficiency at full load and higher "
            "at part load"),
        row("ccgt_efficiency_min_load", "CCGT efficiency at minimum stable load",
            _ccgt_row("efficiency_min_load"), "p.u.", "fuel_curve_no_load",
            f"illustrative in the {pack}: the cited catalogue says only that efficiency is low at low load"),
        row("ccgt_start_cost", "CCGT start-up cost", _ccgt_row("start_cost") * CCGT_UNIT_MW, "EUR per start",
            "start_up_cost",
            f"illustrative in the {pack} ({_ccgt_row('start_cost'):g} EUR/MW per warm start x the module); "
            "the solve weights each start by the week's weighting"),
        row("ccgt_start_time_hot", "CCGT hot start-up time", _ccgt_row("start_time_hot"), "h", None,
            f"illustrative in the {pack}; not read by the LP: no start-up ramp is set (see the ramp row), so "
            "the start hour may run at full output, which is optimistic: a 0.5 h hot start caps the start "
            "hour at about half output"),
        row("ccgt_start_times_warm_cold", "CCGT warm / cold start-up times",
            f"{_ccgt_row('start_time_warm'):g} / {_ccgt_row('start_time_cold'):g}", "h", None,
            "pack data only: PyPSA has no state-dependent start (a start's cost and time do not depend on "
            "how long the unit was off), so every start is priced as a warm start"),
        row("ccgt_ramp", "CCGT ramp rate", _ccgt_row("ramp"), "p.u. per minute", None,
            "pack data only: no ramp or start-up ramp limit is set (owner decision DC-CHAIN-D4-RAMP). "
            "PyPSA 1.1.2's define_ramp_limit_constraints, with a plain extendable generator in the same "
            "component, drops a committable unit's status terms and takes another generator's p_nom (here the "
            "4 MW rooftop PV, under the 8 MW minimum load), so with ramp rows set the unit is never built or "
            "started. The pack's 15 %/min reaches full load within one 1 h snapshot (follow-up: issue 53)"),
        row("ccgt_vom", "CCGT variable O&M", _ccgt_row("vom"), "EUR/MWh", None,
            "pack data only: the fuel curve owns the marginal cost (slope x gas price), so the variable O&M "
            "(about 5 % of it) is left out of the dispatch cost. Only the gas gensets' cost includes theirs, so "
            "they look 5 to 6 EUR/MWh too expensive beside this unit"),
        row("ccgt_co2_goal", "CCGT under the CO2 limit goal", "refused", "status", None,
            "the CO2 cap counts a generator's CO2 from its efficiency, the CCGT's fuel from its fuel curve, so "
            "the goal with the CCGT on is refused before the solve (follow-up issue 54: the cap counts fuel-curve CO2)"),
        row("ccgt_unit_commitment", "CCGT unit commitment", "mixed-integer", "solve type", "committable",
            "a committable modular unit makes the solve a mixed-integer one, which has no duals: the island "
            "study shows its binding rows as not available rather than as none binding"),
    ]


# ── The committable simple-cycle gas turbine candidate (DC study chain 42, owner decision DC-CHAIN-SCGT) ──

#: The pack technology the simple-cycle gas turbine reads every row from (`scgt.investment.*`).
SCGT_TECH = "scgt"
#: One gas turbine module, MW. Assumed: an aeroderivative unit (the cited sheet's note A: 20-100 MW); built
#: as 0 or 1 module (``p_nom_mod`` = ``p_nom_max``), like the CCGT.
SCGT_UNIT_MW = 20.0
#: The template's snapshot length, h: the ramp and start-up ramp are per snapshot in PyPSA. The solve derives
#: them again from the network's own snapshot length (`committable_ramp.limits`), so a resample keeps them right.
_SNAPSHOT_H = 1.0


def _scgt_row(param: str) -> float:
    from services.library.defaults_pack.loader import load_defaults_pack

    return float(load_defaults_pack(TEMPLATE_PACK_VERSION).value(f"{SCGT_TECH}.investment.{param}").value)


def scgt_heat_rate() -> tuple[float, float]:
    """``(fuel_curve_no_load, fuel_curve_slope)`` through the pack's full-load and minimum-stable-load
    efficiencies, as `ccgt_heat_rate`: (a + b) = 1/η_full and a + b·m = m/η_min."""
    m, eta_full, eta_min = _scgt_row("min_load"), _scgt_row("efficiency"), _scgt_row("efficiency_min_load")
    slope = (1.0 / eta_full - m / eta_min) / (1.0 - m)
    return 1.0 / eta_full - slope, slope


def scgt_ramp(hours: float = _SNAPSHOT_H) -> tuple[float, float]:
    """``(ramp_limit_up/down, ramp_limit_start_up)`` per snapshot of ``hours`` (`committable_ramp.limits`): the
    pack's %/min over the snapshot's minutes, capped at 1, and the share of the start snapshot at output once
    the warm start is done (1 − start time / snapshot), at least the minimum stable load. Every start is a
    warm start (PyPSA has no state-dependent start)."""
    from services.solver.committable_ramp import limits

    return limits(_scgt_row("ramp"), _scgt_row("start_time_warm"), _scgt_row("min_load"), hours)


def _add_scgt(n, name: str, *, build_year: int | None = None) -> None:
    """One modular committable extendable simple-cycle gas turbine on the MV bus: 0 or 1 module of
    ``SCGT_UNIT_MW``, with the pack's minimum stable load, start cost (EUR/MW × module, per start), ramp and
    start-up ramp (`scgt_ramp` at 1 h; the per-minute ramp and the start-up time ride along as
    ``eh_ramp_pu_per_min`` and ``eh_start_time_h``, and `services.solver.committable_ramp` writes the rows with
    the status from the network's own snapshot length, since PyPSA 1.1.2 drops the status next to a plain
    extendable generator), and its fuel through the fuel curve
    at the CCGT's gas price. Off by default (`_scgt_offered`); with it on, the CO2 limit goal is refused and
    the solve is mixed-integer, as for the CCGT."""
    from services import fuel_curve
    from services.solver import committable_ramp

    no_load, slope = scgt_heat_rate()
    ramp, start = scgt_ramp()
    kw = {"build_year": build_year} if build_year is not None else {}
    n.add("Generator", name, bus="dc_mv", carrier="gas", p_nom=0.0, p_nom_extendable=True,
          p_nom_mod=SCGT_UNIT_MW, p_nom_max=SCGT_UNIT_MW, committable=True,
          p_min_pu=_scgt_row("min_load"), up_time_before=0,
          ramp_limit_up=ramp, ramp_limit_down=ramp, ramp_limit_start_up=start,
          start_up_cost=_scgt_row("start_cost") * SCGT_UNIT_MW,
          efficiency=_scgt_row("efficiency"), **kw)
    gens = n.generators
    for col, val in ((fuel_curve.SLOPE, slope), (fuel_curve.NO_LOAD, no_load),
                     (fuel_curve.PRICE, ccgt_fuel_price()),
                     (committable_ramp.RATE, _scgt_row("ramp")),
                     (committable_ramp.START_H, _scgt_row("start_time_warm"))):
        if col not in gens.columns:
            gens[col] = np.nan
        gens.at[name, col] = val
    fuel_curve.apply(n, [name], stamp=False)
    _price(n, "generators", name, SCGT_TECH)
    _assume(n, "generators", name, "gas_turbine")


def _scgt_offered(load_spec) -> bool:
    """Off by default, like the CCGT: only ``scgt_candidate=True`` offers it."""
    return getattr(load_spec, "scgt_candidate", None) is True


def scgt_ledger(entity: str = "scgt_new") -> list[dict]:
    """The simple-cycle gas turbine's `assumed` rows (DC study chain 42), as `ccgt_ledger`."""
    no_load, slope = scgt_heat_rate()
    ramp, start = scgt_ramp()
    pack = f"defaults pack {TEMPLATE_PACK_VERSION}"

    def row(item, label, value, unit, field, note):
        return {"item": item, "label": label, "value": value, "unit": unit, "source": "assumed",
                "note": f"assumed: {note}", "section": "assets", "panel": None, "component": "Generator",
                "entity": entity, "field": field}

    return [
        row("scgt_unit_mw", "Gas turbine (simple cycle) module size", SCGT_UNIT_MW, "MW", "p_nom_mod",
            "an aeroderivative unit (the cited sheet gives 20-100 MW for these); built as 0 or 1 module"),
        row("scgt_fuel_price", "Gas turbine (simple cycle) gas price", round(ccgt_fuel_price(), 4),
            "EUR/MWh fuel", "fuel_price", "the one gas price of every gas unit here, not a published one (see the gas "
            "price row). Enter your own contract price in this field"),
        row("scgt_heat_rate", "Gas turbine (simple cycle) two-segment heat rate", f"{no_load:.4f} + {slope:.4f}",
            "MWh fuel per MW on + per MWh", "fuel_curve_slope",
            f"through the {pack} full-load efficiency and the efficiency at minimum stable load"),
        row("scgt_min_load", "Gas turbine (simple cycle) minimum stable load", _scgt_row("min_load"), "p.u.",
            "p_min_pu",
            f"the {pack} central value from the cited sheet (20 %); its note I puts the minimum emissions-compliant "
            "load at about 50 %, so the row's range is 20-50 % and a site under emission limits should raise it"),
        row("scgt_start_cost", "Gas turbine (simple cycle) start-up cost", _scgt_row("start_cost") * SCGT_UNIT_MW,
            "EUR per start", "start_up_cost",
            f"the {pack} {_scgt_row('start_cost'):g} EUR/MW per start x the module: the cited sheet's 43 EUR/MW "
            "in 2015 EUR x 1.3358, technology-data's own 2015-2025 factor for this sheet; priced per module "
            "started and weighted by the week's weighting"),
        row("scgt_efficiency_min_load", "Gas turbine (simple cycle) efficiency at minimum stable load",
            _scgt_row("efficiency_min_load"), "p.u.", "fuel_curve_no_load",
            f"illustrative in the {pack}: the cited catalogue says only that part-load efficiency is about 15 % "
            "lower than at full load"),
        row("scgt_ramp", "Gas turbine (simple cycle) ramp limit per hour", ramp, "p.u. per snapshot",
            "ramp_limit_up",
            f"the {pack} {_scgt_row('ramp'):g} p.u./min over a 1 h snapshot, capped at 1: it does not bind "
            "between hours; the start-up ramp does"),
        row("scgt_start_up_ramp", "Gas turbine (simple cycle) start-up ramp", round(start, 4), "p.u. per snapshot",
            "ramp_limit_start_up",
            f"1 − the {pack} warm start-up time ({_scgt_row('start_time_warm') * 60:g} min) over the 1 h snapshot: "
            "no output while starting, full output after. Every start is a warm start: PyPSA has no "
            f"state-dependent start (the cold start, {_scgt_row('start_time_cold') * 60:g} min, is pack data only)"),
        row("scgt_vom", "Gas turbine (simple cycle) variable O&M", _scgt_row("vom"), "EUR/MWh", None,
            "pack data only: the fuel curve owns the marginal cost (slope x gas price), as for the CCGT. Only "
            "the gas gensets' cost includes theirs, so they look 5 to 6 EUR/MWh too expensive beside this unit"),
        row("scgt_co2_goal", "Gas turbine (simple cycle) under the CO2 limit goal", "refused", "status", None,
            "the CO2 cap counts a generator's CO2 from its efficiency, this unit's fuel from its fuel curve, so the "
            "goal with it on is refused before the solve"),
        row("scgt_unit_commitment", "Gas turbine (simple cycle) unit commitment", "mixed-integer", "solve type",
            "committable", "a committable modular unit makes the solve a mixed-integer one, which has no duals"),
    ]


# ── The extendable fuel-cell candidate (DC study chain 03) ──

#: The fuel-cell kinds the candidate offers: the pack technology, the carrier it burns and the unit's name.
FUEL_CELLS = {
    "sofc": {"technology": "sofc", "carrier": "gas", "label": "Fuel cell (solid oxide, natural gas)"},
    "pem": {"technology": "pemfc", "carrier": "H2", "label": "Fuel cell (PEM, hydrogen)"},
}
#: The candidate's size cap, MW. Assumed: as the CCGT and gas-turbine modules, for a campus of this size.
FUEL_CELL_MAX_MW = 20.0
#: Delivered hydrogen, EUR per MWh of H2 (lower heating value). Assumed: about 5 EUR/kg at 33.3 kWh/kg; the
#: template has no hydrogen supply of its own.
DC_H2_PRICE_EUR_PER_MWH = 150.0


def _fuel_cell_kind(load_spec) -> str | None:
    """The offered kind (``"sofc"`` or ``"pem"``); None (the default) offers none, so every default DC study keeps
    master's results."""
    kind = getattr(load_spec, "fuel_cell_candidate", None)
    return kind if kind in FUEL_CELLS else None


def _fc_row(kind: str, param: str, part: str = "stack") -> float:
    from services.library.defaults_pack.loader import load_defaults_pack

    tech = FUEL_CELLS[kind]["technology"]
    return float(load_defaults_pack(TEMPLATE_PACK_VERSION).value(f"{tech}.{part}.{param}").value)


def fuel_cell_fuel_price(kind: str) -> float:
    """EUR per MWh of fuel: the CCGT's gas price for the SOFC (every gas unit burns gas at one price), the assumed
    delivered-hydrogen price for the PEM."""
    return ccgt_fuel_price() if FUEL_CELLS[kind]["carrier"] == "gas" else DC_H2_PRICE_EUR_PER_MWH


def _add_fuel_cell(n, name: str, kind: str, *, build_year: int | None = None) -> None:
    """One extendable fuel cell on the MV bus, up to ``FUEL_CELL_MAX_MW``: a linear unit (no unit commitment, no
    fuel curve), so the solve keeps its duals and the CO2 limit goal counts it from its efficiency. Its marginal
    cost is the fuel price over the pack's efficiency, and its CO2 follows the fuel: the SOFC burns ``gas``
    (the carrier's intensity over the efficiency per MWh_el), the PEM ``H2`` (none; the carrier catalogue's hydrogen).

    The efficiency is the pack's average over a stack's life, so the stack's efficiency loss is priced in the fuel
    (`fuel_cell_ledger`). The SOFC runs at no less than its minimum load whenever built (``p_min_pu``): its cold
    start takes about a day, so a hot SOFC is not cycled within the week. The PEM starts in seconds and has no
    floor; its lower efficiency at low load is a ledger row only. Priced from the pack as two investment parts
    (`pricing.COMPOSITE_TECHNOLOGIES`): the LP charges the stack's annuity over its own life, and the finance case
    (`part_lifetimes`) re-buys the stack on that life."""
    eta = _fc_row(kind, "efficiency")
    carrier = FUEL_CELLS[kind]["carrier"]
    if carrier not in n.carriers.index:
        if carrier != "H2":  # gas must carry its CO2 factor, so only the zero-carbon fuel is added here
            raise ValueError(f"fuel cell {kind}: carrier {carrier} is missing from the network")
        n.add("Carrier", carrier, co2_emissions=0.0)
    kw = {"build_year": build_year} if build_year is not None else {}
    n.add("Generator", name, bus="dc_mv", carrier=carrier, p_nom=0.0, p_nom_extendable=True,
          p_nom_max=FUEL_CELL_MAX_MW, efficiency=eta, marginal_cost=fuel_cell_fuel_price(kind) / eta,
          p_min_pu=_fc_row(kind, "min_load") if kind == "sofc" else 0.0, **kw)
    _price(n, "generators", name, FUEL_CELLS[kind]["technology"])
    _assume(n, "generators", name, "fuel_cell")


def fuel_cell_ledger(kind: str, entity: str = "fuel_cell_new") -> list[dict]:
    """The fuel cell's `assumed` rows (DC study chain 03), as `ccgt_ledger`."""
    pack = f"defaults pack {TEMPLATE_PACK_VERSION}"
    label = FUEL_CELLS[kind]["label"]
    eta = _fc_row(kind, "efficiency")

    def row(item, name, value, unit, field, note):
        return {"item": f"fuel_cell_{item}", "label": f"{label} {name}", "value": value, "unit": unit,
                "source": "assumed", "note": f"assumed: {note}", "section": "assets", "panel": None,
                "component": "Generator", "entity": entity, "field": field}

    fuel = ("the CCGT's gas price, so every gas unit burns gas at one price" if kind == "sofc" else
            "delivered hydrogen at about 5 EUR/kg (33.3 kWh/kg, lower heating value); the template has no "
            "hydrogen supply of its own")
    rows = [
        row("max_mw", "size cap", FUEL_CELL_MAX_MW, "MW", "p_nom_max",
            "as the CCGT and gas-turbine modules; built anywhere from 0 to the cap (modules of well under 1 MW)"),
        row("fuel_price", "fuel price", round(fuel_cell_fuel_price(kind), 4), "EUR/MWh fuel", "marginal_cost", fuel),
        row("stack_share", "stack share of the overnight cost",
            round(_fc_row(kind, "overnight") / (_fc_row(kind, "overnight") + _fc_row(kind, "overnight", "bop")), 4),
            "p.u.", "inv_stack_overnight",
            f"illustrative in the {pack}: the cited catalogue states the plant's investment, not the stack's"),
        row("stack_life", "stack life", _fc_row(kind, "lifetime"), "years", "inv_stack_lifetime",
            f"illustrative in the {pack} (about 40,000 operating hours at a data centre's capacity factor); the LP "
            "charges the stack's annuity over this life and the finance case re-buys the stack on it, the "
            f"balance of plant on the plant's {_fc_row(kind, 'lifetime', 'bop'):g} years"),
        row("failure_data", "failure data", "good and bad case of a fuel cell", "", "outage_range",
            "the cited sheets give no failure data for a site plant; the asset card shows both cases with their sources"),
    ]
    if kind == "sofc":
        loss = _fc_row(kind, "efficiency_degradation")
        rows += [
            row("efficiency_degradation", "efficiency over a stack's life",
                f"{eta + loss / 2:.2f} new, {eta - loss / 2:.2f} at end of life", "p.u.", "efficiency",
                f"the {pack} average {eta:g} is the LP's efficiency, so the stack's loss of {loss:g} over its life "
                "is priced in the fuel and the CO2; a new stack restores it. The output is not derated"),
            row("min_load", "minimum load", _fc_row(kind, "min_load"), "p.u.", "p_min_pu",
                f"must-run: the {pack} value from the cited sheet, applied in every hour whenever the unit is "
                "built (so the solve builds no more than the site load can absorb at that floor): its cold start-up "
                f"time is {_fc_row(kind, 'start_time_cold'):g} h, so it is not cycled within the week. Between "
                "the minimum and full load the efficiency is taken as flat"),
        ]
    else:
        rows += [
            row("part_load", "efficiency at minimum load", _fc_row(kind, "efficiency_min_load"), "p.u.", None,
                f"pack data only: the LP uses the full-load {eta:g} at every load (the unit is linear), which is "
                f"optimistic below about a third of full load; the minimum load ({_fc_row(kind, 'min_load'):g}) "
                "and the start-up time (seconds) do not bind in hourly snapshots"),
        ]
    return rows


def build_eh_datacenter(phases=None, load_spec=None, planning=None) -> pypsa.Network:
    """A 50 MW hyperscale campus behind a weak, capped grid connection.

    Critical IT sits on its own bus behind the site transformer (a near
    loss-free Link, so the P16 per-Load priority is exact); cooling and
    offices share the MV bus and are the non-critical demand. A UPS battery
    rides on the IT bus, a four-unit gas genset fleet on the MV bus.

    ``phases`` (a ``_DcPlan``) makes it the staged-growth campus
    (``_staged_datacenter``); None is the single-year template, unchanged.
    ``load_spec`` (a checked ``DataCentreLoadSpec``, ``dc_load_spec``) opts in
    to the AI-training profile; None keeps today's load bit for bit.
    ``planning`` (single-year, E1d) dates the week in its start year.
    """
    snaps = _week(planning)
    n = _base("Data Center Energy Hub", snaps)
    for c, co2 in (("AC", 0.0), ("gas", GAS_CO2_T_PER_MWH), ("solar", 0.0),
                   ("battery", 0.0), ("grid", 0.35)):
        n.add("Carrier", c, co2_emissions=co2)
    n.add("Bus", "grid", v_nom=132.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "dc_mv", v_nom=33.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "it_bus", v_nom=11.0, carrier="AC", x=0.0, y=0.0)

    # Wholesale supply beyond the PoC (not firm capacity of the hub).
    price = 70.0 + 40.0 * _cpu_stable(np.exp(-((_HOD - 19) ** 2) / 8.0))
    n.add("Generator", "grid_supply", bus="grid", carrier="grid",
          p_nom=500.0, marginal_cost=0.0)
    n.generators_t.marginal_cost = pd.DataFrame(
        {"grid_supply": price}, index=snaps)
    # The upstream grid can fail too (DC01-OUTAGE-1): generic, assumed data.
    _outage(n, "generators", "grid_supply", GRID_SUPPLY_FOR, GRID_SUPPLY_MTTR_H)

    # The weak connection: 40 MW is the physical rating, so the FMEA
    # worksheet (saved network) and the EH study (pack cap) see one system.
    n.add("Link", "grid_import", bus0="grid", bus1="dc_mv", p_nom=40.0,
          efficiency=0.995, carrier="AC")
    n.add("Link", "site_transformer", bus0="dc_mv", bus1="it_bus", p_nom=80.0,
          efficiency=0.99, carrier="AC")

    rng = np.random.default_rng(11)
    it = 36.0 + rng.normal(0.0, 0.6, HOURS)
    n.add("Load", "it_load", bus="it_bus", carrier="AC")
    n.add("Load", "cooling", bus="dc_mv", carrier="AC")
    n.add("Load", "offices", bus="dc_mv", carrier="AC")
    n.loads_t.p_set = pd.DataFrame({
        "it_load": it,
        "cooling": _day_shape(8.0, 14.0),
        "offices": _day_shape(0.4, 1.6, peak_hour=12.0, width=3.0),
    }, index=snaps)

    for i in range(1, 5):
        g = f"genset_{i}"
        n.add("Generator", g, bus="dc_mv", carrier="gas", p_nom=10.0,
              marginal_cost=genset_marginal_cost(load_spec), efficiency=_genset_efficiency(load_spec))
        _assume(n, "generators", g, "gas_engine")
    n.add("Generator", "rooftop_pv", bus="dc_mv", carrier="solar", p_nom=4.0,
          marginal_cost=0.0)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"rooftop_pv": _solar()}, index=snaps)
    _assume(n, "generators", "rooftop_pv", "solar_park")
    # The UPS carries the IT load it protects (about 36 MW) for a realistic
    # 15 minutes: 40 MW / 10 MWh, enough for the island plan's 600 s bridge
    # (owner decision, plan 2026-10-07 campus island, S0).
    n.add("StorageUnit", "ups_battery", bus="it_bus", carrier="battery",
          p_nom=40.0, max_hours=0.25, efficiency_store=0.95,
          efficiency_dispatch=0.95, cyclic_state_of_charge=True)

    # Candidates the ENS-capped expansion may build, priced from the pack.
    n.add("Generator", "genset_new", bus="dc_mv", carrier="gas", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=40.0, marginal_cost=genset_marginal_cost(load_spec),
          efficiency=_genset_efficiency(load_spec))
    _price(n, "generators", "genset_new", "gas-genset")
    _assume(n, "generators", "genset_new", "gas_engine")
    if _ccgt_offered(load_spec):
        _add_ccgt(n, "ccgt_new")
    if _scgt_offered(load_spec):
        _add_scgt(n, "scgt_new")
    if _fuel_cell_kind(load_spec):
        _add_fuel_cell(n, "fuel_cell_new", _fuel_cell_kind(load_spec))
    n.add("StorageUnit", "bess_new", bus="it_bus", carrier="battery",
          p_nom=0.0, p_nom_extendable=True, p_nom_max=30.0, max_hours=4.0,
          efficiency_store=0.95, efficiency_dispatch=0.95,
          cyclic_state_of_charge=True)
    _price(n, "storage_units", "bess_new", "battery")
    # The load-side candidate (DC chain 04): it smooths the IT load at the PoC, so
    # it follows the smoothing schedule and holds no operating reserve
    # (`services.solver.bess_roles`). Same pack price and efficiencies as the
    # generation-side unit; an hour of storage, sized by the smoothing stage.
    n.add("StorageUnit", "bess_smoothing_new", bus="it_bus", carrier="battery",
          p_nom=0.0, p_nom_extendable=True, p_nom_max=30.0, max_hours=1.0,
          efficiency_store=0.95, efficiency_dispatch=0.95,
          cyclic_state_of_charge=True)
    _price(n, "storage_units", "bess_smoothing_new", "battery")
    _assume(n, "storage_units", ["ups_battery", "bess_new", "bess_smoothing_new"], "battery")

    _tag_columns(n)
    # Battery roles (DC chain 04): the UPS rides through outages and the
    # smoothing unit smooths the load (load-side); the new BESS shifts energy
    # and holds reserve (generation-side).
    n.storage_units["eh_bess_role"] = ""
    n.storage_units.loc[["ups_battery", "bess_smoothing_new"], "eh_bess_role"] = "load_side"
    n.storage_units.at["bess_new", "eh_bess_role"] = "generation_side"
    # The battery the sizing counts against the load swing and flicker (E6-18). Never the UPS: it is load side too,
    # but its energy is for ride-through.
    n.storage_units["smoothing_tier"] = 0.0
    n.storage_units.at["bess_smoothing_new", "smoothing_tier"] = 1.0
    n.buses.at["grid", "eh_poc"] = True
    # SCR gate input at the PoC: a 250 MVA fault level. The inverter-based
    # capacity is not stated: the SCR gate derives it from the converter-coupled
    # assets (PV, the BESS and any backup strings), so added strings lower the
    # SCR (DC grid-readiness walkthrough 05). Under a set power architecture the
    # UPS and the critical bus sit behind it and are left out. The connection is
    # CAPACITY-weak (40 MW), not SCR-weak.
    n.buses.at["grid", "eh_sk_mva"] = 250.0
    n.buses.at["dc_mv", "eh_sk_mva"] = 220.0
    n.buses.at["it_bus", "eh_critical"] = True
    n.links.at["grid_import", "eh_role"] = "grid_import"
    # The import is firm only with its own outage data (decision 6 / Q7).
    _assume(n, "links", "grid_import", GRID_CONNECTION)
    # Site transformer failure islands the IT bus onto its UPS: a Class-B
    # mode fmea_top should rank.
    _enter_range(n, "links", "site_transformer", site_transformer_range())
    if phases is not None:
        n = _staged_datacenter(n, phases, load_spec)
        _dc_backup(n, "eh_datacenter_staged", load_spec, phases.planning)
        return n
    if load_spec is not None:
        apply_dc_profile_to_network(n, "eh_datacenter", load_spec, planning)
        _dc_backup(n, "eh_datacenter", load_spec, planning)
    # The campus as it stands is in service and sunk, as the staged campus's
    # first period and the single-year H2 hub (WALK-IMPROVE-1 b): a typed
    # overnight cost of 0 is an established 0, so the investment case has its
    # capex (the candidates). None is extendable; the PoC meter stays untyped.
    for frame in ("generators", "storage_units", "links"):
        df = getattr(n, frame)
        rows = [a for a in DC_EXISTING if a in df.index]
        df.loc[rows, ["overnight_cost", "discount_rate"]] = [0.0, 0.07]
    return n


def _dc_backup(n, template_id: str, load_spec, planning: Planning | None):
    """Edit the built campus to ``load_spec.backup``'s mode (DC 03) and
    return ``(island sidecar, sizing)``; the genset mode (the default)
    leaves ``n`` as built. The strings are sized on the campus's hourly
    critical load against its firm gensets, over the planning horizon
    (``services.adequacy.dc_backup``)."""
    from services.adequacy import dc_backup
    from services.adequacy.site_peak import firm_genset_mw as firm, named_load

    base = _base_island(template_id, planning)
    if load_spec is None or load_spec.backup.mode == "genset" or base is None:
        return base, None
    plan = planning or NATIVE_PLANNING[template_id]
    g, _ = firm(n, base, load_spec.redundancy)
    sizing = dc_backup.size_bess(named_load(n, dc_backup.critical_loads(base)), firm_genset_mw=g,
                                 backup=load_spec.backup, redundancy=load_spec.redundancy,
                                 years=plan.analysis_years)
    return dc_backup.apply_backup(n, base, sizing, load_spec.backup), sizing


# ── Planning years (E1; workspace reconciliation §3.3, owner Q3 = B) ─────────
#
# A staged example is built for the years a create body's ``planning`` enters:
# the start year and the later investment dates are the periods, the end year
# the horizon. Without dates the example's own spacing is shifted to the
# start year and a stage at or after the end year is dropped (owner decision
# E1-stages, 2026-10-21). Each period's years run to the next period, the
# last to the end year; the solve's ``auto_discount_periods`` derives the
# objective weights from them, so nothing here discounts. A growth value the
# example has no figure for in an entered year (IT MW, energized MW) is the
# example's value for the same stage, marked a placeholder in the metadata
# (``growth_inputs``) and the ledger, never interpolated.

#: The bounds of an entered year and the most periods (the generic site's).
PLANNING_YEAR_MIN, PLANNING_YEAR_MAX, PLANNING_MAX_PERIODS = 2025, 2060, 3
_PLANNING_KEYS = ("start_year", "end_year", "dates")


class PlanningError(ValueError):
    """A refused ``planning`` entry, naming its field (``planning.<key>``)."""

    def __init__(self, message: str, field: str):
        super().__init__(message)
        self.field = field


class Planning(NamedTuple):
    """Investment periods ``years`` (increasing) and the horizon ``end_year``.
    (A NamedTuple, not a dataclass: this file is loaded by path without a
    ``sys.modules`` entry, which a dataclass's annotation check needs.)"""

    years: tuple[int, ...]
    end_year: int

    @property
    def start_year(self) -> int:
        return self.years[0]

    @property
    def analysis_years(self) -> int:
        return self.end_year - self.start_year

    @property
    def period_years(self) -> dict[int, int]:
        """The years each period stands for: to the next, the last to the end year."""
        return {y: e - y for y, e in zip(self.years, (*self.years[1:], self.end_year))}


#: The single-year examples' horizon end: the staged templates' (E1d).
SINGLE_YEAR_HORIZON_END = 2045

#: The years each example is built for when no ``planning`` is entered.
NATIVE_PLANNING: dict[str, Planning] = {
    "eh_datacenter_staged": Planning((2027, 2030, 2035), 2045),
    **{tid: Planning((int(SNAPSHOTS[0].year),), SINGLE_YEAR_HORIZON_END)
       for tid in ("eh_datacenter", "eh_h2_hub", "eh_microgrid")},
}
#: The single-year examples (E1d): one period, the start year, which dates the
#: modelled week (or year); the end year is the horizon. True where the
#: example ships an investment case, which needs a later end year.
SINGLE_YEAR: dict[str, bool] = {"eh_datacenter": True, "eh_h2_hub": True,
                                "eh_microgrid": True}


def _week(planning: Planning | None = None) -> pd.DatetimeIndex:
    """The representative week: ``SNAPSHOTS``, or the same week (1 July on)
    in the entered start year of a single-year example (E1d)."""
    if planning is None or planning.start_year == SNAPSHOTS[0].year:
        # A copy: the builders index their frames by it, and a frame's index is named
        # in place downstream, which must never rename the module's index for every
        # later build (its exact fingerprint; CI shard order exposed it on #1874).
        return SNAPSHOTS.copy()
    return pd.date_range(f"{planning.start_year}-07-01", periods=HOURS, freq="h")


def _planning_year(raw: dict, key: str) -> int:
    field = f"planning.{key}"
    if key not in raw:
        raise PlanningError(f"{field}: required", field)
    y = raw[key]
    if isinstance(y, bool) or not isinstance(y, int) \
            or not PLANNING_YEAR_MIN <= y <= PLANNING_YEAR_MAX:
        raise PlanningError(f"{field}: a whole year from {PLANNING_YEAR_MIN} to "
                            f"{PLANNING_YEAR_MAX}, got {y!r}", field)
    return y


def planning_spec(template_id: str, raw) -> Planning:
    """The checked ``planning`` entry for an example, or ``PlanningError``."""
    if not isinstance(raw, dict):
        raise PlanningError("planning: must be an object {start_year, end_year, dates?}",
                            "planning")
    extra = sorted(set(raw) - set(_PLANNING_KEYS))
    if extra:
        raise PlanningError(f"planning.{extra[0]}: unknown key", f"planning.{extra[0]}")
    start, end = _planning_year(raw, "start_year"), _planning_year(raw, "end_year")
    if template_id in SINGLE_YEAR:
        return _single_year_planning(template_id, raw, start, end)
    if end == start:
        raise PlanningError("planning.end_year: one year is a single-period study; this is a "
                            "staged example, so use the single-year example or a later end year",
                            "planning.end_year")
    if end < start:
        raise PlanningError(f"planning.end_year: after the start year ({start}), got {end}",
                            "planning.end_year")
    native = NATIVE_PLANNING[template_id]
    if "dates" not in raw:
        years = tuple(start + y - native.start_year for y in native.years
                      if start + y - native.start_year < end)
        return Planning(years, end)
    dates = raw["dates"]
    if not isinstance(dates, list) or any(isinstance(d, bool) or not isinstance(d, int)
                                          for d in dates):
        raise PlanningError(f"planning.dates: a list of whole years, got {dates!r}",
                            "planning.dates")
    years = (start, *dates)
    if len(years) > PLANNING_MAX_PERIODS:
        raise PlanningError(f"planning.dates: at most {PLANNING_MAX_PERIODS} periods with the "
                            f"start year, got {list(years)}", "planning.dates")
    if list(years) != sorted(set(years)) or years[-1] >= end:
        raise PlanningError(f"planning.dates: increasing years after the start year ({start}) "
                            f"and before the end year ({end}), got {dates}", "planning.dates")
    return Planning(years, end)


def _single_year_planning(template_id: str, raw: dict, start: int, end: int) -> Planning:
    """A single-year example: no dates; the end year at or after the start
    year, after it where the example's investment case runs to it (E1d)."""
    if "dates" in raw:
        raise PlanningError("planning.dates: a single-year example has one period, the start "
                            "year; use its staged example for investment dates", "planning.dates")
    if SINGLE_YEAR[template_id] and end <= start:
        raise PlanningError(f"planning.end_year: the investment case runs from the start year "
                            f"to the end year, so it must be after the start year ({start}), "
                            f"got {end}. Enter an end year of {start + 1} or later",
                            "planning.end_year")
    if end < start:
        raise PlanningError(f"planning.end_year: the start year ({start}) or later, got {end}",
                            "planning.end_year")
    return Planning((start,), end)


def _is_native(template_id: str, planning: Planning | None) -> bool:
    return planning is None or planning == NATIVE_PLANNING[template_id]


def _by_stage(planning: Planning, native: Planning, values: dict[int, float]):
    """``[(year, value, set)]``: each entered period takes the example's value
    for the same stage; it is ``set`` only where the year is the example's."""
    out = []
    for i, y in enumerate(planning.years):
        ny = native.years[min(i, len(native.years) - 1)]
        out.append((y, values[ny], y == ny))
    return out


def _years_text(years) -> str:
    years = [str(y) for y in years]
    return years[0] if len(years) == 1 else f"{', '.join(years[:-1])} and {years[-1]}"


# ── Data Center Energy Hub, staged growth (E2E demo plan 2026-10-14, slice 8) ─
#
# The same campus planned from a projected load: three investment periods, the
# IT load ramping as the data halls are fitted out, and the utility energizing
# a 55 MW connection in steps. Everything else is the single-year template.
# Synthetic illustrative numbers, like the rest of this file.

#: The projected load: (period year, IT MW, PUE). Cooling scales with the IT
#: load (the single-year template's 8-14 MW profile is for 36 MW of IT).
DC_PHASES = ((2027, 12.0, 1.3), (2030, 24.0, 1.3), (2035, 36.0, 1.3))
#: The staged campus's PoC rating (MW): sized to its 2035 peak (about 52.5 MW
#: modelled), so the grid-only comparison of the investment case can run (owner
#: decision 2026-10-15). The single-year template keeps its weak 40 MW.
_DC_POC_MW = 55.0
#: The utility's energization schedule of the connection (assumed): the import
#: available in each period, in MW. 2027 is energized below that period's peak
#: (about 18.4 MW), so the early grid limit drives the first build and the
#: grid-only comparison sheds then (owner decision 2026-10-15).
DC_ENERGIZATION_MW = {2027: 15.0, 2030: _DC_POC_MW, 2035: _DC_POC_MW}
#: Years each period stands for (2027-29, 2030-34, 2035-44): the horizon ends in
#: 2045, before any candidate's pack lifetime (25 years) runs out.
DC_PERIOD_YEARS = {2027: 3, 2030: 5, 2035: 10}
_DC_IT_MW = 36.0                                   # the single-year template's IT load


class _DcPlan(NamedTuple):
    """The staged campus for one ``Planning``: per period (year, IT MW, PUE),
    the energized import (MW) and whether each growth value is the example's
    own (``set``) or its same-stage placeholder."""

    planning: Planning
    phases: tuple
    energization: dict
    it_set: dict
    energized_set: dict


def _dc_plan(planning: Planning | None = None) -> _DcPlan:
    native = NATIVE_PLANNING["eh_datacenter_staged"]
    p = planning or native
    it = _by_stage(p, native, {y: v for y, v, _pue in DC_PHASES})
    pue = _by_stage(p, native, {y: v for y, _it, v in DC_PHASES})
    en = _by_stage(p, native, DC_ENERGIZATION_MW)
    return _DcPlan(p, tuple((y, it_mw, pue_y)
                            for (y, it_mw, _set), (_year, pue_y, _pue_set) in zip(it, pue)),
                   {y: mw for y, mw, _set in en}, {y: is_set for y, _mw, is_set in it},
                   {y: is_set for y, _mw, is_set in en})

# ── The staged campus's commercial and finance inputs (slice D4) ────────────
# Inline only (no Library refs a fresh project would not have), so the
# investment case computes on a project made from the template. Synthetic
# illustrative numbers; the ledger in TEMPLATE_META says what each one is.

#: The existing campus, in service at the first period (overnight cost 0).
DC_EXISTING = ("genset_1", "genset_2", "genset_3", "genset_4", "rooftop_pv", "ups_battery",
               "site_transformer")
#: A synthetic network-use charge on the metered import (EUR/kWh), on top of
#: the wholesale price the grid supply carries.
DC_TARIFF: dict = {
    "id": "dc_network_tariff_synthetic",
    "name": "Synthetic network tariff (illustrative)",
    "jurisdiction": "DE",
    "valid_from": "2027-01-01",
    "items": [{"id": "network_energy", "kind": "energy", "unit": "per_kwh",
               "periods": [{"name": "day", "rate": 0.035, "start_hour": 8, "end_hour": 20},
                           {"name": "night", "rate": 0.020}]}],
}


def _dc_tariff(plan: _DcPlan) -> dict:
    """The tariff, valid from the first period."""
    return {**DC_TARIFF, "valid_from": f"{plan.planning.start_year}-01-01"}


def _dc_finance(plan: _DcPlan) -> dict:
    """The finance inputs over the planning horizon: close the year before the
    first period, every existing asset in service then, the case running to
    the end year (Σ of the periods' years, so the LP and the case count the
    same years)."""
    p = plan.planning
    return {
        "currency": "EUR", "currency_year": 2025, "price_basis": "nominal",
        "financial_close": f"{p.start_year - 1}-01-01",
        "cod_by_asset": {a: f"{p.start_year}-01-01" for a in DC_EXISTING},
        "capex_phasing": [1.0], "stage_capex_lead_years": 1, "contingency_share": 0.0,
        "escalation": {c: 0.02 for c in ("opex", "fuel", "tariff", "ppa", "export", "capex")},
        # Every owned generator and battery needs an entry (the engine never reads
        # a missing one as 0): PV 0.5 %/yr, the gensets and batteries none (the
        # batteries on the no-degradation basis, as the guided case). The CCGT
        # candidates' entries are added only where the toggle offers them
        # (``_with_ccgt_degradation``), so the default build is master's.
        "degradation_by_asset": {
            **{a: 0.0 for a in DC_EXISTING if a not in ("rooftop_pv", "site_transformer")},
            "rooftop_pv": 0.005,
            **{f"{k}_new_{y}": 0.0 for y in p.years for k in ("genset", "bess")}},
        "analysis_years": p.analysis_years,                         # 2027-2044 natively
        "annualise": False,                                         # each period weighs 8,760 h
        "tax_losses": "offset_other_income", "financing_fee_tax": "not_deducted",
        "replacement_rule": "part_lifetimes",
        "terminal_value": {"method": "remaining_life_annuity"},
        "wacc_nominal": 0.07, "cost_of_equity": 0.07, "inflation": INFLATION,
    }


DC_FINANCE: dict = _dc_finance(_dc_plan())


def _staged_datacenter(n: pypsa.Network, plan: _DcPlan, load_spec=None) -> pypsa.Network:
    """The single-year campus as a plan over ``plan``'s periods: the week
    repeated in each period, the load scaled to its phases, the import capped
    per period by its energization (an absolute MW schedule on the
    ``_DC_POC_MW`` link), and the two expansion candidates replaced by one
    candidate per period with that period as its ``build_year`` (explicit
    rows, not vintage bounds, so the finance adapter sees each stage)."""
    phases = plan.phases
    years = [int(y) for y, _it, _pue in phases]
    period_years = plan.planning.period_years
    flat = {
        ("generators_t", "p_max_pu"): n.generators_t.p_max_pu.copy(),
        ("generators_t", "marginal_cost"): n.generators_t.marginal_cost.copy(),
        ("loads_t", "p_set"): n.loads_t.p_set.copy(),
    }
    snaps = pd.MultiIndex.from_product([years, SNAPSHOTS], names=["period", "timestep"])
    n.set_snapshots(snaps)
    n.investment_periods = years
    n.snapshot_weightings.loc[:, ["objective", "generators"]] = WEIGHT
    n.snapshot_weightings.loc[:, "stores"] = 1.0                    # hours per snapshot (S0)
    n.investment_period_weightings["years"] = [float(period_years[y]) for y in years]
    n.investment_period_weightings["objective"] = [float(period_years[y]) for y in years]
    snaps = n.snapshots                                 # PyPSA's own index (names and all)
    for (frame, attr), df in flat.items():
        tiled = pd.DataFrame(np.tile(df.to_numpy(), (len(years), 1)), index=snaps, columns=df.columns)
        getattr(n, frame)[attr] = tiled
    p_set = n.loads_t.p_set
    if load_spec is None:
        for y, it_mw, _pue in phases:
            scale = it_mw / _DC_IT_MW
            for load in ("it_load", "cooling"):
                p_set.loc[y, load] = (p_set.loc[y, load] * scale).to_numpy()
    else:
        apply_dc_profile_to_network(n, "eh_datacenter_staged", load_spec, plan.planning)
    # The energization schedule in MW (`services.adequacy.energization`): a
    # solve turns it into p_max_pu = min(own, E / p_nom), so a lever or an
    # overlay that rewrites p_nom composes as min(E, cap) instead of
    # rescaling a stored fraction (gatekeeper review of #266).
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {"grid_import": np.repeat([plan.energization[y] for y in years], len(SNAPSHOTS))},
        index=snaps)
    n.generators_t[_GRID_CO2_ATTR] = pd.DataFrame(
        {"grid_supply": np.repeat(
            [DC_GRID_CO2_T_PER_MWH.get(y, DC_GRID_CO2_DEFAULT) for y in years], len(SNAPSHOTS))},
        index=snaps)
    n.remove("Generator", [g for g in ("genset_new", "ccgt_new", "scgt_new", "fuel_cell_new") if g in n.generators.index])
    # The staged plan builds generation-side BESS per period (below); the
    # load-side smoothing candidate is one unit, buildable from the first period.
    n.remove("StorageUnit", "bess_new")
    n.storage_units.at["bess_smoothing_new", "build_year"] = years[0]
    n.links.at["grid_import", "p_nom"] = _DC_POC_MW
    # The investment case's counterfactual bill is the served load at the
    # meter (`finance_case._lossy_poc`): with a lossy PoC chain it is not the
    # metered import, and the case is refused. Losses are not modelled in the
    # staged plan (the ledger says so); the single-year template keeps them.
    n.links.loc[["grid_import", "site_transformer"], "efficiency"] = 1.0
    # The existing campus is in service at the first period: a typed
    # overnight cost of 0 is an established 0 (no capex, never a cost
    # back-calculated from capital_cost). The PoC meter link stays untyped:
    # it is not an investment.
    for frame in ("generators", "storage_units", "links"):
        df = getattr(n, frame)
        rows = [a for a in DC_EXISTING if a in df.index]
        # PyPSA annuitises a typed overnight cost and needs the rate to (the
        # template's 7 %; 0 × anything is 0, so the LP is unchanged).
        df.loc[rows, ["overnight_cost", "discount_rate"]] = [0.0, 0.07]
    for y in years:
        g, b = f"genset_new_{y}", f"bess_new_{y}"
        n.add("Generator", g, bus="dc_mv", carrier="gas", p_nom=0.0, p_nom_extendable=True,
              p_nom_max=40.0, marginal_cost=genset_marginal_cost(load_spec), build_year=y,
              efficiency=_genset_efficiency(load_spec))
        _price(n, "generators", g, "gas-genset")
        _assume(n, "generators", g, "gas_engine")
        if _ccgt_offered(load_spec):
            _add_ccgt(n, f"ccgt_new_{y}", build_year=y)
        if _scgt_offered(load_spec):
            _add_scgt(n, f"scgt_new_{y}", build_year=y)
        if _fuel_cell_kind(load_spec):
            _add_fuel_cell(n, f"fuel_cell_new_{y}", _fuel_cell_kind(load_spec), build_year=y)
        n.add("StorageUnit", b, bus="it_bus", carrier="battery", p_nom=0.0, p_nom_extendable=True,
              p_nom_max=30.0, max_hours=4.0, efficiency_store=0.95, efficiency_dispatch=0.95,
              cyclic_state_of_charge=True, build_year=y)
        _price(n, "storage_units", b, "battery")
        _assume(n, "storage_units", b, "battery")
        n.storage_units.at[b, "eh_bess_role"] = "generation_side"
    # Storage cycles within each period: each period's week stands for 3-10
    # years, so no state of charge is carried into the next period
    # (gatekeeper review of #304; the same rule as eh_site.stage_network).
    n.storage_units["cyclic_state_of_charge"] = True
    n.storage_units["cyclic_state_of_charge_per_period"] = True
    n.name = "Data Center Energy Hub (staged growth)"
    return n


def build_eh_datacenter_staged(load_spec=None, planning: Planning | None = None) -> pypsa.Network:
    """The staged campus for ``planning`` (None: the example's 2027 / 2030 /
    2035 to 2045)."""
    return build_eh_datacenter(phases=_dc_plan(planning), load_spec=load_spec)


# ── The AI-training load profile, opt-in (DC grid readiness 01) ─────────────
#
# A project created with a ``dc_load`` body replaces the data center's IT and
# cooling profiles with `services.dc_load_profile`'s facility load: the
# critical share on it_load (the critical it_bus), the rest on cooling.
# Offices are kept. Without the body the template is unchanged.

def _dc_timezone(template_id: str) -> str | None:
    """The template's ``commercial.timezone`` (the staged campus: UTC), so its
    naive snapshots are UTC mapped on that zone's clock; None (the single-year
    template has no commercial block) means the site clock, assumed."""
    commercial = solver_config(template_id).get("commercial") or {}
    return commercial.get("timezone") or None


def dc_load_preset(template_id: str, planning: Planning | None = None) -> dict:
    """The opt-in spec's defaults for ``template_id`` (all assumed): today's
    phases, PUE 1.3 at or below 20 °C plus 0.02 per K above, 75 % critical.
    The single-year campus's phase is in service from its week's year."""
    phases = ([{"cod": f"{y}-01-01", "it_mw": it} for y, it, _pue in DC_PHASES]
              if template_id == "eh_datacenter_staged"
              else [{"cod": f"{_week(planning)[0].year}-01-01", "it_mw": _DC_IT_MW}])
    # DC 27: the staged example's project starts at its financial close (the
    # time-to-power origin, `services.dc_time_to_power`); the single-year one states none.
    start = ({"project_start": _dc_finance(_dc_plan(planning))["financial_close"]}
             if template_id == "eh_datacenter_staged" else {})
    return {"phases": phases, "utilisation": "ai_training", "pue_at_design": 1.3,
            "pue_temperature_slope_per_k": 0.02, "redundancy": "N+1",
            "critical_share": 0.75, "curtailable_share": 0.0, **start}


def _single_year_phase(spec, planning: Planning | None = None):
    from services.dc_it_energy import phase_in_service

    return phase_in_service(spec, _week(planning)[0].date())


def apply_dc_profile_to_network(n, template_id: str, spec, planning: Planning | None = None) -> None:
    """Write the spec's facility load onto ``it_load`` and ``cooling`` of the
    whole network: the single-year campus from its one phase, the staged
    campus per period from the phase in service that year. The one writer:
    creation and a later update of the spec both call it."""
    tz = _dc_timezone(template_id)
    if template_id == "eh_datacenter_staged":
        from services.dc_it_energy import phase_in_service

        # One phase per period by COD year (dc_load_spec checks it); the
        # business case's IT energy reads the same rule (DC business case 03).
        runs = [(y, SNAPSHOTS, phase_in_service(spec, date(y, 12, 31)))
                for y in (int(y) for y in n.investment_periods)]
    else:
        runs = [(None, n.snapshots, _single_year_phase(spec, planning))]
    if spec.cooling is not None:
        _apply_cooling_plant(n, spec, runs, tz)
        return
    from services import dc_cooling_plant

    dc_cooling_plant.remove(n)
    for period, snapshots, phase in runs:
        _apply_dc_profile(n, spec, snapshots, phase.it_mw, timezone=tz, period=period)


def _apply_cooling_plant(n, spec, runs, tz) -> None:
    """DC 13: the cooling plant instead of the PUE share. Every period's series
    is built (and refused) before the network is touched; then ``it_load``
    carries the IT heat as electricity and ``cooling`` the plant's electricity
    (``dc_cooling_plant.apply``)."""
    from services import dc_cooling_plant as plant

    hours = n.snapshot_weightings["stores"]
    parts = []
    for period, snapshots, phase in runs:
        rows = slice(None) if period is None else period
        parts.append((rows, plant.phase_series(
            spec, plant.phase_index(spec, phase), snapshots, phase.it_mw, tz,
            store_hours=hours.loc[rows].to_numpy(), label="" if period is None else str(period))))
    plant.apply(n, spec, parts)


def _apply_dc_profile(n, spec, snapshots, it_mw: float, *, timezone, period=None) -> None:
    from services.dc_load_profile import hourly_profile

    facility = hourly_profile(spec, snapshots, it_mw, timezone=timezone)
    p_set = n.loads_t.p_set
    rows = slice(None) if period is None else period
    p_set.loc[rows, "it_load"] = spec.critical_share * facility
    p_set.loc[rows, "cooling"] = (1.0 - spec.critical_share) * facility


def _apply_ambient_source(merged: dict, raw: dict) -> None:
    """Fill the ambient fields the body does not state from the site latitude's
    climate zone, and record which it stated and where the rest came from.
    The latitude is checked here (a string or a boolean is refused, not coerced)."""
    from services.dc_load_profile import AMBIENT_FIELDS, DcLoadError, climate_preset

    lat = raw.get("site_latitude")
    if lat is not None:
        if (isinstance(lat, bool) or not isinstance(lat, (int, float))
                or not math.isfinite(lat) or not -90 <= lat <= 90):
            raise DcLoadError("dc_load.site_latitude: must be a number from -90 to 90",
                              "dc_load.site_latitude")
        merged["site_latitude"] = float(lat)
        for k, v in climate_preset(lat).items():
            if k != "zone" and k not in raw:
                merged[k] = v
    entered = [k for k in AMBIENT_FIELDS if k in raw]
    merged["ambient_entered"] = entered
    merged["ambient_source"] = ("entered" if len(entered) == len(AMBIENT_FIELDS)
                                else "site_location" if lat is not None else "default")


def _refuse_removed_genset_keys(raw: dict) -> None:
    """DC 05e: a new dc_load body names what the spec no longer takes (a stored spec that
    carries them still loads; only a write is refused, never silently dropped)."""
    from services.dc_load_profile import DcLoadError

    # ``workload_shift_window_h: null`` is how a stored spec dumps (kept so it hashes as before);
    # an edit sends the dump back, so only a value is a request for the removed field.
    for key in ("workload_shift_window_h", "legacy_gensets_dropped"):
        if raw.get(key) is not None:
            raise DcLoadError(f"dc_load.{key}: not a field of the data-centre spec; leave it out",
                              f"dc_load.{key}")
    gensets = raw.get("gensets")
    if isinstance(gensets, list):
        if len(gensets) > 1:
            raise DcLoadError("dc_load.gensets: at most one genset is modelled", "dc_load.gensets")
        for i, g in enumerate(gensets):
            for key in ("power_mw", "fuel_price_ref"):
                if isinstance(g, dict) and key in g:
                    raise DcLoadError(
                        f"dc_load.gensets.{i}.{key}: not a field of a genset (its size comes from "
                        "the template, its fuel price from the backup block); leave it out",
                        f"dc_load.gensets.{i}.{key}")


def dc_load_spec(template_id: str, raw: dict | None, planning: Planning | None = None):
    """The checked opt-in spec from a create body's ``dc_load`` (merged over
    ``dc_load_preset``), or ``DcLoadError`` naming the field. The staged
    campus needs one phase per period of ``planning`` (None: the example's)."""
    import pydantic

    from models.flex_archetypes import DataCentreLoadSpec
    from services.dc_load_profile import DcLoadError

    if not isinstance(raw, dict):
        raise DcLoadError("dc_load: must be an object", "dc_load")
    if "assumed" in raw:
        # te 20 S2, GK A P4: the server keeps which fields are the template's.
        raise DcLoadError("dc_load.assumed: set by the server, never sent; leave it out",
                          "dc_load.assumed")
    _refuse_removed_genset_keys(raw)
    merged = {**dc_load_preset(template_id, planning), **raw}
    _apply_ambient_source(merged, raw)
    merged.setdefault("ai_workload", None)
    if merged["ai_workload"] is None:
        merged["ai_workload"] = {}
    try:
        spec = DataCentreLoadSpec.model_validate(merged)
    except pydantic.ValidationError as exc:
        err = exc.errors()[0]
        field = ".".join(["dc_load", *(str(x) for x in err["loc"])])
        raise DcLoadError(f"{field}: {err['msg']}", field) from None
    if spec.critical_share <= 0:
        raise DcLoadError("dc_load.critical_share: must be > 0 (it_load is the critical load)",
                          "dc_load.critical_share")
    if spec.cooling is not None:
        from services.dc_cooling_plant import resolve

        # Every phase, built or not: a field conflict is refused by name (C13-1).
        for i in range(len(spec.phases)):
            resolve(spec, i)
    if spec.cooling is not None and spec.curtailable_share > 0:
        # DC 13, GK A C13-9: curtailment caps itself on the cooling load, which
        # with the plant on is the plant's electricity (heat ÷ efficiency);
        # curtailing the plant is not modelled.
        raise DcLoadError("dc_load.curtailable_share: curtailing cooling is not modelled with "
                          "the cooling plant on; set the curtailable share to 0 or turn the "
                          "plant off", "dc_load.curtailable_share")
    if "architecture" in spec.model_fields_set and spec.cooling is None:
        # DC 05, GK A C3: the stated PUE (this architecture's) must hold its own
        # conversion chain plus a non-negative overhead; PUE(T) is lowest at design.
        # With the cooling plant on (DC 13) the stated PUE is not read: PUE is the
        # plant's output, so a refusal here would name a field that does nothing.
        from services.dc_architecture import DcArchitectureError, chain, check_pue
        eta = chain(spec.architecture)["eta_to_rack"]
        try:
            check_pue([spec.pue_at_design], eta, field="dc_load.pue_at_design")
        except DcArchitectureError as exc:
            # The create form names its fields (dc_load.*), as its other refusals do; the
            # words are plain, and name only what the form's user can do (DC 22).
            # Rounded up, so the stated minimum itself builds.
            least = math.ceil(1.0 / eta * 1000) / 1000
            raise DcLoadError(
                f"{exc.field}: {spec.pue_at_design:g} is below what the architecture’s own "
                f"conversion losses need (at least {least:.3f}). Raise the PUE or pick "
                "another architecture.", exc.field) from None
    if template_id == "eh_datacenter_staged":
        expected = list(_dc_plan(planning).planning.years)
        got = [p.cod.year for p in spec.phases]
        if got != expected:
            raise DcLoadError(f"dc_load.phases: the staged template's periods are {expected}; "
                              f"one phase per period with that COD year is needed, got {got}",
                              "dc_load.phases")
    elif _single_year_phase(spec, planning) is None:
        raise DcLoadError(f"dc_load.phases: no phase is in service by the modelled week "
                          f"({_week(planning)[0].date()})", "dc_load.phases")
    n = _check_dc_peak(template_id, spec, planning)
    if spec.layout is not None:
        spec._layout_resolved = _resolve_layout(spec, n)
    return spec


#: The lumped loads a DC 14 layout splits: IT, non-IT and offices.
LAYOUT_SOURCES = ("it_load", "cooling", "offices")


def _resolve_layout(spec, n):
    """The DC 14 layout resolved against the built network's lumped load
    series (every period: the staged campus is sized at build-out, owner C5),
    or ``DcLoadError`` naming the field. A missing series is refused by name,
    never split as zero (GK A (47) S1-3)."""
    from services import dc_layout
    from services.dc_load_profile import DcLoadError, build_out_it_mw

    p_set = n.loads_t.p_set
    missing = [k for k in LAYOUT_SOURCES if k not in p_set.columns]
    if missing:
        raise DcLoadError(f"dc_load.layout: the template has no {', '.join(missing)} load "
                          "series to split", "dc_load.layout")
    try:
        return dc_layout.resolve(spec.layout, build_out_it_mw(spec),
                                 *(p_set[k].to_numpy() for k in LAYOUT_SOURCES))
    except dc_layout.DcLayoutError as exc:
        raise DcLoadError(str(exc), exc.field) from None


def firm_genset_mw(n, template_id: str) -> tuple[float, str]:
    """The committed genset fleet's firm MW and the rule that gave it: the
    island requirements' genset N+k (``genset_redundancy_n``) takes out the
    k largest units; without it the whole fleet counts
    (``services.adequacy.site_peak.firm_genset_mw`` on the template's sidecar)."""
    from services.adequacy.site_peak import firm_genset_mw as firm

    return firm(n, ISLAND_CONFIG.get(template_id, {"units": {}}))


def _check_dc_peak(template_id: str, spec, planning: Planning | None = None) -> pypsa.Network:
    """Each hour's modelled load must fit the energized import (after the
    PoC Link's efficiency) plus the committed fleet's firm genset MW; above that
    the plan could only shed (gatekeeper review of DC grid readiness 01).
    The one check the grid-readiness scorecard also reports
    (``services.adequacy.site_peak.peak_check``). Returns the network it built."""
    from services.adequacy.site_peak import describe
    from services.dc_load_profile import DcLoadError

    n, over = _peak_over(template_id, spec, planning)
    if not over:
        return n
    row = over[0]
    # The staged plan reuses one modelled week for every phase (walkthrough 02).
    week = " of the modelled week" if isinstance(n.snapshots, pd.MultiIndex) else ""
    words = (f"dc_load.phases: the {row['period']} peak is {row['load_mw']:.1f} MW (at "
             f"{row['binding_snapshot']}{week}), above {describe(row)}.")
    # One modelled year: its IT load is the form's one field (the staged plan's
    # phases are read-only there, so no number is searched).
    single = not week
    bess = spec.backup.mode == "bess"
    most = _search_fitting_it(template_id, spec, planning) if single and bess else None
    # Name another backup mode only where it builds (GK A review).
    alts = tuple(
        m for m in (("hybrid",) if single else ("hybrid", "genset"))
        if bess and _mode_builds(template_id, spec, m, planning)
    )
    raise DcLoadError(words + _peak_ways_out(spec, most, single=single, alts=alts),
                      "dc_load.phases")


def _search_fitting_it(template_id: str, spec, planning: Planning | None) -> float | None:
    """``_largest_fitting_it``, or None when the search raises: the refusal
    stands without its "at most N MW" way out, and the error is logged, never
    shown as the user's (GK A review)."""
    try:
        return _largest_fitting_it(template_id, spec, planning)
    except Exception:
        _log.warning("DC peak IT load search failed; not naming a number", exc_info=True)
        return None


def _mode_builds(template_id: str, spec, mode: str, planning: Planning | None) -> bool:
    """Whether ``spec`` with backup ``mode`` passes the same peak check. A probe
    that raises counts as "doesn't build": the mode is not named, and the
    error is logged, never shown as the user's (GK A review)."""
    try:
        return not _peak_over(template_id, _with_backup(spec, mode), planning)[1]
    except Exception:
        _log.warning("DC peak probe with %s backup failed; not naming it", mode,
                     exc_info=True)
        return False


def _with_backup(spec, mode: str):
    """``spec`` with another backup mode, the rest as entered."""
    return spec.model_copy(update={"backup": spec.backup.model_copy(update={"mode": mode})})


def _peak_over(template_id: str, spec, planning: Planning | None = None):
    """The built network and the periods whose peak is above the cap
    (``site_peak.peak_check``; an unset energization is unknown, never over)."""
    from services.adequacy.site_peak import peak_check, unset_periods

    if planning is None:
        n = BUILDERS[template_id](load_spec=spec)
    else:
        n = BUILDERS[template_id](load_spec=spec, planning=planning)
    unset = unset_periods(template_meta(template_id, planning, load_spec=spec))
    rows = peak_check(n, island_config(template_id, planning, load_spec=spec), unset=unset)
    return n, [r for r in rows if r["headroom_mw"] is not None and r["headroom_mw"] < -1e-9]


#: The New project form's backup mode words (frontend ``MODE_LABEL``).
_MODE_WORD = {"hybrid": "Hybrid", "genset": "Gensets"}

#: The New project form takes the IT load in decimals; the way out names it to this step (MW).
IT_STEP_MW = 0.1

#: The bisection's step cap: far above log2 of any IT load the form takes.
_BISECT_CAP = 64


def _largest_fitting_it(template_id: str, spec, planning) -> float:
    """The largest IT load, on the form's 0.1 MW step, whose peak fits: a bisection
    on the same check (GK A D1: the load is not exactly proportional to the IT
    load, so the linear IT × cap / load is no bound). 0 when none fits. The
    bracket is proven: 0 MW fits, and the current IT load is refused (GK A
    review), so ~9 builds of the network."""
    import math

    def fits(it_mw: float) -> bool:
        phase = spec.phases[0].model_copy(update={"it_mw": it_mw})
        return not _peak_over(template_id, spec.model_copy(update={"phases": [phase]}), planning)[1]

    it = float(spec.phases[0].it_mw)
    lo, hi = 0, int(math.ceil(it / IT_STEP_MW - 1e-9))  # lo fits (0 MW), hi refused
    # A bisection ends in ceil(log2(hi)) steps; the cap makes a regression
    # that stops shrinking the bracket fail fast instead of hanging (GK A review).
    for _ in range(_BISECT_CAP):
        if hi - lo <= 1:
            return round(lo * IT_STEP_MW, 1)
        mid = (lo + hi) // 2
        if fits(mid * IT_STEP_MW):
            lo = mid
        else:
            hi = mid
    raise RuntimeError(f"IT load search did not converge in {_BISECT_CAP} steps")


def _peak_ways_out(spec, most: float | None, *, single: bool,
                   alts: tuple[str, ...] = ()) -> str:
    """Why the peak is refused and each way out (DC grid-readiness walkthrough 01).
    ``most`` is the largest IT load that fits (``_largest_fitting_it``), searched for
    Battery backup only: with gensets the firm cap may move with the IT load, so no
    number is given (GK A D1). 0 says no IT load fits. ``alts`` are the other
    backup modes that build with the same spec: only those are named (GK A
    review: Hybrid is refused too at a high IT load)."""
    bess = spec.backup.mode == "bess"
    out = (" Battery strings carry outages only, so the normal peak must fit the import."
           if bess else "")
    ways = []
    if most is not None:
        if most > 0:
            ways.append(f"set IT load to at most {most:g} MW")
        else:
            out += " No IT load fits the energized import."
    named = [_MODE_WORD[m] for m in ("hybrid", "genset") if m in alts]
    if bess and named:
        ways.append(f"pick {' or '.join(named)} backup")
    ways.append("raise the connection after you create the project" if single
                else "change the build plan after you create the project")
    said = ways[0] if len(ways) == 1 else ", ".join(ways[:-1]) + ", or " + ways[-1]
    return f"{out} {said[0].upper()}{said[1:]}."


def dc_load_create(template_id: str, raw, planning: Planning | None = None):
    """``(spec, assumed)`` for a create body's ``dc_load``: the checked spec
    and the fields the body left to the template (te 20 S2). An omitted
    architecture is the declared default "ac", set, so an untouched create
    builds what the form's prefilled "ac" built (GK A 41, option C). A
    single-year phase without a COD is in service from the modelled week's year."""
    from services.dc_assumed import assumed_fields

    body = raw
    if isinstance(raw, dict) and "architecture" not in raw:
        body = {**raw, "architecture": "ac"}
    phases = body.get("phases") if isinstance(body, dict) else None
    if (template_id != "eh_datacenter_staged" and isinstance(phases, list) and len(phases) == 1
            and isinstance(phases[0], dict) and "cod" not in phases[0]):
        # The form sends the single-year IT load alone; its COD is the
        # modelled week's year, never a fixed one (GK A 41 D2).
        cod = dc_load_preset(template_id, planning)["phases"][0]["cod"]
        body = {**body, "phases": [{**phases[0], "cod": cod}]}
    spec = dc_load_spec(template_id, body, planning)
    return spec, assumed_fields(raw)


def dc_load_meta(template_id: str, spec, assumed: list[str] | None = None,
                 workload_stated: list[str] | None = None) -> dict:
    """The ``dc_load`` block a project created with the spec carries in its
    ``eh_template.json`` (spec, dynamic envelope, ledger, and at creation
    the ``assumed`` fields). A DC 14 layout passes through with its
    resolution from ``dc_load_spec``."""
    from services.dc_load_profile import meta_block

    block = meta_block(spec, _dc_timezone(template_id), spec._layout_resolved)
    if assumed is not None:
        block["assumed"] = list(assumed)
    if workload_stated is not None:
        block["user_set"] = list(workload_stated)  # DC COH 05a
    if spec.backup.mode != "genset":
        # The saved network carries the backup strings: the backup
        # assessment refuses it (DC-03, GK A Q1) and the card says so.
        block["network_backup_mode"] = spec.backup.mode
    return block


# ── Industrial Hydrogen Hub (strong_grid) ──────────────────────────────────


#: The single-year hub's existing rows; the rest are candidates.
H2_HUB_EXISTING = ("wind_farm", "solar_park", "site_battery", "electrolyser", "h2_storage")


def build_eh_h2_hub(load_spec=None, planning=None) -> pypsa.Network:
    """Grid-connected industrial site with wind, PV and an H₂ chain.

    Electrolyser → H₂ store → fuel cell carry the ``eh_role`` conversion
    roles (redundancy scenarios, multi-energy report); the process load is
    the critical demand and an H₂ offtake is the second energy carrier.
    ``planning`` (E1d) dates the week in its start year; ``load_spec`` is unused.
    """
    snaps = _week(planning)
    n = _base("Industrial Hydrogen Hub", snaps)
    for c, co2 in (("AC", 0.0), ("H2", 0.0), ("wind", 0.0), ("solar", 0.0),
                   ("grid", 0.35), ("electrolysis", 0.0), ("fuel cell", 0.0)):
        n.add("Carrier", c, co2_emissions=co2)
    n.add("Bus", "grid", v_nom=220.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "hub", v_nom=110.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "h2", carrier="H2", x=0.0, y=0.0)

    price = 60.0 + 35.0 * _cpu_stable(np.exp(-((_HOD - 18) ** 2) / 10.0))
    n.add("Generator", "grid_supply", bus="grid", carrier="grid",
          p_nom=1000.0, marginal_cost=0.0)
    n.generators_t.marginal_cost = pd.DataFrame(
        {"grid_supply": price}, index=snaps)
    n.add("Link", "grid_import", bus0="grid", bus1="hub", p_nom=200.0,
          efficiency=0.995, carrier="AC")

    n.add("Generator", "wind_farm", bus="hub", carrier="wind", p_nom=120.0,
          marginal_cost=0.0)
    n.add("Generator", "solar_park", bus="hub", carrier="solar", p_nom=80.0,
          marginal_cost=0.0)
    n.add("Generator", "wind_new", bus="hub", carrier="wind", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=300.0)
    _price(n, "generators", "wind_new", "onwind")
    n.add("Generator", "solar_new", bus="hub", carrier="solar", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=150.0)
    _price(n, "generators", "solar_new", "solar-utility")
    wind, sun = _wind(), _solar()
    n.generators_t.p_max_pu = pd.DataFrame(
        {"wind_farm": wind, "wind_new": wind,
         "solar_park": sun, "solar_new": sun}, index=snaps)

    n.add("Link", "electrolyser", bus0="hub", bus1="h2", p_nom=60.0,
          efficiency=0.68, carrier="electrolysis")
    n.add("Store", "h2_storage", bus="h2", carrier="H2", e_nom=2000.0,
          e_cyclic=True)
    # Extendable fuel cell: the H₂ chain is the hub's firm backup when the
    # grid connection is lost (DtC planning sizes it).
    n.add("Link", "fuel_cell", bus0="h2", bus1="hub", p_nom=10.0,
          p_nom_extendable=True, p_nom_min=10.0, p_nom_max=80.0,
          efficiency=0.50, carrier="fuel cell")
    _price(n, "links", "fuel_cell", "fuel-cell")
    n.add("Carrier", "battery", co2_emissions=0.0)
    n.add("StorageUnit", "site_battery", bus="hub", carrier="battery",
          p_nom=20.0, max_hours=2.0, efficiency_store=0.95,
          efficiency_dispatch=0.95, cyclic_state_of_charge=True)
    n.add("StorageUnit", "bess_new", bus="hub", carrier="battery", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=200.0, max_hours=6.0,
          efficiency_store=0.95, efficiency_dispatch=0.95,
          cyclic_state_of_charge=True)
    _price(n, "storage_units", "bess_new", "battery")

    n.add("Load", "process_load", bus="hub", carrier="AC")
    n.add("Load", "h2_offtake", bus="h2", carrier="H2", p_set=25.0)
    rng = np.random.default_rng(5)
    n.loads_t.p_set = pd.DataFrame(
        {"process_load": 40.0 + rng.normal(0.0, 1.5, HOURS)}, index=snaps)

    _tag_columns(n)
    n.buses.at["grid", "eh_poc"] = True
    n.buses.at["grid", "eh_sk_mva"] = 5000.0
    n.buses.at["hub", "eh_critical"] = True
    n.buses.at["hub", "eh_sk_mva"] = 900.0
    n.buses.at["hub", "eh_ibr_mva"] = 180.0
    n.links.at["grid_import", "eh_role"] = "grid_import"
    n.links.at["electrolyser", "eh_role"] = "electrolyser"
    n.links.at["fuel_cell", "eh_role"] = "fuel_cell"
    # Link outage data → Class-B contingencies for fmea_top.
    _assume(n, "links", "grid_import", GRID_CONNECTION)
    _assume(n, "links", "electrolyser", "electrolyser")
    _assume(n, "links", "fuel_cell", "fuel_cell")
    _assume(n, "stores", "h2_storage", "hydrogen_store")
    _assume(n, "generators", ["wind_farm", "wind_new"], "wind_farm")
    _assume(n, "generators", ["solar_park", "solar_new"], "solar_park")
    _assume(n, "storage_units", ["site_battery", "bess_new"], "battery")
    # The hub as it stands is in service and sunk, as the island's below:
    # the investment case's site today. None is extendable, so the LP is
    # unchanged; the fuel cell is a candidate (its 10 MW floor included).
    for frame in ("generators", "storage_units", "links", "stores"):
        df = getattr(n, frame)
        rows = [a for a in H2_HUB_EXISTING if a in df.index]
        df.loc[rows, ["overnight_cost", "discount_rate"]] = [0.0, 0.07]
        df.loc[rows, "lifetime"] = float("inf")
    return n


# ── Island Microgrid (off_grid) ─────────────────────────────────────────────

#: The existing island, in service from the first operating year (overnight
#: cost 0); the subsea tie is the PoC meter, not an investment.
MG_EXISTING = ("pv_plant", "wind_turbines", "diesel_1", "diesel_2", "diesel_3",
               "island_battery", "hospital_feeder")
MG_CANDIDATES = ("diesel_new", "bess_new")
#: The representative week is dated 2030 (SNAPSHOTS): the first operating
#: year. The case runs to the staged templates' 2045 horizon end.
MG_FIRST_YEAR = int(SNAPSHOTS[0].year)
MG_HORIZON_END = 2045
#: The staged microgrid's finance inputs (`eh_staged_hubs._mg_finance`) on
#: the plain network's names, one COD for every asset (a single period has
#: no stage). Synthetic illustrative numbers; the ledger says what each is.
def _mg_years(planning: Planning | None) -> tuple[int, int]:
    """(first operating year, horizon end) of the single-year microgrid."""
    return ((MG_FIRST_YEAR, MG_HORIZON_END) if planning is None
            else (planning.start_year, planning.end_year))


def _mg_finance(planning: Planning | None = None) -> dict:
    """``MG_FINANCE`` for an entered start and end year (E1d): close a year
    before the start, every COD the start, the case to the end year."""
    first, end = _mg_years(planning)
    return {
        "currency": "EUR", "currency_year": 2025, "price_basis": "nominal",
        "financial_close": f"{first - 1}-01-01",
        "cod_by_asset": {a: f"{first}-01-01" for a in (*MG_EXISTING, *MG_CANDIDATES)},
        "capex_phasing": [1.0], "stage_capex_lead_years": 1, "contingency_share": 0.0,
        "escalation": {c: 0.02 for c in ("opex", "fuel", "tariff", "ppa", "export", "capex")},
        # Every owned generator and battery: PV 0.5 %/yr, the rest none.
        "degradation_by_asset": {
            **{a: (0.005 if a == "pv_plant" else 0.0) for a in MG_EXISTING if a != "hospital_feeder"},
            **{a: 0.0 for a in MG_CANDIDATES}},
        "analysis_years": end - first,                                # 2030-2044 natively
        "annualise": False,                                           # the week weighs 8,760 h
        "tax_losses": "offset_other_income", "financing_fee_tax": "not_deducted",
        "replacement_rule": "part_lifetimes",
        "terminal_value": {"method": "remaining_life_annuity"},
        "wacc_nominal": 0.07, "cost_of_equity": 0.07, "inflation": INFLATION,
    }


MG_FINANCE: dict = _mg_finance()


def build_eh_microgrid(load_spec=None, planning=None) -> pypsa.Network:
    """A small island system that must run without its mainland tie.

    The ``off_grid`` pack islands the tagged tie Link; PV, wind, a battery
    and a diesel fleet (with outage data) must carry a critical hospital
    feeder and residential demand. The hospital sits behind a feeder Link
    (η = 0.98 ≥ 1/1.05, so the P16 per-Load priority stays exact).
    ``planning`` (E1d) dates the week in its start year; ``load_spec`` is unused.
    """
    snaps = _week(planning)
    n = _base("Island Microgrid", snaps)
    for c, co2 in (("AC", 0.0), ("solar", 0.0), ("wind", 0.0),
                   ("diesel", 0.27), ("battery", 0.0), ("grid", 0.35)):
        n.add("Carrier", c, co2_emissions=co2)
    n.add("Bus", "mainland", v_nom=33.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "island", v_nom=11.0, carrier="AC", x=0.0, y=0.0)
    n.add("Bus", "hospital", v_nom=11.0, carrier="AC", x=0.0, y=0.0)

    n.add("Generator", "mainland_supply", bus="mainland", carrier="grid",
          p_nom=100.0, marginal_cost=110.0)
    # Normally OPEN (p_max_pu = 0): the island runs on its own resources, so
    # the FMEA worksheet sweeps the same islanded system the off_grid study
    # assesses. Set p_max_pu = 1 to study tie-connected operation.
    n.add("Link", "subsea_tie", bus0="mainland", bus1="island", p_nom=20.0,
          p_max_pu=0.0, efficiency=0.97, carrier="AC")
    n.add("Link", "hospital_feeder", bus0="island", bus1="hospital",
          p_nom=10.0, efficiency=0.98, carrier="AC")

    n.add("Generator", "pv_plant", bus="island", carrier="solar", p_nom=12.0)
    n.add("Generator", "wind_turbines", bus="island", carrier="wind", p_nom=6.0)
    n.generators_t.p_max_pu = pd.DataFrame(
        {"pv_plant": _solar(), "wind_turbines": _wind(mean=0.33, seed=3)},
        index=snaps)
    for i in range(1, 4):
        g = f"diesel_{i}"
        n.add("Generator", g, bus="island", carrier="diesel", p_nom=3.0,
              marginal_cost=260.0, efficiency=_pack_efficiency("diesel-genset"))
        _assume(n, "generators", g, "diesel_engine")
    n.add("StorageUnit", "island_battery", bus="island", carrier="battery",
          p_nom=6.0, max_hours=4.0, efficiency_store=0.94,
          efficiency_dispatch=0.94, cyclic_state_of_charge=True)
    n.add("Generator", "diesel_new", bus="island", carrier="diesel", p_nom=0.0,
          p_nom_extendable=True, p_nom_max=12.0, marginal_cost=260.0,
          efficiency=_pack_efficiency("diesel-genset"))
    _price(n, "generators", "diesel_new", "diesel-genset")
    _assume(n, "generators", "diesel_new", "diesel_engine")
    n.add("StorageUnit", "bess_new", bus="island", carrier="battery",
          p_nom=0.0, p_nom_extendable=True, p_nom_max=15.0, max_hours=4.0,
          efficiency_store=0.94, efficiency_dispatch=0.94,
          cyclic_state_of_charge=True)
    _price(n, "storage_units", "bess_new", "battery")
    _assume(n, "generators", "pv_plant", "solar_park")
    _assume(n, "generators", "wind_turbines", "wind_farm")
    _assume(n, "storage_units", ["island_battery", "bess_new"], "battery")

    n.add("Load", "residential", bus="island", carrier="AC")
    n.add("Load", "hospital_load", bus="hospital", carrier="AC")
    n.loads_t.p_set = pd.DataFrame({
        "residential": _day_shape(3.5, 7.5, peak_hour=19.0, width=3.5),
        "hospital_load": 1.5 + 0.2 * _cpu_stable(np.sin(2 * np.pi * _HOD / 24.0)),
    }, index=snaps)

    _tag_columns(n)
    n.buses.at["mainland", "eh_poc"] = True
    n.buses.at["hospital", "eh_critical"] = True
    n.buses.at["island", "eh_sk_mva"] = 45.0
    n.buses.at["island", "eh_ibr_mva"] = 20.0
    n.links.at["subsea_tie", "eh_role"] = "grid_import"
    # Feeder outage data → a Class-B contingency for fmea_top once the tie
    # is islanded (the tie itself is closed by the pack).
    _enter_range(n, "links", "hospital_feeder", hospital_feeder_range())
    # The existing island is in service and sunk: a typed overnight cost of 0
    # is an established 0 for the investment case (no capex), and an infinite
    # lifetime keeps it active. Neither row is extendable and 0 annuitises to
    # 0, so the LP is unchanged; the staged copy sets the same values.
    for frame in ("generators", "storage_units", "links"):
        df = getattr(n, frame)
        rows = [a for a in MG_EXISTING if a in df.index]
        df.loc[rows, ["overnight_cost", "discount_rate"]] = [0.0, 0.07]
        df.loc[rows, "lifetime"] = float("inf")
    return n


# ── metadata + sidecars ─────────────────────────────────────────────────────

BUILDERS = {
    "eh_datacenter": build_eh_datacenter,
    "eh_datacenter_staged": build_eh_datacenter_staged,
    "eh_h2_hub": build_eh_h2_hub,
    "eh_microgrid": build_eh_microgrid,
}

# What the GUI preselects and the assistant recommends for each template.
# ``pack_overrides`` / ``stages`` / ``dtc_attribution`` are EhStudyRequest
# fields verbatim, so the panel can post them unchanged.

#: The H2 hubs' island sidecar, said in their ledgers (both variants; each
#: adds its own "island rows" row with what turning the rows on costs).
H2_ISLAND_LEDGER = [
    {"item": "island sidecar",
     "value": "seamless: the batteries form the island and carry the 40 MW process load; "
              "no genset, no UPS",
     "source": "assumed",
     "note": "the run's island checks and the report's islanding chapter read it"},
    {"item": "island unit data",
     "value": "batteries: the default grid-forming battery block (droop 4 %, tau_f 0.1 s, i_max "
              "1.2 pu, k_gfm_min 1.0, pf 0.95); fuel cell, wind and PV: the drafted "
              "grid-following default (Q(U), pf 0.95); the default frequency limits; "
              "sustained 1 h, bridge 600 s",
     "source": "assumed",
     "note": "demo values from the default battery and grid-following settings, not from a datasheet or "
             "a grid code"},
]

#: The growth inputs a staged example reads by year: kind → (label, unit,
#: flow section, component, entity, field).
_GROWTH_KINDS = {
    "it_mw": ("IT load", "MW", "loads", "Load", "it_load", "p_set"),
    "energized_mw": ("Energized import", "MW", "connection", "Link", "grid_import",
                     "eh_energization_mw"),
    # The staged hubs (E1b): the H2 offtake (MW of H2, not an electric load) and
    # the microgrid's load scale per load (×, the example's 2027 load = 1).
    "h2_offtake_mw": ("H2 offtake", "MW", "loads", "Load", "h2_offtake", "p_set"),
    "load_scale": ("Load scale", "×", "loads", "Load", None, "p_set"),
    # The ammonia hub (E1c): the contracted NH3 delivery (t/d; the load is in
    # MWh_NH3 at 5.166 MWh/t), not an electric load.
    "nh3_delivery_tpd": ("NH3 delivery", "t/d", "loads", "Load", "nh3_delivery", "p_set"),
}


#: The growth kinds the site's electric peak reads (``site_peak.PEAK_INPUTS``;
#: a test pins the two equal). The H2 offtake and the NH3 delivery are not: they are loads
#: on the H2 and NH3 buses.
_PEAK_KINDS = ("it_mw", "energized_mw", "load_scale")


def _growth_value_text(value) -> str:
    """A growth value in the ledger's words: a number, or ``load ×scale`` per load."""
    if isinstance(value, dict):
        return ", ".join(f"{k} ×{v:g}" for k, v in value.items())
    return f"{value:g}"


def _growth_rows(kind: str, staged, *, source_set: str = "example", overrides=None):
    """``growth_inputs`` rows for one kind: ``staged`` is ``[(year, the
    example's same-stage value, set)]``; ``overrides`` ({year: value}) are
    entered values (set, ``source_set``)."""
    rows = []
    for y, v, is_set in staged:
        if overrides is not None and y in overrides:
            rows.append({"kind": kind, "year": y, "value": float(overrides[y]), "set": True,
                         "example_value": v, "source": source_set})
        else:
            rows.append({"kind": kind, "year": y, "value": v, "set": bool(is_set),
                         "example_value": v, "source": "example" if is_set else "unset"})
    return rows


def _in_words(label: str) -> str:
    """``Energized import`` → ``energized import``; an acronym stays (``IT load``)."""
    return label if label[1:2].isupper() or label[1:2].isdigit() else label[:1].lower() + label[1:]


def _placeholder_ledger(growth: list[dict], native: Planning) -> list[dict]:
    """One assumed ledger row per placeholder growth value (the flow lists it
    as a warning to confirm; gatekeeper E1 condition 3). It says which stage
    the value comes from, and that it stays a placeholder until the user edits
    the series it names (``services.growth_placeholders``)."""
    out = []
    years: dict[str, list[int]] = {}
    for g in growth:
        years.setdefault(g["kind"], []).append(g["year"])
    for g in growth:
        if g["set"]:
            continue
        label, unit, section, component, entity, field = _GROWTH_KINDS[g["kind"]]
        y = g["year"]
        stage = years[g["kind"]].index(y) + 1
        value = (_growth_value_text(g["example_value"]) if isinstance(g["example_value"], dict)
                 else f"{g['example_value']:g} {unit}")
        if y in native.years:
            why = (f"the example's {y} value is not used: this planning puts {y} in stage "
                   f"{stage}, so it takes {value}")
        else:
            why = f"the example has no {_in_words(label)} for {y}; it takes its stage {stage} value, {value}"
        how = (f"editing every load's {y} series sets it" if g["kind"] == "load_scale"
               else f"editing the {_in_words(label)} series for {y} sets it")
        out.append({
            "item": f"placeholder {g['kind']} {y}",
            "label": f"{label} {y} (placeholder)",
            "value": (_growth_value_text(g["value"]) if isinstance(g["value"], dict)
                      else g["value"]), "unit": unit,
            "source": "assumed",
            "note": (f"not set: {why} (the example is built for {_years_text(native.years)}). A "
                     "placeholder, never interpolated: "
                     + ("the peak check and the scorecard read this period unknown until "
                        "it is set" if g["kind"] in _PEAK_KINDS else
                        "the investment case flags it until it is set")
                     + f"; {how}"),
            "section": section, "panel": None, "component": component, "entity": entity,
            "field": field})
    return out


def _dc_staged_meta(plan: _DcPlan, load_spec=None) -> dict:
    """The staged campus's ``eh_template.json`` for ``plan``. The example's own
    years give the shipped metadata; other years add ``growth_inputs`` (each
    growth value set or a placeholder), a placeholder ledger row per unset
    value and the entered planning period."""
    p = plan.planning
    native = NATIVE_PLANNING["eh_datacenter_staged"]
    is_native = p == native
    years = list(p.years)
    y0, end = years[0], p.end_year
    e0 = plan.energization[y0]
    it_mw = {y: it for y, it, _pue in plan.phases}
    spec_it = ({ph.cod.year: ph.it_mw for ph in load_spec.phases}
               if load_spec is not None else None)
    shown_it = spec_it if spec_it is not None else it_mw
    until = f"{e0:g} MW until {years[1]}" if len(years) > 1 else f"{e0:g} MW"
    # Each candidate battery's inverter lives 10 years; list those that end
    # inside the horizon.
    ends = [f"bess_new_{y}'s in {y + 10}" for y in years if y + 10 < end]
    if ends:
        ends[0] = ends[0].replace("'s in", "'s inverter ends in", 1)
        inverter_note = (f"{' and '.join(ends)}, inside the {end} horizon; the template's finance "
                         "inputs re-buy it at the end of its lifetime (replacement_rule "
                         "part_lifetimes)")
    else:
        inverter_note = (f"no candidate battery's inverter ends inside the {end} horizon "
                         "(replacement_rule part_lifetimes re-buys one that does)")

    def _projected_note(y):
        if spec_it is not None:
            return "the dc_load phase entered at create"
        if plan.it_set[y]:
            return "synthetic illustrative fit-out ramp; replace with the client's load projection"
        return f"placeholder: the example's same-stage IT load; not set for {y}"

    if is_native:
        stage_note = ("Load is picked up in 2.5 MW blocks after an islanding (assumed): the island "
                      "rows then follow the load, so the plan stages — a small genset in 2027 and "
                      "2030, the bulk in 2035.")
        cap_note = (f"The energization schedule caps the import at {e0:g} MW in "
                    f"{y0}, below that period's peak: the plan builds on site for it.")
    else:
        stage_note = ("Load is picked up in 2.5 MW blocks after an islanding (assumed): the island "
                      "rows then follow the load, so the plan stages.")
        cap_note = ("The energization schedule caps the import per period ("
                    + ", ".join(f"{plan.energization[y]:g} MW in {y}" for y in years)
                    + "): where it is below a period's peak the plan builds on site for it.")
    meta = {
        "id": "eh_datacenter_staged",
        "name": "Data Center Energy Hub (staged growth)",
        "description": (
            "The data center campus planned from a projected load: IT grows "
            f"{' → '.join(f'{shown_it[y]:g}' for y in years)} MW over {_years_text(years)} while "
            f"the utility energizes a {_DC_POC_MW:g} MW connection in steps "
            f"({until}). "
            "The site peak is the IT load times PUE, so it is above the IT figures. "
            "Genset and battery candidates per period, so the plan says what "
            "to build when. Multi-period; tagged for an Energy Hub study."),
        "recommended_archetype": "weak_flexible",
        "pack_overrides": {"import_p_nom_mw": _DC_POC_MW},
        "stages": None,
        "dtc_attribution": "per_load",
        "projected_load": [
            {"year": y, "it_mw": shown_it[y], "pue": pue, "note": _projected_note(y)}
            for y, _it, pue in plan.phases],
        "energization": [
            {"year": y, "available_import_mw": plan.energization[y], "connection_mw": _DC_POC_MW,
             "source": "assumed",
             "note": ("utility energization schedule (assumed)" if plan.energized_set[y] else
                      f"placeholder: the example's same-stage energization; not set for {y}")}
            for y in years],
        "period_years": {str(y): n for y, n in p.period_years.items()},
        "ledger": [
            {"item": "discount rate", "value": "7 % nominal, 4.90 % real after 2 % inflation (the "
                                                       "solver settings' discount_rate and inflation_rate)",
             "source": "assumed",
             "note": "costs are in constant money, so the solve annuitises investments and discounts "
                     "each period's costs at the real rate (auto_discount_periods)"},
            {"item": "PUE", "value": "1.3 design figure",
             "source": "assumed",
             "note": "metadata: cooling is the single-year template's profile scaled with the IT "
                     f"load, so the modelled peak-to-IT ratio is about 1.46 in {years[-1]}"},
            {"item": "battery inverter replacement", "value": "after 10 years (inv_power_lifetime)",
             "source": "assumed",
             "note": inverter_note},
            {"item": "PoC and transformer losses", "value": "efficiency 1.0 on grid_import and "
                                                            "site_transformer",
             "source": "assumed",
             "note": "losses are not modelled in the staged plan (the single-year template keeps "
                     "0.995 and 0.99), so the investment case's counterfactual bill (the served "
                     "load at the meter) is established; about 1.5 % of the import is left out"},
            {"item": "import tariff", "value": f"{DC_TARIFF['id']}: network energy charge "
                                               "35 EUR/MWh 08-20 h, 20 EUR/MWh otherwise",
             "source": "synthetic",
             "note": "an illustrative network-use charge on the metered import, on top of the "
                     "wholesale price the grid supply carries; no demand charge (the template "
                     "models one July week, so a monthly item would be billed for one month); "
                     "replace with the site's tariff; synthetic, illustrative; no money year of "
                     "its own; read in the case's money (2025)"},
            {"item": "grid carbon intensity",
             "value": ", ".join(f"{y}: {DC_GRID_CO2_T_PER_MWH.get(y, DC_GRID_CO2_DEFAULT):g}"
                                for y, _it, _pue in plan.phases) + " t CO2/MWh el",
             "source": "assumed",
             "note": "one figure per period, not a measured grid mix; the Emissions view "
                     "counts grid imports at it. Gas gensets emit at the carrier's 0.20 t/MWh "
                     "of fuel times the heat rate (the load spec's, else the pack's gas-genset efficiency)"},
            {"item": "tariff clock", "value": "UTC",
             "source": "assumed",
             "note": "the representative week's hours are the site clock; stating them as UTC "
                     "reads each tariff window on the snapshot hour as is"},
            {"item": "existing campus", "value": "gensets 1-4, rooftop_pv, ups_battery, "
                                                 f"site_transformer: COD {y0}-01-01, overnight cost 0",
             "source": "assumed",
             "note": "in service at the first period and sunk: no capex in the case; only the "
                     "candidates the plan builds are investments, each a stage at its period"},
            {"item": "money year", "value": "pack prices (2025 EUR) are read as real base-year EUR",
               "source": "assumed",
               "note": "held flat to the base year, then escalated from it at the case's rates; "
                       "nothing is converted with a price index"
                       + ("" if is_native else
                          "; entering other planning years does not re-date the pack's money "
                          "year (per-period cost sourcing is a separate follow-up)")},
            {"item": "finance inputs", "value": "nominal EUR, escalation "
                                                "2 %/yr, inflation 2 %, all equity at 7 %, "
                                                f"close {y0 - 1}-01-01, {p.analysis_years} years "
                                                f"to {end}",
             "source": "assumed",
             "note": "a later stage's capex is paid one year before its COD; pre-tax (no tax "
                     "pack); the terminal value is the remaining-life annuity of each part"},
            {"item": "depreciation of the staged assets",
             "value": "straight-line AfA (not degressive)",
             "source": "assumed",
             "note": "a deliberate deviation: a dated degressive election on a later stage is refused by "
                     "the investment case (P5), so the staged assets are planned on straight-line AfA"},
        ],
        "study_notes": [
            "Each period is the same representative July week, with the period's load and import cap.",
            "Candidates are one row per period (build_year = the period): the plan says what to build when.",
            cap_note,
            stage_note,
            "After a solve the investment case runs on the shipped commercial config and finance "
            f"inputs: the existing campus is in service in {y0} at no capex, each candidate the plan "
            "builds is a stage with its own COD, and an unbuilt later candidate is not an investment.",
            "PoC and transformer losses are not modelled in the staged plan (efficiency 1.0), so the "
            "investment case can compare against the grid-only site.",
            f"The {_DC_POC_MW:g} MW connection carries the {years[-1]} peak. The investment case "
            "compares against the site as it stands today: with the plan's new builds removed, "
            f"the site still meets its load (the {e0:g} MW energized in {y0} "
            "included), and the island capability the new builds buy is shown as a break-even "
            "beside the NPV.",
        ],
        "provenance": PROVENANCE,
    }
    if is_native:
        return meta
    growth = [*_growth_rows("it_mw", [(y, it_mw[y], plan.it_set[y]) for y in years],
                            source_set="dc_load", overrides=spec_it),
              *_growth_rows("energized_mw",
                            [(y, plan.energization[y], plan.energized_set[y]) for y in years])]
    meta["growth_inputs"] = growth
    meta["planning"] = {"start_year": y0, "end_year": end, "periods": years,
                        "native_periods": list(native.years), "native_end_year": native.end_year}
    tariff_year = int(DC_TARIFF["valid_from"][:4])
    held = [] if y0 >= tariff_year else [
        {"item": "import tariff before its year",
         "value": f"{DC_TARIFF['id']}'s rates from {y0}-01-01", "source": "assumed",
         "note": (f"assumed, held from {tariff_year}: the synthetic tariff is dated "
                  f"{DC_TARIFF['valid_from']}, so its rates are held from the start year; "
                  "replace with the site's tariff for those years")}]
    meta["ledger"] = [
        {"item": "planning period",
         "value": f"{' / '.join(map(str, years))} → {end} (entered)", "source": "entered",
         "note": (f"the example is built for {_years_text(native.years)} → {native.end_year}; "
                  "each period's years run to the next, the last to the end year, and the solve "
                  "discounts them (auto_discount_periods)")},
        *meta["ledger"], *held, *_placeholder_ledger(growth, native)]
    return meta


def _mg_single_meta(planning: Planning | None = None) -> dict:
    """The single-year microgrid's metadata for ``planning`` (None: the
    example's week in 2030 and its case to 2045)."""
    first, end = _mg_years(planning)
    return {
        "id": "eh_microgrid",
        "name": "Island Microgrid",
        "description": (
            "Island system that must run without its 20 MW subsea tie: PV, "
            "wind, battery, three diesel units, a critical hospital feeder "
            "and residential demand. Tagged for an off-grid study."),
        "recommended_archetype": "off_grid",
        "pack_overrides": {},
        "stages": None,
        "dtc_attribution": None,
        "study_notes": [
            "The off_grid pack islands the subsea tie; the island must be "
            "adequate on its own resources.",
            "The subsea tie is normally open (p_max_pu = 0), so the FMEA "
            "worksheet sweeps the same islanded system; set it to 1 to "
            "study tie-connected operation.",
            "Class-C stress scenarios (dunkelflaute, heatwave) are "
            "preloaded for the FMEA sweep.",
            "As shipped, this example currently fails its island frequency check in 70 of its 168 "
            "hours: the loss of a battery in 53 of them, the largest load step in 33 and the loss of the PV in 31 "
            "(34 hours fail more than one). The island rows are off, so the plan is not sized for these events. "
            "A battery counts only with the energy it has stored, and in 64 of these hours a battery is empty, "
            "or full and unable to take up a surplus. Keeping DIESEL_1 running at 0.9 MW makes 20 of them pass; in the others no single diesel is enough. "
            "Other hours without a diesel cost the same, so a change of costs can move these hours.",
            "After a solve the investment case compares the plan with the island as it stands "
            "today (the existing diesels, PV, wind and battery, no grid), re-solved without the "
            "candidates. The representative week stands for each of the "
            f"{end - first} operating years ({first}-{end - 1}).",
        ],
        "ledger": [
            *([] if planning is None else [
                {"item": "planning period",
                 "value": f"{first} → {end} (entered)", "source": "entered",
                 "note": f"the example is built for {MG_FIRST_YEAR} → {MG_HORIZON_END}; the "
                         "week is dated in the start year and the case runs to the end year"}]),
            {"item": "investment case",
             "value": "compared with the island as it stands today: the existing diesels, PV, "
                      "wind and battery, without the candidates, and no grid",
             "source": "assumed",
             "note": "the staged microgrid's basis (owner decision M2e a); the investment-case "
                     "route re-solves the island without the candidates"},
            {"item": "point of connection", "value": "subsea_tie, normally open (p_max_pu 0), "
                                                     "no tariff, clock UTC",
             "source": "assumed",
             "note": "as the staged microgrid: it seeds the site/grid split and carries nothing"},
            {"item": "single-year horizon",
             "value": f"one representative week weighted 8,760/168 h, repeated for each of the "
                      f"{end - first} operating years "
                      f"{first}-{end - 1}, escalated and degraded",
             "source": "assumed",
             "note": f"the week is dated {first}, the first operating year; the case "
                     f"ends in {end}, "
                     + ("the staged templates' horizon end" if planning is None
                        else "the entered end year")
                     + ". The week "
                     "already weighs a year, so nothing is annualised"},
            {"item": "dates", "value": f"every COD {first}-01-01, financial close "
                                       f"{first - 1}-01-01",
             "source": "assumed",
             "note": "a single period has no stage, so every asset shares one COD; close one year "
                     "before it and capex paid then, as the staged templates"},
            {"item": "existing island", "value": ", ".join(MG_EXISTING)
                                                 + ": overnight cost 0, lifetime unlimited",
             "source": "assumed",
             "note": "in service and sunk: no capex in the case; only the candidates the plan "
                     "builds are investments. The solve is unchanged"},
            {"item": "finance inputs",
             "value": f"the staged microgrid's: pack prices (2025 EUR) taken as real "
                      f"{first} EUR (the base year), escalation 2 %/yr from "
                      f"{first}, inflation 2 %, all equity at 7 %, pre-tax; PV degrades "
                      "0.5 %/yr, the rest not",
             "source": "assumed",
             "note": f"the week's running costs and the pack's capex are held flat to "
                     f"{first} (the first operating year) and escalate from there, the "
                     "staged microgrid's rule from its first period (2027); the terminal value "
                     "is the remaining-life annuity of each part"},
            {"item": "battery inverter replacement", "value": "after 10 years (inv_power_lifetime)",
             "source": "assumed",
             "note": (f"bess_new's inverter is re-bought in {first + 9} (replacement_rule "
                      "part_lifetimes); the cash then changes sign twice, so the IRR is flagged "
                      "irr_multiple_sign_changes. The NPV is unaffected") if end > first + 9
                     else f"the case ends in {end}, before bess_new's inverter is re-bought"},
            {"item": "island sidecar",
             "value": "seamless: the staged microgrid's blocks on the plain unit names (diesel "
                      "droop, grid-forming batteries, PV and wind Q(U)); the tie is open, so "
                      "there is no import to lose",
             "source": "assumed",
             "note": "eh_staged_hubs._mg_island_single_year (UX review N2, decision F); the "
                     "island checks and the report's islanding chapter read it"},
            {"item": "island unit data",
             "value": "the staged microgrid's: diesel droop 4 %, H 1.5 s; batteries droop 2 %, "
                      "tau_f 0.3 s, i_max 1.2 pu, k_gfm_min 1.0, pf 0.95; PV and wind Q(U), "
                      "pf 0.95; sustained 24 h, bridge 600 s",
             "source": "assumed",
             "note": "demo values copied from the staged microgrid, not from a datasheet or a "
                     "grid code"},
            {"item": "transition RoCoF limit",
             "value": "2 Hz/s over 500 ms (the steady island keeps 1 Hz/s)",
             "source": "assumed",
             "note": "the staged microgrid's demo value (eh_staged_hubs.MG_TRANSITION_ROCOF), "
                     "relaxed from the data center's 1 Hz/s so a tuned grid-forming battery can "
                     "meet it; not taken from a grid code"},
            {"item": "island rows", "value": "off (island_constraints false)",
             "source": "assumed",
             "note": "the plan is not sized for the island requirements; the island checks "
                     "report what islanding would need. Turn them on to plan for it (owner: "
                     "island data on, rows off, the user opts in)"},
            {"item": _island_breakeven_item(), "value": "not applicable",
             "source": "assumed",
             "note": "the island rows are off, so the comparison is not relaxed for them and the "
                     "case does not price an island capability"},
            genset_efficiency_row("diesel-genset"),
            {"item": "diesel running cost", "value": "260 EUR/MWh (fuel and variable O&M)",
             "source": "synthetic",
             "note": f"the template's marginal cost, in {first} money, escalating "
                     "2 %/yr (the case books it as opex); replace with the island's fuel "
                     "contract"},
        ],
        "provenance": PROVENANCE,
    }


TEMPLATE_META: dict[str, dict] = {
    "eh_datacenter": {
        "id": "eh_datacenter",
        "name": "Data Center Energy Hub",
        "description": (
            "50 MW hyperscale campus behind a weak 40 MW grid connection: "
            "critical IT with UPS battery, gas genset fleet, rooftop PV, "
            "genset/battery expansion candidates. Tagged and ready for an "
            "Energy Hub study."),
        "recommended_archetype": "weak_flexible",
        "pack_overrides": {"import_p_nom_mw": 40.0},
        "stages": None,
        "dtc_attribution": "per_load",
        "study_notes": [
            "IT load is critical (it_bus); cooling and offices are not.",
            "The grid import carries its own outage data, so the MC can "
            "credit it as a firm unit (decision 6).",
            "Try the energy import budget (Pack settings → Import energy) "
            "to see a capped-import plan.",
        ],
        "provenance": PROVENANCE,
    },
    # Built from the plan below (E1): the example's own years.
    "eh_datacenter_staged": None,
    "eh_h2_hub": {
        "id": "eh_h2_hub",
        "name": "Industrial Hydrogen Hub",
        "description": (
            "Grid-connected industrial site: 120 MW wind, 80 MW PV, 60 MW "
            "electrolyser, H₂ storage, an extendable fuel cell and a site "
            "battery, 40 MW critical process load and 25 MW H₂ offtake. "
            "Tagged for an Energy Hub study."),
        "recommended_archetype": "strong_grid",
        "pack_overrides": {},
        "stages": None,
        "dtc_attribution": None,
        "study_notes": [
            "Electrolyser and fuel cell carry conversion roles and outage "
            "data: fmea_top ranks them, redundancy can add a spare.",
            "The frontier runs by default for strong_grid.",
            "Island rows are off: the plan is not sized to island; the island checks "
            "report what islanding would need.",
        ],
        "ledger": [
            *H2_ISLAND_LEDGER,
            {"item": "island rows", "value": "off (island_constraints false)",
             "source": "assumed",
             "note": "the plan is not sized to island; turn them on to plan for islanding. "
                     "Measured on this template (live solves at the real rate, 2026-12-22): "
                     "the solve's objective goes from 7.8 M to 11.9 M EUR at 1 h sustained "
                     "(44 MW of new battery), 12.5 M at 4 h (46 MW) and 26.0 M at 24 h (171 MW), "
                     "and the grid import falls to 3-10 MW (owner: island data on, rows "
                     "off, the user opts in)"},
        ],
        "provenance": PROVENANCE,
    },
    "eh_microgrid": None,                   # _mg_single_meta, below
}
TEMPLATE_META["eh_datacenter_staged"] = _dc_staged_meta(_dc_plan())
TEMPLATE_META["eh_microgrid"] = _mg_single_meta()
#: The data center's and H2 hub's own metadata, before the grid-readiness rows
#: are added below (a planned copy gets them again from ``template_meta``).
_SINGLE_YEAR_META = {tid: dict(TEMPLATE_META[tid]) for tid in ("eh_datacenter", "eh_h2_hub")}


def _single_year_meta(template_id: str, planning: Planning) -> dict:
    """The data center's or H2 hub's metadata for entered years (E1d): the
    shipped metadata and a ledger row for the dated week. One period; the end
    year is the investment case's where the example ships one (the H2 hub),
    else recorded only."""
    import copy

    meta = copy.deepcopy(_SINGLE_YEAR_META[template_id])
    end = ("the investment case runs to the end year" if SINGLE_YEAR[template_id]
           else "a single period with no investment case, so the end year is recorded only")
    meta["ledger"] = [
        {"item": "planning period",
         "value": f"{planning.start_year} → {planning.end_year} (entered)", "source": "entered",
         "note": f"the representative week is dated {_week(planning)[0].date()} (the "
                 f"example's {SNAPSHOTS[0].date()}); {end}"},
        *meta.get("ledger", [])]
    return meta

# Preloaded Class-C registry per template (the stress.py schema).
STRESS_SCENARIOS: dict[str, list[dict]] = {
    "eh_datacenter_staged": [
        {"id": "heatwave", "name": "Heatwave (cooling + PV derate)",
         "kind": "parametric", "frequency_per_year": 0.3,
         "electrical_load_multiplier": 1.12,
         "renewable_availability_multiplier": 0.85},
        {"id": "dunkelflaute", "name": "Dark, still week",
         "kind": "parametric", "frequency_per_year": 0.5,
         "electrical_load_multiplier": 1.0,
         "renewable_availability_multiplier": 0.1},
    ],
    "eh_datacenter": [
        {"id": "heatwave", "name": "Heatwave (cooling + PV derate)",
         "kind": "parametric", "frequency_per_year": 0.3,
         "electrical_load_multiplier": 1.12,
         "renewable_availability_multiplier": 0.85},
        {"id": "dunkelflaute", "name": "Dark, still week",
         "kind": "parametric", "frequency_per_year": 0.5,
         "electrical_load_multiplier": 1.0,
         "renewable_availability_multiplier": 0.1},
    ],
    "eh_h2_hub": [
        {"id": "low_wind_week", "name": "Low-wind week",
         "kind": "parametric", "frequency_per_year": 1.0,
         "electrical_load_multiplier": 1.0,
         "renewable_availability_multiplier": 0.35},
    ],
    "eh_microgrid": [
        {"id": "dunkelflaute", "name": "Dunkelflaute",
         "kind": "parametric", "frequency_per_year": 0.4,
         "electrical_load_multiplier": 1.05,
         "renewable_availability_multiplier": 0.1},
        {"id": "heatwave", "name": "Heatwave (A/C peak)",
         "kind": "parametric", "frequency_per_year": 0.2,
         "electrical_load_multiplier": 1.25,
         "renewable_availability_multiplier": 0.9},
    ],
}


def _stress_bundle(template_id: str) -> dict:
    """The data-centre templates' stress-bundle defaults (DC chain issue 11)."""
    if not template_id.startswith("eh_datacenter"):
        return {}
    from services.adequacy.stress_bundle import DEFAULT_BUNDLE

    return {"bundle": DEFAULT_BUNDLE}


# Solver settings a project from these templates starts with: frontier and
# fmea_top need VOLL > 0 (a template otherwise starts from the default 0).
SOLVER_CONFIG: dict = {"voll": 5000.0}
# Per-template additions. The island rows (campus island I2a) are opt-in per
# project and ship enabled on the templates that carry an island sidecar
# (owner Q5).
SOLVER_CONFIG_EXTRA: dict[str, dict] = {
    "eh_datacenter": {"island_constraints": True},
    # The staged campus is multi-period; the solve discounts the periods
    # (auto_discount_periods) at the config's discount rate.
    "eh_datacenter_staged": {"island_constraints": True, "multi_investment_periods": True,
                             "auto_discount_periods": True, "discount_rate": 0.07},
}


def _staged_commercial_and_finance(planning: Planning | None = None) -> dict:
    """The staged template's `commercial` and `finance` blocks for
    ``planning`` (None: the example's years), stored as the routes store them
    (validated, dumped): the value flows are the `single_owner` template
    built on the template's network."""
    plan = _dc_plan(planning)
    return _dc_blocks(build_eh_datacenter_staged(planning=planning), _dc_finance(plan), _dc_tariff(plan))


def _dc_blocks(n, finance: dict, tariff: dict) -> dict:
    """A campus's `commercial` and `finance` blocks on its network ``n``: the
    grid import as the PoC, the campus ``tariff`` and the `single_owner` value
    flows, stored as the routes store them (validated, dumped)."""
    from models.commercial import CommercialConfig
    from models.finance import FinanceInputs
    from services.commercial import value_flow_templates as VFT

    base = CommercialConfig.model_validate(
        {"poc_link": "grid_import", "timezone": "UTC",
         "import_tariff": tariff})
    vf = VFT.build("single_owner", n, base).config
    commercial = base.model_copy(update={"value_flows": vf.model_dump(mode="json")})
    return {"commercial": commercial.model_dump(mode="json"),
            "finance": FinanceInputs.model_validate(finance).model_dump(mode="json")}


def _microgrid_commercial_and_finance(planning: Planning | None = None) -> dict:
    """The single-year island's commercial config: the open subsea tie is the
    PoC (it carries nothing), no tariff, the single-owner value flows on the
    plain network. The case compares against the island as it stands today,
    which the investment-case route re-solves without the candidates."""
    from models.commercial import CommercialConfig
    from models.finance import FinanceInputs
    from services.commercial import value_flow_templates as VFT

    base = CommercialConfig.model_validate({"poc_link": "subsea_tie", "timezone": "UTC"})
    vf = VFT.build("single_owner", build_eh_microgrid(planning=planning), base).config
    commercial = base.model_copy(update={"value_flows": vf.model_dump(mode="json")})
    return {"commercial": commercial.model_dump(mode="json"),
            "finance": FinanceInputs.model_validate(_mg_finance(planning))
                                    .model_dump(mode="json")}


def _dc_single_commercial_and_finance(planning: Planning | None = None) -> dict:
    """The single-year campus's `commercial` and `finance` blocks
    (WALK-IMPROVE-1 b): the staged campus's basis (`_dc_finance`, the
    `single_owner` value flows) on one period, with the campus tariff dated
    from the start year: the sizing loop and intent comparison apply it per
    solve as the project solve does (AS-20; #1711 shipped none while they did
    not). Every asset's COD is the start year, close a year before it, the
    case to the end year, as the single-year H2 hub."""
    p = planning or NATIVE_PLANNING["eh_datacenter"]
    n = build_eh_datacenter(planning=planning)
    first = f"{p.start_year}-01-01"
    owned = [*n.generators.index.drop("grid_supply"), *n.storage_units.index, *n.links.index]
    fin = {**_dc_finance(_dc_plan()),
           "financial_close": f"{p.start_year - 1}-01-01",
           "cod_by_asset": {a: first for a in owned if a != "grid_import"},
           "degradation_by_asset": {a: (0.005 if a == "rooftop_pv" else 0.0)
                                    for a in (*n.generators.index.drop("grid_supply"),
                                              *n.storage_units.index)},
           "analysis_years": p.analysis_years}
    return _dc_blocks(n, fin, {**DC_TARIFF, "valid_from": first})


# ── Finance defaults every template ships (WALK-IMPROVE-1 b) ────────────────
#
# A template's case runs on its shipped inputs; each input it ships is an
# assumption the screens mark, with its source (`finance_assumed`). Filled
# only where the template states nothing: a template's own value wins.

#: German corporate tax (the DE pack). The Hebesatz is the municipality's:
#: Destatis's 2023 average over all municipalities is 407 %, rounded to the
#: IPP's 400 %.
TAX_DEFAULT: dict = {"tax_pack_id": "eu_de", "hebesatz_pct": 400.0}
_AFA = "BMF AfA-Tabelle AV (BMF-Schreiben vom 15.12.2000, BStBl. I 2000 S. 1532)"
#: Depreciation class by asset carrier: the AfA table's where it lists the
#: asset, else stated (the pack never guesses one, so the case would stop).
#: Straight line throughout: the degressive AfA is an election (§7 Abs. 2 EStG),
#: and a staged build after the COD cannot take it (P5).
_AFA_BY_CARRIER: dict[str, str] = {"solar": "afa_20", "wind": "afa_16", "onwind": "afa_16",
                                   "gas": "afa_19", "diesel": "afa_19",
                                   "battery": "afa_10"}   # 3.1.6, 3.1.5, 3.1.2, 3.1.3
#: An asset the AfA table does not list and the network gives no finite life.
_AFA_UNLISTED = "afa_20"

#: Where each shipped finance input comes from (`models.finance.FinanceAssumedValue`
#: without its value). Keys are `FinanceInputs` fields.
FINANCE_SOURCES: dict[str, dict] = {
    "wacc_nominal": {"source": "assumed, no primary source",
                     "note": "nominal, post-tax: a planning value. Set your own"},
    "cost_of_equity": {"source": "assumed, no primary source", "note": "Set your own"},
    "escalation": {"source": "ECB monetary policy strategy (2 % inflation target)",
                   "source_year": 2021, "note": "every cost and price class at 2 %/yr"},
    "inflation": {"source": "ECB monetary policy strategy (2 % inflation target)",
                  "source_year": 2021},
    "tax_pack_id": {"source": "German corporate tax: KStG §23 (15 %), SolZG (5.5 %), GewStG "
                    "§11 (3.5 % × Hebesatz)", "source_year": 2025,
                    "note": "a stand-in: every template is priced in EUR on German data. "
                            "Pick your country's tax rule"},
    "hebesatz_pct": {"source": "Destatis, Realsteuervergleich 2023: average trade-tax "
                     "Hebesatz of all municipalities 407 %", "source_year": 2023,
                     "note": "rounded to 400 %; set your municipality's"},
    "depreciation_class_by_asset": {"source": _AFA, "source_year": 2000,
                                    "note": "straight line: 3.1.2 Stromerzeugung (Gleichrichter, "
                                            "Ladeaggregate, Notstromaggregate, Stromgeneratoren, "
                                            "Stromumformer usw.) 19 years; 3.1.3 Akkumulatoren 10; "
                                            "3.1.5 Windkraftanlagen 16; 3.1.6 "
                                            "Photovoltaikanlagen 20. Assets the table does not "
                                            "list (electrolysers, H2 storage, links): assumed, "
                                            "network lifetime, else 20 years"},
    "acquisition_date": {"source": "assumed", "note": "the first commercial operation date"},
    "degradation_by_asset": {"source": "Jordan & Kurtz, Photovoltaic Degradation Rates: An "
                             "Analytical Review, Prog. Photovolt. 21 (2013)",
                             "source_year": 2013,
                             "note": "PV 0.5 %/yr (median of field data); other assets none, "
                                     "assumed"},
    "cod_by_asset": {"source": "assumed", "note": "every asset in service in the first "
                     "modelled year"},
    "financial_close": {"source": "assumed", "note": "before the first operation date"},
    "analysis_years": {"source": "assumed", "note": "the template's planning horizon"},
    "terminal_value": {"source": "assumed", "note": "each asset's remaining life valued as "
                       "an annuity of its last year"},
    "tax_losses": {"source": "assumed", "note": "a sponsor with other taxable income"},
}


def _afa_class(n, component: str, asset: str) -> str:
    df = n.components[component].static
    if asset not in df.index:
        return _AFA_UNLISTED
    cls = _AFA_BY_CARRIER.get(str(df.at[asset, "carrier"]))
    if cls is not None:
        return cls
    life = float(df.at[asset, "lifetime"]) if "lifetime" in df else math.inf
    return f"afa_{int(round(life))}" if math.isfinite(life) and life >= 1 else _AFA_UNLISTED


def _with_finance_defaults(template_id: str, built: dict,
                           planning: Planning | None = None) -> dict:
    """``built`` with the tax inputs the template leaves unset filled in and
    the `finance_assumed` record of what it ships (WALK-IMPROVE-1 b)."""
    fin = built.get("finance")
    if not fin:
        return built
    fin = dict(fin)
    for k, v in TAX_DEFAULT.items():
        if fin.get(k) is None:
            fin[k] = v
    if fin.get("acquisition_date") is None and fin.get("cod_by_asset"):
        fin["acquisition_date"] = min(fin["cod_by_asset"].values())
    owners = ((built.get("commercial") or {}).get("value_flows") or {}).get("asset_owners") or []
    classes = dict(fin.get("depreciation_class_by_asset") or {})
    if fin["tax_pack_id"] == "eu_de" and owners:
        n = BUILDERS[template_id](planning=planning)
        for o in owners:
            a, comp = o["asset_id"], o["component"]
            if a not in classes:
                classes[a] = _afa_class(n, comp, a)
    fin["depreciation_class_by_asset"] = classes
    from models.finance import FinanceInputs

    fin = FinanceInputs.model_validate(fin).model_dump(mode="json")
    return {**built, "finance": fin, "finance_assumed": finance_assumed(fin)}


def finance_assumed(fin: dict) -> dict:
    """The `finance_assumed` record of the shipped finance inputs ``fin``
    (validated, as dumped): each `FINANCE_SOURCES` key ``fin`` sets."""
    from models.finance import parse_finance_assumed

    assumed = {k: {"value": fin[k], **src} for k, src in FINANCE_SOURCES.items()
               if fin.get(k) not in (None, {}, [])}
    parse_finance_assumed(assumed)
    return assumed


#: Template blocks that need the backend's models (built on first use).
_SOLVER_CONFIG_BUILT = {"eh_datacenter_staged": _staged_commercial_and_finance,
                        "eh_microgrid": _microgrid_commercial_and_finance,
                        "eh_datacenter": _dc_single_commercial_and_finance}
#: Template id → a function that completes its ``eh_template.json`` from its built network (its
#: argument, the metadata, changed in place). Called when the metadata is written, not at import: a
#: template built while this module loads would load ``eh_site``, which loads this module.
_META_BUILT: dict = {}


#: Built blocks by template id, or by (id, Planning) for entered years.
_BUILT_CACHE: dict[str | tuple, dict] = {}


def solver_config(template_id: str, planning: Planning | None = None) -> dict:
    """The solver settings written beside one template, for ``planning`` on a
    staged example (None or the example's own years: the shipped settings)."""
    import copy

    built = {}
    key = template_id if _planned(template_id, planning) is None else (template_id, planning)
    if template_id in _SOLVER_CONFIG_BUILT:
        if key not in _BUILT_CACHE:
            _BUILT_CACHE[key] = _with_finance_defaults(
                template_id, _SOLVER_CONFIG_BUILT[template_id]() if key == template_id
                else _SOLVER_CONFIG_BUILT[template_id](planning), _planned(template_id, planning))
        built = copy.deepcopy(_BUILT_CACHE[key])
    return with_inflation({**SOLVER_CONFIG, **SOLVER_CONFIG_EXTRA.get(template_id, {}), **built})


def with_inflation(cfg: dict) -> dict:
    """``cfg`` with its finance block's inflation in the solve too, so the sizing and the finance step use one
    real rate (REAL-RATE-1)."""
    inflation = (cfg.get("finance") or {}).get("inflation")
    return cfg if inflation is None else {**cfg, "inflation_rate": inflation, "annuity_rate_basis": "real"}


def _with_ccgt_degradation(cfg: dict, template_id: str, planning: Planning | None, load_spec) -> dict:
    """``cfg`` with a 0 %/yr degradation entry per staged CCGT (and, DC study chain 42, simple-cycle gas
    turbine) candidate, where its toggle offers it (DC study chain 02, GK A N1 on #2310): the engine never reads a missing entry as 0, and the
    default build keeps master's settings."""
    offered = [u for u, on in (("ccgt", _ccgt_offered(load_spec)), ("scgt", _scgt_offered(load_spec))) if on]
    if template_id != "eh_datacenter_staged" or not offered or "finance" not in cfg:
        return cfg
    keys = {f"{u}_new_{y}": 0.0 for u in offered for y in (planning or NATIVE_PLANNING[template_id]).years}
    fin = {**cfg["finance"], "degradation_by_asset": {**cfg["finance"]["degradation_by_asset"], **keys}}
    return {**cfg, "finance": fin, "finance_assumed": finance_assumed(fin)}


def _with_fuel_cell_owned(cfg: dict, template_id: str, planning: Planning | None, load_spec) -> dict:
    """``cfg`` with the offered fuel cell owned by the gensets' owner (DC study chain 03), so the finance case
    carries it, its stack re-bought on its own life (`part_lifetimes`): an asset-owner entry, a 0 %/yr degradation
    entry (the stack's efficiency loss is in its efficiency, not its output) and, under the German tax pack, its
    depreciation class. Unchanged when the toggle offers none, so the default build keeps master's settings."""
    kind = _fuel_cell_kind(load_spec)
    vf = ((cfg.get("commercial") or {}).get("value_flows") or {})
    if template_id not in ("eh_datacenter", "eh_datacenter_staged") or kind is None or "finance" not in cfg \
            or not vf.get("asset_owners"):
        return cfg
    names = (["fuel_cell_new"] if template_id == "eh_datacenter" else
             [f"fuel_cell_new_{y}" for y in (planning or NATIVE_PLANNING[template_id]).years])
    owner = next((o["owner"] for o in vf["asset_owners"] if o["asset_id"].startswith("genset_new")), None)
    if owner is None:  # no genset owner to give the fuel cell to
        return cfg
    owners = [*vf["asset_owners"], *({"asset_id": a, "component": "Generator", "owner": owner} for a in names)]
    fin = {**cfg["finance"], "degradation_by_asset": {**cfg["finance"]["degradation_by_asset"],
                                                      **{a: 0.0 for a in names}}}
    if fin.get("tax_pack_id") == "eu_de":
        n = BUILDERS[template_id](planning=planning, load_spec=load_spec)
        fin["depreciation_class_by_asset"] = {**(fin.get("depreciation_class_by_asset") or {}),
                                              **{a: _afa_class(n, "Generator", a) for a in names}}
    commercial = {**cfg["commercial"], "value_flows": {**vf, "asset_owners": owners}}
    return {**cfg, "commercial": commercial, "finance": fin, "finance_assumed": finance_assumed(fin)}


def _planned(template_id: str, planning: Planning | None) -> Planning | None:
    """``planning`` when it differs from the template's own years, else None
    (the shipped template)."""
    if template_id not in NATIVE_PLANNING or _is_native(template_id, planning):
        return None
    return planning

# The island sidecar (plan 2026-10-07 campus island, I1): control modes, unit
# dynamics and island requirements, keyed by PyPSA name. Its schema is
# gridspine's (gridspine/schema/island.py), which this module does not
# import (it loads without gridspine on the path), so the content is a
# plain mapping and tests/test_island_config.py validates it through
# gridspine. Every number is {value, source}; all are "assumed" until the
# client's datasheets arrive. Only templates listed here ship the file.
def _a(value):
    return {"value": value, "source": "assumed"}


def _genset_island(**extra):
    return {"kind": "genset", "governor": "droop", "droop_pct": _a(4.0), "q_droop_pct": _a(4.0),
            "H_s": _a(1.5), "T_g_s": _a(0.5), "ramp_pu_per_s": _a(0.2), "start_s": _a(10.0),
            "sync_s": _a(5.0), "p_min_pu": _a(0.3), "load_step_max_pct": _a(50.0),
            "cos_phi_r": _a(0.8), "xd_sat": _a(2.0), "excitation": "avr_pmg",
            "neutral_earthing": "solid", **extra}


_LIMITS = {"rocof_hz_per_s": _a(1.0), "f_min_hz": _a(47.5), "f_max_hz": _a(51.5), "qss_band_hz": _a(1.0)}

ISLAND_CONFIG: dict[str, dict] = {
    "eh_datacenter": {
        "units": {
            **{f"genset_{i}": _genset_island() for i in range(1, 5)},
            "genset_new": _genset_island(unit_mw=_a(10.0)),
            "rooftop_pv": {"kind": "pv", "control": "gfl_qu", "pf_rated": _a(0.95),
                           "qu_points": _a([[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]])},
            "bess_new": {"kind": "bess", "control": "gfm_droop", "pf_rated": _a(0.95),
                         "droop_pct": _a(4.0), "q_droop_pct": _a(4.0), "tau_f_s": _a(0.1),
                         "i_max_pu": _a(1.2), "k_gfm_min": _a(1.0)},
            # The load-side smoothing candidate (DC chain 04) follows the load:
            # grid-following, never forming the island or riding it through.
            "bess_smoothing_new": {"kind": "bess", "control": "gfl_pq", "pf_rated": _a(0.95)},
            "ups_battery": {"kind": "ups", "it_load": ["it_load"], "walk_in_s": _a(15.0),
                            "f_window_hz": _a(2.0)},
            # Plan Q1: the critical load is the IT and the cooling it needs.
            "it_load": {"kind": "load", "critical": True},
            "cooling": {"kind": "load", "critical": True},
            "offices": {"kind": "load", "critical": False},
        },
        "requirements": {
            "bridge_s": _a(600.0), "sustained_h": _a(24.0), "fuel_autonomy_h": _a(24.0),
            # ups_bridged only, in 5 MW blocks (owner, 2026-10-13, campus island
            # I2b): 15 MW blocks need ~210 MW of H 1.5 s gensets to hold 1 Hz/s,
            # and seamless at 30 MW of BESS cannot form the island at 0⁺. The
            # 4 × 10 MW fleet plus genset_new holds a 5 MW block; seamless stays
            # a sidecar option, and I2c compares the two.
            "genset_redundancy_n": _a(1), "scenarios": ["ups_bridged"],
            "pickup_blocks": _a([5.0] * 11),
            "frequency_limits": {"transition": dict(_LIMITS), "steady_island": dict(_LIMITS)},
            "rocof_window_ms": _a(500.0), "gfm_margin": _a(0.1), "ride_through_storage": ["bess_new"],
        },
    },
}

def _h2_hub_island(bess_new, wind_new, solar_new) -> dict:
    """The H2 hub's island sidecar: no genset and no UPS, so its batteries
    form the island (``seamless``) and carry the critical process load. The
    battery block is the data center's ``bess_new`` block and the fuel cell
    gets gridspine's drafted default (``producers/campus.py``
    ``DEFAULT_ISLAND``), so draft and sidecar agree; all demo values. The
    island rows ship off (owner, 2026-10-16): the plan is not sized to
    island, and the island checks report what islanding would need."""
    import copy

    bess = copy.deepcopy(ISLAND_CONFIG["eh_datacenter"]["units"]["bess_new"])
    qu = _a([[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]])

    def gfl(kind):
        return {"kind": kind, "control": "gfl_qu", "pf_rated": _a(0.95), "qu_points": copy.deepcopy(qu)}

    units = {"site_battery": copy.deepcopy(bess), "fuel_cell": gfl("fuel_cell"),
             "process_load": {"kind": "load", "critical": True}}
    for name, kind in (("wind_farm", "wind"), *((w, "wind") for w in wind_new),
                       ("solar_park", "pv"), *((s, "pv") for s in solar_new)):
        units[name] = gfl(kind)
    for b in bess_new:
        units[b] = copy.deepcopy(bess)
    return {"units": units, "requirements": {
        "bridge_s": _a(600.0), "sustained_h": _a(1.0), "scenarios": ["seamless"],
        "frequency_limits": {"transition": dict(_LIMITS), "steady_island": dict(_LIMITS)},
        "rocof_window_ms": _a(500.0), "gfm_margin": _a(0.1),
        "ride_through_storage": ["site_battery", *bess_new]}}


ISLAND_CONFIG["eh_h2_hub"] = _h2_hub_island(["bess_new"], ["wind_new"], ["solar_new"])


def _staged_island(cfg: dict, years=None) -> dict:
    """The single-year island sidecar with the expansion candidates renamed
    per period (``genset_new_<y>``, ``bess_new_<y>``; ``years`` None: the
    example's)."""
    import copy

    years = list(years) if years is not None else [y for y, _it, _pue in DC_PHASES]
    out = copy.deepcopy(cfg)
    units = out["units"]
    gen, bess = units.pop("genset_new"), units.pop("bess_new")
    for y in years:
        units[f"genset_new_{y}"] = copy.deepcopy(gen)
        units[f"bess_new_{y}"] = copy.deepcopy(bess)
    out["requirements"]["ride_through_storage"] = [f"bess_new_{y}" for y in years]
    # The halls are fitted out in smaller steps: 2.5 MW pickup blocks (the
    # single-year campus's 5 MW blocks need 36.7 MW more genset inertia in
    # every period, whatever its load, so the plan could not stage).
    out["requirements"]["pickup_blocks"] = {"value": [2.5] * 22, "source": "assumed"}
    return out


ISLAND_CONFIG["eh_datacenter_staged"] = _staged_island(ISLAND_CONFIG["eh_datacenter"])

#: Staged examples built for entered years: id → (meta, island) for a Planning
#: (the staged hubs add theirs when they register).
_PLANNED_META = {"eh_datacenter_staged": lambda p, spec: _dc_staged_meta(_dc_plan(p), spec),
                 "eh_datacenter": lambda p, _spec: _single_year_meta("eh_datacenter", p),
                 "eh_h2_hub": lambda p, _spec: _single_year_meta("eh_h2_hub", p),
                 "eh_microgrid": lambda p, _spec: _mg_single_meta(p)}
_PLANNED_ISLAND = {"eh_datacenter_staged":
                   lambda p: _staged_island(ISLAND_CONFIG["eh_datacenter"], p.years)}


def _register_staged_hubs() -> None:
    """The staged H2 hub and microgrid (``eh_staged_hubs.py``, generic-site
    E2E H1/M1) add themselves to the registries above. Loaded by file path
    like this module; it gets a view of this module's names, never imports
    it."""
    import importlib.util
    import pathlib
    import types

    path = pathlib.Path(__file__).resolve().with_name("eh_staged_hubs.py")
    if not path.is_file():           # this module copied on its own (a test's tmp dir)
        return
    spec = importlib.util.spec_from_file_location("_eh_staged_hubs", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.register(types.SimpleNamespace(**globals()))


_register_staged_hubs()


def _register_ammonia() -> None:
    """The ammonia hub (``eh_ammonia.py``, grid-to-process ticket 05) adds itself to the registries,
    after the staged hubs it starts from."""
    import importlib.util
    import pathlib
    import types

    path = pathlib.Path(__file__).resolve().with_name("eh_ammonia.py")
    if not path.is_file():           # this module copied on its own (a test's tmp dir)
        return
    spec = importlib.util.spec_from_file_location("_eh_ammonia", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.register(types.SimpleNamespace(**globals()))


_register_ammonia()


def _register_concentrator() -> None:
    """The mining concentrator (``eh_concentrator.py``, grid-to-process ticket 10) adds itself to the
    registries."""
    import importlib.util
    import pathlib
    import types

    path = pathlib.Path(__file__).resolve().with_name("eh_concentrator.py")
    if not path.is_file():           # this module copied on its own (a test's tmp dir)
        return
    spec = importlib.util.spec_from_file_location("_eh_concentrator", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.register(types.SimpleNamespace(**globals()))


_register_concentrator()

#: Templates that ship price series (`price_series/`, minted at create; IPP ticket 02): id →
#: a writer of the directory, called by `write_sidecars`.
PRICE_SERIES: dict = {}
#: Templates that ship pre-built sensitivity cases (IPP ticket 04): id → a builder of the
#: `cases.json` document (declared changes, data only until the sensitivities slice, S5).
CASES: dict = {}
CASES_FILE = "cases.json"


def _register_ipp() -> None:
    """The renewables IPP (``eh_ipp.py``, IPP renewables + BESS ticket 03)."""
    import importlib.util
    import pathlib
    import types

    path = pathlib.Path(__file__).resolve().with_name("eh_ipp.py")
    if not path.is_file():           # this module copied on its own (a test's tmp dir)
        return
    spec = importlib.util.spec_from_file_location("_eh_ipp", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.register(types.SimpleNamespace(**globals()))


_register_ipp()

# ── Grid-readiness markings (DC grid readiness 02, UX review) ───────────────
#
# The connection limits the grid-readiness scorecard checks against that no
# grid code here states: the connection ramp limit, the oscillation limit,
# the PoC Link's efficiency, the PoC fault level and the reliability goal.
# They are ledger rows like every other template assumption, so the project
# flow lists them "to check"; each names the flow section and field it
# belongs to (``section``, ``panel``, ``component``, ``entity``, ``field``,
# the flow's target shape). The scorecard reads its limits from these rows
# and marks a row ``assumed`` while its source is not "code". All values are
# placeholders until the network operator's connection offer arrives.

#: A connection ramp limit of 10 % of the connection capacity per minute.
RAMP_SHARE_PER_MIN = 0.10
#: Peak-to-peak oscillation limit, % of the connection, in the band of concern.
OSCILLATION_LIMIT_PCT = 1.0
OSCILLATION_BAND_HZ = (0.1, 2.0)

#: tid → (import Link, connection MW, PoC Link efficiency, PoC bus, PoC Sk MVA
#: or None, LOLE goal h/yr or None). Pinned against the built networks by
#: tests/test_grid_readiness.py.
_GRID_READINESS_SITE = {
    "eh_datacenter": ("grid_import", 40.0, 0.995, "grid", 250.0, 3.0),
    "eh_datacenter_staged": ("grid_import", _DC_POC_MW, 1.0, "grid", 250.0, 3.0),
    "eh_h2_hub": ("grid_import", 200.0, 0.995, "grid", 5000.0, None),
    "eh_h2_hub_staged": ("grid_import", 200.0, 1.0, "grid", 5000.0, None),
    "eh_microgrid": ("subsea_tie", 20.0, 0.97, "mainland", None, 3.0),
    "eh_microgrid_staged": ("subsea_tie", 20.0, 0.97, "mainland", None, 3.0),
}


def _gr_row(item, label, value, unit, note, section, component=None, entity=None, field=None,
            panel=None) -> dict:
    return {"item": item, "label": label, "value": value, "unit": unit, "source": "assumed",
            "note": note,
            "section": section, "panel": panel, "component": component, "entity": entity,
            "field": field or item}


#: The templates whose backup engines burn pipeline gas.
GAS_ENGINE_SITES = ("eh_datacenter", "eh_datacenter_staged")
#: A failure of the gas supply line stops every gas engine at once; the draws do not model it yet.
_GAS_LINE_NOTE = (". The study's figure leaves out failures of the gas supply line, which would stop all gas gensets "
                  "at once")


def lole_goal_row(lole: float, extra: str = "") -> dict:
    """The assumed reliability-goal row: the recommended pack's target_lole_h."""
    return _gr_row("lole_goal", "Reliability goal (LOLE)", lole, "h/yr",
                   f"assumed: the recommended pack's target_lole_h ({lole:g} h/yr); the "
                   f"reliability study certifies the site against it{extra}", "scenarios",
                   None, None, "target_lole_h", panel="simparams")


def connection_ramp_row(link: str, mw: float) -> dict:
    """The assumed connection ramp row: ``RAMP_SHARE_PER_MIN`` of the ``mw`` connection per minute."""
    return _gr_row("connection_ramp", "Connection ramp limit", round(RAMP_SHARE_PER_MIN * mw, 6), "MW/min",
                   f"assumed: {RAMP_SHARE_PER_MIN:.0%} of the {mw:g} MW connection per minute; RfG/DCC "
                   "set no ramp limit for a load connection, so this is a placeholder of the order a "
                   "network operator writes into a connection offer for large loads", "connection",
                   "Link", link)


#: The grid-connected templates outside ``_GRID_READINESS_SITE``: their import link and its capacity (MW). Each
#: still carries the connection ramp row, since the study basis reads the ramp limit from it (DC40C-RAMP (a)):
#: without one it would fall back to the PQ profile's ramp, which is not scaled to the connection.
_RAMP_ONLY_SITE = {
    "eh_ammonia_staged": ("grid_import", 200.0),
    "eh_concentrator_staged": ("grid_import", 35.0),
    "eh_ipp_hybrid": ("grid_import", 20.0),
}


#: Said of the data centre's fault level (E6-18): it decides the flicker result.
_FAULT_LEVEL_NOTE = dict.fromkeys(("eh_datacenter", "eh_datacenter_staged"), (
    ". Very weak for 132 kV, and below the 3,000 MVA the app assumes at this voltage when no value is given. "
    "The flicker result rests on it, and a low value is the safe side only there: for the switchgear a high one is. "
    "Ask the grid operator for the minimum and the maximum fault level"))


def grid_readiness_ledger(template_id: str) -> list[dict]:
    """The template's grid-readiness ledger rows (only the ramp row for a ``_RAMP_ONLY_SITE`` template)."""
    if template_id in _RAMP_ONLY_SITE:
        return [connection_ramp_row(*_RAMP_ONLY_SITE[template_id])]
    link, mw, eff, bus, sk, lole = _GRID_READINESS_SITE[template_id]
    rows = [
        connection_ramp_row(link, mw),
        _gr_row("oscillation", "Power oscillation limit", OSCILLATION_LIMIT_PCT, "% of connection, peak-to-peak",
                f"assumed: peak-to-peak power oscillation at most {OSCILLATION_LIMIT_PCT:g} % of the "
                f"connection in the {OSCILLATION_BAND_HZ[0]:g}-{OSCILLATION_BAND_HZ[1]:g} Hz band "
                "(forced-oscillation concern for large loads, NERC 2025 large-loads white paper); "
                "no code value", "connection", "Link", link),
        _gr_row("import_efficiency", "Import efficiency", eff, "p.u.",
                f"assumed: the {link} Link's efficiency (losses = 1 - efficiency); what reaches the "
                "site side of the PoC Link. Losses further in (transformers, UPS) are not in it",
                "connection", "Link", link, "efficiency"),
    ]
    if sk is not None:
        rows.append(_gr_row("fault_level", "Fault level at the connection point", sk, "MVA",
                            f"assumed: short-circuit power at the PoC ({bus}); the SCR and "
                            "rapid-voltage-change screenings read it" + _FAULT_LEVEL_NOTE.get(template_id, ""),
                            "connection", "Bus", bus,
                            "eh_sk_mva"))
    if lole is not None:
        rows.append(lole_goal_row(lole, _GAS_LINE_NOTE if template_id in GAS_ENGINE_SITES else ""))
    return rows


for _tid in (_GRID_READINESS_SITE.keys() | _RAMP_ONLY_SITE.keys()) & TEMPLATE_META.keys():   # staged hubs: when registered
    TEMPLATE_META[_tid]["ledger"] = [*(TEMPLATE_META[_tid].get("ledger") or []),
                                     *grid_readiness_ledger(_tid)]

if "eh_concentrator_staged" in TEMPLATE_META:
    # Registered outside _GRID_READINESS_SITE, but its Goal card and study use the pack's
    # target too (template-e2e 41): read it from the pack, not a copy.
    from services.reliability_goal import pack_target_lole_h as _pack_lole

    _meta = TEMPLATE_META["eh_concentrator_staged"]
    _lole = _pack_lole(_meta["recommended_archetype"])
    if _lole is not None:
        _meta["ledger"] = [*_meta["ledger"], lole_goal_row(_lole)]

for _tid in GAS_ENGINE_SITES:
    if _tid in TEMPLATE_META:
        TEMPLATE_META[_tid]["ledger"] = [*TEMPLATE_META[_tid]["ledger"],
                                         *grid_supply_outage_ledger(),
                                         BESS_ROLE_LEDGER_ROW]

# Sidecar file names copied by POST /api/projects/from_template/<id>.
META_FILE = "eh_template.json"
STRESS_FILE = "adequacy_stress_scenarios.json"
SOLVER_FILE = "solver_config.json"
SIDECAR_FILES = (META_FILE, STRESS_FILE, SOLVER_FILE)
# Written only for the templates in ISLAND_CONFIG.
ISLAND_FILE = "island_config.json"
# services.adequacy.stress.SCHEMA — not imported, so this module loads
# without the backend's packages at import time. A test pins the two equal.
SCHEMA = 1


def _loads(kind: str, *names: str, component: str = "Load") -> list[dict]:
    return [{"component": component, "name": name, "kind": kind} for name in names]


_DC_LOADS = [*_loads("it", "it_load"), *_loads("cooling", "cooling"), *_loads("offices", "offices")]
_ISLAND_LOADS = [*_loads("residential", "residential"), *_loads("hospital", "hospital_load")]
_HUB_LOADS = [*_loads("process", "process_load"), *_loads("electrolysis", "electrolyser", component="Link")]
_HUB_LOADS_STAGED = [*_HUB_LOADS, *_loads("electrolysis", "electrolyser_new_{year}", component="Link")]
#: What each electrical load of a template is, written as ``site.loads`` (``services/site_facts.py``, the only
#: reader). A template without an electrical load has none.
SITE_LOADS: dict[str, list[dict]] = {
    "eh_datacenter": _DC_LOADS, "eh_datacenter_staged": _DC_LOADS,
    "eh_microgrid": _ISLAND_LOADS, "eh_microgrid_staged": _ISLAND_LOADS,
    "eh_h2_hub": _HUB_LOADS, "eh_h2_hub_staged": _HUB_LOADS_STAGED,
    "eh_ammonia_staged": [*_HUB_LOADS_STAGED, *_loads("process", "haber_bosch", component="Link")],
    "eh_concentrator_staged": [
        *_loads("process", "crusher", "mill_1", "mill_2", "mill_3", "flotation", "flotation_2035", component="Link"),
        *_loads("other", "site_services")],
}

#: What a template delivers besides power: the Load that takes it, with its unit and whether a store of the same product
#: may bridge an outage. Written as ``site.products``.
SITE_PRODUCTS: dict[str, dict] = {
    **dict.fromkeys(("eh_h2_hub", "eh_h2_hub_staged"),
                    {"load": "h2_offtake", "label": "Hydrogen", "unit": "MWh", "store_may_bridge": True}),
    "eh_ammonia_staged": {"load": "nh3_delivery", "label": "Ammonia", "unit": "MWh", "store_may_bridge": True},
    "eh_concentrator_staged": {"load": "shipments", "label": "Concentrate", "unit": "t", "store_may_bridge": True},
}


def _site_goals(template_id: str) -> list[dict]:
    """The goals the app proposes, written as ``site.goals``. All are assumptions until the user sets one."""
    goals = []
    if SITE_LOADS.get(template_id) is _ISLAND_LOADS:  # the hospital; elsewhere the site type proposes the hours of all load
        goals.append({"index": "lole", "subject": "critical_load", "limit": 3.0,
                      "why": "3 hours a year for the critical load, the app's default"})
    if template_id in SITE_PRODUCTS:
        goals.append({"index": "share_delivered", "subject": "product", "product": SITE_PRODUCTS[template_id]["load"],
                      "limit": 0.99, "share_of": "contract",
                      "why": "99 % of the contracted yearly amount, the app's default"})
    if template_id == "eh_ipp_hybrid":
        goals.append({"index": "share_delivered", "subject": "export", "limit": 0.97, "share_of": "no_failures",
                      "why": "97 % of what the plant as first sized delivers without failures, the app's default"})
    return goals


def template_meta(template_id: str, planning: Planning | None = None, *, load_spec=None) -> dict:
    """The template's ``eh_template.json`` content for ``planning`` (None or
    the example's own years: the shipped metadata)."""
    import copy

    p = _planned(template_id, planning)
    if p is None:
        meta = copy.deepcopy(TEMPLATE_META[template_id])
    else:
        meta = _PLANNED_META[template_id](p, load_spec)
        if template_id in _GRID_READINESS_SITE or template_id in _RAMP_ONLY_SITE:
            meta["ledger"] = [*meta["ledger"], *grid_readiness_ledger(template_id)]
    if template_id in _META_BUILT:
        _META_BUILT[template_id](meta)
    if template_id in ("eh_datacenter", "eh_datacenter_staged"):
        meta["ledger"] = [*meta.get("ledger", []), gas_price_row(load_spec), genset_methane_row(load_spec)]
    meta["ledger"] = [*meta.get("ledger", []), *outage_ledger(template_id)]
    meta["ledger"] = [*meta.get("ledger", []), *candidate_ledger(template_id, p, load_spec)]
    meta["ledger"] = [*meta.get("ledger", []), *_finance_ledger(template_id, p, meta)]
    meta["site"] = {
        "loads": copy.deepcopy(SITE_LOADS.get(template_id, [])),
        "products": [dict(SITE_PRODUCTS[template_id])] if template_id in SITE_PRODUCTS else [],
        "goals": _site_goals(template_id)}
    return meta


def _finance_ledger(template_id: str, planning: Planning | None, meta: dict) -> list[dict]:
    """The ledger rows for the finance defaults a template ships
    (WALK-IMPROVE-1 b) that its own ledger does not state already."""
    fin = solver_config(template_id, planning).get("finance")
    if not fin:
        return []
    have = {r.get("item") for r in meta.get("ledger", [])}
    rows = []
    if template_id == "eh_datacenter":
        first = min(fin["cod_by_asset"].values())[:4]
        rows += [
            {"item": "import tariff", "value": f"{DC_TARIFF['id']}: network energy charge "
                                               "35 EUR/MWh 08-20 h, 20 EUR/MWh otherwise",
             "source": "synthetic",
             "note": "as the staged campus: an illustrative network-use charge on the metered "
                     "import, on top of the wholesale price the grid supply carries; no demand "
                     "charge (the template models one week); clock UTC; replace with the site's "
                     "tariff; synthetic, illustrative"},
            {"item": "finance inputs",
             "value": f"this template's own: nominal EUR, escalation 2 %/yr, all equity at "
                      f"{fin['wacc_nominal'] * 100:g} %, close {fin['financial_close']}, "
                      f"{fin['analysis_years']} years",
             "source": "assumed",
             "note": f"every asset in service on {first}-01-01; the week weighs a year and "
                     f"stands for each operating year, so nothing is annualised"},
            {"item": "existing campus",
             "value": ", ".join(a for a in DC_EXISTING) + ": overnight cost 0",
             "source": "assumed",
             "note": "in service and sunk: no capex in the case; the candidates the plan "
                     "builds are the investments. The solve is unchanged"}]
    if "tax" not in have and fin.get("tax_pack_id") == TAX_DEFAULT["tax_pack_id"]:
        rows.append({
            "item": "tax",
            "value": f"German corporate tax (pack eu_de), Hebesatz {fin['hebesatz_pct']:g} %",
            "source": "assumed",
            "note": "a stand-in: the template is priced in EUR on German data; pick your "
                    "country's tax rule. Depreciation straight line by the BMF AfA-Tabelle AV "
                    "(2000): 3.1.2 Stromerzeugung 19 years, 3.1.3 Akkumulatoren 10, 3.1.5 "
                    "Windkraftanlagen 16, 3.1.6 Photovoltaikanlagen 20; assets it does not list "
                    "assumed, network lifetime, else 20 years. Hebesatz: Destatis 2023 average "
                    "407 %, rounded to 400 %"})
    return rows


def _base_island(template_id: str, planning: Planning | None = None) -> dict | None:
    p = _planned(template_id, planning)
    if p is not None and template_id in _PLANNED_ISLAND:
        return _PLANNED_ISLAND[template_id](p)
    return ISLAND_CONFIG.get(template_id)


def island_config(template_id: str, planning: Planning | None = None,
                  load_spec=None) -> dict | None:
    """The template's island sidecar for ``planning``, or None when it has
    none. A ``load_spec`` whose backup is not ``genset`` (DC 03) gets the
    sidecar of the campus built in that mode (``_dc_backup``)."""
    if load_spec is None or getattr(load_spec, "backup", None) is None \
            or load_spec.backup.mode == "genset":
        return _base_island(template_id, planning)
    genset = load_spec.model_copy(update={"backup": load_spec.backup.model_copy(
        update={"mode": "genset"})})
    n = (BUILDERS[template_id](load_spec=genset) if planning is None
         else BUILDERS[template_id](load_spec=genset, planning=planning))
    island, _sizing = _dc_backup(n, template_id, load_spec, planning)
    return island


def candidate_ledger(template_id: str, planning: Planning | None, load_spec) -> list[dict]:
    """The assumed rows of the candidates ``load_spec`` offers, only on a data centre (DC study chains 02, 42
    and 03; off by default): the create path's rows, and the ones a candidate edit puts back (DC COH 12b). A
    staged plan names the first period's unit."""
    if template_id not in ("eh_datacenter", "eh_datacenter_staged"):
        return []
    first = (planning or NATIVE_PLANNING[template_id]).years[0] if template_id == "eh_datacenter_staged" else None

    def entity(unit: str) -> str:
        return unit if first is None else f"{unit}_{first}"

    rows: list[dict] = []
    if _ccgt_offered(load_spec):
        rows += ccgt_ledger(entity("ccgt_new"))
    if _scgt_offered(load_spec):
        rows += scgt_ledger(entity("scgt_new"))
    if _fuel_cell_kind(load_spec):
        rows += fuel_cell_ledger(_fuel_cell_kind(load_spec), entity("fuel_cell_new"))
    return rows


#: The pack row each candidate's cost comes from (DC COH 12b): its overnight cost.
_CANDIDATE_COST_ROW = {"ccgt": f"{CCGT_TECH}.investment.overnight", "scgt": f"{SCGT_TECH}.investment.overnight",
                       "sofc": "sofc.stack.overnight", "pem": "pemfc.stack.overnight"}


def candidate_cost_source(unit: str, kind: str | None = None) -> dict:
    """Where a candidate's assumed cost comes from (DC COH 12b), for the Backup and power card:
    ``{"text", "illustrative"}``, the text being the defaults pack, the cost row's own label and the
    publisher it cites with that row's year, separated by "·" (the card adds the source word). ``kind`` picks
    the fuel cell's row (the solid oxide one while it is off)."""
    from services.library.defaults_pack.loader import load_defaults_pack

    key = _CANDIDATE_COST_ROW[(kind or "sofc") if unit == "fuel_cell" else unit]
    row = load_defaults_pack(TEMPLATE_PACK_VERSION).value(key)
    cited = str(row.source or "").split(",")[0].strip() or "no source named"
    year = f" ({row.source_year})" if row.source_year else ""
    return {"text": " · ".join([f"Defaults pack {TEMPLATE_PACK_VERSION}", str(row.label), f"{cited}{year}"]),
            "illustrative": bool(row.illustrative)}


def write_sidecars(out_dir, template_id: str, planning: Planning | None = None, *,
                   load_spec=None) -> None:
    """Write the template's metadata and stress registry beside network.nc,
    and its island sidecar when it has one, for ``planning`` on a staged
    example (None: the example's own years)."""
    import json
    import pathlib

    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / META_FILE).write_text(json.dumps(
        template_meta(template_id, planning, load_spec=load_spec), indent=2,
        sort_keys=True) + "\n")
    (out_dir / STRESS_FILE).write_text(json.dumps(
        {"__schema__": SCHEMA, "scenarios": STRESS_SCENARIOS[template_id], **_stress_bundle(template_id)},
        indent=2, sort_keys=True) + "\n")
    (out_dir / SOLVER_FILE).write_text(json.dumps(
        _with_fuel_cell_owned(_with_ccgt_degradation(solver_config(template_id, planning), template_id, planning,
                                                     load_spec), template_id, planning, load_spec),
        indent=2, sort_keys=True) + "\n")
    if template_id in PRICE_SERIES:
        PRICE_SERIES[template_id](out_dir, _planned(template_id, planning))
    if template_id in CASES:
        (out_dir / CASES_FILE).write_text(
            json.dumps(CASES[template_id](), indent=1, ensure_ascii=False) + "\n")
    island = island_config(template_id, planning, load_spec=load_spec)
    if island is not None:
        (out_dir / ISLAND_FILE).write_text(json.dumps(island, indent=2, sort_keys=True) + "\n")
