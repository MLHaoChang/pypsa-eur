# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
Links that are one physical connection (owner decision OUTAGE-DATA-4).

A site that buys and sells through one breaker has an import Link and an
export Link, and one failure takes both out. This module says which Links are
such a connection, read from the network alone, and holds the words every
surface shows for it. ``sweep.class_b_scan`` takes them out together and puts
a ``connection`` on the failure row:

    ``links``    the import Link first, then the others
    ``stated``   True when the project says they are one connection
    ``data_of``  only when the Links carry different outage data: whose data
                 this row uses. There is a row for each data set, and each
                 takes every Link out, so a sum over rows counts the
                 connection once (``once_per_connection``).

``connection_notes`` beside it are the sentences a table shows once below it.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The Link column that says which Links are one physical connection: the same
#: text on each. Blank, or no such column: the project does not say.
PHYSICAL_CONNECTION = "physical_connection"


@dataclass(frozen=True)
class Connection:
    """The Links of one connection. ``blank``: those without a text, when the
    project gives one to the others (never on a ``stated`` connection)."""

    links: tuple[str, ...]
    stated: bool
    blank: tuple[str, ...] = ()


def _and(names) -> str:
    names = list(names)
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _one_way(n, name: str) -> bool:
    """Whether the Link never flows backwards, by its static bound and its series."""
    if not float(n.links.at[name, "p_min_pu"]) >= 0:
        return False
    series = n.links_t.p_min_pu
    return name not in series.columns or bool((series[name] >= 0).all())


def _stated_as(links, name) -> str:
    """The Link's ``physical_connection`` text, "" when it states none."""
    if PHYSICAL_CONNECTION not in links.columns:
        return ""
    value = links.at[name, PHYSICAL_CONNECTION]
    return value.strip() if isinstance(value, str) else ""


def connections(n) -> tuple[dict[str, Connection], dict[str, str]]:
    """``(found, notes)``, each by Link name.

    What the project says goes first: Links between the same two buses with
    the same ``physical_connection`` text are one connection, Links with two
    different texts are not. Where it does not say, a Link tagged ``eh_role =
    grid_import`` and a Link with exactly its buses reversed are taken as one
    when both are one-way and no other Link joins these buses. ``found`` gives
    every Link of a connection its ``Connection``; ``notes`` gives the Links
    that look like one but cannot be read this way the sentence saying why.
    """
    links = n.links
    found: dict[str, Connection] = {}
    notes: dict[str, str] = {}
    names = [str(x) for x in links.index]
    text = {x: _stated_as(links, x) for x in names}
    ends = {x: (str(links.at[x, "bus0"]), str(links.at[x, "bus1"])) for x in names}
    tagged = "eh_role" in links.columns
    imports = [
        x
        for x in names
        if tagged and str(links.at[x, "eh_role"]).strip() == "grid_import"
    ]

    def not_together(members, cause):
        notes.update(
            dict.fromkeys(
                members,
                f"{_and(members)} could not be taken out together, because {cause}. Each row "
                "takes out only its own link, so the loss of the whole connection is not shown.",
            )
        )

    for said in dict.fromkeys(filter(None, text.values())):
        members = sorted(
            (x for x in names if text[x] == said), key=lambda x: x not in imports
        )
        if len(members) < 2:
            continue
        if len({frozenset(ends[x]) for x in members}) > 1:
            not_together(
                members,
                "they have the same “Physical connection” but do not join the same two buses",
            )
        else:
            found.update(
                dict.fromkeys(members, Connection(tuple(members), stated=True))
            )

    # A Link that says nothing beside a stated connection: named, not guessed.
    for together in dict.fromkeys(found.values()):
        here = frozenset(ends[together.links[0]])
        for x in names:
            if x in notes or text[x] or frozenset(ends[x]) != here:
                continue
            if not any(y in imports for y in (x, *together.links)):
                continue
            notes.update(
                dict.fromkeys(
                    (x, *together.links),
                    f"The project does not say whether {x} belongs to the same connection as "
                    f"{_and(together.links)}: {x} has no “Physical connection”. The ranking does "
                    "not take it out with them.",
                )
            )

    for name in imports:
        if name in found or name in notes:
            continue
        here = ends[name]
        beside = [x for x in names if x != name and ends[x] in (here, here[::-1])]
        exports = [
            x
            for x in beside
            if ends[x] == here[::-1]
            and x not in imports
            and not (text[name] and text[x])  # two texts are two connections
        ]
        if not exports:
            continue
        members = (name, *exports)
        two_way = [x for x in members if not _one_way(n, x)]
        if len(beside) > 1:
            not_together(members, "there are more than two links between their buses")
        elif two_way:
            not_together(members, f"{_and(two_way)} can carry power both ways")
        else:
            blank = tuple(x for x in members if not text[x])
            found.update(
                dict.fromkeys(
                    members,
                    Connection(
                        members, stated=False, blank=blank if len(blank) < 2 else ()
                    ),
                )
            )
    return found, notes


def row_fields(
    name: str, connection: Connection | None, note: str | None, *, data_differ: bool
) -> dict:
    """What a failure row of Link ``name`` says about its connection; empty
    for a Link that is no part of one."""
    if connection is None:
        return {"connection_notes": [note]} if note else {}
    together = _and(connection.links)
    notes = [note] if note else []
    if data_differ and len(connection.links) == 2:
        notes.append(
            f"{together} are one connection, but their outage data differ. Each row takes both links "
            "out, so do not add the two rows up. Enter the same outage data for both links to get one row."
        )
    elif data_differ:
        notes.append(
            f"{together} are one connection, but their outage data differ. Each row takes all these links "
            "out, so do not add the rows up. Enter the same outage data for all of them to get one row."
        )
    if not connection.stated:
        why = "".join(f": {x} has no “Physical connection”" for x in connection.blank)
        notes.append(
            f"The project does not say whether {together} are one connection{why}. The ranking takes them as one."
        )
    return {
        "connection": {
            "links": list(connection.links),
            "stated": connection.stated,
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
