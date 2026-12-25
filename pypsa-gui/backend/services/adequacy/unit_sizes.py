"""The units an asset is made of: one source for the plan, the reliability diagram, the adequacy simulation and its
outage table (E6-23, E4-56).

A generator of 36.67 MW may be one machine or four, and the difference decides how much can fail at once. The size of
one unit comes from the first of these that names it:

1. the solver settings (``firm_power_unit_mw``),
2. the asset's own build step (``p_nom_mod``),
3. the island settings (``unit_mw`` of a genset),
4. none: the asset counts as one unit, and ``assumed`` says so.

A size the app assumed (the island settings carry a ``source``) gives way to one that was entered. Two entered sizes
that differ are refused, naming both places. This module reads the network and the settings only, never a solve, so a
stored study can be read again."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import NamedTuple

#: A rest up to this share of a unit is the solver's rounding, not a unit of its own.
ROUNDING = 1e-3
#: More units than this from one asset is a mistyped size, not a plant.
MAX_UNITS = 1000

SETTINGS, BUILD_STEP, ISLAND = (
    "the Unit size field",
    "the asset's build step",
    "the island settings",
)
ONE_UNIT = "no unit size entered: counted as one unit"

_FRAMES = {"Generator": "generators", "Link": "links", "StorageUnit": "storage_units"}


class UnitSizeError(ValueError):
    """A unit size that cannot be used."""


class UnitSizeConflict(UnitSizeError):
    """Two places name different unit sizes for one asset."""


class UnitSplit(NamedTuple):
    """The MW of each unit, where the size comes from, and whether it is only assumed."""

    sizes_mw: tuple[float, ...]
    source: str
    assumed: bool


class UnitSources(NamedTuple):
    """Where the sizes come from besides the network: the solver settings, and the island settings as a dict."""

    cfg: object = None
    island: Mapping | None = None


def sources(cfg, project_dir=None) -> UnitSources:
    """The sources of a project: its solver settings and the island settings saved in ``project_dir``."""
    if project_dir is None:
        return UnitSources(cfg)
    from pathlib import Path

    from services.adequacy.island_config import (
        SIDECAR_NAME,
        ContractError,
        load_island_config,
    )

    try:
        return UnitSources(cfg, load_island_config(Path(project_dir) / SIDECAR_NAME))
    except (ContractError, OSError) as exc:
        raise UnitSizeError(
            f"The unit sizes are not known, because the island settings cannot be read: {exc}"
        ) from exc


def _entered(name: str, value) -> float:
    try:
        mw = float(value) if isinstance(value, (int, float)) else math.nan
    except OverflowError:  # a whole number too large for a float
        mw = math.inf
    if isinstance(value, bool) or not (math.isfinite(mw) and mw > 0):
        got = "a number that is too large" if mw == math.inf else value
        raise UnitSizeError(
            f"The unit size of “{name}” in {SETTINGS} must be a number of MW above 0, got {got}."
        )
    return mw


def _overrides(cfg) -> Mapping:
    """The sizes entered in the solver settings ``cfg``, by asset name."""
    sizes = getattr(cfg, "firm_power_unit_mw", None) or {}
    if not isinstance(sizes, Mapping):
        raise UnitSizeError(
            "The unit sizes in the project's settings cannot be read: enter them again."
        )
    return sizes


def _known(
    n, component: str, name: str, overrides: Mapping, island: Mapping | None
) -> list[tuple[str, float, bool]]:
    """``(place, MW, assumed)`` of every place that names a size, in the module's order."""
    out = []
    if name in overrides:
        out.append((SETTINGS, _entered(name, overrides[name]), False))
    frame = getattr(n, _FRAMES[component])
    step = float(frame.at[name, "p_nom_mod"]) if "p_nom_mod" in frame.columns else 0.0
    if math.isfinite(step) and step > 0:
        out.append((BUILD_STEP, step, False))
    if component != "StorageUnit":
        unit = ((island or {}).get("units") or {}).get(name) or {}
        if "values" in unit:  # as ``island_config`` reads them from the project
            value = unit["values"].get("unit_mw")
            source = (unit.get("sources") or {}).get("unit_mw")
        else:  # as they are written
            cell = unit.get("unit_mw")
            value, source = (
                (cell.get("value"), cell.get("source"))
                if isinstance(cell, Mapping)
                else (cell, None)
            )
        size = float(value or 0.0)
        if math.isfinite(size) and size > 0:
            out.append((ISLAND, size, source == "assumed"))
    return out


def known_sizes(
    n, component: str, name: str, cfg, island: Mapping | None
) -> list[float]:
    """The MW of every place that names a unit size for the asset; empty without one."""
    return [
        size for _place, size, _assumed in named_sizes(n, component, name, cfg, island)
    ]


def named_sizes(
    n, component: str, name: str, cfg, island: Mapping | None
) -> list[tuple[str, float, bool]]:
    """``(place, MW, assumed)`` of every place that names a unit size for the asset, the one that counts first."""
    return _known(n, component, name, _overrides(cfg), island)


#: In ``pin``: the diagram gives several units behind one shared path the MW of those that run (E6-23). A result from
#: before that took one unit's stop as the loss of all, so it has no such mark and reads as out of date.
SHARED_PATH_RULE = "shared path: the units that run"


