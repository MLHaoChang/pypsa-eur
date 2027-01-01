"""A3.6 (AA 40, PR a): the campus file tools are read back from their file.

A successful return with a wrong read-back is not completed; an absent or
unreadable store never reads verified. The store is written here directly,
standing in for the handler, because the verdict is the store's, not the
handler's result.
"""

import json
import threading

import pytest

from db.models import User
from harness import campus_file_readback as R
from harness import effect_map, outcomes
from services import campus_electrical_service as ce
from services import project_registry
from services.adequacy import grid_limits

TOOLS = {
    "campus_save_campus",
    "campus_draft_campus",
    "campus_set_library",
    "campus_reset_library",
    "campus_set_switchgear_bays",
    "campus_set_island_config",
    "campus_run_island_study",
    "campus_set_grid_limit",
    "campus_reset_grid_limit",
}
LIMIT = {"item": "oscillation", "source": "datasheet", "value": 0.5, "note": "OEM"}


@pytest.fixture
def hub(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        project = project_registry.create_root(db, user, "Chat Hub")
        project_registry.ensure_project_dir(project)
        yield project


@pytest.fixture
def paths(hub):
    return R._paths(hub)


def _put(paths, role, text):
    paths[role].parent.mkdir(parents=True, exist_ok=True)
    paths[role].write_text(text)


def _note(tool, **args):
    return outcomes.note_write(tool, {"project_id": "Chat Hub", **args})


def _verdict(note):
    return outcomes.project_write(note)


def test_the_campus_file_tools_are_exactly_these_and_verified():
    assert outcomes.CAMPUS_FILE_TOOLS == TOOLS
    assert R.CAMPUS_FILE_TOOLS is outcomes.CAMPUS_FILE_TOOLS
    assert set(R._OWN) == TOOLS
    for tool in TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert tool in outcomes.WRITE_TOOLS


# ── file text: save_campus, set_library ─────────────────────────────────────


@pytest.mark.parametrize(
    "tool,role",
    [("campus_save_campus", R._CAMPUS), ("campus_set_library", R._LIBRARY)],
)
def test_a_file_holding_the_requested_text_is_completed(hub, paths, tool, role):
    note = _note(tool, yaml="a: 1\n")
    _put(paths, role, "a: 1\n")
    assert _verdict(note) == {
        "version": outcomes.VERSION,
        "outcome": "completed",
        "reason": None,
    }


@pytest.mark.parametrize(
    "tool,role",
    [("campus_save_campus", R._CAMPUS), ("campus_set_library", R._LIBRARY)],
)
def test_a_file_holding_other_text_is_not_completed(hub, paths, tool, role):
    note = _note(tool, yaml="a: 1\n")
    _put(paths, role, "a: 2\n")
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "not_as_requested", out
    assert out["paths_not_done"] == [role]


@pytest.mark.parametrize(
    "tool,role",
    [("campus_save_campus", R._CAMPUS), ("campus_set_library", R._LIBRARY)],
)
def test_no_file_at_all_is_failed(hub, paths, tool, role):
    out = _verdict(_note(tool, yaml="a: 1\n"))
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out


def test_an_unreadable_file_reads_uncertain_never_absent(hub, paths):
    note = _note("campus_save_campus", yaml="a: 1\n")
    paths[R._CAMPUS].parent.mkdir(parents=True, exist_ok=True)
    paths[R._CAMPUS].mkdir()  # reading a directory is an OSError, not "absent"
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_a_busy_lock_reads_uncertain(hub, paths, monkeypatch):
    note = _note("campus_save_campus", yaml="a: 1\n")
    _put(paths, R._CAMPUS, "a: 1\n")
    monkeypatch.setattr(R, "_LOCK_WAIT_S", 0.01)
    lock = grid_limits._lock(paths[R._LIMITS].parent)
    with lock:
        out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out
    assert _verdict(note)["outcome"] == "completed"
    assert not lock.locked()


def test_the_island_lock_is_released_when_the_limits_lock_is_busy(
    hub, paths, monkeypatch
):
    note = _note("campus_save_campus", yaml="a: 1\n")
    monkeypatch.setattr(R, "_LOCK_WAIT_S", 0.01)
    with grid_limits._lock(paths[R._LIMITS].parent):
        _verdict(note)
    assert not ce._lock(paths[R._ISLAND]).locked()


def test_a_change_to_another_watched_file_is_an_extra_edit(hub, paths):
    note = _note("campus_save_campus", yaml="a: 1\n")
    _put(paths, R._CAMPUS, "a: 1\n")
    _put(paths, R._LIBRARY, "stray: 1\n")
    out = _verdict(note)
    assert out["outcome"] == "partial" and out["reason"] == "extra_edits", out
    assert out["paths_extra"] == [R._LIBRARY]


def test_a_campus_save_may_drop_the_island_study(hub, paths):
    _put(paths, R._STUDY, "{}")
    note = _note("campus_save_campus", yaml="a: 1\n")
    _put(paths, R._CAMPUS, "a: 1\n")
    paths[R._STUDY].unlink()
    assert _verdict(note)["outcome"] == "completed"


def test_a_library_set_may_not_touch_the_study(hub, paths):
    _put(paths, R._STUDY, "{}")
    note = _note("campus_set_library", yaml="a: 1\n")
    _put(paths, R._LIBRARY, "a: 1\n")
    paths[R._STUDY].unlink()
    assert _verdict(note)["outcome"] == "partial"


def test_an_identical_second_save_is_completed(hub, paths):
    _put(paths, R._CAMPUS, "a: 1\n")
    note = _note("campus_save_campus", yaml="a: 1\n")
    assert _verdict(note)["outcome"] == "completed"


# ── set_switchgear_bays ─────────────────────────────────────────────────────


def test_a_library_with_the_requested_bay_current_is_completed(hub, paths, monkeypatch):
    from services import campus_bay_ratings as B

    monkeypatch.setattr(B.ce, "require_capacity_expansion", lambda project: None)
    ask = {"levels": [{"vn_kv": 11, "i_rated_a": 2500}]}
    note = _note("campus_set_switchgear_bays", **ask)
    assert _verdict(note)["outcome"] == "failed"
    text = B.library_with_ratings(hub, {11.0: 2500})
    assert not paths[R._LIBRARY].exists()  # computed, not written
    _put(paths, R._LIBRARY, text)
    assert _verdict(note)["outcome"] == "completed"
    _put(paths, R._LIBRARY, B.library_with_ratings(hub, {11.0: 2000}))
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_library_with_the_requested_bay_price_is_completed(hub, paths, monkeypatch):
    from services import campus_bay_ratings as B

    monkeypatch.setattr(B.ce, "require_capacity_expansion", lambda project: None)
    name = B.library_levels(hub)[0]["prices"][0]["id"]
    note = _note(
        "campus_set_switchgear_bays", prices=[{"id": name, "price_eur": 400000}]
    )
    _put(paths, R._LIBRARY, B.library_with_ratings(hub, {}, {name: 400000}))
    assert _verdict(note)["outcome"] == "completed"


# ── reset_library ───────────────────────────────────────────────────────────


def test_a_reset_library_that_deleted_the_copy_is_completed(hub, paths):
    _put(paths, R._LIBRARY, "a: 1\n")
    note = _note("campus_reset_library")
    paths[R._LIBRARY].unlink()
    assert _verdict(note)["outcome"] == "completed"


def test_a_reset_library_that_left_the_copy_is_failed(hub, paths):
    _put(paths, R._LIBRARY, "a: 1\n")
    out = _verdict(_note("campus_reset_library"))
    assert out["outcome"] == "failed" and out["paths_not_done"] == [R._LIBRARY], out


def test_a_reset_library_that_rewrote_the_copy_is_uncertain(hub, paths):
    _put(paths, R._LIBRARY, "a: 1\n")
    note = _note("campus_reset_library")
    _put(paths, R._LIBRARY, "b: 2\n")
    assert _verdict(note)["outcome"] == "uncertain"


# ── draft_campus ────────────────────────────────────────────────────────────


@pytest.fixture
def planned(monkeypatch):
    monkeypatch.setattr(
        ce, "planned_draft", lambda project, overwrite=False: ("x: 1\n", ["s"])
    )


def test_a_draft_that_wrote_both_files_is_completed(hub, paths, planned):
    note = _note("campus_draft_campus")
    _put(paths, R._CAMPUS, "x: 1\n")
    _put(paths, R._NOTES, json.dumps(["s"]))
    assert _verdict(note)["outcome"] == "completed"


def test_a_draft_without_its_notes_is_not_completed(hub, paths, planned):
    note = _note("campus_draft_campus")
    _put(paths, R._CAMPUS, "x: 1\n")
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._NOTES], out


