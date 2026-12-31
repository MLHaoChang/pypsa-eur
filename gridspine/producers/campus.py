"""Draft a campus description from a solved hub project (plan C1, stage B).

The capacity-expansion model gives the campus's AC buses and their nominal
voltages, the Links between them, and every asset with its optimised
capacity. It gives no impedances, no inverter ratings and no grid fault
level. ``draft_campus`` writes the campus YAML (``gridspine.ingest.campus``)
from what the model gives. Every value says where it comes from
(``schema.sources``): ``result`` for a size the solve chose, ``project`` for
the project's own input, ``calculated`` where an assumed factor comes in, and
``assumed`` for what the draft has to supply itself: a typical value, for the
engineer to replace.

The draft is the same file a user-supplied single line would be. "Generate,
then edit" and "supply your own" are therefore one path.

Translation, in the order the draft is built:

* **PCC.** The bus marked ``eh_poc``. Its fault level is the bus's
  ``eh_sk_mva`` if the project has one, else ``TYPICAL_SK_MVA`` for its
  voltage class. ``sk_min`` is taken equal to ``sk_max``, because no
  separate minimum is known. Generators on the PCC bus with a grid carrier
  (``GRID_CARRIERS``) *are* the grid and become no unit. When the PCC is
  joined to the campus only by Links, and every one is a normally open
  tie (``p_max_pu`` 0, so it never imports), the draft marks the PCC
  ``tie_normally_open`` and writes the ties' summed rating (they may all
  close together) as the connection capacity ``p_connection_mw``: the
  study's P_ref would otherwise be the peak import, which is 0. A Line or
  Transformer at the PCC conducts, so then the draft writes neither, and
  the study uses the peak import.
* **Buses.** Every AC bus keeps its ``v_nom``. Buses of other carriers (H2,
  heat) are not electrical and are left out.
* **Links between AC buses.**
  - At different voltages, a link becomes a **transformer**. It is rated at
    its optimised capacity over the sizing power factor ``SIZING_PF``,
    rounded **up** to the next size in ``STANDARD_MVA``, with typical
    impedance and losses for its size class (``_TRAFO_CLASS``).
  - At the same voltage, a link becomes a short **bus tie**.
  - Links whose ``physical_connection`` holds the same text are **one**
    connection: one cable or transformer, sized for its larger direction,
    which names every link it stands for (``pypsa_names``). Links in
    opposite directions between the same two buses that do not say so stay
    one element each and are listed (``unstated_connections``).
  - A drafted transformer has **no tap block** (plans C13, C15): it sits at
    its rated ratio, and the investment study never moves its taps until
    the engineer adds the unit's tap data.
* **A Link from an AC bus to another carrier** (an electrolyser, a heat
  pump) is power drawn from that bus, so it becomes a **load** at its
  optimised capacity.
* **A Link from another carrier into an AC bus** is a source on that bus,
  typed in this order: ``eh_role`` ``fuel_cell``; its carrier
  (``LINK_SOURCE_KIND``, then ``CARRIER_KIND``); and a Link from an H2
  bus (the GUI's fuel cell, carrier ``H2``). A fuel cell becomes a
  ``fuel_cell``, an inverter-based source with the drafted inverter's
  data, and an engine (a gas or hydrogen engine Link) a ``genset``. Its
  rating is the AC side, its optimised capacity times its efficiency, and
  its hourly power is what it delivers there (``p1``). An unknown carrier
  is refused with its name, as for a generator. A grid-forming fuel cell
  counts as GFM in gridspine's island checks, but the hub's island LP
  (the backend's ``services/solver/island.py``) gives GFM credit to
  batteries only; neither the fuel cell nor its H2 Store enters the island
  energy or fuel-autonomy checks.
* **Lines** become cables with their own r, x and b, the capacitance taken
  from b at the network's frequency.
* **Frequency**: ``f_hz`` as stated, else the network's
  (``ingest.frequency``), else 50 (``campus_f_hz``'s rule: 50 or 60). It sets both the campus's
  ``f_hz`` and the b-to-capacitance conversion, so the two agree.
* **Generators** are typed by carrier (``CARRIER_KIND``). An unknown carrier
  is refused with its name, so the user can add it rather than have it
  silently become something else.
* **StorageUnits** become ``bess``, with ``e_mwh = p_nom_opt * max_hours``.
* **A unit's MVA** is its MW over ``INVERTER_PF`` or ``GENSET_PF``; with
  island data, over the rated power factor its block states (``rated_mva``).
* **What stands already**: a generator, storage unit or source Link carries ``p_existing_mw``, the capacity it has
  before the plan (``_existing_mw``). The project says nothing of the kind for a load, so a load carries none.
* **Loads** are rated at their peak hour.
* An asset the expansion built at 0 MW (``P_TOL_MW`` or less: a solver
  leaves a remainder), or one that is switched off
  (``active`` False), is skipped and listed in ``CampusDraft.skipped``. A bus
  that only switched-off branches reach is left out with its elements.
* **Transformers, shunts, Stores and a Link's extra ports** are not drafted;
  each is listed (``_list_unread``), and ``_balance_note`` says what the
  hours miss without them.
* **Names** become canonical 12-character ids (``short_names``). Each
  element keeps its project name as ``pypsa_name``, which is how the hourly
  results find it (plan C2).

Duck-typed on the network object: only ``buses``, ``generators``,
``storage_units``, ``loads``, ``links``, ``lines``, ``loads_t`` and
``meta`` are read, and pypsa is never imported here.
``producers/pypsa_nodal.py`` stays the only module that loads a network file.
"""
import dataclasses
import math
import re

import numpy as np
import pandas as pd

from gridspine.ingest.campus import BUILD_YEAR, LIFETIME, LOAD_KIND, P_EXISTING, PYPSA_SHARE, SHARE_TOL, _share, campus_f_hz
from gridspine.ingest.frequency import kept_note, network_frequency
from gridspine.ingest.load_pf import (
    DRAWS_MW,
    LOAD_PF,
    PF_SAME,
    default_load_pf,
    endless_demand,
    left_out_mvar,
    link_draws,
    refuse_unusable_demand,
    stated_demands,
)
from gridspine.producers.service_years import in_service as row_in_service
from gridspine.producers.service_years import start_and_life
from gridspine.producers.unsolved_hours import has_unsolved_hours
from gridspine.schema.campus import (
    P_TOL_MW,
    PCC_TIE_OPEN,
    STANDARD_MVA,
    TIE_OPEN_TOL_MW,
    clipped,
    quoted,
    validate_hourly,
    validate_pcc,
)
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import ffr_sizing, preset_block, validate_unit_island
from gridspine.schema.network import MAX_NAME_LEN
from gridspine.schema.sources import ASSUMED, CALCULATED, PROJECT, RESULT
from gridspine.static.branch_years import LINKS_WAY_ON, in_service, named, years_text
from gridspine.static.campus_sc import default_lv_rating

#: Power factor a transformer is sized at, from the MW the expansion chose.
SIZING_PF = 0.95
#: Power factor an inverter is rated to deliver its MW at.
INVERTER_PF = 0.95
#: Rated power factor of a synchronous genset.
GENSET_PF = 0.8

#: Typical transformer data by size class. Each row is ``(upper MVA,
#: vk %, vkr %)``. vk follows the IEC 60076-5 Table 1 minimum short-circuit
#: impedances and was not checked against the text. vkr is a typical copper
#: loss for the class. No-load losses are ``PFE_KW_PER_MVA`` and
#: ``I0_PERCENT``. All are tagged ``assumed``.
_TRAFO_CLASS = (
    (0.63, 4.0, 1.2), (1.25, 5.0, 1.0), (2.5, 6.0, 0.9), (6.3, 7.0, 0.8),
    (25.0, 8.0, 0.6), (40.0, 10.0, 0.5), (63.0, 11.0, 0.4), (100.0, 12.5, 0.35),
    (math.inf, 12.5, 0.3),
)
PFE_KW_PER_MVA = 1.0
I0_PERCENT = 0.1

#: The grid's short-circuit power at the PCC when the project gives none, by
#: voltage class as ``(minimum kV, MVA, R/X)``.
TYPICAL_SK_MVA = ((220.0, 10000.0, 0.1), (60.0, 3000.0, 0.1), (10.0, 300.0, 0.3), (0.0, 50.0, 0.5))

#: Inverter and genset short-circuit data.
INVERTER_K_SC, INVERTER_RX_SC = 1.2, 0.1
GENSET_XD_PP, GENSET_RX_SC = 0.15, 0.07

#: A same-voltage bus tie: a short cable of typical MV data.
TIE_KM, TIE_R, TIE_X, TIE_C = 0.01, 0.0754, 0.11, 0.0

#: The island block a drafted converter or genset gets when the hub sidecar
#: does not name it (plan I1). Every value is tagged ``assumed``. The genset
#: ``load_step_max_pct`` stands in for the ISO 8528-5 class, which the user
#: enters from the standard; the panel asks for it.
_QU_DEFAULT = [[0.9, 0.33], [0.97, 0.0], [1.03, 0.0], [1.1, -0.33]]
DEFAULT_ISLAND = {
    "bess": {"control": "gfm_droop", "pf_rated": 0.95, "droop_pct": 4.0, "q_droop_pct": 4.0,
             "tau_f_s": 0.1, "i_max_pu": 1.2, "k_gfm_min": 1.0},
    "pv": {"control": "gfl_qu", "pf_rated": 0.95, "qu_points": _QU_DEFAULT},
    "fuel_cell": {"control": "gfl_qu", "pf_rated": 0.95, "qu_points": _QU_DEFAULT},
    "wind": {"control": "gfl_qu", "pf_rated": 0.95, "qu_points": _QU_DEFAULT},
    "genset": {"governor": "droop", "droop_pct": 4.0, "q_droop_pct": 4.0, "H_s": 1.5, "T_g_s": 0.5,
               "ramp_pu_per_s": 0.2, "start_s": 10.0, "sync_s": 5.0, "p_min_pu": 0.3,
               "load_step_max_pct": 50.0, "cos_phi_r": GENSET_PF,
               "xd_sat": 2.0, "excitation": "avr_pmg", "neutral_earthing": "solid"},
}
#: Untagged fields of an island block: enumerations, flags and names.
_UNTAGGED = ("control", "governor", "excitation", "neutral_earthing", "spinning", "unit_transformer",
             "transfers_on_islanding", "critical", "preset")

#: Link carriers that become a converter source (a fuel cell) when the Link
#: feeds an AC bus from another carrier. Other carriers go by ``CARRIER_KIND``.
LINK_SOURCE_KIND = {"fuel cell": "fuel_cell", "fuel_cell": "fuel_cell", "h2 fuel cell": "fuel_cell"}
GRID_CARRIERS = frozenset({"grid", "import", "grid_import", "electricity_import"})
CARRIER_KIND = {
    "solar": "pv", "pv": "pv", "solar rooftop": "pv", "solar-hsat": "pv",
    "wind": "wind", "onwind": "wind", "offwind": "wind", "offwind-ac": "wind", "offwind-dc": "wind",
    "gas": "genset", "diesel": "genset", "oil": "genset", "ocgt": "genset", "ccgt": "genset",
    "chp": "genset", "biomass": "genset", "biogas": "genset", "hydrogen engine": "genset",
}
_AC = frozenset({"AC", ""})


@dataclasses.dataclass
class CampusDraft:
    """``spec`` is the campus mapping, ready for ``build_campus`` or for
    writing as YAML. ``skipped`` holds a sentence per project element that
    the draft left out, and why, one for a frequency it assumed, and one when
    the hourly balance does not close or was not checked."""
    spec: dict
    skipped: list


