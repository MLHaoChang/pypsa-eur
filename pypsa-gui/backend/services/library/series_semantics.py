"""
Semantic manifests for Library series (LG-03; GK B (103) plan GO, S1–S8).

A series' numeric hash (`series_store`) certifies its timestamps and values,
nothing else. What the numbers MEAN — currency, unit, price basis, product,
node, interval label, resolution, source timezone and the exact source
revision — is bound by a separate, immutable, versioned manifest that names
the numeric ref it describes `(id, version, hash)`.

Storage. One `LibraryItem` row per semantic version, kind `series_semantics`
(a storage kind: no route, editor or listing reads it; every other Library
query filters on its own kind). `name` is the series id; `version` is the
manifest's own counter per series name; `hash` is `semantic_hash`; `path`
(`semantics/<slug>-<sha16>.json`) holds the canonical bytes. The row's
`meta_json` holds descriptive state (verification, promotion, notes) OUTSIDE
the hash: re-binding the same manifest with new descriptive state returns the
existing version and rewrites nothing (LG-03-03). Any semantic change is a new
version even when the numbers are equal (LG-03-02).

Hash. sha256 of the canonical JSON of the whole manifest (sorted keys, no
whitespace, every field including nulls). `revision` and `field_sources` are
inside the hash on purpose: a provenance change is a new semantic version.
Adding a field later is `schema_version` 2; a schema-1 manifest keeps
verifying against its own stored bytes, which are never re-rendered.

Unit grammar (GK B S4). A money unit is `<ISO 4217 code>/<denominator>`
(`EUR/MWh`, `GBP/MW/h`): its head is three upper-case letters and it must equal
`currency`. Anything else (`share`, `MW`, `ct/kWh`) is not money: its
`currency` is None, and monetary use refuses it as `semantics_incomplete`. A
sub-unit such as `ct/kWh` is never read as EUR. A bare code (`EUR`) is refused.

Old refs. A `PriceSeriesRef` with no `semantics` keeps its exact bytes and
behaviour: `monetary_refusal(None, …)` refuses nothing, and its callers keep
their legacy, unverified reading. A ref that names semantics is resolved and
verified in full, or refused (`SemanticsRefused`), never read numeric-only.

Access control is the caller's; every function here takes an explicit org.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, UTC
from pathlib import Path
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from db.models import LibraryItem
from models.commercial import PriceSeriesRef, SeriesSemanticsRef
from services.storage_paths import library_file

KIND = "series_semantics"
SCHEMA_VERSION = 1
PRODUCTS = (
    "day_ahead",
    "intraday",
    "balancing",
    "imbalance",
    "reserve_capacity",
    "reserve_energy",
    "retail",
    "meter",
    "share",
    "other",
)
_HEX64 = r"^[0-9a-f]{64}$"
_MONEY_UNIT = re.compile(r"^([A-Z]{3})/(\S.*)$")
_RESOLUTION = re.compile(r"^P(?:[1-9]\d*D|T[1-9]\d*[HM])$")
_PUT_RETRIES = 5

#: Every refusal code, in plain words for its message's lead.
CODES = (
    "semantics_missing",
    "semantics_changed",
    "semantics_unreadable",
    "semantics_mismatch",
    "series_missing",
    "semantics_incomplete",
    "currency_mismatch",
    "product_mismatch",
    "copy_modified",
)


class SemanticsRefused(ValueError):
    """A semantic manifest that cannot be trusted or used. `code` is one of
    `CODES`; `message` is plain words naming the series."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class SeriesBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=1, strict=True)
    hash: str = Field(pattern=_HEX64)


