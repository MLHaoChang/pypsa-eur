"""
Price series a project template ships, minted into the org's Library at create (IPP renewables +
BESS ticket 02, spec §10 G3; gatekeeper: content-only hash, refusal before the project exists).

`project_templates/<id>/price_series/meta.json` names each CSV and the commercial fields it
fills. `POST /from_template/<id>` reads and checks them, mints them with `put_series`
(idempotent on content), then writes the refs into the new project's `solver_config.json`, which
binds as ever. A bad series refuses the create with a typed 422 and leaves no project.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from services.library import template_series as TS


def _write(tmp_path, entries, files):
    d = tmp_path / TS.DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / TS.META).write_text(json.dumps({"series": entries}))
    for name, s in files.items():
        pd.DataFrame(
            {"timestamp": s.index.strftime("%Y-%m-%dT%H:%M:%SZ"), "value": s.to_numpy()}
        ).to_csv(d / name, index=False)
    return tmp_path


def _da(n=48):
    idx = pd.date_range("2030-01-01", periods=n, freq="h")
    return pd.Series(40.0 + 30.0 * np.sin(np.arange(n) / 24 * 2 * np.pi), index=idx)


ENTRY = {
    "name": "tpl_da",
    "file": "da.csv",
    "source": "illustrative (assumed)",
    "label": "Illustrative DE-LU day-ahead shape",
    "vintage_year": 2030,
    "notes": ["currency:EUR", "price_basis:real", "currency_year:2030", "region:DE-LU"],
    "targets": ["commercial.export_price_ref", "contract:ppa1.reference_price"],
}


# ── reading and checking ───────────────────────────────────────────────────


def test_a_template_without_series_ships_none(tmp_path):
    assert TS.read(tmp_path) == []


def test_reading_labels_the_series_illustrative_and_utc(tmp_path):
    (ts,) = TS.read(_write(tmp_path, [ENTRY], {"da.csv": _da()}))
    assert ts.name == "tpl_da" and len(ts.series) == 48
    assert ts.series.index[0] == pd.Timestamp("2030-01-01 00:00")
    assert {
        "illustrative",
        "source_time_basis:UTC",
        "currency:EUR",
        "region:DE-LU",
    } <= set(ts.meta["notes"])
    assert ts.meta["unit"] == "EUR/MWh"


@pytest.mark.parametrize(
    "bad, code",
    [
        ({"targets": ["commercial.import_tariff"]}, "template_series_target_unknown"),
        ({"file": "../x.csv"}, "template_series_meta_invalid"),
        ({"file": "missing.csv"}, "template_series_file_invalid"),
    ],
)
def test_a_bad_entry_is_refused_by_code(tmp_path, bad, code):
    with pytest.raises(TS.TemplateSeriesError) as exc:
        TS.read(_write(tmp_path, [{**ENTRY, **bad}], {"da.csv": _da()}))
    assert exc.value.code == code


def test_refs_land_at_their_targets_and_a_missing_contract_is_refused(tmp_path):
    from models.commercial import PriceSeriesRef

    series = TS.read(_write(tmp_path, [ENTRY], {"da.csv": _da()}))
    ref = PriceSeriesRef(id="tpl_da", version=1, hash="a" * 64, source="illustrative")
    cfg = {
        "commercial": {
            "poc_link": "grid_import",
            "contracts": [{"type": "ppa", "id": "ppa1"}],
        }
    }
    out = TS.apply_refs(cfg, series, {"tpl_da": ref})
    assert out["commercial"]["export_price_ref"]["id"] == "tpl_da"
    assert out["commercial"]["contracts"][0]["reference_price"]["version"] == 1
    assert "export_price_ref" not in cfg["commercial"]  # a new dict
    with pytest.raises(TS.TemplateSeriesError) as exc:
        TS.apply_refs({"commercial": {"contracts": []}}, series, {"tpl_da": ref})
    assert exc.value.code == "template_series_target_missing"


# ── minting ────────────────────────────────────────────────────────────────


@pytest.fixture()
def db(_auth_db):
    _engine, session_local = _auth_db
    with session_local() as s:
        yield s
        s.rollback()


def test_minting_is_idempotent_on_content(db, seeded_identity, tmp_path):
    org = seeded_identity["org_id"]
    series = TS.read(_write(tmp_path / "tpl", [ENTRY], {"da.csv": _da()}))
    a = TS.mint(db, org, series, root=tmp_path / "lib")["tpl_da"]
    b = TS.mint(db, org, series, root=tmp_path / "lib")["tpl_da"]
    assert (a.version, a.hash) == (b.version, b.hash) == (1, a.hash)


# ── the route ──────────────────────────────────────────────────────────────

TID = "eh_datacenter_staged"


def _hash(root):
    """Add each entry's sha256, as the generator does (study harness 14, I8)."""
    import hashlib

    meta = root / TS.DIR / TS.META
    body = json.loads(meta.read_text())
    for e in body["series"]:
        e["sha256"] = hashlib.sha256(
            (root / TS.DIR / e["file"]).read_bytes()
        ).hexdigest()
    meta.write_text(json.dumps(body))


