"""Whether the TRGC submission chain is in force for a project (owner decisions GRID-04, GRID-04b).

The 25 deliverables are the SAGC Technical Requirements for Grid Connection chain. They apply when the
project's grid code (``grid_code_setting.resolve``) puts that process in force (the profile's
``process: trgc``: the shipped ``sagc_assumed``, or a published SAGC upload that declares it).

One exception keeps work in progress (GRID-04b): a project that already holds tracker records and has
no grid code set keeps the chain (``basis: "legacy_tracker"``) until the user sets a grid code. Setting
any grid code ends the exception; a TRGC one keeps the chain on as ``"grid_code"``.

Reads stay open whatever this says, and stored records are never deleted: switching away hides them,
switching back shows them again. Writes are refused with ``gc_not_in_force``, checked under the
tracker's lock by ``store.editing`` (GK A G4-7).
"""

from __future__ import annotations

from .store import GridComplianceError, TrackerFile

#: Each note writes TRGC out once, at its first mention (UX 43).
CHAIN = "TRGC (Technical Requirements for Grid Connection) submission chain"

LEGACY_NOTE = (
    "Kept from before the grid code was a project setting. Setting the project's grid code ends this: "
    f"the {CHAIN} stays only under SAGC/TRGC."
)


def in_force(project, tracker: TrackerFile) -> dict:
    """``{applies, basis ("grid_code", "legacy_tracker" or None), grid_code: {id, title, source, missing}, kept, note}`` for ``tracker``'s project.

    ``kept`` is how many deliverables hold records; ``note`` is one plain line saying why the chain is
    or is not shown."""
    from services import grid_code_setting

    code = grid_code_setting.resolve(project)
    kept = len(tracker.deliverables)
    if code["trgc"]:
        basis = "grid_code"
    elif code["source"] != "set" and kept:
        basis = "legacy_tracker"
    else:
        basis = None
    if basis == "grid_code":
        note = f"The project's grid code is {code['title']}, so the {CHAIN} applies."
    elif basis == "legacy_tracker":
        note = LEGACY_NOTE
    elif code["unreadable"]:
        # never read as "none stored": records do not keep the chain while the setting is unreadable
        note = (
            code["unreadable"] + f" Until then the {CHAIN} does not apply."
        )
    elif code["missing"]:
        note = (
            f"The project's grid code {code['id']} is not found, so the {CHAIN} does not "
            "apply. Set the grid code again in Connection."
        )
    else:
        note = (
            f"Grid compliance follows {code['title']}. The {CHAIN} applies only when "
            "SAGC/TRGC is the project's grid code."
        )
    return {
        "applies": basis is not None,
        "basis": basis,
        "grid_code": {k: code[k] for k in ("id", "title", "source", "missing")},
        "kept": kept,
        "note": note,
    }


def require(project, tracker: TrackerFile) -> None:
    """Refuse a write when the chain is not in force (``gc_not_in_force``, 409), naming the grid code."""
    state = in_force(project, tracker)
    if not state["applies"]:
        kept = state["kept"]
        tail = (
            (
                f" The {kept} deliverables recorded are kept and show again under SAGC/TRGC."
                if kept != 1
                else " The 1 deliverable recorded is kept and shows again under SAGC/TRGC."
            )
            if kept
            else ""
        )
        raise GridComplianceError(
            "gc_not_in_force", 409, state["note"] + " Nothing was changed." + tail
        )
