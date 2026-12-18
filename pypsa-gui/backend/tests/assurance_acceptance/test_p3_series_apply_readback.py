"""A3.6 (AA 42, slice 2, group A): the apply tools read back the series store.

apply_generated_profile, apply_generated_profiles and apply_default_series move
a pending profile onto the network's series; confirm_unrecorded_series only
stamps the provenance of a series that had none. Their `_outcome` comes from
`harness.series_readback`: the job's own files read before the handler, an
independent read of the store, its meta and the network's table after it. A
successful return with a wrong read-back is not completed.
"""

import time
import uuid

import pandas as pd
import pypsa
import pytest

from harness import effect_map, outcomes
from services import chat_tools, project_registry
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_write_outcomes import _stream

SNAPS = pd.date_range("2025-01-01", periods=8760, freq="h", name="snapshot")
POINTS = [
    {"id": "g_a", "lon": 8.0, "lat": 50.0},
    {"id": "g_b", "lon": 9.0, "lat": 51.0},
]
APPLY_TOOLS = (
    "apply_generated_profile",
    "apply_generated_profiles",
    "apply_default_series",
    "confirm_unrecorded_series",
)
NAME = "Apply Farm"
PID: dict = {}  # the project id, set by the project fixture


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(SNAPS)
    n.add("Bus", "B1", x=8.0, y=50.0)
    n.add("Carrier", ["wind"])
    for g in ("g_a", "g_b", "g_c"):
        n.add("Generator", g, bus="B1", carrier="wind", p_nom=10.0)
    return n


@pytest.fixture
def project(client, install_network, session_ctx):
    install_network(_network())
    resp = client.post(f"/api/projects/{NAME}", params={"force": True, "rebind": True})
    assert resp.status_code == 200, resp.text
    ctx = session_ctx(client)
    binding = PyPSAService.bind_request_context(ctx)
    cell = PyPSAService.bind_turn_cell()
    try:
        with chat_tools._acting() as (db, user):
            PID["id"] = str(project_registry.resolve_project(db, user, NAME).id)
        yield ctx
    finally:
        PyPSAService._turn_cell.reset(cell)
        PyPSAService.reset_request_context(binding)


def _job(client) -> str:
    from services import solve_queue as sq

    resp = client.post(
        f"/api/projects/{NAME}/profiles/generate",
        json={"points": POINTS, "technology": "wind", "year": 2023},
    )
    assert resp.status_code in (200, 202), resp.text
    job_id = resp.json()["id"]
    deadline = time.time() + 90
    while time.time() < deadline:
        job = sq.solve_queue.get_job(uuid.UUID(job_id))
        if job and job["status"] in sq._TERMINAL:
            break
        time.sleep(0.1)
    assert job["status"] == "completed", job.get("error")
    return job_id


@pytest.fixture
def job(client, project):
    return _job(client)


def _out(result):
    """The `_outcome` of a tool result; a long result is truncated for the
    model, with the outcome object first in its preview."""
    import json

    if "_outcome" in result:
        return result["_outcome"]
    head = '{"_outcome": '
    assert result["preview"].startswith(head), result
    return json.JSONDecoder().raw_decode(result["preview"][len(head) :])[0]


def _one(job, component="g_a"):
    return {"project_id": PID["id"], "job_id": job, "component": component}


def _tamper(tool, args, call):
    note = outcomes.note_write(tool, args)
    getattr(chat_tools, tool)(**args)
    call(PyPSAService.get_active_context())
    return outcomes.project_write(note)


def test_the_apply_tools_are_verified():
    for tool in APPLY_TOOLS:
        assert tool in outcomes.SERIES_TOOLS
        assert effect_map.EFFECTS[tool] == "read_back", tool


def test_an_apply_read_back_as_requested_is_completed(job, harness):
    result = _stream(harness, "apply_generated_profile", _one(job))
    assert _out(result)["outcome"] == "completed", _out(result)
    assert _out(result)["counts"]["done"] == 1


def test_an_apply_that_stored_nothing_is_failed(job, harness, monkeypatch):
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, "apply_generated_profile", lambda **kw: {"hours": 8760}
    )
    result = _stream(harness, "apply_generated_profile", _one(job))
    assert _out(result)["outcome"] == "failed", _out(result)


def test_an_apply_whose_store_holds_other_values_is_not_completed(job):
    def lie(ctx):
        key = ("generators", "p_max_pu", "g_a")
        ctx.user_ts[key] = ctx.user_ts[key] * 0 + 0.9
        ctx.network.generators_t.p_max_pu["g_a"] = 0.9

    out = _tamper("apply_generated_profile", _one(job), lie)
    assert out["outcome"] != "completed", out


def test_an_apply_whose_table_differs_from_the_store_is_not_completed(job):
    def lie(ctx):
        ctx.network.generators_t.p_max_pu["g_a"] = 0.9

    out = _tamper("apply_generated_profile", _one(job), lie)
    assert out["outcome"] != "completed", out


