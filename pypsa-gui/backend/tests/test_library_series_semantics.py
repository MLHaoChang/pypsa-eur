"""
LG-03: a series' interpretation (currency, product, interval label, revision)
is bound by a separate, versioned semantic manifest, never by its numeric hash.

Acceptance LG-03-01…05 (issue `.scratch/library-gap-implementation/issues/
03-semantic-source-manifest.md`) and GK B (103)'s plan conditions S1–S8.
Written red first: `services.library.series_semantics` did not exist.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid

import numpy as np
import pandas as pd
import pypsa
import pytest
from datetime import UTC


@pytest.fixture()
def db(_auth_db):
    _engine, session_local = _auth_db
    with session_local() as s:
        yield s
        s.rollback()


@pytest.fixture()
def org(seeded_identity):
    return seeded_identity["org_id"]


def _prices():
    idx = pd.date_range("2030-01-01", periods=4, freq="h", tz="UTC")
    return pd.Series([40.0, 55.5, 61.25, 70.0], index=idx, name="p")


def _fields(**kw) -> dict:
    out = {
        "unit": "EUR/MW/h",
        "currency": "EUR",
        "basis": "nominal",
        "product": "reserve_capacity",
        "node": "DE-LU",
        "interval_label": "period_start",
        "resolution": "PT1H",
        "timezone": "Europe/Berlin",
        "revision": {
            "source_id": "TSO-FCR",
            "edition": "2030-01",
            "resource_sha256": "a" * 64,
            "locator": "sheet FCR, rows 2-5",
        },
        "field_sources": {"currency": "sheet FCR, cell B1"},
    }
    out.update(kw)
    return out


def _put(db, org, tmp_path, name="fcr_price", series=None, meta=None):
    from services.library import series_store as S

    return S.put_series(
        db,
        org,
        name,
        _prices() if series is None else series,
        meta or {"source": "user"},
        root=tmp_path,
    )


def _bind(db, org, tmp_path, ref, **kw):
    from services.library import series_semantics as SS

    return SS.bind(db, org, ref, _fields(**kw), root=tmp_path)


def _row(db, org, name, version):
    from db.models import LibraryItem
    from sqlalchemy import select
    from services.library import series_semantics as SS

    return db.scalars(
        select(LibraryItem).where(
            LibraryItem.org_id == org,
            LibraryItem.kind == SS.KIND,
            LibraryItem.name == name,
            LibraryItem.version == version,
        )
    ).one()


def _file(db, org, tmp_path, name, version):
    from services.storage_paths import library_file

    return library_file(tmp_path, org, _row(db, org, name, version).path)


# ── the manifest and its hash (S2, S4) ──────────────────────────────────────


GOLDEN = {
    "schema_version": 1,
    "series": {"id": "s", "version": 1, "hash": "0" * 64},
    **_fields(),
}


def test_the_canonical_bytes_and_hash_of_one_fixed_manifest_are_pinned():
    from services.library import series_semantics as SS

    m = SS.SemanticManifest.model_validate(GOLDEN)
    data = SS.canonical_bytes(m)
    assert data == (
        b'{"basis":"nominal","currency":"EUR","currency_year":null,'
        b'"field_sources":{"currency":"sheet FCR, cell B1"},'
        b'"interval_label":"period_start","node":"DE-LU","product":"reserve_capacity",'
        b'"resolution":"PT1H","revision":{"edition":"2030-01","locator":"sheet FCR, rows 2-5",'
        b'"resource_sha256":"' + b"a" * 64 + b'","source_id":"TSO-FCR"},'
        b'"schema_version":1,"series":{"hash":"'
        + b"0"
        * 64
        + b'","id":"s","version":1},'
        b'"timezone":"Europe/Berlin","unit":"EUR/MW/h"}'
    )
    assert SS.semantic_hash(m) == hashlib.sha256(data).hexdigest()
    assert (
        SS.semantic_hash(m)
        == "b71f086f812883e005cb09182c045619c51b34f7da03f4cbcade82ff30bf7e53"
    )


@pytest.mark.parametrize("field", ["field_sources", "revision"])
def test_provenance_fields_are_inside_the_hash(field):
    from services.library import series_semantics as SS

    base = SS.semantic_hash(SS.SemanticManifest.model_validate(GOLDEN))
    changed = dict(GOLDEN)
    changed[field] = (
        {"currency": "sheet FCR, cell C1"}
        if field == "field_sources"
        else {**GOLDEN["revision"], "edition": "2030-02"}
    )
    assert SS.semantic_hash(SS.SemanticManifest.model_validate(changed)) != base


@pytest.mark.parametrize(
    "bad",
    [
        {"unit": "USD/MWh"},  # head names another currency
        {"unit": "EUR/MWh", "currency": None},  # a money unit needs its currency
        {"unit": "share", "currency": "EUR"},  # a non-money unit has none
        {"unit": "share", "currency": "EUR", "basis": None},
        {"unit": "share", "currency": None, "basis": "nominal"},  # basis is money only
        {"unit": "EUR"},  # a bare code is no unit
        {"unit": "EUR", "currency": None, "basis": None},
        {"unit": ""},
        {"currency": "eur"},
        {"basis": "real"},  # real needs its money year
        {"currency_year": 2025},  # a money year needs real
        {"product": "spot"},
        {"interval_label": "middle"},
        {"resolution": "1h"},
        {"timezone": "Mars/Base"},
        {"timezone": "../../etc/passwd"},
        {"revision": {"source_id": "x", "edition": "1", "resource_sha256": "zz"}},
        {"field_sources": {"verified": "by me"}},  # keys are manifest fields only
        {"field_sources": {"series": "x"}},
        {"field_sources": {"currency": "  "}},
        {"verified": True},  # descriptive state never enters
        {"promoted": "2030"},
    ],
)
def test_a_bad_manifest_is_refused(bad):
    from pydantic import ValidationError
    from services.library import series_semantics as SS

    with pytest.raises(ValidationError):
        SS.SemanticManifest.model_validate({**GOLDEN, **bad})


@pytest.mark.parametrize(
    "unit, currency, code",
    [
        ("USD/MWh", "EUR", None),  # refused at validation (test above)
        ("ct/kWh", None, "semantics_incomplete"),
        ("share", None, "semantics_incomplete"),
        ("EUR/MWh", "EUR", None),
    ],
)
def test_monetary_use_reads_the_unit_grammar(unit, currency, code):
    """S4: `<ISO>/<denominator>` is money; a sub-unit such as ct/kWh is never EUR."""
    from pydantic import ValidationError
    from services.library import series_semantics as SS

    try:
        m = SS.SemanticManifest.model_validate(
            {
                **GOLDEN,
                "unit": unit,
                "currency": currency,
                "basis": "nominal" if currency else None,
            }
        )
    except ValidationError:
        assert (unit, currency) == ("USD/MWh", "EUR")
        return
    got = SS.monetary_refusal(m, currency="EUR", product="reserve_capacity")
    assert (got[0] if got else None) == code
    if code:  # the refusal never reads the sub-unit as EUR
        assert unit in got[1] and "priced in EUR" not in got[1]


def test_the_money_unit_grammar_is_pinned():
    from services.library import series_semantics as SS

    assert [
        SS.unit_currency(u)
        for u in (
            "EUR/MWh",
            "GBP/MW/h",
            "ct/kWh",
            "share",
            "MW",
            "EUR",
            "eur/MWh",
            "USD/",
            None,
        )
    ] == ["EUR", "GBP", None, None, None, None, None, None, None]


@pytest.mark.parametrize(
    "drop", ["currency", "basis", "node", "resource_sha256", "locator"]
)
def test_an_incomplete_manifest_is_refused_for_monetary_use(drop):
    from services.library import series_semantics as SS

    raw = {**GOLDEN, "revision": dict(GOLDEN["revision"])}
    if drop in ("resource_sha256", "locator"):
        raw["revision"][drop] = None
    elif drop == "currency":
        raw.update(unit="share", currency=None, basis=None)
    else:
        raw[drop] = None
    code, message = SS.monetary_refusal(
        SS.SemanticManifest.model_validate(raw),
        currency="EUR",
        product="reserve_capacity",
    )
    assert code == "semantics_incomplete" and message


def test_an_incomplete_manifest_in_another_currency_names_the_clash_first():
    from services.library import series_semantics as SS

    raw = {**GOLDEN, "unit": "USD/MW/h", "currency": "USD", "node": None}
    m = SS.SemanticManifest.model_validate(raw)
    code, message = SS.monetary_refusal(m, currency="EUR", product="reserve_capacity")
    assert code == "currency_mismatch" and "USD" in message and "EUR" in message
    code, _ = SS.monetary_refusal(m, currency="USD", product="day_ahead")
    assert code == "product_mismatch"
    assert (
        SS.monetary_refusal(m, currency="USD", product="reserve_capacity")[0]
        == "semantics_incomplete"
    )
    for got in (
        SS.monetary_refusal(m, currency=c, product=p)
        for c, p in (("EUR", None), ("USD", "day_ahead"), ("USD", None))
    ):
        assert got[0] in SS.CODES


def test_the_semantics_kind_is_one_name_everywhere():
    from services.library import bundle_pins as P
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    assert P.SEMANTICS == SS.KIND == "series_semantics"
    assert PC._SUFFIX[SS.KIND] == ".json"


def test_no_manifest_refuses_nothing_and_a_complete_one_passes():
    from services.library import series_semantics as SS

    assert SS.monetary_refusal(None, currency="EUR", product="reserve_capacity") is None
    m = SS.SemanticManifest.model_validate(GOLDEN)
    assert SS.monetary_refusal(m, currency="EUR", product="reserve_capacity") is None
    assert SS.monetary_refusal(m, currency=None, product=None) is None


# ── LG-03-01: an old numeric ref keeps its bytes, hash and behaviour ─────────


def test_lg_03_01_a_ref_without_semantics_dumps_as_on_master(db, org, tmp_path):
    from models import commercial as M
    from services.commercial import hashing as H
    from services.library import bundle_pins as P

    ref = _put(db, org, tmp_path)
    master = {
        "id": "fcr_price",
        "version": 1,
        "hash": ref.hash,
        "source": "user",
        "vintage_year": None,
        "provider": None,
    }
    assert ref.model_dump(mode="json") == master
    assert ref.model_dump() == master
    assert json.loads(ref.model_dump_json()) == master
    assert M.PriceSeriesRef.model_validate(master) == ref
    assert H.FIELDS_AFTER_V1[("PriceSeriesRef", "semantics")] is None
    cfg = M.CommercialConfig(
        poc_link="import", export_link="export", export_price_ref=ref
    )
    for v in (1, 2):
        assert "semantics" not in json.dumps(H.canonical(cfg, version=v))
    (tmp_path / "proj").mkdir()
    P.write_pins(tmp_path / "proj", [ref])
    side = json.loads((tmp_path / "proj" / P.SIDECAR_NAME).read_text())
    assert side == {
        "schema": 1,
        "refs": [{"id": "fcr_price", "version": 1, "hash": ref.hash}],
    }
    assert (
        P.check_pins(
            db,
            org,
            tmp_path / "proj",
            config={"commercial": cfg.model_dump(mode="json")},
            root=tmp_path,
        )
        == []
    )


def test_lg_03_01_a_legacy_reserve_price_keeps_the_unit_path_unverified(
    db, org, tmp_path
):
    from services.commercial import binding as B

    ref = _put(db, org, tmp_path, meta={"source": "u", "unit": "GBP/MW/h"})
    n, cfg = _net(), _cfg(ref)
    with pytest.raises(B.BindingRefusal) as exc:
        _bind_commercial(db, org, tmp_path, n, cfg, currency="EUR")
    assert exc.value.code == "currency_mismatch"
    _bind_commercial(db, org, tmp_path, n, cfg, currency="GBP")


# ── LG-03-02: same numbers, different semantics ─────────────────────────────


def test_lg_03_02_same_numbers_in_eur_and_usd_differ_only_in_semantics(
    db, org, tmp_path
):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    again = _put(db, org, tmp_path, meta={"source": "user", "unit": "USD/MWh"})
    assert (again.version, again.hash) == (ref.version, ref.hash)
    eur = _bind(db, org, tmp_path, ref)
    usd = _bind(db, org, tmp_path, ref, unit="USD/MW/h", currency="USD")
    assert eur.hash == usd.hash == ref.hash
    assert (eur.semantics.version, usd.semantics.version) == (1, 2)
    assert eur.semantics.hash != usd.semantics.hash
    assert SS.resolve(db, org, usd, root=tmp_path).currency == "USD"
    assert (
        SS.monetary_refusal(
            SS.resolve(db, org, usd, root=tmp_path),
            currency="EUR",
            product="reserve_capacity",
        )[0]
        == "currency_mismatch"
    )


def test_lg_03_02_a_day_ahead_manifest_cannot_price_a_reserve_product(
    db, org, tmp_path
):
    from services.commercial import binding as B

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path), product="day_ahead")
    with pytest.raises(B.BindingRefusal) as exc:
        _bind_commercial(db, org, tmp_path, _net(), _cfg(ref), currency="EUR")
    assert (exc.value.status, exc.value.code) == (409, "product_mismatch")
    assert "fcr_price" in exc.value.message and "day_ahead" in exc.value.message


def test_lg_03_02_a_usd_manifest_is_refused_in_an_eur_project_through_the_binding(
    db, org, tmp_path
):
    """S6/S8: the real binding entry; the 409 names the series and both currencies.
    The descriptive unit (EUR) is not what decides: the bound manifest is."""
    from services.commercial import binding as B

    ref = _put(db, org, tmp_path, meta={"source": "u", "unit": "EUR/MW/h"})
    usd = _bind(db, org, tmp_path, ref, unit="USD/MW/h", currency="USD")
    with pytest.raises(B.BindingRefusal) as exc:
        _bind_commercial(db, org, tmp_path, _net(), _cfg(usd), currency="EUR")
    assert (exc.value.status, exc.value.code) == (409, "currency_mismatch")
    assert all(w in exc.value.message for w in ("fcr_price", "USD", "EUR"))
    n = _net()
    _bind_commercial(db, org, tmp_path, n, _cfg(usd), currency="USD")
    assert n.meta["ic_reserve_price_currency"] == {"fcr": "USD"}


def test_a_bound_ref_with_no_semantics_reader_is_refused_not_unchecked(
    db, org, tmp_path
):
    from services.commercial import binding as B

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    with pytest.raises(B.BindingRefusal) as exc:
        B.bind_commercial(
            _net(),
            _cfg(ref),
            project_dir=None,
            resolve_ref=lambda r: _flat(),
            currency=None,
            series_meta=lambda r: {},
        )
    assert (exc.value.status, exc.value.code) == (409, "semantics_unverified")


def test_the_context_binding_passes_the_semantics_reader(monkeypatch):
    from services.commercial import binding as B

    seen = {}
    monkeypatch.setattr(B, "bind_commercial", lambda *a, **kw: seen.update(kw))
    monkeypatch.setattr(B, "context_series_semantics", lambda ctx, user=None: "reader")

    class Ctx:
        storage_dir = None
        network = None
        mutation_lock = None
        org_id = None

    B.bind_commercial_on_context(Ctx(), None, in_flight=lambda c: False)
    assert seen["series_semantics"] == "reader"


def test_a_semantics_refusal_in_the_context_reader_is_a_409(monkeypatch):
    from services.commercial import binding as B
    from services.library import series_semantics as SS

    def refuse(*a, **kw):
        raise SS.SemanticsRefused("semantics_missing", "gone")

    monkeypatch.setattr(SS, "resolve", refuse)
    monkeypatch.setattr(
        B, "_in_org", lambda ctx, user, read: lambda ref: read(None, None, ref)
    )

    class Ctx:
        storage_dir = None

    with pytest.raises(B.BindingRefusal) as exc:
        B.context_series_semantics(Ctx())(object())
    assert (exc.value.status, exc.value.code, exc.value.message) == (
        409,
        "semantics_missing",
        "gone",
    )


# ── LG-03-03: descriptive state never rewrites a hash ───────────────────────


def test_lg_03_03_descriptive_changes_rewrite_no_hash(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path, meta={"source": "user", "description": "v1"})
    again = _put(db, org, tmp_path, meta={"source": "user", "description": "verified"})
    assert again.hash == ref.hash and again.version == 1
    first = SS.bind(
        db, org, ref, _fields(), descriptive={"verification": "pending"}, root=tmp_path
    )
    path = _file(db, org, tmp_path, "fcr_price", 1)
    before = (
        path.read_bytes(),
        path.stat().st_mtime_ns,
        _row(db, org, "fcr_price", 1).meta_json,
    )
    os.utime(path, ns=(1, 1))
    second = SS.bind(
        db,
        org,
        ref,
        _fields(),
        descriptive={"verification": "verified", "promoted": True},
        root=tmp_path,
    )
    assert second.semantics == first.semantics
    assert path.read_bytes() == before[0] and path.stat().st_mtime_ns == 1
    assert _row(db, org, "fcr_price", 1).meta_json == before[2]
    assert SS.resolve(db, org, second, root=tmp_path) == SS.resolve(
        db, org, first, root=tmp_path
    )


def test_lg_03_03_descriptive_state_cannot_enter_the_manifest(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    for extra in (
        {"verified": True},
        {"series": {"id": "x", "version": 9, "hash": "0" * 64}},
        {"schema_version": 1},
    ):
        with pytest.raises(ValueError):
            SS.bind(db, org, ref, {**_fields(), **extra}, root=tmp_path)
    with pytest.raises(ValueError):
        SS.bind(db, org, ref, _fields(), descriptive={"x": float("nan")}, root=tmp_path)
    with pytest.raises(ValueError, match="may not name"):
        SS.bind(db, org, ref, list(_fields().items()), root=tmp_path)


def test_a_semantic_change_is_a_new_version_and_a_return_finds_the_old_one(
    db, org, tmp_path
):
    ref = _put(db, org, tmp_path)
    a = _bind(db, org, tmp_path, ref)
    b = _bind(db, org, tmp_path, ref, node="NL")
    c = _bind(db, org, tmp_path, ref)
    assert (a.semantics.version, b.semantics.version, c.semantics.version) == (1, 2, 1)


def test_concurrent_binds_of_different_semantics_get_consecutive_versions(
    _auth_db, org, tmp_path
):
    """S7: two real sessions against the unique constraint."""
    from services.library import series_semantics as SS

    _engine, session_local = _auth_db
    with session_local() as a, session_local() as b:
        ref = _put(b, org, tmp_path, name="race")
        real = SS._rows
        seen = {"a": 0}

        def stale_once(db_, o, n):
            if db_ is a and seen["a"] == 0:
                seen["a"] += 1
                return []
            return real(db_, o, n)

        rb = SS.bind(b, org, ref, _fields(), root=tmp_path)
        SS._rows = stale_once
        try:
            ra = SS.bind(a, org, ref, _fields(node="NL"), root=tmp_path)
        finally:
            SS._rows = real
    assert (rb.semantics.version, ra.semantics.version) == (1, 2)


def test_concurrent_binds_of_the_same_semantics_share_one_version(
    _auth_db, org, tmp_path
):
    from services.library import series_semantics as SS

    _engine, session_local = _auth_db
    with session_local() as a, session_local() as b:
        ref = _put(b, org, tmp_path, name="race_same")
        real = SS._rows
        seen = {"a": 0}

        def stale_once(db_, o, n):
            if db_ is a and seen["a"] == 0:
                seen["a"] += 1
                return []
            return real(db_, o, n)

        rb = SS.bind(b, org, ref, _fields(), root=tmp_path)
        SS._rows = stale_once
        try:
            ra = SS.bind(a, org, ref, _fields(), root=tmp_path)
        finally:
            SS._rows = real
    assert ra.semantics == rb.semantics and ra.semantics.version == 1


# ── LG-03-04: tampered, missing or foreign manifests fail safely ────────────


def _refused(db, org, ref, tmp_path, code, **kw):
    from services.library import series_semantics as SS

    with pytest.raises(SS.SemanticsRefused) as exc:
        SS.resolve(db, org, ref, root=tmp_path, **kw)
    assert exc.value.code == code and exc.value.code in SS.CODES and exc.value.message
    assert (
        "Traceback" not in exc.value.message and str(tmp_path) not in exc.value.message
    )
    return exc.value


def test_lg_03_04_tampered_file_bytes_are_refused(db, org, tmp_path):
    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    path = _file(db, org, tmp_path, "fcr_price", 1)
    path.write_bytes(path.read_bytes().replace(b'"EUR"', b'"USD"'))
    exc = _refused(db, org, ref, tmp_path, "semantics_unreadable")
    assert "missing or was modified" in exc.message
    path.unlink()
    exc = _refused(db, org, ref, tmp_path, "semantics_unreadable")
    assert "missing or was modified" in exc.message


def test_lg_03_04_stored_bytes_that_hash_right_but_are_no_manifest_are_refused(
    db, org, tmp_path
):
    """Row, file and ref agree on a hash, but the bytes are not a manifest."""
    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    path = _file(db, org, tmp_path, "fcr_price", 1)
    junk = b'{"not": "a manifest"}'
    path.write_bytes(junk)
    digest = hashlib.sha256(junk).hexdigest()
    _row(db, org, "fcr_price", 1).hash = digest
    db.commit()
    forged = ref.model_copy(
        update={"semantics": ref.semantics.model_copy(update={"hash": digest})}
    )
    exc = _refused(db, org, forged, tmp_path, "semantics_unreadable")
    assert "cannot be read" in exc.message


def test_lg_03_04_an_edited_row_hash_is_refused(db, org, tmp_path):
    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    _row(db, org, "fcr_price", 1).hash = "f" * 64
    db.commit()
    _refused(db, org, ref, tmp_path, "semantics_changed")


def test_lg_03_04_a_manifest_bound_to_another_version_is_refused(db, org, tmp_path):
    from services.library import series_semantics as SS

    v1 = _put(db, org, tmp_path)
    v2 = _put(db, org, tmp_path, series=_prices() + 1.0)
    assert v2.version == 2
    bound_v1 = _bind(db, org, tmp_path, v1)
    crossed = v2.model_copy(update={"semantics": bound_v1.semantics})
    _refused(db, org, crossed, tmp_path, "semantics_mismatch")
    with pytest.raises(SS.SemanticsRefused):
        SS.monetary_refusal_for(
            db, org, crossed, currency="EUR", product="reserve_capacity", root=tmp_path
        )


def test_lg_03_04_another_orgs_manifest_and_a_missing_row_read_missing(
    db, org, tmp_path
):
    from db.models import Organization
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    other = Organization(
        id=uuid.uuid4(), name=f"other-org-{uuid.uuid4()}", created_at=_now()
    )
    db.add(other)
    db.commit()
    _put(db, other.id, tmp_path)  # the same numbers exist there, no manifest
    _refused(db, other.id, ref, tmp_path, "semantics_missing")
    gone = ref.model_copy(
        update={"semantics": ref.semantics.model_copy(update={"version": 7})}
    )
    _refused(db, org, gone, tmp_path, "semantics_missing")
    assert (
        SS.resolve(db, org, ref.model_copy(update={"semantics": None}), root=tmp_path)
        is None
    )


def test_lg_03_04_a_bad_numeric_ref_is_refused_at_bind(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    for bad in (
        ref.model_copy(update={"hash": "e" * 64}),
        ref.model_copy(update={"version": 5}),
    ):
        with pytest.raises(SS.SemanticsRefused) as exc:
            SS.bind(db, org, bad, _fields(), root=tmp_path)
        assert exc.value.code == "series_missing"


# ── S1: kind isolation, and a deleted series ────────────────────────────────


def test_s1_semantics_rows_are_invisible_to_every_other_library_reader(
    db, org, tmp_path
):
    from services.library import items as I
    from services.library import series_store as S

    ref = _put(db, org, tmp_path)
    _bind(db, org, tmp_path, ref, node="NL")
    _bind(db, org, tmp_path, ref)  # semantics v2 > series v1
    assert [(r.id, r.version) for r in S.list_series(db, org)] == [("fcr_price", 1)]
    assert S.latest_ref(db, org, "fcr_price").version == 1
    assert S.ref_for(db, org, "fcr_price", 2) is None
    for kind in ("tariff", "contract", "connection_agreement"):
        assert "fcr_price" not in {r.id for r in I.list_items(db, org, kind)}
        assert I.latest_ref(db, org, kind, "fcr_price") is None
    assert S.series_meta(db, org, ref) == {
        "source": "user",
        "vintage_year": None,
        "provider": None,
        "description": None,
        "settlement": None,
        "unit": None,
        "source_unit": None,
        "label": None,
        "notes": [],
    }


def test_s1_export_series_puts_no_semantics(db, org, tmp_path):
    from services.library import export_series as E
    from services.library import series_semantics as SS

    idx = pd.date_range("2030-01-01", periods=4, freq="h")
    ref = E.put_flat_export_series(db, org, "flat", 50.0, snapshots=idx, root=tmp_path)
    assert ref.semantics is None and SS._rows(db, org, "flat") == []


def test_s1_deleting_a_series_leaves_its_semantics_orphaned_and_unreachable(
    db, org, tmp_path
):
    from services.library import series_store as S

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    path = _file(db, org, tmp_path, "fcr_price", 1)
    out = S.delete_series(db, org, "fcr_price", project_dirs=[], root=tmp_path)
    assert out.deleted_versions == 1
    assert _row(db, org, "fcr_price", 1) is not None and path.is_file()  # orphaned
    _refused(db, org, ref, tmp_path, "series_missing")


# ── S3: a bound ref changes every fingerprint that covers the price ref ─────


def test_s3_an_eur_to_usd_manifest_changes_the_config_fingerprints(db, org, tmp_path):
    from models import commercial as M
    from services.commercial import hashing as H
    from services.finance import investment_case_runner as R

    ref = _put(db, org, tmp_path)
    eur = _bind(db, org, tmp_path, ref)
    usd = _bind(db, org, tmp_path, ref, unit="USD/MW/h", currency="USD")
    cfgs = [
        M.CommercialConfig(poc_link="import", export_link="export", export_price_ref=r)
        for r in (ref, eur, usd)
    ]
    for v in (1, 2):
        assert len({H.digest(c, version=v) for c in cfgs}) == 3
    digests = {
        R.assumptions_digest(
            finance=None, commercial=c.model_dump(mode="json"), dispatch=None, packs={}
        )[0]
        for c in cfgs
    }
    assert len(digests) == 3


# ── LG-03-05 and S5: bundles carry the manifest, across orgs too ────────────


def _project(tmp_path, refs, name="proj"):
    from models import commercial as M
    from services.library import bundle_pins as P

    proj = tmp_path / name
    proj.mkdir()
    cfg = M.CommercialConfig(
        poc_link="import",
        reserve_products=[
            {
                "id": f"p{i}",
                "kind": "fast_symmetric",
                "direction": "symmetric",
                "sustain_h": 0.5,
                "capacity_price": r.model_dump(mode="json"),
            }
            for i, r in enumerate(refs)
        ],
    )
    config = {"commercial": cfg.model_dump(mode="json")}
    (proj / "solver_config.json").write_text(json.dumps(config))
    P.write_pins(proj, P.collect_pins(config))
    return proj, config


def _members(proj):
    return {
        p.relative_to(proj).as_posix(): p.read_bytes()
        for p in sorted(proj.rglob("*"))
        if p.is_file()
    }


def test_lg_03_05_a_bundle_round_trips_twice_with_both_identities(db, org, tmp_path):
    from services.library import bundle_pins as P
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    pins = P.read_pins(proj)[0]
    assert pins == [
        {"kind": "series", "id": "fcr_price", "version": 1, "hash": ref.hash},
        {"kind": SS.KIND, "id": "fcr_price", "version": 1, "hash": ref.semantics.hash},
    ]
    assert json.loads((proj / P.SIDECAR_NAME).read_text())["schema"] == P.SCHEMA_ITEMS
    written = P.write_copies(db, org, proj, root=tmp_path)
    assert sorted(written) == sorted(PC.member_name(p) for p in pins)
    assert PC.member_name(pins[1]) == f"library/{SS.KIND}/{ref.semantics.hash}.json"
    first = _members(proj)
    assert P.check_pins(db, org, proj, config=config, root=tmp_path) == []
    # export → import → export: byte-identical, both pins verify again
    for i in (1, 2):
        copy = tmp_path / f"import{i}"
        copy.mkdir()
        for rel, data in first.items():
            (copy / rel).parent.mkdir(parents=True, exist_ok=True)
            (copy / rel).write_bytes(data)
        assert P.write_copies(db, org, copy, root=tmp_path) == []
        assert _members(copy) == first
        assert P.check_pins(db, org, copy, config=config, root=tmp_path) == []
    assert SS.resolve(db, org, ref, root=tmp_path, project_dir=proj).currency == "EUR"
    # restricted source bytes never travel: only their hash and locator
    travelled = first[PC.member_name(pins[1])]
    assert json.loads(travelled)["revision"]["resource_sha256"] == "a" * 64


def test_s5_a_travelled_manifest_verifies_in_another_org(db, org, tmp_path):
    from db.models import Organization
    from services.library import bundle_pins as P
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    P.write_copies(db, org, proj, root=tmp_path)
    other = Organization(
        id=uuid.uuid4(), name=f"importer-{uuid.uuid4()}", created_at=_now()
    )
    db.add(other)
    db.commit()
    issues = P.check_pins(db, other.id, proj, config=config, root=tmp_path)
    # the travelled manifest verifies, so the copy-only notice is dropped (PR2 D4)
    assert issues == [], issues
    assert (
        SS.resolve(db, other.id, ref, root=tmp_path, project_dir=proj).currency == "EUR"
    )
    _refused(db, other.id, ref, tmp_path, "series_missing")  # not without the copies


@pytest.mark.parametrize("how", ["bytes", "rebound"])
def test_s5_a_tampered_travelled_manifest_never_passes(db, org, tmp_path, how):
    from db.models import Organization
    from services.library import bundle_pins as P
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    P.write_copies(db, org, proj, root=tmp_path)
    sem_pin = P.read_pins(proj)[0][1]
    member = proj / PC.member_name(sem_pin)
    other = Organization(
        id=uuid.uuid4(), name=f"importer2-{uuid.uuid4()}", created_at=_now()
    )
    db.add(other)
    db.commit()
    if how == "bytes":
        member.write_bytes(member.read_bytes().replace(b'"EUR"', b'"USD"'))
        want = {"copy_modified", "missing"}
    else:
        # a well-formed manifest bound to other numbers, under its own hash and pin
        m = SS.SemanticManifest.model_validate(json.loads(member.read_bytes()))
        bad = m.model_copy(
            update={"series": m.series.model_copy(update={"hash": "c" * 64})}
        )
        data = SS.canonical_bytes(bad)
        digest = hashlib.sha256(data).hexdigest()
        member.unlink()
        (member.parent / f"{digest}.json").write_bytes(data)
        forged = ref.model_copy(
            update={"semantics": ref.semantics.model_copy(update={"hash": digest})}
        )
        proj2, config = _project(tmp_path, [forged], name="proj2")
        for rel, b in _members(proj).items():
            if rel.startswith("library/"):
                (proj2 / rel).parent.mkdir(parents=True, exist_ok=True)
                (proj2 / rel).write_bytes(b)
        proj, ref = proj2, forged
        want = {"semantics_mismatch"}
    reasons = {
        i["reason"]
        for i in P.check_pins(db, other.id, proj, config=config, root=tmp_path)
    }
    assert reasons & want and reasons
    with pytest.raises(SS.SemanticsRefused):
        SS.resolve(db, other.id, ref, root=tmp_path, project_dir=proj)


def test_a_manifest_of_another_pinned_version_does_not_pass_for_this_ref(
    db, org, tmp_path
):
    """S5: the manifest must describe the ref that carries it, not merely some
    series version the project also pins (v1 ref carrying v2's manifest)."""
    from services.library import bundle_pins as P

    v1 = _put(db, org, tmp_path)
    v2 = _bind(db, org, tmp_path, _put(db, org, tmp_path, series=_prices() + 1.0))
    crossed = v1.model_copy(update={"semantics": v2.semantics})
    proj, config = _project(tmp_path, [crossed, v2])
    issues = P.check_pins(db, org, proj, config=config, root=tmp_path)
    assert [
        (i["reason"], i["kind"]) for i in issues if i.get("code") not in P.NOTICE_CODES
    ] == [("semantics_mismatch", "series_semantics")]
    proj2, config2 = _project(tmp_path, [v1, v2], name="ok")
    assert [
        i
        for i in P.check_pins(db, org, proj2, config=config2, root=tmp_path)
        if i.get("code") not in P.NOTICE_CODES
    ] == []


def test_a_semantics_pin_without_its_series_pin_is_a_mismatch(db, org, tmp_path):
    from services.library import bundle_pins as P
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj = tmp_path / "lonely"
    proj.mkdir()
    (proj / P.SIDECAR_NAME).write_text(
        json.dumps(
            {
                "schema": 2,
                "refs": [
                    {
                        "kind": SS.KIND,
                        "id": "fcr_price",
                        "version": 1,
                        "hash": ref.semantics.hash,
                    }
                ],
            }
        )
    )
    issues = P.check_pins(db, org, proj, config={}, root=tmp_path)
    assert [i["reason"] for i in issues] == ["semantics_mismatch"]


@pytest.mark.parametrize(
    "break_it, reason",
    [("row_hash", "changed"), ("file", "payload_unreadable"), ("row", "missing")],
)
def test_check_pins_reports_a_broken_library_manifest(
    db, org, tmp_path, break_it, reason
):
    from services.library import bundle_pins as P

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    if break_it == "row_hash":
        _row(db, org, "fcr_price", 1).hash = "f" * 64
    elif break_it == "file":
        _file(db, org, tmp_path, "fcr_price", 1).write_bytes(b"{}")
    else:
        db.delete(_row(db, org, "fcr_price", 1))
    db.commit()
    issues = P.check_pins(db, org, proj, config=config, root=tmp_path)
    assert [(i["reason"], i["kind"]) for i in issues] == [(reason, "series_semantics")]


def test_a_copy_that_is_not_a_manifest_is_not_well_formed(tmp_path):
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    data = b'{"unit":"EUR/MWh"}'
    pin = {
        "kind": SS.KIND,
        "id": "x",
        "version": 1,
        "hash": hashlib.sha256(data).hexdigest(),
    }
    assert PC.write(tmp_path, pin, data)
    assert PC.read(tmp_path, pin) == (None, True)
    good = SS.canonical_bytes(SS.SemanticManifest.model_validate(GOLDEN))
    pin = {**pin, "hash": hashlib.sha256(good).hexdigest()}
    assert PC.write(tmp_path, pin, good) and PC.read(tmp_path, pin) == (good, False)


# ── helpers for the binding entry (S8) ──────────────────────────────────────


def _net() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=4, freq="h"))
    n.add("Bus", "grid")
    n.add("Bus", "site")
    n.add("Generator", "supply", bus="grid", p_nom=100.0)
    n.add("Link", "import", bus0="grid", bus1="site", p_nom=50.0)
    n.add("Load", "dc", bus="site", p_set=1.0)
    return n