def test_a_draft_of_other_text_is_not_completed(hub, paths, planned):
    note = _note("campus_draft_campus")
    _put(paths, R._CAMPUS, "y: 1\n")
    _put(paths, R._NOTES, json.dumps(["s"]))
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_draft_that_cannot_be_planned_reads_no_submission(hub, paths, monkeypatch):
    def refuse(project, overwrite=False):
        raise RuntimeError("no network")

    monkeypatch.setattr(ce, "planned_draft", refuse)
    out = _verdict(_note("campus_draft_campus"))
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


# ── set_island_config ───────────────────────────────────────────────────────


@pytest.fixture
def island_text(monkeypatch):
    monkeypatch.setattr(ce, "checked_island_text", lambda project, config: "{}")


def test_an_island_save_with_the_study_gone_is_completed(hub, paths, island_text):
    _put(paths, R._STUDY, "{}")
    note = _note("campus_set_island_config", config={"k": 1})
    _put(paths, R._ISLAND, "{}")
    paths[R._STUDY].unlink()
    assert _verdict(note)["outcome"] == "completed"


def test_an_island_save_that_kept_the_stale_study_is_not_completed(
    hub, paths, island_text
):
    _put(paths, R._STUDY, "{}")
    note = _note("campus_set_island_config", config={"k": 1})
    _put(paths, R._ISLAND, "{}")
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._STUDY], out


