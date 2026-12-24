"""
The EMT parameter workbook: plant data, one CSV per sheet, for PSCAD and RSCAD.

An EMT or HIL model (TRGC 05, 07, 17, 19–23) is built by hand from plant
data. The workbook lists what the campus model holds, sheet by sheet, and
names every field an EMT model needs that it does not hold. Nothing is
invented and nothing is written as zero: a missing field is an empty cell
and a row of ``to_be_supplied.csv`` (sheet, element, param, why).

Sheets (:data:`SHEET_FIELDS`): ``plant_units``, ``gensets``, ``converters``,
``transformers``, ``earthing_transformers``, ``cables``, ``filters``, ``protection_relays``,
``insulation``, and ``series_capacitors`` only when the campus has one
(:data:`OPTIONAL_SHEETS`). A row is one element. A value column is headed
``<param> [<unit>]`` and is followed by ``<param> source``. The source is the
campus tag (measured, datasheet, assumed) or, for a value the campus holds
untagged (a bus's nominal voltage, a capacitor bank's step count, a vector
group given in the file), :data:`UNTAGGED`. A vector group the campus
defaulted is ``assumed``. The unit of a column is the unit the campus schema
fixes by the field's name (:data:`PARAM_UNITS`): ``pfe_kw`` stays in kW
beside ``sn_mva`` in MVA; no value is converted. A field without a unit
entry is refused, never guessed.

Gensets and converters carry their island data (inertia, governor, droops,
current limit) where the campus holds it; a unit without it lists the fields
an EMT machine or converter model needs. Fields the campus schema never holds
are always listed as to be supplied: transformer saturation and inrush data,
cable geometry for a frequency-dependent model, the manufacturer's EMT
converter model, a time-delayed relay's curve, and the insulation data (BIL,
surge arrester).

``RSCAD_NOTES.md`` names the same sheets for a real-time (HIL) build.

Generic engineering only; TRGC numbers are cited, nothing else.
"""

import pandas as pd

from gridspine.ingest.campus import _UNIT_FIELDS
from gridspine.schema.contracts import ContractError
from gridspine.schema.island import _CONTROL_FIELDS
from gridspine.schema.island import CONVERTER_KINDS as _ISLAND_CONVERTERS
from gridspine.schema.switches import refuse_built

#: The unit of each field, fixed by the campus schema's field name.
PARAM_UNITS = {
    "p_mw": "MW",
    "s_mva": "MVA",
    "e_mwh": "MWh",
    "pf": "-",
    "k_sc": "pu",
    "rx_sc": "-",
    "xd_pp": "pu",
    "xd_sat": "pu",
    "x2_pu": "pu",
    "x0_pu": "pu",
    "r_n_ohm": "ohm",
    "ik_sustained_pu": "pu",
    "H_s": "s",
    "T_g_s": "s",
    "cos_phi_r": "-",
    "q_mvar": "Mvar",
    "pf_rated": "-",
    "cos_phi": "-",
    "i_max_pu": "pu",
    "droop_pct": "%",
    "q_droop_pct": "%",
    "tau_f_s": "s",
    "H_v_s": "s",
    "k_gfm_min": "pu",
    "fw_k_mw_per_hz": "MW/Hz",
    "fw_deadband_hz": "Hz",
    "fw_delay_s": "s",
    "fw_ramp_mw_per_s": "MW/s",
    "fw_p_limit_mw": "MW",
    "emt_model": "-",
    "sn_mva": "MVA",
    "vn_hv_kv": "kV",
    "vn_lv_kv": "kV",
    "vk_percent": "%",
    "vkr_percent": "%",
    "pfe_kw": "kW",
    "i0_percent": "%",
    "vector_group": "-",
    "saturation_curve": "pu flux vs pu current",
    "knee_voltage_pu": "pu",
    "air_core_reactance_pu": "pu",
    "x0_ohm": "ohm",
    "r_n_hv_ohm": "ohm",
    "r_n_lv_ohm": "ohm",
    "tap_changer": "-",
    "tap_side": "-",
    "tap_neutral": "-",
    "tap_min": "-",
    "tap_max": "-",
    "tap_pos": "-",
    "tap_step_percent": "%",
    "length_km": "km",
    "r_ohm_per_km": "ohm/km",
    "x_ohm_per_km": "ohm/km",
    "c_nf_per_km": "nF/km",
    "max_i_ka": "kA",
    "r0_ohm_per_km": "ohm/km",
    "x0_ohm_per_km": "ohm/km",
    "c0_nf_per_km": "nF/km",
    "cable_geometry": "-",
    "xc_ohm": "ohm",
    "i_rated_ka": "kA",
    "mov_protective_level_kv": "kV",
    "mov_energy_mj": "MJ",
    "damping_reactor_mh": "mH",
    "steps": "-",
    "i_pickup_ka": "kA",
    "i_pickup_e_ka": "kA",
    "t_min_s": "s",
    "curve": "-",
    "vn_kv": "kV",
    "ik_rated_ka": "kA",
    "bil_kv": "kV",
    "arrester_ur_kv": "kV",
    "arrester_uc_kv": "kV",
    "arrester_energy_kj_per_kv": "kJ/kV",
    # DC 50: the network tables (emt_network)
    "r_ohm": "ohm",
    "x_ohm": "ohm",
    "r0_ohm": "ohm",
    "b_us": "uS",
    "g_us": "uS",
    "b0_us": "uS",
    "parallel": "-",
    "windv1_pu": "pu",
    "windv2_pu": "pu",
    "shift_degree": "deg",
    "vm_pu": "pu",
    "va_degree": "deg",
    "step": "-",
    "max_step": "-",
    # DC 50: the load playback (emt_playback)
    "time_s": "s",
    "load_mw": "MW",
    "poc_mw": "MW",
    "bess_mw": "MW",
    "resolution_s": "s",
    "samples": "-",
    "max_step_load_mw": "MW",
    "max_step_poc_mw": "MW",
    "max_step_bess_mw": "MW",
    "focus_start_s": "s",
    "focus_end_s": "s",
    "window_mean_load_mw": "MW",
    "dispatch_load_mw": "MW",
}

