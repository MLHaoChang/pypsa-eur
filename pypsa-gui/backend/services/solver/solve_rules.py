"""The solve rules a stored plan was made under: {rule: version}.

A corrected solve gives another plan for some projects and the same one for the rest. The input
fingerprint cannot say so (its recipes are frozen, and the inputs did not change), so a solve records
which rules touched its project, in ``n.meta`` beside its fingerprint (`record`). A stored plan is out of
date when a rule touches the project today and the record lacks that version (`outdated`): a plan from
before the rule, on a project the rule reaches, and no other.

To add a rule: a name, its version, and ``touches(n, cfg) -> bool``. It runs on every freshness read, so
it is cheap and reads inputs only, never results. A rule that is changed again gets the next version.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

META_KEY = "assistant_solve_rules"


def _demand_charge_full_year(n, cfg) -> bool:
    """E1-07: a sampled year pays its monthly demand charge for twelve months; a solve from before paid the
    modelled months only."""
    from services.commercial.lp_bindings import demand_scaled_by_config

    return bool(demand_scaled_by_config(n, getattr(cfg, "commercial", None)))


RULES: dict[str, tuple[int, Callable[[Any, Any], bool]]] = {
    "demand_charge_full_year": (1, _demand_charge_full_year),
}


def touching(n, cfg) -> dict[str, int]:
    """The rules that reach this network under these solver settings. A rule that cannot be read counts
    as reaching it: the plan then reads out of date, never wrongly current."""
    out = {}
    for name, (version, touches) in RULES.items():
        try:
            reached = bool(touches(n, cfg))
        except Exception:  # noqa: BLE001
            logger.warning("solve rule %s could not be read", name, exc_info=True)
            reached = True
        if reached:
            out[name] = version
    return out


def record(n, cfg) -> None:
    """Written with the solve's fingerprints, under the same lock."""
    n.meta[META_KEY] = touching(n, cfg)


def outdated(n, cfg) -> tuple[str, ...]:
    """The rules this network's stored plan was not made under."""
    meta = getattr(n, "meta", None)
    held = meta.get(META_KEY) if isinstance(meta, dict) else None
    held = held if isinstance(held, dict) else {}
    return tuple(
        name for name, version in touching(n, cfg).items() if held.get(name) != version
    )


def outdated_in(ctx) -> tuple[str, ...]:
    """`outdated` for a project context and its own solver settings."""
    state = getattr(ctx, "solver_state", None) or {}
    return outdated(ctx.network, state.get("solver_config"))
