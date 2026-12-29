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

import pandas as pd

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
#: Per class whose ratings an importer may assume: the rating, and its marker.
MARKERS = {
    cls: {nom: SOURCE_COLUMN[nom]}
    for cls, nom in (
        ("Line", "s_nom"),
        ("Transformer", "s_nom"),
        ("Generator", "p_nom"),
    )
}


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


def no_rating_problem(
    component_class: str, key: str, value: Any, row: Mapping
) -> str | None:
    """Why a transformer's assumed rating cannot be set to 0 or a blank: its impedance is per unit of the rating, and
    would be lost."""
    if (
        component_class != "Transformer"
        or key != "s_nom"
        or row.get("type")
        or row.get(SOURCE_COLUMN[key]) != ASSUMED
    ):
        return None
    if value is not None and value > 0:
        return None
    return (
        "The rating must be above 0, because the transformer's impedance is per unit of it. Enter the real rating, "
        "or keep the assumed one."
    )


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


def with_the_number(n: Any) -> Any:
    """
    ``n`` for a sheet that a person edits: each marker names the number it is about, "assumed 250.0", so that a rating
    typed over it is not read as assumed (``keep_unchanged``). ``n`` itself when no rating is assumed.
    """
    rows = [
        (cls, nom, column)
        for cls, markers in MARKERS.items()
        for nom, column in markers.items()
        if column in n.static(cls) and (n.static(cls)[column] == ASSUMED).any()
    ]
    if not rows:
        return n
    n = n.copy()
    for cls, nom, column in rows:
        frame = n.static(cls)
        mine = frame[column] == ASSUMED
        frame.loc[mine, column] = [
            f"{ASSUMED} {float(v)}" for v in frame.loc[mine, nom]
        ]
    return n


def _same_number(text: str, value: Any) -> bool:
    """Whether the sheet still holds the number that ``text`` names. A sheet can keep fewer digits than Python."""
    try:
        return math.isclose(float(text), float(value), rel_tol=1e-9)
    except (TypeError, ValueError):
        return False


def _some(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    last = f"{len(names) - 5} more" if len(names) > 5 else names[-1]
    return f"{', '.join(names[:-1][:5])} and {last}"


def keep_unchanged(n: Any) -> list[str]:
    """
    Turn the markers of ``with_the_number`` back: "assumed" where the sheet still has that number, else "file". A bare
    "assumed", as an older export wrote it, does not say which number it is about, so it reads as stated and is named.
    Transformers whose rating changed are named too: their impedance is per unit of it, and a sheet does not say
    whether it was changed as well.
    """
    changed: list[str] = []
    bare: list[str] = []
    for cls, markers in MARKERS.items():
        frame = n.static(cls)
        for nom, column in markers.items():
            if column not in frame:
                continue
            # One kind of value in the column: the network file cannot hold text beside numbers.
            frame[column] = [
                v if isinstance(v, str) else "" if pd.isna(v) else str(v)
                for v in frame[column]
            ]
            for name, text in frame[column].items():
                if text.strip() == ASSUMED:
                    frame.at[name, column] = "file"
                    bare.append(f"{cls.lower()} “{name}”")
                    continue
                if not text.startswith(f"{ASSUMED} "):
                    continue
                same = _same_number(text.removeprefix(ASSUMED), frame.at[name, nom])
                frame.at[name, column] = ASSUMED if same else "file"
                if not same and cls == "Transformer" and not frame.at[name, "type"]:
                    changed.append(f"“{name}”")
    said = []
    if bare:
        one = len(bare) == 1
        said.append(
            f"The sheet marks the {'rating' if one else 'ratings'} of {_some(bare)} as assumed, but does not say "
            "which number was assumed. "
            + (
                "It now counts as a stated rating, so check it."
                if one
                else "They now count as stated ratings, so check them."
            )
        )
    if changed:
        one = len(changed) == 1
        said.append(
            f"The sheet gives {'a rating for transformer' if one else 'ratings for transformers'} {_some(changed)}, "
            f"where the app had assumed {'one. Its' if one else 'them. Their'} x, r, g and b are per unit of the "
            f"rating. Check that they fit the new {'rating' if one else 'ratings'}."
        )
    return said
