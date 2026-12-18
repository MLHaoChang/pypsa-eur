"""
The user's own grid-readiness limits (DC 03 slice 6): a bundled sidecar,
``grid_readiness_limits.json``, ``{item: {value, source, note, set_by, set_at,
default}}``.

The scorecard (``grid_readiness._Inputs.marking``) reads a limit here first,
then the template's ledger row, then the generic placeholder. The template's
``eh_template.json`` is never written: a set and a clear leave it
byte-identical, so the template's own value is always there to reset to.

Items:

* ``connection_ramp`` (MW/min, > 0) and ``oscillation`` (% of the connection,
  peak-to-peak, in (0, 100]) take ``{value, source, note}``;
* ``fault_level`` takes ``{source, note}`` only: its value lives on the PoC
  bus (``eh_sk_mva``), so a value is refused (``value_lives_on_the_bus``).

The ramp's value lives in the study basis (owner decision DC40C-RAMP (a)): a
set writes the basis's ``poc_ramp`` override (``study_chain.override_criterion``)
and the sidecar keeps the ramp's source and note only; a clear puts the basis
criterion back to its default. ``user_limits`` reads the ramp back from the
basis. A sidecar saved before then holds the ramp's value itself; it is carried
over into the basis (``carry_over_ramp``), never dropped.

``source`` is one of ``SOURCES``; only ``assumed`` leaves the limit to check.
The band of concern (``grid_readiness.OSCILLATION_BAND_HZ``) stays a
constant. Writes are a read-modify-write under one lock per project
directory.
"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import threading
from datetime import datetime, timezone

from services.atomic_io import atomic_write_text

SIDECAR_NAME = "grid_readiness_limits.json"
ITEMS = ("connection_ramp", "oscillation", "fault_level")
SOURCES = ("code", "datasheet", "measured", "assumed")
MAX_NOTE = 500
#: The items whose value lives elsewhere (the PoC bus): source and note only.
SOURCE_ONLY = frozenset({"fault_level"})
#: The items whose value the study basis holds, by criterion (DC40C-RAMP (a)).
IN_BASIS = {"connection_ramp": "poc_ramp"}
#: The basis note of a ramp set with no note of its own (a user choice needs one).
RAMP_NOTE = "set in Connection limits"

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class LimitError(ValueError):
    """A refused limit: ``kind`` is the 422's ``error_kind``."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def _lock(project_dir: pathlib.Path) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(str(pathlib.Path(project_dir).resolve()), threading.Lock())


def _valid_entry(item, entry) -> bool:
    if item not in ITEMS or not isinstance(entry, dict) or entry.get("source") not in SOURCES:
        return False
    if item in IN_BASIS and entry.get("value") is None:
        return True
    return item in SOURCE_ONLY or _valid_value(item, entry.get("value"))


def _valid_value(item: str, v) -> bool:
    """A finite number above 0; the oscillation limit at most 100 %."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    return v > 0 and (item != "oscillation" or v <= 100.0)


def _known(item: str) -> None:
    if item not in ITEMS:
        raise LimitError("unknown_limit_item", f"unknown limit {item!r}; known {list(ITEMS)}")


def load_limits(project_dir) -> dict:
    """The user's limits, ``{item: entry}``; an absent or unreadable file, or
    an entry that does not validate, reads as not set."""
    try:
        raw = json.loads((pathlib.Path(project_dir) / SIDECAR_NAME).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if _valid_entry(k, v)}


def sidecar_hash(project_dir) -> str:
    """A short hash of the sidecar's bytes ("" when absent), for cache keys."""
    try:
        data = (pathlib.Path(project_dir) / SIDECAR_NAME).read_bytes()
    except OSError:
        return ""
    return hashlib.sha256(data).hexdigest()[:16]


