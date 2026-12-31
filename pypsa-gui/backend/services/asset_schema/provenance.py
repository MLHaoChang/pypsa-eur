"""
Per-field provenance of asset parameters (uniform asset parameterisation, rule 7).

Stored in `n.meta["asset_params"][class][name][field]`, so it travels with the network through netCDF, undo and
project saves. This module is the only writer: the Expert card and the chat tool stamp a changed field
`customised` (through `network_crud._update_component`), a pack or template stamps what it wrote with `record`,
and the guided ledger (S2) reads `get` and projects it onto its rows. It never keeps a store of its own. Whether a
recorded price is still current is the provenance graph's answer (`services.provenance_graph`), not this module's.

An absent entry means "not recorded", which is not the same as `default` (ADR-0001: unknown is not a value).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

STATUSES = ("default", "customised", "measured")

_KEY = "asset_params"


def _root(n) -> dict:
    meta = n.meta if isinstance(getattr(n, "meta", None), dict) else {}
    if meta is not getattr(n, "meta", None):
        n.meta = meta
    return meta.setdefault(_KEY, {})


def _prune(n, component_class: str, name: str) -> None:
    root = _root(n)
    cls = root.get(component_class)
    if cls is not None and not cls.get(name):
        cls.pop(name, None)
    if cls is not None and not cls:
        root.pop(component_class, None)


def get(n, component_class: str, name: str) -> dict[str, dict[str, Any]]:
    """Every recorded field of one asset, `{field: entry}`; `{}` when nothing is recorded. The network can come from
    a file: a level that is no mapping holds nothing."""
    at = getattr(n, "meta", None)
    for key in (_KEY, component_class, name):
        at = at.get(key) if isinstance(at, dict) else None
    return {k: dict(v) for k, v in at.items() if isinstance(v, dict)} if isinstance(at, dict) else {}


def assumed_fields(n) -> dict[str, dict[str, list[str]]]:
    """The fields holding an Assumed value (a "default" stamp), `{class: {name: [field, …]}}`, for every asset
    still in the network (the canvases' Assumed dot, exp-cat 04c). Only a field with a catalogue entry for its
    class counts, the panel's chip rule (`CatalogueField.stampChip`: entry and an Assumed stamp), so the canvas
    never dots an asset whose panel shows no Assumed chip. Reads only, without the lock: each level is
    snapshotted with `list(...)` before it is walked, garbage entries are skipped, and the meta key is never
    added."""
    from services.asset_schema.catalogue import entries
    from services.asset_schema.schema import CLASS_ATTR

    meta = getattr(n, "meta", None)
    if not isinstance(meta, dict):
        return {}
    root = meta.get(_KEY)
    if not isinstance(root, dict):
        return {}
    catalogued = {(e.scope, e.spec.key) for e in entries()}
    out: dict[str, dict[str, list[str]]] = {}
    for component_class, assets in list(root.items()):
        attr = CLASS_ATTR.get(component_class)
        if attr is None or not isinstance(assets, dict):
            continue
        index = getattr(n, attr).index
        for name, fields in list(assets.items()):
            if not isinstance(fields, dict) or name not in index:
                continue
            assumed = sorted(
                f for f, e in list(fields.items())
                if isinstance(e, dict) and e.get("status") == "default" and (component_class, f) in catalogued
            )
            if assumed:
                out.setdefault(component_class, {})[name] = assumed
    return out


def record(n, component_class: str, name: str, field: str, *, status: str, source: str | None = None,
           source_year: int | None = None, currency_year: int | None = None,
           range: tuple[float, float] | None = None, illustrative: bool = False,
           currency: str | None = None, fallback: str | None = None, region: str | None = None,
           approved_by: str | None = None, approved_at: str | None = None,
           replaces: str | None = None) -> None:
    """Write one field's provenance, replacing what was there. `currency` (the value's ISO
    currency: a regional pack's, or an applied Library reference's) and `fallback`
    (`eu_fallback`: the value came from the EU row) are written only when given, so a
    record from the EU pack is what it always was. So is `region` (the library region the value
    comes from, LIBRARY-REGION-1): a record without one reads as Europe. `approved_by`, `approved_at` and
    `replaces` (a value the user applied from a Library reference, and the source it
    replaced) are likewise kept only when given."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
    entry = {
        "status": status,
        "source": source,
        "source_year": source_year,
        "currency_year": currency_year,
        "range": None if range is None else [float(range[0]), float(range[1])],
        "illustrative": bool(illustrative),
        **({"currency": currency} if currency else {}),
        **({"fallback": fallback} if fallback else {}),
        **({"region": region} if region else {}),
    }
    for key, value in (("approved_by", approved_by), ("approved_at", approved_at), ("replaces", replaces)):
        if value is not None:
            entry[key] = value
    _root(n).setdefault(component_class, {}).setdefault(name, {})[field] = entry


def annotate(n, component_class: str, name: str, field: str, **extra: Any) -> None:
    """Add keys to a field's recorded entry (the typed cost units of a pack row: `capacity_basis`,
    `includes_grid_connection`, `connection_fee_review`). Nothing is recorded for a field that
    `record` has not written; `record` itself replaces the entry, extras included."""
    entry = _root(n).get(component_class, {}).get(name, {}).get(field)
    if entry is not None:
        entry.update(extra)


_DROPPED_ON_EDIT = ("approved_by", "approved_at", "scaled_by", "dc_ac_ratio")


def mark_customised(n, component_class: str, name: str, before: Mapping[str, Any]) -> None:
    """A person changed these fields (``{field: its value until now}``). The source they overrode stays, so the card
    can say what it replaced."""
    asset = _root(n).setdefault(component_class, {}).setdefault(name, {})
    for f in before:
        entry = asset.get(f) or {"source": None, "source_year": None, "currency_year": None, "range": None}
        # A later edit is not the approval of an applied reference: that approval goes, and so
        # does the scale input it was priced with (a typed value has none, TCU-05).
        entry = {k: v for k, v in entry.items() if k not in _DROPPED_ON_EDIT}
        asset[f] = {**entry, "status": "customised", "illustrative": False}
    _prune(n, component_class, name)
    # A rating the person typed is stated, not the importer's assumption (psse-import 05).
    from services import assumed_rating

    assumed_rating.mark_entered(n, component_class, name, before)


def rename(n, component_class: str, old: str, new: str) -> None:
    cls = _root(n).get(component_class)
    if cls and old in cls:
        cls[new] = cls.pop(old)
    _prune(n, component_class, new)


def drop(n, component_class: str, name: str) -> None:
    cls = _root(n).get(component_class)
    if cls is not None:
        cls.pop(name, None)
    _prune(n, component_class, name)
