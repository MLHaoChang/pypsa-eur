# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
What the COPT screening's figure counts, in the sentences every surface shows
beside it: the tab, the FMEA worksheet, the report, the workbook and the
assistant (E7-02; words by UX).

A statement is ``{"id", "text", "names"}``: ``id`` says which one it is and
``names`` are the links it quotes, so a surface never reads the text.
"""

from __future__ import annotations

#: Links named one by one beside the figure; the rest are counted.
_LINKS_NAMED = 5


def _statement(sid: str, text: str, *names: str) -> dict:
    return {"id": sid, "text": text, "names": list(names)}


def _unmarked_grid_links(n, marked) -> list[str]:
    """Links that look like the site's grid connection by their carrier alone:
    all that joins demand to a side with supply and no demand. The site is not
    split at them (AL-2: only a marked Link is a boundary)."""
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.eh_stages import _branch_edges, _components

    carriers = set(ImportOverlaySpec().import_carriers)
    links = [
        str(lk)
        for lk in n.links.index
        if str(n.links.at[lk, "carrier"]) in carriers and str(lk) not in marked
    ]
    if not links:
        return []
    cut = {*links, *marked}
    side = _components([str(b) for b in n.buses.index], _branch_edges(n, cut))
    demand = {side[str(b)] for b in n.loads.bus}
    supply = {side[str(b)] for b in n.generators.bus} - demand
    # What a marked link already splits off is the grid's own side.
    supply -= {
        side[str(n.links.at[lk, end])] for lk in marked for end in ("bus0", "bus1")
    }
    ends = {
        lk: (side[str(n.links.at[lk, "bus0"])], side[str(n.links.at[lk, "bus1"])])
        for lk in links
    }
    return [
        lk
        for lk, (a, b) in ends.items()
        if (a in supply and b in demand) or (b in supply and a in demand)
    ]


def _named(links, say) -> list[dict]:
    """``say(link)`` for the first links, and how many more there are."""
    out = [st for lk in links[:_LINKS_NAMED] if (st := say(lk))]
    if (k := len(links) - _LINKS_NAMED) > 0:
        out.append(_statement("link_more", f"And {k} more link{'s' * (k > 1)}."))
    return out


def _import_link(m, alone: bool) -> dict | None:
    """``alone``: no other link brings power from the grid."""
    through = f"The grid counts {'only ' * alone}through “{m.name}”, up to {m.cap_mw_max:,.4g} MW"
    if m.model == "sampled_unit":
        return _statement(
            "link_counted", f"{through} and with the link's own outages.", m.name
        )
    if m.model == "firm_block":
        why, enter = (
            ("it has no outage data", "outage data")
            if m.source == "missing"
            else ("its outage data has no usable repair time", "repair time")
        )
        return _statement(
            "link_never_fails",
            f"{through}. The link is taken as never failing, "
            f"because {why}. Enter its {enter} to count its failures.",
            m.name,
        )
    if m.model == "islanded":
        return _statement(
            "link_open",
            f"“{m.name}” has no capacity in any hour, so the grid "
            "behind it is not counted.",
            m.name,
        )
    return None


_IN_FULL = "so the supply behind it is counted in full."


def _bypassed(lk: str) -> dict:
    return _statement(
        "link_bypassed",
        f"“{lk}” is marked as the grid connection, but it is not "
        f"the only way from the grid to the site, {_IN_FULL} Check the other lines "
        "and links between the two.",
        lk,
    )


def _unmarked(lk: str) -> dict:
    return _statement(
        "link_unmarked",
        f"“{lk}” looks like the grid connection but is not marked "
        f"as one, {_IN_FULL} If it is the grid connection, set its role to “Grid "
        "import”.",
        lk,
    )


def scope_statements(n, scope, zonal, feeders=()) -> list[dict]:
    """What a screening of ``n`` on ``scope`` counts: warnings first, then how
    the grid counts, storage and the ranking. Reads the
    network: call under the PyPSAService lock. ``zonal``: the two-area inputs,
    else None. ``feeders``: ``critical_feeders.left_out_feeders``."""
    split = scope.mode == "hub_side"
    warned, counted = _feeders(feeders)
    # A feeder of a load that must stay on is no grid connection.
    fed = {f for e in feeders for f in e["feeders"]}
    links = _unmarked_grid_links(n, set(scope.import_links))
    unmarked = [lk for lk in links if lk not in fed]
    out = warned + _named(unmarked, _unmarked)
    if not split:
        out += _named(scope.import_links, _bypassed)
    if rated := [f for f in scope.uncounted_feeds if f["has_rate"]]:
        names = [f["name"] for f in rated][:_LINKS_NAMED]
        out.append(_statement("only_feed_not_counted", withheld_text(rated), *names))
    out += counted
    open_links = [m for m in scope.link_models if m.model != "islanded"]
    alone = not links and len(open_links) <= 1
    out += _named(scope.link_models, lambda m: _import_link(m, alone=alone))
    if not split:
        out.append(
            _statement(
                "no_limits",
                "The limits of lines and links are not counted, so the "
                "shortfall can be too low.",
            )
        )
    out.append(
        _statement(
            "storage",
            "Batteries and other storage are not counted; the Monte Carlo "
            "run and the energy hub study count them.",
        )
    )
    if zonal is not None:
        out.append(
            _statement(
                "ranking",
                "The failure modes are ranked with the grid's average "
                "surplus, so they need not add up to the total.",
            )
        )
        out += _left_out_events(zonal)
    return out


def _listed(parts: list[str]) -> str:
    return " and ".join(p for p in (", ".join(parts[:-1]), parts[-1]) if p)


def quoted(names) -> str:
    """“a”, “b” and “c”; past ``_LINKS_NAMED`` names, how many more there are."""
    parts = [f"“{x}”" for x in names[:_LINKS_NAMED]]
    if (k := len(names) - _LINKS_NAMED) > 0:
        parts.append(f"{k} more")
    return _listed(parts)


def withheld_text(feeds: list[dict]) -> str:
    """Why a goal isn't called met: ``single_feeds.uncounted_feeds`` entries
    with ``has_rate``."""
    texts = [_too_small_text(small)] if (small := _too_small(feeds)) else []
    if out := [f["name"] for f in feeds if not f.get("too_small")]:
        without = "it" if len(out) == 1 else "them"
        texts.append(
            f"The outages of {quoted(out)} are not counted, although a load can't be "
            f"fully supplied without {without}."
        )
    return " ".join(texts)


def _too_small(feeds: list[dict]) -> list[dict]:
    return [f for f in feeds if f.get("too_small")]


def _too_small_text(feeds: list[dict]) -> str:
    """What the draws miss: a shortfall without any outage."""
    ways = [f["name"] for f in feeds if f["component"] != "buses"]
    if not ways:
        cut = quoted([f["name"] for f in feeds])
        return f"Not all of the plant's supply can reach {cut}, and this shortfall is not counted."
    bring = "is" if len(ways) == 1 else "are together"
    behind = "it" if len(ways) == 1 else "them"
    return (
        f"{quoted(ways)} {bring} too small for the load behind {behind} even with "
        "everything in service, and this shortfall is not counted."
    )


_SECOND_PATH = "Add a second supply path to the load."


def not_started_text(feeds: list[dict]) -> str:
    """Why a sizing loop doesn't start: nothing it may build replaces these feeds."""
    said = withheld_text(feeds).rstrip(".")
    return (
        f"The loop did not start: {said[0].lower()}{said[1:]}, so no plan can be "
        f"shown to reach the goal. {_SECOND_PATH}"
    )