def test_an_island_save_of_other_text_is_not_completed(hub, paths, island_text):
    note = _note("campus_set_island_config", config={"k": 1})
    _put(paths, R._ISLAND, '{"other": 1}')
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._ISLAND], out


def test_an_island_patch_expects_the_merged_text(hub, paths, monkeypatch):
    _put(paths, R._ISLAND, '{"units": {}}')
    seen = {}

    def merge(config, patch):
        config["merged"] = patch["x"]

    def check(project, config):
        seen["config"] = config
        return json.dumps(config, sort_keys=True)

    monkeypatch.setattr(ce, "merge_island_patch", merge)
    monkeypatch.setattr(ce, "checked_island_text", check)
    note = _note("campus_set_island_config", patch={"x": 5})
    assert seen["config"] == {"units": {}, "merged": 5}
    _put(paths, R._ISLAND, json.dumps({"merged": 5, "units": {}}, sort_keys=True))
    assert _verdict(note)["outcome"] == "completed"
    _put(paths, R._ISLAND, '{"units": {}}')
    assert _verdict(note)["outcome"] != "completed"


# ── run_island_study ────────────────────────────────────────────────────────


def test_a_study_naming_the_scenarios_is_completed(hub, paths):
    note = _note("campus_run_island_study", scenarios=["a"])
    _put(paths, R._STUDY, json.dumps({"scenarios": ["a"]}))
    assert _verdict(note)["outcome"] == "completed"


def test_a_study_of_other_scenarios_is_not_completed(hub, paths):
    note = _note("campus_run_island_study", scenarios=["a"])
    _put(paths, R._STUDY, json.dumps({"scenarios": ["b"]}))
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._STUDY], out


