# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
A grid connection metered by two Links (owner decision OUTAGE-DATA-4).

A site that buys and sells through one breaker has an import Link and an
export Link, and one failure takes both out. This module says which Links are
such a pair, read from the network alone, and holds the words every surface
shows for it. ``sweep.class_b_scan`` takes the two out together and puts a
``connection`` on the failure row:

    ``links``    the import Link, then the export Link
    ``stated``   True when the project says they are one connection
    ``data_of``  only when the two carry different outage data: whose data
                 this row uses. There is a row for each, and each takes both
                 Links out, so a sum over rows counts the connection once
                 (``once_per_connection``).

``connection_notes`` beside it are the sentences a table shows once below it.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The Link column that says which Links are one physical connection: the same
#: text on each. Blank, or no such column: the project does not say.
PHYSICAL_CONNECTION = "physical_connection"


@dataclass(frozen=True)
class Pair:
    """The import and the export Link of one connection."""

    links: tuple[str, str]
    stated: bool

    def other(self, name: str) -> str:
        return self.links[1] if name == self.links[0] else self.links[0]


def _and(names) -> str:
    names = list(names)
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _one_way(n, name: str) -> bool:
    """Whether the Link never flows backwards, by its static bound and its series."""
    if not float(n.links.at[name, "p_min_pu"]) >= 0:
        return False
    series = n.links_t.p_min_pu
    return name not in series.columns or bool((series[name] >= 0).all())


def connections(n) -> tuple[dict[str, Pair], dict[str, str]]:
    """``(pairs, notes)``, each by Link name.

    A Link tagged ``eh_role = grid_import`` and a Link with exactly its buses
    reversed are one connection when the project says so (the same
    ``physical_connection`` text on these two alone), or when it does not say
    and the two are one-way and the only Links between their buses. Links with
    two different texts are different connections. ``pairs`` gives both Links
    of a pair their ``Pair``; ``notes`` gives the Links of a connection that
    cannot be read this way the sentence saying why.
    """
    links = n.links
    pairs: dict[str, Pair] = {}
    notes: dict[str, str] = {}
    if "eh_role" not in links.columns:
        return pairs, notes
    names = [str(x) for x in links.index]
    ends = {x: (str(links.at[x, "bus0"]), str(links.at[x, "bus1"])) for x in names}
    imports = {x for x in names if str(links.at[x, "eh_role"]).strip() == "grid_import"}

    def text(x) -> str:
        value = (
            links.at[x, PHYSICAL_CONNECTION]
            if PHYSICAL_CONNECTION in links.columns
            else None
        )
        return value.strip() if isinstance(value, str) else ""

    for name in names:
        if name not in imports:
            continue
        here, own = ends[name], text(name)
        beside = [
            x
            for x in names
            if x != name
            and ends[x] in (here, here[::-1])
            and not (own and text(x) and text(x) != own)
        ]
        exports = [x for x in beside if ends[x] == here[::-1] and x not in imports]
        if not exports:
            continue
        same = [x for x in beside if own and text(x) == own]
        two_way = [x for x in (name, exports[0]) if not _one_way(n, x)]
        if same and same == exports[:1]:
            found, cause = Pair((name, same[0]), stated=True), ""
        elif same or len(beside) > 1:
            found, cause = None, "there are more than two links between their buses"
        elif two_way:
            found, cause = None, f"{_and(two_way)} can carry power both ways"
        else:
            found, cause = Pair((name, exports[0]), stated=False), ""
        if found:
            pairs.update(dict.fromkeys(found.links, found))
        else:
            notes.update(
                dict.fromkeys(
                    (name, *exports),
                    (
                        f"{_and([name, *exports])} could not be taken out together, because {cause}. Each row "
                        "takes out only its own link, so the loss of the whole connection is not shown."
                    ),
                )
            )
    return pairs, notes


def row_fields(
    name: str, pair: Pair | None, note: str | None, *, data_differ: bool
) -> dict:
    """What a failure row of Link ``name`` says about its connection; empty
    for a Link that is no part of one."""
    if pair is None:
        return {"connection_notes": [note]} if note else {}
    both = _and(pair.links)
    notes = []
    if data_differ:
        notes.append(
            f"{both} are one connection, but their outage data differ. Each row takes both links "
            "out, so do not add the two rows up. Enter the same outage data for both links to get "
            "one row."
        )
    if not pair.stated:
        notes.append(
            f"The project does not say whether {both} are one connection. The ranking takes them as one."
        )
    return {
        "connection": {
            "links": list(pair.links),
            "stated": pair.stated,
            **({"data_of": name} if data_differ else {}),
        },
        **({"connection_notes": notes} if notes else {}),
    }


def _connection(row: dict) -> dict:
    c = row.get("connection")
    return c if isinstance(c, dict) and c.get("links") else {}


def mode_name(row: dict) -> str | None:
    """A failure row's name: its Link, or both Links of its connection."""
    c = _connection(row)
    if not c:
        return row.get("name")
    said = "one connection" if c.get("stated") else "taken as one connection"
    return f"{_and(map(str, c['links']))} ({said})"


def data_of_text(row: dict) -> str:
    """Whose outage data the row uses, when its connection has a row for each."""
    owner = _connection(row).get("data_of")
    return f"with the outage data of {owner}" if owner else ""


def notes_of(rows) -> list[str]:
    """The sentences to show once below a table of ``rows``."""
    return list(
        dict.fromkeys(str(x) for r in rows for x in r.get("connection_notes") or [])
    )


def once_per_connection(rows, value) -> list[dict]:
    """``rows`` with one row per connection, the one of highest ``value(row)``,
    for anything that adds rows up. The order stays."""
    best: dict[tuple, dict] = {}
    for r in rows:
        links = tuple(_connection(r).get("links") or ())
        if links and (links not in best or value(r) > value(best[links])):
            best[links] = r
    return [
        r
        for r in rows
        if not _connection(r) or best[tuple(_connection(r)["links"])] is r
    ]
