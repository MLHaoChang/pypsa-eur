"""Inventory the files and outstanding work in a campus handoff."""

import dataclasses
import hashlib
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

from gridspine.handoff.campus_bundle import export_campus_bundle
from gridspine.handoff.emt_playback import Playback, PlaybackWindow
from gridspine.ingest.campus import build_campus
from gridspine.readback import case_contents as reader
from gridspine.schema.contracts import ContractError
from tests.gridspine.test_island_flow import rows, spec


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    folder = tmp_path_factory.mktemp("export")
    window = PlaybackWindow(0, "h18", "load step", 1, (0, 1), ("0", "1"), source_reason="not smoothed")
    export_campus_bundle(folder, build_campus(spec()), rows(), "h18", playback=Playback((window,), "0" * 64))
    return folder / "TEST_HUB_h18"


@pytest.fixture
def bundle(tmp_path, exported):
    return shutil.copytree(exported, tmp_path / "bundle")


def _manifest(bundle, data, name="manifest.json"):
    (bundle / name).write_text(json.dumps(data), encoding="utf-8")


def _data(bundle, name="manifest.json"):
    return json.loads((bundle / name).read_bytes())


def test_written_inventory(exported):
    result = reader.contents(exported)
    files = {entry.path: entry for entry in result.files}
    assert files.keys() == {p.relative_to(exported).as_posix() for p in exported.rglob("*") if p.is_file()}
    assert all(entry.purpose != "not described" for entry in files.values())
    assert all(entry.size == (exported / name).stat().st_size for name, entry in files.items())
    assert not (result.missing or result.extra or result.not_written or result.contradictions)
    assert (result.case, result.hour, result.f_hz, result.complete) == ("TEST_HUB_h18", "h18", 50.0, True)
    assert "values" in result.check_scope and "not" in result.check_scope
    assert (files["README.md"].listed, files["README.md"].matches) == (True, "no check value")
    buses = files["emt/network/buses.csv"]
    assert (buses.pack, buses.matches) == ("emt", "yes")
    assert files["psse_v35/TEST_HUB_h18.raw"].matches == "yes"
    assert (files["emt/manifest.json"].listed, files["psse_v35/manifest.json"].listed) == (True, False)
    assert json.loads(json.dumps(result.to_dict()))["files"][0]["path"] == result.files[0].path
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.files[0].size = 0


def test_open_items_are_the_writers_words(bundle):
    outer = _data(bundle)
    outer["psse_pack"]["pending_verification"] = ["Verify the outer PSS/E record."]
    _manifest(bundle, outer)
    result = reader.contents(bundle)
    items = {(item.kind, item.path, item.text) for item in result.still_open}
    psse = _data(bundle, "psse_v35/manifest.json")
    assert {("omitted", "manifest.json", "PV1"), ("pending_verification", "manifest.json", outer["pending_verification"]),
            ("pending_verification", "manifest.json", "Verify the outer PSS/E record."),
            ("pending_verification", "psse_v35/manifest.json", psse["pending_verification"][0]),
            ("not_for_submission", "psse_v35/manifest.json", psse["not_for_submission"])} <= items
    assert (
        "to_be_supplied",
        "emt/to_be_supplied.csv",
        "the manufacturer's EMT converter model and its parameter set (TRGC 05, 07, 21)",
    ) in items
    assert any(item.subject == ("converters", "BESS1", "emt_model") for item in result.still_open)


def test_deleted_file_is_missing(bundle):
    (bundle / "psse_v35/TEST_HUB_h18.raw").unlink()
    result = reader.contents(bundle)
    assert (result.missing, result.complete) == (("psse_v35/TEST_HUB_h18.raw",), False)


def test_changed_byte_disagrees_even_at_same_size(bundle):
    name = "psse_v35/TEST_HUB_h18.raw"
    path = bundle / name
    original = path.read_bytes()
    path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
    result = reader.contents(bundle)
    assert (result.missing, result.complete) == ((), False)
    assert next(f.matches for f in result.files if f.path == name) == "no"


def test_unlisted_file_is_extra_even_when_its_type_is_unknown(bundle):
    (bundle / "emt/note.private").write_text("a note", encoding="utf-8")
    result = reader.contents(bundle)
    assert (result.extra, result.complete) == (("emt/note.private",), True)
    entry = next(f for f in result.files if f.path == "emt/note.private")
    assert (entry.listed, entry.purpose, entry.matches) == (False, "not described", "no check value")


@pytest.mark.parametrize("pack", ["emt", "psse_v35"])
def test_removed_pack_was_expected(bundle, pack):
    expected = {f"{pack}/manifest.json"}
    if pack == "psse_v35":
        expected.update(f"{pack}/{name}" for name in _data(bundle)["psse_pack"]["files"])
    shutil.rmtree(bundle / pack)
    result = reader.contents(bundle)
    assert set(result.missing) == expected
    assert (result.not_written, result.complete) == ((), False)


