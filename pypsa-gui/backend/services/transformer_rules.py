"""
Transformer voltage validation, voltage enrichment, and type sanitisation.

Extracted verbatim from `routers/network.py`; `routers.network` re-exports
every name. `_validate_transformer_voltage` raises `HTTPException` — it is a
request validator, and returning a 400 is its whole job; `services/chat_tools.py`
raises the same way. That is a framework import, not a router import: nothing
here imports anything under `routers/`.
"""
from __future__ import annotations

from fastapi import HTTPException


# Tolerance (kV) when matching declared v_nom_X against actual bus voltages.
# Loose enough to accept 132 vs 132.0001 floats but tight enough to reject any
# real mismatch (380 vs 220 differs by 160 kV — far past 0.5).
_VNOM_TOL_KV = 0.5


def _validate_transformer_voltage(n, bus0: str, bus1: str,
                                  v_nom_0: float | None, v_nom_1: float | None) -> None:
    """
    Reject creation/edit when the declared step doesn't match the buses.

    `v_nom_0 is None` OR `v_nom_1 is None` ⇒ user opted out of the check
    (omitted the field from the payload, or picked Custom and left it
    blank). Allows either orientation — bus0 may be the high or low side.
    Legacy `<= 0` sentinel still honoured for old project files / external
    callers that send 0.0.
    """
    if v_nom_0 is None or v_nom_1 is None or v_nom_0 <= 0.0 or v_nom_1 <= 0.0:
        return
    if bus0 not in n.buses.index:
        raise HTTPException(404, f"Bus '{bus0}' not found")
    if bus1 not in n.buses.index:
        raise HTTPException(404, f"Bus '{bus1}' not found")
    actual_0 = float(n.buses.at[bus0, "v_nom"]) if "v_nom" in n.buses.columns else 0.0
    actual_1 = float(n.buses.at[bus1, "v_nom"]) if "v_nom" in n.buses.columns else 0.0
    same_orientation = (
        abs(actual_0 - v_nom_0) <= _VNOM_TOL_KV
        and abs(actual_1 - v_nom_1) <= _VNOM_TOL_KV
    )
    swapped_orientation = (
        abs(actual_0 - v_nom_1) <= _VNOM_TOL_KV
        and abs(actual_1 - v_nom_0) <= _VNOM_TOL_KV
    )
    if not (same_orientation or swapped_orientation):
        raise HTTPException(
            400,
            f"Voltage mismatch: transformer expects {v_nom_0:g}/{v_nom_1:g} kV "
            f"but bus '{bus0}' is {actual_0:g} kV and bus '{bus1}' is {actual_1:g} kV. "
            "Adjust the bus v_nom values or pick a transformer type that matches.",
        )


def _enrich_transformer_voltage(rows: list[dict], n) -> list[dict]:
    """
    Inject derived v_nom_0/v_nom_1 from connected buses into each row.

    PyPSA stores voltages on the buses, not on the Transformer. The GUI
    surfaces these as columns in the bottom-panel table and the right-panel
    properties view, so we attach them here on the read path.
    """
    if "v_nom" not in n.buses.columns:
        return rows
    for r in rows:
        bus0 = r.get("bus0")
        bus1 = r.get("bus1")
        r["v_nom_0"] = float(n.buses.at[bus0, "v_nom"]) if bus0 in n.buses.index else None
        r["v_nom_1"] = float(n.buses.at[bus1, "v_nom"]) if bus1 in n.buses.index else None
    return rows


# ── Transformer presets ────────────────────────────────────────────────────────
# Common voltage steps used across European/North-American transmission. Any
# entry can be selected from the GUI dropdown to pre-fill v_nom_0/v_nom_1 (the
# expected bus voltages) plus a typical s_nom and per-unit reactance. The
# GUI's "Custom" option bypasses this list entirely.
_TRANSFORMER_PRESETS = [
    {"label": "380/220 kV",  "v_nom_0": 380.0, "v_nom_1": 220.0,  "s_nom": 600.0, "x": 0.08},
    {"label": "380/110 kV",  "v_nom_0": 380.0, "v_nom_1": 110.0,  "s_nom": 600.0, "x": 0.10},
    {"label": "380/132 kV",  "v_nom_0": 380.0, "v_nom_1": 132.0,  "s_nom": 600.0, "x": 0.10},
    {"label": "220/110 kV",  "v_nom_0": 220.0, "v_nom_1": 110.0,  "s_nom": 300.0, "x": 0.10},
    {"label": "220/132 kV",  "v_nom_0": 220.0, "v_nom_1": 132.0,  "s_nom": 300.0, "x": 0.10},
    {"label": "132/33 kV",   "v_nom_0": 132.0, "v_nom_1": 33.0,   "s_nom": 100.0, "x": 0.12},
    {"label": "132/20 kV",   "v_nom_0": 132.0, "v_nom_1": 20.0,   "s_nom": 60.0,  "x": 0.12},
    {"label": "110/33 kV",   "v_nom_0": 110.0, "v_nom_1": 33.0,   "s_nom": 80.0,  "x": 0.12},
    {"label": "110/20 kV",   "v_nom_0": 110.0, "v_nom_1": 20.0,   "s_nom": 60.0,  "x": 0.12},
    {"label": "33/11 kV",    "v_nom_0": 33.0,  "v_nom_1": 11.0,   "s_nom": 25.0,  "x": 0.10},
    {"label": "20/0.4 kV",   "v_nom_0": 20.0,  "v_nom_1": 0.4,    "s_nom": 1.0,   "x": 0.06},
]


def _sanitise_transformer_type(n, payload: dict, stored=()) -> dict:
    """
    PyPSA treats `transformer.type` as a foreign key into `n.transformer_types` and crashes at solve time when it
    isn't registered. The GUI's forms send a preset's label there ("380/220 kV", "Custom") after filling in the
    explicit r/x/s_nom values: such a label is dropped. Any other unknown type is refused by name, as a line's is.
    The type in ``stored``, what this transformer holds before the edit (an imported file can hold any), is no change
    and passes as it is stored, also when only the blanks around it differ.
    """
    given = payload.get("type")
    if not given:
        return payload
    name = str(given).strip()
    if not name:
        return {**payload, "type": ""}
    if name in map(str, n.transformer_types.index):
        return {**payload, "type": name}
    if given in stored:
        return payload
    if name in stored:
        return {**payload, "type": name}
    if name == "Custom" or name in {p["label"] for p in _TRANSFORMER_PRESETS}:
        return {**payload, "type": ""}
    raise HTTPException(422, {
        "error_kind": "invalid_edit_value",
        "message": f"Transformer type must be empty or one of the standard transformer types; got “{name}”.",
    })