def short_names(names, taken=()):
    """Canonical, unique ids of at most ``MAX_NAME_LEN`` characters, in input
    order. A collision keeps the stem and appends ``_2``, ``_3`` and so on."""
    used, out = set(taken), []
    for raw in names:
        base = re.sub(r"[^A-Za-z0-9_-]", "_", str(raw)).upper() or "X"
        cand, i = base[:MAX_NAME_LEN].rstrip("_-") or base[:MAX_NAME_LEN], 2
        while cand in used:
            suffix = f"_{i}"
            cand = base[: MAX_NAME_LEN - len(suffix)].rstrip("_-") + suffix
            i += 1
        used.add(cand)
        out.append(cand)
    return out


def _t(value, source=ASSUMED):
    return {"value": float(value), "source": source}


def _load_pf(n, stated, name, skipped) -> dict:
    """The tagged ``pf`` of one Load: the project's own demand (``stated``: ``ingest.load_pf.stated_demands``) at the
    peak, else the default. One power factor cannot hold a leading demand (1.0 instead) or Mvar that do not follow the
    MW; ``skipped`` names the load and the Mvar left out."""
    if name not in stated.index:
        return _t(LOAD_PF)
    d = stated.loc[name]
    pf = float(d["pf"]) if d["pf"] > 0 else 1.0
    if d["q_leading_mvar"] > 0:
        skipped.append(f"load {name}: a leading demand of {d['q_leading_mvar']:.3g} Mvar, which a campus load cannot "
                       f"have, is left out")
    if d["pf_lowest"] < pf - PF_SAME:
        skipped.append(f"load {name}: its reactive demand does not follow its MW. At power factor {pf:.3g} (its peak) "
                       f"up to {left_out_mvar(n, name, pf):.3g} Mvar of another hour is left out")
    return _t(pf, PROJECT)


def state_default_load_pf(units: dict) -> None:
    """Set each load's ``assumed`` power factor to its kind's default, in memory. For a draft whose ``load_kind`` was
    filled in after ``draft_campus``. A power factor with any other source stays."""
    for u in units.values():
        pf = u.get("pf")
        if u.get("kind") == "load" and isinstance(pf, dict) and pf.get("source") == "assumed":
            kind = u.get(LOAD_KIND)
            u["pf"] = _t(default_load_pf(kind.get("value") if isinstance(kind, dict) else kind))


def _sized(df, name, col="p_nom") -> str:
    """The source of ``_rating``: a size the solve chose, else the project's own."""
    return RESULT if _solved_size(df, name, col) else PROJECT


def _solved_size(df, name, col) -> bool:
    opt, extendable = f"{col}_opt", f"{col}_extendable"
    return bool(extendable in df.columns and bool(df.at[name, extendable]) and opt in df.columns
                and pd.notna(df.at[name, opt]))


def _marked(flag) -> bool:
    """True only for an explicit truthy tag. A bus added after the tag column
    exists carries NaN there, and ``bool(NaN)`` is True."""
    return bool(pd.notna(flag) and flag)


def _is_off(flag) -> bool:
    """True only for a readable False. Anything else (NaN, text) counts as in
    service, so a tie stays closed."""
    return bool(pd.notna(flag) and flag == 0)


def _switched_off(df, name) -> bool:
    return "active" in df.columns and _is_off(df.at[name, "active"])


def _in_service(df, what, skipped):
    """The names in ``df`` that are not switched off; the others go to
    ``skipped`` as they are met."""
    for name in df.index:
        if _switched_off(df, name):
            skipped.append(f"{what} {name}: switched off")
        else:
            yield name


def _ports(links) -> list:
    """The port numbers of the Links, as text: 0, 1 and any extra ones."""
    return [m[1] for m in (re.fullmatch(r"bus(\d+)", str(c)) for c in links.columns) if m]


def _links_at(n, bus) -> list:
    """The Links in service with a port at ``bus``."""
    links = n.links
    cols = [f"bus{k}" for k in _ports(links)]
    return [x for x in links.index if bus in list(links.loc[x, cols]) and not _switched_off(links, x)]


def _branch_ends(n, ac) -> list:
    """``(name, bus0, bus1, switched off)`` of each Line, Transformer and Link
    between two of the buses ``ac``."""
    ac, out = set(ac), []
    for tbl in ("lines", "transformers", "links"):
        df = getattr(n, tbl, pd.DataFrame())
        out += [(x, df.at[x, "bus0"], df.at[x, "bus1"], _switched_off(df, x)) for x in df.index
                if df.at[x, "bus0"] in ac and df.at[x, "bus1"] in ac]
    return out


def _reached(start, pairs) -> set:
    """The buses that the ``(bus, bus)`` pairs join to ``start``, and it."""
    out, todo = {start}, [start]
    near = {}
    for a, b in pairs:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    while todo:
        for b in near.get(todo.pop(), ()):
            if b not in out:
                out.add(b)
                todo.append(b)
    return out


def _rating(df, name, col="p_nom"):
    """The optimised capacity of an extendable asset, else its fixed capacity
    (``col`` is ``p_nom`` or, for lines, ``s_nom``)."""
    return float(df.at[name, f"{col}_opt" if _solved_size(df, name, col) else col])


def _existing_mw(n, tbl, name) -> float:
    """The MW of an asset that stand before the plan. The rule is the finance case's for its baseline
    (``services/results/baseline.plan_baseline`` in the app): an extendable asset has its starting size, or 0 when it
    is a later period's build; a fixed one stands only if it costs nothing (an ``overnight_cost`` of 0, or none typed
    and no ``capital_cost``)."""
    df = getattr(n, tbl)

    def num(col):
        v = df.at[name, col] if col in df.columns else None
        return float(v) if pd.notna(v) and math.isfinite(float(v)) else None

    size, typed = num("p_nom") or 0.0, num("overnight_cost")
    if "p_nom_extendable" in df.columns and bool(df.at[name, "p_nom_extendable"]):
        year = num("build_year")
        later = isinstance(n.snapshots, pd.MultiIndex) and year is not None and year > min(p for p, _ in _periods(n))
        return 0.0 if later else size
    return size if typed == 0.0 or (typed is None and not (num("capital_cost") or 0.0) > 0.0) else 0.0


#: A drafted size below this (MW) is named, for the user to check.
SMALL_MW = 1e-3


def _name_small(p, what, skipped):
    """Name an asset drafted below ``SMALL_MW``: meant, or left over by the solver."""
    if p < SMALL_MW:
        skipped.append(f"{what} is in the draft at {p * 1e3:g} kW: check whether it is meant")


def _standard_mva(s):
    for size in STANDARD_MVA:
        if size >= s - 1e-9:
            return size
    raise ContractError(f"a transformer of {s:.0f} MVA is above the largest standard size {STANDARD_MVA[-1]} MVA")


def _trafo_class(sn):
    for upper, vk, vkr in _TRAFO_CLASS:
        if sn <= upper:
            return vk, vkr


def _typical_sk(kv):
    for min_kv, sk, rx in TYPICAL_SK_MVA:
        if kv >= min_kv:
            return sk, rx


def _default_block(kind):
    return {f: v if f in _UNTAGGED else _t(v) if not isinstance(v, list) else
            {"value": [list(p) for p in v], "source": "assumed"}
            for f, v in DEFAULT_ISLAND[kind].items()}


def _preset_default(u, preset, skipped, uid):
    """The island block the project ``preset`` gives an unlisted unit, or
    None when it does not apply to the unit's kind (it then keeps
    ``DEFAULT_ISLAND``). FFR is sized from the drafted rating; a unit with
    none offers no FFR and keeps the default, recorded in ``skipped``."""
    block = preset_block(preset, u["kind"])
    if block is None:
        return None
    if block.get("control") == "gfl_fw":
        p = float(u["p_mw"]["value"])
        if not p > 0:
            skipped.append(f"{uid}: preset {preset} needs a rating, and the unit has none; it keeps the default block")
            return None
        block.update(ffr_sizing(p))
    block["preset"] = preset
    return block


def rated_mva(unit) -> float:
    """The MVA of a campus file unit: its MW over the rated power factor its
    island block states (``cos_phi_r`` of a genset, ``pf_rated`` of a
    converter), as the island plan rates it. A unit that states none, and a
    UPS, whose block has none, keeps ``GENSET_PF`` or ``INVERTER_PF``."""
    kind, block = unit["kind"], unit.get("island")
    values = validate_unit_island("island", kind, block)["values"] if block else {}
    pf = values.get("cos_phi_r", GENSET_PF) if kind == "genset" else values.get("pf_rated", INVERTER_PF)
    return float(unit["p_mw"]["value"]) / pf


def _retag(block, drop=()):
    """A validated island block (``schema/island.py``) back in the tagged
    file form, without the fields in ``drop``."""
    out = {f: {"value": v, "source": block["sources"][f]} for f, v in block["values"].items() if f not in drop}
    out.update({f: block[f] for f in _UNTAGGED if f in block})
    return out


def _attach_island(n, spec, island, pypsa_ids, skipped):
    """Copy the validated hub sidecar ``island`` into the drafted ``spec``
    (plan I1). ``pypsa_ids`` maps each drafted PyPSA name to its campus ids
    (several for a unit a DC 14 layout splits; each gets the block)."""
    units = spec["units"]
    known = set()
    for tbl in ("generators", "storage_units", "loads", "links"):
        known |= set(getattr(n, tbl, pd.DataFrame()).index)
    for name, block in island["units"].items():
        if name not in known:
            raise ContractError(f"island_config.units.{name}: the project has no component of that name")
        if name not in pypsa_ids:
            skipped.append(f"island data for {name}: the unit is not in the draft, so its island block is left out")
            continue
        it_load = (_translate(block["it_load"], pypsa_ids, f"the UPS {name}'s it_load", skipped, known)
                   if block["kind"] == "ups" else None)
        for uid in pypsa_ids[name]:          # every split unit of a DC 14 layout gets the block
            u = units[uid]
            if block["kind"] != u["kind"]:
                raise ContractError(
                    f"island_config.units.{name} says kind {block['kind']!r}, but the project drafts it as {u['kind']!r}")
            out = _retag(block, drop=("xd_pp",))
            if "xd_pp" in block["values"]:
                u["xd_pp"] = {"value": block["values"]["xd_pp"], "source": block["sources"]["xd_pp"]}
            if block["kind"] == "ups":
                # a split UPS (DC 14) protects the IT loads on its own compute board
                out["it_load"] = [i for i in it_load if units[i]["bus"] == u["bus"]] if PYPSA_SHARE in u else it_load
                if not out["it_load"]:
                    raise ContractError(f"island_config.units.{name}: none of the loads it protects is in the draft")
            u["island"] = out
    preset = island.get("preset")
    for uid, u in units.items():
        if "island" not in u and u["kind"] in DEFAULT_ISLAND:
            block = _preset_default(u, preset, skipped, uid) if preset else None
            u["island"] = block if block is not None else _default_block(u["kind"])
        if "s_mva" in u:
            u["s_mva"] = _t(rated_mva(u), CALCULATED)        # also where the pf is stated: the division is ours
    req = island["requirements"]
    out = draft_requirements(req)
    if req["ride_through_storage"]:
        rts = _translate(req["ride_through_storage"], pypsa_ids, "ride_through_storage", skipped, known)
        if rts:
            out["ride_through_storage"] = rts
    spec["island"] = out


def draft_requirements(req) -> dict:
    """The campus file's block of the island requirements ``req`` (validated), without
    ``ride_through_storage``, which needs the drafted units."""
    out = _retag(req)
    out.update(scenarios=list(req["scenarios"]), linearised_uc=req["linearised_uc"],
               gfl_min_case=req["gfl_min_case"],
               frequency_limits={k: _retag(v) for k, v in req["frequency_limits"].items()})
    return out


def _translate(names, pypsa_ids, what, skipped, known):
    """Campus ids for PyPSA ``names``. A name the project lacks is refused; a
    name the draft skipped is listed. The built campus then checks each
    id's kind."""
    out = []
    for x in names:
        if x not in known:
            raise ContractError(f"island_config {what}: the project has no component {x!r}")
        if x in pypsa_ids:
            out.extend(pypsa_ids[x])
        else:
            skipped.append(f"{what}: {x} is not in the draft, so it is left out")
    return out