def test_explicitly_unwritten_pack_keeps_reason(bundle):
    shutil.rmtree(bundle / "emt")
    data = _data(bundle)
    data["emt_pack"] = {"not_written": "No sequence model in the source"}
    _manifest(bundle, data)
    result = reader.contents(bundle)
    assert [(p.pack, p.reason) for p in result.not_written] == [("emt", "No sequence model in the source")]
    assert result.complete is True


@pytest.mark.parametrize("manifest", ["manifest.json", "psse_v35/manifest.json", "emt/manifest.json"])
def test_bad_manifest_is_refused_by_local_name(bundle, manifest):
    (bundle / manifest).write_bytes(b'{"case":')
    with pytest.raises(ContractError) as error:
        reader.contents(bundle)
    assert manifest in str(error.value) and str(bundle) not in str(error.value)
    assert error.value.__suppress_context__


def test_case_disagreement_names_each_claim(bundle):
    outer = _data(bundle)
    _manifest(bundle, outer | {"psse_pack": outer["psse_pack"] | {"case": "outer-psse-case"}})
    for name, claim in (("emt/manifest.json", "emt-case"), ("psse_v35/manifest.json", "psse-case")):
        data = _data(bundle, name)
        data["case"] = claim
        _manifest(bundle, data, name)
    result = reader.contents(bundle)
    assert result.case == "TEST_HUB_h18"
    assert {(c.path, c.case) for c in result.contradictions} == {
        ("manifest.json", "TEST_HUB_h18"),
        ("manifest.json", "outer-psse-case"),
        ("emt/manifest.json", "emt-case"),
        ("psse_v35/manifest.json", "psse-case"),
    }


@pytest.mark.parametrize("name", ["../x", "a/../x", r"a\x", "a\x00x", "C:/x", "/x", ".", "x" * 260])
def test_invalid_listed_name_is_refused(tmp_path, name):
    _manifest(tmp_path, {"files": [name]})
    with pytest.raises(ContractError) as error:
        reader.contents(tmp_path)
    assert Path(name).name[:200].__repr__()[1:-1] in str(error.value) or name[:200].__repr__()[1:-1] in str(
        error.value
    )
    assert str(tmp_path) not in str(error.value)
    if len(name) > 200:
        assert "x" * 201 not in str(error.value)


def test_absolute_name_does_not_echo_case_folder(tmp_path):
    _manifest(tmp_path, {"files": [str(tmp_path / "known.raw")]})
    with pytest.raises(ContractError, match="known.raw") as error:
        reader.contents(tmp_path)
    assert str(tmp_path) not in str(error.value)


@pytest.mark.parametrize(
    "name", ["file.raw", "manifest.json", "emt/manifest.json", "psse_v35/manifest.json", "emt/to_be_supplied.csv"]
)
def test_outside_link_is_refused_before_reading(tmp_path, name):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    outside = tmp_path / "outside"
    outside.write_text('{"case": "outside"}', encoding="utf-8")
    if name == "file.raw":
        _manifest(bundle, {"files": [name]})
    link = bundle / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    with pytest.raises(ContractError, match=rf"{re.escape(name)}.*links are refused") as error:
        reader.contents(bundle)
    assert str(tmp_path) not in str(error.value)


