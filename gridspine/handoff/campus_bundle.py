"""The campus PSS/E handoff: one bundle per island hour (island plan I8, PSS/E path).

Plan: ``docs/superpowers/plans/2026-10-07-campus-island-operation.md``.

The first-pass checks (I4, I5, I6) are screenings. The client-grade island
study runs in PSS/E or PowerFactory, and this bundle hands it the case. One
directory per hour, standing alone:

* ``<case>.raw``: the hour, grid-connected, before the event (``apply_hour``
  on a copy of the campus net). The islanding event is the trip of the grid
  machine ``GRID`` at the PCC at t = 0, which the README names by bus number
  and machine ID;
* ``<case>.dyr``: for every genset with island data, a ``GENSAL`` (salient
  pole, the usual genset machine), a ``DEGOV1`` governor and, unless its
  ``excitation`` is ``none`` (constant field), a ``SEXS`` exciter; the grid
  machine is a ``GENCLS`` with H = 0, an infinite bus until it trips;
* ``gfm_models.csv``: the grid-forming converters' WECC parameters by name,
  ``REGFM_A1`` (droop) or ``REGFM_B1`` (VSM), in long form. They are not in
  the .dyr: those records' PSS/E CON order is not verified here, and a record
  in a guessed order imports cleanly as a wrong converter (owner decision);
* ``dc_load_models.csv``: each IT load's DC load model (``CMLDBLU2``,
  a composite load with a constant-power electronic share) by parameter name,
  with sources; the record is refused by name, its layout unpinned (DC 48);
* ``README.md``: the event, the records, every value drafted rather than
  given (with its source), what is omitted and why, and the ledger;
* ``manifest.json``.

**Identity** comes from the RAW writer: ``dyr_writer.machine_records`` gives
each machine's (bus number, machine ID) from the RAW's own counter, so the
.dyr and the CSV attach to the machines the .raw declares.

**Values.** A genset's H, x''d, x_d (its saturated ``xd_sat``) and droop come
from its island data. DEGOV1's time constants and gain are measured on one set
(``governor.MEASURED``); a genset they do not hold alone on its island gets no
governor and the pack says it is incomplete (``psse_pack.INCOMPLETE``). The rest of
GENSAL, DEGOV1 and SEXS are typical values, listed in the README as ``typical (assumed)``. Every gas engine is a DEGOV1
too (owner decision): a diesel model approximates it, ledgered. A GFM's
droops, P range and current limit come from its island data, converted from
its P_n to the inverter's S_n base; the rest are the WECC specifications'
example values (PNNL-35110 for REGFM_A1, the UNIFI VSM specification for
REGFM_B1).

A genset's island block may name its models (DC 48): ``prime_mover``
``gas_turbine`` or ``combined_cycle`` gives a ``GGOV1`` governor in place of
DEGOV1. A combined-cycle unit is two machines at its bus (GK A D4): its gas
turbine (GGOV1) and its steam turbine ``<id>_ST`` (TGOV1), split by
``unit_params.CC_ST_SHARE``; the steam turbine follows the gas turbine through
the steam-cycle lag, with no droop of its own (``_steam_governor``). Only such
a unit changes the .raw. ``exciter: ESST4B`` the static exciter in place of SEXS, and
``pss: true`` an ``IEEEST`` stabiliser. Their values come from
``unit_params.CONTROL_SETS``, each with its source; the droop and rating are
the campus's. ``model_assignment.csv`` and the README list every unit as
modelled, placeholder, pending or missing (``model_assignment``); an IT load
is pending: its record is refused by name and its electronic-load parameters
are in ``dc_load_models.csv`` (``DC_LOAD_PARAMS``). A load of any other kind,
or of a kind not stated (``kinds_of_loads``), is missing: static in the .raw.

**Omitted, and listed:** grid-following converters (REGCA1/REECA1 need the
OEM's 45 parameters; none is invented), UPSs, STATCOMs, and gensets without
island data.
"""
import copy
import dataclasses
import json
import math
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path

import pandas as pd

from gridspine.handoff.converter_controls import CSV as CC_CSV
from gridspine.handoff.dyr_writer import (DYR_CONS, REGFM_PARAMS, REGFM_PARAMS_SOURCE, NoPublicLayout, check_model,
                                          format_record, machine_records, source_reactances)
from gridspine.handoff.harmonic_filter_export import FILTER_NOT_IN_EMT, RAW_COMMENT, raw_fixed_shunts
from gridspine.handoff.psse_system_cases import DispatchPoint, Genset, check_caps
from gridspine.handoff.raw_writer import raw_elements, shunts_manifest, shunts_readme, write_raw
from gridspine.ingest.campus import IT_LOAD, LoadKind, check_load_kind
from gridspine.schema.contracts import ContractError
from gridspine.schema.sources import ASSUMED, CALCULATED
from gridspine.schema.switches import refuse_built
from gridspine.static.cable_r import OPERATING_WRITTEN, PSSE_SPLIT, export_note
from gridspine.static import governor
from gridspine.static.campus_flow import apply_hour
from gridspine.templates.unit_params import (CC_ST_SHARE, CC_ST_SHARE_SOURCE, _check_physics, control_set,
                                             is_placeholder)

TYPICAL = "typical (assumed)"
#: GENSAL values a campus genset does not state: a medium-speed salient-pole
#: alternator (assumed). X'd is raised above x''d where needed, X_l is half
#: of x''d and X_q a share of X_d, so the reactance ordering holds.
GENSAL_TYPICAL = {"d": 0.0, "xd_p": 0.25, "t_do_p": 2.0, "t_do_pp": 0.03, "t_qo_pp": 0.05, "s1": 0.1, "s12": 0.4}
XQ_SHARE, XL_SHARE, XDP_OVER_XDPP = 0.6, 0.5, 1.5
#: The droop a blocked TGOV1 writes. DEGOV1 and TGOV1 read the droop and the limits on MBASE (NERC governor
#: guide, June 2019, Table 1.4), so what a genset states on P_n is converted (``_per_mbase``,
#: ``governor.drafted``).
ISO_DROOP = 0.04
#: SEXS values (assumed); EMAX by the island data's ``excitation``.
SEXS_TYPICAL = {"ta_tb": 0.1, "tb": 10.0, "k": 50.0, "te": 0.05, "emin": 0.0}
_DEGOV1_FIELDS = ("m", "t1", "t2", "t3", "k", "t4", "t5", "t6", "td", "tmax", "tmin", "droop", "te")
SEXS_EMAX = {"avr_pmg": 4.0, "avr_shunt": 3.0}
#: The WECC example values for what the campus does not state.
REGFM_A1_EXAMPLE = {"XL": 0.15, "kpv": 0.0, "kiv": 5.86, "Emax": 1.15, "Emin": 0.0, "kppmax": 0.01, "kipmax": 0.1,
                    "TQf": 0.01, "TVf": 0.01, "Qmax": 0.44, "Qmin": -0.44, "VFlag": 1, "QVFlag": 1,
                    "kpqmax": 3.0, "Kiqmax": 20.0}