class Revision(BaseModel):
    """The exact source edition (C4): its id, edition, the hash of the source
    resource (never its bytes) and the row or cell the values came from."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    source_id: str = Field(min_length=1, max_length=200)
    edition: str = Field(min_length=1, max_length=200)
    resource_sha256: str | None = Field(default=None, pattern=_HEX64)
    locator: str | None = Field(default=None, min_length=1, max_length=500)


_SEMANTIC_FIELDS = (
    "unit",
    "currency",
    "basis",
    "currency_year",
    "product",
    "node",
    "interval_label",
    "resolution",
    "timezone",
    "revision",
)


class SemanticManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    series: SeriesBinding
    unit: str = Field(min_length=1, max_length=64)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    basis: Literal["nominal", "real"] | None = None
    currency_year: int | None = Field(default=None, ge=1900, le=2200, strict=True)
    product: Literal[PRODUCTS]  # type: ignore[valid-type]
    node: str | None = Field(default=None, min_length=1, max_length=128)
    interval_label: Literal["period_start", "period_end"]
    resolution: str
    timezone: str
    revision: Revision
    field_sources: dict[str, str] = {}

    @field_validator("resolution")
    @classmethod
    def _resolution(cls, v: str) -> str:
        if not _RESOLUTION.fullmatch(v):
            raise ValueError(
                "resolution must be an ISO-8601 duration such as PT15M, PT1H or P1D"
            )
        return v

    @field_validator("timezone")
    @classmethod
    def _timezone(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                "timezone must be an IANA zone name such as Europe/Berlin"
            ) from exc
        return v

    @field_validator("field_sources")
    @classmethod
    def _field_sources(cls, v: dict[str, str]) -> dict[str, str]:
        bad = sorted(set(v) - set(_SEMANTIC_FIELDS))
        if bad:
            raise ValueError(f"field_sources names no manifest field: {', '.join(bad)}")
        if any(not s.strip() for s in v.values()):  # pydantic made each a str
            raise ValueError("each field source must be a non-empty locator")
        return v

    @model_validator(mode="after")
    def _money(self) -> SemanticManifest:
        head = unit_currency(self.unit)
        if re.fullmatch(r"[A-Z]{3}", self.unit):
            raise ValueError(
                f"unit \u201c{self.unit}\u201d names a currency but no quantity (e.g. "
                f"{self.unit}/MWh)"
            )
        if head is not None and self.currency != head:
            raise ValueError(
                f"unit \u201c{self.unit}\u201d is priced in {head}; currency must be {head}"
            )
        if head is None and self.currency is not None:
            raise ValueError(
                f"unit \u201c{self.unit}\u201d is not a money unit; currency must be empty"
            )
        if (self.basis == "real") != (self.currency_year is not None):
            raise ValueError(
                "a real price basis needs its currency_year, and only it has one"
            )
        if head is None and self.basis is not None:
            raise ValueError("a price basis applies to a money unit only")
        return self


def unit_currency(unit: str | None) -> str | None:
    """The ISO currency a money unit (`<ISO>/<denominator>`) names, else None."""
    m = _MONEY_UNIT.fullmatch(unit or "")
    return m.group(1) if m else None


def canonical_bytes(manifest: SemanticManifest) -> bytes:
    return json.dumps(
        manifest.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def semantic_hash(manifest: SemanticManifest) -> str:
    return hashlib.sha256(canonical_bytes(manifest)).hexdigest()


def parse(data: bytes) -> SemanticManifest:
    """A manifest from stored bytes; ValueError when they are not exactly one."""
    try:
        m = SemanticManifest.model_validate(json.loads(data))
    except (
        ValidationError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        TypeError,
    ) as exc:
        raise ValueError("not a semantic manifest") from exc
    if canonical_bytes(m) != data:
        raise ValueError("manifest bytes are not canonical")
    return m


# ── monetary use ───────────────────────────────────────────────────────────


def monetary_refusal(
    manifest: SemanticManifest | None, *, currency: str | None, product: str | None
) -> tuple[str, str] | None:
    """`(code, message)` when `manifest` cannot price money in `currency` as
    `product`, else None. No manifest refuses nothing (a legacy ref: its caller
    keeps its unverified reading). Nothing is converted."""
    if manifest is None:
        return None
    name = f"\u201c{manifest.series.id}\u201d v{manifest.series.version}"
    # A stated clash is named first, so a 409 names both currencies even when the
    # record is incomplete in other fields.
    if currency and manifest.currency is not None and manifest.currency != currency:
        return (
            "currency_mismatch",
            f"Series {name} is priced in {manifest.currency}; the project's finance inputs "
            f"are in {currency}. Nothing is converted: use a {currency} series, or change "
            "the project's currency.",
        )
    if product is not None and manifest.product != product:
        return (
            "product_mismatch",
            f"Series {name} is a {manifest.product} price; this use needs {product}.",
        )
    missing = [
        f
        for f, v in (
            ("currency", manifest.currency),
            ("basis", manifest.basis),
            ("node", manifest.node),
            ("revision.resource_sha256", manifest.revision.resource_sha256),
            ("revision.locator", manifest.revision.locator),
        )
        if v is None
    ]
    if missing:
        why = (
            f"its unit \u201c{manifest.unit}\u201d is not a money unit (ISO code/quantity)"
            if manifest.currency is None
            else "it does not state " + ", ".join(missing)
        )
        return (
            "semantics_incomplete",
            f"Series {name} cannot price money: {why}. Bind a complete semantic record.",
        )
    return None


def monetary_refusal_for(
    db: DBSession,
    org_id: UUID,
    ref: PriceSeriesRef,
    *,
    currency: str | None,
    product: str | None,
    root: Path | None = None,
    project_dir: Path | None = None,
) -> tuple[str, str] | None:
    """`monetary_refusal` of `ref`'s verified manifest (resolve refusals raise)."""
    return monetary_refusal(
        resolve(db, org_id, ref, root=root, project_dir=project_dir),
        currency=currency,
        product=product,
    )