#: The provenance of a value the campus holds without a tag.
UNTAGGED = "campus (untagged)"
CONVERTER_KINDS = (*_ISLAND_CONVERTERS, "ups")
#: The fields of each sheet, in column order.
SHEET_FIELDS = {
    "plant_units": ("p_mw", "s_mva", "e_mwh", "pf"),
    "gensets": (
        "s_mva",
        "xd_pp",
        "rx_sc",
        "xd_sat",
        "x2_pu",
        "x0_pu",
        "r_n_ohm",
        "ik_sustained_pu",
        "H_s",
        "T_g_s",
        "droop_pct",
        "q_droop_pct",
        "cos_phi_r",
    ),
    "converters": (
        "s_mva",
        "q_mvar",
        "k_sc",
        "rx_sc",
        "pf_rated",
        "cos_phi",
        "i_max_pu",
        "droop_pct",
        "q_droop_pct",
        "tau_f_s",
        "H_v_s",
        "k_gfm_min",
        "fw_k_mw_per_hz",
        "fw_deadband_hz",
        "fw_delay_s",
        "fw_ramp_mw_per_s",
        "fw_p_limit_mw",
        "emt_model",
    ),
    "transformers": (
        "sn_mva",
        "vn_hv_kv",
        "vn_lv_kv",
        "vk_percent",
        "vkr_percent",
        "pfe_kw",
        "i0_percent",
        "vector_group",
        "saturation_curve",
        "knee_voltage_pu",
        "air_core_reactance_pu",
        "r_n_hv_ohm",
        "r_n_lv_ohm",
        "tap_changer",
        "tap_side",
        "tap_neutral",
        "tap_min",
        "tap_max",
        "tap_pos",
        "tap_step_percent",
    ),
    "earthing_transformers": ("x0_ohm", "r_n_ohm"),
    "cables": (
        "length_km",
        "r_ohm_per_km",
        "x_ohm_per_km",
        "c_nf_per_km",
        "max_i_ka",
        "r0_ohm_per_km",
        "x0_ohm_per_km",
        "c0_nf_per_km",
        "cable_geometry",
    ),
    "series_capacitors": (
        "xc_ohm",
        "i_rated_ka",
        "mov_protective_level_kv",
        "mov_energy_mj",
        "damping_reactor_mh",
    ),
    "filters": ("q_mvar", "steps"),
    "protection_relays": ("i_pickup_ka", "i_pickup_e_ka", "t_min_s", "curve"),
    "insulation": (
        "vn_kv",
        "ik_rated_ka",
        "bil_kv",
        "arrester_ur_kv",
        "arrester_uc_kv",
        "arrester_energy_kj_per_kv",
    ),
}
#: Sheets written only when the campus has such an element, so a pack
#: without one stays byte-identical to one written before the sheet existed.
OPTIONAL_SHEETS = ("series_capacitors",)
#: The sheets every pack carries.
SHEETS = tuple(s for s in SHEET_FIELDS if s not in OPTIONAL_SHEETS)

