"""A3.6 (AA 42, slice 2b): the pending-profile tools read back the job store.

generate_{load,availability,series,renewable}_profile, preview_default_series,
pending_profile_from_current, refine_generated_profile, upload_series_file and
upload_load_profiles_file write pending artifacts only. Their `_outcome` comes
from `harness.pending_readback`: the project's `profiles_pending` directory and
the profile jobs on the solve queue, listed before the handler and read after it.
A successful return with a wrong read-back is not completed.
"""

import json
import time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from harness import effect_map, outcomes, pending_readback
from services import chat_tools, project_registry
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_write_outcomes import _stream

SNAPS = pd.date_range("2025-01-01", periods=8760, freq="h", name="snapshot")
NAME = "Pending Site"
PID: dict = {}


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(SNAPS)
    n.add("Bus", "B1", x=8.0, y=50.0, carrier="AC")
    n.add("Bus", "H", carrier="heat")
    n.add("Bus", "grid", carrier="AC")
    n.add("Carrier", ["wind", "gas"])
    n.add("Link", "poc", bus0="grid", bus1="B1", p_nom=3.0)
    n.add("Link", "hp", bus0="B1", bus1="H", p_nom=5.0)
    for load in ("office", "plant"):
        n.add("Load", load, bus="B1", p_set=1.0)
    n.add("Generator", "g_wind", bus="B1", carrier="wind", p_nom=10.0)
    n.add("Generator", "chp", bus="B1", carrier="gas", p_nom=10.0)
    return n


@pytest.fixture
def project(client, install_network, session_ctx):
    install_network(_network())
    resp = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert resp.status_code == 200, resp.text
    ctx = session_ctx(client)
    ctx.user_ts[("loads", "p_set", "plant")] = pd.Series(1.0, index=SNAPS)
    ctx.solver_state.setdefault("solver_config", SimpleNamespace()).commercial = {
        "poc_link": "poc"
    }
    binding = PyPSAService.bind_request_context(ctx)
    cell = PyPSAService.bind_turn_cell()
    try:
        with chat_tools._acting() as (db, user):
            proj = project_registry.resolve_project(db, user, NAME)
            PID["id"] = str(proj.id)
            PID["dir"] = project_registry.project_dir(proj)
        yield ctx
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def _out(result):
    if "_outcome" in result:
        return result["_outcome"]
    head = '{"_outcome": '
    assert result["preview"].startswith(head), result
    return json.JSONDecoder().raw_decode(result["preview"][len(head) :])[0]


def _args(tool):
    pid = {"project_id": PID["id"]}
    return {
        "generate_load_profile": {
            **pid,
            "archetype": "industrial",
            "loads": ["plant"],
            "params": {"shifts": 2, "annual_mwh": 5000.0},
            "year": 2025,
        },
        "generate_availability_profile": {
            **pid,
            "kind": "maintenance",
            "generators": ["chp"],
            "params": {"windows": [{"from": "07-03", "to": "07-16"}]},
        },
        "generate_series_profile": {
            **pid,
            "kind": "cop",
            "components": ["hp"],
            "params": {
                "ambient_annual_mean_c": 10.0,
                "ambient_seasonal_amplitude_k": 8.0,
                "ambient_diurnal_amplitude_k": 3.0,
            },
        },
        "pending_profile_from_current": {
            **pid,
            "component_type": "loads",
            "attribute": "p_set",
            "component": "plant",
        },
        "generate_renewable_profile": {
            **pid,
            "technology": "wind",
            "year": 2023,
            "points": [{"id": "g_wind", "lon": 8.0, "lat": 50.0}],
        },
    }[tool]


def _pending():
    return PID["dir"] / "profiles_pending"


def _ids():
    return sorted(p.stem for p in _pending().glob("*.json"))


def _tamper(tool, args, call=None, real=None):
    note = outcomes.note_write(tool, args)
    getattr(chat_tools, real or tool)(**(args if real is None else args))
    if call:
        call(PyPSAService.get_active_context())
    return outcomes.project_write(note)


