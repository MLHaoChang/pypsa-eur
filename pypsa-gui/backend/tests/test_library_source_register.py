"""LG-01 acceptance: the source-to-consumer register and native inventory (LG-01-01 … 05)."""

import copy
import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / ".scratch/library-gap-implementation"
spec = importlib.util.spec_from_file_location(
    "build_register", OUT / "register/build_register.py"
)
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)

COMMITTED = json.loads(
    (OUT / "register/source-consumer-register.json").read_text("utf-8")
)
MASTER = COMMITTED["audited_master"]
REGEN = (
    "register or inventory is stale against its inputs; regenerate with: python3 "
    ".scratch/library-gap-implementation/register/build_register.py --root . --master "
    f"{MASTER} --out .scratch/library-gap-implementation/register "
    "--inventory .scratch/library-gap-implementation/baseline/native-inventory.json"
)


def _tree(tmp_path: Path) -> Path:
    """A copy of just the files the builder reads, so a test can change one."""
    shutil.copytree(ROOT / B.LIB, tmp_path / B.LIB)
    needed = {B.RESEARCH, B.CLEAR, B.CAMPUS}
    for link in B.LINKS + [l for e in B.EXTRA_SOURCES for l in e["links"]]:
        needed.add(link["file"])
        needed.update(link["tests"])
    for rel in needed:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy(ROOT / rel, dst)
    return tmp_path


def _source(reg, sid):
    return next(s for s in reg["sources"] if s["source_id"] == sid)


def test_lg01_01_duplicates_rejected_and_counts_reconcile_to_own_units():
    with pytest.raises(B.RegisterError, match="duplicate source id"):
        B._check_unique(["A", "A"], {})
    with pytest.raises(B.RegisterError, match="also a source id"):
        B._check_unique(["A", "B"], {"A": ["B"]})
    with pytest.raises(B.RegisterError, match="repeats an alias"):
        B._check_unique(["A"], {"A": ["x", "x"]})
    # One #491 key covering two sources is reported as shared, never counted twice.
    assert B._check_unique(["A", "B"], {"A": ["k"], "B": ["k"]}) == {"k": ["A", "B"]}
    inv = json.loads((OUT / "baseline/native-inventory.json").read_text("utf-8"))
    research = json.loads((ROOT / B.RESEARCH).read_text("utf-8"))["records"]
    assert inv["research_register_records"] == len(research)
    assert len(COMMITTED["sources"]) == len(research) + len(
        B.EXTRA_SOURCES
    )  # sources, not variants or rows
    assert inv["cost_rows"] == sum(
        inv["cost_row_sources"].values()
    )  # rows, in the latest generic version
    assert len(inv["technologies"]) == len(set(inv["technologies"]))


def test_lg01_02_reference_apply_and_partial_tenneT_are_mapped_to_code():
    for sid in ("DEA-POWER", "DEA-FUELS"):
        statuses = {l["status"] for l in _source(COMMITTED, sid)["links"]}
        assert {"reference_available", "approved_apply"} <= statuses
    tariffs = {
        c["item"]: c
        for c in COMMITTED["common_items"]
        if c["item"].startswith("tariff/")
    }
    assert set(tariffs) == {
        "tariff/nl-liander-2026-ms",
        "tariff/nl-tennet-2026-ehs",
        "tariff/nl-tennet-2026-hs",
    }
    assert all(
        c["completeness"] == "partial" and c["unsupported_fields"] >= 1
        for k, c in tariffs.items()
        if "tennet" in k
    )
    # LG-08: the Liander MS pilot is a complete network-tariff bill (no unsupported field).
    assert tariffs["tariff/nl-liander-2026-ms"]["unsupported_fields"] == 0
    assert tariffs["tariff/nl-liander-2026-ms"]["completeness"] != "partial"
    nl = _source(COMMITTED, "NL-TSO")
    assert nl["best_consumer_status"] == "partial"
    assert all(s["best_consumer_status"] != "calibrated" for s in COMMITTED["sources"])


def test_lg01_03_no_consumer_or_no_rights_is_never_admitted(tmp_path):
    for s in COMMITTED["sources"]:
        if s["admission"] == "common_shipped":
            assert (
                s["rights"]["record"] == "common"
                or s["rights"]["record"] == "in_repo_adoption"
            )
            assert s["best_consumer_status"] != "missing"
        if s["best_consumer_status"] == "missing":
            assert s["admission"] == "research_only"
    # Remove DEA-POWER's clearances: it keeps its consumers but is no longer admitted.
    root = _tree(tmp_path)
    path = root / B.CLEAR
    doc = json.loads(path.read_text("utf-8"))
    for key in ("DEA-POWER", "cost_dea_generation"):
        doc["clearances"].pop(key)
    path.write_text(json.dumps(doc), "utf-8")
    reg, _ = B.build(root, MASTER)
    dea = _source(reg, "DEA-POWER")
    assert dea["rights"]["record"] is None and dea["admission"] == "shipped_rights_gap"
    assert any(i["source_id"] == "DEA-POWER" for i in reg["reconciliation_items"])


