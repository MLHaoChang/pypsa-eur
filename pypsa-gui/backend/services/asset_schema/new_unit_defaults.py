"""What a new unit gets when nothing is entered: the one place that holds it.

The engine (PyPSA) has a default for every column. This file holds every value the app writes for a new unit that is
NOT the engine's, by the way the unit is added. The request schema (`models/schemas.py`), the creation form, the
quick add on a bus and the connect dialogs of the map and the diagram read from here (the last three through
`GET /api/network/new_unit_defaults`) and hold no starting value of their own; `tests/test_new_unit_defaults.py`
fails on a second copy there. Not yet here: what the form snaps in when a type is chosen (`DEPENDENT_DEFAULTS` in
`CreationForm.tsx`: a heat pump's efficiency by type, a transformer's voltage-step presets). A file's empty cells
and the templates do not read it (`.scratch/defaults-disagree/list.md`).

Three tables, each `{column: value}` in the stored unit:

- `CLASS`: the default of the class, whatever the way. The schema's defaults, so the assistant, the quick add and
  every request that leaves the column out get it.
- `FORM`: the starting values of one palette item of the creation form (`CreationForm.tsx`, `FIELD_MAP`), where
  they are not the class's. Keys the form computes a column from (`r_per_km`) are held under the form's own key.
- `WAYS`: the fallback of another way of adding, where it is not the class's.

A column with more than one value over these tables is a disagreement: `disagreements()` lists them and the test
pins the list with its values, so none can appear or move unseen. A text the form or a dialog chooses (a palette
item's carrier, a transformer's type) is not held here.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

#: Engine attribute of each class the app adds units of.
CLASS_ATTR = {
    "Bus": "buses",
    "Line": "lines",
    "Link": "links",
    "Generator": "generators",
    "StorageUnit": "storage_units",
    "Store": "stores",
    "Load": "loads",
    "Transformer": "transformers",
}


@dataclass(frozen=True)
class FromLibrary:
    """A default that is not a number of this file: read from the library's latest defaults pack when asked for, so
    a changed library value is the new default with no edit here. `one_way` takes the root of a round-trip row."""

    key: str
    one_way: bool = False


#: A new battery (owner decision LIBRARY-BATTERY-3): 4 h, which is what the library's price is for, and the library's
#: efficiency. The row is the pack's `battery.round_trip_efficiency`: AC side to AC side through the inverter, there
#: and back, once. A StorageUnit here is the whole battery with its inverter, so nothing is counted twice; the round
#: trip is split evenly over charging and discharging, as the study packs do.
_BATTERY_EFFICIENCY = FromLibrary("battery.round_trip_efficiency", one_way=True)
BATTERY: dict[str, Any] = {
    "max_hours": 4.0,
    "efficiency_store": _BATTERY_EFFICIENCY,
    "efficiency_dispatch": _BATTERY_EFFICIENCY,
}

CLASS: dict[str, dict[str, Any]] = {
    "Bus": {"unit": "MW"},
    "Line": {"length": 1.0, "x": 0.01, "carrier": "AC"},
    "StorageUnit": {
        # A storage unit that is not a battery (pumped hydro, hydrogen, compressed air): `BATTERY` is not for it.
        "max_hours": 6.0,
        "efficiency_store": 0.9,
        "efficiency_dispatch": 0.9,
        "cyclic_state_of_charge": True,
        "state_of_charge_initial": 0.5,
    },
    "Transformer": {"x": 0.1},
}

#: Palette item of the creation form -> its class (`paletteData.ts`, `PALETTE_COMPONENT_TYPE`; the test compares).
FORM_CLASS = {
    "bus": "Bus",
    "line": "Line",
    "transformer": "Transformer",
    "thermal": "Generator",
    "renewable": "Generator",
    "battery": "StorageUnit",
    "psh": "StorageUnit",
    "hydrogen": "StorageUnit",
    "caes": "StorageUnit",
    "flywheel": "StorageUnit",
    "electrolyzer": "Link",
    "fuel_cell": "Link",
    "process_unit": "Link",
    "power_to_heat": "Link",
    "chp": "Link",
    "thermal_storage": "Store",
    "load_elec": "Load",
    "load_h2": "Load",
    "load_heat": "Load",
}

_FORM_STORAGE_EFFICIENCY = {"efficiency_store": 0.95, "efficiency_dispatch": 0.95}

FORM: dict[str, dict[str, Any]] = {
    "transformer": {"s_nom": 100.0},
    # r, x and b are entered per km and multiplied by the length on submit.
    "line": {"length": 10.0, "r_per_km": 0.03, "x_per_km": 0.3, "s_nom": 100.0},
    "electrolyzer": {"p_nom": 100.0, "efficiency": 0.70},
    "process_unit": {
        "p_nom": 100.0,
        "product_per_t": 1.0,
        "el_kwh_per_t": 1000.0,
        "committable": True,
        "p_min_pu": 0.4,
        "min_up_time": 24,
        "min_down_time": 8,
    },
    "fuel_cell": {"p_nom": 50.0, "efficiency": 0.55},
    # The battery item has no row: it gets `BATTERY` (see `payload`). The other storage types keep their own.
    "psh": {**_FORM_STORAGE_EFFICIENCY},
    "hydrogen": {"max_hours": 24.0, **_FORM_STORAGE_EFFICIENCY},
    "caes": {"max_hours": 12.0, **_FORM_STORAGE_EFFICIENCY},
    "flywheel": {"max_hours": 0.25, **_FORM_STORAGE_EFFICIENCY},
    "power_to_heat": {"p_nom": 50.0, "efficiency": 3.5},
    "chp": {"p_nom": 100.0, "efficiency": 0.4, "efficiency2": 0.4},
    "thermal_storage": {"e_nom": 100.0, "e_cyclic": True},
}

#: Way of adding -> class -> the value it falls back to when the input is left empty.
WAYS: dict[str, dict[str, dict[str, Any]]] = {
    # The "+" on a bus (`PropertiesPanel.tsx`, `QuickAddForm`).
    "quick_add": {"Line": {"s_nom": 100.0, "r": 0.01, "x": 0.1}},
    # Drawing a connection on the map (`MapConnectDialog.tsx`) or the diagram (`TopologyCanvas.tsx`,
    # `NewConnectionDialog`). The tap ratio is the engine's; it is here because the dialog shows it.
    "connect": {
        "Line": {"s_nom": 100.0, "x": 0.1},
        "Transformer": {"s_nom": 100.0, "tap_ratio": 1.0},
    },
}

#: The form's key for a column it does not send as it is.
_FORM_KEY_COLUMN = {"r_per_km": "r", "x_per_km": "x", "b_per_km": "b"}


@lru_cache(maxsize=1)
def engine_defaults() -> dict[tuple[str, str], Any]:
    """The engine's default per (class, column), NaN left as it is."""
    import pypsa

    n = pypsa.Network()
    # A Link's second output exists as a column only once a network has one; its default is the first's.
    out: dict[tuple[str, str], Any] = {("Link", "efficiency2"): 1.0}
    for cls, attr in CLASS_ATTR.items():
        for col, v in getattr(n.components, attr).defaults["default"].items():
            out[(cls, str(col))] = v.item() if hasattr(v, "item") else v
    return out