REGFM_B1_EXAMPLE = {"wFlag": 0, "VdrpFlag": 0, "QVFlag": 1, "PQFlag": 1, "FFlag": 1, "Re": 0.0, "XL": 0.1,
                    "kpv": 0.0, "kiv": 5.0, "dwmax": 0.05, "dwmin": -0.05, "kpPLL": 0.265, "kiPLL": 2.65,
                    "dwPLLmax": 0.2, "dwPLLmin": -0.2, "Tp": 0.0, "D1": 0.0, "D2": 100.0, "wD": 50.0,
                    "ImaxSS": 1.0, "kf": 0.9, "kI": 2.0, "Tpf": 0.02, "TQf": 0.02, "TVf": 0.02, "TIf": 0.02,
                    "Ke": 1.0}
SPEC = {"REGFM_A1": "PNNL-35110 example (assumed)", "REGFM_B1": "UNIFI VSM specification example (assumed)"}
PENDING = ("REGFM_A1 / REGFM_B1 records await verification of their PSS/E CON order; their parameters are in "
           "gfm_models.csv by name, not in the .dyr")
LEDGER_GRID = "campus bundle: the grid is a GENCLS with H = 0, an infinite bus, until the islanding trip"
#: Replaces LEDGER_GRID when the PSS/E pack holds system cases (DC 47).
LEDGER_GRID_CASES = (LEDGER_GRID + "; it sits behind the RAW's 0.15 pu source impedance, which each system case of the "
                     "PSS/E pack replaces with the campus's short-circuit impedance at the case's own grid corner")
LEDGER = (
    "campus bundle: every genset governor is DEGOV1, the PSS/E diesel-engine model; a gas engine is approximated "
    "by it (owner decision)",
    "campus bundle: a genset's GENSAL X_d is its saturated xd_sat; X'd, X_q, X_l, the time constants and the "
    "saturation points are typical values (assumed)",
    LEDGER_GRID,
    "campus bundle: GFM droops and limits are converted from P_n to the inverter's S_n base: "
    "mp = R S_n / P_n, mq = k_q S_n / P_n, Pmax = P_n / S_n",
    "campus bundle: a DEGOV1's K and T1 to T6 were measured on one 320 kW / 400 kVA diesel set (C. Shah et al., arXiv "
    "2204.13894, Table I, page 7), which does not say on which power K is given nor how long the engine's delay is: K is "
    f"written on MBASE, the delay is {governor.ASSUMED['td']:g} s (assumed). Each genset was checked alone on its island "
    "at rated output and constant power, for small changes only: stable at once and "
    f"{governor.DELAY_FACTOR:g} times the delay, with a phase margin of at least {governor.MIN_MARGIN_DEG:g} degrees (our "
    "choice), with K read on either power. Its fuel limit is P_n / MBASE, so below nominal speed it gives a little less "
    f"than rated power. T5 is {governor.MEASURED['t5'] * 1000:g} ms: run with a time step well below it",
    "campus bundle: the droop and power limits of a genset's DEGOV1 and TGOV1 are converted from P_n to the "
    "machine's MBASE: DROOP = R MBASE / P_n, Pmax = P_n / MBASE. Both models read them on MBASE "
    "(NERC, Application Guide for Modeling Turbine-Governor and Active Power-Frequency Controls in Stability Studies, "
    "June 2019, Table 1.4); not run in PSS/E",
)
#: Replaces LEDGER's first entry when a gas-turbine or combined-cycle genset is in the pack (DC 48).
LEDGER_GAS = ("campus bundle: a reciprocating genset's governor is DEGOV1, the PSS/E diesel-engine model; a gas "
              "turbine's and a combined-cycle unit's is GGOV1")
#: The GT:ST split as a ratio for the ledger, from ``CC_ST_SHARE`` (1/3 reads 2:1).
_CC_RATIO = Fraction(1.0 - CC_ST_SHARE).limit_denominator(100) / Fraction(CC_ST_SHARE).limit_denominator(100)
#: Added when a combined-cycle genset is in the pack (DC 48; GK A D4).
LEDGER_CC = ("campus bundle: a combined-cycle unit is two machines at its bus, its gas turbine (GGOV1) and its "
             f"steam turbine <unit>_ST (TGOV1), split {_CC_RATIO.numerator}:{_CC_RATIO.denominator} by rating and "
             "dispatch (assumed). The steam turbine has no "
             "droop of its own: it follows the gas turbine through the steam-cycle lag T1 (placeholder) with the gas "
             "turbine's droop and valve limits, and is blocked at its dispatch behind an isochronous gas turbine "
             "(assumed). Its machine is GENSAL with the unit's per-unit values, standing in for a round-rotor "
             "GENROU, for which no generic set exists (assumed). The EMT pack keeps the unit as one machine")
#: Added with ``LEDGER_CC`` (GK A (57) N4).
LEDGER_CC_LIMITS = ("campus bundle: a steam turbine's TGOV1 VMAX and VMIN are its gas turbine's GGOV1 limits, which "
                    "are per unit of the gas turbine's Trate, taken per unit of the steam turbine's own rating (assumed) "
                    "and converted to its MBASE")
#: The steam turbine of combined-cycle unit ``u`` is machine ``u + ST_SUFFIX``.
ST_SUFFIX = "_ST"
#: The gas turbine's GGOV1 Trate once its steam turbine is split off.
GT_TRATE_SOURCE = "campus P_n (MW) x the gas turbine's share (assumed)"
#: The DC load model a campus load of kind ``it`` would need: a composite load with
#: a constant-power electronic share. Refused by name (``NO_PUBLIC_LAYOUT``);
#: its electronic-load parameters go by name into ``DC_LOAD_CSV``.
DC_LOAD_MODEL = "CMLDBLU2"
DC_LOAD_CSV = "dc_load_models.csv"
#: The electronic-load parameters of the composite load, named as in the WECC
#: Composite Load Model Specification (MVS, April 2021), "Electronic Load
#: Model" (Fel from its load-fraction list). Values: the WECC MVS interim
#: data-centre representation (draft, September 2025), IT/UPS electronic load: Fel 0.90 (its
#: 0.80-0.90 range), PFel 1.0, Vd1 0.85 pu, Vd2 0.50 pu (its 0.50-0.52 range),
#: frcel 0.85. A data centre's own ride-through replaces them. Its Fel is the share of a whole data centre
#: ("Mapping PUE to CMLD Fractions": 0.90 IT/UPS beside 0.10 cooling fans), said in ``DC_LOAD_FEL``.
DC_LOAD_NAMES = "WECC Composite Load Model Specification (MVS, April 2021), Electronic Load Model"
DC_LOAD_VALUES = ("WECC MVS, Interim Data Center Load Representation in the WECC Composite Load Model, "
                  "draft, September 2025 (interim), generic example (assumed)")