def test_lg01_04_new_edition_is_a_candidate_and_changes_no_pin():
    before = copy.deepcopy(COMMITTED)
    out = B.detect_update(
        COMMITTED,
        [{"source_id": "DEA-POWER", "edition": "2027-02", "sha256": "0" * 64}],
    )
    assert (
        out[0]["status"] == "update_candidate" and out[0]["observed_sha256"] == "0" * 64
    )
    assert COMMITTED == before
    with pytest.raises(B.RegisterError):
        B.detect_update(
            COMMITTED, [{"source_id": "NOPE", "edition": "x", "sha256": "0"}]
        )


def test_lg01_05_rerun_is_stable_and_a_changed_edition_is_a_visible_diff(tmp_path):
    a = B.build(ROOT, MASTER)
    b = B.build(ROOT, MASTER)
    assert B.dump(a[0]) == B.dump(b[0]) and B.dump(a[1]) == B.dump(b[1])
    assert B.dump(a[0]) == (OUT / "register/source-consumer-register.json").read_text(
        "utf-8"
    ), REGEN
    assert B.dump(a[1]) == (OUT / "baseline/native-inventory.json").read_text(
        "utf-8"
    ), REGEN
    root = _tree(tmp_path)
    ref = root / B.REF
    doc = json.loads(ref.read_text("utf-8"))
    doc["sources"]["power"]["sha256"] = "f" * 64
    ref.write_text(json.dumps(doc), "utf-8")
    changed, _ = B.build(root, MASTER)
    assert B.dump(changed) != B.dump(a[0])
    assert any(r["sha256"] == "f" * 64 for r in changed["reference_snapshot_sources"])


def test_audited_master_is_a_full_sha_shared_by_register_and_inventory():
    import re

    inv = json.loads((OUT / "baseline/native-inventory.json").read_text("utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}", MASTER)
    assert inv["master"] == MASTER


def test_a_dated_clearance_licence_and_open_redistribution_are_all_required():
    ok = {
        "owner_clearance": "2026-10-21, relayed",
        "licence": "OGL",
        "redistribution_status": "open_verified",
    }
    assert B._regional_admission(ok) == "common_shipped"
    for key, bad in (
        ("owner_clearance", "pending"),
        ("licence", ""),
        ("redistribution_status", "unverified"),
    ):
        assert B._regional_admission({**ok, key: bad}) == "shipped_rights_gap"


def test_regional_admission_follows_the_manifest_not_a_constant(tmp_path):
    root = _tree(tmp_path)
    path = root / B.PACKS / "2026-10-26+uk/manifest.json"
    doc = json.loads(path.read_text("utf-8"))
    doc["sources"][0]["owner_clearance"] = "not yet"
    path.write_text(json.dumps(doc), "utf-8")
    reg, _ = B.build(root, MASTER)
    row = next(
        r
        for r in reg["regional_sources"]
        if r["region"] == "uk" and r["pack_version"] == "2026-10-26"
    )
    assert row["admission"] == "shipped_rights_gap"
    assert any(
        i["source_id"].endswith("@2026-10-26") for i in reg["reconciliation_items"]
    )
    assert all(
        r["admission"] == "common_shipped" for r in COMMITTED["regional_sources"]
    )


REVIEW = (
    ROOT
    / ".scratch/library-gap-implementation/register/technology-data-rights-review.md"
)


def _review_rows():
    rows = [
        l.split("|")
        for l in REVIEW.read_text("utf-8").splitlines()
        if l.startswith("| `")
    ]
    return {r[1].strip(" `"): r[4].strip() for r in rows}


def test_lg01_r1_is_partly_cleared_for_the_cc_by_rows_in_the_committed_register():
    """LG20-CLEAR (A): dated 2026-12-18, limited to the rows the review found under CC BY 4.0."""
    td = _source(COMMITTED, "TECHNOLOGY-DATA")
    assert td["admission"] == "common_shipped_partial"
    assert td["rights"]["record"] == "common" and td["rights"]["dated"] == "2026-12-18"
    scope = td["rights"]["scope"]
    review = _review_rows()
    assert len(review) == 107
    assert sorted(scope["cleared_rows"]) == sorted(
        k for k, v in review.items() if v.startswith("yes")
    )
    assert (
        scope["uncleared_row_count"]
        == sum(v == "unclear" for v in review.values())
        == 79
    )
    assert (
        scope["placeholder_row_count"]
        == sum(v.startswith("n/a") for v in review.values())
        == 3
    )
    assert td["best_consumer_status"] == "approved_apply"
    items = COMMITTED["reconciliation_items"]
    assert [(i["id"], i["source_id"]) for i in items] == [
        ("LG01-R1", "TECHNOLOGY-DATA")
    ]
    assert "79 rows" in items[0]["finding"] and "25 rows" in items[0]["finding"]


def test_a_scoped_clearance_is_partial_and_an_unscoped_one_is_plain(tmp_path):
    root = _tree(tmp_path)
    path = root / B.CLEAR
    doc = json.loads(path.read_text("utf-8"))
    # With the scope removed, TECHNOLOGY-DATA is plainly admitted and has no open item.
    doc["clearances"]["TECHNOLOGY-DATA"]["owner_clearance"].pop("scope")
    # With a scope added, another source becomes partial: keyed on the scope, not the id.
    doc["clearances"]["DEA-POWER"]["owner_clearance"]["scope"] = {
        "cleared_rows": ["a"],
        "uncleared_row_count": 2,
        "review": "x.md",
    }
    path.write_text(json.dumps(doc), "utf-8")
    reg, _ = B.build(root, MASTER)
    assert _source(reg, "TECHNOLOGY-DATA")["admission"] == "common_shipped"
    assert _source(reg, "DEA-POWER")["admission"] == "common_shipped_partial"
    assert [i["source_id"] for i in reg["reconciliation_items"]] == ["DEA-POWER"]


def test_real_shared_aliases_are_pinned():
    assert COMMITTED["shared_aliases"] == {
        "EU-C03": ["DK-MARKET", "DK-TARIFF"],
        "EU-C10": ["FR-DSO", "FR-TSO"],
        "EU-C17": ["ACER-PPA", "PPA-FILES"],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"file": "no/such/file.py"},
        {"symbol": "no_such_symbol_xyz"},
        {"tests": ["no/such_test.py"]},
        {"status": "bogus"},
    ],
)
def test_a_broken_consumer_anchor_fails_the_build(change):
    link = {**B.LINKS[0], **change}
    with pytest.raises(B.RegisterError):
        B._anchor(ROOT, link)
    B._anchor(ROOT, B.LINKS[0])  # the real anchor resolves


