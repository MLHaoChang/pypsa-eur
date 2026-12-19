"""
A project pins the Library versions it references (Edge Investment Case P1 WP1.1c).

Every `PriceSeriesRef` found anywhere in a project's solver config (the
commercial block from WP1.3 on; flex archetype refs later) — and, since P2
WP2.4a, every `LibraryItemRef` (tariffs, contracts, connection agreements) —
is written as `(kind, id, version, hash)` to the `library_refs.json` sidecar
at save. Schema 1 (series only, no `kind`) is still written when every pin is
a series, and still read; schema 2 carries `kind` per pin. The sidecar
is in `routers.projects._BUNDLE_FILES`, so it travels with a bundle export, a
snapshot and a scenario fork.

`check_pins` re-verifies the pins against the org's Library when a project is
opened, imported or activated. A pin that no longer resolves to exactly
the pinned bytes is reported as a `library_ref_stale` issue. Nothing here ever
moves a ref to another version: the config keeps naming what it named. The
solve itself reads the price already materialised on the network at config
time (`links_t["ic_export_price"]`), i.e. the pinned bytes; re-applying the
config re-resolves through `series_store.resolve`, which refuses a mismatch.

Issue reasons:

  * `missing`            no such (id, version) in this org's Library.
  * `changed`            the Library row's hash differs from the pin.
  * `payload_unreadable` the row matches but its file is gone or altered.
  * `unpinned`           the config names a ref the sidecar does not pin.
  * `sidecar_unreadable` the sidecar itself is not valid JSON of this shape.
  * `copy_modified`      the project's own copy (project-io 03) is there but
                         does not hash to the pin; it is never read, and the
                         org's Library is checked instead.
  * `semantics_mismatch` a `series_semantics` pin (LG-03) whose manifest
                         describes a series version or content this project
                         does not pin.

A pin whose project copy hashes to it is good whatever the org's Library holds
(project-io 03: a project carries its pinned bytes in `library/`). A separate
notice, code `library_newer_version`, says the org's Library has a later
version than the pin; it changes nothing (the user re-pins). Another,
`library_copy_only`, says a series is served by its copy alone, so the
metadata its Library row holds (the currency) cannot be read; it is not raised
when every config ref to the series carries a semantic record whose travelled
copy verifies (LG-03), since the currency is then read from that record.

Pure service: imports neither routers nor `solver_service` (plan gate rubric).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.orm import Session as DBSession

from models.commercial import LibraryItemRef, PriceSeriesRef
from services.atomic_io import atomic_write_text
from services.library import project_copies as PC
from services.library import series_store as S

SIDECAR_NAME = "library_refs.json"
SCHEMA = 1  # series only (P1); still written when every pin is a series
SCHEMA_ITEMS = 2  # a `kind` per pin (P2 WP2.4a)
SERIES = "series"
ITEM_KINDS = ("tariff", "contract", "connection_agreement")
#: A series' semantic manifest (LG-03, `series_semantics.KIND`), pinned beside
#: the series pin of every ref that carries `semantics`.
SEMANTICS = "series_semantics"
ISSUE_CODE = "library_ref_stale"
NEWER_CODE = "library_newer_version"
COPY_ONLY_CODE = "library_copy_only"
# Notices, not faults: they never block a run (the flow panel shows warnings).
NOTICE_CODES = (NEWER_CODE, COPY_ONLY_CODE)

_REF_KEYS = frozenset({"id", "version", "hash", "source"})


def collect_refs(obj: Any) -> list[PriceSeriesRef]:
    """Every valid `PriceSeriesRef`-shaped dict nested in `obj`, deduped on
    (id, version, hash), sorted by (id, version)."""
    found: dict[tuple, PriceSeriesRef] = {}

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if _REF_KEYS <= x.keys():
                try:
                    ref = PriceSeriesRef.model_validate(x)
                except ValidationError:
                    ref = None
                if ref is not None:
                    found.setdefault((ref.id, ref.version, ref.hash), ref)
                    return
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)

    walk(obj)
    return sorted(found.values(), key=lambda r: (r.id, r.version, r.hash))


_ITEM_KEYS = frozenset({"kind", "id", "version", "hash"})


def collect_pins(obj: Any) -> list[dict]:
    """Every series ref AND Library item ref nested in `obj`, as pins
    `{kind, id, version, hash}`, deduped, sorted by (kind, id, version, hash)."""
    found: dict[tuple, dict] = {}
    for r in collect_refs(obj):
        found.setdefault((SERIES, r.id, r.version, r.hash), _pin(r))
    for p in _semantic_pins(obj):
        found.setdefault((p["kind"], p["id"], p["version"], p["hash"]), p)

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if _ITEM_KEYS <= x.keys() and x.get("kind") in ITEM_KINDS:
                try:
                    ref = LibraryItemRef.model_validate(
                        {k: x[k] for k in ("kind", "id", "version", "hash")}
                    )
                except ValidationError:
                    ref = None
                if ref is not None:
                    found.setdefault(
                        (ref.kind, ref.id, ref.version, ref.hash), _pin(ref)
                    )
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)

    walk(obj)
    return [found[k] for k in sorted(found)]


def _series_refs(obj: Any) -> list[PriceSeriesRef]:
    """Every valid series ref nested in `obj`, in walk order."""
    out: list[PriceSeriesRef] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            ref = None
            if _REF_KEYS <= x.keys():
                try:
                    ref = PriceSeriesRef.model_validate(x)
                except ValidationError:
                    pass
            if ref is not None:
                out.append(ref)
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)

    walk(obj)
    return out


def _semantic_carriers(obj: Any) -> dict[tuple, set[tuple]]:
    """{semantics pin (id, version, hash): the numeric refs (id, version, hash)
    in `obj` that carry it}. A manifest must describe the ref that names it,
    not merely some series the project pins."""
    from services.library import series_semantics as SS

    out: dict[tuple, set[tuple]] = {}
    for ref in _series_refs(obj):
        p = SS.pin_of(ref)
        if p is not None:
            out.setdefault((p["id"], p["version"], p["hash"]), set()).add(
                (ref.id, ref.version, ref.hash)
            )
    return out


def _series_semantics(obj: Any) -> dict[tuple, set[tuple | None]]:
    """{numeric series (id, version, hash): the semantics pin key of each ref
    in `obj` to it, None for a ref that carries none}."""
    from services.library import series_semantics as SS

    out: dict[tuple, set[tuple | None]] = {}
    for ref in _series_refs(obj):
        p = SS.pin_of(ref)
        out.setdefault((ref.id, ref.version, ref.hash), set()).add(
            None if p is None else (p["id"], p["version"], p["hash"])
        )
    return out


def _semantic_pins(obj: Any) -> list[dict]:
    """The semantics pin of every valid series ref nested in `obj` that names
    `semantics` (LG-03). Two refs to the same numbers with different
    semantics give two pins."""
    return [
        {"kind": SEMANTICS, "id": i, "version": v, "hash": h}
        for i, v, h in _semantic_carriers(obj)
    ]


def _pin(ref: Any) -> dict:
    """A pin dict from a series ref, an item ref or a pin dict (no kind ⇒ series)."""
    if isinstance(ref, LibraryItemRef):
        return {
            "kind": ref.kind,
            "id": ref.id,
            "version": ref.version,
            "hash": ref.hash,
        }
    if isinstance(ref, PriceSeriesRef):
        return {"kind": SERIES, "id": ref.id, "version": ref.version, "hash": ref.hash}
    return {
        "kind": ref.get("kind") or SERIES,
        "id": ref["id"],
        "version": ref["version"],
        "hash": ref["hash"],
    }


def write_pins(project_dir: Path, refs: Iterable[Any]) -> None:
    """Write the sidecar atomically; remove it when there is nothing to pin, so
    a project that dropped its last ref does not keep reporting a stale one."""
    pins = sorted(
        {tuple(_pin(r)[k] for k in ("kind", "id", "version", "hash")) for r in refs}
    )
    target = Path(project_dir) / SIDECAR_NAME
    if not pins:
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        return
    if all(k == SERIES for k, *_ in pins):
        body = json.dumps(
            {
                "schema": SCHEMA,
                "refs": [{"id": i, "version": v, "hash": h} for _k, i, v, h in pins],
            },
            indent=2,
        )
    else:
        body = json.dumps(
            {
                "schema": SCHEMA_ITEMS,
                "refs": [
                    {"kind": k, "id": i, "version": v, "hash": h} for k, i, v, h in pins
                ],
            },
            indent=2,
        )
    # The house writer (`<name>.tmp` + replace): an interrupted write leaves an
    # orphan `storage_reconcile.sweep_tmp` knows how to clean up.
    atomic_write_text(target, body)


def write_copies(
    db: DBSession, org_id: UUID, project_dir: Path, *, root: Path | None = None
) -> list[str]:
    """Copy each pinned payload the project lacks into its `library/` folder
    from `org_id`'s Library (project-io 03; `project_copies.fill`), then
    remove the copies no current pin names (`project_copies.prune`). An
    unreadable sidecar copies and removes nothing. Returns the member names
    written."""
    pins, issues = read_pins(project_dir)
    written = PC.fill(db, org_id, Path(project_dir), pins, root=root)
    # Prune by the same pins an import counts: the sidecar's and the config's
    # refs (GK B3). An unreadable sidecar or config names no pins: prune nothing.
    config_pins = _config_pins(Path(project_dir))
    if not issues and config_pins is not None:
        PC.prune(Path(project_dir), pins + config_pins)
    return written


def _config_pins(project_dir: Path) -> list[dict] | None:
    """The refs `solver_config.json` names, [] without one, None when it is
    unreadable."""
    path = project_dir / "solver_config.json"
    if not path.is_file():
        return []
    try:
        return collect_pins(json.loads(path.read_text()))
    except (OSError, ValueError):
        return None


def _unreadable(label: str, exc: Exception) -> str:
    """A fixed message per refusal class. The issue goes back in the open and
    import responses, so it names the pin, never the exception's own text."""
    if isinstance(exc, S.LibraryRefNotFound):
        return f"Library {label} is not in this organization's Library"
    return (
        f"Library {label} does not match its stored payload (hash mismatch, "
        "or the file is missing or unreadable)"
    )


