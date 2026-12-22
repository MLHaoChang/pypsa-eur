# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What a site is, for every engine (package G, owner decision GENERIC-1).

An engine asks here for a fact and never branches on a template. This module names no template either: a template
states its facts in the ``site`` block of its ``eh_template.json``, and a project made before that block existed reads
the block its template ships today. A project without a template states nothing.

Facts so far: the loads and what each one is. A fact nobody stated is None, never a guess.

``site.loads`` is a list of ``{"component": "Load" or "Link", "name", "kind"}``. ``{year}`` in a name stands for one of
the project's investment periods (``electrolyser_new_{year}``), so a project built for other years finds its own.
"""

from __future__ import annotations

import json
import logging
import pathlib
import re
from dataclasses import dataclass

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
_TEMPLATES = pathlib.Path(__file__).parent.parent / "project_templates"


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
        tid = marker.get("id")
        if not isinstance(tid, str) or not re.fullmatch(r"[a-z0-9_]+", tid):
            return []
        try:
            shipped = json.loads(
                (_TEMPLATES / tid / "eh_template.json").read_text("utf-8")
            )
        except (OSError, ValueError):
            return []
        site = shipped.get("site") if isinstance(shipped, dict) else None
    rows = site.get("loads") if isinstance(site, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if (
            isinstance(r, dict)
            and r.get("component") in _TABLES
            and isinstance(r.get("name"), str)
            and r.get("kind") in LOAD_KINDS
        ):
            out.append(r)
        else:
            _log.warning("site facts: a load row that cannot be read is left out")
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


def kinds_of_units(marker: dict | None, n, units: dict) -> dict[str, str]:
    """``{unit id: kind}`` for the loads of a campus file's ``units`` that do not state ``load_kind`` and whose kind
    the site states. A unit names its element without the component, so a name that is both a Load and a Link of
    ``n`` is left out. Units that share an element (a split load) all get its kind."""
    asked = {
        str(uid): u.get("pypsa_name")
        for uid, u in units.items()
        if isinstance(u, dict) and u.get("kind") == "load" and "load_kind" not in u
    }
    if not asked:
        return {}
    both = set(n.loads.index) & set(n.links.index)
    kinds = {
        f.name: f.kind
        for f in load_facts(marker, n)
        if f.kind is not None and f.name not in both
    }
    return {uid: kinds[name] for uid, name in asked.items() if name in kinds}