def _now():
    from datetime import datetime

    return datetime.now(UTC)


def _flat():
    return pd.Series(
        np.full(4, 10.0), index=pd.date_range("2030-01-01", periods=4, freq="h")
    )


def _cfg(ref):
    from models import commercial as M

    return M.CommercialConfig(
        poc_link="import",
        reserve_products=[
            {
                "id": "fcr",
                "kind": "fast_symmetric",
                "direction": "symmetric",
                "sustain_h": 0.5,
                "capacity_price": ref.model_dump(mode="json"),
            }
        ],
    )


def _bind_commercial(db, org, tmp_path, n, cfg, *, currency):
    from services.commercial import binding as B
    from services.library import series_semantics as SS
    from services.library import series_store as S

    return B.bind_commercial(
        n,
        cfg,
        project_dir=None,
        resolve_ref=lambda r: _flat(),
        currency=currency,
        series_meta=lambda r: S.series_meta(db, org, r),
        series_semantics=lambda r: SS.resolve(db, org, r, root=tmp_path),
    )


def test_valid_but_non_canonical_bytes_are_not_a_manifest(tmp_path):
    """A copy that parses but is not the canonical rendering (re-indented) has a
    different hash from what was bound; it is refused, never re-rendered."""
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    pretty = json.dumps(GOLDEN, indent=2, sort_keys=True).encode()
    with pytest.raises(ValueError, match="canonical"):
        SS.parse(pretty)
    assert (
        SS.parse(SS.canonical_bytes(SS.SemanticManifest.model_validate(GOLDEN))).unit
        == "EUR/MW/h"
    )
    pin = {
        "kind": SS.KIND,
        "id": "s",
        "version": 1,
        "hash": hashlib.sha256(pretty).hexdigest(),
    }
    assert PC.write(tmp_path, pin, pretty) and PC.read(tmp_path, pin) == (None, True)