def test_an_apply_stamped_with_another_job_is_not_completed(job):
    def lie(ctx):
        ctx.user_ts_meta[("generators", "p_max_pu", "g_a")]["job_id"] = "other"

    out = _tamper("apply_generated_profile", _one(job), lie)
    assert out["outcome"] != "completed", out


def test_an_apply_that_also_changed_another_series_is_partial(job, project):
    project.user_ts[("generators", "p_max_pu", "g_c")] = pd.Series(0.5, index=SNAPS)

    def extra(ctx):
        ctx.user_ts[("generators", "p_max_pu", "g_c")] = pd.Series(0.7, index=SNAPS)

    out = _tamper("apply_generated_profile", _one(job), extra)
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out


def test_a_batch_read_back_as_requested_is_completed(job, harness):
    args = {"project_id": PID["id"], "job_id": job, "all_from_job": True}
    result = _stream(harness, "apply_generated_profiles", args)
    assert _out(result)["outcome"] == "completed", _out(result)
    assert _out(result)["counts"]["done"] == 2


def test_a_batch_with_one_member_stored_wrongly_is_not_completed(job):
    def lie(ctx):
        key = ("generators", "p_max_pu", "g_b")
        ctx.user_ts[key] = ctx.user_ts[key] * 0 + 0.9
        ctx.network.generators_t.p_max_pu["g_b"] = 0.9

    args = {"project_id": PID["id"], "job_id": job, "all_from_job": True}
    out = _tamper("apply_generated_profiles", args, lie)
    assert out["outcome"] == "partial", out
    assert out["counts"]["not_done"] == 1


def test_defaults_applied_as_requested_are_completed(job, harness):
    args = {"project_id": PID["id"], "job_ids": [job]}
    result = _stream(harness, "apply_default_series", args)
    assert _out(result)["outcome"] == "completed", _out(result)


def test_a_default_the_route_refuses_is_partial(job, project):
    # g_a holds a measured upload (no meta): a default never replaces it.
    project.user_ts[("generators", "p_max_pu", "g_a")] = pd.Series(0.4, index=SNAPS)
    project.user_ts_meta.pop(("generators", "p_max_pu", "g_a"), None)
    note = outcomes.note_write(
        "apply_default_series", {"project_id": PID["id"], "job_ids": [job]}
    )
    chat_tools.apply_default_series(PID["id"], [job])
    out = outcomes.project_write(note)
    assert out["outcome"] in ("failed", "partial"), out
    assert out["counts"]["not_done"] == 1


# ── confirm_unrecorded_series ───────────────────────────────────────────────


def _unrecorded(ctx):
    from services.profile_gen.apply import current_digest

    key = ("generators", "p_max_pu", "g_a")
    ctx.user_ts[key] = pd.Series(0.9, index=SNAPS)
    ctx.user_ts_meta.pop(key, None)
    ctx.network.generators_t.p_max_pu["g_a"] = 0.9
    return {
        "project_id": PID["id"],
        "items": [{"component": "g_a", "digest": current_digest(ctx.user_ts[key])}],
    }


def test_a_confirm_that_stamped_the_series_is_completed(project):
    args = _unrecorded(project)
    note = outcomes.note_write("confirm_unrecorded_series", args)
    chat_tools.confirm_unrecorded_series(**args)
    out = outcomes.project_write(note)
    assert out["outcome"] == "completed", out


def test_a_confirm_that_stamped_nothing_is_failed(project):
    args = _unrecorded(project)
    note = outcomes.note_write("confirm_unrecorded_series", args)
    out = outcomes.project_write(note)
    assert out["outcome"] == "failed", out


def test_a_confirm_that_also_changed_the_values_is_not_completed(project):
    args = _unrecorded(project)

    def lie(ctx):
        ctx.user_ts[("generators", "p_max_pu", "g_a")] = pd.Series(0.1, index=SNAPS)

    out = _tamper("confirm_unrecorded_series", args, lie)
    assert out["outcome"] != "completed", out


def test_a_confirm_that_changed_the_table_is_not_completed(project):
    args = _unrecorded(project)

    def lie(ctx):
        ctx.network.generators_t.p_max_pu["g_a"] = 0.1

    out = _tamper("confirm_unrecorded_series", args, lie)
    assert out["outcome"] != "completed", out


# ── the holes a hostile review found ────────────────────────────────────────


def _g_a(ctx, values):
    ctx.user_ts[("generators", "p_max_pu", "g_a")] = values
    ctx.network.generators_t.p_max_pu["g_a"] = values


def test_an_apply_stored_flat_zero_is_not_completed(job):
    out = _tamper(
        "apply_generated_profile",
        _one(job),
        lambda ctx: _g_a(ctx, pd.Series(0.0, index=SNAPS)),
    )
    assert out["outcome"] != "completed", out


def test_an_apply_stored_at_another_level_is_not_completed(job):
    out = _tamper(
        "apply_generated_profile",
        _one(job),
        lambda ctx: _g_a(ctx, ctx.user_ts[("generators", "p_max_pu", "g_a")] * 0.3),
    )
    assert out["outcome"] != "completed", out


