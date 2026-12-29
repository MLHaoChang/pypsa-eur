"""A3.6 (AA 40, PR c): the gridspine tools are read back from the study folder.

The right store is made by the service itself; the wrong one is written here.
A successful return with a wrong read-back is not completed, and an absent or
unreadable store never reads verified.
"""

import json
import shutil
import uuid
import zipfile

import pandas as pd
import pytest
from fastapi import HTTPException

from db.models import Project, User
from harness import effect_map, outcomes
from harness import gridspine_readback as R
from services import chat_tools, project_registry, upload_service
from services import gridspine_service as gs

TOOLS = {
    "gridspine_update_config",
    "gridspine_set_dispatch_source",
    "gridspine_create_study",
    "gridspine_edit_template_param",
    "gridspine_upload_external_dispatch",
    "gridspine_upload_readback",
    "gridspine_export_handoff_bundle",
    "gridspine_compute_capacity",
    "gridspine_assess_connection",
}
CONFIG = {"hours": 2, "k": 1, "window": 24, "overlap": 0, "screen": False}
NAME = "Spine Study"
HOUR = 19
DISPATCH = (
    b"unit_id,hour,p_mw,q_mvar,status\n"
    b"G1,0,100.0,10.0,1\nG1,1,101.0,10.0,1\n"
    b"G2,0,100.0,10.0,1\nG2,1,101.0,10.0,1\n"
)
LOADS = (
    b"bus,hour,p_mw,q_mvar\n"
    b"L0,0,100.0,5.0\nL0,1,101.0,5.0\nL1,0,100.0,5.0\nL1,1,101.0,5.0\n"
)
BUS = b"bus_name,vm_pu,va_degree\nBUS_01,1.0305,0.01\nBUS_02,0.9846,-5.15\n"
BRANCH = (
    b"from_bus,to_bus,ckt,p_from_mw,q_from_mvar,loading_percent\n"
    b"BUS_01,BUS_02,1,120.5,11.0,40.2\n"
)
FACILITY = {
    "bus": "BUS_16",
    "load_mw": 300.0,
    "load_pf": 0.98,
    "onsite_mw": 100.0,
    "onsite_converter": True,
}


@pytest.fixture
def user_and_db(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        yield db, db.get(User, seeded_identity["user_id"])


@pytest.fixture
def study(user_and_db, monkeypatch):
    db, user = user_and_db
    out = gs.create_study(db, user, NAME, config=CONFIG)
    monkeypatch.setattr(chat_tools, "_require_active_project", lambda: NAME)
    return db.get(Project, uuid.UUID(out["id"]))


UPLOADS: dict = {}


@pytest.fixture(autouse=True)
def _uploads(monkeypatch):
    UPLOADS.clear()

    class Meta:
        def __init__(self, filename):
            self.filename = filename

    monkeypatch.setattr(
        upload_service, "get_upload_bytes", lambda name, fid, **k: UPLOADS[fid][1]
    )
    monkeypatch.setattr(
        upload_service, "get_upload_meta", lambda name, fid, **k: Meta(UPLOADS[fid][0])
    )


def _note(tool, **args):
    return outcomes.note_write(tool, {"project_id": NAME, **args})


def _verdict(note):
    return outcomes.project_write(note)


def _root(study):
    return R._root(study)


def _put(study, rel, data):
    path = _root(study) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())


def _bundle(study, hour=HOUR):
    b = gs.run_dir(study) / f"bundle_h{hour}"
    b.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"vm_pu": [1.030, 0.985], "va_degree": [0.0, -5.2]},
        index=pd.Index(["BUS_01", "BUS_02"], name="bus"),
    ).to_csv(b / "lf_bus.csv", index_label="bus")
    pd.DataFrame(
        {
            "from_bus": ["BUS_01"],
            "to_bus": ["BUS_02"],
            "ckt": ["1"],
            "p_from_mw": [120.0],
            "q_from_mvar": [10.0],
            "loading_percent": [40.0],
        }
    ).to_csv(b / "lf_branch_flow.csv", index=False)
    (b / "manifest.json").write_text(
        json.dumps({"case": "case39", "hour": hour, "converged": True, "files": []})
    )
    return b


