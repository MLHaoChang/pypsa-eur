# ruff: noqa: F811
"""A3.6 (AA 43d): the decision-study record tools are read back from the
study's own sidecar. A successful return whose store is not the one the request
asks for is not completed; the request is bound to its own project and study
id, so a look-alike never stands in for it."""

import json
import logging
import threading
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from harness import decision_study_readback as ds
from harness import effect_map, outcomes
from services import chat_tools, project_registry
from tests.study_s4_support import enable_studies

TOOLS = {"update_decision_study", "set_study_parameter", "delete_decision_study"}
DEFERRED = {
    "start_decision_study",
    "abort_decision_study",
    "run_decision_study",
    "set_study_criterion",
    "reset_study_criterion",
    "set_study_boundary",
    "update_meta",
}
EFF = "battery_inverter_efficiency"  # unit "per unit", domain (0, 1]
LIFE = "battery_inverter_lifetime_years"  # unit "years"


@pytest.fixture
def studies_on(monkeypatch):
    yield from enable_studies(monkeypatch)


def _dir(name):
    with chat_tools._acting() as (db, user):
        return project_registry.project_dir(
            project_registry.find_project(db, user, name)
        )


def _make(api_project, name, title="Mine"):
    project = api_project(name)
    sid = chat_tools.start_decision_study(project, "custom_q", title, {})["study_id"]
    return SimpleNamespace(name=project, sid=sid, dir=_dir(project))


@pytest.fixture
def st(client, api_project, studies_on):
    return _make(api_project, "ds-one")


def _path(st, sid=None, kind=None):
    tail = f"{sid or st.sid}{'.' + kind if kind else ''}.json"
    return st.dir / "studies" / tail


def _rec(st, sid=None):
    return json.loads(_path(st, sid).read_text())


def _put(st, rec, sid=None):
    _path(st, sid).write_text(json.dumps(rec))


def _args(st, tool, **more):
    base = {"project": st.name, "study_id": st.sid}
    return {**base, **more}


def _go(st, tool, **more):
    """Note, call the tool, project: the loop's own sequence."""
    args = _args(st, tool, **more)
    note = outcomes.note_write(tool, args)
    getattr(chat_tools, tool)(**args)
    return outcomes.project_write(note)


def _verdict(note, mutate=None):
    if mutate:
        mutate()
    return outcomes.project_write(note)


def _row(st, key=EFF):
    return next(r for r in _rec(st)["ledger"]["rows"] if r["key"] == key)


def _edit_row(st, key=EFF, **fields):
    rec = _rec(st)
    row = next(r for r in rec["ledger"]["rows"] if r["key"] == key)
    row.update(fields)
    _put(st, rec)


def _param(st, key=EFF, value=0.9, unit="per unit", **more):
    return {"key": key, "value": value, "unit": unit, **more}


def _noted(st, tool, **more):
    return outcomes.note_write(tool, _args(st, tool, **more))


def _ok(v):
    return (v["outcome"], v["reason"])


# ── wiring ──────────────────────────────────────────────────────────────────


def test_the_tools_read_back_and_the_deferred_ones_stay_unverified():
    assert outcomes.DECISION_STUDY_TOOLS == TOOLS
    assert TOOLS <= outcomes.WRITE_TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
    for tool in DEFERRED & set(effect_map.EFFECTS):
        assert effect_map.EFFECTS[tool] == "unverified", tool


def test_the_loop_dispatch_reaches_the_adapter_for_each_tool(monkeypatch):
    seen = []
    verdict = {"outcome": "failed", "reason": None}
    monkeypatch.setattr(
        ds, "note", lambda tool, args: seen.append(("note", tool)) or {"tool": tool}
    )
    monkeypatch.setattr(
        ds, "project", lambda n: seen.append(("project", n["tool"])) or verdict
    )
    monkeypatch.setattr(
        ds, "project_raised", lambda n: seen.append(("raised", n["tool"])) or verdict
    )
    for tool in sorted(TOOLS):
        note = outcomes.note_write(tool, {})
        assert outcomes.project_write(note)["outcome"] == "failed"
        assert outcomes.project_raised(note)["outcome"] == "failed"
    assert sorted(seen) == sorted(
        (kind, tool) for tool in TOOLS for kind in ("note", "project", "raised")
    )


# ── set_study_parameter ─────────────────────────────────────────────────────