#: Why an EMT model needs a field the campus schema never holds.
EMT_ONLY = {
    "emt_model": "the manufacturer's EMT converter model and its parameter set (TRGC 05, 07, 21)",
    "saturation_curve": "transformer saturation for energisation and inrush studies (TRGC 17, 22)",
    "knee_voltage_pu": "transformer saturation knee for energisation and inrush studies (TRGC 17, 22)",
    "air_core_reactance_pu": "transformer air-core reactance for inrush studies (TRGC 17, 22)",
    "cable_geometry": "conductor and screen geometry and laying for a frequency-dependent cable model (TRGC 22)",
    "bil_kv": "basic insulation level for insulation coordination (TRGC 22)",
    "arrester_ur_kv": "surge arrester rated voltage for insulation coordination (TRGC 22)",
    "arrester_uc_kv": "surge arrester continuous operating voltage for insulation coordination (TRGC 22)",
    "arrester_energy_kj_per_kv": "surge arrester energy capability for insulation coordination (TRGC 22)",
    "i_rated_ka": "series capacitor rated current, for its overload and protection duty in the EMT model "
    "(IEC 60143-1, TRGC 22)",
    "mov_protective_level_kv": "series capacitor varistor (MOV) protective level, which limits the voltage across "
    "the bank in a fault (IEC 60143-2, TRGC 22)",
    "mov_energy_mj": "series capacitor varistor (MOV) energy capability, which sets when the bypass operates "
    "(IEC 60143-2, TRGC 22)",
    "damping_reactor_mh": "series capacitor discharge-current damping reactor, in the bypass path "
    "(IEC 60143-2, TRGC 22)",
}
#: The fault model a series capacitor gets in the pack's fault levels, by ``protection``.
_CAP_FAULT_MODEL = {
    "bypassed": "a voltage-limiting device in parallel: the fault model shorts it (IEC 60909-0)",
    "none": "no voltage-limiting device: the fault model keeps it in circuit (r - jXc)",
}
#: The fields only a bank with a voltage-limiting device has.
_CAP_DEVICE = ("mov_protective_level_kv", "mov_energy_mj", "damping_reactor_mh")
#: A genset's island data an EMT machine model needs (inertia, governor,
#: excitation ceiling, AVR droop, rated power factor).
GENSET_DYNAMIC = ("xd_sat", "H_s", "T_g_s", "q_droop_pct", "cos_phi_r")
#: Island control fields that are curves, not numbers (not a workbook column).
_CURVES = ("qu_points",)
_TAP_FIELDS = (
    "tap_changer",
    "tap_side",
    "tap_neutral",
    "tap_min",
    "tap_max",
    "tap_pos",
    "tap_step_percent",
)
_TAP_KEYS = ("changer", "side", "neutral", "min", "max", "pos")
_NO_TAP_WHY = "no tap changer entered; modelled at nominal ratio"
_TAP_NOTE = (
    "tap_pos is the position the study used (neutral when none was entered); a campus "
    "study that moves on-load taps lists its re-check positions in campus_invest_taps.csv"
)
_NEUTRAL_R_WHY = "neutral resistor of a resistance-earthed winding, for zero-sequence and earth-fault studies (TRGC 17)"
#: Per control mode, the island parameters an EMT converter model needs
#: (the island schema's, less its curves).
CONTROL_DYNAMIC = {
    mode: tuple(f for f in fields if f not in _CURVES)
    for mode, fields in _CONTROL_FIELDS.items()
}
_CABLE_ZERO_WHY = "cable zero sequence for unbalanced faults and auto-reclose (TRGC 17)"
_CURVE_WHY = "a time-delayed relay's characteristic (curve type and time multiplier) for auto-reclose (TRGC 17)"
_IMAX_WHY = (
    "converter current limit for fault ride-through in the EMT model (TRGC 05, 07)"
)
_CONTROL_WHY = "converter control parameter for the EMT model (TRGC 05, 07, 21)"
_GENSET_WHY = "genset island data not held: inertia, governor and excitation for the EMT machine model (TRGC 05, 19)"
_NO_CONTROL_WHY = "converter control mode not held (no island data): the EMT model needs it (TRGC 05, 07, 21)"
_PLANT_WHY = "required by the campus schema for this element"