def _issue(reason: str, pin: dict | None, message: str) -> dict:
    pin = pin or {}
    return {
        "code": ISSUE_CODE,
        "reason": reason,
        "kind": pin.get("kind"),
        "id": pin.get("id"),
        "version": pin.get("version"),
        "hash": pin.get("hash"),
        "message": message,
    }


def _strict_pin(r: Any, schema: int = SCHEMA) -> dict:
    """A pin exactly as written, or ValueError: a hand-edited `2.7` must not
    quietly become version 2 and check a different item."""
    if not isinstance(r, dict):
        raise ValueError("pin is not an object")
    kind = SERIES if schema == SCHEMA else r.get("kind")
    if kind != SERIES and kind != SEMANTICS and kind not in ITEM_KINDS:
        raise ValueError(
            "pin kind must be series, series_semantics or a Library item kind"
        )
    i, v, h = r.get("id"), r.get("version"), r.get("hash")
    if not isinstance(i, str) or not i:
        raise ValueError("pin id must be a non-empty string")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise ValueError("pin version must be an integer >= 1")
    if not isinstance(h, str) or len(h) < 8:
        raise ValueError("pin hash must be a string")
    return {"kind": kind, "id": i, "version": v, "hash": h}


def read_pins(project_dir: Path) -> tuple[list[dict], list[dict]]:
    """(pins, issues). An absent sidecar is no pins and no issue."""
    path = Path(project_dir) / SIDECAR_NAME
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], []
    try:
        data = json.loads(raw)
        refs = data["refs"]
        if data.get("schema") not in (SCHEMA, SCHEMA_ITEMS) or not isinstance(
            refs, list
        ):
            raise ValueError("unexpected shape")
        pins = [_strict_pin(r, data["schema"]) for r in refs]
    except (ValueError, KeyError, TypeError) as exc:
        return [], [
            _issue(
                "sidecar_unreadable",
                None,
                f"{SIDECAR_NAME} is unreadable ({type(exc).__name__}); "
                "the project's Library pins cannot be checked",
            )
        ]
    return pins, []