def test_a_parameter_edit_reads_completed_and_a_second_identical_one_too(st):
    assert _ok(_go(st, "set_study_parameter", **_param(st))) == ("completed", None)
    row = _row(st)
    assert (row["value"], row["unit"], row["provenance"], row["status"]) == (
        0.9,
        "per unit",
        "user",
        "customised",
    )
    assert row["source"] == "User entry"
    # The route rewrites the record (changed_at moves), so an identical edit is a write.
    assert _ok(_go(st, "set_study_parameter", **_param(st))) == ("completed", None)


def test_a_given_source_is_the_stored_source_and_an_empty_one_is_user_entry(st):
    assert _ok(_go(st, "set_study_parameter", **_param(st, source="owner"))) == (
        "completed",
        None,
    )
    assert _row(st)["source"] == "owner"
    assert _ok(_go(st, "set_study_parameter", **_param(st, source=""))) == (
        "completed",
        None,
    )
    assert _row(st)["source"] == "User entry"


def test_a_unit_with_spaces_is_stored_as_the_rows_own(st):
    assert _ok(_go(st, "set_study_parameter", **_param(st, unit=" per unit "))) == (
        "completed",
        None,
    )


@pytest.mark.parametrize(
    "field, wrong",
    [
        ("value", 0.5),
        ("unit", "kg"),
        ("provenance", "library"),
        ("status", "default"),
        ("source", "elsewhere"),
    ],
)
def test_a_row_that_is_not_the_edit_does_not_read_completed(st, field, wrong):
    args = _args(st, "set_study_parameter", **_param(st))
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)
    verdict = _verdict(note, lambda: _edit_row(st, **{field: wrong}))
    assert _ok(verdict) == ("uncertain", "not_as_requested")


def test_an_int_stored_for_a_float_value_is_not_the_edit(st):
    args = _args(
        st, "set_study_parameter", **_param(st, key=LIFE, value=10.0, unit="years")
    )
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)
    verdict = _verdict(note, lambda: _edit_row(st, LIFE, value=True))
    assert _ok(verdict) == ("uncertain", "not_as_requested")


def test_a_return_that_wrote_nothing_reads_failed(st):
    note = _noted(st, "set_study_parameter", **_param(st))
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_row_already_holding_the_value_with_no_rewrite_is_nothing_changed(st):
    _go(st, "set_study_parameter", **_param(st))
    note = _noted(st, "set_study_parameter", **_param(st))
    assert _ok(outcomes.project_write(note)) == ("failed", "nothing_changed")


@pytest.mark.parametrize(
    "more",
    [
        _param(None, key="no_such_row"),
        _param(None, unit="kg"),
        _param(None, value=0.0),
        _param(None, value=float("nan")),
        _param(None, value=float("inf")),
        _param(None, value="x"),
        _param(None, key=""),
    ],
    ids=[
        "unknown_key",
        "wrong_unit",
        "out_of_domain",
        "nan",
        "inf",
        "not_a_number",
        "empty_key",
    ],
)
def test_a_refused_edit_reads_failed_whether_the_tool_raises_or_returns(st, more):
    note = _noted(st, "set_study_parameter", **more)
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_an_unrelated_bad_row_does_not_change_the_verdict(st):
    args = _args(st, "set_study_parameter", **_param(st))
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)

    def poison():
        rec = _rec(st)
        rows = rec["ledger"]["rows"]
        rows += ["junk", 3, None, {"key": LIFE, "value": float("nan")}]
        rows[0] = {"no": "key"}
        _put(st, rec)

    assert _ok(_verdict(note, poison)) == ("completed", None)


def test_a_non_finite_number_in_the_judged_row_reads_uncertain(st):
    args = _args(st, "set_study_parameter", **_param(st))
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)
    verdict = _verdict(note, lambda: _edit_row(st, value=float("nan")))
    assert _ok(verdict) == ("uncertain", "readback_failed")


def test_two_rows_of_the_key_read_uncertain(st):
    args = _args(st, "set_study_parameter", **_param(st))
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)

    def twin():
        rec = _rec(st)
        rec["ledger"]["rows"].append(dict(_row(st)))
        _put(st, rec)

    assert _ok(_verdict(note, twin)) == ("uncertain", "ambiguous_row")