SUPPLY_COLUMNS = ["sheet", "element", "param", "why"]
RSCAD_NOTES = "RSCAD_NOTES.md"


def header(param) -> str:
    """``<param> [<unit>]``; a field without a unit entry is refused."""
    if param not in PARAM_UNITS:
        raise ContractError(
            f"workbook field {param!r} has no unit in PARAM_UNITS; a unit is never guessed"
        )
    return f"{param} [{PARAM_UNITS[param]}]"


class _Sheet:
    def __init__(self, name, held):
        self.name, self.fields, self.held = name, SHEET_FIELDS[name], held
        self.rows, self.gaps = [], []

    def gap(self, element, param, why):
        self.gaps.append(
            {"sheet": self.name, "element": element, "param": param, "why": why}
        )

    def add(self, element, fixed, required):
        """
        One row for ``element``: ``fixed`` text columns, then every field's
        value and source; each ``required`` field not held is a gap with its
        reason.
        """
        row = {"element": element, **fixed}
        for p in self.fields:
            v = self.held.get((element, p))
            row[header(p)] = None if v is None else v[0]
            row[f"{p} source"] = None if v is None else v[1]
            if v is None and p in required:
                self.gap(element, p, required[p])
        self.rows.append(row)

    def frame(self, fixed_cols) -> pd.DataFrame:
        cols = ["element", *fixed_cols]
        for p in self.fields:
            cols += [header(p), f"{p} source"]
        return pd.DataFrame(self.rows, columns=cols)


def _held(campus) -> dict:
    """``{(element, param): (value, source)}`` from the campus's tagged values."""
    p = campus.params
    return {
        (str(r.element), str(r.param)): (float(r.value), str(r.source))
        for r in p.itertuples()
    }


def _emt(fields) -> dict:
    return {f: EMT_ONLY[f] for f in fields if f in EMT_ONLY}


def _schema(fields) -> dict:
    return dict.fromkeys(fields, _PLANT_WHY)