def test_a_bind_that_keeps_losing_the_version_race_gives_up_loudly(
    db, org, tmp_path, monkeypatch
):
    """Every insert collides with the real unique constraint (a reader that never
    sees v1): after the retries it raises, never returns a ref with no row."""
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    _bind(db, org, tmp_path, ref)
    monkeypatch.setattr(SS, "_rows", lambda db_, o, n: [])
    with pytest.raises(RuntimeError, match="could not bind"):
        _bind(db, org, tmp_path, ref, node="NL")


@pytest.mark.parametrize(
    "raw, words",
    [
        ({"unit": "share", "currency": "EUR", "basis": None}, "is not a money unit"),
        ({"unit": "USD/MWh"}, "is priced in USD; currency must be USD"),
        (
            {"unit": "EUR", "currency": None, "basis": None},
            "names a currency but no quantity",
        ),
        ({"field_sources": {"currency": " "}}, "non-empty locator"),
    ],
)
def test_each_manifest_refusal_says_which_rule(raw, words):
    from pydantic import ValidationError
    from services.library import series_semantics as SS

    with pytest.raises(ValidationError, match=words):
        SS.SemanticManifest.model_validate({**GOLDEN, **raw})


def test_a_sidecar_with_an_unknown_pin_kind_is_unreadable_and_semantics_is_known(
    tmp_path,
):
    from services.library import bundle_pins as P

    for kind, ok in (("weird", False), ("series_semantics", True), ("tariff", True)):
        (tmp_path / P.SIDECAR_NAME).write_text(
            json.dumps(
                {
                    "schema": 2,
                    "refs": [{"kind": kind, "id": "x", "version": 1, "hash": "a" * 64}],
                }
            )
        )
        pins, issues = P.read_pins(tmp_path)
        assert (len(pins) == 1 and not issues) is ok, (kind, issues)
        if not ok:
            assert issues[0]["reason"] == "sidecar_unreadable"


