"""
Energy Hub custom network columns (P14): coercion, typed creation and dtype
normalisation for the ``eh_*`` tags in ``models.energy_hub.EH_CUSTOM_COLUMNS``.

They are NOT PyPSA attributes, so three boundaries need help:

* the D21 CRUD whitelist would drop a first write (column not yet present);
* ``/_bulk`` refuses columns the frame lacks;
* a bool column that picked up ``None``/``NaN`` becomes ``object``, the one
  shape netCDF refuses — so every network-replacing path normalises.
"""
from __future__ import annotations

import math
from decimal import Decimal

import numpy as np
import pandas as pd

from models.energy_hub import EH_BESS_ROLES, EH_CUSTOM_COLUMNS, EH_INTERNAL_ROLES, EH_LINK_ROLES
from models.process_unit import (CRITICALITY_TIERS, DC_AC_RATIO_MAX, HARMONIC_SOURCES, PROCESS_CUSTOM_COLUMNS,
                                 PROCESS_GENERATOR_ROLES, RELIEF_CONTROLS, RELIEF_RESPONSE_MAX_S, RELIEF_SOURCE_MAX_CHARS, START_METHODS)

_ATTR_OF = {"Bus": "buses", "Link": "links", "Generator": "generators", "Store": "stores", "Load": "loads",
           "StorageUnit": "storage_units"}
_TRUE = ("true", "1", "yes", "y", "t")
_FALSE = ("false", "0", "no", "n", "f", "")


def _all_columns() -> dict[str, dict[str, str]]:
    """The Energy Hub tags and the grid-to-process columns, per class."""
    return {c: {**EH_CUSTOM_COLUMNS.get(c, {}), **PROCESS_CUSTOM_COLUMNS.get(c, {})}
            for c in {*EH_CUSTOM_COLUMNS, *PROCESS_CUSTOM_COLUMNS}}


def eh_columns_for(component_class: str) -> dict[str, str]:
    return _all_columns().get(component_class, {})


def _as_bool(value) -> bool:
    if value is None or (isinstance(value, (float, np.floating))
                         and math.isnan(value)):
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.strip().lower() in _TRUE + _FALSE:
        return value.strip().lower() in _TRUE
    raise ValueError(f"expected true/false, got {value!r}")


#: The largest rated apparent power that is stored (``gridspine.static.harmonics.RATED_MVA_MAX``).
RATED_MVA_MAX = 1e6


def coerce_eh_value(component_class: str, col: str, value):
    """The stored value for one API-written cell; ValueError names the rule.

    Study-internal roles (``EH_INTERNAL_ROLES``) are refused here: a user
    tag of ``eh_n1_conversion`` would silently change what a redundancy
    scenario counts. The normaliser still keeps them on load.
    """
    kind = eh_columns_for(component_class)[col]
    if kind == "bool":
        try:
            return _as_bool(value)
        except ValueError as exc:
            raise ValueError(f"{col}: {exc}") from exc
    if kind == "float_nonneg":
        if value is None or value == "":
            return float("nan")
        if isinstance(value, bool):  # float(True) is 1.0: a tick is never a size (GK B X2)
            raise ValueError(f"{col}: expected a number, got {value}")
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{col}: expected a number, got {value!r}") from None
        if not math.isfinite(v) or v < 0:
            raise ValueError(f"{col}: must be a finite number >= 0, got {v!r}")
        if col == "rated_mva" and v > RATED_MVA_MAX:
            raise ValueError(f"Rated apparent power: it is above {RATED_MVA_MAX:,.0f} MVA; check the unit.")
        return v
    if kind == "float_signed":
        if value is None or value == "":
            return float("nan")
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{col}: expected a number, got {value}") from None
        if not math.isfinite(v):
            raise ValueError(f"{col}: must be a finite number, got {v}") from None
        return v
    if kind == "dc_ac_ratio":
        return dc_ac_ratio(value)
    if kind == "power_factor":
        if value is None or value == "":
            return float("nan")
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = float("nan")
        if isinstance(value, bool) or not 0 < v <= 1:
            raise ValueError(f"{col}: enter a number above 0 and up to 1, got {value}")
        return v
    if kind == "fraction":
        if value is None or value == "":
            return float("nan")
        try:
            v = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{col}: expected a number, got {value!r}") from None
        if not math.isfinite(v) or not 0 <= v <= 1:
            raise ValueError(f"{col}: must be within 0..1, got {v!r}")
        return v
    if kind == "role":
        v = "" if value is None else str(value).strip()
        if v in EH_INTERNAL_ROLES:
            raise ValueError(
                f"{col}: {v!r} is set by the redundancy study, not by hand")
        if v not in EH_LINK_ROLES:
            raise ValueError(
                f"{col}: {v!r} is not an Energy Hub role; expected one of "
                f"{[r for r in EH_LINK_ROLES if r and r not in EH_INTERNAL_ROLES]}"
                " (or empty)")
        return v
    if kind == "bess_role":
        v = "" if value is None else str(value).strip()
        if v not in EH_BESS_ROLES:
            raise ValueError(
                f"{col}: '{v}' is not a battery role; expected one of {', '.join(r for r in EH_BESS_ROLES if r)} (or empty)")
        return v
    if kind == "tier":
        v = "" if value is None else str(value).strip()
        if v and v not in CRITICALITY_TIERS:
            raise ValueError(
                f"{col}: {v!r} is not a criticality tier; expected one of {list(CRITICALITY_TIERS)} (or empty)")
        return v
    if kind == "process_role":
        v = "" if value is None else str(value).strip()
        if v and v not in PROCESS_GENERATOR_ROLES:
            raise ValueError(
                f"{col}: {v!r} is not a process role; expected one of {list(PROCESS_GENERATOR_ROLES)} (or empty)")
        return v
    if kind == "harmonic_source":
        v = "" if value is None else str(value).strip()
        if v and v not in HARMONIC_SOURCES:
            raise ValueError(f"Harmonic source: {v!r} is not one of {', '.join(HARMONIC_SOURCES)}.")
        return v
    if kind == "start_method":
        v = "" if value is None else str(value).strip()
        if v and v not in START_METHODS:
            raise ValueError(f"Start method: {v!r} is not one of {', '.join(START_METHODS)}.")
        return v
    if kind in ("harmonic_spectrum", "ride_through_curve"):
        return _checked_text(kind, value)
    if kind == "relief_control":
        v = "" if value is None else str(value).strip()
        if v and v not in RELIEF_CONTROLS:
            raise ValueError(f"Automatic overload control: “{v}” is not one of {', '.join(RELIEF_CONTROLS)}.")
        return v
    if kind == "relief_protects":
        from services.adequacy.grid_connection import protected_names, protected_text
        if value is not None and value != "" and value != [] and not protected_names(value):
            raise ValueError("Connections it watches: give a list of names.")
        return protected_text(protected_names(value))
    if kind == "relief_source":
        v = "" if value is None else str(value).strip()
        if len(v) > RELIEF_SOURCE_MAX_CHARS:
            raise ValueError(f"Source: it is {len(v)} characters long; the most is {RELIEF_SOURCE_MAX_CHARS}.")
        return v
    if kind in ("relief_response", "relief_failure"):
        return _relief_number(kind, value)
    if kind == "text":
        return "" if value is None else str(value).strip()
    raise ValueError(f"{col}: unknown kind {kind!r}")  # pragma: no cover