@pytest.mark.parametrize(
    "ledger", [[], "x", {"rows": "x"}], ids=["list", "str", "rows_str"]
)
def test_a_ledger_that_is_not_a_table_of_rows_reads_uncertain(st, ledger):
    args = _args(st, "set_study_parameter", **_param(st))
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)

    def bad():
        rec = _rec(st)
        rec["ledger"] = ledger
        _put(st, rec)

    assert _ok(_verdict(note, bad)) == ("uncertain", "unreadable")


# ── update_decision_study ───────────────────────────────────────────────────


def test_an_update_reads_completed_and_keeps_the_other_intake_keys(st):
    chat_tools.update_decision_study(st.name, st.sid, intake={"keep": {"a": 1}})
    out = _go(st, "update_decision_study", name="Renamed", intake={"load": {"x": 2}})
    assert _ok(out) == ("completed", None)
    rec = _rec(st)
    assert rec["name"] == "Renamed" and rec["intake"] == {
        "keep": {"a": 1},
        "load": {"x": 2},
    }


def test_a_settings_edit_reads_completed(st):
    out = _go(st, "update_decision_study", settings={"currency_year": 2030})
    assert _ok(out) == ("completed", None)
    assert _rec(st)["currency_year"] == 2030


def test_a_step_patch_reads_completed(st):
    out = _go(st, "update_decision_study", step="load", intake={"load": {"x": 1}})
    assert _ok(out) == ("completed", None)


@pytest.mark.parametrize(
    "more",
    [{}, {"intake": {}}, {"settings": {}}, {"intake": {}, "settings": {}}],
    ids=["nothing", "empty_intake", "empty_settings", "both_empty"],
)
def test_an_update_that_carries_nothing_reads_failed(st, more):
    assert _ok(_go(st, "update_decision_study", **more)) == (
        "failed",
        "nothing_to_change",
    )


@pytest.mark.parametrize(
    "mutate, expected",
    [
        (lambda r: r.update(name="Other"), ("uncertain", "not_as_requested")),
        (lambda r: r["intake"].update(a=2), ("uncertain", "not_as_requested")),
        (lambda r: r["intake"].update(a=True), ("uncertain", "not_as_requested")),
        (lambda r: r["intake"].pop("a"), ("uncertain", "not_as_requested")),
        (lambda r: r.update(currency_year=1999), ("uncertain", "not_as_requested")),
    ],
    ids=["name", "intake_value", "intake_bool_for_int", "intake_missing", "settings"],
)
def test_a_record_that_is_not_the_update_does_not_read_completed(st, mutate, expected):
    more = {"name": "New", "intake": {"a": 1}, "settings": {"currency_year": 2030}}
    args = _args(st, "update_decision_study", **more)
    note = outcomes.note_write("update_decision_study", args)
    chat_tools.update_decision_study(**args)

    def bad():
        rec = _rec(st)
        mutate(rec)
        _put(st, rec)

    assert _ok(_verdict(note, bad)) == expected


def test_an_update_that_wrote_nothing_reads_failed_not_as_requested(st):
    note = _noted(st, "update_decision_study", name="New")
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_an_update_whose_values_already_hold_without_a_rewrite_is_nothing_changed(st):
    chat_tools.update_decision_study(st.name, st.sid, name="New")
    note = _noted(st, "update_decision_study", name="New")
    assert _ok(outcomes.project_write(note)) == ("failed", "nothing_changed")
    # a rewrite with the same values is a write: the stamp moved
    assert _ok(_go(st, "update_decision_study", name="New")) == ("completed", None)