def test_a_travelled_manifest_under_another_series_id_is_a_mismatch(db, org, tmp_path):
    """A sidecar-only semantics pin whose id names series X while its (well-formed,
    correctly hashed) copy describes pinned series Y is not Y's record for X."""
    from services.library import bundle_pins as P
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    y = _bind(db, org, tmp_path, _put(db, org, tmp_path, name="y_price"))
    proj = tmp_path / "renamed"
    proj.mkdir()
    sem = {"kind": SS.KIND, "id": "x_price", "version": 1, "hash": y.semantics.hash}
    series = {"kind": "series", "id": "y_price", "version": 1, "hash": y.hash}
    (proj / P.SIDECAR_NAME).write_text(json.dumps({"schema": 2, "refs": [series, sem]}))
    assert PC.write(proj, sem, _file(db, org, tmp_path, "y_price", 1).read_bytes())
    issues = P.check_pins(db, org, proj, config={}, root=tmp_path)
    assert [
        (i["reason"], i["kind"]) for i in issues if i.get("code") not in P.NOTICE_CODES
    ] == [("semantics_mismatch", SS.KIND)]


def test_a_sidecar_only_pin_pair_verifies_without_a_config(db, org, tmp_path):
    """A semantics pin with no config ref to carry it is judged against the
    sidecar's series pins: its own series pin there passes."""
    from services.library import bundle_pins as P
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj = tmp_path / "sidecar_only"
    proj.mkdir()
    (proj / P.SIDECAR_NAME).write_text(
        json.dumps(
            {
                "schema": 2,
                "refs": [
                    {
                        "kind": "series",
                        "id": "fcr_price",
                        "version": 1,
                        "hash": ref.hash,
                    },
                    {
                        "kind": SS.KIND,
                        "id": "fcr_price",
                        "version": 1,
                        "hash": ref.semantics.hash,
                    },
                ],
            }
        )
    )
    assert P.check_pins(db, org, proj, config={}, root=tmp_path) == []