def _may_share_a_path(n) -> bool:
    """Whether two generators may sit behind one step-up transformer, link or fuel path in the reliability diagram:
    on one bus, or on one kind of fuel. The diagram has the last word; without shared equipment this is once too often."""
    from services.adequacy.bop import fuel_kind
    from services.adequacy.slack import slack_generator_mask

    gens = n.generators[~slack_generator_mask(n.generators)]
    gens = gens[~gens.index.isin(n.generators_t.p_max_pu.columns)]
    fuel = gens["carrier"].map(fuel_kind).dropna()
    return bool(
        gens["bus"].duplicated().any()
        or fuel.duplicated().any()
        or _grid_link_may_bring_less(n)
    )


def _grid_link_may_bring_less(n) -> bool:
    """Whether a grid import link now counts otherwise than with its size, the same for every hour: it has a limit of
    its own in some hour, runs backwards or is out of service, or the bus it comes from has needs of its own."""
    from services.adequacy.rbd import _needed_at, _worst

    if "eh_role" not in n.links.columns:
        return False
    imports = n.links[n.links["eh_role"].astype(str).str.strip() == "grid_import"]
    return any(
        not row["active"]
        or _worst(n, link, "p_max_pu", min, 1.0) < 1.0
        or _worst(n, link, "p_min_pu", max, 0.0) < 0.0
        or link in n.links_t.efficiency.columns
        or sum(_needed_at(n, row["bus0"], [link])) > 0.0
        for link, row in imports.iterrows()
    )


def pin(n, of: UnitSources) -> str:
    """What a stored reliability result was counted with: the known unit sizes of the generators, and the rule for
    units behind one shared path where the site may have one; "" without either. A size that cannot be used has its
    own text, so the result reads as out of date and the next run says why."""
    try:
        sizes = {
            str(g): size[0][1]
            for g in n.generators.index
            if (size := named_sizes(n, "Generator", g, of.cfg, of.island))
        }
    except UnitSizeError as exc:
        return str(exc)
    said = [f"{g}={mw:g}" for g, mw in sorted(sizes.items())]
    return ";".join([*said, SHARED_PATH_RULE] if _may_share_a_path(n) else said)


def split(name: str, mw: float, unit: float) -> tuple[float, ...]:
    if mw <= ROUNDING * unit:
        return ()
    if mw / unit > MAX_UNITS + 1:  # before any count: a tiny size gives infinitely many
        raise _too_many(name, mw, unit)
    whole = max(1, math.floor(mw / unit + 1e-9))
    rest = mw - whole * unit
    count = whole + (rest > ROUNDING * unit)
    if count > MAX_UNITS:
        raise _too_many(name, mw, unit)
    if count == whole:
        return (unit,) * (whole - 1) + (mw - (whole - 1) * unit,)
    return (unit,) * whole + (rest,)


def _too_many(name: str, mw: float, unit: float) -> UnitSizeError:
    return UnitSizeError(
        f"“{name}”: {mw:g} MW in units of {unit:g} MW gives more than {MAX_UNITS} units. Check the unit size."
    )


def check_size(name: str, mw: float, unit: float, *, sized_by_solve: bool) -> None:
    """Refuse a size that cannot be one unit of ``mw`` MW: too many units, or none because it is far above the
    capacity. The solve can still make the second one larger, so ``sized_by_solve`` allows it."""
    if not _split(name, mw, unit) and mw > 0 and not sized_by_solve:
        raise UnitSizeError(
            f"“{name}” has {mw:g} MW, so one unit of it cannot have {unit:g} MW. Check the unit size."
        )


def unit_sizes(
    n,
    component: str,
    names: Iterable[str],
    capacity_mw: Mapping[str, float],
    cfg,
    island: Mapping | None = None,
) -> dict[str, UnitSplit]:
    """``{name: UnitSplit}``: ``capacity_mw`` of each asset, solved or planned, in units of its size.

    Whole units and the rest as the last one, so the sum is the capacity and no unit is larger than its size but for
    rounding. No capacity gives no unit; an unknown one (NaN) stays one unknown unit. ``cfg`` is the solver settings,
    ``island`` the island settings as a dict, or None."""
    overrides = _overrides(cfg)
    out = {}
    for name in names:
        mw = float(capacity_mw[name])
        known = _known(n, component, name, overrides, island)
        entered = [k for k in known if not k[2]]
        for place, size, _ in entered[1:]:
            if not math.isclose(size, entered[0][1], rel_tol=ROUNDING):
                raise UnitSizeConflict(
                    f"The unit size of “{name}” is {entered[0][1]:g} MW in {entered[0][0]} and "
                    f"{size:g} MW in {place}. Make them equal, or remove one."
                )
        if math.isnan(mw):
            out[name] = UnitSplit((mw,), "the capacity is not known", True)
        elif not known:
            out[name] = UnitSplit((mw,) if mw > 0 else (), ONE_UNIT, True)
        else:
            place, size, assumed = (entered or known)[0]
            source = f"{size:g} MW from {place}" + (", assumed" if assumed else "")
            if aside := [
                k
                for k in known
                if k[2] and entered and not math.isclose(k[1], size, rel_tol=ROUNDING)
            ]:
                source += (
                    f"; the {aside[0][1]:g} MW assumed in {aside[0][0]} are not used"
                )
            out[name] = UnitSplit(split(name, mw, size), source, assumed)
    return out