@lru_cache(maxsize=4)
def _library_value(version: str, key: str) -> float:
    from services.library.defaults_pack.loader import load_defaults_pack

    return float(load_defaults_pack(version).value(key).value)


def from_library(ref: FromLibrary) -> float:
    """The library's value for `ref` now: the latest vendored defaults pack, read once per version."""
    from services.library.defaults_pack.loader import available_versions

    value = _library_value(available_versions()[-1], ref.key)
    return math.sqrt(value) if ref.one_way else value


def _resolved(
    row: dict[str, Any], library: Callable[[FromLibrary], float]
) -> dict[str, Any]:
    return {k: library(v) if isinstance(v, FromLibrary) else v for k, v in row.items()}


def library_source(ref: FromLibrary) -> str:
    """Where a value read by `from_library` comes from, for the unit's stamp: the pack, its version and the row."""
    from services.library.defaults_pack.loader import available_versions

    return f"defaults pack {available_versions()[-1]}, {ref.key}"


def electric_carriers() -> list[str]:
    from services.library.defaults_pack.pricing import ELECTRIC_CARRIERS

    return sorted(ELECTRIC_CARRIERS)


def is_battery(carrier: Any) -> bool:
    """Whether a new StorageUnit with this carrier is a battery: by the app's rule for cells that wear (a battery by
    its carrier's name, or no carrier at all), or named after its bus's electricity carrier, as the quick add does."""
    from services.solver.bess_roles import cells_wear

    return (
        cells_wear("StorageUnit", carrier)
        or str(carrier).strip() in electric_carriers()
    )


def battery_defaults(
    library: Callable[[FromLibrary], float] = from_library,
) -> dict[str, Any]:
    return _resolved(BATTERY, library)


def storage_unit_defaults(carrier: Any) -> dict[str, Any]:
    """What a new StorageUnit with this carrier gets for the columns `BATTERY` holds: the battery's, else the class's."""
    return (
        battery_defaults()
        if is_battery(carrier)
        else {k: class_default("StorageUnit", k) for k in BATTERY}
    )