def check_pins(
    db: DBSession,
    org_id: UUID,
    project_dir: Path | None,
    *,
    config: Any,
    root: Path | None = None,
    copies_dir: Path | None = None,
) -> list[dict]:
    """Issues for every pin (and every config ref) that does not resolve to
    exactly its pinned bytes in `org_id`'s Library. Empty list = all good.

    `project_dir=None` checks the config's refs alone (a resident context,
    whose in-memory config may be ahead of the sidecar on disk); its project
    copies are then read from `copies_dir`. By default the copies are
    `project_dir`'s."""
    pins, issues = read_pins(project_dir) if project_dir is not None else ([], [])
    if project_dir is None:
        pins = collect_pins(config)
    pinned = {(p["kind"], p["id"], p["version"], p["hash"]) for p in pins}
    to_check = list(pins)
    for pin in collect_pins(config):
        key = (pin["kind"], pin["id"], pin["version"], pin["hash"])
        if key in pinned:
            continue
        pinned.add(key)
        to_check.append(pin)
        if not any(i["reason"] == "sidecar_unreadable" for i in issues):
            issues.append(
                _issue(
                    "unpinned",
                    pin,
                    f"the config references {pin['id']!r} v{pin['version']}, "
                    f"which {SIDECAR_NAME} does not pin",
                )
            )
    series_pins = {
        (p["id"], p["version"], p["hash"]) for p in to_check if p["kind"] == SERIES
    }
    carriers = _semantic_carriers(config)
    semantics_of = _series_semantics(config)
    for pin in to_check:
        copies = copies_dir if copies_dir is not None else project_dir
        if pin["kind"] == SEMANTICS:
            key = (pin["id"], pin["version"], pin["hash"])
            issues += _check_semantics_pin(
                db, org_id, pin, copies, carriers.get(key), series_pins, root
            )
            continue
        issues += _newer(db, org_id, pin)
        if copies is not None:
            data, modified = PC.read(copies, pin)
            if data is not None:
                if not _currency_travelled(
                    pin,
                    semantics_of.get((pin["id"], pin["version"], pin["hash"])),
                    copies,
                ):
                    issues += _copy_only(db, org_id, pin)
                continue
            if modified:
                issues.append(
                    _issue(
                        "copy_modified",
                        pin,
                        f"the project's copy of Library {pin['kind']} '{pin['id']}' "
                        f"v{pin['version']} ({PC.member_name(pin)}) does not match its pin "
                        "and is not used",
                    )
                )
        if pin["kind"] != SERIES:
            issues += _check_item_pin(db, org_id, pin, root)
            continue
        label = f"{pin['id']!r} v{pin['version']}"
        current = S.ref_for(db, org_id, pin["id"], pin["version"])
        if current is None:
            issues.append(
                _issue(
                    "missing",
                    pin,
                    f"Library series {label} is not in this organization's Library",
                )
            )
            continue
        if current.hash != pin["hash"]:
            issues.append(
                _issue(
                    "changed",
                    pin,
                    f"Library series {label} no longer has the pinned content",
                )
            )
            continue
        try:
            S.resolve(
                db,
                org_id,
                PriceSeriesRef(
                    id=pin["id"],
                    version=pin["version"],
                    hash=pin["hash"],
                    source=current.source,
                ),
                root=root,
            )
        except (S.LibraryRefStale, S.LibraryRefNotFound) as exc:
            issues.append(
                _issue("payload_unreadable", pin, _unreadable(f"series {label}", exc))
            )
        except Exception as exc:  # noqa: BLE001 — this check must never break an open
            issues.append(
                _issue(
                    "payload_unreadable",
                    pin,
                    f"Library series {label} could not be read ({type(exc).__name__})",
                )
            )
    return issues