# ── store ──────────────────────────────────────────────────────────────────


def _default_root() -> Path:
    from services.library import series_store as S

    return S._default_root()


def _rows(db: DBSession, org_id: UUID, name: str) -> list[LibraryItem]:
    return list(
        db.scalars(
            select(LibraryItem)
            .where(
                LibraryItem.org_id == org_id,
                LibraryItem.kind == KIND,
                LibraryItem.name == name,
            )
            .order_by(LibraryItem.version)
        ).all()
    )


def _label(ref: PriceSeriesRef) -> str:
    return f"\u201c{ref.id}\u201d v{ref.version}"


def _numeric_present(
    db: DBSession, org_id: UUID, ref: PriceSeriesRef, project_dir: Path | None
) -> bool:
    from services.library import project_copies as PC
    from services.library import series_store as S

    if project_dir is not None:
        pin = {"kind": S.KIND, "id": ref.id, "version": ref.version, "hash": ref.hash}
        if PC.read(project_dir, pin)[0] is not None:
            return True
    row = S.ref_for(db, org_id, ref.id, ref.version)
    return row is not None and row.hash == ref.hash


def _descriptive_json(descriptive: dict | None) -> str:
    try:
        return json.dumps(
            {"descriptive": descriptive or {}}, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("descriptive state must be plain JSON") from exc


def bind(
    db: DBSession,
    org_id: UUID,
    ref: PriceSeriesRef,
    fields: dict,
    *,
    descriptive: dict | None = None,
    created_by: UUID | None = None,
    root: Path | None = None,
) -> PriceSeriesRef:
    """Bind `fields` as the semantics of the exact numeric `ref` in `org_id`'s
    Library; return `ref` carrying `semantics`. Idempotent on the manifest's
    bytes: an identical manifest (any version) returns that version, and its
    row and file are not rewritten. ValueError for invalid fields; refused
    (`series_missing`) when the numeric ref is not in the org.

    Concurrency: as `series_store.put_series`, the (org, kind, name, version)
    unique constraint arbitrates; the retry ROLLS BACK `db`."""
    if not isinstance(fields, dict) or {"series", "schema_version"} & fields.keys():
        raise ValueError(
            "the semantic fields must be an object and may not name their "
            "series or schema"
        )
    try:
        manifest = SemanticManifest.model_validate(
            {
                **fields,
                "schema_version": SCHEMA_VERSION,
                "series": {"id": ref.id, "version": ref.version, "hash": ref.hash},
            }
        )
    except ValidationError as exc:
        err = exc.errors()[0]
        where = ".".join(str(p) for p in err.get("loc", ()))
        raise ValueError(f"invalid semantic record: {where}: {err['msg']}") from exc
    meta_json = _descriptive_json(descriptive)
    if not _numeric_present(db, org_id, ref, None):
        raise SemanticsRefused(
            "series_missing",
            (
                f"Series {_label(ref)} with that content is not in this organization's Library, "
                "so no semantic record can be bound to it."
            ),
        )
    data = canonical_bytes(manifest)
    digest = hashlib.sha256(data).hexdigest()
    from services.library import items as I
    from services.library import series_store as S

    rel = Path("semantics") / f"{S._slug(ref.id)}-{digest[:16]}.json"
    I._write(library_file(root or _default_root(), org_id, rel), data, digest)
    for _ in range(_PUT_RETRIES):
        rows = _rows(db, org_id, ref.id)
        same = next((r for r in rows if r.hash == digest), None)
        if same is not None:
            return _with(ref, same)
        row = LibraryItem(
            org_id=org_id,
            kind=KIND,
            name=ref.id,
            version=max((r.version for r in rows), default=0) + 1,
            hash=digest,
            path=rel.as_posix(),
            meta_json=meta_json,
            created_by=created_by,
            created_at=datetime.now(UTC),
        )
        out = _with(ref, row)
        db.add(row)
        try:
            db.commit()
            return out
        except IntegrityError:
            db.rollback()
            continue
    raise RuntimeError(
        f"could not bind semantics for \u201c{ref.id}\u201d after {_PUT_RETRIES} attempts"
    )


def _with(ref: PriceSeriesRef, row: LibraryItem) -> PriceSeriesRef:
    return ref.model_copy(
        update={"semantics": SeriesSemanticsRef(version=row.version, hash=row.hash)}
    )


def bound(
    db: DBSession, org_id: UUID, ref: PriceSeriesRef, *, root: Path | None = None
) -> tuple[PriceSeriesRef, SemanticManifest | None]:
    """For Library display only (GK B T3): `ref` carrying the semantics of the
    NEWEST record in `org_id` bound to exactly its numbers, with that manifest;
    `(ref without semantics, None)` when there is none ("unknown"). The input's
    own `semantics` is ignored, and nothing here rewrites a stored config ref.

    Records are read newest first; one bound to another numeric version is
    skipped. One that cannot be read (missing, changed, malformed) stops the
    search with None: which numbers it described is unknown, so an older
    record is never shown in its place as if it were current."""
    from services.library import items as I

    bare = ref.model_copy(update={"semantics": None})
    key = (ref.id, ref.version, ref.hash)
    for row in reversed(_rows(db, org_id, ref.id)):
        try:
            data = I.payload_bytes(
                db, org_id, KIND, row.name, row.version, row.hash, root=root
            )
            manifest = parse(data)
        except (I.LibraryRefNotFound, I.LibraryRefStale, ValueError, OSError):
            return bare, None
        s = manifest.series
        if (s.id, s.version, s.hash) == key:
            return _with(bare, row), manifest
    return bare, None


def pin_of(ref: PriceSeriesRef) -> dict | None:
    """The bundle pin of `ref`'s semantics, or None."""
    if ref.semantics is None:
        return None
    return {
        "kind": KIND,
        "id": ref.id,
        "version": ref.semantics.version,
        "hash": ref.semantics.hash,
    }


def check_binding(manifest: SemanticManifest, ref: PriceSeriesRef) -> None:
    s = manifest.series
    if (s.id, s.version, s.hash) != (ref.id, ref.version, ref.hash):
        raise SemanticsRefused(
            "semantics_mismatch",
            (
                f"The semantic record pinned for series {_label(ref)} describes "
                f"\u201c{s.id}\u201d v{s.version} with other content; it is not used."
            ),
        )


def resolve(
    db: DBSession,
    org_id: UUID,
    ref: PriceSeriesRef,
    *,
    root: Path | None = None,
    project_dir: Path | None = None,
) -> SemanticManifest | None:
    """The verified manifest `ref.semantics` names, or None for a ref without
    semantics. With `project_dir`, the project's own copy is read first
    (a bundle imported into another org carries it), then the org's Library.
    Refuses (`SemanticsRefused`) a missing, changed, unreadable or mis-bound
    manifest, and one whose numeric series is gone; never falls back to the
    numbers alone."""
    pin = pin_of(ref)
    if pin is None:
        return None
    label = f"for series {_label(ref)}"
    if not _numeric_present(db, org_id, ref, project_dir):
        raise SemanticsRefused(
            "series_missing",
            (
                f"Series {_label(ref)} with that content is not in this organization's Library "
                "or the project, so its semantic record has nothing to describe."
            ),
        )
    data = None
    if project_dir is not None:
        from services.library import project_copies as PC

        data, modified = PC.read(project_dir, pin)
        if modified:
            # The project carries a copy that is not the pinned record: never
            # fall back to a Library row (GK B T4), in this org or another.
            raise SemanticsRefused(
                "copy_modified",
                (
                    f"The project's copy of the semantic record {label} does not match "
                    "its pin and is not used."
                ),
            )
    if data is None:
        data = _library_bytes(db, org_id, pin, label, root)
    try:
        manifest = parse(data)
    except ValueError as exc:
        raise SemanticsRefused(
            "semantics_unreadable", f"The semantic record {label} cannot be read."
        ) from exc
    check_binding(manifest, ref)
    return manifest


def _library_bytes(
    db: DBSession, org_id: UUID, pin: dict, label: str, root: Path | None
) -> bytes:
    from services.library import items as I

    row = db.scalars(
        select(LibraryItem).where(
            LibraryItem.org_id == org_id,
            LibraryItem.kind == KIND,
            LibraryItem.name == pin["id"],
            LibraryItem.version == pin["version"],
        )
    ).first()
    if row is None:
        raise SemanticsRefused(
            "semantics_missing",
            (
                f"The semantic record v{pin['version']} {label} is not in this organization's "
                "Library, so its currency and product cannot be confirmed."
            ),
        )
    if row.hash != pin["hash"]:
        raise SemanticsRefused(
            "semantics_changed",
            (
                f"The semantic record v{pin['version']} {label} no longer has the pinned "
                "content."
            ),
        )
    try:
        return I.payload_bytes(
            db, org_id, KIND, pin["id"], pin["version"], pin["hash"], root=root
        )
    except (I.LibraryRefNotFound, I.LibraryRefStale) as exc:
        raise SemanticsRefused(
            "semantics_unreadable",
            (
                f"The semantic record v{pin['version']} {label} is missing or was modified "
                "in the Library."
            ),
        ) from exc


def well_formed(data: bytes) -> bool:
    try:
        parse(data)
    except ValueError:
        return False
    return True


__all__ = [
    "CODES",
    "KIND",
    "PRODUCTS",
    "SCHEMA_VERSION",
    "SemanticManifest",
    "SemanticsRefused",
    "bind",
    "bound",
    "canonical_bytes",
    "check_binding",
    "monetary_refusal",
    "monetary_refusal_for",
    "parse",
    "pin_of",
    "resolve",
    "semantic_hash",
    "unit_currency",
    "well_formed",
]