# ── deployment units (DC 14): the critical bus expanded into a unit tree ────

#: A unit feeder: one MV radial cable per unit, the bus tie's typical MV data
#: with a typical XLPE capacitance. Assumed.
FEEDER_R, FEEDER_X, FEEDER_C = TIE_R, TIE_X, 200.0
#: Load classes and the lumped loads a layout splits, with their id tags.
LAYOUT_CLASS_TAG = {"compute": "CMP", "support": "SUP", "chillers": "CHL", "mechanical": "MEC"}
LAYOUT_SOURCE_TAG = {"it_load": "IT", "cooling": "CO", "offices": "OF"}
#: The non-IT and office loads, by the names the DC templates write, on the feeder's MV bus.
LAYOUT_MV_LOADS = ("cooling", "offices")
#: The storage a layout splits over the compute buses (owner C4); any other
#: StorageUnit on the critical bus is refused by name.
LAYOUT_STORAGE = re.compile(r"\A(ups_battery|bess_new|bess_smoothing_new|bess_new_\d{4})\Z")
LAYOUT_MAX_COUNT = 99
LAYOUT_TOL = 1e-9
_LAYOUT_UNIT = re.compile(r"\A(du(0[1-9]|[1-9][0-9])|core)\Z")
_STORAGE_TAGS = "123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _layout_num(where, v, *, top=math.inf):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 < v <= top:
        bound = f"(0, {top:g}]" if math.isfinite(top) else "> 0 and finite"
        raise ContractError(f"{where} must be a number {bound}, got {v!r}")
    return float(v)


def _layout_keys(where, d, allowed):
    if not isinstance(d, dict) or not d:
        raise ContractError(f"{where}: expected a non-empty mapping, got {d!r}")
    unknown = sorted(set(map(str, d)) - set(allowed))
    if unknown:
        raise ContractError(f"{where}: unknown key(s) {unknown}; allowed {sorted(allowed)}")


def check_layout(layout) -> dict:
    """The deployment-unit ``layout`` of ``draft_campus``, checked before
    anything is drafted: ``{"feeder_km": km, "units": {unit: {class: {"count",
    "mva", "lv_kv", "z_pct", "loads": {source: fraction}}}}}`` with units
    ``du01`` … ``du99`` and ``core``. Each source's fractions over every unit
    and class sum to 1 within ``LAYOUT_TOL``, so the split conserves it. A
    malformed layout is refused naming the unit, class and field."""
    _layout_keys("layout", layout, ("feeder_km", "units"))
    _layout_num("layout.feeder_km", layout.get("feeder_km"))
    units = layout.get("units")
    if not isinstance(units, dict) or not units:
        raise ContractError(f"layout.units: expected a non-empty mapping, got {units!r}")
    bad = sorted(str(u) for u in units if not _LAYOUT_UNIT.match(str(u)))
    if bad:
        raise ContractError(f"layout.units: unknown unit(s) {bad}; a unit is du01 … du99 or core")
    if not any(u != "core" for u in layout["units"]):
        raise ContractError("layout.units: at least one deployment unit (du01 …)")
    totals = dict.fromkeys(LAYOUT_SOURCE_TAG, 0.0)
    for unit, classes in layout["units"].items():
        _layout_keys(f"layout.units.{unit}", classes, LAYOUT_CLASS_TAG)
        if unit == "core" and "compute" in classes:
            raise ContractError("layout.units.core.compute: the core has no compute class; IT sits on the "
                                "deployment units, beside the storage split over their compute buses")
        for cls, spec in classes.items():
            where = f"layout.units.{unit}.{cls}"
            _layout_keys(where, spec, ("count", "mva", "lv_kv", "z_pct", "loads"))
            count = spec.get("count")
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= LAYOUT_MAX_COUNT:
                raise ContractError(f"{where}.count must be a whole number in [1, {LAYOUT_MAX_COUNT}], got {count!r}")
            _layout_num(f"{where}.mva", spec.get("mva"))
            _layout_num(f"{where}.lv_kv", spec.get("lv_kv"))
            _layout_num(f"{where}.z_pct", spec.get("z_pct"), top=100.0)
            _layout_keys(f"{where}.loads", spec.get("loads"), LAYOUT_SOURCE_TAG)
            if "it_load" in spec["loads"] and cls != "compute":
                raise ContractError(f"{where}.loads.it_load: IT is carried only by a deployment unit's compute "
                                    "class, where the storage is split")
            for src, frac in spec["loads"].items():
                if isinstance(frac, bool) or not isinstance(frac, (int, float)) or not 0 <= frac <= 1:
                    raise ContractError(f"{where}.loads.{src} must be a fraction in [0, 1], got {frac!r}")
                totals[src] += frac
    for src, total in totals.items():
        if abs(total - 1.0) > LAYOUT_TOL:
            raise ContractError(f"layout: the fractions of {src} sum to {total!r} over the units, not 1")
    return layout


@dataclasses.dataclass
class _UnitTree:
    """What a layout replaces (D2): the critical bus, its one feeder Link and
    the IT Load on it, found from topology; ``cooling`` and ``offices`` on the
    feeder's MV bus and the storage split over the compute buses, matched by
    the names the DC templates write (``LAYOUT_MV_LOADS``, ``LAYOUT_STORAGE``)."""
    crit: str
    feeder: str
    mv: str
    loads: dict
    storage: list


def _unit_tree(n, ac) -> _UnitTree:
    """The components a layout replaces, or a ContractError naming every
    ambiguity and every component on the critical bus it would not place. A
    switched-off component is not looked at."""
    def in_service(df):
        return df[[not _is_off(f) for f in df["active"]]] if "active" in df.columns else df

    buses = n.buses
    crit = [b for b in buses.index if "eh_critical" in buses.columns and _marked(buses.at[b, "eh_critical"])]
    if len(crit) != 1 or crit[0] not in ac:
        raise ContractError(f"a deployment-unit layout needs exactly one AC bus marked eh_critical; found {crit or 'none'}")
    (c,) = crit
    elec = set(ac)
    links = in_service(n.links)
    feeders = [lk for lk in links.index if links.at[lk, "bus1"] == c and links.at[lk, "bus0"] in elec
               and links.at[lk, "bus0"] != c]
    if len(feeders) != 1:
        raise ContractError(f"a deployment-unit layout needs exactly one electrical Link feeding the critical bus {c!r}; "
                            f"found {feeders or 'none'}")
    (feeder,) = feeders
    mv = links.at[feeder, "bus0"]
    problems = []
    lds = in_service(n.loads)
    bus_of = lds["bus"].to_numpy()
    it = [str(x) for x in lds.index[bus_of == c]]
    if len(it) != 1:
        problems.append(f"the critical bus {c!r} must carry exactly one Load (IT); found {it or 'none'}")
    found = {"it_load": it[0] if len(it) == 1 else None}
    for name in LAYOUT_MV_LOADS:
        mask = lds.index == name
        hits = int(mask.sum())
        if hits != 1:
            problems.append(f"the MV bus {mv!r} must carry exactly one Load named {name!r}; found {hits}")
        elif bus_of[mask][0] != mv:
            problems.append(f"the Load {name!r} is on {bus_of[mask][0]!r}, not the feeder's MV bus {mv!r}")
        found[name] = name                    # the source and its Load share the name
    storage = []
    su = in_service(n.storage_units)
    for s in su.index:
        if su.at[s, "bus"] != c:
            continue
        if LAYOUT_STORAGE.match(str(s)):
            storage.append(s)
        else:
            problems.append(f"StorageUnit {s!r} on the critical bus is not one the layout places")
    gens = in_service(n.generators)
    problems += [f"Generator {g!r} on the critical bus is not placed by the layout"
                 for g in gens.index if gens.at[g, "bus"] == c]
    problems += [f"Link {lk!r} at the critical bus is not placed by the layout"
                 for lk in links.index if lk != feeder and c in (links.at[lk, "bus0"], links.at[lk, "bus1"])]
    ln = in_service(getattr(n, "lines", pd.DataFrame()))
    problems += [f"Line {x!r} at the critical bus is not placed by the layout"
                 for x in ln.index if c in (ln.at[x, "bus0"], ln.at[x, "bus1"])]
    if problems:
        raise ContractError("the deployment-unit layout cannot replace the critical bus: " + "; ".join(problems))
    return _UnitTree(c, feeder, mv, found, storage)


def _storage_unit(su, sname, bus, p, island, share=None):
    """A drafted StorageUnit; with ``share``, that fraction of it (DC 14)."""
    f = 1.0 if share is None else share
    hours = float(su.at[sname, "max_hours"])
    size = _sized(su, sname) if share is None else CALCULATED      # a share is the layout's, typical or not
    u = {"kind": "bess", "bus": bus, "pypsa_name": sname, "p_mw": _t(p * f, size),
         # 1 hour is PyPSA's own default, so nobody need have stated it
         "e_mwh": _t(p * hours * f, CALCULATED if hours == 1.0 else size), "s_mva": _t(p * f / INVERTER_PF, CALCULATED)}
    if share is not None:
        u[PYPSA_SHARE] = share
    if island and island["units"].get(sname, {}).get("kind") == "ups":
        u["kind"] = "ups"                        # the sidecar says so; a UPS feeds no fault
    else:
        u.update(k_sc=_t(INVERTER_K_SC), rx_sc=_t(INVERTER_RX_SC))
    return u


def _claim(eid, taken, what):
    if len(eid) > MAX_NAME_LEN or eid in taken:
        raise ContractError(f"the deployment-unit layout cannot name {what} {eid!r}: "
                            f"{'too long' if len(eid) > MAX_NAME_LEN else 'the draft already has that id'}")
    taken.add(eid)
    return eid


def _peak_load(n, lname, skipped) -> float:
    """A load's highest power, from the series the hourly results take (``_injection``): the served power of a solve,
    which has the plan's load growth in it, else the set point. A served power that is no number leaves the set point,
    and ``skipped`` says so."""
    try:
        return -float(_injection(n, "loads", "loads_t", lname, lname, solved=False).min())
    except (TypeError, ValueError):
        p_set = n.loads_t.p_set
        peak = float(p_set[lname].max() if lname in p_set.columns else n.loads.at[lname, "p_set"])
        skipped.append(f"load {lname}: in the draft at its set point, {peak:.1f} MW, because its solved power cannot be read")
        return peak