def _check_semantics_pin(
    db: DBSession,
    org_id: UUID,
    pin: dict,
    copies: Path | None,
    carried_by: set[tuple] | None,
    series_pins: set[tuple],
    root: Path | None,
) -> list[dict]:
    """The checks for a semantic manifest pin (LG-03, GK B S5). A project copy
    that hashes to the pin is read first, so a bundle imported into another
    org verifies from the manifest it carries; otherwise the org's Library row.
    Either way the manifest must describe, exactly, EVERY config ref that
    carries it (`carried_by`); a sidecar-only pin, one of the series pins."""
    from services.library import series_semantics as SS

    label = f"semantic record v{pin['version']} of series \u201c{pin['id']}\u201d"
    issues: list[dict] = []
    data = None
    if copies is not None:
        data, modified = PC.read(copies, pin)
        if modified:
            # No Library fallback (GK B T4): the copy the project carries is not
            # the pinned record, in this org or another.
            return [
                _issue(
                    "copy_modified",
                    pin,
                    f"the project's copy of the {label} ({PC.member_name(pin)}) "
                    "does not match its pin and is not used",
                )
            ]
    if data is None:
        reasons = {
            "semantics_missing": "missing",
            "semantics_changed": "changed",
            "semantics_unreadable": "payload_unreadable",
        }
        try:
            data = SS._library_bytes(
                db, org_id, pin, f"of series \u201c{pin['id']}\u201d", root
            )
        except SS.SemanticsRefused as exc:
            return issues + [
                _issue(reasons.get(exc.code, "payload_unreadable"), pin, exc.message)
            ]
    try:
        manifest = SS.parse(data)
    except ValueError:
        return issues + [
            _issue("payload_unreadable", pin, f"the {label} cannot be read")
        ]
    s = manifest.series
    bound = (s.id, s.version, s.hash)
    ok = carried_by == {bound} if carried_by else bound in series_pins
    if not ok or s.id != pin["id"]:
        issues.append(
            _issue(
                "semantics_mismatch",
                pin,
                f"the {label} describes series \u201c{s.id}\u201d v{s.version} with "
                "content this project does not pin; it is not used",
            )
        )
    return issues


