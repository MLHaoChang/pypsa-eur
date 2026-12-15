"""Every released effectful operation, mapped to its guard and postcondition
(assistant assurance issue 11, slice S1; reliability contract §4).

`EFFECTS` names each catalogue tool that can change state, with the
postcondition adapter its outcome comes from:

- ``read_back``: a row write whose requested fields are read back
  (`outcomes.ROW_WRITE_TOOLS`, `outcomes.classify_write`), or a user-series
  write read back from the series store (`outcomes.SERIES_TOOLS`,
  `harness.series_readback`);
- ``snapshot``: undo, an import or an export, read back against a snapshot
  (`outcomes.SNAPSHOT_TOOLS`);
- ``job``: a foreground job classified from an independent read
  (`outcomes.JOB_TOOLS`, `outcomes.classify`);
- ``unverified``: no read-back adapter yet; its own return value cannot
  certify the effect.

Every entry also gets the required schema guard (`guards.REQUIRED_GUARDS` is
built from this map), so membership here, not the tier alone, decides which
calls the required guard checks.

The map is total, not inferred from a list someone keeps:

- a tool of an effect tier (write, destructive, execution,
  execution_long_running) still in the monolith `harness/catalogue.py` gets
  its default from the outcome sets above;
- the read-tier tools that still have effects are the explicit override
  `READ_TIER_EFFECTS` (the four legacy exports);
- a tool of any fragment, spliced or appended (harness/tool_fragments.py),
  declares its rows itself as ``EFFECTS = {name: postcondition}``. One with an
  effect tier and no row, a row for another fragment's tool, an unknown
  postcondition or a stronger one with no adapter refuses the import and names
  the module (RETRO-FRAG-1: a new tool touches no shared list).

`report()` prints the per-operation table (A7.7) from memory; nothing is
generated into the repo.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from types import ModuleType
from typing import Any

from harness import catalogue, outcomes

POSTCONDITIONS = ("read_back", "snapshot", "job", "unverified")
# The tiers whose calls the required guard checks; `guards.EFFECT_TIERS`
# (write, destructive) stays the narrower set loop.py's timeout outcome uses.
GUARDED_TIERS = frozenset(
    {"write", "destructive", "execution", "execution_long_running"}
)
# Read-tier tools whose calls still write something (a file under the project
# folder). Pinned exactly by tests/assurance_acceptance/test_p3_effect_map.py.
READ_TIER_EFFECTS = frozenset(
    {"export_network_nc", "export_csv_bundle", "export_excel", "export_matpower"}
)
# The adapter each stronger postcondition needs: a declared row claiming one
# must be a member, so a claim cannot outrun the code that reads it back.
ADAPTERS: dict[str, frozenset[str]] = {
    "read_back": outcomes.ROW_WRITE_TOOLS
    | outcomes.SERIES_TOOLS
    | outcomes.PENDING_TOOLS
    | outcomes.STORE_TOOLS
    | outcomes.CAMPUS_FILE_TOOLS
    | outcomes.UPLOAD_EXPORT_TOOLS
    | outcomes.DERIVED_EXPORT_TOOLS
    | outcomes.REPORTS_STORE_TOOLS
    | outcomes.REPORT_JOB_TOOLS
    | outcomes.SOLVE_QUEUE_TOOLS
    | outcomes.GRID_CODE_TOOLS
    | outcomes.GRIDSPINE_TOOLS
    | outcomes.CAMPUS_JOB_TOOLS
    | outcomes.PROJECT_LIFECYCLE_TOOLS
    | outcomes.NETWORK_EDIT_TOOLS
    | outcomes.LIBRARY_ITEM_TOOLS
    | outcomes.UPLOAD_STORE_TOOLS
    | outcomes.PLAN_STORE_TOOLS
    | outcomes.DECISION_STUDY_TOOLS
    | outcomes.GRID_COMPLIANCE_TOOLS,
    "snapshot": outcomes.SNAPSHOT_TOOLS,
    "job": outcomes.JOB_TOOLS,
}


class EffectMapError(ImportError):
    """A fragment's EFFECTS that cannot be merged; the message names the module."""


def default(name: str) -> str:
    """The postcondition the outcome sets already give `name`."""
    for kind, members in ADAPTERS.items():
        if name in members:
            return kind
    return "unverified"


def _check_kind(where: str, name: str, kind: Any) -> None:
    if kind not in POSTCONDITIONS:
        raise EffectMapError(
            f"{where}: EFFECTS[{name!r}] is {kind!r}; use one of {POSTCONDITIONS}"  # repr-ok: import-time error for the developer
        )
    if kind in ADAPTERS and name not in ADAPTERS[kind]:
        raise EffectMapError(
            f"{where}: EFFECTS[{name!r}] claims {kind!r}, which has no adapter "  # repr-ok: import-time error for the developer
            f"for it in harness.outcomes; declare 'unverified'"
        )


def declared(
    fragments: Iterable[ModuleType], tier_for: Callable[[str], str]
) -> dict[str, str]:
    """The rows the fragments declare, checked."""
    rows: dict[str, str] = {}
    for mod in fragments:
        where = mod.__name__
        names = {t["name"] for t in mod.TOOLS}
        effects = dict(getattr(mod, "EFFECTS", {}))
        foreign = sorted(set(effects) - names)
        if foreign:
            raise EffectMapError(
                f"{where}: EFFECTS names {foreign}, which are not its TOOLS"
            )
        missing = sorted(
            n for n in names if tier_for(n) in GUARDED_TIERS and n not in effects
        )
        if missing:
            raise EffectMapError(
                f"{where}: {missing} have an effect tier but no EFFECTS row; "
                f"declare EFFECTS = {{name: one of {POSTCONDITIONS}}}"
            )
        for name, kind in effects.items():
            _check_kind(where, name, kind)
        rows.update(effects)
    return rows


def build(
    tools: Iterable[dict],
    fragments: Iterable[ModuleType],
    tier_for: Callable[[str], str],
) -> dict[str, str]:
    """Map each effectful tool in `tools` to its postcondition."""
    rows = declared(fragments, tier_for)
    out: dict[str, str] = {}
    for tool in tools:
        name = tool["name"]
        if name in rows:
            out[name] = rows[name]
        elif tier_for(name) in GUARDED_TIERS or name in READ_TIER_EFFECTS:
            out[name] = default(name)
    return out


EFFECTS: dict[str, str] = build(
    catalogue.TOOLS, catalogue._FRAGMENTS.modules.values(), catalogue.safety_tier_for
)


def is_effect(name: str, tier: str) -> bool:
    """Whether a call needs the required guard: a mapped tool, or an effect
    tier (an unknown name reads destructive, so it is denied, not passed)."""
    return name in EFFECTS or tier in GUARDED_TIERS


def verified(tool: str) -> bool:
    """False for an operation whose effect nothing independent reads back.
    From the tool name only: no result field can set it (issue 11 S2)."""
    return EFFECTS.get(tool) != "unverified"


def report() -> list[tuple[str, str, str]]:
    """(tool, tier, postcondition) for every mapped operation, sorted (A7.7)."""
    return sorted(
        (name, catalogue.safety_tier_for(name), kind) for name, kind in EFFECTS.items()
    )


if __name__ == "__main__":  # pragma: no cover — the A7.7 report, printed
    rows = report()
    counts: dict[str, int] = {}
    for name, tier, kind in rows:
        counts[kind] = counts.get(kind, 0) + 1
        print(f"{name}\t{tier}\t{kind}")
    print(f"# {len(rows)} effectful operations: {counts}")
