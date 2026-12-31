"""
Where a per-asset outage rate, its basis and its repair time CAME FROM — the
provenance ledger.

`occurrence.resolve_outage_params` already resolves a rate three ways:
``asset`` (someone typed it on the component), ``carrier_default`` (the NERC
GADS-style class library, which carries its own citation), or ``missing``.
Two of those three explain themselves. The first does not, and it is the one
that matters: a condition-based rate is the whole claim behind
condition-based reliability, and

    lambda = 0.031 because a drone survey found conductor damage on span 14

and

    lambda = 0.031 because someone typed it

are entirely different statements that the model records identically. This
module stores the difference, per project, as ``asset_health.json``.

**It never sets a rate.** The values live where they always did — on the
component columns, written through the ordinary edit paths — and this file
records what was applied, by what method, measured when. The two can
therefore disagree, and `provenance_report` is what makes that visible:
a ledger nobody can contradict is decoration, not provenance.

That split is also the shipped rule for sidecars: the route serves the file
and nothing else, because "the server never mixes foreground network state
with on-disk project state" (see `routers/adequacy_worksheet`). The fusion
happens one layer up, in a caller that knows WHICH network it is looking at.

Scope: one CURRENT record per asset. Inspection history — the same asset
measured every spring for a decade — is a different feature with a different
shape, and pretending a one-row-per-asset file can hold it would produce a
ledger that silently keeps the last write.
"""
from __future__ import annotations

import json
import math
import pathlib
import re

from services.adequacy.assumed_ranges import SOURCE as RANGE_SOURCE
from services.adequacy.occurrence import (
    VALID_BASES,
    _as_float,
    _is_set,
    NOT_A_REPAIR_TIME,
    STORAGES,
    is_entered,
    is_repair_time,
    resolve_outage_params,
)
from services.atomic_io import atomic_write_text

SIDECAR_NAME = "asset_health.json"
SCHEMA = 1
MAX_ENTRIES = 5000
MAX_TEXT_LEN = 2000

# The component frames that carry occurrence columns — the same five
# `validation_service._check_outage_params` walks.
VALID_COMPONENTS = ("generators", "storage_units", "stores", "links", "lines")

# How the number was obtained. `expert_judgement` is on the list ON PURPOSE:
# the alternative to naming it is not rigour, it is people picking whichever
# label looks most defensible. An honest "an engineer's estimate" is worth
# more than a laundered "inspection".
VALID_METHODS = (
    "inspection",          # a survey of the physical asset (drone, walkdown, LiDAR)
    "sensor",              # condition monitoring — DGA, partial discharge, thermal
    "lab_test",            # a sample tested off the asset
    "vendor_datasheet",    # the manufacturer's published figure
    "operating_history",   # this asset's own outage record
    "fleet_statistic",     # a class average narrowed to this asset
    "expert_judgement",    # a person's estimate, named as one
)
VALID_CONFIDENCE = ("low", "medium", "high")

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Relative tolerance for "the ledger still describes the network". Floats make
# a round trip through JSON and a DataFrame; an exact compare would report
# drift on every entry that never changed.
_DRIFT_RTOL = 1e-9


class AssetHealthValidationError(ValueError):
    pass


def _empty() -> dict:
    return {"__schema__": SCHEMA, "version": 0, "entries": []}


def load_asset_health(project_dir: pathlib.Path) -> dict:
    path = project_dir / SIDECAR_NAME
    if not path.exists():
        return _empty()
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(raw, dict) or raw.get("__schema__") != SCHEMA:
        return _empty()
    return {
        "__schema__": SCHEMA,
        "version": int(raw.get("version", 0) or 0),
        "entries": list(raw.get("entries") or []),
    }


def _text(entry: dict, key: str, *, required: bool) -> str | None:
    value = entry.get(key)
    if value is None or value == "":
        if required:
            raise AssetHealthValidationError(f"entry is missing '{key}'")
        return None
    if not isinstance(value, str):
        raise AssetHealthValidationError(f"'{key}' must be a string")
    if len(value) > MAX_TEXT_LEN:
        raise AssetHealthValidationError(
            f"'{key}' exceeds {MAX_TEXT_LEN} characters")
    return value


def _number(entry: dict, key: str) -> float | None:
    value = entry.get(key)
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise AssetHealthValidationError(f"'{key}' must be a number") from exc
    if not math.isfinite(out):
        raise AssetHealthValidationError(f"'{key}' must be finite")
    return out


