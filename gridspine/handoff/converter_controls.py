"""
The converter control table: per converter, its control mode and tuned
parameters, for the user's PSCAD and PowerFactory model templates.

The PSS/E path carries a grid-forming converter's parameters by WECC name
in the campus bundle's ``gfm_models.csv`` (the REGFM records stay out of
the .dyr until their CON order is verified, owner decision I8). PSCAD and
PowerFactory have no generic record to fill, so the EMT pack and the
PowerFactory export each carry this one table instead, and a model template
reads it by column name: ``converter_controls.csv`` (:data:`CSV`).

One row per converter unit of the campus (kinds :data:`KINDS`, sorted by
id; UPSs and STATCOMs hold no control mode and are not rows):

- ``element``, ``kind``, ``bus``; ``p_n_mw`` [MW] (the unit's P_n) and
  ``s_mva`` [MVA] (its S_n), the bases the values are on;
- ``control``: the campus island key (``gfm_droop``, ``gfm_vsm``,
  ``gfl_pq``, ``gfl_qu``, ``gfl_pf``, ``gfl_fw``), empty when the unit has
  no island entry at all; a key outside :data:`MODES` is refused;
- ``mode``: ``GFM droop``, ``GFM VSM``, ``GFL`` or ``not held``
  (:data:`MODES`);
- per parameter of :data:`PARAMS`, ``<param> [<unit>]`` and
  ``<param> source`` (the campus tag as written, e.g. ``campus (assumed)``
  for a tuned value). Values are finite numbers in :data:`FLOAT_FORMAT`;
  a bool, NaN or inf is refused. A grid-forming unit carries every
  parameter its mode uses; a parameter the mode does not use is empty. A
  grid-following unit carries only its current limit, when the campus
  holds one.

Values are the campus's own, after any applied GFM tuning (the tuning
writes its droop, τ_f, H_v and current limit into the campus island data,
tagged ``assumed``): droops in % on the unit's P_n, H_v in s on its S_n,
current limits in pu of its rated current. Nothing is converted, invented
or written as zero.

Generic engineering only.
"""

import math

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.island import _CONTROL_FIELDS, GFM_CONTROLS
from gridspine.schema.island import CONVERTER_KINDS as KINDS

CSV = "converter_controls.csv"
#: Every float in the table, so the same campus writes the same bytes.
FLOAT_FORMAT = "%.12g"

#: The control mode a template switches on, by campus island key.
MODES = {
    "gfm_droop": "GFM droop",
    "gfm_vsm": "GFM VSM",
    **{k: "GFL" for k in _CONTROL_FIELDS if k not in GFM_CONTROLS},
}
NOT_HELD = "not held"

#: The tuned parameters, in table order, with their units.
PARAMS = {
    "droop_pct": "%",
    "H_v_s": "s",
    "i_max_pu": "pu",
    "q_droop_pct": "%",
    "tau_f_s": "s",
    "k_gfm_min": "pu",
}

COLUMNS = (
    "element",
    "kind",
    "bus",
    "p_n_mw [MW]",
    "s_mva [MVA]",
    "control",
    "mode",
    *(c for p, u in PARAMS.items() for c in (f"{p} [{u}]", f"{p} source")),
)

#: The note a pack's README and manifest give the table (I8 included).
TABLE_DOC = (
    f"{CSV}: one row per converter (sorted by element), read by column name. mode is the "
    "control mode: GFM droop, GFM VSM, GFL, or not held (the campus has no island entry for "
    "the unit, so its control is unknown). Per parameter, '<param> [<unit>]' and "
    "'<param> source': droop_pct and q_droop_pct in % on the unit's P_n (p_n_mw), H_v_s in s "
    "on its S_n (s_mva), i_max_pu and k_gfm_min in pu of its rated current (S_n), tau_f_s in s. "
    "A GFM unit carries every parameter its mode uses, a GFL unit only its current limit when "
    "held; an unused parameter is empty, never zero. The PSS/E REGFM_A1/B1 records are still "
    "not written: their CON order is not verified (owner decision I8)."
)