def test_an_apply_stored_in_reverse_clock_order_is_not_completed(job):
    def lie(ctx):
        s = ctx.user_ts[("generators", "p_max_pu", "g_a")]
        _g_a(ctx, pd.Series(s.to_numpy()[::-1], index=s.index))

    out = _tamper("apply_generated_profile", _one(job), lie)
    assert out["outcome"] != "completed", out


def test_an_apply_that_changed_another_series_meta_is_partial(job, project):
    project.user_ts[("generators", "p_max_pu", "g_c")] = pd.Series(0.5, index=SNAPS)
    project.user_ts_meta[("generators", "p_max_pu", "g_c")] = {"provenance": "x"}

    def lie(ctx):
        ctx.user_ts_meta[("generators", "p_max_pu", "g_c")] = {"provenance": "y"}

    out = _tamper("apply_generated_profile", _one(job), lie)
    assert out["outcome"] == "partial", out


def test_a_confirm_that_stamped_another_series_is_partial(project):
    from services.user_timeseries import NETWORK_NATIVE_META

    args = _unrecorded(project)
    project.user_ts[("generators", "p_max_pu", "g_c")] = pd.Series(0.5, index=SNAPS)
    project.user_ts_meta.pop(("generators", "p_max_pu", "g_c"), None)

    def lie(ctx):
        ctx.user_ts_meta[("generators", "p_max_pu", "g_c")] = dict(NETWORK_NATIVE_META)

    out = _tamper("confirm_unrecorded_series", args, lie)
    assert out["outcome"] == "partial", out


def test_a_reverse_bound_is_checked():
    from harness import series_readback

    idx = pd.date_range("2025-01-01", periods=3, freq="h")
    good = pd.Series([0.1, 0.2, 0.3], index=idx)
    row = {"snapshots": 3, "also": [{"stored": good, "table": good}]}
    assert series_readback._also_ok(row)
    for bad in (
        {"stored": good, "table": None},
        {"stored": good, "table": good * 2},
        {"stored": pd.Series([0.1, float("nan"), 0.3], index=idx), "table": good},
        {"stored": good.iloc[:2], "table": good.iloc[:2]},
    ):
        assert not series_readback._also_ok({"snapshots": 3, "also": [bad]})
    assert series_readback._also_ok(
        {"snapshots": 3, "also": [{"stored": None, "table": None}]}
    )


# ── helper-level pins (GK B A1-A3) ──────────────────────────────────────────


def _applied(values, snapshots=1000, job="j", meta_job="j", attr="p_max_pu"):
    import numpy as np

    from harness import series_readback

    want = np.linspace(0.1, 1.0, 1000)
    idx = pd.date_range("2025-01-01", periods=len(values), freq="h")
    stored = pd.Series(values, index=idx, dtype=float)
    item = {
        "attr": attr,
        "applied": {
            "job_id": job,
            "shape": series_readback._shape(want),
            "ordered": True,
        },
    }
    row = {
        "stored": stored,
        "table": stored.copy(),
        "in_table": True,
        "snapshots": snapshots,
        "meta": {"job_id": meta_job},
        "also": [],
    }
    return series_readback._applied_ok(item, row), want


def test_the_helper_accepts_the_job_series():
    import numpy as np

    ok, want = _applied(np.linspace(0.1, 1.0, 1000))
    assert ok is True


def test_a_short_stored_series_is_not_applied():
    import numpy as np

    short = np.linspace(0.1, 1.0, 999)
    ok, _ = _applied(short, snapshots=1000)
    assert ok is False


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_non_finite_hour_is_not_applied(bad):
    import numpy as np

    values = np.linspace(0.1, 1.0, 1000)
    values[10] = bad
    ok, _ = _applied(values)
    assert ok is False


def test_the_shape_miss_boundary_is_one_per_mille():
    import numpy as np

    base = np.linspace(0.1, 1.0, 1000)
    one = base.copy()
    one[5] = 0.0  # 1 of 1000 hours differs: allowed
    two = one.copy()
    two[6] = 0.0  # 2 of 1000: refused
    assert _applied(one)[0] is True
    assert _applied(two)[0] is False


def _stamp(before_present=True, before_meta=None, after_meta=None):
    from harness import series_readback
    from services.user_timeseries import NETWORK_NATIVE_META

    key = ("generators", "p_max_pu", "g_a")
    item = {
        "list": key[0],
        "attr": key[1],
        "name": key[2],
        "before_present": before_present,
        "before_meta": {} if before_meta is None else before_meta,
    }
    row = {
        "meta": dict(NETWORK_NATIVE_META) if after_meta is None else after_meta,
        "store_digest": "d",
        "table_digest": "t",
    }
    note = {"store_before": {key: "d"}, "tables_before": {key: "t"}}
    return series_readback._stamped_ok(item, row, note)


def test_a_stamp_needs_the_series_to_have_been_there():
    assert _stamp() is True
    assert _stamp(before_present=False) is False


def test_a_stamp_needs_the_series_to_have_been_unrecorded():
    from services.user_timeseries import NETWORK_NATIVE_META

    assert _stamp(before_meta=dict(NETWORK_NATIVE_META)) is False