def _wait_queue():
    from services import solve_queue as sq

    deadline = time.time() + 90
    while time.time() < deadline:
        if all(j["status"] in sq._TERMINAL for j in sq.solve_queue.list_jobs()):
            return
        time.sleep(0.1)


SYNC = (
    "generate_load_profile",
    "generate_availability_profile",
    "generate_series_profile",
    "pending_profile_from_current",
)


def test_the_pending_tools_are_verified():
    for tool in outcomes.PENDING_TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert effect_map.verified(tool)


@pytest.mark.parametrize("tool", SYNC)
def test_a_pending_artifact_as_requested_is_completed(project, harness, tool):
    out = _out(_stream(harness, tool, _args(tool)))
    assert out["outcome"] == "completed", out
    assert out["counts"]["right"] == 1


def test_the_queued_renewable_generator_is_completed_once_queued(project, harness):
    out = _out(
        _stream(
            harness, "generate_renewable_profile", _args("generate_renewable_profile")
        )
    )
    assert out["outcome"] == "completed", out
    _wait_queue()


@pytest.mark.parametrize("tool", SYNC)
def test_a_call_that_stored_nothing_is_failed(project, monkeypatch, tool):
    monkeypatch.setitem(chat_tools.DISPATCHERS, tool, lambda **kw: {"job_id": "x"})
    note = outcomes.note_write(tool, _args(tool))
    assert outcomes.project_write(note)["outcome"] == "failed"


def test_an_artifact_for_other_points_is_not_completed(project):
    args = _args("generate_load_profile")
    note = outcomes.note_write("generate_load_profile", args)
    chat_tools.generate_load_profile(**{**args, "loads": ["office"]})
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


def test_a_second_artifact_is_not_completed(project):
    args = _args("generate_load_profile")
    note = outcomes.note_write("generate_load_profile", args)
    chat_tools.generate_load_profile(**args)
    chat_tools.generate_load_profile(**args)
    out = outcomes.project_write(note)
    assert out["outcome"] == "partial" and out["reason"] == "wrong_count", out


def test_an_artifact_with_a_gap_is_not_completed(project):
    import xarray as xr

    def gap(ctx):
        nc = _pending() / f"{(set(_ids()) - before).pop()}.nc"
        with xr.open_dataset(nc) as ds:
            frame = ds.load().to_dataframe()
        frame.iloc[10, 0] = np.nan
        frame.to_xarray().to_netcdf(nc)

    before = set(_ids())
    out = _tamper("generate_load_profile", _args("generate_load_profile"), gap)
    assert out["outcome"] != "completed", out


def test_a_call_that_also_edited_the_network_is_partial(project):
    def edit(ctx):
        ctx.network.generators.loc["chp", "p_nom"] = 99.0

    out = _tamper("generate_load_profile", _args("generate_load_profile"), edit)
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out


def test_a_call_that_also_wrote_the_series_store_is_partial(project):
    def edit(ctx):
        ctx.user_ts[("loads", "p_set", "office")] = pd.Series(0.5, index=SNAPS)

    out = _tamper("generate_load_profile", _args("generate_load_profile"), edit)
    assert out["outcome"] == "partial", out


def test_a_call_that_edited_an_older_job_is_partial(project):
    chat_tools.generate_load_profile(**_args("generate_load_profile"))
    old = _ids()[0]

    def edit(ctx):
        path = _pending() / f"{old}.json"
        path.write_text(path.read_text().replace('"points"', '"points" ', 1))

    out = _tamper(
        "generate_availability_profile", _args("generate_availability_profile"), edit
    )
    assert out["outcome"] == "partial", out
    assert f"/pending/{old}" in out["paths_extra"]


def test_a_raise_before_writing_is_failed_and_after_writing_uncertain(project):
    note = outcomes.note_write("generate_load_profile", _args("generate_load_profile"))
    assert outcomes.project_raised(note)["outcome"] == "failed"
    chat_tools.generate_load_profile(**_args("generate_load_profile"))
    assert outcomes.project_raised(note)["outcome"] == "uncertain"


# ── refine ──────────────────────────────────────────────────────────────────


def _refine_args():
    chat_tools.generate_load_profile(**_args("generate_load_profile"))
    job = _ids()[-1]
    return {
        "project_id": PID["id"],
        "job_id": job,
        "ops": [{"op": "scale_peak_to", "value": 2.0}],
    }


