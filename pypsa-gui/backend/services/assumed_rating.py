"""A rating an importer assumed is not a rating the file stated (psse-import 05).

The PSS/E and DGS readers give an unrated line, or an unbounded external grid, a
finite rating that never binds, and mark the element ``s_nom_source`` /
``p_nom_source`` = "assumed". Results read it as having no stated rating: the
loading % stays, the row is labelled, and it is left out of the overload counts.
Only the exact string "assumed" means assumed; "file", "", NaN and a missing
column all read as stated.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

try:
    from gridspine.ingest.ratings import assumed_rating_mva, total_load_mva
except ImportError:  # a build without gridspine: the same rule, held equal by a test

    def assumed_rating_mva(total_load_mva: float, *kv: float) -> float:
        top = max([float(v) for v in kv if float(v) > 0], default=0.0)
        floors = ((36.0, 50.0), (150.0, 250.0), (300.0, 1000.0), (math.inf, 3000.0))
        floor = 1.0 if top < 1.0 else next(mva for most, mva in floors if top <= most)
        return float(math.ceil(max(10.0 * float(total_load_mva), floor)))

    def total_load_mva(loads: Any) -> float:
        on = loads[loads["active"].astype(bool)]
        return float(((on["p_set"] ** 2 + on["q_set"] ** 2) ** 0.5).sum())


ASSUMED = "assumed"
LABEL = "rating assumed"
# the nominal column a person types, and the marker column that qualifies it
SOURCE_COLUMN = {"s_nom": "s_nom_source", "p_nom": "p_nom_source"}


def is_assumed(row: Any, nom: str = "s_nom") -> bool:
    """True when this row's ``nom`` rating carries the importer's "assumed" marker.

    An extendable element's rating is the solver's ``*_opt``, which no one assumed.
    """
    try:
        if bool(row.get(f"{nom}_extendable", False)):
            return False
        return row.get(SOURCE_COLUMN[nom]) == ASSUMED
    except (AttributeError, KeyError, TypeError):
        return False


def mark_entered(n: Any, component_class: str, name: str, before: Mapping) -> None:
    """
    A person set the fields of ``before`` (``{field: its value until now}``), and the frame holds the new values:
    an assumed ``s_nom`` / ``p_nom`` among them now reads as stated ("file").

    A transformer's impedance is per unit of its rating, so the ones that this edit did not set are put on the new
    one: a typed rating never changes the impedance in ohms that the file gave. A ``type`` brings its own values.
    """
    try:
        frame = n.components[component_class].static
    except (AttributeError, KeyError):
        return
    if name not in frame.index:
        return
    for nom, column in SOURCE_COLUMN.items():
        if (
            nom in before
            and column in frame.columns
            and frame.at[name, column] == ASSUMED
        ):
            frame.at[name, column] = "file"
            if component_class == "Transformer" and not frame.at[name, "type"]:
                old, new = float(before[nom]), float(frame.at[name, nom])
                if min(old, new) > 0 and math.isfinite(new / old):
                    for field, k in (
                        ("r", new / old),
                        ("x", new / old),
                        ("g", old / new),
                        ("b", old / new),
                    ):
                        if field not in before:
                            frame.at[name, field] *= k