def _relief_number(kind: str, value) -> float:
    """A battery control's start time (s) or its chance to fail (share of its starts); NaN when empty."""
    if value is None or value == "":
        return float("nan")
    try:
        v = float("nan") if isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        v = float("nan")
    if kind == "relief_response" and not 0 < v <= RELIEF_RESPONSE_MAX_S:
        raise ValueError(f"Starts within: enter more than 0 and at most {RELIEF_RESPONSE_MAX_S:g} s.")
    if kind == "relief_failure" and not 0 <= v <= 1:
        raise ValueError("Fails to start: enter 0 to 100 % of its starts.")
    return v


def sk_number(value) -> float | None:
    """The number in a short-circuit cell, or None when blank, NaN or not a number. An infinity is kept:
    the write paths refuse it, but an import can store it, and an infinite minimum is above any finite maximum."""
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return None if math.isnan(v) else v


def sk_shown(value: float) -> str:
    """A short-circuit power at full precision, so two nearby values never read the same (1234567.89, not 1.23457e+06)."""
    return format(Decimal(repr(float(value))).normalize(), "f")


def check_grid_strength_pair(component_class: str, row, submitted=None) -> None:
    """A slack Generator's minimum short-circuit power never exceeds its maximum (catalogue 06, GK B X8).

    `row` is the whole row after the edit (a one-sided edit is checked against the stored other value).
    With `submitted`, the check runs only when that edit names `sk_min_mva` or `sk_max_mva`, so an
    unrelated edit of an imported, reversed pair still goes through. A blank (NaN) on either side skips it.
    Raises ValueError with the user-facing rule; the write path makes it a 422.
    """
    if component_class != "Generator":
        return
    if submitted is not None and not ({"sk_min_mva", "sk_max_mva"} & set(submitted)):
        return
    lo, hi = sk_number(row.get("sk_min_mva")), sk_number(row.get("sk_max_mva"))
    if lo is not None and hi is not None and lo > hi:
        # The stated limit is the stored maximum at full precision, so entering it as the minimum passes.
        raise ValueError(f"Minimum short-circuit power: it is above the maximum short-circuit power ({sk_shown(hi)} MVA).")


def check_reactive_pair(component_class: str, row, submitted=None) -> None:
    """A Generator's minimum reactive power never exceeds its maximum: `check_grid_strength_pair`'s rule for signed
    values. A blank on either side skips it."""
    if component_class != "Generator":
        return
    if submitted is not None and not ({"q_min_mvar", "q_max_mvar"} & set(submitted)):
        return
    lo, hi = (pd.to_numeric(row.get(c), errors="coerce") for c in ("q_min_mvar", "q_max_mvar"))
    if lo is not None and hi is not None and lo > hi:
        raise ValueError(f"Minimum reactive power: it is above the maximum reactive power ({sk_shown(hi)} Mvar).")