def test_a_refine_child_as_requested_is_completed(project, harness):
    out = _out(_stream(harness, "refine_generated_profile", _refine_args()))
    assert out["outcome"] == "completed", out


def test_a_refine_of_another_job_is_not_completed(project):
    args = _refine_args()
    chat_tools.generate_availability_profile(**_args("generate_availability_profile"))
    other = [j for j in _ids() if j != args["job_id"]][-1]
    note = outcomes.note_write("refine_generated_profile", args)
    chat_tools.refine_generated_profile(**{**args, "job_id": other})
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


def test_a_refine_that_added_no_op_is_not_completed(project):
    args = _refine_args()
    note = outcomes.note_write("refine_generated_profile", args)
    chat_tools.refine_generated_profile(
        **{
            **args,
            "ops": [{"op": "set_cap", "value": 0.9}, {"op": "set_floor", "value": 0.1}],
        }
    )
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


# ── uploads and defaults ────────────────────────────────────────────────────


def _upload(client, body):
    r = client.post(
        f"/api/projects/{NAME}/uploads", files={"file": ("m.csv", body, "text/csv")}
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["file_id"]


def _csv(column):
    frame = pd.DataFrame({column: np.linspace(1.0, 2.0, len(SNAPS))}, index=SNAPS)
    return frame.to_csv().encode()


def test_an_uploaded_series_as_requested_is_completed(project, client, harness):
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "component_type": "loads",
        "attribute": "p_set",
        "component": "plant",
    }
    out = _out(_stream(harness, "upload_series_file", args))
    assert out["outcome"] == "completed", out


def test_uploaded_load_profiles_as_requested_are_completed(project, client, harness):
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "unit": "MW",
    }
    out = _out(_stream(harness, "upload_load_profiles_file", args))
    assert out["outcome"] == "completed", out


def test_default_previews_as_requested_are_completed(project, harness):
    out = _out(_stream(harness, "preview_default_series", {"project_id": PID["id"]}))
    assert out["outcome"] == "completed", out
    assert out["counts"]["new"] >= 1


def test_a_default_preview_that_stored_nothing_is_uncertain(project, monkeypatch):
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, "preview_default_series", lambda **kw: {"rows": []}
    )
    note = outcomes.note_write("preview_default_series", {"project_id": PID["id"]})
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "nothing_stored", out


# ── the holes a hostile review found ────────────────────────────────────────


def _edit_record(job, fn):
    path = _pending() / f"{job}.json"
    record = json.loads(path.read_text())
    fn(record)
    path.write_text(json.dumps(record))


def _new_job(before):
    return (set(_ids()) - set(before)).pop()


def _edit_new(tool, args, fn):
    before = set(_ids())
    note = outcomes.note_write(tool, args)
    getattr(chat_tools, tool)(**args)
    fn(_new_job(before))
    return outcomes.project_write(note)


def _rewrite_nc(job, fn):
    import xarray as xr

    nc = _pending() / f"{job}.nc"
    with xr.open_dataset(nc) as ds:
        frame = ds.load().to_dataframe()
    fn(frame).rename_axis("time").to_xarray().to_netcdf(nc)


def test_a_json_that_names_points_the_data_lacks_is_not_completed(project):
    out = _edit_new(
        "generate_load_profile",
        _args("generate_load_profile"),
        lambda j: _rewrite_nc(j, lambda f: f.rename(columns={"plant": "office"})),
    )
    assert out["outcome"] != "completed", out


def test_a_truncated_artifact_is_not_completed(project):
    out = _edit_new(
        "generate_load_profile",
        _args("generate_load_profile"),
        lambda j: _rewrite_nc(j, lambda f: f.iloc[:5]),
    )
    assert out["outcome"] != "completed", out


def test_an_artifact_with_an_infinite_hour_is_not_completed(project):
    def inf(frame):
        frame.iloc[3, 0] = np.inf
        return frame

    out = _edit_new(
        "generate_load_profile",
        _args("generate_load_profile"),
        lambda j: _rewrite_nc(j, inf),
    )
    assert out["outcome"] != "completed", out