def _currency_travelled(
    pin: dict, carried: set[tuple | None] | None, copies: Path
) -> bool:
    """True when EVERY config ref to series `pin` carries a semantic record
    whose travelled copy verifies (readable, rehashes to its pin, binds exactly
    this series): its currency is then read from that record, so the
    copy-only notice does not apply (GK B D4). No carrying ref, or any doubt,
    keeps the notice."""
    from services.library import series_semantics as SS

    if not carried or None in carried:
        return False
    key = (pin["id"], pin["version"], pin["hash"])
    for i, v, h in carried:
        data = PC.read(copies, {"kind": SEMANTICS, "id": i, "version": v, "hash": h})[0]
        if data is None:
            return False
        try:
            s = SS.parse(data).series
        except ValueError:
            return False
        if (s.id, s.version, s.hash) != key:
            return False
    return True


def _copy_only(db: DBSession, org_id: UUID, pin: dict) -> list[dict]:
    """The `library_copy_only` notice for a series served by the project's copy
    alone. The copy holds the values, but a series' metadata (its currency)
    lives in the org's Library row, and binding a reserve product priced from
    the series reads it there (GK B3). Read-only."""
    if pin["kind"] != SERIES or S.ref_for(db, org_id, pin["id"], pin["version"]):
        return []
    return [
        {
            **_issue(
                "copy_only",
                pin,
                f"this project carries Library series '{pin['id']}' v{pin['version']}, "
                "but this organization's Library has no entry for it, so its "
                "currency cannot be read: a reserve product priced from it cannot "
                "be bound until the series is added to the Library",
            ),
            "code": COPY_ONLY_CODE,
        }
    ]


def _newer(db: DBSession, org_id: UUID, pin: dict) -> list[dict]:
    """The `library_newer_version` notice when the org's Library has a later
    version of `pin`'s item. Read-only (GK B3 L7)."""
    from services.library import common
    from services.library import items as I

    if pin["kind"] == SERIES:
        latest = S.latest_ref(db, org_id, pin["id"])
    elif common.is_common(pin["kind"], pin["id"]):
        return []
    else:
        latest = I.latest_ref(db, org_id, pin["kind"], pin["id"])
    if latest is None or latest.version <= pin["version"]:
        return []
    return [
        {
            **_issue(
                "newer_in_library",
                pin,
                f"the Library has {pin['kind']} '{pin['id']}' v{latest.version}; "
                f"this project keeps v{pin['version']} until you re-pin it",
            ),
            "code": NEWER_CODE,
            "latest_version": latest.version,
        }
    ]


def _check_item_pin(
    db: DBSession, org_id: UUID, pin: dict, root: Path | None
) -> list[dict]:
    """The series checks for a Library item pin (P2 WP2.4a)."""
    from services.library import items as I

    label = f"{pin['kind']} {pin['id']!r} v{pin['version']}"
    current = I.ref_for(db, org_id, pin["kind"], pin["id"], pin["version"])
    if current is None:
        return [
            _issue(
                "missing", pin, f"Library {label} is not in this organization's Library"
            )
        ]
    if current.hash != pin["hash"]:
        return [
            _issue("changed", pin, f"Library {label} no longer has the pinned content")
        ]
    try:
        I.resolve(db, org_id, current, root=root)
    except (S.LibraryRefStale, S.LibraryRefNotFound) as exc:
        return [_issue("payload_unreadable", pin, _unreadable(label, exc))]
    except Exception as exc:  # noqa: BLE001 — this check must never break an open
        return [
            _issue(
                "payload_unreadable",
                pin,
                f"Library {label} could not be read ({type(exc).__name__})",
            )
        ]
    return []