def test_update_candidate_leaves_pack_hashes_and_a_project_pin_unchanged(tmp_path):
    from services.library import bundle_pins

    pin = {"kind": "tariff", "id": "nl-tennet-2026-hs", "version": 1, "hash": "b" * 64}
    bundle_pins.write_pins(tmp_path, [pin])
    before_pins = bundle_pins.read_pins(tmp_path)
    before = copy.deepcopy(COMMITTED)
    B.detect_update(
        COMMITTED,
        [{"source_id": "DEA-POWER", "edition": "2027-02", "sha256": "0" * 64}],
    )
    assert COMMITTED["inputs"] == before["inputs"]
    assert COMMITTED["regional_sources"] == before["regional_sources"]
    assert COMMITTED["common_items"] == before["common_items"]
    assert bundle_pins.read_pins(tmp_path) == before_pins


# ── a scope that says "no consumer applies the uncleared rows" is a checked fact ──


def _out_of_scope_refs(scope: dict, items: dict[str, dict]) -> list[str]:
    """Every row reference to the scope's source that is not a cleared row.

    An item cites the source when its meta.source_sha256 is the scope's or the file name
    appears in a source_cells location; each such cell must name `'<sheet>' row <n>` inside
    scope.cleared_rows ("<sheet>!<n>"). An unparsable reference is reported, never skipped.
    """
    cleared = set(scope["cleared_rows"])
    bad = []
    for name, raw in items.items():
        meta = raw.get("meta") or {}
        cells = (meta.get("source_cells") or {}).items()
        cites = meta.get("source_sha256") == scope["source_sha256"] or any(
            scope["source_file"] in str(c.get("location", "")) for _, c in cells
        )
        if not cites:
            continue
        for key, cell in cells:
            loc = str(cell.get("location", ""))
            if scope["source_file"] not in loc:
                continue
            m = re.search(r"'([^']+)' row (\d+)", loc)
            if not m or f"{m.group(1)}!{m.group(2)}" not in cleared:
                bad.append(f"{name}:{key}")
    return bad


def _common_items() -> dict[str, dict]:
    base = ROOT / B.COMMON
    return {
        str(p.relative_to(base)): json.loads(p.read_text("utf-8"))
        for p in sorted(base.rglob("*.json"))
    }


def test_every_uncleared_not_applied_scope_is_only_cited_inside_its_rows():
    scoped = [
        s["rights"]["scope"]
        for s in COMMITTED["sources"]
        if (s["rights"].get("scope") or {}).get("uncleared_applied") is False
    ]
    assert scoped, "the Liander scope states uncleared_applied false"
    items = _common_items()
    for scope in scoped:
        assert _out_of_scope_refs(scope, items) == []
        # the check bites: a row outside the scope, or an unparsable reference, fails it
        liander = copy.deepcopy(items["tariff/nl-liander-2026-ms.json"])
        liander["meta"]["source_cells"]["kw_max_per_month"]["location"] = (
            f"{scope['source_file']} '2a Tarieven' row 62, 'kW max'"
        )
        liander["meta"]["source_cells"]["kwh_normaal"]["location"] = (
            f"{scope['source_file']} some row"
        )
        bad = _out_of_scope_refs(scope, {"x": liander})
        assert set(bad) == {"x:kw_max_per_month", "x:kwh_normaal"}