@pytest.mark.parametrize(
    "more",
    [
        {"name": ""},
        {"name": "x" * 121},
        {"step": "load"},
        {"step": "load", "intake": {"other": 1}},
        {"intake": {"load": {"csv_text": "a"}}},
        {"settings": {"currency_year": 1}},
        {"settings": {"perspective": "owner_operator_x"}},
    ],
    ids=[
        "empty_name",
        "long_name",
        "step_alone",
        "step_other_key",
        "csv_text",
        "year",
        "perspective",
    ],
)
def test_a_refused_update_reads_failed(st, more):
    note = _noted(st, "update_decision_study", **more)
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_an_update_the_validator_refuses_with_an_unexpected_status_reads_uncertain(
    st, monkeypatch
):
    from routers import studies as R

    def boom(*_a, **_k):
        raise HTTPException(500, "library")

    monkeypatch.setattr(R, "_patched_study", boom)
    note = _noted(st, "update_decision_study", name="New")
    assert _ok(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_disabled_study_feature_reads_failed_for_both_writes(st, monkeypatch):
    from routers import studies as R

    def off():
        raise HTTPException(404, "off")

    monkeypatch.setattr(R, "require_decision_studies_enabled", off)
    for tool, more in (
        ("update_decision_study", {"name": "New"}),
        ("set_study_parameter", _param(st)),
    ):
        note = _noted(st, tool, **more)
        assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── delete_decision_study ───────────────────────────────────────────────────


def _aux(st, *kinds):
    for kind in kinds:
        _path(st, kind=kind).write_text("{}")


def test_a_delete_reads_completed_and_removes_the_aux_records(st):
    _aux(
        st,
        "findings",
        "run",
        "tornado",
        "report",
        "supply_architectures",
        "system_type_map",
    )
    assert _ok(_go(st, "delete_decision_study")) == ("completed", None)
    assert not any(p.name.startswith(st.sid) for p in (st.dir / "studies").iterdir())


@pytest.mark.parametrize(
    "kind",
    ["findings", "run", "tornado", "report", "supply_architectures", "system_type_map"],
)
def test_a_record_gone_with_an_aux_left_is_partial(st, kind):
    note = _noted(st, "delete_decision_study")
    chat_tools.delete_decision_study(st.name, st.sid)
    verdict = _verdict(note, lambda: _aux(st, kind))
    assert verdict["outcome"] == "partial" and verdict["reason"] == "not_all_removed"
    assert verdict["paths_extra"] == [kind]


def test_a_delete_of_a_missing_study_is_nothing_to_delete(st):
    other = "0" * 32
    note = outcomes.note_write(
        "delete_decision_study", {"project": st.name, "study_id": other}
    )
    assert _ok(outcomes.project_write(note)) == ("failed", "nothing_to_delete")


def test_a_record_still_there_reads_failed(st):
    note = _noted(st, "delete_decision_study")
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_record_edited_and_still_there_is_not_deleted(st):
    note = _noted(st, "delete_decision_study")

    def touch():
        rec = _rec(st)
        rec["name"] = "edited"
        _put(st, rec)

    # the record moved under the note: not "the same record still there"
    assert _ok(_verdict(note, touch)) == ("uncertain", "not_as_requested")


def test_a_record_recreated_under_the_same_id_is_not_a_real_delete_that_failed(st):
    note = _noted(st, "delete_decision_study")

    def recreate():
        rec = _rec(st)
        _path(st, st.sid).unlink()
        _put(st, rec)  # same id, a new file

    assert _ok(_verdict(note, recreate)) == ("uncertain", "not_as_requested")


def test_a_record_that_did_not_move_and_is_still_there_is_failed(st):
    note = _noted(st, "delete_decision_study")
    assert _ok(_verdict(note, lambda: None)) == ("failed", "not_as_requested")


def test_another_study_gone_or_present_changes_nothing(st):
    other = chat_tools.start_decision_study(st.name, "custom_q", "Twin", {})["study_id"]
    note = _noted(st, "delete_decision_study")
    chat_tools.delete_decision_study(st.name, st.sid)
    assert _ok(outcomes.project_write(note)) == ("completed", None)
    assert _path(st, other).exists()
    # deleting another study leaves the requested one present
    third = chat_tools.start_decision_study(st.name, "custom_q", "Third", {})[
        "study_id"
    ]
    note = outcomes.note_write(
        "delete_decision_study", {"project": st.name, "study_id": third}
    )
    chat_tools.delete_decision_study(st.name, other)
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── identity ────────────────────────────────────────────────────────────────


def test_a_same_id_study_in_another_project_is_not_the_request(
    client, api_project, studies_on
):
    one, two = _make(api_project, "ds-a"), _make(api_project, "ds-b")
    _path(two, one.sid)  # no-op: ids are unique, so copy one's record into two
    (two.dir / "studies" / f"{one.sid}.json").write_text(_path(one).read_text())
    note = _noted(one, "update_decision_study", name="Renamed")
    # the write lands on project two's twin, not on the requested project
    twin = _rec(two, one.sid)
    twin["name"] = "Renamed"
    _put(two, twin, one.sid)
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")
    note = _noted(one, "delete_decision_study")
    _path(two, one.sid).unlink()
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_look_alike_study_in_the_same_project_is_not_the_request(st):
    twin = chat_tools.start_decision_study(st.name, "custom_q", "Mine", {})["study_id"]
    note = _noted(st, "update_decision_study", name="Renamed")
    chat_tools.update_decision_study(st.name, twin, name="Renamed")
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")
    note = _noted(st, "set_study_parameter", **_param(st))
    chat_tools.set_study_parameter(st.name, twin, EFF, 0.9, "per unit")
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_record_that_holds_another_study_reads_uncertain(st):
    other = chat_tools.start_decision_study(st.name, "custom_q", "Other", {})[
        "study_id"
    ]
    note = _noted(st, "update_decision_study", name="Other")
    _path(st).write_text(_path(st, other).read_text())
    assert _ok(outcomes.project_write(note)) == ("uncertain", "unreadable")


@pytest.mark.parametrize(
    "sid",
    ["../x", "A" * 32, "abc", "", None, 5, "0" * 31 + "/", "0" * 32 + "\n"],
    ids=["traversal", "upper", "short", "empty", "none", "int", "slash", "newline"],
)
def test_a_bad_study_id_reads_failed(st, sid):
    for tool in sorted(TOOLS):
        note = outcomes.note_write(
            tool, {"project": st.name, "study_id": sid, "name": "x"}
        )
        assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


@pytest.mark.parametrize(
    "project", ["no-such-project", None, 3, ""], ids=["unknown", "none", "int", "empty"]
)
def test_an_unknown_project_reads_failed(st, project):
    for tool in sorted(TOOLS):
        note = outcomes.note_write(tool, {"project": project, "study_id": st.sid})
        assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── unreadable is never absent ──────────────────────────────────────────────


def test_a_directory_where_the_record_is_expected_reads_uncertain(st):
    for tool, more in (
        ("update_decision_study", {"name": "x"}),
        ("set_study_parameter", _param(st)),
        ("delete_decision_study", {}),
    ):
        path = _path(st)
        saved = path.read_text()
        path.unlink()
        path.mkdir()
        try:
            note = _noted(st, tool, **more)
            verdict = outcomes.project_write(note)
        finally:
            path.rmdir()
            path.write_text(saved)
        assert verdict["outcome"] == "uncertain", tool


def test_a_directory_that_appears_after_the_call_reads_uncertain(st):
    for tool, more in (
        ("update_decision_study", {"name": "x"}),
        ("set_study_parameter", _param(st)),
        ("delete_decision_study", {}),
    ):
        note = _noted(st, tool, **more)

        def swap():
            _path(st).unlink()
            _path(st).mkdir()

        verdict = _verdict(note, swap)
        _path(st).rmdir()
        _path(st).write_text("{}")  # restore a file shape for the next round
        assert verdict["outcome"] == "uncertain", tool
        _path(st).unlink()
        _put(st, {"study_id": st.sid, "name": "n"})


def test_a_directory_in_place_of_an_aux_record_reads_uncertain(st):
    note = _noted(st, "delete_decision_study")
    chat_tools.delete_decision_study(st.name, st.sid)
    verdict = _verdict(note, lambda: _path(st, kind="run").mkdir())
    assert _ok(verdict) == ("uncertain", "unreadable")


@pytest.mark.parametrize(
    "text",
    ["{not json", "", "￾"],
    ids=["bad_json", "empty", "bom_char"],
)
def test_a_record_that_is_not_json_reads_uncertain(st, text):
    note = _noted(st, "update_decision_study", name="New")
    chat_tools.update_decision_study(st.name, st.sid, name="New")
    assert _ok(_verdict(note, lambda: _path(st).write_text(text))) == (
        "uncertain",
        "unreadable",
    )


def test_a_record_that_is_not_utf8_reads_uncertain(st):
    note = _noted(st, "update_decision_study", name="New")
    chat_tools.update_decision_study(st.name, st.sid, name="New")
    assert _ok(_verdict(note, lambda: _path(st).write_bytes(b"\xff\xfe\x00{"))) == (
        "uncertain",
        "unreadable",
    )


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_a_non_finite_number_is_judged_only_where_the_request_looks(st, value):
    args = _args(st, "update_decision_study", intake={"a": 1})
    note = outcomes.note_write("update_decision_study", args)
    chat_tools.update_decision_study(**args)
    text = _path(st).read_text().rstrip().rstrip("}") + f', "other": {value}}}'
    assert _ok(_verdict(note, lambda: _path(st).write_text(text))) == (
        "completed",
        None,
    )
    rec = _rec(st)
    rec["intake"]["a"] = None
    _put(st, rec)
    text = _path(st).read_text().replace('"a": null', f'"a": {value}')
    assert _ok(_verdict(note, lambda: _path(st).write_text(text))) == (
        "uncertain",
        "readback_failed",
    )


def test_a_deeply_nested_record_reads_uncertain(st):
    note = _noted(st, "update_decision_study", name="New")
    chat_tools.update_decision_study(st.name, st.sid, name="New")
    deep = "[" * 100000 + "]" * 100000
    text = _path(st).read_text().rstrip().rstrip("}") + f', "x": {deep}}}'
    assert _ok(_verdict(note, lambda: _path(st).write_text(text))) == (
        "uncertain",
        "readback_failed",
    )


def test_a_deeply_nested_requested_key_reads_uncertain(st):
    args = _args(st, "update_decision_study", intake={"a": 1})
    note = outcomes.note_write("update_decision_study", args)
    chat_tools.update_decision_study(**args)
    rec = _rec(st)
    rec["intake"]["a"] = 0
    text = json.dumps(rec).replace('"a": 0', '"a": ' + "[" * 100000 + "]" * 100000)
    assert _ok(_verdict(note, lambda: _path(st).write_text(text))) == (
        "uncertain",
        "readback_failed",
    )


def test_a_poisoned_unrelated_study_does_not_change_the_verdict(st):
    twin = chat_tools.start_decision_study(st.name, "custom_q", "Twin", {})["study_id"]
    (st.dir / "studies" / "junk.json").mkdir()
    _path(st, twin).write_text("{bad")
    (st.dir / "studies" / f"{twin}.findings.json").mkdir()
    deep = "[" * 100000 + "]" * 100000
    (st.dir / "studies" / ("1" * 32 + ".json")).write_text(deep)
    assert _ok(_go(st, "update_decision_study", name="Renamed")) == ("completed", None)
    assert _ok(_go(st, "set_study_parameter", **_param(st))) == ("completed", None)
    assert _ok(_go(st, "delete_decision_study")) == ("completed", None)


def test_a_studies_entry_that_is_a_file_is_the_stores_not_found(st):
    import shutil

    shutil.rmtree(st.dir / "studies")
    (st.dir / "studies").write_text("x")
    for tool, expected in (
        ("update_decision_study", ("failed", "not_as_requested")),
        ("set_study_parameter", ("failed", "not_as_requested")),
        ("delete_decision_study", ("failed", "nothing_to_delete")),
    ):
        note = _noted(st, tool, name="x")
        assert _ok(outcomes.project_write(note)) == expected


def test_a_busy_store_lock_reads_uncertain(st, monkeypatch):
    from harness import campus_file_readback as cf
    from services.study import store

    monkeypatch.setattr(cf, "_LOCK_WAIT_S", 0.05)
    note = _noted(st, "update_decision_study", name="New")
    chat_tools.update_decision_study(st.name, st.sid, name="New")
    held, release = threading.Event(), threading.Event()

    def hold():
        with store.WRITE_LOCK:
            held.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(5)
    try:
        verdict = outcomes.project_write(note)
        before = outcomes.note_write("update_decision_study", _args(st, "u", name="x"))
    finally:
        release.set()
        thread.join()
    assert _ok(verdict) == ("uncertain", "readback_failed")
    assert before == {"tool": "update_decision_study", "error": True}


# ── the raised path ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "tool, more",
    [
        ("update_decision_study", {"name": "New"}),
        ("set_study_parameter", {"key": EFF, "value": 0.9, "unit": "per unit"}),
        ("delete_decision_study", {}),
    ],
)
def test_a_raised_call_reads_failed_only_when_the_record_is_unchanged(st, tool, more):
    note = _noted(st, tool, **more)
    assert outcomes.project_raised(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": None,
    }
    getattr(chat_tools, tool)(**_args(st, tool, **more))
    out = outcomes.project_raised(note)
    assert (out["outcome"], out["reason"]) == ("uncertain", "changed_before_error")