@pytest.mark.parametrize("tool", ["pending_profile_from_current"])
def test_a_record_without_its_target_is_not_completed(project, tool):
    out = _edit_new(
        tool, _args(tool), lambda j: _edit_record(j, lambda r: r.pop("target", None))
    )
    assert out["outcome"] != "completed", out


def test_an_uploaded_series_with_another_target_is_not_completed(project, client):
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "component_type": "loads",
        "attribute": "p_set",
        "component": "plant",
    }
    out = _edit_new(
        "upload_series_file",
        args,
        lambda j: _edit_record(
            j, lambda r: r.update(target=["generators", "p_max_pu"])
        ),
    )
    assert out["outcome"] != "completed", out


def test_an_artifact_for_another_target_is_not_completed(project):
    out = _edit_new(
        "pending_profile_from_current",
        _args("pending_profile_from_current"),
        lambda j: _edit_record(j, lambda r: r.update(target=["loads", "q_set"])),
    )
    assert out["outcome"] != "completed", out


def test_a_non_load_point_in_an_upload_is_not_completed(project, client):
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "unit": "MW",
    }

    def rename(job):
        _edit_record(job, lambda r: r.update(points=["g_wind"]))
        _rewrite_nc(job, lambda f: f.rename(columns={"plant": "g_wind"}))

    out = _edit_new("upload_load_profiles_file", args, rename)
    assert out["outcome"] != "completed", out


def test_an_upload_naming_unknown_columns_reads_the_known_ones(project, client):
    frame = pd.DataFrame(
        {"plant": np.linspace(1, 2, len(SNAPS)), "bogus": 1.0}, index=SNAPS
    )
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, frame.to_csv().encode()),
        "unit": "MW",
    }
    note = outcomes.note_write("upload_load_profiles_file", args)
    assert note["want"]["points"] == {"plant"}
    chat_tools.upload_load_profiles_file(**args)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_an_upload_that_dropped_a_named_load_is_not_completed(project, client):
    frame = pd.DataFrame(
        {"plant": np.linspace(1, 2, len(SNAPS)), "office": 1.0}, index=SNAPS
    )
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, frame.to_csv().encode()),
        "unit": "MW",
    }

    def drop(job):
        _edit_record(job, lambda r: r.update(points=["plant"]))
        _rewrite_nc(job, lambda f: f[["plant"]])

    out = _edit_new("upload_load_profiles_file", args, drop)
    assert out["outcome"] != "completed", out


def test_a_default_without_its_reason_is_not_completed(project):
    def strip(job):
        _edit_record(job, lambda r: r.pop("default", None))

    before = set(_ids())
    note = outcomes.note_write("preview_default_series", {"project_id": PID["id"]})
    chat_tools.preview_default_series(PID["id"])
    for job in set(_ids()) - before:
        strip(job)
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_the_wrong_points_alone_read_failed(project):
    args = _args("generate_load_profile")
    note = outcomes.note_write("generate_load_profile", args)
    chat_tools.generate_load_profile(**{**args, "loads": ["office"]})
    out = outcomes.project_write(note)
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out


def test_an_older_jobs_data_edited_at_the_same_size_is_partial(project):
    chat_tools.generate_load_profile(**_args("generate_load_profile"))
    old = _ids()[0]

    def flip(ctx):
        nc = _pending() / f"{old}.nc"
        raw = bytearray(nc.read_bytes())
        raw[-9] ^= 0x01
        nc.write_bytes(bytes(raw))

    out = _tamper(
        "generate_availability_profile", _args("generate_availability_profile"), flip
    )
    assert out["outcome"] == "partial", out


# refine: op identity and undo