def test_the_gridspine_tools_are_exactly_these_and_verified():
    assert outcomes.GRIDSPINE_TOOLS == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS


# ── config: update, dispatch source ─────────────────────────────────────────


def test_an_update_that_wrote_the_planned_config_is_completed(study):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})
    assert _verdict(note)["outcome"] == "completed"


def test_an_update_whose_file_holds_another_value_is_not_completed(study):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 3})
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert verdict["paths_not_done"] == ["config.json"]


def test_an_update_that_wrote_nothing_is_failed(study):
    note = _note("gridspine_update_config", k=2)
    verdict = _verdict(note)
    assert (verdict["outcome"], verdict["reason"]) == ("failed", "not_as_requested")


def test_an_update_the_service_refuses_reads_failed(study):
    note = _note("gridspine_update_config", bogus=1)
    assert _verdict(note)["outcome"] == "failed"
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_an_update_refused_while_a_job_runs_reads_failed_not_completed(
    study, monkeypatch
):
    monkeypatch.setattr(gs, "_active_job_for", lambda project: object())
    note = _note("gridspine_update_config", k=2)
    assert outcomes.project_raised(note)["outcome"] == "failed"
    assert _verdict(note)["outcome"] == "failed"


def test_an_update_that_also_touched_another_file_is_partial(study):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})
    _put(study, "uploads/stray.csv", "x")
    verdict = _verdict(note)
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")
    assert verdict["paths_extra"] == ["uploads/stray.csv"]


def test_a_raised_update_that_changed_the_file_is_uncertain(study):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})
    assert outcomes.project_raised(note)["reason"] == "changed_before_error"


def test_a_dispatch_source_set_to_generate_is_completed(study):
    note = _note("gridspine_set_dispatch_source")
    gs.set_dispatch_source(None, study, "generate")
    assert _verdict(note)["outcome"] == "completed"


def test_a_dispatch_source_call_that_left_another_file_reads_not_completed(study):
    note = _note("gridspine_set_dispatch_source")
    gs.set_dispatch_source(None, study, "generate")
    _put(study, "config.json", "{}")
    assert _verdict(note)["paths_not_done"] == ["config.json"]


# ── create study ────────────────────────────────────────────────────────────


def test_a_created_study_with_its_config_is_completed(user_and_db, monkeypatch):
    db, user = user_and_db
    note = outcomes.note_write(
        "gridspine_create_study", {"name": "Fresh Study", "config": CONFIG}
    )
    gs.create_study(db, user, "Fresh Study", config=CONFIG)
    assert _verdict(note)["outcome"] == "completed"


def test_a_created_study_whose_config_differs_is_not_completed(user_and_db):
    db, user = user_and_db
    note = outcomes.note_write(
        "gridspine_create_study", {"name": "Fresh Study", "config": CONFIG}
    )
    row = gs.create_study(db, user, "Fresh Study", config={**CONFIG, "k": 3})
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert verdict["paths_not_done"] == ["config.json"]
    assert row["name"] == "Fresh Study"


def test_a_create_that_made_no_project_is_failed(user_and_db):
    note = outcomes.note_write(
        "gridspine_create_study", {"name": "Fresh Study", "config": CONFIG}
    )
    assert _verdict(note)["outcome"] == "failed"
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_create_under_a_name_that_exists_reads_failed(study):
    note = outcomes.note_write(
        "gridspine_create_study", {"name": NAME, "config": CONFIG}
    )
    assert outcomes.project_raised(note)["outcome"] == "failed"
    assert _verdict(note)["outcome"] == "failed"


def test_a_project_of_another_kind_is_not_a_created_study(user_and_db):
    db, user = user_and_db
    note = outcomes.note_write(
        "gridspine_create_study", {"name": "Plain", "config": CONFIG}
    )
    project_registry.create_root(db, user, "Plain")
    assert _verdict(note)["outcome"] == "uncertain"


# ── template edit ───────────────────────────────────────────────────────────

EDIT = {"unit_id": "G_BUS_32", "param": "h_s", "value": 4.2, "source": "datasheet"}


def test_a_template_edit_stored_as_planned_is_completed(study):
    note = _note("gridspine_edit_template_param", **EDIT)
    gs.edit_template_param(study, *EDIT.values(), "chat")
    assert _verdict(note)["outcome"] == "completed"