def library_stamps(carrier: Any, values: dict[str, Any]) -> dict[str, str]:
    """`{column: source}` for the columns of a new StorageUnit whose value is the library's now."""
    if not is_battery(carrier):
        return {}
    now = battery_defaults()
    return {
        col: library_source(ref)
        for col, ref in BATTERY.items()
        if isinstance(ref, FromLibrary)
        and col in values
        and same(values[col], now[col])
    }


def class_default(cls: str, column: str) -> Any:
    """The value a new unit of `cls` gets for `column` when the request leaves it out. KeyError when this file holds
    none: the engine's default applies and the caller must not invent one."""
    v = CLASS[cls][column]
    return from_library(v) if isinstance(v, FromLibrary) else v


def class_defaults(
    cls: str, library: Callable[[FromLibrary], float] = from_library
) -> dict[str, Any]:
    return _resolved(CLASS.get(cls, {}), library)


def same(a: Any, b: Any) -> bool:
    """Equal as a stored value: a tick equals 1 or 0, and 0.03 × 10 equals 0.3."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=0.0)
    return a == b


def _line_columns(values: dict[str, Any]) -> dict[str, Any]:
    """The form's line values as the columns it writes: per km times the length."""
    out = {k: v for k, v in values.items() if k not in _FORM_KEY_COLUMN}
    length = float(values.get("length", 0.0))
    for key, col in _FORM_KEY_COLUMN.items():
        if key in values:
            out[col] = float(values[key]) * length
    return out


def written(way: str, cls: str) -> dict[str, Any]:
    """Every value this file makes `way` write for a new unit of `cls`: the class's, then the way's own on top.
    `way` is "schema" (the assistant, a bare request), a `WAYS` key, or "form:<palette item>"."""
    out = class_defaults(cls)
    if way.startswith("form:"):
        item = way.split(":", 1)[1]
        if FORM_CLASS[item] != cls:
            raise KeyError(f"{item} is not a {cls}")
        values = _form_row(item, from_library)
        out.update(_line_columns(values) if item == "line" else values)
    elif way != "schema":
        out.update(WAYS[way].get(cls, {}))
    return out


def _form_row(item: str, library: Callable[[FromLibrary], float]) -> dict[str, Any]:
    """A palette item's own starting values; the battery's are `BATTERY`."""
    return battery_defaults(library) if item == "battery" else dict(FORM.get(item, {}))


def ways_of(cls: str) -> list[str]:
    return [
        "schema",
        *(w for w in WAYS if cls in WAYS[w]),
        *(f"form:{i}" for i, c in FORM_CLASS.items() if c == cls),
    ]


def disagreements() -> dict[tuple[str, str], dict[str, Any]]:
    """`{(class, column): {way: value}}` for every column that two ways of adding fill differently. A way that
    holds no value of its own for the column writes the class's, or else the engine's."""
    eng = engine_defaults()
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for cls in CLASS_ATTR:
        by_way = {w: written(w, cls) for w in ways_of(cls)}
        for col in sorted({c for vals in by_way.values() for c in vals}):
            if (cls, col) not in eng:
                continue  # a form-only input (tonnes per tonne), not a column
            row = {w: vals.get(col, eng[(cls, col)]) for w, vals in by_way.items()}
            first = next(iter(row.values()))
            if any(not same(v, first) for v in row.values()):
                out[(cls, col)] = row
    return out


def payloads(
    library: Callable[[FromLibrary], float] = from_library,
) -> dict[str, dict[str, Any]]:
    """The body of `GET /api/network/new_unit_defaults`: `payload` of every class. `library` stands in for the
    library read where a copy must not hold a library value (the frontend's test fixture)."""
    return {cls: payload(cls, library) for cls in CLASS_ATTR}


def payload(
    cls: str, library: Callable[[FromLibrary], float] = from_library
) -> dict[str, Any]:
    """What the form, the quick add and the connect dialogs start a new unit of the class from. `form` and `ways`
    hold only what differs from `defaults`."""
    return {
        "defaults": class_defaults(cls, library),
        "form": {
            item: _form_row(item, library) for item, c in FORM_CLASS.items() if c == cls
        },
        "ways": {
            way: dict(by_cls[cls]) for way, by_cls in WAYS.items() if cls in by_cls
        },
        # What the backend writes in place of `defaults` when the new unit is a battery (`is_battery`), and the
        # carriers a view can tell that by without the rule: the quick add shows these as its hint only then.
        **(
            {
                "battery": {
                    "carriers": electric_carriers(),
                    "values": battery_defaults(library),
                }
            }
            if cls == "StorageUnit"
            else {}
        ),
    }
