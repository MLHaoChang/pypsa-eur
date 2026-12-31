"""
The island sidecar ``island_config.json`` (plan 2026-10-07 campus island, I1).

It holds, per PyPSA component, the converter control mode and the unit
dynamics an island study needs (droop, inertia, governor, UPS behaviour,
critical loads), plus the study requirements (ride-through, scenarios,
frequency limits).

**The schema is gridspine's** (``gridspine/schema/island.py``). gridspine's
campus draft and its island producers read the same file, and pypsa-gui
imports gridspine, never the reverse, so this module only loads the file and
hands it to gridspine's validator. It defines no model of its own.

**The import is guarded**, as in ``services/gridspine_service.py``: a build
without gridspine (``test_packaging_requirements.OPTIONAL_AT_RUNTIME``) then
says what is missing instead of failing three frames down.
"""
from __future__ import annotations

import json
import pathlib

try:
    from gridspine.schema.contracts import ContractError
    from gridspine.schema.island import (
        CONTROLS,
        CONVERTER_KINDS,
        GFM_CONTROLS,
        ISLAND_HOURLY_CSV,
        ISLAND_RESERVE_JSON,
        ISLAND_UNIT_HOURLY_COLUMNS,
        ISLAND_UNIT_HOURLY_CSV,
        PRESETS,
        SERVICES,
        has_grid_former,
        offered_services,
        preset_applies,
        preset_block,
        select_preset,
        validate_island_config,
        validate_island_hourly,
        validate_island_unit_hourly,
    )
    # The parameters each converter control mode needs, as validate_unit_island
    # reads them: the schema's own objects, re-exported so the Controls block
    # (GET /island) cannot drift from the validator (GK B3 K7, K14).
    from gridspine.schema.island import _CONTROL_FIELDS as CONTROL_FIELDS
    from gridspine.schema.island import _CONVERTER_OPTIONAL as CONVERTER_OPTIONAL
    from gridspine.schema.island import _PF_CHOICE as PF_CHOICE

    GRIDSPINE_AVAILABLE = True
    GRIDSPINE_IMPORT_ERROR = None
except ImportError as exc:                      # pragma: no cover - build-shape branch
    GRIDSPINE_AVAILABLE = False
    GRIDSPINE_IMPORT_ERROR = str(exc)

    class ContractError(ValueError):
        """Stand-in so callers' ``except ContractError`` still works."""

    validate_island_config = None
    GFM_CONTROLS = frozenset()
    # The control presets (ticket 04): none without gridspine.
    PRESETS, SERVICES = {}, ()
    CONTROLS, CONVERTER_KINDS, CONTROL_FIELDS, CONVERTER_OPTIONAL, PF_CHOICE = (), (), {}, (), ()

    def _needs_gridspine(*args, **kwargs):
        raise ContractError(f"the control presets need the grid study engine ({GRIDSPINE_IMPORT_ERROR})")

    has_grid_former = offered_services = preset_applies = preset_block = select_preset = _needs_gridspine
    # The I3a hourly tables (plan I3a): without gridspine there are none to write.
    ISLAND_UNIT_HOURLY_CSV = "island_unit_hourly.csv"
    ISLAND_HOURLY_CSV = "island_hourly.csv"
    ISLAND_RESERVE_JSON = "island_reserve.json"
    ISLAND_UNIT_HOURLY_COLUMNS = ()

    def validate_island_unit_hourly(df):
        raise ContractError(f"the island tables need the grid study engine ({GRIDSPINE_IMPORT_ERROR})")

    validate_island_hourly = validate_island_unit_hourly

SIDECAR_NAME = "island_config.json"

#: The typed warning ``island_warnings`` raises when the effective config has
#: nothing to form the island's voltage (no GFM bess, no genset).
NO_GRID_FORMER = "preset_leaves_no_grid_former"
#: ... and per unit the project preset would set but that keeps its own block
#: (``"preset": null``: opted out, or FFR left it out for want of a rating).
PRESET_NOT_APPLIED = "preset_not_applied_to_unit"


def validate(raw: dict) -> dict:
    """The sidecar's content, validated by gridspine."""
    if not GRIDSPINE_AVAILABLE:
        raise ContractError(
            f"the island data needs the grid study engine, which this build does not carry ({GRIDSPINE_IMPORT_ERROR})")
    return validate_island_config(raw)


def load_island_config(path: str | pathlib.Path) -> dict | None:
    """The validated sidecar at ``path``, or None when the project has none.
    A file that is not JSON, or not a valid island config, is a
    ``ContractError`` naming the problem."""
    path = pathlib.Path(path)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise ContractError(f"{path.name} is not valid JSON: {exc}") from exc
    except (ValueError, RecursionError) as exc:      # other bytes than text, too many digits, nested too deep
        raise ContractError(f"{path.name} cannot be read ({type(exc).__name__})") from exc
    return validate(raw)


def project_island(project_dir) -> dict | None:
    """The island settings of the project in ``project_dir``; None without a folder or a sidecar. Whatever keeps
    them from being read is a ``ContractError``."""
    if not project_dir:
        return None
    try:
        return load_island_config(pathlib.Path(project_dir) / SIDECAR_NAME)
    except ContractError:
        raise
    except Exception as exc:  # noqa: BLE001  no text, no permission, nested too deep, ...: the readers handle one kind
        raise ContractError(f"{SIDECAR_NAME} cannot be read ({type(exc).__name__})") from exc


def island_warnings(cfg: dict) -> list[dict]:
    """Typed warnings ``{code, message}`` on a validated sidecar: today, an
    island with no grid former (a bess on a GFM control, or a genset), which
    a project preset such as ``grid_following`` can leave."""
    out = []
    preset = cfg.get("preset")
    if preset:
        for name, u in cfg["units"].items():
            if "preset" not in u and preset_applies(preset, u["kind"]):
                out.append({"code": PRESET_NOT_APPLIED,
                            "message": f"{name} keeps its own block (preset null), not the project's {preset}; "
                                       + ("an FFR preset needs the unit's rating, which an extendable unit "
                                          "has only after sizing" if preset == "fast_frequency_response"
                                          else "it was opted out")})
    if not has_grid_former(cfg):
        why = f" under preset {preset!r}" if preset else ""
        out.append({"code": NO_GRID_FORMER,
                    "message": f"no unit forms the island's voltage{why}: no bess on a grid-forming control and "
                               "no genset, so the island cannot hold itself up"})
    return out