def no_rate_text(feeds: list[dict]) -> str | None:
    """What a verdict leaves out for want of outage data; None with nothing."""
    small = [f["name"] for f in _too_small(feeds) if not f["has_rate"]]
    less = "carries" if len(small) == 1 else "carry"
    texts = [
        f"Not counted: {quoted(small)} {less} less than the highest load behind "
        f"{'it' if len(small) == 1 else 'them'}, so storage there has to cover the rest."
    ] if small else []  # fmt: skip
    names = [f["name"] for f in feeds if not f["has_rate"] and not f.get("too_small")]
    if names:
        texts.append(_without_data_text(names))
    return " ".join(texts) or None


def _without_data_text(names: list[str]) -> str:
    if len(names) == 1:
        lost, enter = f"{quoted(names)}, which has", "its"
    else:
        lost, enter = f"{quoted(names)}, which have", "their"
    return (
        f"Not counted: a load can't be fully supplied without {lost} no outage data. "
        f"Enter {enter} outage data and run again."
    )


_HOURS = {
    "exact": "{:,.3g} h/yr",
    "at_most": "at most {:,.3g} h/yr",
    "no": "hours not known here",
}


def _with_hours(entries: list[dict]) -> str:
    """“a” (1 h/yr), “b” and “c” at the same time (at most 0.2 h/yr): the feeders
    of ``critical_feeders.left_out_feeders`` entries."""
    parts = []
    for e in entries[:_LINKS_NAMED]:
        # Of a group without hours, one may lie behind another.
        many = len(e["feeders"]) > 1 and e["known"] != "no"
        hours = _HOURS[e["known"]].format(e["h_per_year"])
        parts.append(f"{quoted(e['feeders'])}{' at the same time' * many} ({hours})")
    if (k := len(entries) - _LINKS_NAMED) > 0:
        parts.append(f"{k} more")
    return _listed(parts)


