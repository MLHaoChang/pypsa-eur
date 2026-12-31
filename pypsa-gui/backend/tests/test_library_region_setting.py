"""The project's library region (LIBRARY-REGION-1; GK app's conditions on the plan of "2-0b").

One file in the project folder says which region's library values the project is offered. No file reads
as Europe, as before the setting existed; a file that cannot be read or names a region this version does
not know is a named fault and never Europe.
"""

from __future__ import annotations

import json
import pathlib
import re

import pytest

from services import library_region_setting as R
from services import project_contents as PC

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def _file(d):
    return pathlib.Path(d) / R.LIBRARY_REGION_FILE


# ── the resolver ───────────────────────────────────────────────


def test_without_a_file_the_project_reads_as_europe_and_nothing_is_written(tmp_path):
    got = R.resolve_dir(tmp_path)
    assert got == {
        "region": "europe",
        "option": "Europe",
        "label": "Europe",
        "source": "default",
        "fault": None,
        "message": None,
    }
    assert list(tmp_path.iterdir()) == []


def test_a_stored_region_is_the_answer(tmp_path):
    R.write_dir(tmp_path, "us")
    assert json.loads(_file(tmp_path).read_text(encoding="utf-8")) == {"region": "us"}
    got = R.resolve_dir(tmp_path)
    assert (got["region"], got["option"], got["label"], got["source"]) == (
        "us",
        "United States",
        "the US",
        "set",
    )
    # Europe chosen is "set", which is not the same as never chosen
    R.write_dir(tmp_path, "europe")
    assert R.resolve_dir(tmp_path)["source"] == "set"


def test_the_options_are_the_regions_of_the_library_europe_first():
    assert [o["region"] for o in R.options()] == ["europe", "ca", "gb", "us"]
    assert {o["option"] for o in R.options()} == {
        "Europe",
        "United Kingdom",
        "United States",
        "Canada",
    }


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "null",
        "[]",
        '"us"',
        "{}",
        '{"region": null}',
        '{"region": 3}',
        '{"region": NaN}',
        '{"region": 1e999}',
        '{"region": ["us"]}',
        '{"region": {"a": 1}}',
        '{"region": ""}',
        "[" * 100000,
        '{"region": "us"}' + " " * R.MAX_BYTES,
    ],
)
def test_a_file_that_is_not_the_setting_is_unreadable_and_never_europe(tmp_path, text):
    _file(tmp_path).write_text(text, encoding="utf-8")
    got = R.resolve_dir(tmp_path)
    assert (got["region"], got["fault"], got["source"]) == (None, R.UNREADABLE, "set")
    assert "Choose the site's region again" in got["message"]


def test_bytes_that_are_not_text_and_a_folder_in_its_place_are_unreadable(tmp_path):
    _file(tmp_path).write_bytes(b'{"region": "\xff\xfe"}')
    assert R.resolve_dir(tmp_path)["fault"] == R.UNREADABLE
    _file(tmp_path).unlink()
    _file(tmp_path).mkdir()
    assert R.resolve_dir(tmp_path)["fault"] == R.UNREADABLE


@pytest.mark.parametrize("value", ["mars", "US", "europe ", "\\ud83d", "x" * 3000])
def test_a_region_this_version_does_not_know_is_named_and_never_europe(tmp_path, value):
    _file(tmp_path).write_text('{"region": "' + value + '"}', encoding="utf-8")
    got = R.resolve_dir(tmp_path)
    assert (got["region"], got["fault"]) == (None, R.UNKNOWN_REGION)
    got["message"].encode("utf-8")  # half a surrogate pair does not reach the answer
    assert len(got["message"]) < 400
    json.dumps(got)


def test_a_put_rewrites_a_faulty_file_and_the_same_region_writes_nothing(tmp_path):
    _file(tmp_path).write_text("{", encoding="utf-8")
    R.write_dir(tmp_path, "gb")
    assert R.resolve_dir(tmp_path)["region"] == "gb"
    before = _file(tmp_path).stat().st_mtime_ns
    R.write_dir(tmp_path, "gb")
    assert _file(tmp_path).stat().st_mtime_ns == before
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        R.LIBRARY_REGION_FILE
    ]  # no temp file left


@pytest.mark.parametrize("bad", ["mars", "", None, 3, ["us"], "US"])
def test_an_unknown_region_is_refused_and_writes_nothing(tmp_path, bad):
    with pytest.raises(R.UnknownLibraryRegion, match="known: europe, ca, gb, us"):
        R.write_dir(tmp_path, bad)
    assert list(tmp_path.iterdir()) == []


# ── the project's contents ─────────────────────────────────────


def test_the_file_travels_with_bundle_save_as_fork_and_snapshot_and_no_template_ships_one():
    entry = PC.entry(R.LIBRARY_REGION_FILE)
    assert entry.carried_by == frozenset({PC.BUNDLE, PC.SAVE_AS, PC.FORK, PC.SNAPSHOT})