def _expand(n, spec, tree, layout, bus_ids, taken, pypsa_ids, skipped, island, stated_q):
    """Add the unit tree (D2) in place of the critical bus: the feeder's MV bus
    → one MV cable per unit → unit MV bus → one transformer per class
    instance → its LV bus → one load per lumped source at ``fraction /
    count`` of it, and the storage split evenly over the DU compute buses
    (owner C4)."""
    kv = float(n.buses.at[tree.mv, "v_nom"])
    mv_id = bus_ids[tree.mv]
    years = _years(n, n.links, tree.feeder)               # the unit tree stands while the feeder it replaces does
    bus_taken = set(bus_ids.values())
    peaks = {}
    for src, lname in tree.loads.items():
        peak = _peak_load(n, lname, skipped)
        if peak <= P_TOL_MW:
            skipped.append(f"load {lname}: never draws power")
        else:
            _name_small(peak, f"load {lname}", skipped)
            peaks[src] = peak
    pfs = {src: _load_pf(n, stated_q, tree.loads[src], skipped) for src in peaks}
    computes = []
    for unit, classes in layout["units"].items():
        u_ = unit.upper()
        ub = _claim(f"{u_}_MV", bus_taken, "the bus")
        spec["buses"][ub] = {"vn_kv": kv}
        group = sum(c["count"] * c["mva"] for c in classes.values())
        spec.setdefault("cables", {})[_claim(f"{u_}_FDR", taken, "the feeder")] = {
            "from_bus": mv_id, "to_bus": ub, "length_km": _t(layout["feeder_km"]),
            "r_ohm_per_km": _t(FEEDER_R), "x_ohm_per_km": _t(FEEDER_X), "c_nf_per_km": _t(FEEDER_C),
            "max_i_ka": _t(group / (math.sqrt(3) * kv), CALCULATED), **years}
        for cls, c in classes.items():
            tag = LAYOUT_CLASS_TAG[cls]
            _, vkr = _trafo_class(c["mva"])
            for k in range(1, c["count"] + 1):
                lb = _claim(f"{u_}_{tag}{k}", bus_taken, "the bus")
                spec["buses"][lb] = {"vn_kv": float(c["lv_kv"])}
                ka = default_lv_rating(c["lv_kv"])
                if ka is not None:
                    spec["buses"][lb]["ik_rated_ka"] = _t(ka)
                spec["transformers"][_claim(f"{lb}_T", taken, "the transformer")] = {
                    "hv_bus": ub, "lv_bus": lb, "sn_mva": _t(c["mva"]), "vn_hv_kv": _t(kv),
                    "vn_lv_kv": _t(c["lv_kv"]), "vk_percent": _t(c["z_pct"]), "vkr_percent": _t(vkr),
                    "pfe_kw": _t(PFE_KW_PER_MVA * c["mva"]), "i0_percent": _t(I0_PERCENT), **years}
                stem = f"{u_}{tag}{k}"
                for src, frac in c["loads"].items():
                    share = frac / c["count"]
                    if share <= 0 or src not in peaks:
                        continue
                    lname = tree.loads[src]
                    uid = _claim(f"{stem}_{LAYOUT_SOURCE_TAG[src]}", taken, "the load")
                    pypsa_ids.setdefault(lname, []).append(uid)
                    spec["units"][uid] = {"kind": "load", "bus": lb, "pypsa_name": lname,
                                          "p_mw": _t(peaks[src] * share, CALCULATED), "pf": dict(pfs[src]), PYPSA_SHARE: share}
                if cls == "compute" and unit != "core":
                    computes.append((lb, stem))
    su = n.storage_units
    built = []
    for sname in tree.storage:
        p = _rating(su, sname)
        if p <= P_TOL_MW:
            skipped.append(f"storage unit {sname}: built at 0 MW")
        else:
            _name_small(p, f"storage unit {sname}", skipped)
            built.append((sname, p))
    # check_layout puts every it_load fraction (summing to 1) on a DU compute
    # class, so there is always a compute bus to split the storage over.
    if len(built) > len(_STORAGE_TAGS):
        raise ContractError(f"the deployment-unit layout can split at most {len(_STORAGE_TAGS)} storage units")
    for j, (sname, p) in enumerate(built):
        share = 1.0 / len(computes)
        for lb, stem in computes:
            uid = _claim(f"{stem}_S{_STORAGE_TAGS[j]}", taken, "the storage unit")
            pypsa_ids.setdefault(sname, []).append(uid)
            spec["units"][uid] = {**_storage_unit(su, sname, lb, p, island, share),
                                  P_EXISTING: _t(min(_existing_mw(n, "storage_units", sname), p) * share)}
    skipped.append(f"deployment-unit layout: the critical bus {tree.crit} and its feeder {tree.feeder} are "
                   f"replaced by {sum(u != 'core' for u in layout['units'])} unit(s)"
                   f"{' and the core' if 'core' in layout['units'] else ''}")



#: The refusal of a reader that maps each project element to one campus unit.
SHARED_NOT_SUPPORTED = "not yet supported with a deployment-unit layout"


def unit_id_by_pypsa_name(units, what) -> dict:
    """``{pypsa_name: unit id}`` for a reader that needs one campus unit per
    project element. A ``pypsa_name`` shared by split units (DC 14) is
    refused, naming it, rather than mapped last-wins."""
    out, shared = {}, set()
    for uid, u in units.items():
        name = u.get("pypsa_name")
        if not name:
            continue
        if name in out:
            shared.add(name)
        out[name] = uid
    if shared:
        raise ContractError(f"{what}: {sorted(shared)} are split over several units; {SHARED_NOT_SUPPORTED}")
    return out


def units_by_pypsa_name(units) -> dict:
    """``{pypsa_name: [(unit id, share), ...]}`` for a reader that gives each
    campus unit its share of a project element: one ``(id, 1.0)`` for a
    lumped unit, every split unit of a DC 14 layout with its ``pypsa_share``.
    A name held by several units, or by one carrying a share, must have a
    share on each, summing to 1 within ``SHARE_TOL``; otherwise it is refused, naming the name and its
    units, rather than read at 1.0 each, which would count it several times."""
    groups = {}
    for uid, u in units.items():
        name = u.get("pypsa_name")
        if name:
            _share(f"units.{uid}", u)            # each share a number in (0, 1], NaN refused
            groups.setdefault(name, []).append((uid, u))
    out = {}
    for name, members in groups.items():
        if len(members) == 1 and PYPSA_SHARE not in members[0][1]:
            out[name] = [(members[0][0], 1.0)]
            continue
        ids = sorted(uid for uid, _ in members)
        if any(PYPSA_SHARE not in u for _, u in members):
            raise ContractError(f"units {ids} share pypsa_name {name!r}, but not each carries a "
                                f"{PYPSA_SHARE}; draft the campus again")
        out[name] = [(uid, float(u[PYPSA_SHARE])) for uid, u in members]
        total = math.fsum(share for _, share in out[name])
        if abs(total - 1.0) > SHARE_TOL:
            raise ContractError(f"units {ids} share pypsa_name {name!r}, but their {PYPSA_SHARE} "
                                f"sum to {total!r}, not 1; draft the campus again")
    return out


def _pu_limit(n, lname, attr, default) -> pd.Series:
    """The Link's per-unit limit ``attr`` in each snapshot: its series, else its fixed value, else ``default``."""
    frame = getattr(getattr(n, "links_t", None), attr, pd.DataFrame())
    if lname in frame.columns:
        return frame[lname].astype(float).reindex(n.snapshots)
    return pd.Series(float(n.links.at[lname, attr]) if attr in n.links.columns else default, index=n.snapshots)


def _never_conducts(n, lname, per_snapshot=False):
    """True when the Link's per-unit limits hold it at 0 MW in every hour: a
    normally open tie (the draft's rule).

    ``per_snapshot``: instead, a bool Series over the snapshots, True in each
    hour the *solved* Link cannot carry power: its solved rating (p_nom_opt
    when extendable, else p_nom) times max(p_max_pu(t), −p_min_pu(t)) is at
    most ``TIE_OPEN_TOL_MW``, or it is committable and its solved status is
    0. What cannot be read (an extendable Link with no p_nom_opt, a
    committable one with no status, a NaN limit) conducts (fail closed)."""
    links, links_t = n.links, getattr(n, "links_t", None)
    p_max, p_min = _pu_limit(n, lname, "p_max_pu", 1.0), _pu_limit(n, lname, "p_min_pu", 0.0)
    if not per_snapshot:
        return p_max.max() <= 0.0 and p_min.min() >= 0.0
    rating = float(links.at[lname, "p_nom"]) if "p_nom" in links.columns else math.inf
    if "p_nom_extendable" in links.columns and _marked(links.at[lname, "p_nom_extendable"]):
        opt = links.at[lname, "p_nom_opt"] if "p_nom_opt" in links.columns else math.nan
        rating = float(opt) if pd.notna(opt) else math.inf
    reach = rating * np.maximum(p_max, -p_min)                # NaN compares False: conducts
    out = (reach <= TIE_OPEN_TOL_MW).fillna(False).astype(bool)
    if "committable" in links.columns and _marked(links.at[lname, "committable"]):
        status = getattr(links_t, "status", pd.DataFrame())
        if lname in status.columns:
            out = out | (status[lname].astype(float).reindex(n.snapshots) < 0.5).fillna(False)
    return out.astype(bool)


def pcc_tie_open(n, pcc) -> pd.Series:
    """The solved tie state at the PCC bus ``pcc``, per snapshot (a bool
    Series over ``n.snapshots``): True in an hour when nothing at the PCC
    can carry power then. "At the PCC" is ``campus_hourly``'s own reading of
    the import: the Links with a port at the PCC bus (a grid generator there
    is the supply only when no branch touches it, and then the PCC conducts).
    A switched-off branch is not there; one outside its build window is.
    Open needs no Line or Transformer at the PCC, at least one Link there,
    and every one of them open in that hour (``_never_conducts``).

    Fail closed (every hour False, so every hour is judged): no PCC bus, a
    bus the network does not have, or a network that marks a different or a
    second PCC (``eh_poc``). Never read from a template name or from the
    campus file's ``tie_normally_open``."""
    closed = pd.Series(False, index=n.snapshots, dtype=bool)
    buses = n.buses
    if not pcc or pcc not in buses.index:
        return closed
    if "eh_poc" in buses.columns:
        marked = {b for b in buses.index if _marked(buses.at[b, "eh_poc"])}
        if marked and marked != {pcc}:
            return closed
    for tbl in ("lines", "transformers"):
        df = getattr(n, tbl, pd.DataFrame())
        if any(not _switched_off(df, x) for x in df.index if pcc in (df.at[x, "bus0"], df.at[x, "bus1"])):
            return closed
    at_pcc = _links_at(n, pcc)
    if not at_pcc:
        return closed
    out = ~closed
    for x in at_pcc:
        out = out & _never_conducts(n, x, per_snapshot=True)
    return out.astype(bool)


#: The Link column that says which Links are one physical connection: the same
#: text on each. Blank: the Link states nothing.
PHYSICAL_CONNECTION = "physical_connection"


def _connection_of(links, name) -> str:
    """The Link's ``physical_connection`` text, "" when it states none."""
    text = links.at[name, PHYSICAL_CONNECTION] if PHYSICAL_CONNECTION in links.columns else None
    return str(text).strip() if isinstance(text, str) else ""


def _connection_groups(n, ac) -> dict:
    """``{link: [every link of its connection]}`` for each Link that shares
    its ``physical_connection`` text with another. Refused by name unless all
    links of a text join the same two of the buses ``ac``."""
    links, by_text = n.links, {}
    for x in links.index:
        text = _connection_of(links, x)
        if text:
            by_text.setdefault(text, []).append(x)
    out = {}
    for text, members in by_text.items():
        if len(members) < 2:
            continue
        ends = {frozenset((links.at[x, "bus0"], links.at[x, "bus1"])) for x in members}
        if len(ends) != 1 or not next(iter(ends)) <= set(ac):
            raise ContractError(f"The links {quoted(members)} have the same “Physical connection”, “{clipped(text)}”, but "
                                "do not join the same two electrical buses. Correct the text or the buses.")
        out.update(dict.fromkeys(members, members))
    return out


def _only_backwards(n, lname) -> bool:
    """The Link's limits let it carry power only from ``bus1`` to ``bus0``."""
    return _pu_limit(n, lname, "p_max_pu", 1.0).max() <= 0.0 and _pu_limit(n, lname, "p_min_pu", 0.0).min() < 0.0


def _direction(n, lname) -> tuple:
    """The two buses of the Link, in the direction it carries power."""
    ends = n.links.at[lname, "bus0"], n.links.at[lname, "bus1"]
    return ends[::-1] if _only_backwards(n, lname) else ends


def _connection_rating(n, members) -> float:
    """The rating of one connection drawn as the Links ``members``: per
    direction the sum of what its links can carry, then the larger one. A
    link that may run backwards counts there with its ``p_min_pu``, and one
    that runs only backwards counts nowhere else."""
    links = n.links
    start, along, back = links.at[members[0], "bus0"], 0.0, 0.0
    for x in members:
        p = _rating(links, x)
        reverse = p * max(0.0, -float(_pu_limit(n, x, "p_min_pu", 0.0).min()))
        forward = 0.0 if _only_backwards(n, x) else p
        fwd, rev = (forward, reverse) if links.at[x, "bus0"] == start else (reverse, forward)
        along, back = along + fwd, back + rev
    return max(along, back)


