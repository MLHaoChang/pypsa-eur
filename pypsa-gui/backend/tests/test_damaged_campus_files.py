"""The campus page answers whatever an imported project's own files hold, and says which of them can't be read."""

import copy
import io
import json
import random
import tracemalloc
import zipfile

import pandas as pd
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
from tests.test_campus_electrical_service import (  # noqa: F401 - fixtures
    C14_COLUMNS,
    c14_rows,
    fake_c14,
    hub,
    user_and_db,
)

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


PURCHASE_TABLES = ["", "x", b"\xff\xfe\x00", "a,b\n1,2\n", "9" * 5_000]
PURCHASE_CELLS = [
    (column, value)
    for column in (
        "units",
        "length_km",
        "invest_period",
        "build_year",
        "purchase",
        "service_to",
    )
    for value in ("text", "inf", "-inf", "1e300", "9" * 400)
] + [("units", ""), ("invest_period", "")]


UNREADABLE = (
    "The purchase table of this campus run cannot be read. Run the campus study again."
)


def _purchase_table(case):
    if not isinstance(case, tuple):
        return case
    rows = pd.DataFrame(c14_rows(), columns=C14_COLUMNS).astype(object)
    rows.loc[rows["status"] == "chosen", case[0]] = case[1]
    return rows.to_csv(index=False)


@pytest.mark.parametrize(
    "case",
    [*PURCHASE_TABLES, *PURCHASE_CELLS],
    ids=map(str, range(len(PURCHASE_TABLES) + len(PURCHASE_CELLS))),
)
def test_a_purchase_table_that_cannot_be_read_is_refused(tmp_path, case):
    table = tmp_path / ce.cs.INVESTMENT_CSV
    _put(table, _purchase_table(("units", 2)))
    assert len(ce._purchases(table)) == len(c14_rows())
    _put(table, _purchase_table(case))
    with pytest.raises(HTTPException) as refused:
        ce._purchases(table)
    assert (refused.value.status_code, refused.value.detail) == (422, UNREADABLE)


def test_the_campus_page_says_that_the_purchase_table_cannot_be_read(hub):  # noqa: F811
    ce.draft(hub)
    ce.run(hub, {"k": 1})
    table = fake_c14(hub, c14_rows()) / ce.cs.INVESTMENT_CSV
    assert ce.get_state(hub)["owner_assets_count"] > 0
    for case in ("", ("units", "text"), ("service_to", "inf")):
        _put(table, _purchase_table(case))
        state = ce.get_state(hub)
        json.dumps(state, allow_nan=False, default=str)
        assert state["results"]["purchases"] == {"error": UNREADABLE}
        assert state["results"]["investment"] is None
        assert state["owner_assets_unresolved"] == 0
        assert state["owner_assets_count"] is None
        assert state["owner_assets_error"] == UNREADABLE.split(".")[0]
        with pytest.raises(HTTPException) as refused:
            ce.owner_assets_response(hub)
        assert refused.value.detail == UNREADABLE


def test_a_purchase_table_with_fewer_columns_is_shown_and_not_counted(tmp_path):
    table = tmp_path / ce.cs.INVESTMENT_CSV
    _put(table, "need,status,reason,asset\ntransformer,kept,,one\n")
    assert list(ce._purchases(table, counted=False)["asset"]) == ["one"]
    with pytest.raises(HTTPException) as refused:
        ce._purchases(table)
    assert refused.value.detail == UNREADABLE


def _nested(levels, inside=""):
    return "[" * levels + inside + "]" * levels


