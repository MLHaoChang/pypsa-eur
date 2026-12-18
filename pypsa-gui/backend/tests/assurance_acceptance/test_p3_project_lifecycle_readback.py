# ruff: noqa: F811
"""A3.6 (AA 43b): the project-lifecycle tools are read back from the project
store (registry rows, project folder files). A successful return whose store
is not the one the request asks for is not completed; the request is bound to
its own project, so a twin never stands in for it."""

import json
import logging
import pathlib
import shutil

import pandas as pd
import pypsa
import pytest
from fastapi import HTTPException

from harness import effect_map, outcomes, project_lifecycle_readback as pl
from services import chat_tools, project_registry
from services.pypsa_service import PyPSAService
from tests.test_workflow_tools import helpers_state  # noqa: F401

TOOLS = {
    "update_project_layout",
    "update_project_settings",
    "update_project_scenario_metadata",
    "rename_project",
    "delete_project",
    "create_project_snapshot",
    "delete_project_snapshot",
}
DEFERRED = {
    "activate_project",
    "load_project",
    "save_project",
    "save_project_as",
    "save_project_a_copy",
    "restore_project_snapshot",
    "create_project_from_template",
    "import_project_bundle",
    "update_meta",
    "update_project_flow_scope",
    "set_project_sites",
    "set_site_anchor",
    "set_site_connection",
}
LAYOUT = {"nodes": {"B1": {"x": 1, "y": 2}}, "edges": []}
OTHER = {"nodes": {"B1": {"x": 9, "y": 9}}, "edges": []}


@pytest.fixture
def alpha(client, session_ctx, install_network):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2026-01-01", periods=2, freq="h"))
    n.add("Bus", "B1", v_nom=110)
    n.add("Generator", "G1", bus="B1", p_nom=20, marginal_cost=10)
    n.add("Load", "L1", bus="B1", p_set=5)
    install_network(n)
    response = client.post("/api/projects/Alpha")
    assert response.status_code == 200, response.text
    binding = PyPSAService.bind_request_context(session_ctx(client))
    cell = PyPSAService.bind_turn_cell()
    try:
        yield
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


@pytest.fixture
def beta(alpha):
    chat_tools.save_project_a_copy("Beta")


def _ident(name):
    with chat_tools._acting() as (db, user):
        p = project_registry.resolve_project(db, user, name)
        return str(p.id), project_registry.project_dir(p)


def _dir(name):
    return _ident(name)[1]


def _go(tool, noted, called=None):
    """Note, call the tool, project: the loop's own sequence."""
    note = outcomes.note_write(tool, noted)
    getattr(chat_tools, tool)(**(called or noted))
    return outcomes.project_write(note)


def _verdict(note, *, mutate=None):
    """Note, run `mutate` in place of the tool, project."""
    if mutate:
        mutate()
    return outcomes.project_write(note)


def _meta(name, **table):
    path = _dir(name) / "metadata.json"
    data = json.loads(path.read_text())
    data["settings"] = table
    path.write_text(json.dumps(data))


def _table(name):
    return json.loads((_dir(name) / "metadata.json").read_text()).get("settings")


def _db(fn):
    from db.models import Project

    with chat_tools._acting() as (db, user):
        fn(db, Project)
        db.commit()


def _set_row(name, **fields):
    pid = _ident(name)[0]

    def go(db, Project):
        row = db.get(Project, __import__("uuid").UUID(pid))
        for k, v in fields.items():
            setattr(row, k, v)

    _db(go)


def _got(v):
    return (v["outcome"], v["reason"])


def test_the_project_lifecycle_tools_are_exactly_these_and_verified():
    assert outcomes.PROJECT_LIFECYCLE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS
    for tool in DEFERRED:
        assert effect_map.EFFECTS[tool] == "unverified", tool


# ── update_project_layout ────────────────────────────────────────────────────


def test_a_layout_that_is_the_requested_one_is_completed(alpha):
    got = _go("update_project_layout", {"name": "Alpha", "layout": LAYOUT})
    assert _got(got) == ("completed", None)
    assert got["version"] == outcomes.VERSION


def test_a_layout_write_that_changed_nothing_is_failed(alpha):
    args = {"name": "Alpha", "layout": LAYOUT}
    chat_tools.update_project_layout(**args)
    assert _got(
        outcomes.project_write(outcomes.note_write("update_project_layout", args))
    ) == ("failed", "nothing_changed")
    # the same document rewritten is a write that happened
    assert _go("update_project_layout", args)["outcome"] == "completed"