#: The source of a kind the campus does not state and the caller does (``kinds_of_loads``).
SITE_FACTS = "site_facts"
#: What a load without a model says after its kind. Only ``IT_LOAD`` has a model here; every other is ``missing``.
NO_LOAD_MODEL = "static in the .raw, no dynamic model; how it rides through a voltage dip is not represented"
DC_LOAD_PARAMS = {"Fel": 0.90, "PFel": 1.0, "Vd1": 0.85, "Vd2": 0.50, "frcel": 0.85}
DC_LOAD_FEL = (f"Fel {DC_LOAD_PARAMS['Fel']:.2f} (assumed) is the source's share of a whole data centre, its cooling fans "
               "being the other 0.10; a campus that states cooling as a load of its own counts part of it twice")
DC_LOAD_COLUMNS = ["unit_id", "model", "parameter", "value", "source"]
#: The model assignment's columns and statuses. ``modelled``: every value of
#: every record has a non-placeholder source; ``placeholder``: written, but
#: some value is typical or assumed; ``pending``: parameters by name, record
#: refused until its layout is pinned; ``missing``: no parameters, no record.
ASSIGNMENT = "model_assignment.csv"
ASSIGNMENT_COLUMNS = ["unit_id", "kind", "records", "status", "note"]
STATUSES = ("modelled", "placeholder", "pending", "missing")
GRID = "GRID"
#: The bundle's own .dyr is PSS/E v33 (its README says so); the PSS/E pack re-checks at v35.
DYR_VERSION = 33


@dataclasses.dataclass
class CampusBundle:
    path: Path
    records: dict          # model -> number of records written
    drafted: pd.DataFrame  # unit, record, param, value, source
    omitted: list          # (unit, why)
    assignment: pd.DataFrame  # ASSIGNMENT_COLUMNS, one row per unit (DC 48)


def _source(campus, uid, param):
    p = campus.params
    row = p[(p["element"] == uid) & (p["param"] == param)]
    return f"campus ({row['source'].iloc[0]})" if len(row) else "campus"


def _genset_records(campus, uid, block, num, mid, mbase):
    """The genset's GENSAL, DEGOV1 and SEXS lines, the values drafted, and why it has no governor (or None)."""
    v = block["values"]
    p = campus.params.set_index(["element", "param"])["value"]
    xd_pp = float(p[(uid, "xd_pp")])
    gensal = dict(GENSAL_TYPICAL)
    gensal.update(h_s=float(v["H_s"]), xd=float(v["xd_sat"]), xd_pp=xd_pp, xl=XL_SHARE * xd_pp,
                  xq=XQ_SHARE * float(v["xd_sat"]))
    gensal["xd_p"] = max(GENSAL_TYPICAL["xd_p"], XDP_OVER_XDPP * xd_pp)
    _check_physics(uid, "GENSAL", gensal, True, mbase)
    src = {"h_s": _source(campus, uid, "H_s"), "xd": _source(campus, uid, "xd_sat"),
           "xd_pp": _source(campus, uid, "xd_pp")}
    steam_of = block.get(_STEAM_OF)
    if steam_of is not None:  # the CC unit's per-unit values, on the steam turbine's own base
        src = dict.fromkeys(DYR_CONS["GENSAL"], f"{steam_of}'s, on the steam turbine's base (assumed)")
    drafted = [(uid, "GENSAL", k, gensal[k], src.get(k, TYPICAL)) for k in DYR_CONS["GENSAL"]]
    lines = [f"{num:>6d} 'GENSAL' '{mid:<2s}' " + "".join(f"{gensal[k]:10.5f}" for k in DYR_CONS["GENSAL"]) + " /"]

    iso = block.get("governor") == "isochronous"
    droop, no_governor = governor.droop_of(block), None
    if steam_of is not None:
        rec, dr = _sourced_record(uid, num, mid, "TGOV1", _steam_governor(campus, uid, steam_of, iso, droop, mbase))
        lines.append(rec)
        drafted += dr
    elif not governor.is_reciprocating(block):
        cc = block.get("prime_mover") == "combined_cycle"
        rec, dr = _sourced_record(uid, num, mid, "GGOV1", {
            "r": (droop, "campus (isochronous)" if iso else _source(campus, uid, "droop_pct")),
            "trate": (float(campus.units.at[uid, "p_mw"]), GT_TRATE_SOURCE if cc else "campus P_n (MW)"),
        })
        lines.append(rec)
        drafted += dr
    else:
        rec, dr, no_governor = _degov1(campus, uid, block, mbase, num, mid)
        lines += [rec] if rec else []
        drafted += dr

    if block["excitation"] != "none":
        if block.get("exciter", "SEXS") == "ESST4B":
            rec, dr = _sourced_record(uid, num, mid, "ESST4B", {})
            lines.append(rec)
            drafted += dr
        else:
            exc = dict(SEXS_TYPICAL, emax=SEXS_EMAX[block["excitation"]])
            drafted += [(uid, "SEXS", k, exc[k],
                         f"typical for {block['excitation']} (assumed)" if k == "emax" else TYPICAL)
                        for k in ("ta_tb", "tb", "k", "te", "emin", "emax")]
            lines.append(format_record(num, mid, "SEXS", exc))
        if block.get("pss"):
            rec, dr = _sourced_record(uid, num, mid, "IEEEST", {})
            lines.append(rec)
            drafted += dr
    return lines, drafted, no_governor


#: The island-block key of a split-off steam turbine: its combined-cycle unit.
#: Set only by ``_split_combined_cycle``, never read from campus data.
_STEAM_OF = "_steam_turbine_of"
#: The sgen and unit columns that scale with a machine's share of the unit.
_SPLIT_SGEN = ("p_mw", "q_mvar", "sn_mva", "max_q_mvar", "min_q_mvar")
_SPLIT_PARAMS = ("p_mw", "s_mva")