def test_a_refine_with_another_op_is_not_completed(project):
    args = _refine_args()
    note = outcomes.note_write("refine_generated_profile", args)
    chat_tools.refine_generated_profile(
        **{**args, "ops": [{"op": "set_cap", "value": 0.9}]}
    )
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_an_undo_refine_as_requested_is_completed(project):
    args = _refine_args()
    chat_tools.refine_generated_profile(**args)
    child = _ids()[-1] if _ids()[-1] != args["job_id"] else _ids()[0]
    # the newest artifact is the refine child
    child = max(_ids(), key=lambda j: (_pending() / f"{j}.nc").stat().st_mtime)
    undo = {"project_id": PID["id"], "job_id": child, "undo_index": 0}
    note = outcomes.note_write("refine_generated_profile", undo)
    chat_tools.refine_generated_profile(**undo)
    out = outcomes.project_write(note)
    assert out["outcome"] == "completed", out


def test_an_undo_of_another_step_is_not_completed(project):
    args = _refine_args()
    chat_tools.refine_generated_profile(**args)
    child = max(_ids(), key=lambda j: (_pending() / f"{j}.nc").stat().st_mtime)
    undo = {"project_id": PID["id"], "job_id": child, "undo_index": 0}
    note = outcomes.note_write("refine_generated_profile", undo)
    chat_tools.refine_generated_profile(**undo)
    new = (set(_ids()) - set(note["jobs_before"])).pop()
    _edit_record(new, lambda r: r.update(undone={"index": 3, "op": "scale_peak_to"}))
    assert outcomes.project_write(note)["outcome"] != "completed"


# the renewable queue, and the pure paths


def _crafted(tool, args, **change):
    note = outcomes.note_write(tool, args)
    read = pending_readback.read(note)
    read.update(change)
    return pending_readback.classify(note, read)


def _queued(points, status="queued"):
    return {"points": set(points), "status": status}


def test_a_queued_job_for_other_points_is_not_completed(project):
    args = _args("generate_renewable_profile")
    out = _crafted(
        "generate_renewable_profile",
        args,
        queued_after={"j1": _queued({"chp"})},
    )
    assert out["outcome"] == "partial" and out["reason"] == "not_as_requested", out


def test_a_queued_job_for_the_points_is_completed(project):
    args = _args("generate_renewable_profile")
    out = _crafted(
        "generate_renewable_profile", args, queued_after={"j1": _queued({"g_wind"})}
    )
    assert out["outcome"] == "completed", out


def test_a_failed_queued_job_is_not_completed(project):
    args = _args("generate_renewable_profile")
    out = _crafted(
        "generate_renewable_profile",
        args,
        queued_after={"j1": _queued({"g_wind"}, "failed")},
    )
    assert out["outcome"] != "completed", out


def test_two_queued_jobs_are_not_completed(project):
    args = _args("generate_renewable_profile")
    out = _crafted(
        "generate_renewable_profile",
        args,
        queued_after={"j1": _queued({"g_wind"}), "j2": _queued({"g_wind"})},
    )
    assert out["outcome"] == "partial" and out["reason"] == "wrong_count", out


def test_nothing_queued_and_nothing_stored_is_failed(project):
    out = _crafted("generate_renewable_profile", _args("generate_renewable_profile"))
    assert out["outcome"] == "failed", out


def _queued_artifact(job_id, *, well_formed):
    """A stored artifact as `read` returns it; malformed: no data, no rows."""
    if not well_formed:
        return {
            "record": {"job_id": job_id, "points": ["g_wind"]},
            "columns": {},
            "rows": None,
        }
    col = {"n": 8760, "finite": 8760, "inf": 0}
    return {
        "record": {"job_id": job_id, "points": ["g_wind"]},
        "columns": {"g_wind": col},
        "rows": 8760,
    }


def test_a_well_formed_artifact_of_another_job_is_not_the_queued_jobs(project):
    out = _crafted(
        "generate_renewable_profile",
        _args("generate_renewable_profile"),
        queued_after={"j1": _queued({"g_wind"})},
        artifacts={"stray": _queued_artifact("stray", well_formed=True)},
    )
    assert out["outcome"] == "partial" and out["reason"] == "not_as_requested", out


def test_a_malformed_artifact_of_the_queued_job_is_not_completed(project):
    out = _crafted(
        "generate_renewable_profile",
        _args("generate_renewable_profile"),
        queued_after={"j1": _queued({"g_wind"})},
        artifacts={"j1": _queued_artifact("j1", well_formed=False)},
    )
    assert out["outcome"] == "partial" and out["reason"] is None, out
    assert out["paths_not_done"] == ["/pending/j1"], out


