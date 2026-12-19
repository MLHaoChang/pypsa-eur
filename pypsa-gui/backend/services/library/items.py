"""
Library items: tariffs, contracts, connection agreements (Edge Investment Case
P2 WP2.4a).

An item is a JSON payload validated against its kind's model and stored as a
content-hashed file under the org's Library directory:
`<projects_root>/.library/<org_id>/items/<kind>/<name-slug>-<sha16>.json`
(`LibraryItem.path` is NOT NULL). The canonical bytes are
`hashing.library_item_canonical(model)` — sorted-key JSON of the model's
non-default fields; for a CONTRACT, that object with its `type` added (two
contract types can share fields), so a contract's hash is NOT
`library_item_digest(model)` — so a model that later grows an optional field keeps every
stored hash, and preflight can check an inline copy against its ref without a
database (`hashing.library_item_digest`). Rows share `library_items` with the
series (`kind` is part of the unique key); versions, idempotent PUT and the
race rule are the series store's.

Kinds:
  * `tariff` — a `Tariff`;
  * `connection_agreement` — a `ConnectionAgreement` (its `library_ref`, if any,
    is dropped: an item never names itself);
  * `contract` — `{"type": ppa|cfd|dr|lease|eaas|retail, …}` (the WP2.2a
    discriminator) validated against that contract model, unknown keys
    refused, a `library_ref` dropped.

Access control is the caller's (router / `library_acl`); every function is
scoped by an explicit `org_id`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, UTC
from pathlib import Path
from typing import Any, Literal, NamedTuple
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from db.models import LibraryItem
from models import commercial as M
from services.commercial import hashing as H
from services.commercial import stamp_currency as _stamp_currency  # noqa: F401  (registers it)
from services.library.series_store import LibraryRefNotFound, LibraryRefStale
from services.storage_paths import library_file

KINDS = ("tariff", "contract", "connection_agreement")
CONTRACT_TYPES: dict[str, type[BaseModel]] = {
    "ppa": M.PpaContract,
    "cfd": M.CfdContract,
    "dr": M.DrContract,
    "lease": M.LeaseContract,
    "eaas": M.EaasContract,
    "retail": M.RetailContract,
}
_NAME_MAX = 128
_PUT_RETRIES = 5


class ItemMeta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = "user"
    provider: str | None = None
    description: str | None = None
    # Disclosures of how the item was made (P2 WP2.4b-i: the URDB importer's
    # assumptions, e.g. `cyclic_year_set_by_importer`).
    notes: list[str] = []
    # Where the item lives (GS-EU P2d): `org` (stored per organization) or `common`
    # (shipped in-tree, the same for every organization, read-only; `services.library.
    # common`). Unhashed metadata, like the rest of `meta`, so a later promotion never
    # breaks a pin; library-and-live-lookup L6 extends it (`local`, `verification`).
    scope: Literal["org", "common"] = "org"
    licence: str | None = None
    attribution: str | None = None
    source_url: str | None = None
    source_sha256: str | None = None
    # The source cells each value was taken from: {name: {cell, label, value, unit}}.
    source_cells: dict[str, dict[str, Any]] | None = None


class LibraryItemCommonReadonly(ValueError):
    """A shipped (common) item cannot be written, and its name cannot be taken."""


def _default_root() -> Path:
    from settings import get_settings

    return Path(get_settings().projects_root)


def _slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")[:48] or "item"


def _unknown_keys(model: BaseModel, raw: Any, path: str = "") -> list[str]:
    """Keys of `raw` that the validated `model` does not declare, at every
    nesting level (a typo such as `valid_too` must not silently vanish from a
    Library item, WP2.4a review #3)."""
    if not isinstance(raw, dict):
        return []
    fields = type(model).model_fields
    names = set(fields) | {f.alias for f in fields.values() if f.alias}
    out = [f"{path}{k}" for k in raw if k not in names]
    for name, info in fields.items():
        key = info.alias or name
        if key not in raw:
            continue
        value, sub = getattr(model, name), raw[key]
        if isinstance(value, BaseModel):
            out += _unknown_keys(value, sub, f"{path}{key}.")
        elif isinstance(value, list) and isinstance(sub, list):
            for i, (v, r) in enumerate(zip(value, sub)):
                if isinstance(v, BaseModel):
                    out += _unknown_keys(v, r, f"{path}{key}[{i}].")
    return out


def validate_payload(kind: str, payload: Any) -> BaseModel:
    """The payload as its kind's model, or ValueError. Unknown keys are
    refused at every level."""
    model = _validate(kind, payload)
    raw = payload
    if kind == "connection_agreement":
        raw = {k: v for k, v in payload.items() if k != "library_ref"}
    elif kind == "contract":
        raw = {k: v for k, v in payload.items() if k not in ("type", "library_ref")}
    elif kind == "tariff":
        # The read-only key a tariff read adds (gridspine-library-eu 05); the model
        # drops it, with a stamp-read currency that still equals the stamp's.
        raw = {k: v for k, v in payload.items() if k != "currency_source"}
    unknown = _unknown_keys(model, raw)
    if unknown:
        raise ValueError(f"unknown {kind} field(s): {', '.join(sorted(unknown))}")
    return model


def _validate(kind: str, payload: Any) -> BaseModel:
    """The payload as its kind's model, or ValueError with a readable reason."""
    if kind not in KINDS:
        raise ValueError(
            f"unknown Library item kind {kind!r}; one of {', '.join(KINDS)}"
        )
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    try:
        if kind == "tariff":
            return M.Tariff.model_validate(payload)
        if kind == "connection_agreement":
            body = {k: v for k, v in payload.items() if k != "library_ref"}
            return M.ConnectionAgreement.model_validate(body)
        ctype = payload.get("type")
        model = CONTRACT_TYPES.get(ctype) if isinstance(ctype, str) else None
        if model is None:
            raise ValueError(
                f"contract payload needs type, one of {', '.join(CONTRACT_TYPES)}"
            )
        body = {k: v for k, v in payload.items() if k not in ("type", "library_ref")}
        return model.model_validate(body)
    except ValidationError as exc:
        err = exc.errors()[0]
        cause = (err.get("ctx") or {}).get("error")
        if isinstance(cause, M.TariffStampUnreadableError):
            raise TariffStampUnreadable(str(cause)) from exc
        where = ".".join(str(x) for x in err.get("loc", ()))
        raise ValueError(
            f"invalid {kind}: {where + ': ' if where else ''}{err['msg']}"
        ) from exc


def _payload_dict(kind: str, model: BaseModel, raw: dict) -> dict:
    """The stored JSON object: the canonical dump (+ the contract type)."""
    body = json.loads(H.library_item_canonical(model))
    if kind == "contract":
        body = {"type": raw["type"], **body}
    return body


def _canonical_bytes(kind: str, model: BaseModel, raw: dict) -> bytes:
    if kind == "contract":
        # The contract type is part of the content (two types can share fields).
        return json.dumps(
            _payload_dict(kind, model, raw), sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    return H.library_item_canonical(model).encode("utf-8")


def _ref(row: LibraryItem) -> M.LibraryItemRef:
    return M.LibraryItemRef(
        kind=row.kind, id=row.name, version=row.version, hash=row.hash
    )


def _latest_row(
    db: DBSession, org_id: UUID, kind: str, name: str
) -> LibraryItem | None:
    return db.scalars(
        select(LibraryItem)
        .where(
            LibraryItem.org_id == org_id,
            LibraryItem.kind == kind,
            LibraryItem.name == name,
        )
        .order_by(LibraryItem.version.desc())
        .limit(1)
    ).first()


def _write(target: Path, data: bytes, digest: str) -> None:
    """Content-addressed write (unique temp file + os.replace)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        try:
            if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                return
        except OSError:
            pass
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class TariffStampUnreadable(ValueError):
    """A tariff read sent back with its stamp-read currency while its defaults pack
    cannot be read (gridspine-library-eu 05, GK A G5-1): nothing is stored. The route
    answers 422 `tariff_stamp_unreadable`."""

    code = "tariff_stamp_unreadable"


class TariffCurrencyRequired(ValueError):
    """A Library tariff whose currency is neither stated nor implied by its jurisdiction
    (gridspine-library-eu 01, GK B C4). The route answers 422 `tariff_currency_required`,
    the message under `currency`, the field a user can fix."""

    code = "tariff_currency_required"

    def __init__(self, jurisdiction: str):
        # Words: UX (10), 2026-11-06; the second fix returned with the builder's currency
        # input (gridspine-library-eu 02).
        super().__init__(
            f"\u201c{jurisdiction}\u201d names no country, so the tariff's currency is unknown. "
            "Use the country's two-letter code, such as NL, GB or US, or state the currency."
        )


class PreparedItem(NamedTuple):
    """What `put_item` would store: the validated name, meta and canonical bytes."""

    name: str
    meta: ItemMeta
    data: bytes
    digest: str


def prepare_item(
    kind: str, name: str, payload: dict, meta: dict | None = None
) -> PreparedItem:
    """Every check `put_item` makes before it touches storage, and the canonical bytes it
    would store. Pure: the edit card calls it, so it shows exactly what the write stores."""
    name = (name or "").strip()
    if not name or len(name) > _NAME_MAX:
        raise ValueError(f"item name must be 1..{_NAME_MAX} characters")
    from services.library import common

    if common.is_common(kind, name):
        raise LibraryItemCommonReadonly(
            f"{kind} {name!r} is a shipped common Library item and cannot be overwritten; "
            "store your own version under another name"
        )
    model = validate_payload(kind, payload)
    if kind == "tariff" and model.currency is None:
        # A new Library tariff names its currency (owner Q-GS-1): stated, or implied
        # by an ISO jurisdiction. Never guessed, so a project's currency gate can read it.
        raise TariffCurrencyRequired(model.jurisdiction)
    try:
        meta_ok = ItemMeta.model_validate(meta or {})
    except ValidationError as exc:
        raise ValueError(f"invalid item meta: {exc.errors()[0]['msg']}") from exc
    if meta_ok.scope != "org":
        raise ValueError(
            "only shipped items are common; an organization's item has scope 'org'"
        )
    data = _canonical_bytes(kind, model, payload)
    return PreparedItem(name, meta_ok, data, hashlib.sha256(data).hexdigest())


def put_item(
    db: DBSession,
    org_id: UUID,
    kind: str,
    name: str,
    payload: dict,
    meta: dict | None = None,
    *,
    created_by: UUID | None = None,
    root: Path | None = None,
) -> M.LibraryItemRef:
    """Store `payload` as item `name` of `kind`; idempotent on content (the
    series store's race rule: the unique key arbitrates, the loser re-reads)."""
    name, meta_ok, data, digest = prepare_item(kind, name, payload, meta)
    rel = Path("items") / kind / f"{_slug(name)}-{digest[:16]}.json"
    _write(library_file(root or _default_root(), org_id, rel), data, digest)
    meta_json = json.dumps(meta_ok.model_dump(), sort_keys=True)
    for _ in range(_PUT_RETRIES):
        latest = _latest_row(db, org_id, kind, name)
        if latest is not None and latest.hash == digest:
            return _ref(latest)
        row = LibraryItem(
            org_id=org_id,
            kind=kind,
            name=name,
            version=1 if latest is None else latest.version + 1,
            hash=digest,
            path=rel.as_posix(),
            meta_json=meta_json,
            created_by=created_by,
            created_at=datetime.now(UTC),
        )
        ref = _ref(row)
        db.add(row)
        try:
            db.commit()
            return ref
        except IntegrityError:
            db.rollback()
            continue
    raise RuntimeError(f"could not store {kind} {name!r} after {_PUT_RETRIES} attempts")


def latest_ref(
    db: DBSession, org_id: UUID, kind: str, name: str
) -> M.LibraryItemRef | None:
    from services.library import common

    if common.is_common(kind, name):
        return common.ref(kind, name)
    row = _latest_row(db, org_id, kind, name)
    return None if row is None else _ref(row)


def ref_for(
    db: DBSession, org_id: UUID, kind: str, name: str, version: int
) -> M.LibraryItemRef | None:
    from services.library import common

    if common.is_common(kind, name):
        shipped = common.ref(kind, name)
        return shipped if shipped.version == version else None
    row = db.scalars(
        select(LibraryItem).where(
            LibraryItem.org_id == org_id,
            LibraryItem.kind == kind,
            LibraryItem.name == name,
            LibraryItem.version == version,
        )
    ).first()
    return None if row is None else _ref(row)


def payload_bytes(
    db: DBSession,
    org_id: UUID,
    kind: str,
    name: str,
    version: int,
    digest: str,
    *,
    root: Path | None = None,
) -> bytes:
    """The stored bytes of `kind` `name` v`version` in `org_id`'s Library,
    checked against `digest`; refuse any mismatch. Not for a common item."""
    row = db.scalars(
        select(LibraryItem).where(
            LibraryItem.org_id == org_id,
            LibraryItem.kind == kind,
            LibraryItem.name == name,
            LibraryItem.version == version,
        )
    ).first()
    label = f"{kind} '{name}' v{version}"
    if row is None:
        raise LibraryRefNotFound(f"no {label} in this org")
    if digest != row.hash:
        raise LibraryRefStale(f"ref hash for {label} does not match the Library")
    try:
        path = library_file(root or _default_root(), org_id, row.path)
    except ValueError as exc:
        raise LibraryRefStale(
            f"Library path for {label} points outside the org's Library"
        ) from exc
    try:
        data = path.read_bytes()
    except FileNotFoundError as exc:
        raise LibraryRefStale(f"Library file for {label} is missing") from exc
    except OSError as exc:
        raise LibraryRefStale(
            f"Library file for {label} is unreadable ({type(exc).__name__})"
        ) from exc
    if hashlib.sha256(data).hexdigest() != row.hash:
        raise LibraryRefStale(f"Library file for {label} was modified")
    return data


def resolve(
    db: DBSession,
    org_id: UUID,
    ref: M.LibraryItemRef,
    *,
    root: Path | None = None,
    project_dir: Path | None = None,
) -> dict:
    """Exactly the payload `ref` names (a JSON object); refuse any mismatch.

    With `project_dir`, the project's own copy is read after the shipped
    common items and before the org's Library (project-io 03); a copy that
    does not hash to the ref is never read."""
    from services.library import common
    from services.library import project_copies as PC

    if common.is_common(ref.kind, ref.id):
        shipped = common.ref(ref.kind, ref.id)
        label = f"{ref.kind} '{ref.id}' v{ref.version}"
        if ref.version != shipped.version:
            raise LibraryRefNotFound(
                f"no {label}: the shipped common item is v{shipped.version}"
            )
        if ref.hash != shipped.hash:
            raise LibraryRefStale(
                f"ref hash for {label} does not match the shipped common item"
            )
        return common.payload(ref.kind, ref.id)
    modified = False
    if project_dir is not None:
        pin = {"kind": ref.kind, "id": ref.id, "version": ref.version, "hash": ref.hash}
        data, modified = PC.read(project_dir, pin)
        if data is not None:
            return json.loads(data)
    try:
        data = payload_bytes(
            db, org_id, ref.kind, ref.id, ref.version, ref.hash, root=root
        )
    except (LibraryRefNotFound, LibraryRefStale) as exc:
        if modified:
            raise LibraryRefStale(
                f"the project's copy of {ref.kind} '{ref.id}' v{ref.version} "
                f"was modified, and the Library cannot give it ({exc})"
            ) from exc
        raise
    return json.loads(data)


def item_meta(db: DBSession, org_id: UUID, ref: M.LibraryItemRef) -> dict:
    """The stored meta of the version `ref` names ({} when absent)."""
    from services.library import common

    if common.is_common(ref.kind, ref.id):
        return common.meta(ref.kind, ref.id)
    row = db.scalars(
        select(LibraryItem).where(
            LibraryItem.org_id == org_id,
            LibraryItem.kind == ref.kind,
            LibraryItem.name == ref.id,
            LibraryItem.version == ref.version,
        )
    ).first()
    try:
        return json.loads(row.meta_json) if row is not None and row.meta_json else {}
    except (TypeError, ValueError):
        return {}


def list_items(db: DBSession, org_id: UUID, kind: str) -> list[M.LibraryItemRef]:
    """Latest version of every item of `kind` in the org."""
    latest = (
        select(LibraryItem.name, func.max(LibraryItem.version).label("v"))
        .where(LibraryItem.org_id == org_id, LibraryItem.kind == kind)
        .group_by(LibraryItem.name)
        .subquery()
    )
    rows = db.scalars(
        select(LibraryItem)
        .join(
            latest,
            (LibraryItem.name == latest.c.name) & (LibraryItem.version == latest.c.v),
        )
        .where(LibraryItem.org_id == org_id, LibraryItem.kind == kind)
        .order_by(LibraryItem.name)
    ).all()
    from services.library import common

    shipped = [common.ref(kind, name) for name in common.names(kind)]
    return sorted([_ref(r) for r in rows] + shipped, key=lambda r: r.id)