def test_intermediate_link_refused_even_when_listed_leaf_is_absent(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (bundle / "emt").symlink_to(outside, target_is_directory=True)
    _manifest(bundle, {"files": ["emt/absent.raw"]})
    with pytest.raises(ContractError, match="emt.*links are refused"):
        reader.contents(bundle)


@pytest.mark.skipif(not reader._DIR_FDS, reason="requires directory descriptors")
def test_manifest_read_refuses_a_link_created_after_inventory(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    _manifest(bundle, {"case": "local"})
    outside = tmp_path / "outside.json"
    outside.write_text('{"case": "outside"}', encoding="utf-8")
    original = reader._inventory

    def inventory(folder):
        result = original(folder)
        path = folder / "manifest.json"
        path.unlink()
        path.symlink_to(outside)
        return result

    monkeypatch.setattr(reader, "_inventory", inventory)
    with pytest.raises(ContractError, match=r"manifest\.json.*cannot read file"):
        reader.contents(bundle)


@pytest.mark.parametrize(
    "data",
    [b"[]", b'{"files":false}', b'{"files":[10]}', b'{"f_hz":true}', b'{"case":{}}',
     b'{"pending_verification":[false]}', b'{"case":"x","case":"y"}',
     b'{"x":' + b"[" * 80 + b"0" + b"]" * 80 + b"}"],
    ids=["array", "files-type", "file-entry", "frequency", "case", "pending", "duplicate-key", "deep"],
)
def test_wrong_manifest_shapes_are_contract_errors(tmp_path, data):
    (tmp_path / "manifest.json").write_bytes(data)
    with pytest.raises(ContractError, match="manifest.json"):
        reader.contents(tmp_path)


def test_empty_and_older_folders_remain_unknown(tmp_path):
    empty = reader.contents(tmp_path)
    assert empty.case == empty.hour == empty.f_hz == empty.complete == "unknown"
    assert empty.files == empty.missing == empty.extra == ()
    assert "contents were not checked" in empty.check_scope
    _manifest(tmp_path, {"case": "legacy"})
    (tmp_path / "old.raw").touch()
    legacy = reader.contents(tmp_path)
    assert (legacy.case, legacy.hour, legacy.f_hz, legacy.complete) == ("legacy", "unknown", "unknown", "unknown")
    entry = next(f for f in legacy.files if f.path == "old.raw")
    assert (entry.listed, legacy.extra) == ("unknown", ())


def test_missing_outer_manifest_preserves_other_pack_inventory(bundle):
    (bundle / "manifest.json").unlink()
    result = reader.contents(bundle)
    assert (result.case, result.hour, result.f_hz, result.complete) == ("TEST_HUB_h18", "unknown", 50.0, "unknown")
    assert next(f.matches for f in result.files if f.path == "psse_v35/TEST_HUB_h18.raw") == "yes"


def test_repeat_reads_leave_file_contents_and_times_unchanged(bundle):
    paths = [p for p in bundle.rglob("*") if p.is_file()]
    data = {p: p.read_bytes() for p in paths}
    for p in paths:
        os.utime(p, ns=(1_000_000_000, 2_000_000_000))
    before = {p: (p.stat().st_atime_ns, p.stat().st_mtime_ns) for p in paths}
    assert reader.contents(bundle).to_dict() == reader.contents(bundle).to_dict()
    assert all(p.stat().st_mtime_ns == before[p][1] for p in paths)
    if hasattr(os, "O_NOATIME"):
        assert all(p.stat().st_atime_ns == before[p][0] for p in paths)
    assert data == {p: p.read_bytes() for p in paths}


@pytest.mark.parametrize("source", ["disk", "manifest"])
def test_file_limit_accepts_boundary_and_refuses_next(tmp_path, monkeypatch, source):
    monkeypatch.setattr(reader, "MAX_FILES", 2)
    if source == "disk":
        for name in ("one", "two"):
            (tmp_path / name).touch()
        reader.contents(tmp_path)
        (tmp_path / "three").touch()
    else:
        _manifest(tmp_path, {"files": ["manifest.json", "one"]})
        reader.contents(tmp_path)
        _manifest(tmp_path, {"files": ["manifest.json", "one", "two"]})
    with pytest.raises(ContractError, match="file limit"):
        reader.contents(tmp_path)


def test_manifest_byte_limit_accepts_boundary_and_refuses_next(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "MAX_MANIFEST_BYTES", 4)
    path = tmp_path / "manifest.json"
    path.write_bytes(b"{}  ")
    reader.contents(tmp_path)
    path.write_bytes(b"{}   ")
    with pytest.raises(ContractError, match="manifest.json.*size limit"):
        reader.contents(tmp_path)


def test_hash_limit_is_cumulative_across_packs_and_accepts_boundary(tmp_path, monkeypatch):
    monkeypatch.setattr(reader, "MAX_HASH_BYTES", 12)
    monkeypatch.setattr(reader, "HASH_BLOCK_BYTES", 2)
    open_file = reader._open_file
    hash_reads = []

    @contextmanager
    def track_reads(folder, path):
        with open_file(folder, path) as (stream, size):
            if path.endswith(".raw"):
                stream.read = Mock(wraps=stream.read)
                hash_reads.append(stream.read)
            yield stream, size

    monkeypatch.setattr(reader, "_open_file", track_reads)
    folders = ["emt", "psse_v35"]
    for pack in folders:
        folder = tmp_path / pack
        folder.mkdir()
        (folder / "a.raw").write_bytes(b"123456")
        _manifest(folder, {"files": {"a.raw": hashlib.sha256(b"123456").hexdigest()}})
    result = reader.contents(tmp_path)
    assert [r.matches for r in result.files if r.path.endswith(".raw")] == ["yes", "yes"]
    assert [call.args for read in hash_reads for call in read.call_args_list] == [(2,)] * 6
    (tmp_path / folders[-1] / "a.raw").write_bytes(b"1234567")
    with pytest.raises(ContractError, match="hash byte limit"):
        reader.contents(tmp_path)