def test_bind_stores_under_the_default_root_and_empty_descriptive_state(
    db, org, tmp_path, monkeypatch
):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    monkeypatch.setattr(SS, "_default_root", lambda: tmp_path)
    bound = SS.bind(db, org, ref, _fields())  # no root: the default one
    assert _file(db, org, tmp_path, "fcr_price", 1).is_file()
    assert _row(db, org, "fcr_price", 1).meta_json == '{"descriptive": {}}'
    assert SS.resolve(db, org, bound, root=tmp_path).currency == "EUR"


# ── PR2: read-back, copy_modified, the copy-only notice, export (GK B T3–T5) ──


def _other_org(db, name="other"):
    from db.models import Organization

    other = Organization(
        id=uuid.uuid4(), name=f"{name}-{uuid.uuid4()}", created_at=_now()
    )
    db.add(other)
    db.commit()
    return other.id


def test_t3_bound_reads_the_newest_binding_of_exactly_this_ref(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    assert SS.bound(db, org, ref, root=tmp_path) == (ref, None)  # unknown, not verified
    v1 = _bind(db, org, tmp_path, ref)
    v2 = _bind(db, org, tmp_path, ref, currency="USD", unit="USD/MW/h")
    assert (v1.semantics.version, v2.semantics.version) == (1, 2)
    got, manifest = SS.bound(db, org, ref, root=tmp_path)
    assert got == v2 and manifest.currency == "USD"
    # a binding of another numeric version is never this ref's
    ref2 = _put(db, org, tmp_path, series=_prices() + 1.0)
    assert SS.bound(db, org, ref2, root=tmp_path) == (ref2, None)
    v3 = _bind(db, org, tmp_path, ref2)
    assert SS.bound(db, org, ref2, root=tmp_path)[0] == v3
    assert SS.bound(db, org, ref, root=tmp_path)[0] == v2
    # the input's own `semantics` never decides what is shown
    assert SS.bound(db, org, v1, root=tmp_path)[0] == v2


def test_t3_a_tampered_newest_row_shows_null_never_an_older_record(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _put(db, org, tmp_path)
    _bind(db, org, tmp_path, ref)
    _bind(db, org, tmp_path, ref, currency="USD", unit="USD/MW/h")
    path = _file(db, org, tmp_path, "fcr_price", 2)
    path.write_bytes(path.read_bytes().replace(b'"USD"', b'"GBP"'))
    # The newest row cannot be read, so which ref it bound is unknown: the
    # Library shows "unknown" rather than falling back to the superseded v1.
    assert SS.bound(db, org, ref, root=tmp_path) == (ref, None)
    path.unlink()
    assert SS.bound(db, org, ref, root=tmp_path) == (ref, None)


def test_t3_another_orgs_binding_is_never_shown(db, org, tmp_path):
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    other = _other_org(db)
    mine = _put(db, other, tmp_path)  # same name, same numbers, other org
    assert mine.hash == ref.hash
    assert SS.bound(
        db, other, mine.model_copy(update={"semantics": None}), root=tmp_path
    ) == (mine, None)


def test_t4_a_modified_travelled_copy_is_copy_modified_with_no_library_fallback(
    db, org, tmp_path
):
    """GK B note 2 / T4: a tampered travelled manifest refuses `copy_modified`
    in both readers, cross-org and even in the org whose Library has the row."""
    from services.library import bundle_pins as P
    from services.library import project_copies as PC
    from services.library import series_semantics as SS

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    P.write_copies(db, org, proj, root=tmp_path)
    member = proj / PC.member_name(P.read_pins(proj)[0][1])
    member.write_bytes(member.read_bytes().replace(b'"EUR"', b'"USD"'))
    other = _other_org(db, "importer3")
    for where in (other, org):
        sem = [
            i
            for i in P.check_pins(db, where, proj, config=config, root=tmp_path)
            if i["kind"] == SS.KIND
        ]
        assert [i["reason"] for i in sem] == ["copy_modified"], sem
        _refused(db, where, ref, tmp_path, "copy_modified", project_dir=proj)


def _copy_only(issues):
    return [i for i in issues if i.get("code") == "library_copy_only"]


def test_d4_a_verified_travelled_manifest_drops_the_copy_only_notice(db, org, tmp_path):
    from services.library import bundle_pins as P

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, config = _project(tmp_path, [ref])
    P.write_copies(db, org, proj, root=tmp_path)
    other = _other_org(db, "importer4")
    assert P.check_pins(db, other, proj, config=config, root=tmp_path) == []


@pytest.mark.parametrize(
    "how", ["no_semantics", "one_ref_bare", "manifest_gone", "manifest_modified"]
)
def test_d4_the_copy_only_notice_stays_unless_every_carrier_verifies(
    db, org, tmp_path, how
):
    from services.library import bundle_pins as P
    from services.library import project_copies as PC

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    bare = ref.model_copy(update={"semantics": None})
    refs = {"no_semantics": [bare], "one_ref_bare": [ref, bare]}.get(how, [ref])
    proj, config = _project(tmp_path, refs)
    P.write_copies(db, org, proj, root=tmp_path)
    if how.startswith("manifest"):
        member = proj / PC.member_name(
            {
                "kind": "series_semantics",
                "id": ref.id,
                "version": 1,
                "hash": ref.semantics.hash,
            }
        )
        if how == "manifest_gone":
            member.unlink()
        else:
            member.write_bytes(b"{}")
    other = _other_org(db, "importer5")
    notice = _copy_only(P.check_pins(db, other, proj, config=config, root=tmp_path))
    assert len(notice) == 1 and "currency cannot be read" in notice[0]["message"]


def test_s1_a_tz_aware_regular_export_series_binds_its_tariff_currency(
    db, org, tmp_path
):
    from services.library import export_series as E
    from services.library import series_semantics as SS

    idx = pd.date_range("2030-01-01", periods=4, freq="15min", tz="Europe/London")
    ref = E.put_flat_export_series(
        db, org, "flat_gbp", 50.0, snapshots=idx, currency="GBP", root=tmp_path
    )
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert (m.currency, m.unit, m.resolution, m.timezone, m.interval_label) == (
        "GBP",
        "GBP/MWh",
        "PT15M",
        "Europe/London",
        "period_start",
    )
    assert (m.series.id, m.series.version, m.series.hash) == (
        ref.id,
        ref.version,
        ref.hash,
    )
    from services.library import series_store as S

    meta = S.series_meta(db, org, ref)
    assert (meta["unit"], meta["label"]) == ("GBP/MWh", "Flat export price 50 GBP/MWh")
    again = E.put_flat_export_series(
        db, org, "flat_gbp", 50.0, snapshots=idx, currency="GBP", root=tmp_path
    )
    assert again == ref  # idempotent: no new numeric or semantic version
    assert (
        SS.bound(db, org, ref.model_copy(update={"semantics": None}), root=tmp_path)[0]
        == ref
    )


@pytest.mark.parametrize(
    "idx,currency",
    [
        (pd.date_range("2030-01-01", periods=4, freq="h"), "EUR"),  # naive
        (
            pd.DatetimeIndex(
                ["2030-01-01 00:00", "2030-01-01 01:00", "2030-01-01 03:00"], tz="UTC"
            ),
            "EUR",
        ),  # irregular
        (pd.date_range("2030-01-01", periods=1, freq="h", tz="UTC"), "EUR"),  # one step
        (
            pd.date_range("2030-01-01", periods=4, freq="h", tz="UTC"),
            None,
        ),  # no currency
        (pd.date_range("2030-01-01", periods=4, freq="h", tz="UTC"), "eur"),  # not ISO
        (pd.date_range("2030-01-01", periods=4, freq="h", tz="UTC+01:00"), "EUR"),
        (pd.date_range("2030-01-01", periods=4, freq="90s", tz="UTC"), "EUR"),
    ],
)
def test_s1_an_export_series_whose_semantics_are_not_derivable_binds_none(
    db, org, tmp_path, idx, currency
):
    from services.library import export_series as E
    from services.library import series_semantics as SS

    ref = E.put_flat_export_series(
        db, org, "flat_x", 50.0, snapshots=idx, currency=currency, root=tmp_path
    )
    assert ref.semantics is None and SS._rows(db, org, "flat_x") == []
    from services.library import series_store as S

    # EUR, stated, absent or not an ISO code ("eur"): the stored unit is EUR/MWh
    assert S.series_meta(db, org, ref)["unit"] == "EUR/MWh"


def test_d4_a_series_pinned_only_in_the_sidecar_keeps_the_notice(db, org, tmp_path):
    from services.library import bundle_pins as P

    ref = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    proj, _config = _project(tmp_path, [ref])
    P.write_copies(db, org, proj, root=tmp_path)
    other = _other_org(db, "importer6")
    notice = _copy_only(P.check_pins(db, other, proj, config={}, root=tmp_path))
    assert [i["id"] for i in notice] == ["fcr_price"]


def test_d4_a_travelled_record_of_another_version_keeps_the_notice(db, org, tmp_path):
    """The record travelled and verifies as bytes, but it describes v1's numbers
    while the config prices from v2: v2's currency is not read from it."""
    from services.library import bundle_pins as P

    v1 = _bind(db, org, tmp_path, _put(db, org, tmp_path))
    v2 = _put(db, org, tmp_path, series=_prices() + 1.0)
    crossed = v2.model_copy(update={"semantics": v1.semantics})
    proj, config = _project(tmp_path, [crossed, v1])
    P.write_copies(db, org, proj, root=tmp_path)
    other = _other_org(db, "importer7")
    issues = P.check_pins(db, other, proj, config=config, root=tmp_path)
    assert [i["version"] for i in _copy_only(issues)] == [2], issues


@pytest.mark.parametrize("tz", ["Europe/Berlin", "pytz"])
def test_s1_a_two_step_axis_binds_and_both_zone_kinds_read_their_name(
    db, org, tmp_path, tz
):
    import pytz

    from services.library import export_series as E
    from services.library import series_semantics as SS

    zone = pytz.timezone("Europe/Berlin") if tz == "pytz" else tz
    idx = pd.date_range("2030-01-01", periods=2, freq="D", tz=zone)
    ref = E.put_flat_export_series(
        db, org, f"flat2_{tz}", 7.0, snapshots=idx, currency="EUR", root=tmp_path
    )
    m = SS.resolve(db, org, ref, root=tmp_path)
    assert (m.resolution, m.timezone) == ("P1D", "Europe/Berlin")


@pytest.mark.parametrize("how", ["gone", "modified"])
def test_d4_one_verifying_carrier_is_not_enough_when_another_fails(
    db, org, tmp_path, how
):
    """GK B (104) S1: two refs to the same numbers carry different records;
    only one travelled record verifies, so the notice stays."""
    from services.library import bundle_pins as P
    from services.library import project_copies as PC

    ref = _put(db, org, tmp_path)
    eur = _bind(db, org, tmp_path, ref)
    usd = _bind(db, org, tmp_path, ref, currency="USD", unit="USD/MW/h")
    proj, config = _project(tmp_path, [eur, usd])
    P.write_copies(db, org, proj, root=tmp_path)
    member = proj / PC.member_name(
        {
            "kind": "series_semantics",
            "id": ref.id,
            "version": usd.semantics.version,
            "hash": usd.semantics.hash,
        }
    )
    if how == "gone":
        member.unlink()
    else:
        member.write_bytes(b"{}")
    other = _other_org(db, f"importer8-{how}")
    notice = _copy_only(P.check_pins(db, other, proj, config=config, root=tmp_path))
    assert [i["id"] for i in notice] == ["fcr_price"]
