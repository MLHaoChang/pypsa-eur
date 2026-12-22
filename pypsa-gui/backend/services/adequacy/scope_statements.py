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


def _import_link(m) -> dict | None:
    through = f"The grid counts only through “{m.name}”, up to {m.cap_mw_max:,.4g} MW"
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


def scope_statements(n, scope, zonal) -> list[dict]:
    """What a screening of ``n`` on ``scope`` counts. Reads the network: call
    under the PyPSAService lock. ``zonal``: the two-area inputs, else None."""
    out = [
        _statement(
            "storage",
            "Batteries and other storage are not counted; the Monte Carlo "
            "run and the energy hub study count them.",
        )
    ]
    out += _named(scope.link_models, _import_link)
    split = scope.mode == "hub_side"
    if not split:
        out += _named(scope.import_links, _bypassed)
    out += _named(_unmarked_grid_links(n, set(scope.import_links)), _unmarked)
    if not split:
        out.append(
            _statement(
                "no_limits",
                "The limits of lines and links are not counted, so the "
                "shortfall can be too low.",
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
        from services.adequacy.eh_stages import MAX_SCREENED_CM_AREAS
        from services.adequacy.mc_zonal import _area_common_mode_q

        events = sum(_area_common_mode_q(a) > 0.0 for a in zonal.areas)
        if (k := events - MAX_SCREENED_CM_AREAS) > 0:
            out.append(
                _statement(
                    "ranking_events",
                    f"The shared outages of {k} more grid "
                    f"connection{'s' * (k > 1)} are left out of that ranking.",
                )
            )
    return out


def rounding_statements(exact: dict | None) -> list[dict]:
    """Beside a figure from ``mc_zonal.exact_import_metrics``: the step its import is counted in."""
    step = (exact or {}).get("rounded_mw")
    return (
        []
        if step is None
        else [
            _statement(
                "import_rounded",
                f"The power from the grid is rounded down to steps of {step:,.3g} MW, so "
                "the shortfall can be too high.",
            )
        ]
    )


def statement_texts(scope: dict | None) -> list[str]:
    """The sentences of a payload's ``scope`` block, for the surfaces that print them."""
    return [s["text"] for s in (scope or {}).get("statements", ())]