def test_a_well_formed_artifact_of_the_queued_job_is_completed(project):
    out = _crafted(
        "generate_renewable_profile",
        _args("generate_renewable_profile"),
        queued_after={"j1": _queued({"g_wind"})},
        artifacts={"j1": _queued_artifact("j1", well_formed=True)},
    )
    assert out["outcome"] == "completed", out


def test_a_moved_revision_or_context_is_uncertain(project):
    args = _args("generate_load_profile")
    note = outcomes.note_write("generate_load_profile", args)
    chat_tools.generate_load_profile(**args)
    read = pending_readback.read(note)
    assert (
        pending_readback.classify(note, {**read, "revision_end": "moved"})["reason"]
        == "revision_moved"
    )
    other = dict(note, ctx=object())
    assert pending_readback.read(other)["error"] == "other_context"


def test_only_the_oldest_jobs_may_be_swept(project):
    from services.profile_gen.job import KEEP_PENDING

    for _ in range(KEEP_PENDING):
        chat_tools.generate_load_profile(**_args("generate_load_profile"))
    args = _args("generate_availability_profile")
    note = outcomes.note_write("generate_availability_profile", args)
    chat_tools.generate_availability_profile(**args)
    out = pending_readback.classify(note, pending_readback.read(note))
    assert out["outcome"] == "completed", out  # the oldest went, as the app does
    newest = max(note["mtimes_before"], key=note["mtimes_before"].get)
    read = pending_readback.read(note)
    read["jobs_after"] = {k: v for k, v in read["jobs_after"].items() if k != newest}
    read["jobs_after"].update(
        {
            k: v
            for k, v in note["jobs_before"].items()
            if k not in read["jobs_after"]
            and k != newest
            and k not in read["jobs_after"]
        }
    )
    out = pending_readback.classify(note, read)
    assert out["outcome"] == "partial", out


def test_a_raise_after_queueing_is_uncertain(project):
    note = outcomes.note_write(
        "generate_renewable_profile", _args("generate_renewable_profile")
    )
    chat_tools.generate_renewable_profile(**_args("generate_renewable_profile"))
    assert outcomes.project_raised(note)["outcome"] == "uncertain"
    _wait_queue()


def test_a_non_load_point_is_caught_when_the_file_header_is_unreadable(
    project, client, monkeypatch
):
    monkeypatch.setattr(pending_readback, "_file_points", lambda *a, **k: None)
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "unit": "MW",
    }

    def rename(job):
        _edit_record(job, lambda r: r.update(points=["g_wind"]))
        _rewrite_nc(job, lambda f: f.rename(columns={"plant": "g_wind"}))

    out = _edit_new("upload_load_profiles_file", args, rename)
    assert out["outcome"] != "completed", out
    assert pending_readback.classify  # the guard under test is `not_loads`
    assert out["reason"] == "not_as_requested"


def test_an_uploaded_series_with_an_infinite_hour_is_not_completed(project, client):
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "component_type": "loads",
        "attribute": "p_set",
        "component": "plant",
    }

    def inf(frame):
        frame.iloc[3, 0] = np.inf
        return frame

    out = _edit_new("upload_series_file", args, lambda j: _rewrite_nc(j, inf))
    assert out["outcome"] != "completed", out


# ── GK B asks P2/P3: the guards a mutant survived ────────────────────────────


def _after(tool, args, **change):
    """Run the handler, read back, then overwrite parts of the read."""
    note = outcomes.note_write(tool, args)
    getattr(chat_tools, tool)(**args)
    read = pending_readback.read(note)
    read.update(change)
    return pending_readback.classify(note, read), note, read


def _upload_args(client, column="plant", **extra):
    return {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv(column)),
        "component_type": "loads",
        "attribute": "p_set",
        "component": "plant",
        **extra,
    }


def test_an_unreadable_upload_header_is_uncertain_not_completed(
    project, client, monkeypatch
):
    monkeypatch.setattr(pending_readback, "_file_points", lambda *a, **k: None)
    args = {
        "project_id": PID["id"],
        "file_id": _upload(client, _csv("plant")),
        "unit": "MW",
    }
    note = outcomes.note_write("upload_load_profiles_file", args)
    chat_tools.upload_load_profiles_file(**args)
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain", out
    assert out["reason"] == "upload_header_unreadable", out


