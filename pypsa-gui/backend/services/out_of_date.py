"""What a downloaded file says when the run it was made from no longer matches the project (E8-43).

A page marks such a run "Out of date"; the file leaves the app, so it says it itself. One sentence for
every file (`words`); each export puts it where its format has room. A new download route is entered in
`tests/test_exports_say_out_of_date.py`, which fails until it is.
"""

from __future__ import annotations

#: The note's name inside a zip, beside the run's own files.
NOTE_FILE = "OUT_OF_DATE.txt"

DC_GRID_STUDY = "grid study"
INTENT_COMPARISON = "intent comparison"
STUDY = "dynamics study"


def words(run: str, state: str = "stale") -> str | None:
    """The sentence. ``run`` names what to run again, as the app's pages do. It holds for a changed input
    and for a corrected solve alike. ``unknown``: the run cannot be compared with the project. ``None`` for
    any other state: the file says nothing."""
    if state == "unknown":
        return (
            f"Not checked: the app cannot tell whether this file still matches the project. "
            f"Run the {run} again before using it."
        )
    if state != "stale":
        return None
    return (
        f"Out of date: this file is from an earlier {run} that no longer matches the project. "
        f"Run the {run} again before using it."
    )


def note(run: str) -> str:
    """The text of `NOTE_FILE`."""
    return f"{words(run)}\n"