def test_a_template_edit_with_another_value_is_not_completed(study):
    note = _note("gridspine_edit_template_param", **EDIT)
    gs.edit_template_param(study, "G_BUS_32", "h_s", 4.3, "datasheet", "chat")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_template_edit_by_another_editor_is_not_completed(study):
    note = _note("gridspine_edit_template_param", **EDIT)
    gs.edit_template_param(study, *EDIT.values(), "user")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_template_edit_that_dropped_another_entry_is_not_completed(study):
    gs.edit_template_param(study, "G_BUS_32", "d", 0.5, "datasheet", "chat")
    note = _note("gridspine_edit_template_param", **EDIT)
    gs.edit_template_param(study, *EDIT.values(), "chat")
    path = gs.overlay_path(study)
    overlay = json.loads(path.read_text())
    del overlay["G_BUS_32"]["d"]
    path.write_text(json.dumps(overlay))
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_template_edit_without_a_time_stamp_is_not_completed(study):
    note = _note("gridspine_edit_template_param", **EDIT)
    gs.edit_template_param(study, *EDIT.values(), "chat")
    path = gs.overlay_path(study)
    overlay = json.loads(path.read_text())
    overlay["G_BUS_32"]["h_s"]["at"] = ""
    path.write_text(json.dumps(overlay))
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_template_edit_the_service_refuses_reads_failed(study):
    note = _note("gridspine_edit_template_param", **{**EDIT, "unit_id": "NOPE"})
    assert outcomes.project_raised(note)["outcome"] == "failed"


# ── external dispatch upload ────────────────────────────────────────────────


@pytest.fixture
def stub_grid(monkeypatch):
    """case39's registry and demand buses, without loading case39 (as
    tests/test_gridspine_external.py)."""
    from types import SimpleNamespace

    import gridspine.drivers.year_study as ys

    registry = pd.DataFrame(
        {"bus": ["B0", "B1"]}, index=pd.Index(["G1", "G2"], name="unit_id")
    )
    net = SimpleNamespace(
        bus=pd.DataFrame({"name": ["L0", "L1"]}), load=pd.DataFrame({"bus": [0, 1]})
    )
    monkeypatch.setattr(ys, "load_case39_res", lambda: net)
    monkeypatch.setattr(ys, "registry_from_net", lambda _net: registry)


def _external(**extra):
    UPLOADS["d1"] = ("Client Dispatch.csv", DISPATCH)
    UPLOADS["l1"] = ("loads.csv", LOADS)
    return _note(
        "gridspine_upload_external_dispatch",
        dispatch_file_id="d1",
        loads_file_id="l1",
        **extra,
    )


def test_an_external_upload_stored_and_wired_into_the_config_is_completed(
    study, stub_grid
):
    note = _external()
    gs.upload_external_dispatch(
        study, DISPATCH, "Client Dispatch.csv", LOADS, "loads.csv"
    )
    assert _verdict(note)["outcome"] == "completed"


def test_an_external_upload_whose_stored_bytes_differ_is_not_completed(
    study, stub_grid
):
    note = _external()
    gs.upload_external_dispatch(
        study, DISPATCH, "Client Dispatch.csv", LOADS, "loads.csv"
    )
    _put(study, "uploads/external/Client_Dispatch.csv", DISPATCH + b"x")
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert verdict["paths_not_done"] == ["uploads/external/Client_Dispatch.csv"]


def test_an_external_upload_not_wired_into_the_config_is_not_completed(
    study, stub_grid
):
    note = _external()
    gs.upload_external_dispatch(
        study, DISPATCH, "Client Dispatch.csv", LOADS, "loads.csv"
    )
    gs._write_config(
        study,
        gs.StudyConfig.from_json(
            {
                **gs.stored_config(study).to_json(),
                "from_external": None,
                "from_external_loads": None,
            }
        ),
    )
    assert _verdict(note)["paths_not_done"] == ["config.json"]