def test_no_study_file_is_failed(hub, paths):
    out = _verdict(_note("campus_run_island_study", scenarios=["a"]))
    assert out["outcome"] == "failed", out


def test_a_study_file_that_is_not_json_is_not_completed(hub, paths):
    note = _note("campus_run_island_study", scenarios=["a"])
    _put(paths, R._STUDY, "not json")
    assert _verdict(note)["outcome"] == "uncertain"


def test_the_study_that_was_already_there_is_not_evidence(hub, paths):
    _put(paths, R._STUDY, json.dumps({"scenarios": ["a"]}))
    note = _note("campus_run_island_study", scenarios=["a"])
    out = _verdict(note)
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out


def test_a_study_defaults_to_the_sidecars_scenarios(hub, paths, monkeypatch):
    from services.adequacy import island_config

    _put(paths, R._ISLAND, "{}")
    monkeypatch.setattr(
        island_config,
        "validate",
        lambda raw: {"requirements": {"scenarios": ["s1", "s2"]}},
    )
    note = _note("campus_run_island_study")
    assert note["want"] == {"scenarios": ["s1", "s2"]}


# ── grid limits ─────────────────────────────────────────────────────────────


def test_a_limit_stored_as_requested_is_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    grid_limits.set_limit(paths[R._LIMITS].parent, **LIMIT)
    assert _verdict(note)["outcome"] == "completed"


def test_a_limit_stored_with_another_value_is_not_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    grid_limits.set_limit(paths[R._LIMITS].parent, **{**LIMIT, "value": 0.9})
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._LIMITS], out


def test_a_limit_stored_under_another_note_is_not_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    grid_limits.set_limit(paths[R._LIMITS].parent, **{**LIMIT, "note": "mine"})
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_limit_stored_with_another_source_is_not_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    grid_limits.set_limit(paths[R._LIMITS].parent, **{**LIMIT, "source": "measured"})
    assert _verdict(note)["outcome"] == "uncertain"


def test_no_limit_stored_is_failed(hub, paths):
    assert _verdict(_note("campus_set_grid_limit", **LIMIT))["outcome"] == "failed"


def test_another_limit_stored_instead_is_not_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    other = {**LIMIT, "item": "connection_ramp", "value": 5}
    grid_limits.set_limit(paths[R._LIMITS].parent, **other)
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["paths_not_done"] == [R._LIMITS], out


def test_a_limits_file_that_is_not_json_is_not_completed(hub, paths):
    note = _note("campus_set_grid_limit", **LIMIT)
    _put(paths, R._LIMITS, "[1]")
    assert _verdict(note)["outcome"] == "uncertain"
    _put(paths, R._LIMITS, "{broken")
    assert _verdict(note)["outcome"] == "uncertain"


def test_a_reset_limit_is_completed_only_when_the_entry_is_gone(hub, paths):
    d = paths[R._LIMITS].parent
    grid_limits.set_limit(d, **LIMIT)
    note = _note("campus_reset_grid_limit", item="oscillation")
    assert _verdict(note)["outcome"] == "failed"
    grid_limits.clear_limit(d, "oscillation")
    assert _verdict(note)["outcome"] == "completed"


def test_a_reset_that_left_another_item_alone_is_completed(hub, paths):
    d = paths[R._LIMITS].parent
    grid_limits.set_limit(d, **LIMIT)
    grid_limits.set_limit(d, **{**LIMIT, "item": "connection_ramp", "value": 5})
    note = _note("campus_reset_grid_limit", item="oscillation")
    grid_limits.clear_limit(d, "oscillation")
    assert _verdict(note)["outcome"] == "completed"


# ── a handler that raised, and a request that was never read ────────────────