def _template(tmp_path, entries):
    import project_templates.eh_templates as T

    src = tmp_path / TID
    src.mkdir()
    n = T.BUILDERS[TID]()
    n.export_to_netcdf(str(src / "network.nc"))
    T.write_sidecars(src, TID)
    ts = pd.DatetimeIndex(n.snapshots.get_level_values(-1)).unique()
    cfe = pd.Series(0.4 + 0.2 * np.cos(np.arange(len(ts)) / 24 * 2 * np.pi), index=ts)
    _write(src, entries, {"cfe.csv": cfe})
    _hash(src)
    return src


CFE = {
    "name": "tpl_cfe",
    "file": "cfe.csv",
    "source": "illustrative (assumed)",
    "unit": "share",
    "targets": ["commercial.grid_cfe_share_ref"],
}


def test_from_template_mints_the_series_and_binds_its_ref(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    from routers import projects as projects_router

    _template(tmp_path, [CFE])
    monkeypatch.setattr(projects_router, "_PROJECT_TEMPLATES_DIR", tmp_path)
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "tpl_a"})
    assert r.status_code == 200, r.text
    assert r.json().get("solver_config_issues", []) == []
    ref = client.get("/api/simulation/solver_config").json()["commercial"][
        "grid_cfe_share_ref"
    ]
    assert ref["id"] == "tpl_cfe" and ref["version"] == 1
    # A second project from the same template reuses the same version.
    r2 = client.post(f"/api/projects/from_template/{TID}", params={"name": "tpl_b"})
    assert r2.status_code == 200, r2.text
    again = client.get("/api/simulation/solver_config").json()["commercial"][
        "grid_cfe_share_ref"
    ]
    assert (again["version"], again["hash"]) == (ref["version"], ref["hash"])