def workbook(campus) -> tuple:
    """``({sheet: frame}, to_be_supplied frame)`` for the campus."""
    refuse_built(campus)
    held = _held(campus)
    net = campus.net
    blocks = campus.island["units"]
    units = campus.units.sort_index()
    sheets = {}

    s = _Sheet("plant_units", held)
    for uid, u in units.iterrows():
        need = _schema(f for f in _UNIT_FIELDS[u["kind"]] if f in s.fields)
        s.add(str(uid), {"kind": u["kind"], "bus": u["bus"]}, need)
    sheets["plant_units"] = (s, ["kind", "bus"])

    s = _Sheet("gensets", held)
    for uid, u in units[units["kind"] == "genset"].iterrows():
        block = blocks.get(uid) or {}
        need = {
            **_schema(("s_mva", "xd_pp", "rx_sc")),
            **dict.fromkeys(GENSET_DYNAMIC, _GENSET_WHY),
        }
        fixed = {
            "bus": u["bus"],
            **{k: block.get(k) for k in ("governor", "excitation", "neutral_earthing")},
        }
        s.add(str(uid), fixed, need)
    sheets["gensets"] = (s, ["bus", "governor", "excitation", "neutral_earthing"])

    s = _Sheet("converters", held)
    for uid, u in units[units["kind"].isin(CONVERTER_KINDS)].iterrows():
        control = (blocks.get(uid) or {}).get("control")
        need = {**_schema(("s_mva",)), **_emt(s.fields)}
        if u["kind"] != "ups":
            need["i_max_pu"] = _IMAX_WHY
            if control is None:
                s.gap(str(uid), "control", _NO_CONTROL_WHY)
            else:
                need.update(dict.fromkeys(CONTROL_DYNAMIC[control], _CONTROL_WHY))
        s.add(str(uid), {"kind": u["kind"], "bus": u["bus"], "control": control}, need)
    for name, c in campus.compensation.sort_index().iterrows():
        if c["kind"] == "statcom":
            need = {**_schema(("q_mvar",)), **_emt(s.fields)}
            s.add(
                str(name), {"kind": "statcom", "bus": c["bus"], "control": None}, need
            )
    sheets["converters"] = (s, ["kind", "bus", "control"])

    s = _Sheet("transformers", held)
    for _, t in net.trafo.sort_values("name").iterrows():
        name = str(t["name"])
        w = campus.windings.get(name)
        fixed = {
            "hv_bus": str(net.bus.at[t["hv_bus"], "name"]),
            "lv_bus": str(net.bus.at[t["lv_bus"], "name"]),
        }
        if w:
            assumed = any(
                a.startswith(f"{name}: no vector_group") for a in campus.assumptions
            )
            held[(name, "vector_group")] = (
                _vector_group(w),
                "assumed" if assumed else UNTAGGED,
            )
        tap = campus.taps.get(name)
        if tap:
            for f, k in zip(_TAP_FIELDS, _TAP_KEYS):
                held[(name, f)] = (tap[k], UNTAGGED)
            step = held.get((name, "tap.step_percent"))
            if step:
                held[(name, "tap_step_percent")] = step
        need = {**_schema(s.fields[:7]), **_emt(s.fields)}
        need["tap_changer"] = _NO_TAP_WHY
        for side, kind in campus.earthing.get(name, {}).items():
            if kind == "resistance":
                need[f"r_n_{side}_ohm"] = _NEUTRAL_R_WHY
        fixed.update(_earthing_columns(name, w, campus.assumptions))
        fixed["tap_note"] = _TAP_NOTE if tap else None
        s.add(name, fixed, need)
    sheets["transformers"] = (s, _TRAFO_FIXED)

    s = _Sheet("earthing_transformers", held)
    for name, e in campus.earthing_transformers.sort_index().iterrows():
        solid = pd.isna(e["r_n_ohm"])
        kv = float(net.bus.loc[net.bus["name"] == e["bus"], "vn_kv"].iloc[0])
        s.add(
            str(name),
            {
                "bus": e["bus"],
                "referred_to_kv": kv,
                "neutral": "solid" if solid else "resistance",
            },
            _schema(("x0_ohm",)),
        )
    sheets["earthing_transformers"] = (s, ["bus", "referred_to_kv", "neutral"])

    s = _Sheet("cables", held)
    for _, ln in net.line.sort_values("name").iterrows():
        need = {
            **_schema(s.fields[:5]),
            **dict.fromkeys(s.fields[5:8], _CABLE_ZERO_WHY),
            **_emt(s.fields),
        }
        fixed = {
            "from_bus": str(net.bus.at[ln["from_bus"], "name"]),
            "to_bus": str(net.bus.at[ln["to_bus"], "name"]),
        }
        s.add(str(ln["name"]), fixed, need)
    sheets["cables"] = (s, ["from_bus", "to_bus"])

    caps = campus.series_capacitors
    if not caps.empty:  # GC-01f: only then, so a pack without one stays byte-identical
        s = _Sheet("series_capacitors", held)
        for name, c in caps.sort_index().iterrows():
            # Xc as the net holds it; a ``k`` entry's tag is on k, so the value carries k's source
            held[(str(name), "xc_ohm")] = (float(c["xc_ohm"]), str(c["source"]))
            emt = _emt(s.fields)
            if c["protection"] == "none":
                emt = {f: why for f, why in emt.items() if f not in _CAP_DEVICE}
            fixed = {
                "from_bus": c["from_bus"],
                "to_bus": c["to_bus"],
                "protection": c["protection"],
                "fault_model": _CAP_FAULT_MODEL[c["protection"]],
            }
            s.add(str(name), fixed, {**_schema(("xc_ohm",)), **emt})
        sheets["series_capacitors"] = (
            s,
            ["from_bus", "to_bus", "protection", "fault_model"],
        )

    s = _Sheet("filters", held)
    for name, c in campus.compensation.sort_index().iterrows():
        if c["kind"] == "statcom":
            continue
        need = _schema(("q_mvar",))
        if c["kind"] == "capacitor_bank":
            held[(str(name), "steps")] = (float(c["steps"]), UNTAGGED)
            need["steps"] = _PLANT_WHY
        s.add(str(name), {"kind": c["kind"], "bus": c["bus"]}, need)
    sheets["filters"] = (s, ["kind", "bus"])

    s = _Sheet("protection_relays", held)
    # only with a relay on a transformer, so a pack without one stays byte-identical
    sided = (campus.relays["kind"] == "trafo").any()
    for _, r in campus.relays.sort_values("relay").iterrows():
        need = {"curve": _CURVE_WHY} if r["timing"] == "time_delayed" else {}
        fixed = {
            "branch": r["branch"],
            "kind": r["kind"],
            "fault_bus": r["fault_bus"],
            "timing": r["timing"],
        }
        if sided:
            fixed["side"] = r["side"] or ("not stated" if r["kind"] == "trafo" else "")
        s.add(str(r["relay"]), fixed, need)
    sheets["protection_relays"] = (
        s,
        ["branch", "kind", "fault_bus", "timing", *(["side"] if sided else [])],
    )

    s = _Sheet("insulation", held)
    for _, b in net.bus.sort_values("name").iterrows():
        name = str(b["name"])
        held[(name, "vn_kv")] = (float(b["vn_kv"]), UNTAGGED)
        s.add(name, {}, _emt(s.fields))
    sheets["insulation"] = (s, [])

    frames = {name: sh.frame(cols) for name, (sh, cols) in sheets.items()}
    gaps = [g for sh, _ in sheets.values() for g in sh.gaps]
    return frames, pd.DataFrame(gaps, columns=SUPPLY_COLUMNS)