def test_an_external_upload_that_left_its_staging_files_is_partial(study, stub_grid):
    note = _external()
    gs.upload_external_dispatch(
        study, DISPATCH, "Client Dispatch.csv", LOADS, "loads.csv"
    )
    _put(study, "uploads/external/.staging-x/dispatch.csv", DISPATCH)
    verdict = _verdict(note)
    assert (verdict["outcome"], verdict["reason"]) == ("partial", "extra_edits")
    assert verdict["paths_extra"] == ["uploads/external/.staging-x/dispatch.csv"]


def test_a_refused_external_upload_reads_failed(study, stub_grid):
    UPLOADS["d1"] = ("d.csv", DISPATCH + b"G99,0,50.0,5.0,1\nG99,1,50.0,5.0,1\n")
    note = _note("gridspine_upload_external_dispatch", dispatch_file_id="d1")
    with pytest.raises(HTTPException):
        gs.upload_external_dispatch(study, UPLOADS["d1"][1], "d.csv")
    assert outcomes.project_raised(note)["outcome"] == "failed"


# ── PowerFactory read-back upload ───────────────────────────────────────────


def _readback(branches=True):
    UPLOADS["b1"] = ("case39_h19.csv", BUS)
    args = {"hour": HOUR, "bus_file_id": "b1"}
    if branches:
        UPLOADS["r1"] = ("branches.csv", BRANCH)
        args["branches_file_id"] = "r1"
    return _note("gridspine_upload_readback", **args)


def test_a_readback_upload_kept_and_copied_into_the_bundle_is_completed(study):
    _bundle(study)
    note = _readback()
    gs.upload_readback(study, HOUR, BUS, "case39_h19.csv", BRANCH, "branches.csv")
    assert _verdict(note)["outcome"] == "completed"


def test_a_readback_upload_without_branches_expects_none_in_the_bundle(study):
    _bundle(study)
    note = _readback(branches=False)
    gs.upload_readback(study, HOUR, BUS, "case39_h19.csv")
    assert _verdict(note)["outcome"] == "completed"
    _put(study, f"run/bundle_h{HOUR}/pf_branches.csv", BRANCH)
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_readback_whose_bundle_copy_differs_is_not_completed(study):
    _bundle(study)
    note = _readback()
    gs.upload_readback(study, HOUR, BUS, "case39_h19.csv", BRANCH, "branches.csv")
    _put(study, f"run/bundle_h{HOUR}/pf_bus.csv", BUS + b"\n")
    assert _verdict(note)["paths_not_done"] == [f"run/bundle_h{HOUR}/pf_bus.csv"]


def test_a_readback_without_the_comparison_files_is_not_completed(study):
    _bundle(study)
    note = _readback()
    gs.upload_readback(study, HOUR, BUS, "case39_h19.csv", BRANCH, "branches.csv")
    (gs.run_dir(study) / f"bundle_h{HOUR}" / "readback.json").unlink()
    assert _verdict(note)["paths_not_done"] == [f"run/bundle_h{HOUR}/readback.json"]


def test_a_readback_the_engine_refused_after_keeping_the_upload_is_uncertain(study):
    _bundle(study)
    UPLOADS["b1"] = ("bad.csv", b"bus_name,vm_pu,va_degree\nBUS_01,1.0,0\n")
    note = _note("gridspine_upload_readback", hour=HOUR, bus_file_id="b1")
    with pytest.raises(HTTPException):
        gs.upload_readback(study, HOUR, UPLOADS["b1"][1], "bad.csv")
    assert outcomes.project_raised(note)["outcome"] == "uncertain"


# ── hand-off bundle export ──────────────────────────────────────────────────


def test_an_export_whose_zip_holds_the_bundle_files_is_completed(study):
    _bundle(study)
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    gs.export_handoff_bundle(study, HOUR)
    assert _verdict(note)["outcome"] == "completed"


def test_an_export_is_compared_by_entry_content_not_by_the_zip_hash(study):
    _bundle(study)
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    gs.export_handoff_bundle(study, HOUR)
    path = _root(study) / f"bundle_h{HOUR}.zip"
    entries = {}
    with zipfile.ZipFile(path) as zf:
        for i in zf.infolist():
            entries[i.filename] = zf.read(i)
    with zipfile.ZipFile(
        path, "w", zipfile.ZIP_STORED
    ) as zf:  # other bytes, same content
        for name, data in reversed(list(entries.items())):
            zf.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), data)
    assert _verdict(note)["outcome"] == "completed"