def test_a_bad_template_series_refuses_the_create_and_leaves_no_project(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    from routers import projects as projects_router

    _template(tmp_path, [{**CFE, "targets": ["contract:nope.reference_price"]}])
    monkeypatch.setattr(projects_router, "_PROJECT_TEMPLATES_DIR", tmp_path)
    before = {row["name"] for row in client.get("/api/projects/").json()}
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "tpl_bad"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "template_series_target_missing"
    assert {row["name"] for row in client.get("/api/projects/").json()} == before


# ── the notes (gatekeeper): exact keys, a share is not money, the basis agrees ──


def test_the_note_keys_are_one_constant_and_parse():
    assert TS.NOTE_KEYS == (
        "currency",
        "price_basis",
        "currency_year",
        "region",
        "source_time_basis",
    )
    assert TS.note_values(
        {
            "notes": [
                "illustrative",
                "currency:EUR",
                "price_basis:real",
                "Free text: kept",
            ]
        }
    ) == {"currency": "EUR", "price_basis": "real"}


def test_an_unknown_note_key_is_refused(tmp_path):
    with pytest.raises(TS.TemplateSeriesError) as exc:
        TS.read(
            _write(tmp_path, [{**ENTRY, "notes": ["curency:EUR"]}], {"da.csv": _da()})
        )
    assert exc.value.code == "template_series_meta_invalid"


def test_a_share_series_carries_unit_share_and_no_money_notes(tmp_path):
    share = {
        "name": "cfe",
        "file": "da.csv",
        "source": "illustrative",
        "targets": ["commercial.grid_cfe_share_ref"],
    }
    (ts,) = TS.read(_write(tmp_path / "a", [share], {"da.csv": _da() / 100.0}))
    assert ts.meta["unit"] == "share"
    with pytest.raises(TS.TemplateSeriesError):
        TS.read(
            _write(
                tmp_path / "b",
                [{**share, "notes": ["currency:EUR"]}],
                {"da.csv": _da() / 100.0},
            )
        )


def _basis(tmp_path, notes, n=48, start="2030-01-01"):
    idx = pd.date_range(start, periods=n, freq="h")
    s = pd.Series(np.linspace(10, 50, n), index=idx)
    return TS.read(_write(tmp_path, [{**ENTRY, "notes": notes}], {"da.csv": s}))


NOM_2030 = {"price_basis": "nominal", "currency_year": 2030, "currency": "EUR"}
REAL_2030 = {"price_basis": "real", "currency_year": 2030, "currency": "EUR"}


def test_rule_real_series_on_a_nominal_case_needs_the_same_year(tmp_path):
    ok = _basis(
        tmp_path / "a", ["price_basis:real", "currency_year:2030", "currency:EUR"]
    )
    assert TS.basis_conflicts(ok, NOM_2030) == []
    bad = _basis(
        tmp_path / "b", ["price_basis:real", "currency_year:2024", "currency:EUR"]
    )
    assert TS.basis_conflicts(bad, NOM_2030) == [
        "tpl_da: real in 2024 money vs finance currency_year 2030"
    ]


def test_rule_nominal_series_on_a_nominal_case_only_as_the_single_base_year(tmp_path):
    one = _basis(tmp_path / "a", ["price_basis:nominal", "currency_year:2030"])
    assert TS.basis_conflicts(one, NOM_2030) == []
    multi = _basis(
        tmp_path / "b",
        ["price_basis:nominal", "currency_year:2030"],
        n=24 * 400,
        start="2030-01-01",
    )
    (reason,) = TS.basis_conflicts(multi, NOM_2030)
    assert "escalated twice" in reason


def test_rule_nominal_series_on_a_real_case_is_refused(tmp_path):
    s = _basis(tmp_path, ["price_basis:nominal", "currency_year:2030"])
    assert TS.basis_conflicts(s, REAL_2030) == [
        "tpl_da: a nominal series in a real case would need deflating"
    ]


def test_rule_real_series_on_a_real_case_needs_the_same_year(tmp_path):
    assert (
        TS.basis_conflicts(
            _basis(tmp_path / "a", ["price_basis:real", "currency_year:2030"]),
            REAL_2030,
        )
        == []
    )
    assert (
        TS.basis_conflicts(
            _basis(tmp_path / "b", ["price_basis:real", "currency_year:2020"]),
            REAL_2030,
        )
        != []
    )


def test_rule_the_currency_must_be_the_cases(tmp_path):
    s = _basis(tmp_path, ["price_basis:real", "currency_year:2030", "currency:USD"])
    assert TS.basis_conflicts(s, NOM_2030) == ["tpl_da: currency USD vs finance EUR"]


def test_a_template_whose_series_and_finance_disagree_is_refused_before_the_project(
    client, tmp_path, monkeypatch, tmp_projects_dir
):
    """The data-centre sidecar's finance is nominal, 2020; a series in 2030 money refuses."""
    from routers import projects as projects_router

    _template(
        tmp_path,
        [{**ENTRY, "file": "cfe.csv", "targets": ["commercial.export_price_ref"]}],
    )
    monkeypatch.setattr(projects_router, "_PROJECT_TEMPLATES_DIR", tmp_path)
    before = {row["name"] for row in client.get("/api/projects/").json()}
    r = client.post(f"/api/projects/from_template/{TID}", params={"name": "tpl_basis"})
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "template_series_basis_mismatch"
    assert {row["name"] for row in client.get("/api/projects/").json()} == before