def test_a_successful_return_with_no_layout_written_is_failed(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_layout_with_other_content_is_not_completed(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.update_project_layout("Alpha", OTHER)
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_the_layout_of_a_twin_project_is_not_the_requested_one(beta):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.update_project_layout("Beta", LAYOUT)
    )
    assert _got(got) == ("failed", "not_as_requested")


def test_a_corrupt_layout_file_is_not_the_requested_one(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    got = _verdict(note, mutate=lambda: (_dir("Alpha") / "layout.json").write_text("{"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_key_order_and_whitespace_of_the_layout_do_not_matter(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    text = json.dumps({"edges": [], "nodes": {"B1": {"y": 2, "x": 1}}}, indent=3)
    got = _verdict(
        note, mutate=lambda: (_dir("Alpha") / "layout.json").write_text(text)
    )
    assert _got(got) == ("completed", None)


@pytest.mark.parametrize("layout", [[1], "x"], ids=["list", "str"])
def test_a_layout_that_is_not_an_object_is_refused_before(alpha, layout):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": layout}
    )
    assert note["refused"]
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_an_oversize_layout_is_refused_before_by_the_routes_own_cap(alpha, monkeypatch):
    from routers import projects

    monkeypatch.setattr(projects, "_MAX_LAYOUT_BYTES", 5)
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    assert note["refused"]


def test_a_layout_with_a_non_finite_number_has_no_note(alpha, caplog):
    with caplog.at_level(logging.WARNING, logger=pl.logger.name):
        note = outcomes.note_write(
            "update_project_layout",
            {"name": "Alpha", "layout": {"x": float("nan")}},
        )
    assert note == {"tool": "update_project_layout", "error": True}
    assert len(caplog.records) == 1 and caplog.records[0].exc_info
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_layout_file_holding_a_non_finite_number_is_unreadable(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    got = _verdict(
        note, mutate=lambda: (_dir("Alpha") / "layout.json").write_text('{"x": NaN}')
    )
    assert _got(got) == ("uncertain", "readback_failed")


# ── update_project_settings ─────────────────────────────────────────────────


def test_settings_that_are_the_requested_ones_are_completed(alpha):
    args = {"name": "Alpha", "poc_xr": 3.5, "derive_lengths_from_geometry": True}
    assert _got(_go("update_project_settings", args)) == ("completed", None)
    assert _table("Alpha")["poc_xr"] == 3.5


def test_a_null_setting_is_completed_only_when_the_key_is_gone(alpha):
    chat_tools.update_project_settings("Alpha", poc_xr=2.0)
    args = {"name": "Alpha", "poc_xr": None}
    note = outcomes.note_write("update_project_settings", args)
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert _got(_go("update_project_settings", args)) == ("completed", None)
    assert "poc_xr" not in _table("Alpha")


def test_a_setting_with_another_value_is_not_completed(alpha):
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.update_project_settings("Alpha", poc_xr=4.0)
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_setting_of_another_type_is_not_the_requested_value(alpha):
    note = outcomes.note_write(
        "update_project_settings",
        {"name": "Alpha", "derive_lengths_from_geometry": True},
    )
    got = _verdict(note, mutate=lambda: _meta("Alpha", derive_lengths_from_geometry=1))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_successful_return_with_no_setting_written_is_failed(alpha):
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_the_settings_of_a_twin_project_are_not_the_requested_ones(beta):
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.update_project_settings("Beta", poc_xr=3.5)
    )
    assert _got(got) == ("failed", "not_as_requested")


def test_an_empty_settings_update_did_nothing_and_is_failed(alpha):
    note = outcomes.note_write("update_project_settings", {"name": "Alpha"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_change")


def test_settings_already_held_and_not_rewritten_are_failed(alpha):
    args = {"name": "Alpha", "poc_xr": 3.5}
    chat_tools.update_project_settings(**args)
    assert _got(
        outcomes.project_write(outcomes.note_write("update_project_settings", args))
    ) == ("failed", "nothing_changed")
    assert _got(_go("update_project_settings", args)) == ("completed", None)


def test_a_setting_the_request_does_not_name_is_not_judged(alpha):
    chat_tools.update_project_settings("Alpha", backup_autonomy_h=10.0)
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    got = _verdict(
        note, mutate=lambda: _meta("Alpha", poc_xr=3.5, backup_autonomy_h=99.0)
    )
    assert _got(got) == ("completed", None)


def test_a_missing_metadata_file_is_not_the_requested_settings(alpha):
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    got = _verdict(note, mutate=lambda: (_dir("Alpha") / "metadata.json").unlink())
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_non_finite_stored_setting_is_unreadable_not_a_miss(alpha):
    note = outcomes.note_write(
        "update_project_settings", {"name": "Alpha", "poc_xr": 3.5}
    )
    (_dir("Alpha") / "metadata.json").write_text('{"settings": {"poc_xr": NaN}}')
    assert _got(outcomes.project_write(note)) == ("uncertain", "readback_failed")


@pytest.mark.parametrize(
    "args",
    [{"poc_xr": -1}, {"poc_xr": True}, {"backup_autonomy_h": float("inf")}],
    ids=["negative", "bool", "inf"],
)
def test_a_setting_the_route_refuses_is_refused_before(alpha, args):
    note = outcomes.note_write("update_project_settings", {"name": "Alpha", **args})
    assert note["refused"]
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── update_project_scenario_metadata ────────────────────────────────────────


def test_scenario_labels_that_are_the_requested_ones_are_completed(alpha):
    args = {"name": "Alpha", "description": " base case ", "scenario_type": "Baseline"}
    assert _got(_go("update_project_scenario_metadata", args)) == ("completed", None)


def test_a_null_scenario_label_completes_only_when_cleared(alpha):
    chat_tools.update_project_scenario_metadata("Alpha", description="x")
    args = {"name": "Alpha", "description": None}
    note = outcomes.note_write("update_project_scenario_metadata", args)
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert _got(_go("update_project_scenario_metadata", args)) == ("completed", None)


def test_another_scenario_description_is_not_completed(alpha):
    note = outcomes.note_write(
        "update_project_scenario_metadata", {"name": "Alpha", "description": "mine"}
    )
    got = _verdict(
        note, mutate=lambda: _set_row("Alpha", scenario_description="theirs")
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_another_scenario_type_is_not_completed(alpha):
    note = outcomes.note_write(
        "update_project_scenario_metadata",
        {"name": "Alpha", "scenario_type": "baseline"},
    )
    got = _verdict(note, mutate=lambda: _set_row("Alpha", scenario_type="stress"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_scenario_edit_that_wrote_no_row_is_failed(alpha):
    note = outcomes.note_write(
        "update_project_scenario_metadata", {"name": "Alpha", "description": "mine"}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_scenario_row_that_is_gone_is_not_the_requested_labels(beta):
    note = outcomes.note_write(
        "update_project_scenario_metadata", {"name": "Beta", "description": "mine"}
    )

    def drop_row():
        with chat_tools._acting() as (db, user):
            project_registry.delete_project_row(
                db, project_registry.resolve_project(db, user, "Beta")
            )

    assert _got(_verdict(note, mutate=drop_row)) == ("uncertain", "not_as_requested")


def test_the_scenario_labels_of_a_twin_are_not_the_requested_ones(beta):
    note = outcomes.note_write(
        "update_project_scenario_metadata", {"name": "Alpha", "description": "mine"}
    )
    got = _verdict(
        note,
        mutate=lambda: chat_tools.update_project_scenario_metadata(
            "Beta", description="mine"
        ),
    )
    assert _got(got) == ("failed", "not_as_requested")


def test_an_empty_scenario_update_did_nothing_and_is_failed(alpha):
    note = outcomes.note_write("update_project_scenario_metadata", {"name": "Alpha"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_change")


def test_scenario_labels_already_held_and_not_rewritten_are_failed(alpha):
    args = {"name": "Alpha", "description": "mine"}
    chat_tools.update_project_scenario_metadata(**args)
    assert _got(
        outcomes.project_write(
            outcomes.note_write("update_project_scenario_metadata", args)
        )
    ) == ("failed", "nothing_changed")
    assert _got(_go("update_project_scenario_metadata", args)) == ("completed", None)


@pytest.mark.parametrize(
    "args",
    [
        {"scenario_type": "bogus"},
        {"description": "[stress] x"},
        {"description": "x" * 501},
    ],
    ids=["type", "legacy_tag", "too_long"],
)
def test_scenario_labels_the_route_refuses_are_refused_before(alpha, args):
    note = outcomes.note_write(
        "update_project_scenario_metadata", {"name": "Alpha", **args}
    )
    assert note["refused"]
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── rename_project ──────────────────────────────────────────────────────────


def test_a_rename_of_the_requested_project_is_completed(alpha):
    before = _ident("Alpha")[0]
    got = _go("rename_project", {"name": "Alpha", "new_name": " Gamma "})
    assert _got(got) == ("completed", None)
    assert _ident("Gamma")[0] == before


def test_a_successful_return_with_no_rename_is_failed(alpha):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_rename_to_another_name_is_not_completed(alpha):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    got = _verdict(note, mutate=lambda: chat_tools.rename_project("Alpha", "Gamma2"))
    assert _got(got) == ("uncertain", "not_as_requested")


def test_the_rename_of_a_twin_to_the_requested_name_is_not_completed(beta):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    got = _verdict(note, mutate=lambda: chat_tools.rename_project("Beta", "Gamma"))
    assert _got(got) == ("failed", "not_as_requested")


def test_a_rename_to_the_name_it_has_did_nothing_and_is_failed(alpha):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Alpha"})
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_change")


def test_a_rename_whose_folder_is_gone_is_partial(alpha):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    chat_tools.rename_project("Alpha", "Gamma")
    shutil.rmtree(_dir("Gamma"))
    assert _got(outcomes.project_write(note)) == ("partial", "folder_missing")


def test_a_rename_of_a_project_never_saved_needs_no_folder(alpha):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    note["before"] = {**note["before"], "folder": False}
    chat_tools.rename_project("Alpha", "Gamma")
    shutil.rmtree(_dir("Gamma"))
    assert _got(outcomes.project_write(note)) == ("completed", None)


@pytest.mark.parametrize(
    "new_name", ["", "   ", "x" * 65, None], ids=["empty", "blank", "long", "none"]
)
def test_a_rename_the_route_refuses_is_refused_before(alpha, new_name):
    note = outcomes.note_write(
        "rename_project", {"name": "Alpha", "new_name": new_name}
    )
    assert note["refused"]
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


# ── delete_project ──────────────────────────────────────────────────────────


def test_a_delete_of_the_requested_project_is_completed(beta):
    folder = _dir("Beta")
    assert _got(_go("delete_project", {"name": "Beta"})) == ("completed", None)
    assert not folder.exists() and _ident("Alpha")


def test_a_successful_return_with_nothing_deleted_is_failed(beta):
    note = outcomes.note_write("delete_project", {"name": "Beta"})
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_the_delete_of_a_twin_is_not_the_requested_delete(beta):
    note = outcomes.note_write("delete_project", {"name": "Beta"})
    got = _verdict(note, mutate=lambda: chat_tools.delete_project("Alpha"))
    assert _got(got) == ("failed", "not_as_requested")


def test_a_deleted_row_whose_folder_remains_is_partial(beta):
    note = outcomes.note_write("delete_project", {"name": "Beta"})

    def drop_row():
        with chat_tools._acting() as (db, user):
            project_registry.delete_project_row(
                db, project_registry.resolve_project(db, user, "Beta")
            )

    got = _verdict(note, mutate=drop_row)
    assert _got(got) == ("partial", "not_all_removed")
    assert got["paths_extra"] == ["Beta"]


def test_a_project_already_gone_when_noted_is_failed_not_completed(beta):
    note = outcomes.note_write("delete_project", {"name": "Beta"})
    rid = note["ident"]["id"]
    note["before"] = {
        **note["before"],
        "rows": {rid: {"state": "absent", "folder": False}},
    }
    chat_tools.delete_project("Beta")
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_delete")


@pytest.fixture
def child(alpha):
    chat_tools.create_scenario("Alpha", "Child")


def test_a_cascade_delete_judges_the_descendants_it_had(child):
    folder = _dir("Child")
    got = _go("delete_project", {"name": "Alpha", "cascade": True})
    assert _got(got) == ("completed", None)
    assert not folder.exists()


def test_a_cascade_delete_that_left_a_descendant_is_partial(child):
    note = outcomes.note_write("delete_project", {"name": "Alpha", "cascade": True})
    child_dir = _dir("Child")
    chat_tools.delete_project("Alpha", cascade=True)
    child_dir.mkdir(parents=True, exist_ok=True)
    got = outcomes.project_write(note)
    assert _got(got) == ("partial", "not_all_removed")
    assert got["paths_extra"] == ["Child"]


def test_a_delete_without_cascade_does_not_judge_the_descendants(child):
    note = outcomes.note_write("delete_project", {"name": "Alpha"})
    assert note["ident"]["children"]
    assert not note["want"]["cascade"]

    def drop_only_the_parent():
        with chat_tools._acting() as (db, user):
            project_registry.delete_project_row(
                db, project_registry.resolve_project(db, user, "Alpha")
            )
        shutil.rmtree(pathlib.Path(note["ident"]["dir"]))

    assert _got(_verdict(note, mutate=drop_only_the_parent)) == ("completed", None)


# ── create_project_snapshot ─────────────────────────────────────────────────


def _snapshots(name):
    root = _dir(name) / "snapshots"
    return sorted(p.name for p in root.iterdir()) if root.exists() else []


def test_a_snapshot_that_is_the_requested_one_is_completed(alpha):
    args = {"name": "Alpha", "label": " before edit ", "message": " why "}
    assert _got(_go("create_project_snapshot", args)) == ("completed", None)
    meta = json.loads(
        (
            _dir("Alpha") / "snapshots" / _snapshots("Alpha")[0] / "snapshot.json"
        ).read_text()
    )
    assert (meta["label"], meta["message"]) == ("before edit", "why")


def test_a_label_over_the_cap_is_judged_as_the_service_caps_it(alpha):
    assert _got(
        _go("create_project_snapshot", {"name": "Alpha", "label": "L" * 100})
    ) == ("completed", None)


def test_a_successful_return_with_no_snapshot_is_failed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_snapshot_with_another_label_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.create_project_snapshot("Alpha", "b")
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_snapshot_with_a_label_of_the_same_slug_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a b"}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.create_project_snapshot("Alpha", "a-b")
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_new_snapshot_folder_with_no_meta_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )
    got = _verdict(
        note,
        mutate=lambda: (_dir("Alpha") / "snapshots" / "2026-01-01T00-00-00-a").mkdir(
            parents=True
        ),
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_snapshot_and_a_project_that_both_lack_a_network_file_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def both_gone():
        chat_tools.create_project_snapshot("Alpha", "a")
        (_dir("Alpha") / "snapshots" / _snapshots("Alpha")[0] / "network.nc").unlink()
        (_dir("Alpha") / "network.nc").unlink()

    assert _got(_verdict(note, mutate=both_gone)) == ("uncertain", "not_as_requested")


def test_a_snapshot_with_another_message_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a", "message": "m"}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.create_project_snapshot("Alpha", "a", "other")
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_the_snapshot_of_a_twin_is_not_the_requested_snapshot(beta):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )
    got = _verdict(note, mutate=lambda: chat_tools.create_project_snapshot("Beta", "a"))
    assert _got(got) == ("failed", "not_as_requested")


def test_a_snapshot_whose_network_is_not_the_projects_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def tampered():
        chat_tools.create_project_snapshot("Alpha", "a")
        sid = _snapshots("Alpha")[0]
        (_dir("Alpha") / "snapshots" / sid / "network.nc").write_bytes(b"other")

    assert _got(_verdict(note, mutate=tampered)) == ("uncertain", "not_as_requested")


def test_a_snapshot_without_its_network_file_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def lost():
        chat_tools.create_project_snapshot("Alpha", "a")
        (_dir("Alpha") / "snapshots" / _snapshots("Alpha")[0] / "network.nc").unlink()

    assert _got(_verdict(note, mutate=lost)) == ("uncertain", "not_as_requested")


def test_a_snapshot_without_its_capture_manifest_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def unfinished():
        chat_tools.create_project_snapshot("Alpha", "a")
        (
            _dir("Alpha")
            / "snapshots"
            / _snapshots("Alpha")[0]
            / "capture_manifest.json"
        ).unlink()

    assert _got(_verdict(note, mutate=unfinished)) == ("uncertain", "not_as_requested")


def test_a_snapshot_under_another_slug_is_not_completed(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def renamed():
        chat_tools.create_project_snapshot("Alpha", "a")
        old = _dir("Alpha") / "snapshots" / _snapshots("Alpha")[0]
        old.rename(old.parent / "2026-01-01T00-00-00-zzz")

    assert _got(_verdict(note, mutate=renamed)) == ("uncertain", "not_as_requested")


def test_a_second_matching_snapshot_is_an_extra_edit(alpha):
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )

    def twice():
        chat_tools.create_project_snapshot("Alpha", "a")
        chat_tools.create_project_snapshot("Alpha", "a")

    got = _verdict(note, mutate=twice)
    assert _got(got) == ("partial", "extra_edits") and len(got["paths_extra"]) == 1


def test_an_older_snapshot_with_the_same_label_does_not_count(alpha):
    chat_tools.create_project_snapshot("Alpha", "a")
    note = outcomes.note_write(
        "create_project_snapshot", {"name": "Alpha", "label": "a"}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_a_refused_request_whose_store_then_changed_is_uncertain(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": [1]}
    )
    assert note["refused"]
    got = _verdict(
        note, mutate=lambda: chat_tools.update_project_layout("Alpha", LAYOUT)
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_a_refused_snapshot_request_reads_failed_without_a_want(alpha):
    note = outcomes.note_write("create_project_snapshot", {"name": "Alpha", "label": 1})
    assert note["refused"] and "want" not in note
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_the_registry_is_not_asked_for_a_name_that_is_not_a_string(alpha, monkeypatch):
    def asked(*_a, **_k):
        raise AssertionError("find_project called")

    monkeypatch.setattr(project_registry, "find_project", asked)
    assert outcomes.note_write(
        "update_project_layout", {"name": 5, "layout": LAYOUT}
    ) == {
        "tool": "update_project_layout",
        "refused": True,
    }


def test_a_message_over_the_cap_is_judged_as_the_service_caps_it(alpha):
    args = {"name": "Alpha", "label": "a", "message": "m" * 2100}
    assert _got(_go("create_project_snapshot", args)) == ("completed", None)


@pytest.mark.parametrize(
    "args", [{"label": 1}, {"label": "a", "message": 3}], ids=["label", "message"]
)
def test_a_snapshot_request_of_the_wrong_type_is_refused_before(alpha, args):
    note = outcomes.note_write("create_project_snapshot", {"name": "Alpha", **args})
    assert note["refused"]


# ── delete_project_snapshot ─────────────────────────────────────────────────


@pytest.fixture
def snap(alpha):
    return chat_tools.create_project_snapshot("Alpha", "keep").id


def test_a_snapshot_delete_of_the_requested_id_is_completed(snap):
    assert _got(
        _go("delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap})
    ) == ("completed", None)
    assert snap not in _snapshots("Alpha")


def test_a_successful_return_with_the_snapshot_still_there_is_failed(snap):
    note = outcomes.note_write(
        "delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap}
    )
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")


def test_deleting_another_snapshot_is_not_the_requested_delete(snap):
    other = chat_tools.create_project_snapshot("Alpha", "other").id
    note = outcomes.note_write(
        "delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.delete_project_snapshot("Alpha", other)
    )
    assert _got(got) == ("uncertain", "not_as_requested")


def test_the_same_snapshot_id_of_a_twin_project_is_not_the_requested_delete(snap, beta):
    shutil.copytree(
        _dir("Alpha") / "snapshots" / snap, _dir("Beta") / "snapshots" / snap
    )
    note = outcomes.note_write(
        "delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap}
    )
    got = _verdict(
        note, mutate=lambda: chat_tools.delete_project_snapshot("Beta", snap)
    )
    assert _got(got) == ("failed", "not_as_requested")


def test_a_delete_of_a_snapshot_that_was_not_there_did_nothing_and_is_failed(alpha):
    note = outcomes.note_write(
        "delete_project_snapshot",
        {"name": "Alpha", "snapshot_id": "2026-01-01T00-00-00-x"},
    )
    assert _got(outcomes.project_write(note)) == ("failed", "nothing_to_delete")


def test_a_second_snapshot_gone_with_it_is_an_extra_edit(snap):
    other = chat_tools.create_project_snapshot("Alpha", "other").id
    note = outcomes.note_write(
        "delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap}
    )

    def both():
        chat_tools.delete_project_snapshot("Alpha", snap)
        chat_tools.delete_project_snapshot("Alpha", other)

    got = _verdict(note, mutate=both)
    assert _got(got) == ("partial", "extra_edits") and got["paths_extra"] == [other]


def test_a_snapshot_id_of_the_wrong_type_is_refused_before(snap):
    assert outcomes.note_write(
        "delete_project_snapshot", {"name": "Alpha", "snapshot_id": 3}
    )["refused"]


# ── the snapshot listing's own classes ──────────────────────────────────────


def test_the_snapshot_listing_reads_each_entry_class(alpha, tmp_path):
    root = tmp_path / "p" / "snapshots"
    for name in ("ok", "bare", "bad", "list", ".parked"):
        (root / name).mkdir(parents=True)
    (root / "ok" / "snapshot.json").write_text('{"label": "l", "message": "m"}')
    (root / "ok" / "capture_manifest.json").write_text("{}")
    (root / "bad" / "snapshot.json").write_text("{")
    (root / "list" / "snapshot.json").write_text("[]")
    (root / "file.txt").write_text("x")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    assert pl._snapshots(tmp_path / "p") == {
        "ok": {"state": "ok", "label": "l", "message": "m", "manifest": True},
        "bare": {"state": "incomplete"},
        "bad": {"state": "unreadable"},
        "list": {"state": "unreadable"},
    }
    assert pl._snapshots(tmp_path / "none") == {}


def test_an_entry_that_cannot_be_inspected_is_unreadable_not_absent(
    alpha, tmp_path, monkeypatch
):
    (tmp_path / "snapshots" / "x").mkdir(parents=True)
    real = pathlib.Path.is_dir

    def is_dir(self, **kw):
        if self.name == "x":
            raise PermissionError(13, "denied")
        return real(self, **kw)

    monkeypatch.setattr(pathlib.Path, "is_dir", is_dir)
    assert pl._snapshots(tmp_path) == {"x": {"state": "unreadable"}}


def test_a_snapshot_directory_that_cannot_be_listed_is_unreadable(
    alpha, tmp_path, monkeypatch
):
    (tmp_path / "snapshots").mkdir()
    real = pathlib.Path.iterdir

    def iterdir(self):
        if self.name == "snapshots":
            raise PermissionError(13, "denied")
        return real(self)

    monkeypatch.setattr(pathlib.Path, "iterdir", iterdir)
    with pytest.raises(pl._Unreadable):
        pl._snapshots(tmp_path)
    (tmp_path / "snapshots").rmdir()
    monkeypatch.undo()
    (tmp_path / "snapshots").write_text("a file, not a directory")
    assert pl._snapshots(tmp_path) == {}


def test_the_file_readers_tell_absent_from_unreadable(alpha, tmp_path, monkeypatch):
    assert pl._json_file(tmp_path / "none.json") == {"state": "absent"}
    (tmp_path / "f").write_text("x")
    assert pl._json_file(tmp_path / "f" / "g.json") == {
        "state": "absent"
    }  # NotADirectoryError
    (tmp_path / "bin.json").write_bytes(b"\xff\xfe")
    assert pl._json_file(tmp_path / "bin.json")["state"] == "corrupt"
    assert pl._exists(tmp_path / "f") and not pl._exists(tmp_path / "none")
    assert not pl._exists(tmp_path / "f" / "g")
    assert pl._file_sha(tmp_path / "none") is None
    assert pl._file_sha(tmp_path / "f" / "g") is None

    def denied(*_a, **_k):
        raise PermissionError(13, "denied")

    monkeypatch.setattr(pl.os, "stat", denied)
    with pytest.raises(pl._Unreadable):
        pl._exists(tmp_path / "f")
    monkeypatch.setattr(pl, "open", denied, raising=False)
    with pytest.raises(pl._Unreadable):
        pl._json_file(tmp_path / "f")
    with pytest.raises(pl._Unreadable):
        pl._file_sha(tmp_path / "f")


# ── the three entry points ──────────────────────────────────────────────────


def test_an_unreadable_store_reads_uncertain_with_one_logged_failure(
    alpha, monkeypatch, caplog
):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    monkeypatch.setattr(
        pl,
        "open",
        lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "x")),
        raising=False,
    )
    with caplog.at_level(logging.WARNING, logger=pl.logger.name):
        got = outcomes.project_write(note)
    assert _got(got) == ("uncertain", "readback_failed")
    assert len(caplog.records) == 1 and caplog.records[0].exc_info


def test_a_classify_that_raises_reads_uncertain_with_one_logged_failure(alpha, caplog):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    with caplog.at_level(logging.WARNING, logger=pl.logger.name):
        got = pl.classify({**note, "want": {}}, {"after": {}})
    assert _got(got) == ("uncertain", "readback_failed")
    assert len(caplog.records) == 1 and caplog.records[0].exc_info


def test_a_note_with_no_registry_row_is_refused(alpha):
    note = outcomes.note_write(
        "update_project_layout", {"name": "Nope", "layout": LAYOUT}
    )
    assert note == {"tool": "update_project_layout", "refused": True}
    assert _got(outcomes.project_write(note)) == ("failed", "not_as_requested")
    assert pl.read(note) == {"after": None}
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_request_without_a_name_string_is_refused(alpha):
    assert outcomes.note_write("update_project_layout", {"layout": LAYOUT})["refused"]


def test_a_note_taken_with_no_acting_user_reads_uncertain(alpha, caplog):
    token = chat_tools._ACTING_USER_ID.set(None)
    try:
        with caplog.at_level(logging.WARNING, logger=pl.logger.name):
            note = outcomes.note_write(
                "rename_project", {"name": "Alpha", "new_name": "G"}
            )
    finally:
        chat_tools._ACTING_USER_ID.reset(token)
    assert note == {"tool": "rename_project", "error": True}
    assert len(caplog.records) == 1 and caplog.records[0].exc_info
    assert _got(outcomes.project_write(note)) == ("uncertain", "no_submission")


def test_a_route_error_that_is_not_a_refusal_is_no_note(alpha, monkeypatch, caplog):
    from routers import projects

    def boom(_layout):
        raise HTTPException(500, "boom")

    monkeypatch.setattr(projects, "_serialized_layout", boom)
    with caplog.at_level(logging.WARNING, logger=pl.logger.name):
        note = outcomes.note_write(
            "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
        )
    assert note == {"tool": "update_project_layout", "error": True}
    assert len(caplog.records) == 1 and caplog.records[0].exc_info


def test_the_missing_note_and_the_failed_read_name_their_reasons(alpha):
    assert _got(pl.classify(None, None)) == ("uncertain", "no_submission")
    assert pl.read(None) == {"error": "no_note"}
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    assert _got(pl.classify(note, None)) == ("uncertain", "readback_failed")
    assert _got(pl.classify(note, {"error": "readback_failed"})) == (
        "uncertain",
        "readback_failed",
    )


def test_project_raised_is_failed_when_nothing_changed_and_uncertain_when_something_did(
    beta,
):
    note = outcomes.note_write("rename_project", {"name": "Alpha", "new_name": "Gamma"})
    assert outcomes.project_raised(note) == {
        "version": outcomes.VERSION,
        "outcome": "failed",
        "reason": None,
    }
    chat_tools.rename_project("Alpha", "Gamma")
    assert _got(outcomes.project_raised(note)) == ("uncertain", "changed_before_error")


def test_project_raised_names_a_note_or_read_that_failed(alpha, monkeypatch):
    assert pl.project_raised(None)["reason"] == "no_submission"
    assert (
        pl.project_raised({"tool": "rename_project", "error": True})["reason"]
        == "no_submission"
    )
    note = outcomes.note_write(
        "update_project_layout", {"name": "Alpha", "layout": LAYOUT}
    )
    monkeypatch.setattr(
        pl,
        "open",
        lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "x")),
        raising=False,
    )
    assert _got(pl.project_raised(note)) == ("uncertain", "readback_failed")


# ── one unrelated poisoned snapshot never decides the verdict ───────────────


def _poison(name, kind, monkeypatch):
    bad = _dir(name) / "snapshots" / "2020-01-01T00-00-00-other"
    bad.mkdir(parents=True)
    if kind == "directory":
        (bad / "snapshot.json").mkdir()
    elif kind == "nested":
        (bad / "snapshot.json").write_text("[" * 200000 + "]" * 200000)
    else:
        (bad / "snapshot.json").write_text("{}")
        real = pl._json_file

        def boom(path):
            if "2020-01-01T00-00-00-other" in str(path):
                raise OSError(5, "I/O error")
            return real(path)

        monkeypatch.setattr(pl, "_json_file", boom)
    return bad


@pytest.mark.parametrize("kind", ["directory", "nested", "oserror"])
def test_an_unrelated_poisoned_snapshot_does_not_spoil_a_create(
    alpha, kind, monkeypatch, caplog
):
    _poison("Alpha", kind, monkeypatch)
    with caplog.at_level("WARNING", logger=pl.logger.name):
        verdict = _go("create_project_snapshot", {"name": "Alpha", "label": "x"})
    assert _got(verdict) == ("completed", None)
    records = [r for r in caplog.records if r.name == pl.logger.name]
    # one per walk of the folder: the note's and the read's
    assert len(records) == 2 and all(r.exc_info for r in records)


@pytest.mark.parametrize("kind", ["directory", "nested", "oserror"])
def test_an_unrelated_poisoned_snapshot_does_not_spoil_a_delete(
    snap, kind, monkeypatch
):
    _poison("Alpha", kind, monkeypatch)
    assert _got(
        _go("delete_project_snapshot", {"name": "Alpha", "snapshot_id": snap})
    ) == ("completed", None)