def test_a_raise_with_the_store_unchanged_is_failed_and_changed_is_uncertain(
    hub, paths
):
    note = _note("campus_save_campus", yaml="a: 1\n")
    assert outcomes.project_raised(note)["outcome"] == "failed"
    _put(paths, R._CAMPUS, "a: 1\n")
    out = outcomes.project_raised(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "changed_before_error"


def test_a_raise_with_an_unreadable_store_is_uncertain(hub, paths):
    note = _note("campus_save_campus", yaml="a: 1\n")
    paths[R._CAMPUS].parent.mkdir(parents=True, exist_ok=True)
    paths[R._CAMPUS].mkdir()
    out = outcomes.project_raised(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_a_raise_with_no_note_is_uncertain(hub):
    out = outcomes.project_raised(
        outcomes.note_write("campus_save_campus", {"project_id": "nope", "yaml": "a"})
    )
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_a_missing_project_reads_no_submission(hub):
    note = outcomes.note_write("campus_save_campus", {"yaml": "a: 1\n"})
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


def test_the_note_is_taken_before_the_handler_and_holds_hashes_not_text(hub, paths):
    _put(paths, R._CAMPUS, "secret: 1\n")
    note = _note("campus_save_campus", yaml="a: 1\n")
    assert note["before"][R._CAMPUS] == R._sha(b"secret: 1\n")
    assert "secret" not in json.dumps(note["before"])


def test_concurrent_readers_do_not_block_each_other(hub, paths):
    note = _note("campus_save_campus", yaml="a: 1\n")
    out = []
    threads = [
        threading.Thread(target=lambda: out.append(R.read(note))) for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(out) == 4 and all("after" in o for o in out)


def test_the_note_reads_each_file_once_and_never_by_text(hub, paths, monkeypatch):
    _put(paths, R._ISLAND, '{"units": {}}')
    reads = []
    real = type(paths[R._ISLAND]).read_bytes

    def counting(self):
        reads.append(self.name)
        return real(self)

    def no_text(self, *a, **k):
        raise AssertionError("a second, unlocked read")

    monkeypatch.setattr(type(paths[R._ISLAND]), "read_bytes", counting)
    monkeypatch.setattr(type(paths[R._ISLAND]), "read_text", no_text)
    monkeypatch.setattr(ce, "merge_island_patch", lambda c, p: c.update(p))
    monkeypatch.setattr(ce, "checked_island_text", lambda project, c: "{}")
    _note("campus_set_island_config", patch={"x": 1})
    assert reads.count("island_config.json") == 1


def test_a_tool_outside_the_set_gets_no_note_even_with_a_limit_request(hub):
    # Without the guard this would fall through to the grid-limit branch and
    # build a perfectly good expectation.
    note = R.note("campus_clear_island_cuts", {"project_id": "Chat Hub", **LIMIT})
    assert note == {"tool": "campus_clear_island_cuts", "error": True}
    assert "want" in R.note(
        "campus_set_grid_limit", {"project_id": "Chat Hub", **LIMIT}
    )


def test_a_draft_may_drop_the_island_study(hub, paths, planned):
    _put(paths, R._STUDY, "{}")
    note = _note("campus_draft_campus")
    _put(paths, R._CAMPUS, "x: 1\n")
    _put(paths, R._NOTES, json.dumps(["s"]))
    paths[R._STUDY].unlink()
    assert _verdict(note)["outcome"] == "completed"


def test_a_draft_may_not_touch_the_library(hub, paths, planned):
    note = _note("campus_draft_campus")
    _put(paths, R._CAMPUS, "x: 1\n")
    _put(paths, R._NOTES, json.dumps(["s"]))
    _put(paths, R._LIBRARY, "stray: 1\n")
    out = _verdict(note)
    assert out["outcome"] == "partial" and out["paths_extra"] == [R._LIBRARY], out


def test_an_island_patch_with_no_sidecar_reads_no_submission(hub, paths, monkeypatch):
    monkeypatch.setattr(ce, "merge_island_patch", lambda c, p: c.update(p))
    monkeypatch.setattr(ce, "checked_island_text", lambda project, c: "{}")
    note = _note("campus_set_island_config", patch={"x": 1})
    assert note == {"tool": "campus_set_island_config", "error": True}
    out = _verdict(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out