def validate(item: str, value, source, note) -> tuple[float | None, str, str]:
    """``(value, source, note)`` as stored, or a ``LimitError``."""
    _known(item)
    if source not in SOURCES:
        raise LimitError("invalid_limit_source", f"source must be one of {list(SOURCES)}")
    note = "" if note is None else str(note)
    if len(note) > MAX_NOTE:
        raise LimitError("note_too_long", f"the note is at most {MAX_NOTE} characters")
    if item in SOURCE_ONLY:
        if value is not None:
            raise LimitError("value_lives_on_the_bus",
                             "the fault level is set on the point-of-connection bus; "
                             "here only its source and note")
        return None, source, note
    if not _valid_value(item, value):
        rng = "in (0, 100] %" if item == "oscillation" else "a finite number above 0 MW/min"
        raise LimitError("invalid_limit_value", f"the {item.replace('_', ' ')} limit must be {rng}")
    return float(value), source, note


def _template_default(project_dir: pathlib.Path, item: str) -> dict | None:
    """The template's own ledger row for ``item`` as ``{value, source}``, or None."""
    from services.template_marker import read_marker
    meta = read_marker(project_dir)
    for row in (meta.get("ledger") or []) if isinstance(meta, dict) else []:
        if isinstance(row, dict) and row.get("item") == item:
            return {"value": row.get("value"), "source": row.get("source")}
    return None


def _write(project_dir: pathlib.Path, state: dict) -> None:
    path = project_dir / SIDECAR_NAME
    if state:
        atomic_write_text(path, json.dumps(state, indent=2, sort_keys=True))
    else:
        path.unlink(missing_ok=True)


def _basis_error(action: str, exc: Exception) -> LimitError:
    return LimitError("ramp_limit_unwritable",
                      f"the ramp limit could not be {action} the study basis ({exc})")


def _basis_failures():
    from services import project_meta, study_chain
    return study_chain.StudyChainStoreError, study_chain.basis.BasisError, project_meta.MetadataBusy


def _write_ramp(project_dir: pathlib.Path, value: float, note: str) -> None:
    """Set the basis's ``poc_ramp`` to ``value``; refused by name, nothing written, when the basis cannot take it."""
    from services import study_chain
    try:
        study_chain.override_criterion(project_dir, IN_BASIS["connection_ramp"], value, note or RAMP_NOTE)
    except _basis_failures() as exc:
        raise _basis_error("saved to", exc) from exc