@pytest.mark.parametrize("damage", ["content", "missing", "extra"])
def test_an_export_whose_zip_differs_from_the_bundle_is_not_completed(study, damage):
    _bundle(study)
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    gs.export_handoff_bundle(study, HOUR)
    path = _root(study) / f"bundle_h{HOUR}.zip"
    with zipfile.ZipFile(path) as zf:
        entries = {i.filename: zf.read(i) for i in zf.infolist()}
    first = sorted(entries)[0]
    if damage == "content":
        entries[first] += b"x"
    elif damage == "missing":
        del entries[first]
    else:
        entries[f"bundle_h{HOUR}/extra.csv"] = b"x"
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    assert _verdict(note)["paths_not_done"] == [f"bundle_h{HOUR}.zip"]


def test_an_export_with_no_zip_is_failed_and_a_corrupt_zip_is_not_completed(study):
    _bundle(study)
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    assert _verdict(note)["outcome"] == "failed"
    _put(study, f"bundle_h{HOUR}.zip", b"not a zip")
    assert _verdict(note)["outcome"] == "uncertain"


def test_an_export_for_an_hour_with_no_bundle_reads_failed(study):
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    assert outcomes.project_raised(note)["outcome"] == "failed"


# ── an unreadable store never reads verified ────────────────────────────────


def test_a_tree_that_cannot_be_read_is_uncertain(study, monkeypatch):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})

    def boom(root, keep):
        raise R._Unreadable("walk")

    monkeypatch.setattr(R, "_tree", boom)
    assert _verdict(note) == {
        "version": outcomes.VERSION,
        "outcome": "uncertain",
        "reason": "readback_failed",
    }


def test_a_call_with_no_note_is_uncertain():
    assert R.classify({"tool": "x", "error": True}, None)["reason"] == "no_submission"


# ── capacity and connection (engine-computed numbers) ───────────────────────
# One real study, solved once and copied into each test's project (as
# tests/test_gridspine_service.py does).

_RUN_CACHE: dict = {}


@pytest.fixture
def ran(user_and_db, tmp_path_factory, monkeypatch):
    db, user = user_and_db
    out = gs.create_study(
        db, user, NAME, config={"hours": 24, "k": 1, "window": 24, "overlap": 0}
    )
    row = db.get(Project, uuid.UUID(out["id"]))
    target = gs.gridspine_dir(row)
    if "dir" not in _RUN_CACHE:
        gs.run_pipeline(db, row, queued=False)
        cache = tmp_path_factory.mktemp("gridspine_cache") / "gridspine"
        shutil.copytree(target, cache)
        _RUN_CACHE["dir"] = cache
    else:
        shutil.copytree(_RUN_CACHE["dir"], target, dirs_exist_ok=True)
    monkeypatch.setattr(chat_tools, "_require_active_project", lambda: NAME)
    return row


def _csv(row, rel):
    return pd.read_csv(_root(row) / rel, dtype={"assessment_id": str})


def _rewrite(row, rel, change):
    df = _csv(row, rel)
    change(df)
    df.to_csv(_root(row) / rel, index=False)


def test_a_capacity_computation_that_stored_ac_rows_at_every_hour_is_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    assert _verdict(note)["outcome"] == "completed"


def test_a_capacity_computation_that_stored_nothing_is_failed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    assert _verdict(note)["outcome"] == "failed"
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_capacity_row_still_marked_dc_at_one_hour_is_not_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")

    def undo(df):
        mask = (df["bus"] == "BUS_16") & (df["kind"] == "load")
        df.loc[mask.idxmax(), "method"] = "dc"

    _rewrite(ran, "run/capacity.csv", undo)
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert "run/capacity.csv" in verdict["paths_not_done"]


def test_a_capacity_computation_for_another_bus_is_not_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_15", "load")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_capacity_computation_that_changed_another_row_is_not_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")

    def touch(df):
        mask = (df["bus"] != "BUS_16") & (df["kind"] == "load")
        df.loc[mask.idxmax(), "dc_estimate_mw"] += 1.0

    _rewrite(ran, "run/capacity.csv", touch)
    assert _verdict(note)["paths_not_done"] == ["run/capacity.csv"]