def _split_combined_cycle(campus):
    """The hour campus with each combined-cycle genset split in two machines
    at its bus (GK A D4): the gas turbine keeps its id and ``1 - CC_ST_SHARE``
    of its rating and dispatch; the steam turbine ``<id>_ST`` takes the rest,
    appended after every other machine, so no other machine's RAW record or
    per-bus ID moves (the RAW's ID counter runs in table order). Per-unit and
    time values are the unit's on each machine's own base, so P, Q, H x MBASE
    and MBASE / x''d summed over the two are the unit's. A campus without one
    is returned as it is (the RAW stays master's). A share outside (0, 1), and
    a unit without a positive rating and MBASE to split, are refused."""
    blocks = campus.island["units"]
    cc = [u for u in campus.units.index[campus.units["kind"] == "genset"]
          if (blocks.get(u) or {}).get("prime_mover") == "combined_cycle"]
    if not cc:
        return campus
    share = CC_ST_SHARE
    if not (isinstance(share, float) and 0.0 < share < 1.0):  # NaN and inf fail the bounds
        raise ContractError(f"CC_ST_SHARE = {share!r}: the steam turbine's share must be a number in (0, 1)")
    net, units, island = copy.deepcopy(campus.net), campus.units.copy(), copy.deepcopy(campus.island)
    params = campus.params.copy()
    names = set(units.index) | set(net.sgen["name"]) | set(net.gen["name"])
    for gt in cc:
        st = gt + ST_SUFFIX
        if st in names:
            raise ContractError(f"combined-cycle {gt}: its steam turbine would be {st!r}, a name the campus "
                                "already uses; rename that unit")
        at = net.sgen.index[net.sgen["name"] == gt]
        if len(at) != 1:
            raise ContractError(f"combined-cycle {gt}: expected one machine in the network, found {len(at)}")
        mbase, p_n = float(net.sgen.at[at[0], "sn_mva"]), float(units.at[gt, "p_mw"])
        if not (math.isfinite(mbase) and mbase > 0 and math.isfinite(p_n) and p_n > 0):
            raise ContractError(f"combined-cycle {gt}: MBASE {mbase} / P_n {p_n} MW; a positive rating is needed to "
                                "split it, never a zero-MBASE machine")
        row = net.sgen.loc[at[0]].copy()
        row["name"] = st
        for col in _SPLIT_SGEN:
            row[col] = row[col] * share
            net.sgen.at[at[0], col] = net.sgen.at[at[0], col] * (1.0 - share)
        net.sgen.loc[net.sgen.index.max() + 1] = row  # last: no other machine's ID moves
        units.loc[st] = units.loc[gt]
        for col in ("p_mw", "s_mva"):
            units.at[st, col] = units.at[gt, col] * share
            units.at[gt, col] = units.at[gt, col] * (1.0 - share)
        own = params[params["element"] == gt].copy()
        own["element"] = st
        scaled = own["param"].isin(_SPLIT_PARAMS)
        own.loc[scaled, "value"] = own.loc[scaled, "value"] * share
        own.loc[scaled, "source"] = CC_ST_SHARE_SOURCE
        mine = (params["element"] == gt) & params["param"].isin(_SPLIT_PARAMS)
        params.loc[mine, "value"] = params.loc[mine, "value"] * (1.0 - share)
        params.loc[mine, "source"] = CC_ST_SHARE_SOURCE
        params = pd.concat([params, own], ignore_index=True)
        island["units"][st] = {k: v for k, v in island["units"][gt].items() if k != "prime_mover"} | {_STEAM_OF: gt}
    return dataclasses.replace(campus, net=net, units=units, params=params, island=island)


def _per_mbase(campus, uid, mbase) -> float:
    """P_n / MBASE: a power on P_n times this is on MBASE; a droop is divided by it."""
    return float(campus.units.at[uid, "p_mw"]) / mbase


def _steam_governor(campus, uid, gt, iso, droop, mbase):
    """The steam turbine's TGOV1 fields the gas turbine sets (GK A D4): no
    droop of its own. Behind a droop gas turbine it takes that droop and the
    GGOV1 valve limits, each on its own MBASE, so its change is the gas turbine's, scaled by the
    split and lagged by T1. Behind an isochronous one it is blocked at its
    dispatch (VMAX = VMIN); R is then inactive and set to ``ISO_DROOP``."""
    if iso:
        sgen = campus.net.sgen.set_index("name")
        pm0 = float(sgen.at[uid, "p_mw"]) * float(sgen.at[uid, "scaling"]) / mbase
        why = f"blocked at its dispatch behind isochronous {gt} (assumed)"
        return {"r": (ISO_DROOP, f"inactive while blocked, 1 / {ISO_DROOP} (assumed)"),
                "vmax": (pm0, why), "vmin": (pm0, why)}
    ggov1, share = control_set("GGOV1"), _per_mbase(campus, uid, mbase)
    return {"r": (droop / share, f"{gt}'s GGOV1 droop x MBASE / P_n: the steam turbine follows its gas turbine "
                                 "(assumed)"),
            "vmax": (ggov1["vmax"][0] * share, f"{gt}'s GGOV1 vmax x P_n / MBASE (assumed)"),
            "vmin": (ggov1["vmin"][0] * share, f"{gt}'s GGOV1 vmin x P_n / MBASE (assumed)")}


def _sourced_record(uid, num, mid, model, campus_values):
    """One record of a DC 48 model from its ``unit_params`` set, with the
    fields the campus states (``{field: (value, source)}``) overriding it."""
    values = control_set(model) | campus_values
    rec = format_record(num, mid, model, {k: val for k, (val, _) in values.items()}, version=DYR_VERSION)
    return rec, [(uid, model, k, float(val), src) for k, (val, src) in values.items()]


def _degov1(campus, uid, block, mbase, num, mid) -> tuple:
    """``(line, drafted values, None)`` of the reciprocating genset's DEGOV1, or ``(None, [], why)`` when the
    written record does not hold the genset alone on its island (``governor.fits``)."""
    droop, h = governor.droop_of(block), float(block["values"]["H_s"])
    gov = governor.drafted(float(campus.units.at[uid, "p_mw"]), mbase, droop)
    line = format_record(num, mid, "DEGOV1", gov, version=DYR_VERSION)
    ok, worst = governor.fits(_read_degov1(line), h)
    if not ok:
        return None, [], (f"no governor: the one this tool drafts is {governor.refusal(worst)} at an inertia of {h:g} s, "
                          "at full load, alone on the island. Ask the supplier for the governor's data")
    src = {"droop": f"{_source(campus, uid, 'droop_pct')} x MBASE / P_n" if droop else "campus (isochronous)",
           "tmax": "P_n / MBASE", **dict.fromkeys(governor.MEASURED, governor.MEASURED_SOURCE)}
    return line, [(uid, "DEGOV1", k, gov[k], src.get(k, TYPICAL)) for k in _DEGOV1_FIELDS], None


def _read_degov1(line) -> dict:
    """The values of a DEGOV1 line as PSS/E reads them."""
    return dict(zip(_DEGOV1_FIELDS, map(float, line.split("'")[4].replace("/", " ").split()), strict=True))