@pytest.mark.parametrize(
    "state, reason",
    [("dir", "no_submission"), ("corrupt", "unreadable"), ("other_id", "unreadable")],
)
def test_a_raised_call_with_an_unreadable_record_reads_uncertain(st, state, reason):
    path = _path(st)
    path.unlink()
    if state == "dir":
        path.mkdir()
    elif state == "corrupt":
        path.write_text("{bad")
    else:
        path.write_text(json.dumps({"study_id": "0" * 32}))
    # unreadable before the call and after it: unchanged, but never failed
    note = _noted(st, "update_decision_study", name="New")
    out = outcomes.project_raised(note)
    assert (out["outcome"], out["reason"]) == ("uncertain", reason)


def test_a_raised_call_with_no_note_or_a_failed_read_keeps_that_reason(st, monkeypatch):
    assert outcomes.project_raised(None) is None
    note = _noted(st, "update_decision_study", name="New")
    monkeypatch.setattr(ds, "_record", lambda *a: (_ for _ in ()).throw(OSError("x")))
    assert outcomes.project_raised(note)["reason"] == "readback_failed"


# ── the catch-alls log once, with the traceback ─────────────────────────────


def _warn(caplog):
    records = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(records) == 1 and records[0].exc_info
    return records[0]


def test_a_note_that_cannot_be_made_logs_once_and_reads_uncertain(
    st, monkeypatch, caplog
):
    monkeypatch.setattr(ds, "_resolve", lambda *_a: 1 / 0)
    with caplog.at_level(logging.WARNING, logger=ds.logger.name):
        note = _noted(st, "update_decision_study", name="x")
    assert note == {"tool": "update_decision_study", "error": True}
    _warn(caplog)
    assert _ok(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_read_that_cannot_be_made_logs_once(st, monkeypatch, caplog):
    note = _noted(st, "update_decision_study", name="x")
    monkeypatch.setattr(ds, "_record", lambda *_a: 1 / 0)
    with caplog.at_level(logging.WARNING, logger=ds.logger.name):
        assert ds.read(note) == {"error": "readback_failed"}
    _warn(caplog)


def test_a_classify_catch_all_logs_exactly_one_record(st, monkeypatch, caplog):
    note = _noted(st, "update_decision_study", name="x")
    read_ = ds.read(note)
    monkeypatch.setattr(ds, "_judge_update", lambda *_a: 1 / 0)
    with caplog.at_level(logging.WARNING, logger=ds.logger.name):
        verdict = ds.classify(note, read_)
    assert verdict == {"outcome": "uncertain", "reason": "readback_failed"}
    _warn(caplog)


def test_no_note_and_a_bad_read_never_raise(st):
    assert ds.classify(None, {"after": None}) == {
        "outcome": "uncertain",
        "reason": "no_submission",
    }
    note = _noted(st, "update_decision_study", name="x")
    assert ds.classify(note, None)["reason"] == "readback_failed"
    assert ds.classify(note, {"error": "x"})["reason"] == "readback_failed"
    assert ds.read(None) == {"error": "no_note"}
    assert ds.read({"error": True}) == {"error": "no_note"}


def test_a_note_without_a_project_row_reads_failed_not_a_crash(client, studies_on):
    note = outcomes.note_write(
        "delete_decision_study", {"project": "x", "study_id": "0" * 32}
    )
    assert note == {"tool": "delete_decision_study", "refused": True}
    assert ds.read(note) == {"after": None}
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


@pytest.mark.parametrize("error", ["not_found", "unreadable"])
def test_a_study_that_cannot_be_loaded_for_the_note_reads_uncertain(
    st, monkeypatch, error
):
    from services.study import store

    raised = store.StudyNotFound if error == "not_found" else store.StudyUnreadable

    def boom(*_a):
        raise raised("x")

    monkeypatch.setattr(store, "load_study", boom)
    for tool, more in (
        ("update_decision_study", {"name": "x"}),
        ("set_study_parameter", _param(st)),
    ):
        note = _noted(st, tool, **more)
        assert note == {"tool": tool, "error": True}


def test_a_library_that_cannot_seed_refuses_the_edit(st, monkeypatch):
    from routers import studies as R
    from services.study import library as study_library

    def boom(*_a, **_k):
        raise study_library.LibraryError("no library")

    monkeypatch.setattr(R, "_ledger_after", boom)
    note = _noted(st, "set_study_parameter", **_param(st))
    assert _ok(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_ledger_route_error_with_a_server_status_reads_uncertain(st, monkeypatch):
    from routers import studies as R

    def boom(*_a, **_k):
        raise HTTPException(500, "library")

    monkeypatch.setattr(R, "_current_ledger", boom)
    note = _noted(st, "set_study_parameter", **_param(st))
    assert _ok(outcomes.project_write(note)) == ("uncertain", "no_submission")


# ── probes added from the mutant run ────────────────────────────────────────


@pytest.mark.parametrize(
    "project", [[], {}, ["x"]], ids=["list", "dict", "list_of_str"]
)
def test_a_project_that_is_not_a_name_is_refused_without_a_lookup(st, project):
    for tool in sorted(TOOLS):
        note = outcomes.note_write(tool, {"project": project, "study_id": st.sid})
        assert note == {"tool": tool, "refused": True}


def test_a_disabled_study_feature_is_a_refusal_even_when_the_record_then_matches(
    st, monkeypatch
):
    from routers import studies as R

    on = R.require_decision_studies_enabled

    def off():
        raise HTTPException(404, "off")

    for tool, more in (
        ("update_decision_study", {"name": "New"}),
        ("set_study_parameter", _param(st)),
    ):
        monkeypatch.setattr(R, "require_decision_studies_enabled", off)
        note = _noted(st, tool, **more)
        monkeypatch.setattr(R, "require_decision_studies_enabled", on)
        getattr(chat_tools, tool)(**_args(st, tool, **more))
        assert _ok(outcomes.project_write(note)) == ("uncertain", "not_as_requested")


def test_a_bool_stored_for_a_float_one_is_not_the_edit(st):
    args = _args(
        st, "set_study_parameter", **_param(st, key=LIFE, value=1.0, unit="years")
    )
    note = outcomes.note_write("set_study_parameter", args)
    chat_tools.set_study_parameter(**args)
    verdict = _verdict(note, lambda: _edit_row(st, LIFE, value=True))
    assert _ok(verdict) == ("uncertain", "not_as_requested")


def test_a_record_that_was_a_directory_before_and_is_gone_after_reads_uncertain(st):
    path = _path(st)
    path.unlink()
    path.mkdir()
    note = _noted(st, "delete_decision_study")
    verdict = _verdict(note, path.rmdir)
    assert _ok(verdict) == ("uncertain", "unreadable")


def test_an_aux_directory_before_the_call_reads_uncertain_even_when_gone_after(st):
    aux = _path(st, kind="run")
    aux.mkdir()
    note = _noted(st, "delete_decision_study")
    _path(st).unlink()
    verdict = _verdict(note, aux.rmdir)
    assert _ok(verdict) == ("uncertain", "unreadable")


def test_the_partial_names_at_most_five_leftovers(st):
    note = _noted(st, "delete_decision_study")
    chat_tools.delete_decision_study(st.name, st.sid)
    kinds = (
        "findings",
        "run",
        "tornado",
        "report",
        "supply_architectures",
        "system_type_map",
    )
    verdict = _verdict(note, lambda: _aux(st, *kinds))
    assert verdict["outcome"] == "partial" and len(verdict["paths_extra"]) == 5


def test_a_failed_read_is_judged_without_a_log_record(st, caplog):
    note = _noted(st, "update_decision_study", name="x")
    with caplog.at_level(logging.WARNING, logger=ds.logger.name):
        assert (
            ds.classify(note, {"error": "readback_failed"})["reason"]
            == "readback_failed"
        )
        assert ds.classify(note, {"error": "no_note"})["reason"] == "readback_failed"
    assert caplog.records == []


def test_an_intake_that_is_not_a_table_reads_the_key_as_missing(st):
    args = _args(st, "update_decision_study", intake={"a": 1})
    note = outcomes.note_write("update_decision_study", args)
    chat_tools.update_decision_study(**args)
    rec = _rec(st)
    rec["intake"] = ["a"]
    assert _ok(_verdict(note, lambda: _put(st, rec))) == (
        "uncertain",
        "not_as_requested",
    )


def test_the_docstring_names_the_deferred_tools(st):
    # the module's own docstring states the deferred tools by name
    for tool in DEFERRED - {"update_meta"}:
        assert f"``{tool}``" in ds.__doc__, tool