def dc_ac_ratio(value, label: str | None = "DC/AC ratio") -> float:
    """A Generator's DC/AC ratio: blank is NaN (not declared, never 1); else finite within (0, DC_AC_RATIO_MAX].
    One check for every write path and for pricing, which re-checks a stored value an import may have
    brought in unchecked. The message opens with the field's label, as the harmonic source's does; None
    leaves the bare reason, for a caller that names the field itself."""
    pre = f"{label}: " if label else ""
    if value is None or (isinstance(value, str) and not value.strip()):
        return float("nan")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{pre}expected a number such as 1.25, got “{value}”") from None
    if math.isnan(v):
        return v
    if not math.isfinite(v) or v <= 0:
        raise ValueError(f"{pre}must be a finite number above 0, got {v:g}")
    if v > DC_AC_RATIO_MAX:
        raise ValueError(f"{pre}must be at most {DC_AC_RATIO_MAX:g}, got {v:g}; "
                         f"a percentage is entered as a ratio ({v:g} % is {v / 100:g})")
    return v


def declared_dc_ac_ratio(frame, name: str) -> float:
    """The DC/AC ratio `frame` (a Generator frame) declares for `name`. ValueError names why there
    is none to price with: not declared (no column, or blank), or invalid as stored."""
    raw = frame.at[name, "dc_ac_ratio"] if "dc_ac_ratio" in frame.columns else None
    ratio = dc_ac_ratio(raw, None)
    if math.isnan(ratio):
        raise ValueError("not declared")
    return ratio


#: Orders 2–50 once each at "50:100.25, " fit well inside this; a longer value is a paste slip (GK B X6).
SPECTRUM_MAX_CHARS = 600


def _checked_text(kind: str, value) -> str:
    """A text column gridspine parses (a harmonic spectrum, a ride-through curve), refused when malformed."""
    v = "" if value is None else str(value).strip()
    if kind == "harmonic_spectrum" and len(v) > SPECTRUM_MAX_CHARS:
        raise ValueError(f"Harmonic spectrum: it is {len(v)} characters long; the most is {SPECTRUM_MAX_CHARS}.")
    try:
        from gridspine.schema.contracts import ContractError
        if kind == "harmonic_spectrum":
            from gridspine.static.harmonics import parse_spectrum as parse
        else:
            from gridspine.static.ride_through import parse_curve as parse
    except ImportError:  # pragma: no cover - build-shape branch
        # Stored unchecked; the screens read a malformed value as unknown on its unit.
        return v
    try:
        parse(v)
    except ContractError as exc:  # already names the field by its label
        raise ValueError(str(exc)) from None
    return v


def _default(kind: str):
    return {"bool": False, "float_nonneg": float("nan"), "dc_ac_ratio": float("nan"), "float_signed": float("nan"), "fraction": float("nan"), "power_factor": float("nan"), "role": "", "bess_role": "", "tier": "",
            "process_role": "", "text": "", "harmonic_source": "", "harmonic_spectrum": "",
            "start_method": "", "ride_through_curve": "", "relief_control": "", "relief_protects": "", "relief_source": "",
            "relief_response": float("nan"), "relief_failure": float("nan")}[kind]


def ensure_eh_column(n, component_class: str, col: str) -> None:
    """Create a whitelisted column with its typed default if absent."""
    attr = _ATTR_OF.get(component_class)
    df = getattr(n, attr, None) if attr else None
    if df is None or col in df.columns:
        return
    kind = eh_columns_for(component_class)[col]
    df[col] = pd.Series(_default(kind), index=df.index,
                        dtype=bool if kind == "bool" else
                        float if isinstance(_default(kind), float) else object)


def normalise_eh_columns(n) -> None:
    """Typed dtypes for every PRESENT whitelisted column (never creates one).

    Idempotent; unparseable cells fall back to the column default rather than
    raising — a save must not fail on a stale value.
    """
    for component_class, cols in _all_columns().items():
        df = getattr(n, _ATTR_OF[component_class], None)
        if df is None:
            continue
        for col, kind in cols.items():
            if col not in df.columns:
                continue
            try:
                if kind == "bool":
                    def _b(v):
                        try:
                            return _as_bool(v)
                        except ValueError:
                            return False
                    df[col] = df[col].map(_b).astype(bool)
                elif kind == "dc_ac_ratio":
                    # An import is not refused for it, but an invalid ratio is cleared (not
                    # declared), so pricing refuses rather than reading 4 or "abc" (TC-02).
                    def _r(v):
                        try:
                            return dc_ac_ratio(v)
                        except ValueError:
                            return float("nan")
                    df[col] = df[col].map(_r).astype(float)
                elif isinstance(_default(kind), float):
                    df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
                else:
                    df[col] = df[col].map(
                        lambda v: "" if v is None or (isinstance(v, float)
                                                      and math.isnan(v))
                        else str(v)).astype(object)
            except Exception:                                 # noqa: BLE001
                pass
