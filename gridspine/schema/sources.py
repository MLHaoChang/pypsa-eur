# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
Where a value of the campus file comes from (owner decision SOURCE-FLAG-1, engine check E7-07).

A value is as weak as its weakest input. ``result`` and ``project`` are used only where nothing but a unit conversion,
a sum or a share stated in the project comes in. With an assumed factor (a power factor, an efficiency nobody gave, a
typical share) the value is ``calculated``: it then counts as assumed, also when someone later states that factor,
because the value does not move with it.
"""

MEASURED, DATASHEET, ASSUMED = "measured", "datasheet", "assumed"
#: A size the solve chose.
RESULT = "result"
#: Taken from the project's own inputs. Says nothing about where the project has it from.
PROJECT = "project"
#: Worked out with at least one assumed factor.
CALCULATED = "calculated"
#: Entered in the campus file, without a document.
USER = "user"

SOURCES = frozenset({MEASURED, DATASHEET, ASSUMED, RESULT, PROJECT, CALCULATED, USER})
_NOT_ASSUMED = SOURCES - {ASSUMED, CALCULATED}
#: What a draft writes itself. The other words are the user's, and a new draft never overwrites those.
WRITTEN_BY_DRAFT = frozenset({ASSUMED, CALCULATED, RESULT, PROJECT})


def is_assumed(source) -> bool:
    """Whether a value with this source counts as assumed; a missing or unknown word does."""
    return not (isinstance(source, str) and source in _NOT_ASSUMED)


def is_stated(value) -> bool:
    """Whether someone stated this campus value (``{"value", "source"}``), rather than the draft assuming it."""
    return isinstance(value, dict) and not is_assumed(value.get("source"))