def _gfm_rows(campus, uid, block, num, mid):
    """The REGFM parameters of one GFM converter, by name, with sources."""
    u = campus.units.loc[uid]
    v = block["values"]
    p_n, s_n = float(u["p_mw"]), float(u["s_mva"])
    model = "REGFM_A1" if block["control"] == "gfm_droop" else "REGFM_B1"
    own = {"mp": v["droop_pct"] / 100.0 * s_n / p_n, "mq": v["q_droop_pct"] / 100.0 * s_n / p_n,
           "ImaxF": v["i_max_pu"]}
    srcs = {"mp": _source(campus, uid, "droop_pct"), "mq": _source(campus, uid, "q_droop_pct"),
            "ImaxF": _source(campus, uid, "i_max_pu")}
    if model == "REGFM_A1":
        own.update(Pmax=p_n / s_n, Pmin=-p_n / s_n if u["kind"] == "bess" else 0.0, TPf=v["tau_f_s"])
        srcs.update(Pmax="campus P_n / S_n", Pmin="campus P_n / S_n", TPf=_source(campus, uid, "tau_f_s"))
        example = REGFM_A1_EXAMPLE
    else:
        own.update(H=v["H_v_s"], ESFlag=1 if u["kind"] == "bess" else 0)
        srcs.update(H=_source(campus, uid, "H_v_s"), ESFlag="campus kind")
        example = REGFM_B1_EXAMPLE
    rows = [{"unit_id": uid, "bus_number": num, "machine_id": mid, "model": model, "parameter": k,
             "value": float(val), "base": f"{s_n:g} MVA", "source": srcs[k]} for k, val in own.items()]
    rows += [{"unit_id": uid, "bus_number": num, "machine_id": mid, "model": model, "parameter": k,
              "value": float(val), "base": f"{s_n:g} MVA", "source": SPEC[model]}
             for k, val in example.items() if k not in own]
    names = [r["parameter"] for r in rows]
    if sorted(names) != sorted(REGFM_PARAMS[model]):
        raise ContractError(f"{uid}: {model} parameters {names} are not the documented list "
                            f"({REGFM_PARAMS_SOURCE[model]})")
    return rows


def check_dc_load(params) -> None:
    """Refuse an electronic-load set off its physical range: Fel, PFel and
    frcel are fractions in [0, 1]; Vd1 and Vd2 are voltages in (0, 1.2] pu
    with Vd2 < Vd1. A missing, extra or non-finite value is refused."""
    if set(params) != set(DC_LOAD_PARAMS):
        raise ContractError(f"{DC_LOAD_MODEL}: parameters {sorted(params)} are not {sorted(DC_LOAD_PARAMS)}")
    for k, v in params.items():
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)):
            raise ContractError(f"{DC_LOAD_MODEL}.{k}: {v!r} is not a finite number")
    for k in ("Fel", "PFel", "frcel"):
        if not 0.0 <= params[k] <= 1.0:
            raise ContractError(f"{DC_LOAD_MODEL}.{k} = {params[k]:g}: a fraction, in [0, 1]")
    for k in ("Vd1", "Vd2"):
        if not 0.0 < params[k] <= 1.2:
            raise ContractError(f"{DC_LOAD_MODEL}.{k} = {params[k]:g} pu: outside (0, 1.2]")
    if not params["Vd2"] < params["Vd1"]:
        raise ContractError(f"{DC_LOAD_MODEL}: Vd2 = {params['Vd2']:g} pu must be below Vd1 = {params['Vd1']:g} pu")


def kinds_of_loads(campus, load_kinds=None) -> dict:
    """``{load unit: LoadKind}`` in campus order. ``load_kinds`` is the
    caller's ``{load unit: kind}``, what the site knows of its loads today: it
    fills a load whose campus says nothing (source ``SITE_FACTS``). The user's
    ``load_kind`` always wins over it. A template's stands unless the site now
    says another kind: then neither is used."""
    loads = [str(u) for u in campus.units.index[campus.units["kind"] == "load"]]
    given = {str(u): LoadKind(check_load_kind(f"load_kinds.{u}", k), SITE_FACTS) for u, k in (load_kinds or {}).items()}
    unknown = sorted(set(given) - set(loads))
    if unknown:
        raise ContractError(f"load_kinds: {unknown} are not loads of campus {campus.name}")
    out = {}
    for u in loads:
        stated, site = campus.load_kinds.get(u), given.get(u)
        if stated and site and stated.source == "template" and stated.kind != site.kind:
            stated = LoadKind(None, stated.source, (stated.kind, site.kind))
        out[u] = stated or site or LoadKind(None, None)
    return out


def _no_model_note(k) -> str:
    """Why a load without a load model has none; the three ways to have no kind stay apart."""
    if k.contradicts:
        why = "not used, the campus file's template says {} and the site's facts say {}".format(*k.contradicts)
    else:
        why = k.kind or ("left open by the user" if k.source == "user" else "not stated")
    return f"load kind {why}: {NO_LOAD_MODEL}"


def dc_load_rows(kinds) -> pd.DataFrame:
    """The DC load model's electronic-load parameters, by name with sources,
    one block per IT load of ``kinds`` (``kinds_of_loads``;
    ``DC_LOAD_PARAMS``, checked)."""
    check_dc_load(DC_LOAD_PARAMS)
    source = f"name: {DC_LOAD_NAMES}; value: {DC_LOAD_VALUES}"
    return pd.DataFrame([(uid, DC_LOAD_MODEL, k, float(v), f"{DC_LOAD_FEL}; {source}" if k == "Fel" else source)
                         for uid, kind in kinds.items() if kind.kind == IT_LOAD for k, v in DC_LOAD_PARAMS.items()],
                        columns=DC_LOAD_COLUMNS)


def _draft_records(raw_campus) -> tuple:
    """``(.dyr lines, drafted values, GFM rows, omitted units, record counts,
    grid machine)`` of the RAW campus's synchronous and grid machines."""
    net = raw_campus.net
    lines, drafted, gfm, omitted = [], [], [], []
    records = {"GENSAL": 0, "DEGOV1": 0, "SEXS": 0, "GENCLS": 0}
    grid_id = None
    for uid, num, mid, mbase, _ in machine_records(net):
        if uid == GRID:
            lines.append(format_record(num, mid, "GENCLS", {"h": 0.0, "d": 0.0}))
            records["GENCLS"] += 1
            grid_id = (num, mid)
            continue
        if uid not in raw_campus.units.index:
            omitted.append((uid, "a STATCOM: no dynamic model is drafted for it"))
            continue
        kind = raw_campus.units.at[uid, "kind"]
        block = raw_campus.island["units"].get(uid)
        if kind == "genset":
            if block is None:
                omitted.append((uid, "a genset without island data: no H, droop or excitation to draft from"))
                continue
            gl, gd, no_governor = _genset_records(raw_campus, uid, block, num, mid, mbase)
            if no_governor:
                omitted.append((uid, no_governor))
            lines += gl
            drafted += gd
            for ln in gl:
                model = ln.split("'")[1]
                records[model] = records.get(model, 0) + 1
        elif kind == "ups":
            omitted.append((uid, "a UPS: it rides on its battery and feeds no network model"))
        elif block is not None and block.get("control") in ("gfm_droop", "gfm_vsm"):
            gfm += _gfm_rows(raw_campus, uid, block, num, mid)
        else:
            omitted.append((uid, "a grid-following converter: REGCA1/REECA1 need the OEM's parameters, none is "
                                 "invented"))
    return lines, drafted, gfm, omitted, records, grid_id