def test_an_unreadable_file_makes_file_points_none(project):
    args = {"project_id": PID["id"], "file_id": "no-such-upload"}
    assert pending_readback._file_points(args, ["plant"]) is None


def _undo(project_args=None):
    args = _refine_args()
    chat_tools.refine_generated_profile(**args)
    child = max(_ids(), key=lambda j: (_pending() / f"{j}.nc").stat().st_mtime)
    return {"project_id": PID["id"], "job_id": child, "undo_index": 0}


def test_an_undo_that_names_another_op_is_not_completed(project):
    undo = _undo()
    out = _edit_new(
        "refine_generated_profile",
        undo,
        lambda j: _edit_record(
            j, lambda r: r.update(undone={"index": 0, "op": "set_cap"})
        ),
    )
    assert out["outcome"] != "completed", out
    assert out["reason"] == "not_as_requested", out


def test_an_undo_re_based_on_an_unrelated_job_is_not_completed(project):
    undo = _undo()
    out = _edit_new(
        "refine_generated_profile",
        undo,
        lambda j: _edit_record(j, lambda r: r.update(based_on="unrelated")),
    )
    assert out["outcome"] != "completed", out


def test_a_refine_child_with_another_row_count_than_its_parent_is_not_completed(
    project,
):
    out = _edit_new(
        "refine_generated_profile",
        _refine_args(),
        lambda j: _rewrite_nc(j, lambda f: f.iloc[:5]),
    )
    assert out["outcome"] != "completed", out
    assert out["reason"] == "not_as_requested", out


def test_a_from_current_artifact_with_another_row_count_is_not_completed(project):
    out = _edit_new(
        "pending_profile_from_current",
        _args("pending_profile_from_current"),
        lambda j: _rewrite_nc(j, lambda f: f.iloc[:5]),
    )
    assert out["outcome"] != "completed", out
    assert out["reason"] == "not_as_requested", out


def test_an_uploaded_series_with_another_row_count_is_not_completed(project, client):
    out = _edit_new(
        "upload_series_file",
        _upload_args(client),
        lambda j: _rewrite_nc(j, lambda f: f.iloc[:5]),
    )
    assert out["outcome"] != "completed", out
    assert out["reason"] == "not_as_requested", out


def test_a_state_that_cannot_be_compared_is_an_extra_edit(project):
    out, _, _ = _after(
        "generate_load_profile",
        _args("generate_load_profile"),
        state=outcomes.UNCOMPARABLE,
    )
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out
    assert out["paths_extra"] == ["/network"], out


def test_an_edit_to_the_series_meta_is_an_extra_edit(project):
    key = ("loads", "p_set", "plant")
    out, _, _ = _after(
        "generate_load_profile",
        _args("generate_load_profile"),
        meta_after={key: "changed"},
    )
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out
    assert out["paths_extra"] == ["/user_ts_meta/loads/p_set/plant"], out


def test_an_edit_to_a_series_table_is_an_extra_edit(project):
    key = ("loads", "p_set", "plant")
    out, _, _ = _after(
        "generate_load_profile",
        _args("generate_load_profile"),
        tables_after={key: "changed"},
    )
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out
    assert out["paths_extra"] == ["/table/loads/p_set/plant"], out


def test_a_sweep_of_more_than_the_overflow_is_partial(project):
    from services.profile_gen.job import KEEP_PENDING

    for _ in range(KEEP_PENDING):
        chat_tools.generate_load_profile(**_args("generate_load_profile"))
    args = _args("generate_availability_profile")
    note = outcomes.note_write("generate_availability_profile", args)
    chat_tools.generate_availability_profile(**args)
    read = pending_readback.read(note)
    oldest = sorted(
        note["jobs_before"], key=lambda j: note["mtimes_before"].get(j, 0.0)
    )
    # exactly one job over the limit: the oldest alone may go, not the next
    assert len(note["jobs_before"]) + 1 - KEEP_PENDING == 1
    gone = set(oldest[:2])
    read["jobs_after"] = {k: v for k, v in read["jobs_after"].items() if k not in gone}
    out = pending_readback.classify(note, read)
    assert out["outcome"] == "partial", out
    assert out["paths_extra"] == [f"/pending/{oldest[1]}"], out