def _they_feed(entries: list[dict]) -> str:
    return (
        "it feeds" if len(entries) == len(entries[0]["feeders"]) == 1 else "they feed"
    )


def feeders_held_text(entries: list[dict]) -> str:
    """Why a goal isn't called met: the hours of these feeders aren't settled."""
    return (
        f"Outages of {_with_hours(entries)} could put it above the goal, because "
        f"{_they_feed(entries)} loads that must stay on."
    )


ELCC_SCOPE_TEXT = (
    "These credits leave out the outages of the grid's own units and of the feeders "
    "of loads that must stay on; the shortfall above counts them."
)


def feeders_bar_text(entries: list[dict], goal_h_per_year: float) -> str:
    """Why a sizing loop doesn't start: no plant size makes up for a feeder."""
    return (
        f"The loop did not start: outages of {_with_hours(entries)} cut off loads that "
        "must stay on, so no plant size on the grid's side can reach the goal of "
        f"{goal_h_per_year:g} h/yr. Add a second supply path or supply on the load's own "
        "side, use equipment with fewer outages, or allow more hours in the goal."
    )


def feeders_miss_text(entries: list[dict]) -> str:
    """What a loop that found no plan says of the feeders."""
    return (
        f"Outages of {_with_hours(entries)} cut off loads that must stay on. Only supply "
        "on the load's own side, a second supply path or equipment with fewer outages helps "
        "against them."
    )


def front_feeders_text(names: list[str], small: list[dict]) -> str:
    """Beside the front, whose shortfalls leave the feeders out. ``small``: the
    ``too_small`` ones."""
    texts = [
        f"The shortfalls here leave out the outages of {quoted(names)}, so the real ones "
        "can be higher."
    ] if names else []  # fmt: skip
    if small:
        texts.append(_too_small_text(small))
    return " ".join(texts) + (
        " No design here is shown to meet the goal; run the energy hub study on the one "
        "you choose."
    )


def supply_not_counted_text(over: list[tuple[list[str], list[str]]]) -> str:
    """Why a loop that found no plan proves nothing. ``over``: (feeders, what the
    loop may build behind them) for each."""
    return (
        "This check can't show that the goal is reached, because it does not count "
        f"{_behind(over)}. {_SECOND_PATH}"
    )


def supply_not_sized_text(over: list[tuple[list[str], list[str]]]) -> str:
    """The same where the check counts what the loop may build there: the energy cap
    and the reserve margin don't see the feeders' outages, so no plan of the search
    has more of it for them."""
    return (
        f"This search can't reach the goal, because it never makes {_behind(over)} larger "
        "for the outages of the feeder. Enter a larger size by hand, add supply on the "
        "load's own side or a second supply path, or use equipment with fewer outages."
    )