def _refuse_hour_records(label, point, lines) -> None:
    """Refuse a dispatch point whose own records differ from the pack's one .dyr
    for a machine running there: the steam turbine behind an isochronous gas
    turbine is blocked at its hour's dispatch (``_steam_governor``)."""
    running = {k for k, m in raw_elements(point.net).machines.items() if m.on}
    for mine, own in zip(_draft_records(point)[0], lines, strict=True):
        num, model, mid = mine.replace("'", " ").split()[:3]
        if mine != own and (int(num), mid) in running:
            raise ContractError(f"dispatch point {label}: the {model} record of machine ({num}, {mid!r}) depends on "
                                "the dispatch hour and differs from the pack's .dyr; write this dispatch point in a "
                                "pack of its own hour")


def steam_partner(campus, unit_id):
    """The other machine of a split combined-cycle unit (``_split_combined_cycle``), or None."""
    pairs = {st: (b or {}).get(_STEAM_OF) for st, b in campus.island["units"].items()}
    return pairs.get(unit_id) or next((st for st, gt in pairs.items() if gt == unit_id), None)


def _hour_campus(campus, rows) -> tuple:
    """``(hour campus, RAW campus)`` for one hour's ``rows``, on a copy of the
    network: the RAW campus has its combined-cycle units split."""
    hour_campus = dataclasses.replace(campus, net=copy.deepcopy(campus.net))
    apply_hour(hour_campus, rows)
    return hour_campus, _split_combined_cycle(hour_campus)


@dataclasses.dataclass(frozen=True)
class DispatchHour:
    """One hour of a run for ``export_campus_bundle``'s ``dispatch_rows``: its ``rows`` of the campus hourly
    table and, when the run has it, of the island unit table (``unit_rows``: which gensets run), with the solve
    (``network_sha256``) both came from."""

    period: int
    hour: int
    network_sha256: str
    rows: pd.DataFrame
    unit_rows: pd.DataFrame | None = None


def _dispatch_point(campus, at) -> DispatchPoint:
    """The hour ``at`` (a ``DispatchHour``) as a system case's starting point. A genset that does not run in the
    hour is out of service: ``apply_hour`` switches by "built", and an idle one would add inertia, voltage support
    and short-circuit current to every case. What runs is ``frequency.cold_gensets``'s rule, also for a genset
    without island data."""
    from gridspine.static.frequency import cold_gensets  # noqa: PLC0415 (as psse_campus's)

    gensets = campus.units.index[campus.units["kind"] == "genset"]
    blocks = {u: {"kind": "genset", "values": {}} for u in gensets} | campus.island["units"]
    ruled = dataclasses.replace(campus, island=campus.island | {"units": blocks})
    hour_campus = dataclasses.replace(campus, net=copy.deepcopy(campus.net))
    apply_hour(hour_campus, at.rows)
    cold = cold_gensets(ruled, at.rows, at.unit_rows)
    sgen = hour_campus.net.sgen
    sgen.loc[sgen["name"].isin(cold), "in_service"] = False
    p_mw, several = dict(zip(sgen["name"], sgen["p_mw"])), []
    for u in gensets:
        unit = blocks[u]["values"].get("unit_mw") or 0.0
        if unit > 0:
            built = _fewest(float(campus.units.at[u, "p_mw"]), unit)
            running = 0 if u in cold else min(built, _fewest(p_mw[u], unit))
            several.append(Genset(str(u), float(p_mw[u]), running, built, float(unit)))
    return DispatchPoint(at.period, at.hour, at.network_sha256, _split_combined_cycle(hour_campus), tuple(several))


def _fewest(p_mw, unit_mw) -> int:
    """The fewest units of ``unit_mw`` that carry ``p_mw``, at least one; 0.1 % of a unit is rounding."""
    return max(1, math.ceil(p_mw / unit_mw - 1e-3))


def _dispatch_points(campus, dispatch_rows) -> dict:
    """``{label: DispatchPoint}`` for the system cases' dispatch points."""
    out = {}
    for label, at in dispatch_rows.items():
        if not isinstance(at, DispatchHour):
            raise ContractError(f"dispatch point {label}: {type(at).__name__} is not a DispatchHour")
        try:
            out[label] = _dispatch_point(campus, at)
        except ContractError as exc:
            raise ContractError(f"dispatch point {label}: {exc}") from exc
    return out