def links_of(element) -> tuple:
    """The project Links a drafted cable or transformer stands for."""
    names = element.get("pypsa_names") or [element.get("pypsa_name")]
    return tuple(x for x in names if x)


#: What ``infinite_values`` reads of an element: its word, the table and the column. A size is the solve's where it set one.
_READ = (*(("size", table, "p_nom") for table in ("generators", "storage_units", "links")), ("size", "stores", "e_nom"),
         *(("size", table, "s_nom") for table in ("lines", "transformers")), ("hours", "storage_units", "max_hours"),
         ("length", "lines", "length"), ("resistance", "lines", "r"), ("reactance", "lines", "x"),
         ("susceptance", "lines", "b"))


def infinite_values(n, campus) -> list[dict]:
    """What the project states as infinite, ``[{what, name}]``: the ``reactive_demand`` of any load a draft reads, and
    of the elements of the campus file the ``demand`` (MW), what ``_READ`` names, the ``efficiency`` of a Link that
    feeds the site from another carrier, the ``lowest_limit`` (``p_min_pu``) of Links drawn as one connection, the
    ``voltage`` of a bus and the ``fault_level`` of the grid's. No study can use one: a draft either holds it as it is
    or refuses."""
    c = campus["campus"]
    elements = [e for s in ("units", "transformers", "cables") for e in (c.get(s) or {}).values()]
    named = [x for e in elements for x in links_of(e)]
    found = [("reactive_demand", x) for x in endless_demand(n)]
    endless = np.isinf(n.get_switchable_as_dense("Load", "p_set").astype(float)).any()
    found += [("demand", x) for x in named if x in endless.index and endless[x]]
    for what, table, col in _READ:
        df = getattr(n, table)
        found += [(what, x) for x in named
                  if x in df.index and math.isinf(_rating(df, x, col) if what == "size" else float(df.at[x, col]))]
    # beside the size the solve chose, a draft reads the one a line is entered with
    found += [("size", x) for x in named if x in n.lines.index and math.isinf(n.lines.at[x, "s_nom"])]
    links = n.links
    found += [("efficiency", x) for x in named if x in links.index and math.isinf(links.at[x, "efficiency"])
              and _is_ac(n, links.at[x, "bus1"]) and not _is_ac(n, links.at[x, "bus0"])]
    found += [("lowest_limit", x) for e in elements if len(links_of(e)) > 1 for x in links_of(e)
              if x in links.index and _pu_limit(n, x, "p_min_pu", 0.0).min() == -math.inf]
    pcc = c["pcc"].get("pypsa_name")
    found += [("voltage", x) for x in (pcc, *((b or {}).get("pypsa_name") for b in (c.get("buses") or {}).values()))
              if x in n.buses.index and math.isinf(n.buses.at[x, "v_nom"])]
    # a fault level that is not above 0 counts as not stated, so minus infinity is none
    if pcc in n.buses.index and "eh_sk_mva" in n.buses and n.buses.at[pcc, "eh_sk_mva"] == math.inf:
        found.append(("fault_level", pcc))
    return [{"what": what, "name": str(name)} for what, name in dict.fromkeys(found)]


def _branches(n, campus) -> dict:
    """``{id: the project Links it is}`` of the campus file's cables and
    transformers. One without a project name (a file written by hand), or
    whose name the project does not have, may be any Link between the same two
    buses that no other element names. Its project buses are those its campus
    buses name, or else those of an element with a project name between the
    same two campus buses. Without either, two such elements between the same
    two campus buses may be any two opposite Links that no element of the file
    stands for."""
    c, links = campus["campus"], n.links
    elements = {str(eid): (e, e.get(a), e.get(b)) for section, a, b in
                (("transformers", "hv_bus", "lv_bus"), ("cables", "from_bus", "to_bus"))
                for eid, e in (c.get(section) or {}).items()}
    out = {eid: tuple(x for x in links_of(e) if x in links.index) for eid, (e, _, _) in elements.items()}
    named = {x for names in out.values() for x in names}
    bus = {str(b): (e or {}).get("pypsa_name") for b, e in (c.get("buses") or {}).items()}
    pcc = str(c["pcc"].get("bus"))
    bus[pcc] = c["pcc"].get("pypsa_name") or bus.get(pcc)
    project = {*links.index, *n.lines.index, *n.transformers.index}
    between = {}                      # {two project buses: the links between them that no element names}
    for x, *ends in zip(links.index, links["bus0"], links["bus1"]):
        if x not in named:
            between.setdefault(frozenset(ends), []).append(x)
    between = {ends: tuple(names) for ends, names in between.items()}
    joins = dict(zip(links.index, map(frozenset, zip(links["bus0"], links["bus1"]))))
    beside = {}                       # {the two campus buses: the project buses of the named elements between them}
    for eid, (_, a, b) in elements.items():
        beside.setdefault(frozenset((str(a), str(b))), set()).update(joins[x] for x in out[eid])
    at = {x: i for i, x in enumerate(links.index)}
    beside = {pair: tuple(sorted((x for ends in known for x in between.get(ends, ())), key=at.get))
              for pair, known in beside.items() if known}
    unplaced = {}                     # {the two campus buses: the elements whose project buses are not both known}
    for eid, (e, a, b) in elements.items():
        if project.isdisjoint(links_of(e)):
            pair, ends = frozenset((str(a), str(b))), {bus.get(str(a)), bus.get(str(b))}
            if ends <= set(n.buses.index):
                out[eid] = between.get(frozenset(ends), ())
            elif pair in beside:
                out[eid] = beside[pair]
            else:
                unplaced.setdefault(pair, []).append(eid)
    placed = {x for names in set(out.values()) for x in names}
    free = {x: _direction(n, x) for x in links.index
            if x not in placed and not _switched_off(links, x) and _rating(links, x) > P_TOL_MW
            and all(_is_ac(n, links.at[x, end]) for end in ("bus0", "bus1"))}
    directions = set(free.values())
    opposite = [x for x, ends in free.items() if ends[::-1] in directions]
    for ends, eids in unplaced.items():
        if len(eids) > 1:
            known = {bus.get(b) for b in ends} & set(n.buses.index)
            out.update(dict.fromkeys(eids, tuple(x for x in opposite if known <= set(free[x]))))
    return out


def _is_ac(n, bus) -> bool:
    """The project Bus ``bus`` exists and is an electrical one."""
    if bus not in n.buses.index:
        return False
    carrier = n.buses.at[bus, "carrier"] if "carrier" in n.buses.columns else "AC"
    return pd.isna(carrier) or carrier in _AC


def check_connections(n, campus) -> None:
    """Refuse a campus file whose cables and transformers disagree with the
    ``physical_connection`` texts the project states now: one connection
    drawn as two, or one cable for links that no longer are one."""
    links = n.links
    text = {x: _connection_of(links, x) for x in links.index}
    drawn, drawn_as = {}, {}          # {text: {element: its links}}; {links: the elements that may be them}
    stated = {str(eid) for section in ("transformers", "cables") for eid, e in (campus["campus"].get(section) or {}).items()
              if links_of(e)}
    branches = _branches(n, campus)
    for eid, names in branches.items():
        if eid in stated and len(names) > 1 and (len({text[x] for x in names}) > 1 or not text[names[0]]):
            raise ContractError(f"The campus file draws the links {quoted(names)} as one connection, “{clipped(eid)}”, but "
                                f"the project no longer gives them the same “Physical connection”. {DRAFT_AGAIN}")
        drawn_as.setdefault(names, []).append(eid)
    for names, eids in drawn_as.items():
        by_text = {}
        for x in names:
            if text[x]:
                by_text.setdefault(text[x], []).append(x)
        for t, xs in by_text.items():
            drawn.setdefault(t, {}).update(dict.fromkeys(eids, xs))
    for t, elements in drawn.items():
        links_drawn = dict.fromkeys(x for xs in {id(xs): xs for xs in elements.values()}.values() for x in xs)
        if len(elements) > 1 and len(links_drawn) > 1:
            raise ContractError(f"The project gives the links {quoted(links_drawn)} the same “Physical connection”, but "
                                f"the campus file draws them as separate connections: "
                                f"{quoted(eid for eid in branches if eid in elements)}. {DRAFT_AGAIN}")


def unstated_connections(n, campus) -> dict:
    """``{element id: [link, link]}`` for each campus cable or transformer whose Link
    has a counterpart in the opposite direction between the same two buses,
    drawn as another element, while not both say which connection they are:
    the two may be one, so no pass of a result that uses both counts
    (``unstated_reason`` says it in words)."""
    branches, elements = _branches(n, campus), {}
    for eid, names in branches.items():
        elements.setdefault(names, []).append(eid)
    ends = {x: _direction(n, x) for x in {x for names in elements for x in names}}
    text = {x: _connection_of(n.links, x) for x in ends}
    # Per direction the first link and the first one of another element, among all links and among those without a
    # text. That is all a counterpart is looked up in, so nothing is compared pair by pair. Of the elements with the
    # same links the first two are enough: whichever asks, one of them is another element.
    first = {}
    for eid, names in branches.items():
        for x in names if eid in elements[names][:2] else ():
            for key in ((ends[x], False), (ends[x], True))[:1 if text[x] else 2]:
                found = first.setdefault(key, [(x, eid)])
                if len(found) == 1 and found[0][1] != eid:
                    found.append((x, eid))
    out = {}
    for names, eids in elements.items():
        pair = None
        for i, eid in enumerate(eids):
            if i < 3:                 # from the third on, elements with the same links all read the same
                pair = next((sorted((x, y)) for x in reversed(names)
                             for y, other in first.get((ends[x][::-1], bool(text[x])), ()) if other != eid), None)
            if pair:
                out[eid] = pair
    return {eid: out[eid] for eid in branches if eid in out}


def unstated_reason(unstated) -> str:
    """What the project does not say, in words, for ``unstated_connections``'
    result: a sentence per pair, ``UNSTATED_SHOWN`` at most, then how to state it."""
    pairs = list(dict.fromkeys(map(tuple, unstated.values())))
    says = [f"the project does not say whether the links {quoted(p)} are one connection."
            for p in pairs[:UNSTATED_SHOWN]]
    if len(pairs) > UNSTATED_SHOWN:
        says.append(f"and {len(pairs) - UNSTATED_SHOWN} more.")
    first, *rest = says
    who = "They" if len(pairs) == 1 else "The links of each pair"
    return " ".join([first, *(x[0].upper() + x[1:] for x in rest),
                     f"{who} join the same two buses in opposite directions. If they are one, give both the same text in "
                     f"“Physical connection”. If they are two, give each a different text. Then select “Draft again” "
                     f"under Campus file and run the study again."])


#: How many pairs ``unstated_reason`` names before it counts the rest.
UNSTATED_SHOWN = 5
DRAFT_AGAIN = "Select “Draft again” under Campus file."


def _open_tie_rating(n, pcc):
    """The summed rating of the Links at the PCC when they alone join it to
    the campus and every one is a normally open tie, else None (module
    docstring). Links that are one connection count once, at its rating."""
    for tbl in ("lines", "transformers"):
        df = getattr(n, tbl, pd.DataFrame())
        if any(not _switched_off(df, x) for x in df.index if pcc in (df.at[x, "bus0"], df.at[x, "bus1"])):
            return None                                  # a conducting branch at the PCC
    links = n.links
    at_pcc = _links_at(n, pcc)
    if not at_pcc or not all(_never_conducts(n, x) for x in at_pcc):
        return None
    groups = {}
    for x in at_pcc:
        text = _connection_of(links, x)
        groups.setdefault((text, frozenset((links.at[x, "bus0"], links.at[x, "bus1"]))) if text else x, []).append(x)
    return sum(_connection_rating(n, g) if len(g) > 1 else _rating(links, g[0]) for g in groups.values()) or None