def set_limit(project_dir, item: str, *, value=None, source=None, note="",
              set_by: str | None = None) -> dict:
    """Validate, then set ``item``; returns the stored entry. The ramp's value
    goes to the study basis first; the sidecar then keeps its source and note."""
    project_dir = pathlib.Path(project_dir)
    value, source, note = validate(item, value, source, note)
    entry = {"value": value, "source": source, "note": note, "set_by": set_by,
             "set_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "default": _template_default(project_dir, item)}
    with _lock(project_dir):
        if item in IN_BASIS:
            _write_ramp(project_dir, value, note)
        state = load_limits(project_dir)
        state[item] = {**entry, "value": None} if item in IN_BASIS else entry
        _write(project_dir, state)
    return entry


def clear_limit(project_dir, item: str) -> bool:
    """Reset ``item`` to the template's value or its fallback; whether one was
    set. The ramp's basis criterion goes back to its default too."""
    _known(item)
    project_dir = pathlib.Path(project_dir)
    with _lock(project_dir):
        overridden = False
        if item in IN_BASIS:
            from services import study_chain
            cid = IN_BASIS[item]
            try:
                overridden = cid in study_chain.study_basis(project_dir)["overridden"]
                study_chain.reset_criterion(project_dir, cid)
            except _basis_failures() as exc:
                raise _basis_error("reset in", exc) from exc
        state = load_limits(project_dir)
        was = state.pop(item, None) is not None or overridden
        _write(project_dir, state)
    return was


def carry_over_ramp(project_dir) -> None:
    """Move a ramp value a sidecar saved before DC40C-RAMP (a) into the study
    basis (R5): the basis takes it as the user's ``poc_ramp`` with its note, and
    the sidecar keeps its source and note only. A basis already at that value
    only loses the sidecar's copy; one holding another value of its own is
    refused by name (``RampConflict``), both kept as they are. The basis's
    compare and write are one metadata write (``study_chain.carry_over_criterion``).
    Idempotent: a sidecar with no ramp value is left untouched."""
    from services import study_chain
    project_dir = pathlib.Path(project_dir)
    with _lock(project_dir):
        state = load_limits(project_dir)
        entry = state.get("connection_ramp")
        if entry is None or entry.get("value") is None:
            return
        value = float(entry["value"])
        try:
            study_chain.carry_over_criterion(project_dir, IN_BASIS["connection_ramp"], value,
                                             entry.get("note") or RAMP_NOTE)
        except study_chain.CriterionConflict as exc:
            raise RampConflict(
                f"the Connection limits hold {value:g} MW/min and the study basis {float(exc.held):g} MW/min; "
                "set the ramp limit once in Connection") from exc
        except _basis_failures() as exc:
            raise LimitError("ramp_limit_unwritable",
                             f"a ramp limit of {value:g} MW/min saved in Connection limits could not be carried "
                             f"into the study basis ({exc})") from exc
        state["connection_ramp"] = {**entry, "value": None}
        _write(project_dir, state)


class RampConflict(LimitError):
    """A sidecar ramp from before DC40C-RAMP (a) and a basis override that differ."""

    def __init__(self, message: str):
        super().__init__("ramp_limit_conflict", message)


def user_limits(project_dir, view: dict) -> dict:
    """``load_limits`` with the ramp as the study basis ``view``
    (``study_chain.study_basis``) holds it: the user's ramp when the basis
    overrides ``poc_ramp`` (its value from the basis, its source and note from
    the sidecar, else ``assumed`` and the basis's note), else none."""
    limits = load_limits(project_dir)
    kept = limits.pop("connection_ramp", None)
    basis, cid = view.get("basis"), IN_BASIS["connection_ramp"]
    if basis is None or cid not in (view.get("overridden") or ()):
        return limits
    crit = basis["criteria"][cid]
    limits["connection_ramp"] = {
        **(kept or {}), "value": float(crit["value"]),
        "source": (kept or {}).get("source", "assumed"),
        "note": kept.get("note", "") if kept is not None else str(crit.get("note") or ""),
    }
    return limits


def current_limits(project_dir) -> tuple[dict, dict]:
    """``(limits, view)``: the user's limits as every reader takes them, a
    pre-basis ramp carried over first (``carry_over_ramp``), then
    ``user_limits`` over the project's study basis ``view``
    (``study_chain.study_basis``, read after the carry-over)."""
    from services import study_chain
    carry_over_ramp(project_dir)
    view = study_chain.study_basis(project_dir)
    return user_limits(project_dir, view), view


def with_user_limits(template: dict | None, project_dir) -> dict | None:
    """The template as the flow reads it: each ledger row the user has set
    takes the user's source (and value), so a confirmed limit leaves the
    to-check items and an assumed one shows the user's value. Carries the
    sidecar's hash, so the flow's readiness key moves with it. The template
    file itself is not touched."""
    if template is None:
        return None
    try:
        limits, _ = current_limits(project_dir)
    except LimitError:
        # A ramp that cannot be carried over (RampConflict) or written: the flow reads the template's
        # row; the scorecard names the problem ("the ramp limit could not be read").
        limits = {k: v for k, v in load_limits(project_dir).items() if k not in IN_BASIS}
    if not limits:
        return template
    ledger = []
    for row in template.get("ledger") or []:
        user = limits.get(row.get("item")) if isinstance(row, dict) else None
        if user is not None:
            row = {**row, "source": user["source"],
                   **({"value": user["value"]} if user.get("value") is not None else {})}
        ledger.append(row)
    # The ramp's value lives in the study basis, so the readiness key moves with it as well as with the sidecar.
    ramp = (limits.get("connection_ramp") or {}).get("value")
    return {**template, "ledger": ledger,
            "user_limits_hash": sidecar_hash(project_dir) + (f":{ramp!r}" if ramp is not None else "")}