def _uses(control) -> tuple:
    """The parameters of :data:`PARAMS` a control mode carries."""
    if control in GFM_CONTROLS:
        return tuple(p for p in PARAMS if p in _CONTROL_FIELDS[control])
    return ("i_max_pu",) if control is not None else ()


def _number(uid, kind, field, value) -> float:
    """``value`` as a finite float; a bool, NaN or inf is refused by name."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ContractError(
            f"{uid} ({kind}): {field} = {value!r} is not a finite number"
        )
    return float(value)


def _control(uid, kind, block):
    """The unit's island control key, or None when it has no island entry."""
    if block is None:
        return None
    if "control" not in block:
        raise ContractError(f"{uid} ({kind}): its island entry has no control field")
    control = block["control"]
    if control not in MODES:
        raise ContractError(
            f"{uid} ({kind}): island control {control!r} is not one of {sorted(MODES)}"
        )
    return control


def converter_controls(campus) -> pd.DataFrame:
    """The table of :data:`COLUMNS` for ``campus`` (see the module doc)."""
    from gridspine.handoff.campus_bundle import _source  # noqa: PLC0415 (campus_bundle imports this module)

    held = {(str(r.element), str(r.param)): r.value for r in campus.params.itertuples()}
    blocks = campus.island["units"]
    units = campus.units.sort_index()
    rows = []
    for uid, u in units[units["kind"].isin(KINDS)].iterrows():
        kind = u["kind"]
        control = _control(uid, kind, blocks.get(uid))
        uses = _uses(control)
        row = {
            "element": str(uid),
            "kind": kind,
            "bus": u["bus"],
            "p_n_mw [MW]": _number(uid, kind, "p_mw", u["p_mw"]),
            "s_mva [MVA]": _number(uid, kind, "s_mva", u["s_mva"]),
            "control": control,
            "mode": NOT_HELD if control is None else MODES[control],
        }
        for p, unit in PARAMS.items():
            v = held.get((str(uid), p)) if p in uses else None
            if v is None and control in GFM_CONTROLS and p in uses:
                raise ContractError(
                    f"{uid} ({kind}): {MODES[control]} needs {p}, which the campus does not hold"
                )
            row[f"{p} [{unit}]"] = None if v is None else _number(uid, kind, p, v)
            row[f"{p} source"] = None if v is None else _source(campus, uid, p)
        rows.append(row)
    return pd.DataFrame(rows, columns=list(COLUMNS))


def to_csv(table: pd.DataFrame) -> str:
    """The table's CSV bytes: rows as given, floats as :data:`FLOAT_FORMAT`."""
    return table.to_csv(index=False, lineterminator="\n", float_format=FLOAT_FORMAT)


def csv_text(campus) -> str:
    """:func:`converter_controls` as the CSV a pack writes."""
    return to_csv(converter_controls(campus))


def with_dgs_names(table: pd.DataFrame, names: pd.DataFrame) -> pd.DataFrame:
    """
    ``table`` with a ``dgs_name`` column after ``element``: the ``ElmGenstat``
    the DGS writer wrote for it (``DgsExport.names``). A converter the DGS has
    no element for is refused by name, never left empty.
    """
    sgen = names[(names["pp_table"] == "sgen") & (names["dgs_class"] == "ElmGenstat")]
    by_name = dict(zip(sgen["pp_name"].astype(str), sgen["dgs_name"]))
    missing = [e for e in table["element"] if e not in by_name]
    if missing:
        raise ContractError(
            f"converters with no ElmGenstat in the DGS, so no dgs_name to join: {missing}"
        )
    out = table.copy()
    out.insert(1, "dgs_name", [by_name[e] for e in out["element"]])
    return out