def _source_unit(links, lname, bus, p, carrier_in):
    """The unit a Link from another carrier into the AC ``bus`` becomes, at
    its AC-side rating (module docstring). ``carrier_in`` is the carrier of
    the bus it draws from."""
    car = str(links.at[lname, "carrier"]) if "carrier" in links.columns else ""
    role = links.at[lname, "eh_role"] if "eh_role" in links.columns else None
    kind = ("fuel_cell" if role == "fuel_cell" else
            LINK_SOURCE_KIND.get(car.lower()) or CARRIER_KIND.get(car.lower()) or
            ("fuel_cell" if str(carrier_in).lower() == "h2" else None))
    if kind not in ("fuel_cell", "genset"):
        raise ContractError(
            f"link {lname} feeds an AC bus from another carrier, and its carrier {car!r} is not a source "
            f"the draft can type; known are {sorted(LINK_SOURCE_KIND)} and the genset carriers of "
            "CARRIER_KIND (add it there, or add the unit to the campus file)"
        )
    eff = float(links.at[lname, "efficiency"]) if "efficiency" in links.columns else 1.0
    p_ac = p * (eff if pd.notna(eff) and eff > 0 else 1.0)
    # an efficiency of 1 is PyPSA's own default: nobody stated it
    size = _sized(links, lname) if pd.notna(eff) and eff > 0 and eff != 1.0 else CALCULATED
    u = {"kind": kind, "bus": bus, "pypsa_name": lname, "p_mw": _t(p_ac, size)}
    if kind == "genset":
        u.update(s_mva=_t(p_ac / GENSET_PF, CALCULATED), xd_pp=_t(GENSET_XD_PP), rx_sc=_t(GENSET_RX_SC))
    else:
        u.update(s_mva=_t(p_ac / INVERTER_PF, CALCULATED), k_sc=_t(INVERTER_K_SC), rx_sc=_t(INVERTER_RX_SC))
    return u


def _years(n, table, *names) -> dict:
    """``build_year`` and ``lifetime`` of the ``links`` or ``lines`` rows ``names`` as one branch's fields, {} for a
    project of one period. One without a build year stands from the first period, 0 in the file; its life counts from
    there. Of several rows (the links of one connection) from the first one's start to the last one's end."""
    if not isinstance(n.snapshots, pd.MultiIndex):
        return {}
    start, life = start_and_life(n, table.loc[list(names)])
    entered = table["build_year"] if "build_year" in table.columns else pd.Series(0.0, index=table.index)
    spans = [(start[x] if math.isfinite(life[x]) or 0 < entered[x] < math.inf else 0, start[x] + life[x]) for x in names]
    build, end = min(b for b, _ in spans), max(e for _, e in spans)
    out = {"build_year": {"value": int(build), "source": PROJECT}}
    if math.isfinite(end):
        out["lifetime"] = _t(end - build, PROJECT)
    return out


def branch_year_differences(n, campus) -> dict:
    """Where the campus file ``campus`` and the project ``n`` have a transformer or cable in different periods:
    ``{"later": {branch: [periods]}, "notes": [text]}``, {} where there is none. ``later``: the file gives no
    build year, so the study has the branch in every period, the project not in these. A file that states
    years counts, and a note says what the project has. One note for each of the two cases. ``unused``: the
    branches with years in the file of a project without investment periods, where PyPSA reads none either.
    ``partly_there``, only where there is one: ``{branch: [periods]}`` of a connection of several links whose rating
    counts one that does not stand in these periods.

    A campus file with the expanded unit tree names no branch of the project, so nothing is compared there. That
    tree has one feeder only, so no unit can draw or give power behind it before it is built."""
    c, periods = campus["campus"], _periods(n)
    if not isinstance(n.snapshots, pd.MultiIndex):
        unused = [str(name) for block in ("transformers", "cables") for name, spec in (c.get(block) or {}).items()
                  if BUILD_YEAR in spec or LIFETIME in spec]
        return {"later": {}, "unused": unused, "notes": [
            f"The campus file gives a build year or a lifetime for {named(unused)}. This project has no investment "
            "periods, so the study does not use them and counts every transformer and cable."]} if unused else {}
    later, partly, missing, other = {}, {}, [], []
    for block in ("transformers", "cables"):
        for name, spec in (c.get(block) or {}).items():
            links = links_of(spec)
            table = next((t for t in (n.links, n.lines) if links and set(links) <= set(t.index)), None)
            stated = {} if table is None else _years(n, table, *links)
            if not stated:
                continue
            here, there = _year_pair(spec), _year_pair(stated)
            if len(links) > 1:
                short = _links_missing(n, table, links, [p for p, _ in periods if in_service(here, p)])
                if short:
                    partly[name] = short
            differ = [p for p, _ in periods if in_service(here, p) != in_service(there, p)]
            if not differ:
                continue
            if BUILD_YEAR in spec:
                other.append((name, f"{years_text(here)} in the campus file, {years_text(there)} in the project"))
            else:
                later[name] = differ
                missing.append((name, years_text(there)))
    notes = []
    if missing:
        one = len(missing) == 1
        it = "it" if one else "them"
        notes.append(f"In service in some periods only in the project: {_first(missing)}. The campus file gives {it} no "
                     f"build year, so the study counts {it} in every period. Until "
                     f"{'its build year is' if one else 'their build years are'} in the campus file, no check that "
                     f"covers {_years_list(later)} reads as passed. Enter {'the year' if one else 'the years'} there and run the study again.")
    if other:
        notes.append(f"In service in other periods in the campus file than in the project: {_first(other)}. The study "
                     "follows the campus file.")
    if partly:
        one = len(partly) == 1
        notes.append(f"{'The connection' if one else 'The connections'} {named(list(partly))} {'stands' if one else 'stand'} "
                     f"for several links, and not all of them are in service in {_years_list(partly)}. The study counts the "
                     f"rating of all of them, so no check that covers {_years_list(partly)} reads as passed. {LINKS_WAY_ON}")
    return {"later": later, **({"partly_there": partly} if partly else {}), "notes": notes} if notes else {}


def _links_missing(n, links, names, periods) -> list:
    """The ``periods`` in which the links ``names`` that stand carry less than all of them do."""
    names = [x for x in names if not _switched_off(links, x) and _rating(links, x) > P_TOL_MW]
    years = {x: _year_pair(_years(n, links, x)) for x in names}
    if len(set(years.values())) < 2:
        return []
    there = {p: [x for x in names if in_service(years[x], p)] for p in periods}
    whole = _connection_rating(n, names)
    return [p for p, some in there.items() if not some or _connection_rating(n, some) < whole - P_TOL_MW]


def _years_list(later) -> str:
    """The periods of ``later`` as ``2030 and 2035``."""
    years = [str(p) for p in sorted({p for ps in later.values() for p in ps})]
    return " and ".join(filter(None, (", ".join(years[:-1]), years[-1])))


def _first(pairs, most=5) -> str:
    """The first ``most`` names of ``pairs`` ``(name, its years)``, those with the same years together, and how many
    more there are."""
    same = {}
    for name, years in pairs[:most]:
        same.setdefault(years, []).append(name)
    shown = "; ".join(f"{named(names)} ({years})" for years, names in same.items())
    return shown + (f" and {len(pairs) - most} more" if len(pairs) > most else "")


def _year_pair(spec) -> tuple:
    """``(build year, years of life or inf)`` of a branch of the campus file; one without a build year always stands."""
    build, life = spec.get(BUILD_YEAR), spec.get(LIFETIME)
    return (0 if build is None else build["value"]), (math.inf if life is None else life["value"])