def test_a_float_the_service_re_reads_one_ulp_away_is_not_another_row_changed(ran):
    """The service re-reads and re-writes the rows it does not touch; pandas'
    default CSV parser moves some doubles by one ulp each way. That drift
    (a solve-dependent flake in CI) is not an edit of another row."""
    drifting = 236.48294996003634  # parse(repr(parse(repr(x)))) != parse(repr(x))

    def seed(df):
        mask = (df["bus"] != "BUS_16") | (df["kind"] != "load")
        df.loc[mask.idxmax(), "dc_estimate_mw"] = drifting

    _rewrite(ran, "run/capacity.csv", seed)
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    assert _verdict(note)["outcome"] == "completed"


def _other_capacity_row(df):
    return ((df["bus"] != "BUS_16") | (df["kind"] != "load")).idxmax()


def _edit_other_capacity(ran, edit):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    _rewrite(ran, "run/capacity.csv", edit)
    return _verdict(note)


def test_a_one_in_a_million_edit_of_another_capacity_row_is_not_completed(ran):
    def edit(df):
        df.loc[_other_capacity_row(df), "dc_estimate_mw"] *= 1 + 1e-6

    assert _edit_other_capacity(ran, edit)["paths_not_done"] == ["run/capacity.csv"]


def test_a_deleted_untouched_capacity_row_is_not_completed(ran):
    def edit(df):
        df.drop(_other_capacity_row(df), inplace=True)

    assert _edit_other_capacity(ran, edit)["paths_not_done"] == ["run/capacity.csv"]


def test_an_added_capacity_row_is_not_completed(ran):
    def edit(df):
        row = df.loc[[_other_capacity_row(df)]].copy()
        row["hour"] = int(df["hour"].max()) + 1
        df.loc[len(df)] = row.iloc[0]

    assert _edit_other_capacity(ran, edit)["paths_not_done"] == ["run/capacity.csv"]


def test_the_untouched_rows_compare_by_key_column_and_value():
    same = R._same_records
    row = {"a": 1.0, "b": "x"}
    assert same({1: row}, {1: dict(row)})
    assert not same({1: row}, {})  # a deleted row
    assert not same({}, {1: row})  # an added row
    assert not same({1: row}, {2: row})  # another key
    assert not same({1: row}, {1: {"a": 1.0}})  # a missing column
    assert not same({1: row}, {1: {"a": 1.0, "c": "x"}})  # another column
    assert not same({1: row}, {1: {"a": 1.0, "b": "y"}})  # another text value
    assert not same({1: {"a": 1}}, {1: {"a": 1.0000001}})  # an int is not a float
    assert same({1: {"a": 1.0}}, {1: {"a": 1.0 + 1e-12}})
    assert not same({1: {"a": 1.0}}, {1: {"a": 1.0 + 1e-6}})


def test_a_capacity_bundle_copy_without_the_ac_row_is_not_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    hour = R._bundle_hours(R._tree(_root(ran), lambda rel: False))[0]
    rel = f"run/bundle_h{hour}/capacity.csv"
    _rewrite(
        ran,
        rel,
        lambda df: df.drop(
            df[(df["bus"] == "BUS_16") & (df["kind"] == "load")].index, inplace=True
        ),
    )
    assert _verdict(note)["paths_not_done"] == [rel]