def _validate_entry(entry: dict) -> dict:
    """
    One normalised entry, or raise.

    Unknown keys are refused, not dropped: a misspelled `mttr_hrs` that
    vanished silently would read as a recorded repair time that was never
    recorded.
    """
    if not isinstance(entry, dict):
        raise AssetHealthValidationError("each entry must be an object")
    known = {"component", "name", "outage_rate_value", "outage_rate_basis",
             "mttr_hours", "method", "source_ref", "measured_at",
             "confidence", "note"}
    extra = set(entry) - known
    if extra:
        raise AssetHealthValidationError(f"unknown keys {sorted(extra)}")

    component = _text(entry, "component", required=True)
    if component not in VALID_COMPONENTS:
        raise AssetHealthValidationError(
            f"component '{component}' carries no outage columns; expected one "
            f"of {', '.join(VALID_COMPONENTS)}")
    name = _text(entry, "name", required=True)

    rate = _number(entry, "outage_rate_value")
    if rate is not None and not (0.0 <= rate < 1.0):
        raise AssetHealthValidationError(
            f"'{name}': outage_rate_value must be in [0, 1) (got {rate})")
    mttr = _number(entry, "mttr_hours")
    if mttr is not None and mttr <= 0:
        raise AssetHealthValidationError(
            f"'{name}': mttr_hours must be positive (got {mttr})")
    if rate is None and mttr is None:
        raise AssetHealthValidationError(
            f"'{name}': an entry must record a rate or an MTTR — provenance "
            "for no number is not provenance")

    basis = _text(entry, "outage_rate_basis", required=False)
    if basis is not None and basis not in VALID_BASES:
        raise AssetHealthValidationError(
            f"'{name}': outage_rate_basis must be one of "
            f"{', '.join(VALID_BASES)} (got '{basis}')")

    method = _text(entry, "method", required=True)
    if method not in VALID_METHODS:
        raise AssetHealthValidationError(
            f"'{name}': method must be one of {', '.join(VALID_METHODS)} "
            f"(got '{method}')")
    # Required, and this is the point of the feature: a condition measurement
    # with no date is not a measurement. A 2019 inspection presented as
    # today's condition is the failure mode this whole ledger exists to stop.
    measured_at = _text(entry, "measured_at", required=True)
    if not _ISO_DATE.match(measured_at):
        raise AssetHealthValidationError(
            f"'{name}': measured_at must be an ISO date (YYYY-MM-DD), got "
            f"'{measured_at}'")

    confidence = _text(entry, "confidence", required=False)
    if confidence is not None and confidence not in VALID_CONFIDENCE:
        raise AssetHealthValidationError(
            f"'{name}': confidence must be one of "
            f"{', '.join(VALID_CONFIDENCE)} (got '{confidence}')")

    return {
        "component": component,
        "name": name,
        "outage_rate_value": rate,
        "outage_rate_basis": basis,
        "mttr_hours": mttr,
        "method": method,
        "source_ref": _text(entry, "source_ref", required=False),
        "measured_at": measured_at,
        "confidence": confidence,
        "note": _text(entry, "note", required=False),
    }


def validate_entries(entries: list) -> list[dict]:
    if not isinstance(entries, list):
        raise AssetHealthValidationError("entries must be a list")
    if len(entries) > MAX_ENTRIES:
        raise AssetHealthValidationError(
            f"too many entries ({len(entries)} > {MAX_ENTRIES})")
    out, seen = [], set()
    for entry in entries:
        normalised = _validate_entry(entry)
        key = (normalised["component"], normalised["name"])
        if key in seen:
            raise AssetHealthValidationError(
                f"duplicate entry for {key[0]}/{key[1]} — this ledger holds "
                "one CURRENT record per asset, so a second row would silently "
                "win and the first would look recorded when it is not")
        seen.add(key)
        out.append(normalised)
    return out


def save_asset_health(project_dir: pathlib.Path, entries: list) -> dict:
    """
    Validate, then replace the ledger whole.

    A rejected save leaves the previous file byte-identical — validation runs
    before the write.
    """
    validated = validate_entries(entries)
    current = load_asset_health(project_dir)
    state = {
        "__schema__": SCHEMA,
        "version": current["version"] + 1,
        "entries": validated,
    }
    atomic_write_text(project_dir / SIDECAR_NAME,
                      json.dumps(state, indent=2, sort_keys=True))
    return state