def draft_campus(n, island=None, f_hz=None, layout=None) -> CampusDraft:
    """The campus description for a solved hub network ``n`` (see the module
    docstring for what becomes what). ``island`` is the hub sidecar as
    ``schema.island.validate_island_config`` returns it; with it, the draft
    carries the island data (``_attach_island``). ``f_hz`` is the nominal
    frequency the campus file being replaced states. It wins over the
    network's (``ingest.frequency``), and ``skipped`` names both when they
    differ. Unstated, the network's is used, else 50, which ``skipped`` then
    notes as assumed.

    ``layout`` (DC 14, ``check_layout``) expands the campus into deployment
    units: the critical bus and its feeder Link, found from topology
    (``_unit_tree``), are replaced by the unit tree (``_expand``). Split
    units keep their lumped element's ``pypsa_name`` with a ``pypsa_share``.
    Without it, the draft is unchanged."""
    meta = getattr(n, "meta", None) or {}
    f0, f_note = network_frequency(meta) if f_hz is None else (f_hz, None)
    f0 = int(campus_f_hz({"f_hz": f0}))
    if f_hz is not None:
        f_note = kept_note(f0, meta)
    buses = n.buses
    carrier = buses["carrier"].fillna("AC") if "carrier" in buses.columns else pd.Series("AC", index=buses.index)
    ac = [b for b in buses.index if carrier[b] in _AC]
    poc = [b for b in ac if "eh_poc" in buses.columns and _marked(buses.at[b, "eh_poc"])]
    if len(poc) != 1:
        raise ContractError(
            f"the project must mark exactly one AC bus as the PCC (eh_poc); found {poc or 'none'}"
        )
    pcc = poc[0]
    all_ac, ends = list(ac), _branch_ends(n, ac)
    joined = _reached(pcc, [(b0, b1) for _, b0, b1, _off in ends])
    live = _reached(pcc, [(b0, b1) for _, b0, b1, off in ends if not off])
    if joined != {pcc} == live:
        raise ContractError(f"every branch at the connection point {pcc!r} is switched off, so it has no campus "
                            "behind it; switch one on")
    cut = joined - live                # only switched-off branches join these buses to the connection point
    ac = [b for b in ac if b not in cut]
    tree = None
    if layout is not None:
        check_layout(layout)
        tree = _unit_tree(n, all_ac)
        if tree.crit == pcc:
            raise ContractError(f"the critical bus {pcc!r} is the PCC; a deployment-unit layout cannot replace it")
        if tree.crit in cut:
            raise ContractError(f"only switched-off branches join the critical bus {tree.crit!r} to the connection "
                                "point; a deployment-unit layout cannot replace it")
        ac = [b for b in ac if b != tree.crit]
    skipped = [f_note] if f_note else []

    skipped += [f"bus {b}: left out, only switched-off branches join it to the connection point" for b in all_ac if b in cut]

    def where(bus):
        return f"on bus {bus}, which is left out" if bus in cut else f"on non-electrical bus {bus}"

    bus_ids = dict(zip(ac, short_names(ac)))
    pcc_kv = float(buses.at[pcc, "v_nom"])
    sk_given = buses.at[pcc, "eh_sk_mva"] if "eh_sk_mva" in buses.columns else math.nan
    sk_typ, rx_typ = _typical_sk(pcc_kv)
    stated = pd.notna(sk_given) and float(sk_given) > 0
    sk = float(sk_given) if stated else sk_typ
    spec = {
        "name": short_names([getattr(n, "name", "") or "CAMPUS"])[0],
        "f_hz": f0,
        "pcc": {"bus": bus_ids[pcc], "vn_kv": pcc_kv, "pypsa_name": pcc, "vm_pu": _t(1.0),
                # the project states one fault level and not which: taken as the highest, and assumed to be the lowest too
                "sk_max_mva": _t(sk, PROJECT if stated else ASSUMED), "sk_min_mva": _t(sk), "rx_max": _t(rx_typ), "rx_min": _t(rx_typ)},
        "buses": {bus_ids[b]: {"vn_kv": float(buses.at[b, "v_nom"]), "pypsa_name": b} for b in ac if b != pcc},
        "transformers": {}, "cables": {}, "units": {},
    }
    taken = {"GRID"}
    pypsa_ids = {}

    def ids(names):
        out = short_names(names, taken)
        taken.update(out)
        return out

    # Links: transformers, bus ties, and power drawn into other carriers
    links = n.links
    groups = _connection_groups(n, all_ac)
    drafted = set()                    # the links that an earlier link of their connection already stands for
    for lname in _in_service(links, "link", skipped):
        if tree is not None and lname == tree.feeder or lname in drafted:
            continue
        b0, b1 = links.at[lname, "bus0"], links.at[lname, "bus1"]
        p = _rating(links, lname)
        in0, in1 = b0 in bus_ids, b1 in bus_ids
        if p <= P_TOL_MW:
            skipped.append(f"link {lname}: built at 0 MW")
            continue
        _name_small(p, f"link {lname}", skipped)
        extra = [f"bus{k} on {links.at[lname, f'bus{k}']} ({_port_peak(n, lname, k, p)})"
                 for k in _ports(links) if int(k) > 1 and links.at[lname, f"bus{k}"] in all_ac]
        if extra:
            skipped.append(f"link {lname}: not drafted at its port {', '.join(extra)}")
        if in0 and in1:
            kv0, kv1 = float(buses.at[b0, "v_nom"]), float(buses.at[b1, "v_nom"])
            stands_for, built = {"pypsa_name": lname}, [lname]
            members = [x for x in groups.get(lname, ()) if not _switched_off(links, x) and _rating(links, x) > P_TOL_MW]
            if len(members) > 1:
                drafted.update(members)
                p, stands_for, built = _connection_rating(n, members), {"pypsa_names": members}, members
            (eid,) = ids([_connection_of(links, lname) if len(members) > 1 else lname])
            if kv0 == kv1:
                i_ka = p / SIZING_PF / (math.sqrt(3) * kv0)
                spec["cables"][eid] = {"from_bus": bus_ids[b0], "to_bus": bus_ids[b1], **stands_for,
                                       "length_km": _t(TIE_KM), "r_ohm_per_km": _t(TIE_R),
                                       "x_ohm_per_km": _t(TIE_X), "c_nf_per_km": _t(TIE_C),
                                       "max_i_ka": _t(i_ka, CALCULATED), **_years(n, links, *built)}
                continue
            hv, lv = (b0, b1) if kv0 > kv1 else (b1, b0)
            sn = _standard_mva(p / SIZING_PF)
            vk, vkr = _trafo_class(sn)
            spec["transformers"][eid] = {
                "hv_bus": bus_ids[hv], "lv_bus": bus_ids[lv], **stands_for,
                "sn_mva": _t(sn, CALCULATED), "vn_hv_kv": _t(max(kv0, kv1)), "vn_lv_kv": _t(min(kv0, kv1)),
                "vk_percent": _t(vk), "vkr_percent": _t(vkr),
                "pfe_kw": _t(PFE_KW_PER_MVA * sn), "i0_percent": _t(I0_PERCENT),
                **_years(n, links, *built),
            }
        elif in0:
            (eid,) = ids([lname])
            spec["units"][eid] = {"kind": "load", "bus": bus_ids[b0], "pypsa_name": lname,
                                  "p_mw": _t(p, _sized(links, lname)), "pf": _t(LOAD_PF)}
        elif in1:
            (eid,) = ids([lname])
            pypsa_ids[lname] = [eid]
            u = _source_unit(links, lname, bus_ids[b1], p, carrier.get(b0))
            u[P_EXISTING] = _t(min(_existing_mw(n, "links", lname) / p, 1.0) * u["p_mw"]["value"])
            spec["units"][eid] = u
        elif cut & {b0, b1}:
            skipped.append(f"link {lname}: {where(b0 if b0 in cut else b1)}")
        elif not extra:
            skipped.append(f"link {lname}: between non-electrical buses")
    # the study has one unit per link: what a source draws when it runs backwards is not in it (extra ports: above)
    for lname, ports in link_draws(n).items():
        p0 = n.links_t["p0"].get(lname)
        for bus, share in ports:
            if p0 is not None and bus == links.at[lname, "bus1"] and (share * p0).max() > DRAWS_MW:
                skipped.append(f"link {lname}: the power it draws from bus {bus} is not in the study")

    ln = getattr(n, "lines", pd.DataFrame())
    for lname in _in_service(ln, "line", skipped):
        b0, b1 = ln.at[lname, "bus0"], ln.at[lname, "bus1"]
        if cut & {b0, b1}:
            skipped.append(f"line {lname}: {where(b0 if b0 in cut else b1)}")
            continue
        given = float(ln.at[lname, "length"]) > 0
        length = float(ln.at[lname, "length"]) if given else 1.0

        kv, s_nom = float(buses.at[b0, "v_nom"]), _rating(ln, lname, col="s_nom")
        # The project's r, x and b belong to the size it is entered with. The solve gives the size it chose its own.
        entered = float(ln.at[lname, "s_nom"])
        times = s_nom / entered if _solved_size(ln, lname, "s_nom") and entered > 0 and s_nom > 0 else 1.0

        def per_km(col, ln=ln, lname=lname, given=given, times=times):
            """0 is PyPSA's default for "not given"."""
            own = PROJECT if times == 1.0 else RESULT
            return ASSUMED if not float(ln.at[lname, col]) else own if given else CALCULATED

        if s_nom <= P_TOL_MW:
            raise ContractError(f"line {lname} has no rating (s_nom); a cable needs one")
        (eid,) = ids([lname])
        spec["cables"][eid] = {
            "from_bus": bus_ids[b0], "to_bus": bus_ids[b1], "pypsa_name": lname,
            "length_km": _t(length, PROJECT if given else ASSUMED),
            "r_ohm_per_km": _t(float(ln.at[lname, "r"]) / times / length, per_km("r")),
            "x_ohm_per_km": _t(float(ln.at[lname, "x"]) / times / length, per_km("x")),
            "c_nf_per_km": _t(float(ln.at[lname, "b"]) * times / (2 * math.pi * f0) / length * 1e9, per_km("b")),
            "max_i_ka": _t(s_nom / (math.sqrt(3) * kv), _sized(ln, lname, col="s_nom")),
            **_years(n, ln, lname),
        }

    gens = n.generators
    for gname in _in_service(gens, "generator", skipped):
        bus, car = gens.at[gname, "bus"], str(gens.at[gname, "carrier"])
        if bus == pcc and car.lower() in GRID_CARRIERS:
            continue                                   # the grid itself
        if bus not in bus_ids:
            skipped.append(f"generator {gname}: {where(bus)}")
            continue
        kind = CARRIER_KIND.get(car.lower())
        if kind is None:
            raise ContractError(
                f"generator {gname} has carrier {car!r}, which the draft cannot type; known carriers "
                f"are {sorted(CARRIER_KIND)} (add it there, or add the unit to the campus file)"
            )
        p = _rating(gens, gname)
        if p <= P_TOL_MW:
            skipped.append(f"generator {gname}: built at 0 MW")
            continue
        _name_small(p, f"generator {gname}", skipped)
        (eid,) = ids([gname])
        pypsa_ids[gname] = [eid]
        u = {"kind": kind, "bus": bus_ids[bus], "pypsa_name": gname, "p_mw": _t(p, _sized(gens, gname))}
        if kind == "genset":
            u.update(s_mva=_t(p / GENSET_PF, CALCULATED), xd_pp=_t(GENSET_XD_PP), rx_sc=_t(GENSET_RX_SC))
        else:
            u.update(s_mva=_t(p / INVERTER_PF, CALCULATED), k_sc=_t(INVERTER_K_SC), rx_sc=_t(INVERTER_RX_SC))
        u[P_EXISTING] = _t(min(_existing_mw(n, "generators", gname), p))
        spec["units"][eid] = u

    su = n.storage_units
    for sname in _in_service(su, "storage unit", skipped):
        if tree is not None and sname in tree.storage:
            continue
        bus = su.at[sname, "bus"]
        p = _rating(su, sname)
        if bus not in bus_ids:
            skipped.append(f"storage unit {sname}: {where(bus)}")
            continue
        if p <= P_TOL_MW:
            skipped.append(f"storage unit {sname}: built at 0 MW")
            continue
        _name_small(p, f"storage unit {sname}", skipped)
        (eid,) = ids([sname])
        pypsa_ids[sname] = [eid]
        spec["units"][eid] = {**_storage_unit(su, sname, bus_ids[bus], p, island),
                              P_EXISTING: _t(min(_existing_mw(n, "storage_units", sname), p))}

    loads = n.loads
    refuse_unusable_demand(n)
    stated_q = stated_demands(n)
    for lname in _in_service(loads, "load", skipped):
        if tree is not None and lname in tree.loads.values():
            continue
        bus = loads.at[lname, "bus"]
        if bus not in bus_ids:
            skipped.append(f"load {lname}: {where(bus)}")
            continue
        peak = _peak_load(n, lname, skipped)
        if peak <= P_TOL_MW:
            skipped.append(f"load {lname}: never draws power")
            continue
        _name_small(peak, f"load {lname}", skipped)
        (eid,) = ids([lname])
        pypsa_ids[lname] = [eid]
        spec["units"][eid] = {"kind": "load", "bus": bus_ids[bus], "pypsa_name": lname,
                              "p_mw": _t(peak, PROJECT), "pf": _load_pf(n, stated_q, lname, skipped)}

    _list_unread(n, set(bus_ids) | ({tree.crit} if tree is not None else set()), carrier, where, cut, skipped)

    if tree is not None:
        _expand(n, spec, tree, layout, bus_ids, taken, pypsa_ids, skipped, island, stated_q)

    alike = {}
    for uid, u in spec["units"].items():
        if PYPSA_SHARE not in u:
            alike.setdefault(u["pypsa_name"], []).append(uid)
    for name, (*uids, last) in alike.items():
        if uids:
            all_, do = ("both", "Rename one of them") if len(uids) == 1 else ("all", "Give each its own name")
            skipped.append(f"units {', '.join(uids)} and {last} are {all_} called “{name}” in the project, so the study "
                           f"cannot tell them apart. {do} there and draft again")

    p_conn = _open_tie_rating(n, pcc)
    if p_conn:
        spec["pcc"]["p_connection_mw"] = _t(p_conn, RESULT if any(
            _solved_size(links, x, "p_nom") for x in links.index if pcc in (links.at[x, "bus0"], links.at[x, "bus1"])
        ) else PROJECT)
        spec["pcc"]["tie_normally_open"] = True

    if not spec["cables"]:
        del spec["cables"]
    if island is not None:
        _attach_island(n, spec, island, pypsa_ids, skipped)
    for pair in dict.fromkeys(map(tuple, unstated_connections(n, {"campus": spec}).values())):
        why = unstated_reason({"": pair})
        skipped.append(why[0].upper() + why[1:])
    skipped += _balance_note(n, {"campus": spec}, [b for b in all_ac if b not in cut])
    return CampusDraft(spec={"campus": spec}, skipped=skipped)


def _port_peak(n, lname, k, rating) -> str:
    """The largest flow of a Link's port ``k``, in words: the solved one, else
    its rating times the port's efficiency."""
    frame = getattr(n.links_t, f"p{k}", pd.DataFrame())
    if lname in frame.columns:
        peak = pd.to_numeric(frame[lname], errors="coerce").abs().max(skipna=False)
    else:
        peak = 0.0 if is_solved(n) else rating * abs(float(n.links.at[lname, f"efficiency{k}"]))
    return f"at most {peak:.1f} MW" if np.isfinite(peak) else "its flow cannot be read"


def _list_unread(n, drafted, carrier, where, cut, skipped):
    """One line for each component of a kind the draft does not read:
    Transformers, shunts and Stores. ``drafted``: the AC buses it keeps."""
    tr = getattr(n, "transformers", pd.DataFrame())
    for name in _in_service(tr, "transformer", skipped):
        skipped.append(f"transformer {name}: {tr.at[name, 'bus0']} to {tr.at[name, 'bus1']}, not drafted "
                       "(add it to the campus file)")
    sh = getattr(n, "shunt_impedances", pd.DataFrame())
    for name in _in_service(sh, "shunt", skipped):
        skipped.append(f"shunt {name}: on bus {sh.at[name, 'bus']}, not drafted (add it to the campus file)")
    st = getattr(n, "stores", pd.DataFrame())
    for name in _in_service(st, "store", skipped):
        bus = st.at[name, "bus"]
        if bus in cut:
            skipped.append(f"store {name}: {where(bus)}")
        elif bus in drafted:
            skipped.append(f"store {name}: on bus {bus}, not drafted (a battery is drafted from a storage unit)")
        else:
            skipped.append(f"store {name}: holds {carrier.get(bus, 'energy')}, so it has no electrical unit")


