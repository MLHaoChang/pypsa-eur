# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Which outages the Reliability tab's Monte Carlo run and both sizing loops leave
out, so that neither calls a goal met without them (E4-13, first part).

The energy hub study counts the grid's own units and the feeders of loads that must
stay on; these three do not yet. None counts a load's only other feed
(``single_feeds``)."""

from __future__ import annotations

from dataclasses import dataclass

from services.adequacy.scope_statements import no_rate_text, quoted, withheld_text

GROUPS_LEFT_OUT_TEXT = (
    "This project has common-cause groups, and this loop does not count them. The "
    "Monte Carlo run on the Reliability tab does: enter this plan's sizes and run it."
)
WINDOWS_LEFT_OUT_TEXT = GROUPS_LEFT_OUT_TEXT.replace(
    "common-cause groups", "maintenance windows"
)


@dataclass(frozen=True)
class LeftOut:
    """``held``: why a goal can't be shown met, for ``lole_verdict.hold``; None when
    everything with outage data is counted. ``note``: the feeds without outage data,
    to stand beside a met goal."""

    held: dict | None = None
    note: str | None = None


def left_out(n, cfg, *, who: str, extra=()) -> LeftOut:
    """For a figure on ``n``'s own side with the sizes it has now, read as the study
    reads a plan. ``who``: "loop" or "run"; ``extra``: more sentences on what it
    leaves out. Call under the PyPSAService lock."""
    from services.adequacy.eh_stages import scope_fleet
    from services.adequacy.link_supply import loop_scope

    scope = loop_scope(n, cfg=cfg)
    _inputs, zonal = scope_fleet(n, scope, cfg=cfg)
    grid = [u.name.removeprefix("link:") for area in getattr(zonal, "areas", None) or ()
            if area.grid is not None for u in area.grid.units if u.q > 0]  # fmt: skip
    shared = [str(e["link"]) for e in scope.common_mode if e["applied"] and e["rate"] > 0]
    rated = [f for f in scope.uncounted_feeds if f["has_rate"]]
    said = {f["name"] for f in rated}
    feeders = [str(f) for r in scope.critical_feeders
               if not r.get("no_load") and r["pocket_unavailability"] > 0
               for f in (*r["feeders"], *r["no_data_feeders"]) if f not in said]  # fmt: skip
    parts = [f"{quoted(_each(grid))} on the grid's side"] if grid else []
    if shared:
        parts.append(f"the grid and {quoted(shared)} failing together")
    if feeders:
        many = len(_each(feeders)) > 1
        parts.append(
            f"the feeder{'s' * many} {quoted(_each(feeders))}, which "
            f"{'feed' if many else 'feeds'} loads that must stay on"
        )
    texts = []
    if parts:
        texts.append(
            f"This {who} doesn't count these outages yet: {', and '.join(parts)}. "
            "The energy hub study takes them into account."
        )
    if rated:
        texts.append(withheld_text(rated))
    texts += extra
    names = _each([*grid, *shared, *feeders, *(f["name"] for f in rated)])
    held = {"names": names, "text": " ".join(texts)} if texts else None
    return LeftOut(held, no_rate_text(scope.uncounted_feeds))


def loop_left_out(n, cfg, notes: dict) -> LeftOut:
    """``left_out`` for a sizing loop's plan. ``notes``: whether the project stores
    common-cause groups or maintenance windows (``ram_inputs``' notes, as the loop's
    record holds them), which neither loop models yet (E4-22)."""
    extra = [
        text
        for key, text in (
            ("common_cause_note", GROUPS_LEFT_OUT_TEXT),
            ("maintenance_note", WINDOWS_LEFT_OUT_TEXT),
        )
        if notes.get(key)
    ]
    return left_out(n, cfg, who="loop", extra=extra)


def _each(names) -> list[str]:
    return list(dict.fromkeys(names))