def _behind(over: list[tuple[list[str], list[str]]]) -> str:
    parts = [f"{quoted(built)} behind {quoted(f)}" for f, built in over[:_LINKS_NAMED]]
    if (k := len(over) - _LINKS_NAMED) > 0:
        parts.append(f"supply behind {k} more")
    return _listed(parts)


def _study(known: set[str]) -> str:
    """What the hub study does with feeders whose hours are ``known`` this way."""
    if "no" in known:
        hours = "they" if known == {"no"} else "some of these hours"
        return f" does not certify the goal while {hours} are not known"
    return "'s verdict takes them into account"


def _feeders(entries: list[dict]) -> tuple[list[dict], list[dict]]:
    """The feeders of loads that must stay on (``critical_feeders.left_out_feeders``):
    ``(left out, in the figure)``. Exact hours are in it."""
    counted = [e for e in entries if e["known"] == "exact"]
    left_out = [e for e in entries if e["known"] != "exact"]

    def say(sid, some, text):
        if not some:
            return []
        names = [f for e in some[:_LINKS_NAMED] for f in e["feeders"][:_LINKS_NAMED]]
        return [_statement(sid, text(some), *names)]

    return (
        say(
            "feeder_not_counted",
            left_out,
            lambda e: (
                f"Outages of {_with_hours(e)} are not counted here, although "
                f"{_they_feed(e)} loads that must stay on. The real shortfall can be "
                f"higher. The energy hub study{_study({x['known'] for x in e})}."
            ),
        ),
        say(
            "feeder_counted",
            counted,
            lambda e: (
                f"Outages of {_with_hours(e)} are counted, because "
                f"{_they_feed(e)} loads that must stay on."
            ),
        ),
    )


def _left_out_events(zonal) -> list[dict]:
    """The grid connections whose shared outages the ranking leaves out."""
    from services.adequacy.eh_stages import MAX_SCREENED_CM_AREAS
    from services.adequacy.mc_zonal import _area_common_mode_q

    areas = [a for a in zonal.areas if _area_common_mode_q(a) > 0.0]
    links = [c.link for a in areas[MAX_SCREENED_CM_AREAS:] for c in a.common_mode]
    if not links:
        return []
    return [
        _statement(
            "ranking_events",
            "The ranking covers the shared outages of six grid "
            f"connections; those of {quoted(links)} are left out.",
            *links[:_LINKS_NAMED],
        )
    ]


def with_rounding(statements: list[dict], exact: dict) -> list[dict]:
    """``statements`` of a figure from ``mc_zonal.exact_import_metrics``, with
    the step its import is counted in after the one on storage."""
    step = exact.get("rounded_mw")
    if step is None:
        return statements
    at = [s["id"] for s in statements].index("storage") + 1
    said = _statement(
        "import_rounded",
        f"The power from the grid is counted in whole steps of {step:,.3g} MW, "
        "rounded down, so the shortfall can be too high.",
    )
    return [*statements[:at], said, *statements[at:]]


# The sentences that say a figure can be wrong by more than a rounding matter.
WARNINGS = (
    "feeder_not_counted",
    "link_unmarked",
    "link_bypassed",
    "only_feed_not_counted",
)


def warning_texts(scope: dict | None) -> list[str]:
    """The warnings of a screening's scope, to stand right beside its figure, each
    with how many more links it is about."""
    out, more = [], False
    for s in (scope or {}).get("statements", ()):
        more = s["id"] in WARNINGS or (more and s["id"] == "link_more")
        if more:
            out.append(s["text"])
    return out


def statement_texts(scope: dict | None, but=()) -> list[str]:
    """The sentences of a payload's ``scope`` block, for the surfaces that
    print them. ``but``: ids the surface already says in its own words."""
    return [
        s["text"] for s in (scope or {}).get("statements", ()) if s["id"] not in but
    ]
