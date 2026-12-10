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

- ``element``, ``kind``, ``bus``; ``p_mw`` [MW] and ``s_mva`` [MVA], the
  bases the values are on;
- ``control``: the campus island key (``gfm_droop``, ``gfm_vsm``,
  ``gfl_pq``, ``gfl_qu``, ``gfl_pf``, ``gfl_fw``), empty when the unit has
  no island data;
- ``mode``: ``GFM droop``, ``GFM VSM``, ``GFL`` or ``not held``
  (:data:`MODES`);
- per parameter of :data:`PARAMS`, ``<param> [<unit>]`` and
  ``<param> source`` (the campus tag). A grid-forming unit carries every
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

import pandas as pd

from gridspine.schema.contracts import ContractError
from gridspine.schema.island import _CONTROL_FIELDS, GFM_CONTROLS
from gridspine.schema.island import CONVERTER_KINDS as KINDS

CSV = "converter_controls.csv"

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
    "element", "kind", "bus", "p_mw [MW]", "s_mva [MVA]", "control", "mode",
    *(c for p, u in PARAMS.items() for c in (f"{p} [{u}]", f"{p} source")),
)

#: The note a pack's README and manifest give the table (I8 included).
NOTE = (
    f"{CSV}: one row per converter, its control mode (GFM droop, GFM VSM, GFL or "
    "not held) and its tuned droop, H_v, current limit and Q droop with their campus "
    "sources, for the model template to read by column name. Droops are in % on the "
    "unit's P_n, H_v in s on its S_n. The PSS/E REGFM_A1/B1 records are still not "
    "written: their CON order is not verified (owner decision I8)."
)


def _uses(control) -> tuple:
    """The parameters of :data:`PARAMS` a control mode carries."""
    if control in GFM_CONTROLS:
        return tuple(p for p in PARAMS if p in _CONTROL_FIELDS[control])
    return ("i_max_pu",) if control is not None else ()


def converter_controls(campus) -> pd.DataFrame:
    """The table of :data:`COLUMNS` for ``campus`` (see the module doc)."""
    held = {
        (str(r.element), str(r.param)): (float(r.value), str(r.source))
        for r in campus.params.itertuples()
    }
    blocks = campus.island["units"]
    units = campus.units.sort_index()
    rows = []
    for uid, u in units[units["kind"].isin(KINDS)].iterrows():
        control = (blocks.get(uid) or {}).get("control")
        uses = _uses(control)
        row = {
            "element": str(uid), "kind": u["kind"], "bus": u["bus"],
            "p_mw [MW]": float(u["p_mw"]), "s_mva [MVA]": float(u["s_mva"]),
            "control": control, "mode": MODES[control] if control is not None else NOT_HELD,
        }
        for p, unit in PARAMS.items():
            v = held.get((str(uid), p)) if p in uses else None
            if v is None and control in GFM_CONTROLS and p in uses:
                raise ContractError(f"{uid}: {MODES[control]} needs {p}, which the campus does not hold")
            row[f"{p} [{unit}]"] = None if v is None else v[0]
            row[f"{p} source"] = None if v is None else v[1]
        rows.append(row)
    return pd.DataFrame(rows, columns=list(COLUMNS))


def csv_text(campus) -> str:
    """:func:`converter_controls` as the CSV a pack writes."""
    return converter_controls(campus).to_csv(index=False, lineterminator="\n")


def with_dgs_names(table: pd.DataFrame, names: pd.DataFrame) -> pd.DataFrame:
    """``table`` with a ``dgs_name`` column after ``element``: the ``ElmGenstat``
    the DGS writer wrote for it (``DgsExport.names``), empty when it wrote none."""
    sgen = names[(names["pp_table"] == "sgen") & (names["dgs_class"] == "ElmGenstat")]
    by_name = dict(zip(sgen["pp_name"].astype(str), sgen["dgs_name"]))
    out = table.copy()
    out.insert(1, "dgs_name", [by_name.get(e) for e in out["element"]])
    return out