def test_a_capacity_table_the_service_would_not_accept_is_not_completed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    (_root(ran) / "run" / "capacity.csv").write_text("bus,hour\nBUS_16,1\n")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_capacity_computation_the_service_refuses_reads_failed(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_99", kind="load")
    with pytest.raises(HTTPException):
        gs.compute_capacity(ran, "BUS_99", "load")
    assert outcomes.project_raised(note)["outcome"] == "failed"


def _assess():
    return _note("gridspine_assess_connection", **FACILITY)


def test_an_assessment_stored_with_the_requests_facility_is_completed(ran):
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    assert _verdict(note)["outcome"] == "completed"


def test_an_assessment_that_stored_nothing_is_failed(ran):
    assert _verdict(_assess())["outcome"] == "failed"


@pytest.mark.parametrize("column", ["load_mw", "bus", "onsite_converter"])
def test_an_assessment_with_another_facility_value_is_not_completed(ran, column):
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    other = {"load_mw": 1.0, "bus": "BUS_15", "onsite_converter": False}[column]

    def change(df):
        df[column] = other

    _rewrite(ran, "run/connection.csv", change)
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert "run/connection.csv" in verdict["paths_not_done"]


def test_an_assessment_missing_at_one_hour_is_not_completed(ran):
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    _rewrite(
        ran,
        "run/connection.csv",
        lambda df: df.drop(df[df["hour"] == df["hour"].iloc[0]].index, inplace=True),
    )
    assert _verdict(note)["paths_not_done"] == ["run/connection.csv"]


def test_an_assessment_that_changed_another_assessment_is_not_completed(ran):
    gs.assess_facility(ran, {**FACILITY, "load_mw": 50.0})
    note = _assess()
    gs.assess_facility(ran, FACILITY)

    def touch(df):
        df.loc[df["load_mw"] == 50.0, "onsite_mw"] = 1.0

    _rewrite(ran, "run/connection.csv", touch)
    assert _verdict(note)["paths_not_done"] == ["run/connection.csv"]


def test_an_assessment_bundle_copy_with_another_facility_is_not_completed(ran):
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    hour = R._bundle_hours(R._tree(_root(ran), lambda rel: False))[0]
    rel = f"run/bundle_h{hour}/connection.csv"

    def change(df):
        df["load_mw"] = 1.0

    _rewrite(ran, rel, change)
    assert _verdict(note)["paths_not_done"] == [rel]


def _other_assessment(ran, edit):
    gs.assess_facility(ran, {**FACILITY, "load_mw": 50.0})
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    _rewrite(ran, "run/connection.csv", edit)
    return _verdict(note)


def test_a_float_re_read_one_ulp_away_in_another_assessment_is_not_a_change(ran):
    drifting = 236.48294996003634
    gs.assess_facility(ran, {**FACILITY, "load_mw": 50.0})

    def seed(df):
        df.loc[df["load_mw"] == 50.0, "onsite_mw"] = drifting

    _rewrite(ran, "run/connection.csv", seed)
    note = _assess()
    gs.assess_facility(ran, FACILITY)
    assert _verdict(note)["outcome"] == "completed"


def test_a_one_in_a_million_edit_of_another_assessment_is_not_completed(ran):
    def edit(df):
        df.loc[df["load_mw"] == 50.0, "load_pf"] *= 1 + 1e-6

    assert _other_assessment(ran, edit)["paths_not_done"] == ["run/connection.csv"]


def test_a_deleted_row_of_another_assessment_is_not_completed(ran):
    def edit(df):
        df.drop(df[df["load_mw"] == 50.0].index[:1], inplace=True)

    assert _other_assessment(ran, edit)["paths_not_done"] == ["run/connection.csv"]


def test_an_assessment_the_service_refuses_reads_failed(ran):
    note = _note("gridspine_assess_connection", **{**FACILITY, "bus": "BUS_99"})
    with pytest.raises(HTTPException):
        gs.assess_facility(ran, {**FACILITY, "bus": "BUS_99"})
    assert outcomes.project_raised(note)["outcome"] == "failed"


def test_a_busy_capacity_lock_reads_uncertain_not_verified(ran, monkeypatch):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    monkeypatch.setattr(R, "_held", R._held)
    from harness import campus_file_readback as C

    monkeypatch.setattr(C, "_LOCK_WAIT_S", 0.05)
    with note["lock"]:
        assert _verdict(note)["reason"] == "readback_failed"


# ── review F1-F3 ────────────────────────────────────────────────────────────


def test_a_target_that_cannot_be_opened_is_uncertain_not_absent(study, monkeypatch):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})
    real = open

    def fake(path, *a, **k):
        if str(path).endswith("config.json"):
            raise PermissionError("denied")  # not FileNotFoundError
        return real(path, *a, **k)

    monkeypatch.setattr(R, "open", fake, raising=False)
    assert _verdict(note)["reason"] == "readback_failed"


