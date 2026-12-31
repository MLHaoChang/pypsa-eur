"""The campus page answers whatever an imported project's own files hold, and says which of them can't be read."""

import copy
import io
import json
import zipfile

import pytest
import yaml
from fastapi import HTTPException

from services import (
    campus_electrical_service as ce,
    campus_island_cuts,
    campus_island_report,
    campus_island_sync,
)
from services import (
    campus_island_tuning,
    equipment_schedule,
    grid_code_setting,
    project_contents as pc,
)
from services.solver import island
from tests.test_campus_island_service import _config
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures

ODD = {
    "deep list": "[" * 100_000,
    "deep object": '{"a":' * 100_000,
    "digits": "9" * 5_000,
    "bytes": b"\xff\xfe\x00",
    "list": "[1]",
    "number": "5",
    "empty": "",
    "null": "null",
    "object": '{"a": 1}',
    "text": '"x"',
    "half a character": '{"\\ud800": "\\ud800"}',
    "numbers": '{"a": 1e999, "b": NaN, "requirements": {"a": Infinity}}',
}
FILES = [
    "island_sync.json",
    "dc_layout_drafted.json",
    "run/dc_layout_used.json",
    "run/campus_invest_scope.json",
]
FILES += [
    "island_study.json",
    "grid_code.json",
    "background/meta.json",
    "contingency_list/meta.json",
]
FILES += [
    "../island_config.json",
    "../grid_readiness_limits.json",
    "../island_cuts.json",
]
READERS = {
    "state": ce.get_state,
    "island": ce.get_island,
    "report": campus_island_report.island_report,
    "cuts": campus_island_cuts.get_cuts,
    "tuning": campus_island_tuning.get_settings,
    "grid code": grid_code_setting.resolve,
    "schedule": equipment_schedule.for_project,
    "background": ce.get_background,
    "contingencies": ce.get_contingency_list,
}
#: The one reader of each of these refuses it, in words; every other reader still answers.
REFUSED = {
    ("../island_cuts.json", "cuts"): "cannot be read",
    ("background/meta.json", "background"): "cannot be read",
    ("contingency_list/meta.json", "contingencies"): "cannot be read",
}


def _put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())


@pytest.mark.parametrize("name", FILES)
def test_the_campus_page_answers_with_any_file_in_its_place(hub, name):  # noqa: F811
    ce.draft(hub)
    raised = {}
    for odd, content in ODD.items():
        _put(ce.campus_dir(hub) / name, content)
        for reader, read in READERS.items():
            try:
                json.dumps(
                    read(hub), ensure_ascii=False, allow_nan=False, default=str
                ).encode()
            except HTTPException as said:
                assert REFUSED[name, reader] in str(said.detail), (odd, reader)
            except Exception as exc:  # noqa: BLE001 - every kind of failure is listed
                raised.setdefault((reader, repr(exc)[:60]), []).append(odd)
    assert not raised, raised


@pytest.mark.parametrize("odd", ["deep list", "bytes", "empty", "list", "digits"])
def test_an_island_study_that_cannot_be_read_says_so(hub, odd):  # noqa: F811
    _put(ce.campus_dir(hub) / "island_study.json", ODD[odd])
    assert (
        ce.get_island(hub)["study"]["variants"]["seamless"]["reason"]
        == island.UNREADABLE
    )


@pytest.mark.parametrize("odd", ["deep list", "bytes", "empty", "list", "object"])
def test_island_settings_that_cannot_be_read_say_so_until_new_ones_are_saved(hub, odd):  # noqa: F811
    sidecar = ce.campus_dir(hub).parent / "island_config.json"
    assert ce.get_island(hub)["config_unreadable"] is None
    _put(sidecar, ODD[odd])
    state = ce.get_island(hub)
    assert (
        state["config"] is None
        and state["config_unreadable"] == ce.ISLAND_SETTINGS_UNREADABLE
    )
    assert (
        "island_config.json (cannot be read)"
        in campus_island_report.island_report(hub)["missing"]
    )
    assert campus_island_sync.fingerprint(sidecar) not in ("none", "")
    if odd != "object":
        with pytest.raises(HTTPException) as said:
            ce.patch_island(hub, {"requirements": {}})
        assert (said.value.status_code, said.value.detail) == (
            422,
            ce.ISLAND_SETTINGS_UNREADABLE,
        )


@pytest.mark.parametrize("drafted", [False, True], ids=["no campus file", "drafted"])
@pytest.mark.parametrize("odd", ODD)
def test_saving_island_settings_replaces_the_ones_that_cannot_be_read(
    hub,  # noqa: F811
    odd,
    drafted,
):
    valid = _config()
    if drafted:
        ce.draft(hub)
        kept = {"notes": [{"reason": "kept", "unit": "g"}], "base": valid}
        _put(ce.campus_dir(hub) / campus_island_sync.SYNC_FILE, json.dumps(kept))
    _put(ce.campus_dir(hub).parent / "island_config.json", ODD[odd])
    saved = ce.save_island(hub, valid)
    assert saved["config"] == valid and saved["config_unreadable"] is None
    assert ce.get_island(hub)["config"] == valid


