"""Profile families: who may write which target (time-series generators, ticket 01).

A family is a kind of generated series (renewable capacity factors, loads,
availability bounds, other model series). It owns two rules the apply path
enforces for it:

  * ``targets``: the ``(component_type, attribute)`` pairs it may write. Apply
    refuses anything else, so a hand-made or old meta cannot bypass the rule
    (gatekeeper review 2026-10-20);
  * ``guard``: an optional check on the target component itself, e.g. the
    renewable wind/solar carrier rule.

A family other than renewable may also bring its own ``generate``, which
`engine.generate_profile(family=...)` dispatches to.

The bounds of each target live with the target (`apply.TARGETS`), not here: a
p_min_pu is clipped to [0, 1] whoever writes it.

A meta without ``family`` is renewable: every artifact and pending job made
before families existed is a wind/solar capacity factor.

"Generate defaults for all" (`defaults.py`, the Time Series review list and
the assistant's preview/apply_default_series) asks every family that sets
``defaults``. To add a family's rows — the renewable plugin (RP-04/RP-09)
is the next — register (or re-register) the family with::

    def _renewable_defaults(ctx, replace_generated: bool) -> list[dict]:
        # One row per component: {"family", "component_type", "attribute",
        # "component"} plus either {"skipped": "why"} or {"plan": {"kind",
        # "reason", ...}}. Mark nothing measured for replacement; skip a
        # generated series unless replace_generated.
        ...

    register_family(Family("renewable", ..., defaults=_renewable_defaults))

and add its generator to `defaults._GENERATORS` ((ctx, row, peak_sized) ->
(frame, meta, stats)). A family with rows but no generator shows them as
skipped, never through another family's generator. The rows then appear in the same list, under the same Apply-all and
the same single undo step.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

DEFAULT_FAMILY = "renewable"

Target = tuple[str, str]
_Guard = Callable[[Any, str, str, Mapping[str, Any]], None]
_Generate = Callable[[list[str], str, Mapping[str, Any], int],
                     "tuple[pd.DataFrame, dict[str, Any]]"]


@dataclass(frozen=True)
class Family:
    name: str
    targets: frozenset[Target]
    # (ctx, component_type, component, meta) -> None; raises a typed
    # ProfileApplyError to refuse.
    guard: _Guard | None = None
    # (ids, kind, params, year) -> (frame, meta_extra): the family's own
    # generator behind `engine.generate_profile(family=...)`. The renewable
    # family generates through the engine's source registry instead.
    generate: _Generate | None = None
    # Where an artifact of this family goes when the caller names no target.
    default_target: Target | None = None
    # (ctx, replace_generated) -> rows: the family's "Generate defaults for
    # all" plugin (`profile_gen/defaults.py`) — per component a plan
    # {"plan": {...}} or {"skipped": reason}. None: the family has no default.
    defaults: Callable[[Any, bool], list[dict[str, Any]]] | None = None


_FAMILIES: dict[str, Family] = {}


def register_family(family: Family) -> None:
    """Register (or replace) a family."""
    _FAMILIES[family.name] = family


def all_families() -> list[Family]:
    return list(_FAMILIES.values())


def family_of(meta: Mapping[str, Any]) -> str:
    return str(meta.get("family") or DEFAULT_FAMILY).strip().lower()


def get_family(name: str) -> Family:
    # The apply path's error types live in apply.py, which imports this
    # module — hence the import here, as in `_renewable_guard`.
    from services.profile_gen.apply import UnknownFamilyError

    try:
        return _FAMILIES[name]
    except KeyError:
        raise UnknownFamilyError(
            f"unknown profile family {name!r}; registered: "
            f"{', '.join(sorted(_FAMILIES))}"
        ) from None


def default_target(meta: Mapping[str, Any], component_type: str | None,
                   attribute: str | None) -> Target:
    """The (component_type, attribute) an apply writes: the caller's, or the
    family's default. Raises the apply path's UnsupportedTargetError when
    neither names one."""
    stated = meta.get("target")
    if isinstance(stated, (list, tuple)) and len(stated) == 2:
        # A family with several targets (availability, series) says which
        # one this artifact is for; a caller may move it to another component
        # type with the same attribute (a price onto a link), never to
        # another attribute (a floor written as a cap).
        if attribute and attribute != stated[1]:
            from services.profile_gen.apply import UnsupportedTargetError

            raise UnsupportedTargetError(
                f"this {meta.get('kind', 'profile')} artifact is for "
                f"{stated[0]}/{stated[1]}, not {component_type or stated[0]}/{attribute}")
        return str(component_type or stated[0]), str(stated[1])
    if component_type and attribute:
        return component_type, attribute
    family = get_family(family_of(meta))
    if family.default_target is None or (
            component_type and component_type != family.default_target[0]):
        from services.profile_gen.apply import UnsupportedTargetError

        raise UnsupportedTargetError(
            f"a {family.name} profile has no default target here; name "
            "component_type and attribute"
        )
    return family.default_target


def _renewable_guard(ctx, component_type: str, component: str,
                     meta: Mapping[str, Any]) -> None:
    """Spec §4 carrier guard: a wind/solar capacity factor goes onto a
    wind/solar generator of the same technology, nothing else."""
    from services.profile_gen.apply import CarrierMismatchError

    n = ctx.network
    carrier = str(n.generators.at[component, "carrier"] or "")
    cl = carrier.lower()
    is_wind = "wind" in cl
    is_solar = "solar" in cl or "pv" in cl
    if not (is_wind or is_solar):
        raise CarrierMismatchError(
            f"generator {component!r} has carrier {carrier!r}; generated "
            "profiles apply to wind/solar assets only"
        )
    tech = str(meta.get("technology", "")).strip().lower()
    if tech not in ("wind", "solar"):
        raise CarrierMismatchError(
            f"profile meta carries technology {tech!r}; expected wind/solar"
        )
    if (tech == "wind" and not is_wind) or (tech == "solar" and not is_solar):
        raise CarrierMismatchError(
            f"profile technology {tech!r} does not match generator "
            f"{component!r}'s carrier {carrier!r}"
        )


register_family(Family(
    "renewable", frozenset({("generators", "p_max_pu")}),
    guard=_renewable_guard,
    default_target=("generators", "p_max_pu"),
))
# The data-centre template's facility load is split across these two loads by
# its `dc_load` spec (#421, `dc_load_profile.critical_and_rest`); a profile on either would break
# the split.
DC_SPLIT_LOADS = ("it_load", "cooling")


def _load_guard(ctx, component_type: str, component: str,
                meta: Mapping[str, Any]) -> None:
    """On a project created with a `dc_load` spec, that spec owns the
    data-centre load (gatekeeper review 2026-10-20): no data-centre archetype
    anywhere, and no load profile on the split loads."""
    from services.dc_load_profile import read_envelope
    from services.profile_gen.apply import DcLoadOwnedError

    storage = getattr(ctx, "storage_dir", None)
    if not storage or read_envelope(storage) is None:
        return
    if meta.get("archetype") == "data_centre":
        raise DcLoadOwnedError(
            "this project's data-centre load follows its data-centre set-up "
            "(the IT load and PUE chosen when the project was created), so a "
            "data-centre profile cannot replace it"
        )
    if component in DC_SPLIT_LOADS:
        raise DcLoadOwnedError(
            f"{component} carries this project's data-centre load, which follows "
            "its data-centre set-up (the IT load and PUE chosen when the "
            "project was created), so a profile cannot replace it"
        )


def _load_generate(ids, archetype, params, year):
    # Imported on first use, as the engine's lazy sources are: the archetype
    # module pulls in the DC model, which a renewable-only caller never needs.
    from services.profile_gen.load_archetypes import generate_frame

    return generate_frame(ids, archetype, params, year)


def _load_defaults(ctx, replace_generated: bool) -> list[dict[str, Any]]:
    from services.profile_gen.defaults import load_defaults

    return load_defaults(ctx, replace_generated)


register_family(Family("load", frozenset({("loads", "p_set")}),
                       guard=_load_guard, generate=_load_generate,
                       default_target=("loads", "p_set"), defaults=_load_defaults))
_WEATHER = re.compile(r"wind|solar|(?<![a-z])pv(?![a-z])")


def is_weather_carrier(carrier: Any) -> bool:
    """A carrier whose generators carry a weather capacity-factor profile."""
    return bool(_WEATHER.search(str(carrier or "").lower()))


def _availability_guard(ctx, component_type: str, component: str,
                        meta: Mapping[str, Any]) -> None:
    """Wind and solar keep their weather profile (composing an availability
    series with it is its own future plan); a dated maintenance window
    applies only on a single-period network of its year."""
    from services.profile_gen.apply import CarrierMismatchError
    from services.profile_gen.availability import (
        PocBoundError,
        TwoWayFloorError,
        check_dated_windows,
    )

    n = ctx.network
    if component_type == "generators":
        carrier = str(n.generators.at[component, "carrier"] or "").lower()
        if is_weather_carrier(carrier):
            raise CarrierMismatchError(
                f"generator {component!r} ({carrier}) carries a weather profile; an "
                "availability series would overwrite it")
    elif meta.get("kind") == "must_run":
        from services.profile_gen.apply import commercial_config

        commercial = commercial_config(ctx)
        poc = {commercial.get("poc_link"), commercial.get("export_link")} - {None}
        if component in poc:
            raise PocBoundError(
                f"{component!r} is a point-of-connection link; a floor on the "
                "grid connection is not a process minimum")
        lo = n.get_switchable_as_dense("Link", "p_min_pu", inds=[component])
        if (lo.to_numpy() < 0).any():
            raise TwoWayFloorError(
                f"{component!r} is a two-way link (p_min_pu < 0); a floor would "
                "silently forbid its reverse flow")
    check_dated_windows(ctx, meta)


def _availability_generate(ids, kind, params, year):
    # Imported on first use, as `_load_generate` is.
    from services.profile_gen.availability import generate_frame

    return generate_frame(ids, kind, params, year)


register_family(Family(
    "availability",
    frozenset({("generators", "p_max_pu"), ("generators", "p_min_pu"),
               ("links", "p_max_pu"), ("links", "p_min_pu")}),
    guard=_availability_guard, generate=_availability_generate,
))


def _series_guard(ctx, component_type, component, meta):
    from services.profile_gen.series import guard

    guard(ctx, component_type, component, meta)


def _series_generate(ids, kind, params, year):
    # Imported on first use, as `_load_generate` is.
    from services.profile_gen.series import generate_frame

    return generate_frame(ids, kind, params, year)


register_family(Family(
    "series",
    frozenset({
        ("generators", "marginal_cost"), ("links", "marginal_cost"),
        ("links", "efficiency"), ("storage_units", "inflow"),
    }),
    guard=_series_guard, generate=_series_generate,
))
