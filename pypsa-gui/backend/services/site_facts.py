# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a site is, for every engine (package G).

An engine asks here for a fact and never branches on a template. This module names no template either: a template
states its facts in the ``site`` block of its ``eh_template.json``, and a project made before that block existed reads
the block its template ships today. A project without a template states nothing.

Facts so far: the loads and what each one is. A fact nobody stated is None, never a guess.

``site.loads`` is a list of ``{"component": "Load" or "Link", "name", "kind"}``. ``{year}`` in a name stands for one of
the project's investment periods (``electrolyser_new_{year}``), so a project built for other years finds its own.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from services import template_marker

_log = logging.getLogger(__name__)

#: What a load can be. The campus file's ``load_kind`` holds the same list (``gridspine.ingest.campus.LOAD_KINDS``).
LOAD_KINDS = (
    "it",
    "cooling",
    "offices",
    "process",
    "electrolysis",
    "residential",
    "hospital",
    "other",
)
#: The network tables a site's loads are in: a consumer that makes a product is a Link.
_TABLES = {"Load": "loads", "Link": "links"}
_YEAR = "{year}"


@dataclass(frozen=True)
class LoadFact:
    """One load of the network; ``kind`` is one of ``LOAD_KINDS``, or None when nobody stated it."""

    component: str
    name: str
    kind: str | None


def _stated_loads(marker: dict | None) -> list[dict]:
    """The usable rows of ``site.loads``: the project's own, else those its template ships today."""
    if not isinstance(marker, dict):
        return []
    site = marker.get("site")
    if site is None:
        site = (template_marker.shipped_marker(marker.get("id")) or {}).get("site")
    rows = site.get("loads") if isinstance(site, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if (
            isinstance(r, dict)
            and r.get("component") in tuple(_TABLES)
            and isinstance(r.get("name"), str)
            and r.get("kind") in LOAD_KINDS
        ):
            out.append(r)
    if isinstance(rows, list) and len(out) < len(rows):
        _log.warning(
            "site facts: load rows that cannot be read are left out: %d",
            len(rows) - len(out),
        )
    return out


def load_facts(marker: dict | None, n) -> tuple[LoadFact, ...]:
    """The loads of network ``n``: every Load, and every Link the site states as one. ``marker`` is the project's
    template metadata (``template_marker.read_marker``)."""
    kinds: dict[tuple[str, str], str] = {}
    for r in _stated_loads(marker):
        years = n.investment_periods if _YEAR in r["name"] else ("",)
        for year in years:
            kinds[r["component"], r["name"].replace(_YEAR, str(year))] = r["kind"]
    facts = [
        LoadFact("Load", str(name), kinds.get(("Load", str(name))))
        for name in n.loads.index
    ]
    return tuple(facts) + tuple(
        LoadFact(c, name, kind)
        for (c, name), kind in kinds.items()
        if c == "Link" and name in n.links.index
    )


def kinds_by_name(marker: dict | None, n) -> dict[str, str]:
    """``{element name: kind}`` for the loads whose kind the site states. A campus unit names its element without the
    component, so a name that is both a Load and a Link of ``n`` is left out."""
    both = set(n.loads.index) & set(n.links.index)
    return {
        f.name: f.kind
        for f in load_facts(marker, n)
        if f.kind is not None and f.name not in both
    }


def kinds_of_units(kinds: dict[str, str], units: dict) -> dict[str, str]:
    """``{unit id: kind}`` for the loads of a campus file's ``units`` whose element is in ``kinds``
    (``kinds_by_name``), whatever the file itself says of them: the hand-off compares the two
    (``campus_bundle.kinds_of_loads``). Units that share an element (a split load) all get its kind."""
    return {
        str(uid): kinds[u["pypsa_name"]]
        for uid, u in units.items()
        if isinstance(u, dict)
        and u.get("kind") == "load"
        and isinstance(u.get("pypsa_name"), str)
        and u["pypsa_name"] in kinds
    }


def state_kinds(kinds: dict[str, str], units: dict) -> None:
    """Write ``kinds`` (``kinds_by_name``) into a draft's ``units``, in memory: ``load_kind`` with the source
    ``template``, never ``user``, so a kind nobody chose never reads as chosen. A load the site does not know keeps no
    key."""
    for uid, u in units.items():
        for kind in kinds_of_units(kinds, {uid: u}).values():
            u["load_kind"] = {"value": kind, "source": "template"}
