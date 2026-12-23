"""Which data-centre load fields are still the template's value (te 20 S2).

A field is *assumed* when the create body left it to the template
(``dc_load_preset``, or for ``architecture`` the declared default "ac").
Creation stores the list as ``meta["dc_load"]["assumed"]``; a later change of
a field (``dc_load_update``, ``dc_backup.save_backup``) drops it, even to the
same value. The list is server-owned: a create or update body never carries it.

A project made before the list existed has none stored. Its marks are worked
out at read time (``LEGACY_ASSUMED``: each field still equal to the preset,
the critical share also to its former 75 %, and an unset architecture) and never written back.
"""

from __future__ import annotations

#: The fields the DC set-up marks, in display order. ``phases`` is the IT load
#: (every phase row together, UX 36 U3); ``backup.mode`` is the backup choice only.
FIELDS = ("phases", "pue_at_design", "critical_share", "backup.mode", "architecture")
#: The fallback's name, the head of ``assumed_fallback`` when it was used.
LEGACY_ASSUMED = "legacy"
#: The template's critical share before it followed the IT load (E6-04).
LEGACY_CRITICAL_SHARE = 0.75
#: The app corrected this project's critical share once, on opening. Stored beside
#: ``dc_load``, whose block an undo puts back: a share found next to it was kept
#: by a person, and reads as theirs.
CORRECTED_KEY = "critical_bus_corrected_on_opening"


def share_kept_by_a_person(marker: dict) -> bool:
    """The correction on opening was undone (``CORRECTED_KEY``)."""
    spec = (marker.get("dc_load") or {}).get("spec") or {}
    return bool(marker.get(CORRECTED_KEY)) and spec.get("critical_share") is not None


def assumed_fields(raw: dict) -> list[str]:
    """The ``FIELDS`` a create body's ``dc_load`` leaves to the template."""
    out = []
    for field in FIELDS:
        if field == "backup.mode":
            backup = raw.get("backup")
            given = isinstance(backup, dict) and "mode" in backup
        else:
            given = field in raw
        if not given:
            out.append(field)
    return out


def stated_workload(raw) -> list[str]:
    """The workload keys a create body states (DC COH 05a): the read route's
    "user" source for them, recorded as the ``assumed`` list is."""
    keys = ("utilisation", "workload_mix")
    return [k for k in keys if isinstance(raw, dict) and k in raw]


def drop_changed(assumed: list[str], patch: dict) -> list[str]:
    """``assumed`` without the fields ``patch`` sets, whatever their value.
    A ``backup`` patch drops ``backup.mode`` only when it names the mode."""
    changed = {k for k in patch if k != "backup"}
    backup = patch.get("backup")
    if isinstance(backup, dict) and "mode" in backup:
        changed.add("backup.mode")
    return [f for f in assumed if f not in changed]


def _legacy(spec: dict, preset: dict) -> list[str]:
    """The marks of a project with no stored list: each field still equal to
    the preset, and an architecture that was never set."""

    def phases(ps) -> list:
        return [(str(p.get("cod")), float(p.get("it_mw"))) for p in ps or []]

    backup = spec.get("backup") if isinstance(spec.get("backup"), dict) else {}
    same = {
        "phases": phases(spec.get("phases")) == phases(preset.get("phases")),
        "pue_at_design": spec.get("pue_at_design") == preset.get("pue_at_design"),
        "critical_share": spec.get("critical_share")
        in (preset.get("critical_share"), LEGACY_CRITICAL_SHARE),
        "backup.mode": backup.get("mode", "genset") == "genset",
        "architecture": "architecture" not in spec,
    }
    return [f for f in FIELDS if same[f]]


def stored_list(block: dict) -> list[str] | None:
    """The block's stored ``assumed`` list when it is a list of strings, else None
    (none stored, or malformed: the writers then leave it as it is)."""
    stored = block.get("assumed")
    if isinstance(stored, list) and all(isinstance(f, str) for f in stored):
        return stored
    return None


def read_assumed(block: dict, preset: dict) -> tuple[list[str], str | None]:
    """``(assumed fields, why the stored list was not used)`` for a project's
    ``meta["dc_load"]``. The reason is None when the stored list is read as
    is; a missing or malformed list falls back to ``LEGACY_ASSUMED``. A
    same-value change on a project without a list keeps its mark: nothing is
    written back, and its marks follow the values."""
    stored = stored_list(block)
    if "assumed" not in block:
        reason = "no stored list (made before te 20)"
    elif stored is None:
        reason = "stored list is not a list of field names"
    elif unknown := sorted(set(stored) - set(FIELDS)):
        reason = f"stored list names unknown fields: {', '.join(unknown)}"
    else:
        return [f for f in FIELDS if f in stored], None
    try:
        return _legacy(block.get("spec") or {}, preset), reason
    except (TypeError, ValueError, AttributeError):
        return [], reason + "; the stored spec is unreadable too"


def with_assumed(marker: dict, tpl) -> dict:
    """``marker`` (a project's ``eh_template.json``) with ``dc_load.assumed``
    as read, plus ``dc_load.assumed_fallback`` when it was worked out rather
    than read. A copy: the stored marker is never written here."""
    block = marker.get("dc_load")
    if not isinstance(block, dict) or tpl is None:
        return marker
    plan = marker.get("planning")
    try:
        planning = (
            tpl.Planning(tuple(int(y) for y in plan["periods"]), int(plan["end_year"]))
            if isinstance(plan, dict) and plan.get("periods")
            else None
        )
        preset, why = tpl.dc_load_preset(marker.get("id"), planning), None
    except Exception as exc:  # noqa: BLE001 - a read never fails on an odd marker
        preset, why = (
            {},
            f"the template's defaults could not be read ({type(exc).__name__})",
        )
    assumed, reason = read_assumed(block, preset)
    if share_kept_by_a_person(marker):
        assumed = [f for f in assumed if f != "critical_share"]
    if why is not None and reason is not None:
        reason = f"{reason}; {why}"
    out = {k: v for k, v in block.items() if k != "assumed_fallback"}
    out["assumed"] = assumed
    if reason is not None:
        out["assumed_fallback"] = f"{LEGACY_ASSUMED}: {reason}"
    return {**marker, "dc_load": out}