def export_campus_bundle(outdir, campus, rows, hour, ledger=(), *, plant=None, model_set=None,
                         variant=None, ratings=None, filter_branches=(), system_cases=None, dispatch_rows=None,
                         chain_fingerprint=None, chain_stage=None, playback=None,
                         load_kinds=None) -> CampusBundle:
    """Write the bundle for one island ``hour`` (a label) from that hour's
    rows of the campus hourly table. ``ledger`` adds the caller's entries
    to the README's. ``plant`` (the aggregated plant, a ``psse_pack.Plant``)
    and ``model_set``/``variant`` (the GC-01 model set) go to the PSS/E
    pack, which then writes REPCA1, the psspy scripts and the citation;
    the bundle's own files do not change with them. ``ratings`` (a
    ``test_battery.PackRatings``, GC-28: the campus's declared plant
    ratings) goes to both the PSS/E and the EMT pack. ``filter_branches``
    (``harmonic_filter_export.FilterBranch``, the chosen harmonic filter set,
    DC review 08) are RAW fixed shunts, fundamental only, listed in the
    manifest; the EMT pack does not carry them. ``system_cases`` (DC 47),
    with ``dispatch_rows`` (``{dispatch point: DispatchHour}``), goes to
    the PSS/E pack, and ``playback`` (``emt_playback.Playback``, DC 50) to
    the EMT pack. ``chain_fingerprint`` with ``chain_stage`` (the study-chain
    record cited, one never without the other) goes to both. ``load_kinds`` is
    ``kinds_of_loads``'s: only an IT load gets load-model parameters, and the
    manifest's ``load_models`` states every load's kind and its source. A manifest without
    that key is from before load kinds, when every load got them."""
    refuse_built(campus)
    if dispatch_rows is not None and not isinstance(dispatch_rows, Mapping):
        raise ContractError(f"dispatch_rows must map each dispatch point to its DispatchHour, got "
                            f"{type(dispatch_rows).__name__}")
    if (system_cases is None) != (dispatch_rows is None):
        raise ContractError("campus bundle: give system_cases and their dispatch_rows together, or neither")
    if system_cases is not None:  # read twice below; the caps come before the first copy of the network
        system_cases = check_caps(system_cases, dispatch_rows, "campus bundle")
    dispatch_points = None if dispatch_rows is None else _dispatch_points(campus, dispatch_rows)
    case = f"{campus.name}_{hour}"
    out = Path(outdir) / case
    kinds = kinds_of_loads(campus, load_kinds)  # refuses before the first file
    hour_campus, raw_campus = _hour_campus(campus, rows)  # the EMT pack keeps the unit whole
    net = raw_campus.net
    f_hz = float(net.f_hz)

    lines, drafted, gfm, omitted, records, grid_id = _draft_records(raw_campus)
    for label, point in (dispatch_points or {}).items():
        _refuse_hour_records(label, point.campus, lines)
    from gridspine.handoff.psse_pack import SUBDIR, check_system_request, write_psse_pack  # noqa: PLC0415 (GC-04)
    system = {"system_cases": system_cases, "dispatch_points": dispatch_points, "chain_fingerprint": chain_fingerprint,
              "chain_stage": chain_stage}
    check_system_request(raw_campus, case, lines, plant=plant, **system)  # refuses before the first file
    out.mkdir(parents=True, exist_ok=True)
    write_raw(net, out / f"{case}.raw", title=f"{campus.name} hour {hour}", f_hz=f_hz,
              xdpp=source_reactances(lines), fixed_shunts=raw_fixed_shunts(filter_branches, dict(zip(net.bus["name"].astype(str), net.bus["vn_kv"]))))
    with open(out / f"{case}.dyr", "w", newline="\n") as f:
        f.write("".join(f"{ln}\n" for ln in lines))
    gfm_df = pd.DataFrame(gfm, columns=["unit_id", "bus_number", "machine_id", "model", "parameter", "value", "base",
                                        "source"])
    gfm_df.to_csv(out / "gfm_models.csv", index=False)
    dc_load = dc_load_rows(kinds)
    if len(dc_load):  # only a campus with an IT load gets the sidecar
        dc_load.to_csv(out / DC_LOAD_CSV, index=False)
    drafted_df = pd.DataFrame(drafted, columns=["unit", "record", "param", "value", "source"])
    psse = write_psse_pack(out / SUBDIR, raw_campus, case, lines, grid_id, plant=plant,
                           model_set=model_set, variant=variant, ratings=ratings, **system)
    assignment = model_assignment(raw_campus, net, drafted_df, gfm_df, omitted, kinds)
    assignment.to_csv(out / ASSIGNMENT, index=False)
    own_ledger = (LEDGER_GAS, *LEDGER[1:]) if records.get("GGOV1") else LEDGER
    if system_cases:
        own_ledger = tuple(LEDGER_GRID_CASES if e == LEDGER_GRID else e for e in own_ledger)
    if any(b.get("prime_mover") == "combined_cycle" for b in campus.island["units"].values()):  # gensets only
        own_ledger = (*own_ledger, LEDGER_CC, LEDGER_CC_LIMITS)
    _readme(out / "README.md", campus, hour, grid_id, records, drafted_df, gfm_df, omitted,
            [*own_ledger, *ledger], assignment, shunts_manifest(net), psse.get("incomplete"))
    manifest = {"case": case, "hour": str(hour), "f_hz": f_hz,
                "files": [f"{case}.raw", f"{case}.dyr", "gfm_models.csv",
                          *([DC_LOAD_CSV] if len(dc_load) else []), ASSIGNMENT, "README.md", "manifest.json"],
                "records": records, "gfm_units": sorted(gfm_df["unit_id"].unique().tolist()),
                "omitted": [u for u, _ in omitted], "pending_verification": PENDING,
                "event": {"kind": "islanding", "trip_machine": list(grid_id) if grid_id else None, "t_s": 0.0}}
    if filter_branches:  # the key only with a chosen set, so other manifests are unchanged
        manifest["harmonic_filter"] = {"raw_fixed_shunts": [b.name for b in filter_branches],
                                       "basis": RAW_COMMENT, "emt_pack": FILTER_NOT_IN_EMT}
    if "incomplete" in psse:  # only then, so a complete pack keeps its bytes
        manifest["incomplete"] = psse["incomplete"]
    if kinds:  # a campus without a load keeps its bytes
        manifest["load_models"] = {
            u: {"load_kind": k.kind, "kind_source": k.source, "model": DC_LOAD_MODEL if k.kind == IT_LOAD else None,
                **({"assumed_fel": DC_LOAD_PARAMS["Fel"]} if k.kind == IT_LOAD else {}),
                **({"contradicts": dict(zip(("campus_file", "site_facts"), k.contradicts))} if k.contradicts else {})}
            for u, k in kinds.items()}
    manifest.update(shunts_manifest(net))
    manifest["psse_pack"] = psse
    raw_r_note = export_note(net, f"RAW branch R is {OPERATING_WRITTEN}; {PSSE_SPLIT}")
    if raw_r_note:   # LG-05: only then, so a bundle without a library cable keeps its bytes
        manifest["raw_cable_r"] = raw_r_note
    from gridspine.handoff.emt_pack import bundle_emt_pack  # GC-06 EMT pack; local import
    manifest["emt_pack"] = bundle_emt_pack(out, hour_campus, rows, ratings=ratings, chain_fingerprint=chain_fingerprint,
                                           chain_stage=chain_stage, playback=playback)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return CampusBundle(out, records, drafted_df, omitted, assignment)