#: The recorded values and their words, in the order a report names them.
_WORDS = {"outage_rate_value": "outage rate", "outage_rate_basis": "rate basis",
          "mttr_hours": "repair time"}


def _shown(field: str, value) -> str:
    """A value as the user reads it: ``4 %``, ``EFORd``, ``50 h``."""
    if value is None:
        return "none"
    if field == "outage_rate_basis":
        return str(value)
    return f"{100 * value:g} %" if field == "outage_rate_value" else f"{value:g} h"


def _names(fields) -> str:
    """``outage rate, rate basis and repair time``."""
    return _listed(_WORDS[f] for f in fields)


def _listed(words) -> str:
    words = list(words)
    return " and ".join(filter(None, [", ".join(words[:-1]), words[-1]]))


def _sentences(*parts: str | None) -> str:
    return " ".join(p for p in parts if p)


def _same(a, b) -> bool:
    return a == b if isinstance(a, str) else _close(a, b)


def _close(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    return math.isclose(a, b, rel_tol=_DRIFT_RTOL, abs_tol=_DRIFT_RTOL)


def _typed(row, field: str) -> float | str | None:
    """What stands on the asset itself in ``field``; None when nothing does."""
    value = row.get(field)
    if not (is_entered if field == "mttr_hours" else _is_set)(value):
        return None
    return str(value) if field == "outage_rate_basis" else _as_float(value)


def _json_value(value):
    """None for text or infinity in a number field: NaN is not valid JSON."""
    return None if isinstance(value, float) and not math.isfinite(value) else value


def _engine_values(resolved) -> dict:
    """What the engines read for one asset, per recorded field."""
    if str(resolved["source"]) == "missing":
        return dict.fromkeys(_WORDS)
    mttr = _as_float(resolved["mttr_hours"])
    return {
        "outage_rate_value": float(resolved["rate"]),
        "outage_rate_basis": str(resolved["basis"]),
        "mttr_hours": mttr if math.isfinite(mttr) else None,
    }


def _differs_sentence(differs: list[dict]) -> str:
    recorded = _listed(f"{_WORDS[d['field']]} ({_shown(d['field'], d['recorded'])})"
                       for d in differs)
    used = _listed(_shown(d["field"], d["on_network"]) for d in differs)
    verb = "are not the ones" if len(differs) > 1 else "is not the one"
    return f"The recorded {recorded} {verb} the study uses ({used})."


def _unused(component: str, typed: dict, resolved) -> dict[str, str]:
    """``{field: why}`` for the values that stand on the asset and that no
    engine reads. Without a rate of its own the asset runs on the library's
    rate and basis, and on its own repair time only beside a library rate. No
    engine samples outages of a storage: they take its rate as a loss."""
    own_rate = typed["outage_rate_value"] is not None
    out = {}
    for f, value in typed.items():
        if value is None:
            continue
        if f == "mttr_hours" and component in STORAGES:
            out[f] = "storage"
        elif not own_rate and resolved["source"] == RANGE_SOURCE:
            out[f] = "range"
        elif f == "mttr_hours" and not own_rate and not is_repair_time(value):
            out[f] = "no_time"
        elif not own_rate and (f != "mttr_hours" or resolved["mttr_source"] != "asset"):
            out[f] = "no_rate"
    return out


def _unused_sentence(unused: dict[str, str], resolved) -> str:
    missing = resolved["source"] == "missing"
    parts = []
    if no_rate := [f for f, why in unused.items() if why == "no_rate"]:
        several = len(no_rate) > 1
        verb = "are" if several else "is"
        instead = ("the library has none for it either" if missing
                   else f"the library's {_names(no_rate)} {verb} used instead")
        parts.append(
            f"The asset's own {_names(no_rate)} {verb} not used, because the asset has no "
            f"outage rate of its own; {instead}. To use {'them' if several else 'it'}, enter "
            "an outage rate too.")
    if on_range := [f for f, why in unused.items() if why == "range"]:
        several = len(on_range) > 1
        parts.append(
            f"The asset's own {_names(on_range)} {'are' if several else 'is'} not used, because "
            "the asset takes an assumed range, which brings its own. To use "
            f"{'them' if several else 'it'}, enter an outage rate too.")
    if why := unused.get("mttr_hours"):
        if why == "no_time":
            parts.append(
                f"The asset's own repair time is not used, because {NOT_A_REPAIR_TIME}"
                + ("." if missing else "; the library's repair time is used instead."))
        elif why == "storage":
            parts.append("The studies do not use the repair time of a storage, only its outage rate.")
    return _sentences(*parts)


def provenance_report(n, entries: list[dict]) -> dict:
    """
    Reconcile the ledger against a network, value by value: the rate, its
    basis and the repair time.

    Four findings, each a different remedy:

      * ``unsourced``  — the asset carries a value of its own (it overrides
        the carrier library) that no ledger entry records: ``values`` names
        them. This is the finding the module exists for: an unexplained
        override.
      * ``drifted``    — a recorded value is not the one the engines read, so
        one of them is stale: ``differs`` names each with both values.
      * ``orphaned``   — the ledger names an asset the network does not have
        (renamed, deleted, or the wrong project).
      * ``sourced``    — every value recorded, matched and current.

    ``counts`` counts assets per list. Each list holds an asset at most once,
    but an asset can be both drifted and unsourced, so the counts do not add
    up. ``used`` False on an unsourced row: no engine reads those values.

    Pure: reads both sides, writes neither.
    """
    by_key = {(e["component"], e["name"]): e for e in entries}
    sourced, drifted, orphaned, unsourced = [], [], [], []
    matched: set[tuple[str, str]] = set()

    for component in VALID_COMPONENTS:
        df = getattr(n, component, None)
        if df is None or df.empty:
            continue
        try:
            resolved = resolve_outage_params(n, component)
        except Exception:  # noqa: BLE001 — a broken frame is not our finding
            continue
        # A repeated name (a broken import) counts once, by its first row.
        resolved = resolved[~resolved.index.duplicated()]
        for name, row in df[~df.index.duplicated()].iterrows():
            key = (component, str(name))
            asset = {"component": component, "name": str(name)}
            entry = by_key.get(key)
            if entry is not None:
                matched.add(key)
            recorded = {f: (entry or {}).get(f) for f in _WORDS}
            typed = {f: _typed(row, f) for f in _WORDS}
            read = _engine_values(resolved.loc[name])
            unused = _unused(component, typed, resolved.loc[name])
            why_unused = _unused_sentence(unused, resolved.loc[name])

            unrecorded = {f: v for f, v in typed.items()
                          if v is not None and recorded[f] is None}
            if unrecorded:
                unsourced.append({
                    **asset,
                    "outage_rate_value": _json_value(unrecorded.get("outage_rate_value")),
                    "values": {f: _json_value(v) for f, v in unrecorded.items()},
                    "used": not set(unrecorded) <= set(unused),
                    "reason": _sentences(
                        f"There is no recorded source for the asset's own {_names(unrecorded)}.",
                        why_unused),
                })

            differs = [{"field": f, "recorded": recorded[f], "on_network": read[f]}
                       for f in _WORDS
                       if recorded[f] is not None and not _same(recorded[f], read[f])]
            if differs:
                drifted.append({
                    **asset,
                    # The rate alone, as before ``differs``; None: the asset has none.
                    "recorded": recorded["outage_rate_value"],
                    "on_network": (read["outage_rate_value"]
                                   if typed["outage_rate_value"] is not None else None),
                    "differs": differs,
                    "reason": _sentences(
                        _differs_sentence(differs),
                        why_unused),
                })
            elif entry is not None and not unrecorded:
                sourced.append({
                    **asset,
                    "outage_rate_value": entry["outage_rate_value"],
                    "method": entry["method"],
                    "measured_at": entry["measured_at"],
                    "confidence": entry["confidence"],
                    **({"note": why_unused} if unused else {}),
                })

    for key, entry in by_key.items():
        if key in matched:
            continue
        orphaned.append({
            "component": key[0], "name": key[1], "method": entry["method"],
            "reason": "no such asset on this network",
        })

    return {
        "sourced": sourced,
        "unsourced": unsourced,
        "drifted": drifted,
        "orphaned": orphaned,
        "counts": {
            "sourced": len(sourced), "unsourced": len(unsourced),
            "drifted": len(drifted), "orphaned": len(orphaned),
        },
    }