def test_a_revision_that_moved_at_the_start_of_the_read_is_uncertain(project):
    args = _args("generate_load_profile")
    note = outcomes.note_write("generate_load_profile", args)
    chat_tools.generate_load_profile(**args)
    read = pending_readback.read(note)
    out = pending_readback.classify(note, {**read, "revision_start": "moved"})
    assert out["outcome"] == "uncertain" and out["reason"] == "revision_moved", out


def test_mixed_right_and_wrong_default_previews_are_partial(project):
    col = {"n": 8760, "finite": 8760, "inf": 0}

    def art(default):
        record = {"points": ["plant"]}
        if default:
            record["default"] = True
        return {"record": record, "columns": {"plant": col}, "rows": 8760}

    out = _crafted(
        "preview_default_series",
        {"project_id": PID["id"]},
        artifacts={"right": art(True), "wrong": art(False)},
    )
    assert out["outcome"] == "partial", out
    assert out["counts"] == {"new": 2, "right": 1, "wrong": 1}, out
    assert out["paths_not_done"] == ["/pending/wrong"], out


def test_an_unreadable_artifact_is_recorded_not_skipped(project):
    out = _edit_new(
        "generate_load_profile",
        _args("generate_load_profile"),
        lambda j: (_pending() / f"{j}.nc").write_bytes(b"not a netcdf file"),
    )
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out
    assert out["counts"] == {"new": 1, "right": 0, "wrong": 1}, out


def test_a_queued_job_of_another_project_is_not_this_calls(project, monkeypatch):
    from services import solve_queue as sq

    note = outcomes.note_write(
        "generate_renewable_profile", _args("generate_renewable_profile")
    )
    other = SimpleNamespace(
        kind=sq.KIND_PROFILE_GEN,
        project_id="Some Other Project",
        solver_config_json=json.dumps({"points": [{"id": "g_wind"}]}),
        status="queued",
    )
    monkeypatch.setitem(sq.solve_queue._jobs, "other-project-job", other)
    assert "other-project-job" not in pending_readback._queued(NAME)
    out = pending_readback.classify(note, pending_readback.read(note))
    assert out["outcome"] == "failed", out


def test_an_unreadable_queue_spec_is_uncertain(project, monkeypatch):
    from services import solve_queue as sq

    broken = SimpleNamespace(
        kind=sq.KIND_PROFILE_GEN,
        project_id=NAME,
        solver_config_json="{not json",
        status="queued",
    )
    monkeypatch.setitem(sq.solve_queue._jobs, "broken-spec-job", broken)
    assert pending_readback._queued(NAME)["broken-spec-job"]["points"] is None
    out = _crafted(
        "generate_renewable_profile",
        _args("generate_renewable_profile"),
        queued_after={"j1": {"points": None, "status": "queued"}},
    )
    assert out["outcome"] == "uncertain", out
    assert out["reason"] == "queue_spec_unreadable", out


@pytest.mark.parametrize("tool", ["upload_series_file", "upload_load_profiles_file"])
def test_an_upload_may_carry_gaps(project, client, tool):
    args = (
        _upload_args(client)
        if tool == "upload_series_file"
        else {
            "project_id": PID["id"],
            "file_id": _upload(client, _csv("plant")),
            "unit": "MW",
        }
    )

    def gap(frame):
        frame.iloc[10, 0] = np.nan
        return frame

    out = _edit_new(tool, args, lambda j: _rewrite_nc(j, gap))
    assert out["outcome"] == "completed", out


def test_an_unreadable_job_file_is_logged_and_skipped(tmp_path, caplog):
    (tmp_path / "a.json").mkdir()  # reading a directory raises OSError
    with caplog.at_level("WARNING", logger=pending_readback.logger.name):
        assert pending_readback._jobs(tmp_path) == {}
    assert any(r.exc_info for r in caplog.records)