@pytest.mark.parametrize(
    "name",
    [
        "metadata.json",
        "campus_electrical/run/campus_invest_scope.json",
        "uploads/A.JSON",
    ],
)
def test_a_bundle_file_with_too_many_levels_is_not_imported(name):
    def bundle(content):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(name, content)
        return zipfile.ZipFile(data)

    most = pc.MAX_JSON_DEPTH
    fine = [
        _nested(most),
        "[" + _nested(most - 1) + "," + _nested(most - 1) + "]",
        json.dumps({"a": "[" * 500, "b": '\\"' + "{" * 500, "c": "\\"}),
        "not json",
        "\\ [\\",
        '"open \\',
        "",
        "x" * (1 << 20) + _nested(3),
        json.dumps({"a": "line\n" + "[" * 500, "b": "\n" * 500}),
    ]
    for content in fine:
        assert pc.screen_members(bundle(content)) == ([name], [])
    for content in (
        _nested(most + 1),
        _nested(100_000),
        '{"a":' * 5_000,
        json.dumps({"a": "]" * 500}) + _nested(most + 1),
        '{"a": "line\\n", "b": ' + _nested(most) + "}",
        ('{"a": "\\"\u2230", "b": ' + _nested(most) + "}").encode("utf-16"),
        _nested(most + 1).encode("utf-16"),
    ):
        with pytest.raises(pc.BundleRefused) as said:
            pc.screen_members(bundle(content))
        assert said.value.detail["error_kind"] == "bundle_corrupt"
        assert name in said.value.detail["message"]


def test_json_lines_are_counted_line_by_line():
    def nested(name, content):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as zf:
            zf.writestr(name, content)
        with zipfile.ZipFile(data) as zf:
            return pc._nested(zf, zf.getinfo(name))

    torn = '{"a": [\n' * 200
    assert nested("a.jsonl", torn) == 2
    assert nested("a.json", torn) == 400
    assert nested("a.jsonl", "{}\n" + _nested(7) + "\n{}") == 7


def _marks_as_parsed(content):
    """The levels ``json`` meets in ``content``, which it can read."""
    value = json.loads(content)
    deepest, now = 0, [(value, 1)]
    while now:
        value, level = now.pop()
        if isinstance(value, (dict, list)):
            deepest = max(deepest, level)
            now += [
                (v, level + 1)
                for v in (value.values() if isinstance(value, dict) else value)
            ]
    return deepest


@pytest.mark.parametrize("piece", [1, 2, 7, 1 << 20])
def test_the_levels_are_the_ones_of_the_file_however_it_is_split(monkeypatch, piece):
    monkeypatch.setattr(pc, "_CHUNK", piece)
    draw = random.Random(piece)

    def value(left):
        kind = draw.randrange(4) if left else 3
        if kind == 0:
            return [value(left - 1) for _ in range(draw.randrange(4))]
        if kind == 1:
            return {text(): value(left - 1) for _ in range(draw.randrange(4))}
        return text() if kind == 2 else 5

    def text():
        return "".join(
            draw.choice('[]{}"\\\n\r\u2230\u5b22a') for _ in range(draw.randrange(9))
        )

    for _ in range(100):
        ascii_only = draw.random() < 0.5
        content = json.dumps(value(6), ensure_ascii=ascii_only)
        for code in ("utf-8", "utf-16", "utf-16-be", "utf-32"):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as zf:
                zf.writestr("a.json", content.encode(code))
                zf.writestr("a.jsonl", content.encode(code))
            for name in ("a.json", "a.jsonl"):
                assert pc._nested(
                    zf := zipfile.ZipFile(data), zf.getinfo(name)
                ) == _marks_as_parsed(content)


@pytest.mark.parametrize("inside", ["[", '\\"', '","', "[]", "\n"])
def test_a_large_file_is_counted_in_little_memory(inside):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as zf:
        content = inside * (20_000_000 // len(inside))
        zf.writestr("uploads/a.jsonl", content if inside == "[]" else '"' + content)
    tracemalloc.start()
    try:
        assert pc.screen_members(zipfile.ZipFile(data)) == (["uploads/a.jsonl"], [])
        assert tracemalloc.get_traced_memory()[1] < 150e6
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("name", ["uploads/" + "n" * 300, "uploads/a\x1b[31m\n\u202eb"])
def test_a_refusal_shows_the_files_name_as_a_sentence_can_hold_it(name):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as zf:
        zf.writestr(name + ".json", _nested(pc.MAX_JSON_DEPTH + 1))
    with pytest.raises(pc.BundleRefused) as said:
        pc.screen_members(zipfile.ZipFile(data))
    message = said.value.detail["message"]
    assert message.isprintable() and "uploads/" in message and len(message) < 180