BALANCE_TOL_MW, BALANCE_TOL_OF_LOAD = 0.1, 1e-3


def _balance_note(n, spec, ac) -> list:
    """``_balance``'s line, or one saying why it was not checked: the project
    is not solved, or a value in it is not a number."""
    if not is_solved(n):
        return ["hourly balance: not checked (the project is not solved)"]
    try:
        return _balance(n, spec, ac)
    except (ContractError, ValueError, TypeError) as exc:
        return [f"hourly balance: not checked ({str(exc)[:200]})"]


def _balance(n, spec, ac) -> list:
    """What the draft's hours miss: per hour, the drafted units (a load is
    negative) + import - losses of the Lines and Links between the buses
    ``ac``. One line naming the worst hour beyond the tolerance, or none."""
    hourly, pcc = campus_hourly(n, spec)
    loss = pd.Series(0.0, index=n.snapshots)
    for tbl in ("lines", "links"):
        df, flows = getattr(n, tbl), getattr(n, f"{tbl}_t")
        for x in df.index:
            if {df.at[x, "bus0"], df.at[x, "bus1"]} <= set(ac) and not _switched_off(df, x):
                for frame in (flows.p0, flows.p1):
                    if x in frame.columns:
                        loss = loss + frame[x].astype(float)
    key = ["period", "hour"]
    out = pcc.set_index(key)["import_mw"].to_frame()
    out["loss"] = np.concatenate([loss.loc[sns].to_numpy() for _, sns in _periods(n)])
    if out["loss"].isna().any():
        raise ContractError("a branch flow cannot be read")
    kinds = {uid: u["kind"] for uid, u in spec["campus"]["units"].items()}
    out["units"] = hourly.groupby(key)["p_mw"].sum()
    out["load"] = -hourly[hourly["unit_id"].map(kinds) == "load"].groupby(key)["p_mw"].sum()
    out = out.fillna({"units": 0.0, "load": 0.0})      # a campus without units, or without a load
    gap = out["units"] + out["import_mw"] - out["loss"]
    tol = (BALANCE_TOL_OF_LOAD * out["load"]).clip(lower=BALANCE_TOL_MW)
    over = gap[gap.abs() > tol]
    if over.empty:
        return []
    at = over.abs().idxmax()
    return [f"hourly balance: units + import - losses is not zero in {len(over)} of {len(gap)} hours; the "
            f"largest gap is {gap[at]:+.1f} MW in period {at[0]}, hour {at[1]} (tolerance {tol[at]:.3g} MW). "
            "Elements this list names as not drafted are not counted"]


# ── the hourly results, per investment period (plan C2) ────────────────────

_SERIES = (
    # (network table, time-series attribute, campus kinds it may hold)
    ("generators", "generators_t", ("pv", "wind", "genset")),
    ("storage_units", "storage_units_t", ("bess", "ups")),
    ("loads", "loads_t", ("load",)),
    ("links", "links_t", ("load", "fuel_cell", "genset")),
)
_COMPONENT = {"generators": "Generator", "storage_units": "StorageUnit", "loads": "Load", "links": "Link"}


def _periods(n):
    """``[(period label, snapshots of that period)]``. A multi-period network
    has one entry per investment period. A single-period network has one,
    labelled with the year of its first snapshot (0 for a non-datetime
    index)."""
    sns = n.snapshots
    if isinstance(sns, pd.MultiIndex):
        return [(int(p), sns[sns.get_level_values(0) == p]) for p in sns.get_level_values(0).unique()]
    first = sns[0]
    return [(int(first.year) if hasattr(first, "year") else 0, sns)]


def period_weightings(n) -> dict:
    """``{period label: years or None}``: the project's investment-period
    weightings in years (plan C14), None where it gives none. A
    single-period network has no weighting, so its one period is None."""
    periods = [p for p, _ in _periods(n)]
    if not isinstance(n.snapshots, pd.MultiIndex):
        return {periods[0]: None}
    w = n.investment_period_weightings
    years = w["years"] if "years" in w.columns else pd.Series(dtype=float)
    out = {}
    for p in periods:
        v = years.get(p) if p in years.index else None
        v = None if v is None or not np.isfinite(float(v)) else float(v)
        out[p] = int(v) if v is not None and v.is_integer() else v
    return out


def _find(n, pypsa_name, kind, uid):
    hits = [(tbl, ts) for tbl, ts, kinds in _SERIES
            if pypsa_name in getattr(n, tbl).index and kind in kinds]
    if not hits:
        raise ContractError(
            f"unit {uid}: pypsa_name {pypsa_name!r} is not a {kind} in the project "
            "(no generator, storage unit, load or link of that name can be one)"
        )
    if len(hits) > 1:
        raise ContractError(f"unit {uid}: pypsa_name {pypsa_name!r} is ambiguous in the project ({[h[0] for h in hits]})")
    return hits[0]


def is_solved(n) -> bool:
    """A network carries dispatch results if any dispatch frame has a column, for all its hours."""
    if has_unsolved_hours(n):
        return False
    frames = (("generators_t", "p"), ("storage_units_t", "p"), ("links_t", "p0"), ("loads_t", "p"))
    return any(len(getattr(getattr(n, ts, None), attr, pd.DataFrame()).columns) for ts, attr in frames)


def _injection(n, tbl, ts, name, uid, solved, kind="load"):
    """The unit's injected power over every snapshot (a load is negative).
    A Link load draws at its ``bus0`` (``p0``); a Link source delivers at its
    AC ``bus1`` (``p1``, negative when delivering).

    A saved network drops a time series that stays at its default, so in a
    solved network an asset with no column never left 0 MW. A network with
    no dispatch results at all is unsolved, and is refused."""
    series = getattr(n, ts)
    if tbl == "loads":
        for attr in ("p", "p_set"):
            frame = getattr(series, attr, pd.DataFrame())
            if name in frame.columns:
                return -frame[name].astype(float)
        return pd.Series(-float(n.loads.at[name, "p_set"]), index=n.snapshots)
    attr = ("p0" if kind == "load" else "p1") if tbl == "links" else "p"
    frame = getattr(series, attr, pd.DataFrame())
    if name not in frame.columns:
        if solved:
            return pd.Series(0.0, index=n.snapshots)
        raise ContractError(f"unit {uid}: {name} has no hourly power in the project; is the project solved?")
    p = frame[name].astype(float)
    return -p if tbl == "links" else p


def is_built(n, tbl, name) -> bool:
    """Whether the solve built the element: more than ``P_TOL_MW``. A load is not built by a solve, and before
    any solve the size of an extendable asset is not known, so it counts as built."""
    df = getattr(n, tbl)
    if tbl == "loads" or not _rating(df, name) <= P_TOL_MW:
        return True
    return bool(df.at[name, "p_nom_extendable"]) and not is_solved(n)


def not_built(n, name) -> bool:
    """Whether the project has the generator, storage unit or link ``name``, in use, and the solve did not build it."""
    tables = [t for t in ("generators", "storage_units", "links")
              if name in getattr(n, t).index and not _switched_off(getattr(n, t), name)]
    return bool(tables) and not any(is_built(n, t, name) for t in tables)


def _active(n, tbl, name, period, multi):
    if _switched_off(getattr(n, tbl), name) or not is_built(n, tbl, name):
        return False
    if not multi or "build_year" not in getattr(n, tbl).columns:
        return True
    row = getattr(n, tbl).loc[[name]]
    return bool(row.iloc[0].get("active", True)) and bool(row_in_service(n, row, period).iloc[0])


def campus_hourly(n, campus):
    """``(hourly, pcc)`` for a solved hub network ``n`` and its campus
    description ``campus`` (the mapping), per investment period. See
    ``gridspine.schema.campus`` for the two tables. A unit that is switched
    off, not built in the period or not built by this solve (``is_built``) is
    out of service (``status`` 0): no fault current and no reactive power."""
    c = campus["campus"]
    periods = _periods(n)
    multi = isinstance(n.snapshots, pd.MultiIndex)
    solved = is_solved(n)
    rows = []
    for uid, u in c["units"].items():
        pname = u.get("pypsa_name")
        if not pname:
            raise ContractError(f"unit {uid} has no pypsa_name, so the project cannot give its hourly power")
        tbl, ts = _find(n, pname, u["kind"], uid)
        inj = _injection(n, tbl, ts, pname, uid, solved, u["kind"])
        if PYPSA_SHARE in u:                # one of a DC 14 layout's split units
            inj = inj * float(u[PYPSA_SHARE])
        for period, sns in periods:
            on = _active(n, tbl, pname, period, multi)
            vals = inj.loc[sns].to_numpy() if on else np.zeros(len(sns))
            rows.append(pd.DataFrame({"unit_id": uid, "period": period, "hour": np.arange(len(sns)),
                                      "p_mw": vals, "status": int(on)}))
    hourly = validate_hourly(pd.concat(rows, ignore_index=True))

    pcc_bus = c["pcc"].get("pypsa_name")
    if not pcc_bus:
        raise ContractError("the campus PCC has no pypsa_name, so the project cannot give its import")
    # As for a unit (`_injection`): a saved network drops a series that never
    # left 0 MW, so a self-supplied site's PCC link (or idle grid generator)
    # comes back with no column. In a solved network its flow is 0, not a
    # KeyError; a network with no dispatch results at all is refused.
    def _flow(frame, name):
        if name in frame.columns:
            return frame[name].astype(float)
        if not solved:
            raise ContractError(f"the PCC flow through {name} is not in the project; is the project solved?")
        return pd.Series(0.0, index=n.snapshots)

    # Net import = the flow into every branch at the bus + the loads there -
    # the generation and storage there, without the grid generators. Each
    # branch is read at its port here, so its losses are not counted twice.
    flow = pd.Series(0.0, index=n.snapshots)
    touching = 0
    for tbl in ("links", "lines", "transformers"):
        df, flows = getattr(n, tbl), getattr(n, f"{tbl}_t")
        for k in _ports(df):
            for x in df.index[df[f"bus{k}"] == pcc_bus]:
                if not _switched_off(df, x):
                    flow = flow + _flow(getattr(flows, f"p{k}"), x)
                    touching += 1
    gens = n.generators
    is_grid = gens["carrier"].astype(str).str.lower().isin(GRID_CARRIERS)
    if touching:
        for tbl in ("generators", "storage_units", "stores", "loads"):
            df = getattr(n, tbl)
            for x in df.index[df["bus"] == pcc_bus]:
                if _switched_off(df, x) or (tbl == "generators" and is_grid[x]):
                    continue
                if tbl == "loads":
                    flow = flow - _injection(n, tbl, "loads_t", x, x, solved)
                else:
                    flow = flow - _flow(getattr(n, f"{tbl}_t").p, x) * float(df.at[x, "sign"])
    else:                                              # no branch in service: what the grid generators give
        grid = gens.index[(gens["bus"] == pcc_bus) & is_grid]
        if not len(grid):
            raise ContractError(f"nothing in the project connects the PCC bus {pcc_bus!r} to the campus")
        for g in grid:
            if not _switched_off(gens, g):
                flow = flow + _flow(n.generators_t.p, g)
    weight = n.snapshot_weightings["objective"]
    tie_open = pcc_tie_open(n, pcc_bus)
    pcc = pd.concat([
        pd.DataFrame({"period": period, "hour": np.arange(len(sns)),
                      "weight": weight.loc[sns].to_numpy(), "import_mw": flow.loc[sns].to_numpy(),
                      PCC_TIE_OPEN: tie_open.loc[sns].to_numpy(dtype=bool)})
        for period, sns in periods
    ], ignore_index=True)
    return hourly, validate_pcc(pcc)