def test_a_walk_that_cannot_list_a_folder_is_uncertain_not_empty(study, monkeypatch):
    note = _note("gridspine_update_config", k=2)
    gs.update_config(study, {"k": 2})

    def walk(root, onerror=None, **kw):
        onerror(PermissionError("denied"))
        return iter(())

    monkeypatch.setattr(R.os, "walk", walk)
    assert _verdict(note)["reason"] == "readback_failed"


def test_a_missing_folder_is_absent_not_unreadable(study):
    note = _note("gridspine_update_config", k=2)
    shutil.rmtree(_root(study))
    assert _verdict(note)["reason"] == "not_as_requested"


def test_a_project_of_another_kind_with_the_matching_config_is_not_created(
    user_and_db,
):
    db, user = user_and_db
    note = outcomes.note_write(
        "gridspine_create_study", {"name": "Plain", "config": CONFIG}
    )
    plain = project_registry.create_root(db, user, "Plain")
    gs._write_config(
        plain, gs.config_for_dir(R._root(plain), {**CONFIG, "outdir": "."})
    )
    verdict = _verdict(note)
    assert verdict["outcome"] == "uncertain"
    assert verdict["paths_not_done"] == ["@project"]


def test_a_capacity_computation_with_no_hour_to_ask_for_is_uncertain(ran):
    (_root(ran) / "run" / "capacity.csv").write_text(
        "bus,hour,kind,capacity_mw,dc_estimate_mw,binding_kind,binding_element,"
        "binding_contingency,binding_preexisting,method\n"
    )
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    verdict = _verdict(note)
    assert (verdict["outcome"], verdict["reason"]) == ("uncertain", "not_as_requested")


def test_a_nested_path_is_an_extra_edit_not_a_target(ran):
    note = _note("gridspine_compute_capacity", bus="BUS_16", kind="load")
    gs.compute_capacity(ran, "BUS_16", "load")
    _put(ran, "run/bundle_h1/capacity.csv/extra.csv", "x")
    verdict = _verdict(note)
    assert verdict["outcome"] == "partial"
    assert verdict["paths_extra"] == ["run/bundle_h1/capacity.csv/extra.csv"]


# ── review F4: a build without gridspine ────────────────────────────────────


@pytest.fixture
def no_engine(monkeypatch):
    import sys

    for name in (
        "gridspine.schema.capacity",
        "gridspine.schema.connection",
        "gridspine.drivers.connection",
    ):
        monkeypatch.setitem(sys.modules, name, None)


@pytest.mark.parametrize(
    "tool, args, service",
    [
        (
            "gridspine_compute_capacity",
            {"bus": "BUS_16", "kind": "load"},
            lambda row: gs.compute_capacity(row, "BUS_16", "load"),
        ),
        (
            "gridspine_assess_connection",
            FACILITY,
            lambda row: gs.assess_facility(row, FACILITY),
        ),
    ],
)
def test_a_build_without_the_engine_reads_uncertain_never_raises(
    ran, monkeypatch, tool, args, service
):
    note = _note(tool, **args)
    service(ran)
    import sys

    for name in (
        "gridspine.schema.capacity",
        "gridspine.schema.connection",
        "gridspine.drivers.connection",
    ):
        monkeypatch.setitem(sys.modules, name, None)
    for verdict in (_verdict(note), outcomes.project_raised(note)):
        assert verdict["outcome"] == "uncertain"


def test_a_note_taken_without_the_engine_is_no_submission(ran, no_engine):
    note = _assess()
    assert note == {"tool": "gridspine_assess_connection", "error": True}
    assert _verdict(note)["reason"] == "no_submission"


def test_the_note_of_a_run_out_of_date_is_no_extra_file(study, monkeypatch):
    _bundle(study)
    note = _note("gridspine_export_handoff_bundle", hour=HOUR)
    monkeypatch.setattr(gs, "stage_status_for_dir", lambda d: {"freshness": "stale"})
    gs.export_handoff_bundle(study, HOUR)
    with zipfile.ZipFile(_root(study) / f"bundle_h{HOUR}.zip") as zf:
        assert f"bundle_h{HOUR}/OUT_OF_DATE.txt" in zf.namelist()
    assert _verdict(note)["outcome"] == "completed"