@pytest.mark.parametrize("odd", ODD)
def test_a_solve_refuses_island_settings_that_cannot_be_read(
    tmp_path, monkeypatch, odd
):
    from types import SimpleNamespace

    from services.pypsa_service import PyPSAService

    _put(tmp_path / "island_config.json", ODD[odd])
    here = SimpleNamespace(storage_dir=tmp_path)
    monkeypatch.setattr(PyPSAService, "solve_target_context", lambda: here)
    with pytest.raises(island.IslandRefusal) as said:
        island.load_project_island()
    assert "island_config.json" in str(said.value)
    on = SimpleNamespace(island_constraints=True, mode="lopf")
    assert isinstance(island.fingerprint_part(on, tmp_path, []), str)


@pytest.mark.parametrize("odd", ODD)
def test_an_apply_over_settings_that_cannot_be_read_updates_its_record(tmp_path, odd):
    path = tmp_path / campus_island_sync.SYNC_FILE
    _put(
        path,
        json.dumps({"notes": [{"reason": "kept", "unit": "g"}], "base": _config()}),
    )
    held = ODD[odd] if isinstance(ODD[odd], str) else ODD[odd].decode(errors="replace")
    campus_island_sync.follow_apply(path, held, json.dumps(_config()))
    assert json.loads(path.read_text())["base"] == _config()


def test_a_campus_file_is_read_once_per_version(
    hub,  # noqa: F811
    monkeypatch,
):
    own = ce.campus_dir(hub) / "campus_assets.yaml"
    ce.draft(hub)
    own.write_text(ce.get_library(hub)["yaml"] + "\n# our own\n")
    ce.run(hub, {"k": 1, "n_minus_1": False})
    first = ce.get_state(hub)
    assert first["owner_assets_count"] and not first["stale"]
    read = []
    composed = yaml.composer.Composer.get_single_node
    monkeypatch.setattr(
        yaml.composer.Composer,
        "get_single_node",
        lambda self: read.append(1) or composed(self),
    )
    assert ce.get_state(hub) == first and not read
    for path in (own, ce.campus_dir(hub) / "campus_input.yaml"):
        kept = path.read_text()
        path.write_text(kept.replace("a", "b", 1) if path == own else "campus: {}\n")
        assert ce.get_state(hub)["stale"] and read
        read.clear()
        assert ce.get_state(hub)["stale"] and not read
        path.write_text(kept)
        assert not ce.get_state(hub)["stale"]
        read.clear()


def test_no_reader_changes_what_the_readers_of_a_file_share(hub, monkeypatch):  # noqa: F811
    held = []
    outcome = ce._outcome

    def kept(read, key):
        got = outcome(read, key)
        held.append((got[0], copy.deepcopy(got[0])))
        return got

    monkeypatch.setattr(ce, "_outcome", kept)
    ce.draft(hub)
    ce.run(hub, {"k": 1, "n_minus_1": False})
    ce.get_state(hub)
    ce.owner_assets_response(hub, replacements=True)
    assert len(held) >= 5 and all(now == then for now, then in held)


def test_a_file_that_could_not_be_opened_is_tried_again(tmp_path):
    path = tmp_path / "a.yaml"
    path.write_text("x")
    tries = []

    def read(name):
        tries.append(name)
        if len(tries) == 1:
            raise PermissionError(name)
        return "read"

    with pytest.raises(PermissionError):
        ce._read_once(read, path)
    assert (
        ce._read_once(read, path) == ce._read_once(read, path) == "read"
        and len(tries) == 2
    )


def _bundle(**files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, size in files.items():
            zf.writestr(name, b" " * size)
    return zipfile.ZipFile(data)


@pytest.mark.parametrize(
    "name", ["campus_input.yaml", "campus_assets.yaml", "run/campus_assets_used.yaml"]
)
def test_a_campus_file_too_large_for_the_app_is_not_imported(name):
    name = f"campus_electrical/{name}"
    assert (
        pc.screen_members(
            _bundle(**{name: pc.MAX_YAML_BYTES, "network.nc": 3 * pc.MAX_YAML_BYTES})
        )[1]
        == []
    )
    with pytest.raises(pc.BundleRefused) as said:
        pc.screen_members(_bundle(**{name: pc.MAX_YAML_BYTES + 1}))
    assert (
        said.value.detail["error_kind"] == "bundle_too_large"
        and name in said.value.detail["message"]
    )
    assert pc.MAX_YAML_BYTES > max(ce.MAX_CAMPUS_BYTES, ce.MAX_LIBRARY_BYTES)