_TRAFO_FIXED = [
    "hv_bus",
    "lv_bus",
    "earthing_hv",
    "earthing_hv source",
    "earthing_lv",
    "earthing_lv source",
    "assumed",
    "tap_note",
]


def _earthing_columns(name, w, assumptions) -> dict:
    """
    Each winding's neutral earthing mode (``delta``, ``isolated``, ``solid`` or
    ``resistance``), its source (``assumed`` when the ingest took it, with the
    reason in ``assumed``), and every assumption the campus made for the unit.
    """
    own = [a for a in assumptions if a.startswith(f"{name}: ")]
    out = {"assumed": "; ".join(own) or None}
    for side in ("hv", "lv"):
        mode = (w or {}).get(f"{side}_earth")
        given = None if not w else "delta" if w[side] == "D" else mode
        took = any(
            a.startswith(f"{name}: {side.upper()} neutral earthing") for a in own
        )
        out[f"earthing_{side}"] = given
        out[f"earthing_{side} source"] = (
            None if given is None else "assumed" if took else UNTAGGED
        )
    return out


def _vector_group(w) -> str:
    """
    The IEC vector group of the campus windings (``YN`` when the star
    point is earthed, solidly or through a resistance).
    """
    hv = w["hv"] + ("N" if w.get("hv_earth") not in (None, "isolated") else "")
    lv = w["lv"].lower() + ("n" if w.get("lv_earth") not in (None, "isolated") else "")
    return f"{hv}{lv}{w['clock']}"


def rscad_notes(series_caps: bool = False) -> str:
    """
    The RSCAD (HIL, TRGC 23) note: the same sheets, how they map. The
    series-capacitor row is there only when the pack has that sheet.
    """
    lines = [
        "# RSCAD notes (HIL, TRGC 23)",
        "",
        "The parameter workbook in this pack serves the real-time (RSCAD) build as it serves PSCAD.",
        "Each sheet is one CSV, one row per element; a value column is `<param> [<unit>]`, followed by",
        f"`<param> source` (measured, datasheet, assumed, or `{UNTAGGED}` for a value the campus holds",
        "without a tag). Empty cells are listed in `to_be_supplied.csv`; none is zero.",
        "",
        "| Sheet | File | RSCAD use |",
        "|---|---|---|",
        "| plant_units | `plant_units.csv` | ratings of every unit; loads as dynamic loads |",
        "| gensets | `gensets.csv` | synchronous machine, governor and exciter data |",
        "| converters | `converters.csv` | converter ratings, control mode and limits; the manufacturer's "
        "real-time model replaces the EMT model in HIL |",
        "| transformers | `transformers.csv` | transformer models incl. saturation (to be supplied), winding neutral earthing modes and resistors, tap changer |",
        "| earthing_transformers | `earthing_transformers.csv` | zero-sequence earth reference: source impedance and neutral resistor, referred to the bus kV (header only when none entered) |",
        "| cables | `cables.csv` | PI or travelling-wave cable sections |",
        *(
            [
                "| series_capacitors | `series_capacitors.csv` | series capacitor banks: Xc at the campus "
                "frequency, the MOV, bypass and damping data (to be supplied) |"
            ]
            if series_caps
            else []
        ),
        "| filters | `filters.csv` | capacitor banks and shunt reactors |",
        "| protection_relays | `protection_relays.csv` | relay settings for the protection under test |",
        "| insulation | `insulation.csv` | BIL and arrester data (not used in HIL; listed for completeness) |",
        "",
        "The Thevenin set (`thevenin_set.csv`) and the case schedule (`case_schedule.csv`) give the grid",
        "source and the test cases; the real-time time step is the engineer's choice.",
        "",
    ]
    return "\n".join(lines)