def test_a_save_over_a_project_with_a_region_leaves_what_the_source_had(
    tmp_path, monkeypatch
):
    """GK app condition 1: a source without a setting, saved over a project set to the US, must not
    keep "us"; a source with one replaces it."""
    from routers import projects as P
    from services import chat_service

    monkeypatch.setattr(chat_service, "handle_save_lineage", lambda ctx, **kw: None)
    src, dest = tmp_path / "A", tmp_path / "B"
    src.mkdir()
    dest.mkdir()
    monkeypatch.setattr(
        P, "_safe_project_dir", lambda name: {"A": src, "B": dest}[name]
    )

    class Ctx:
        loaded_project = "B"

    R.write_dir(dest, "us")
    P._carry_sidecars_on_move(
        Ctx(), loaded="A", name="B", rebind=True, dest=dest, force=True
    )
    assert R.resolve_dir(dest)["source"] == "default"

    R.write_dir(src, "ca")
    R.write_dir(dest, "us")
    P._carry_sidecars_on_move(
        Ctx(), loaded="A", name="B", rebind=True, dest=dest, force=True
    )
    assert R.resolve_dir(dest)["region"] == "ca"


# ── the routes ─────────────────────────────────────────────────


@pytest.fixture
def project(client, tmp_projects_dir, project_storage_dir):
    r = client.post(
        "/api/projects/from_template/eh_datacenter", params={"name": "region_hub"}
    )
    assert r.status_code == 200, r.text
    name = r.json().get("name", "region_hub")
    return name, project_storage_dir(name)


def test_the_routes_read_and_set_the_region(client, project):
    name, d = project
    base = f"/api/projects/{name}/library-region"
    got = client.get(base)
    assert got.status_code == 200, got.text
    assert (got.json()["region"], got.json()["source"]) == ("europe", "default")
    assert [o["region"] for o in got.json()["options"]] == ["europe", "ca", "gb", "us"]
    assert not _file(d).exists()  # a read writes nothing

    bad = client.put(base, json={"region": "mars"})
    assert (
        bad.status_code == 422
        and bad.json()["detail"]["error_kind"] == "unknown_library_region"
    )
    assert not _file(d).exists()
    assert client.put(base, json={}).status_code == 422
    assert client.put(base, json={"region": "us", "other": 1}).status_code == 422

    ok = client.put(base, json={"region": "us"})
    assert ok.status_code == 200, ok.text
    assert (ok.json()["region"], ok.json()["source"], ok.json()["option"]) == (
        "us",
        "set",
        "United States",
    )
    assert client.get(base).json() == ok.json()

    _file(d).write_text('{"region": "mars"}', encoding="utf-8")
    fault = client.get(base)
    assert (
        fault.status_code == 200
        and fault.json()["fault"] == "unknown_region"
        and fault.json()["region"] is None
    )
    assert client.put(base, json={"region": "gb"}).json()["region"] == "gb"

    assert client.get("/api/projects/no_such_project/library-region").status_code == 404


def test_a_snapshot_from_before_a_choice_restores_not_chosen(client, project):
    """GK app condition 2: also for a snapshot taken before the setting existed, which has no such file."""
    name, d = project
    r = client.post(f"/api/projects/{name}/snapshots", json={"label": "before"})
    assert r.status_code in (200, 201), r.text
    snap = r.json()["id"]
    assert (
        client.put(
            f"/api/projects/{name}/library-region", json={"region": "us"}
        ).status_code
        == 200
    )
    r2 = client.post(f"/api/projects/{name}/snapshots", json={"label": "us"})
    assert r2.status_code in (200, 201), r2.text
    assert (
        client.post(f"/api/projects/{name}/snapshots/{snap}/restore").status_code == 200
    )
    assert not _file(d).exists()
    assert (
        client.get(f"/api/projects/{name}/library-region").json()["source"] == "default"
    )
    assert (
        client.post(
            f"/api/projects/{name}/snapshots/{r2.json()['id']}/restore"
        ).status_code
        == 200
    )
    assert client.get(f"/api/projects/{name}/library-region").json()["region"] == "us"


# ── the fingerprint reminder ───────────────────────────────────


def test_no_calculation_reads_the_region_yet():
    """GK app condition 10. The region is in no solve or result fingerprint because nothing that
    calculates reads it. The change that makes a module under ``services`` or ``solver`` read it must add
    the region to that calculation's fingerprint, and only then add the module here."""
    readers_with_the_region_in_their_fingerprint: set[str] = set()
    word = re.compile(
        r"library_region_setting|LIBRARY_REGION_FILE|library_region\.json"
    )
    seen = set()
    for folder in ("services", "solver", "models"):
        for path in (BACKEND / folder).rglob("*.py"):
            rel = path.relative_to(BACKEND).as_posix()
            if rel in (
                "services/library_region_setting.py",
                "services/project_contents.py",
            ):
                continue
            if word.search(path.read_text(encoding="utf-8", errors="replace")):
                seen.add(rel)
    assert seen == readers_with_the_region_in_their_fingerprint