def model_assignment(campus, net, drafted, gfm, omitted, kinds) -> pd.DataFrame:
    """One row per RAW machine and per campus load: the records the bundle's
    .dyr writes for it and its status (``STATUSES``). A grid-following
    converter has none here; it is a placeholder because the PSS/E pack gives
    it the generic WECC set, which a plant adds REPCA1 to; the table does not
    depend on the plant. An IT load of ``kinds`` (``kinds_of_loads``) has the
    DC load model by name; any other load has none. This is the Expert model assignment and, filtered
    by status, the Guided list."""
    from gridspine.handoff.psse_pack import grid_following  # noqa: PLC0415 (local, as the pack call above)

    why = dict(omitted)
    rows = []
    for uid, *_ in machine_records(net):
        if uid == GRID:
            rows.append((uid, "grid", "GENCLS", "modelled", "infinite bus (H = 0) until the islanding trip"))
            continue
        kind = campus.units.at[uid, "kind"] if uid in campus.units.index else "compensator"
        own = drafted[drafted["unit"] == uid]
        if len(own):
            unsourced = own[own["source"].map(_placeholder)]["record"].value_counts().sort_index()
            steam_of = campus.island["units"][uid].get(_STEAM_OF)  # a drafted unit has an island block
            rows.append((uid, kind, " ".join(dict.fromkeys(own["record"])),
                         "missing" if uid in why else "placeholder" if len(unsourced) else "modelled",
                         (f"{why[uid]}; " if uid in why else "")
                         + (f"steam turbine of combined-cycle {steam_of}; GENSAL for a round-rotor GENROU (assumed); "
                          if steam_of else "")
                         + ("typical or assumed values: " + ", ".join(f"{m} {n}" for m, n in unsourced.items())
                            + " (see Drafted values)" if len(unsourced) else "every value sourced")))
        elif uid in set(gfm["unit_id"]):
            model = gfm.loc[gfm["unit_id"] == uid, "model"].iloc[0]
            rows.append((uid, kind, "", "pending", f"{model}: parameters by name in gfm_models.csv, record pending "
                                                    f"({_refusal(model)})"))
        elif grid_following(campus, uid):
            rows.append((uid, kind, "", "placeholder",
                         "omitted from this .dyr (see Omissions); the PSS/E v35 pack gives it the generic WECC "
                         "converter set (assumed), not OEM parameters"))
        else:
            rows.append((uid, kind, "", "missing", why.get(uid, "no dynamic record")))
    for uid, kind in kinds.items():
        if kind.kind == IT_LOAD:
            rows.append((uid, "load", "", "pending",
                         f"DC load model (constant-power electronic share): parameters by name in {DC_LOAD_CSV}, "
                         f"record pending ({_refusal(DC_LOAD_MODEL)}); the load is static in the .raw; {DC_LOAD_FEL}"))
        else:
            rows.append((uid, "load", "", "missing", _no_model_note(kind)))
    return pd.DataFrame(rows, columns=ASSIGNMENT_COLUMNS)


def _placeholder(source) -> bool:
    return is_placeholder(source) or str(source).endswith((f"({ASSUMED})", f"({CALCULATED})"))


def _refusal(model) -> str:
    """The writer's own refusal of ``model``: the reason is the writer's, not restated here."""
    try:
        check_model(model, DYR_VERSION)
    except NoPublicLayout as e:
        return str(e)
    raise ContractError(f"{model} is now pinned; write its record instead of listing it")


def _readme(path, campus, hour, grid_id, records, drafted, gfm, omitted, ledger, assignment, shunts,
            incomplete=None):
    if grid_id is None:
        raise ContractError("the campus net has no grid machine to trip; the islanding event cannot be named")
    lines = [f"# {campus.name}: island hour {hour}", "",
             *([incomplete["why"], ""] if incomplete else []),
             "A PSS/E v33 handoff for the client-grade island study (island plan I8). The first-pass "
             "checks that chose this hour are screenings; this case is for the study that decides.", "",
             "## Event", "",
             f"Islanding: trip the grid machine at bus {grid_id[0]}, ID '{grid_id[1]}', at t = 0 "
             "(the .raw is the hour before it, grid-connected).", "",
             "## Records", ""]
    lines += [f"- {model}: {n}" for model, n in records.items()]
    lines += [f"- grid-forming converters in gfm_models.csv: {gfm['unit_id'].nunique()}", "",
              *shunts_readme(shunts),
              "## Pending verification", "", f"- {PENDING}", "",
              "## Drafted values", "",
              "Every value below was drafted, not given by a datasheet for this unit; replace them with the "
              "OEM's before the study is relied on.", "",
              "| unit | record | parameter | value | source |", "|---|---|---|---|---|"]
    lines += [f"| {r.unit} | {r.record} | {r.param} | {r.value:g} | {r.source} |" for r in drafted.itertuples()]
    lines += ["", "Grid-forming parameters and their sources are in gfm_models.csv.", "",
              "## Converter control", "",
              f"PSCAD: emt/{CC_CSV}; PowerFactory: the same table with dgs_name, in powerfactory/<case>/{CC_CSV}. "
              "It carries each converter's control mode (GFM droop, GFM VSM "
              "or GFL) and its tuned droop, H_v, current limit and Q droop. PSS/E: the REGFM_A1/B1 records "
              "stay out of the .dyr until their CON order is verified (owner decision I8); their parameters "
              "are in gfm_models.csv by name.", "",
              "## Omissions", ""]
    lines += [f"- {uid}: {why}" for uid, why in omitted] or ["- none"]
    lines += ["", "## Model assignment", "",
              f"Per unit, in {ASSIGNMENT}: modelled (every value sourced), placeholder (written, or refused by "
              "name, with typical or assumed values), pending (parameters by name, record refused until its "
              "layout is pinned) or missing (no record, or no governor; never defaulted).", "",
              "| unit | kind | records | status | note |", "|---|---|---|---|---|"]
    lines += [f"| {r.unit_id} | {r.kind} | {r.records or '-'} | {r.status} | {r.note} |"
              for r in assignment.itertuples()]
    loads = assignment[assignment["kind"] == "load"]
    if (loads["status"] == "missing").any():
        lines += ["", "A load with the status missing is a constant load in the .raw. Its note gives its load kind; how it "
                      "rides through a voltage dip is not represented."]
    if (loads["status"] == "pending").any():
        lines += ["", f"The DC load model's electronic-load parameters and their sources are in {DC_LOAD_CSV}, for the IT "
                      "loads only."]
    if records.get("ESST4B"):
        lines += ["", "ESST4B, a static exciter, stands in for the brushless exciter of avr_pmg and avr_shunt "
                      "units (assumed)."]
    if records.get("TGOV1"):
        lines += ["", f"A combined-cycle unit has two rows: its gas turbine (GGOV1) under its own id and its steam "
                      f"turbine (TGOV1), <id>{ST_SUFFIX}, a machine of its own in the .raw at the same bus. The split "
                      "and the steam turbine's droop and limits are assumed, its lag T1 a placeholder; its GENSAL "
                      "stands in for a round-rotor GENROU, for which no generic set exists (assumed). The EMT pack "
                      "keeps the unit as one machine, so its machine count is one lower (see the Ledger)."]
    lines += ["", "## Ledger", ""] + [f"- {entry}" for entry in ledger]
    Path(path).write_text("\n".join(lines) + "\n")
