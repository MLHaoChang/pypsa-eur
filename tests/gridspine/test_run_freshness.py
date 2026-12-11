"""
A run records what it was computed from; its status says when that stopped
matching (project-io 07).

`stage_status` judges a run by which files are present, and editing a
study's config or overlay, or re-saving the network it reads, leaves those
files alone — so a run read `completed` for inputs it never saw. A run now
writes `inputs.json` (`drivers.freshness.run_inputs`) when it starts, and
`stage_status(outdir, inputs=...)` compares that record with the inputs as
they are now. The record is path-free: a byte-equal copy of a study (bundle,
Save-As) whose inputs did not change is still current.
"""

import json
import os
import shutil

import pytest

from gridspine.drivers.freshness import INPUTS_RECORD, run_inputs
from gridspine.drivers.status import stage_status
from gridspine.drivers.study import StudyConfig, run_study

HOURS, K = 24, 1


def _config(outdir, **kw):
    return StudyConfig(
        outdir=outdir, **{"hours": HOURS, "k": K, "window": 24, "overlap": 0, **kw}
    )


@pytest.fixture(scope="module")
def done_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("fresh_run") / "run"
    run_study(_config(out))
    return out


@pytest.fixture
def copy_of(done_run, tmp_path):
    dst = tmp_path / "elsewhere" / "run"
    shutil.copytree(done_run, dst)
    return dst


def test_a_run_writes_the_record_of_its_inputs(done_run):
    record = json.loads((done_run / INPUTS_RECORD).read_text())
    assert record == run_inputs(_config(done_run))


def test_a_run_whose_inputs_are_unchanged_reads_current(done_run):
    st = stage_status(done_run, inputs=run_inputs(_config(done_run)))
    assert st["status"] == "completed"
    assert st["freshness"] == "current"
    assert st["stale_inputs"] == []
    assert st["freshness_reason"] is None
    assert st["resumable"] is True


def test_a_config_edit_makes_a_completed_run_read_stale(done_run):
    st = stage_status(done_run, inputs=run_inputs(_config(done_run, k=2)))
    # `status` stays the run's own state; freshness is the separate verdict.
    assert st["status"] == "completed"
    assert st["freshness"] == "stale"
    assert st["stale_inputs"] == ["config"]
    # Resuming would reuse a dispatch computed from the old inputs.
    assert st["resumable"] is False


def test_a_byte_equal_copy_elsewhere_reads_current(copy_of):
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of)))
    assert st["freshness"] == "current"


def test_an_edit_after_a_copy_reads_stale(copy_of):
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of, screen=False)))
    assert st["freshness"] == "stale"
    assert st["stale_inputs"] == ["config"]


def test_an_overlay_edit_reads_stale(copy_of, tmp_path):
    overlay = tmp_path / "templates_overlay.json"
    overlay.write_text(json.dumps({"G1": {"H": {"value": 4.0}}}))
    cfg = _config(copy_of, templates_overlay=overlay)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    assert stage_status(copy_of, inputs=run_inputs(cfg))["freshness"] == "current"

    overlay.write_text(json.dumps({"G1": {"H": {"value": 5.0}}}))
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["templates_overlay"])


def test_a_resaved_network_reads_stale_even_with_its_old_mtime(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network A")
    cfg = _config(copy_of, from_network=nc)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    assert stage_status(copy_of, inputs=run_inputs(cfg))["freshness"] == "current"

    stat = nc.stat()
    nc.write_bytes(b"solved network B")  # same size, new content
    os.utime(nc, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_network"])


def test_a_same_size_edit_with_its_mtime_set_back_reads_stale(copy_of, tmp_path):
    # GK A P07-1: `touch -r`, or a copy that keeps times, sets the mtime back;
    # the ctime and the inode still tell the cache the file changed.
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network A")
    cfg = _config(copy_of, from_network=nc)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    stat = nc.stat()
    nc.write_bytes(b"solved network B")
    os.utime(nc, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert (
        nc.stat().st_mtime_ns == stat.st_mtime_ns and nc.stat().st_size == stat.st_size
    )
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_network"])


@pytest.mark.parametrize(
    "break_it",
    [
        lambda p: p.unlink(),
        lambda p: (p.unlink(), p.mkdir()),  # there, but not a readable file
    ],
)
def test_a_missing_or_unreadable_source_reads_unknown_with_a_reason(
    copy_of, tmp_path, break_it
):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network")
    cfg = _config(copy_of, from_network=nc)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    break_it(nc)
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("unknown", [])
    assert "from_network" in st["freshness_reason"]
    assert st["status"] == "completed"


def test_a_source_missing_when_the_run_started_reads_unknown(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    cfg = _config(copy_of, from_network=nc)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    nc.write_bytes(b"solved network")
    assert stage_status(copy_of, inputs=run_inputs(cfg))["freshness"] == "unknown"


def test_a_missing_dispatch_file_of_a_from_dispatch_source_reads_unknown(
    copy_of, done_run, tmp_path
):
    src = tmp_path / "base_run"
    shutil.copytree(done_run, src)
    cfg = _config(copy_of, from_dispatch=src)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    assert stage_status(copy_of, inputs=run_inputs(cfg))["freshness"] == "current"
    (src / "loads.csv").unlink()
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert st["freshness"] == "unknown" and "from_dispatch" in st["freshness_reason"]


def test_a_changed_dispatch_file_of_a_from_dispatch_source_reads_stale(
    copy_of, done_run, tmp_path
):
    src = tmp_path / "base_run"
    shutil.copytree(done_run, src)
    cfg = _config(copy_of, from_dispatch=src)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    with open(src / "dispatch.csv", "a") as fh:
        fh.write("\n")
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_dispatch"])


def test_a_non_path_config_change_reads_stale(done_run):
    # GK A P07-4: every field but the named path fields is hashed.
    st = stage_status(
        done_run, inputs=run_inputs(_config(done_run, n2_prune_threshold_pct=5.0))
    )
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["config"])


def test_hours_do_not_matter_once_a_source_brings_its_own(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network")
    (copy_of / INPUTS_RECORD).write_text(
        json.dumps(run_inputs(_config(copy_of, from_network=nc)))
    )
    st = stage_status(
        copy_of,
        inputs=run_inputs(_config(copy_of, from_network=nc, hours=48, window=48)),
    )
    assert st["freshness"] == "current"


def test_switching_the_dispatch_source_reads_stale(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network")
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of, from_network=nc)))
    assert st["freshness"] == "stale"
    assert "config" in st["stale_inputs"] and "from_network" in st["stale_inputs"]


def test_a_run_made_before_the_record_reads_unknown(copy_of):
    (copy_of / INPUTS_RECORD).unlink()
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of, k=2)))
    assert (st["freshness"], st["stale_inputs"]) == ("unknown", [])
    assert st["freshness_reason"]
    # GK A P07-5: a legacy run keeps today's `resumable`.
    assert st["resumable"] is True


@pytest.mark.parametrize(
    "body",
    [
        "{not json",
        "[]",
        json.dumps({"version": 99, "config": "x", "sources": {}}),
        json.dumps({"version": 1, "config": None, "sources": {}}),
        json.dumps({"version": 1, "config": "x", "sources": []}),
    ],
)
def test_a_corrupt_or_unknown_record_reads_unknown_with_a_reason(copy_of, body):
    (copy_of / INPUTS_RECORD).write_text(body)
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of)))
    assert (st["freshness"], st["stale_inputs"]) == ("unknown", [])
    assert "record" in st["freshness_reason"]


def test_the_record_is_written_atomically_with_no_part_file_left(done_run):
    assert not list(done_run.glob(".inputs.json*"))


def test_a_run_never_started_reads_unknown(tmp_path):
    st = stage_status(tmp_path, inputs=run_inputs(_config(tmp_path)))
    assert (st["status"], st["freshness"]) == ("not started", "unknown")


def test_without_current_inputs_the_status_makes_no_freshness_claim(done_run):
    assert "freshness" not in stage_status(done_run)


# GK A P07-6: a rerun after an edit must not leave the previous run's dispatch
# and its downstream artifacts reading as this run's.


def _failing_dispatch(monkeypatch):
    import gridspine.drivers.study as study_mod

    def boom(*_a, **_k):
        raise RuntimeError("dispatch died")

    monkeypatch.setattr(study_mod, "dispatch_year", boom)


def test_a_rerun_after_an_edit_that_fails_leaves_nothing_reading_current(
    copy_of, monkeypatch
):
    _failing_dispatch(monkeypatch)
    edited = _config(copy_of, k=2)
    with pytest.raises(RuntimeError):
        run_study(edited)
    st = stage_status(copy_of, inputs=run_inputs(edited))
    assert st["resumable"] is False
    assert st["status"] != "completed"
    assert all(
        st["stages"][s]["state"] != "done"
        for s in ("dispatch", "ranking", "loadflow", "screening", "handoff")
    )
    assert (
        not (copy_of / "dispatch.csv").exists()
        and not (copy_of / "manifest.json").exists()
    )


def test_a_rerun_with_the_same_inputs_keeps_the_previous_artifacts_until_replaced(
    copy_of, monkeypatch
):
    _failing_dispatch(monkeypatch)
    with pytest.raises(RuntimeError):
        run_study(_config(copy_of))
    assert (copy_of / "dispatch.csv").is_file() and (
        copy_of / "manifest.json"
    ).is_file()
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of)))
    assert (st["freshness"], st["resumable"]) == ("current", True)


def test_a_run_whose_dispatch_source_is_its_own_directory_keeps_only_its_tables(
    copy_of,
):
    from gridspine.drivers.freshness import begin_run

    begin_run(copy_of, _config(copy_of, k=3, from_dispatch=copy_of))
    assert (copy_of / "dispatch.csv").is_file() and (copy_of / "loads.csv").is_file()
    # GK A P07-8: the tables are its input; the results downstream are not.
    assert not any(
        (copy_of / n).exists() for n in ("metrics.csv", "selected.csv", "manifest.json")
    )


def test_an_edited_rerun_from_its_own_dispatch_that_fails_after_dispatch_reads_nothing_done(
    copy_of, monkeypatch
):
    import gridspine.drivers.year_study as ys

    def boom(*_a, **_k):
        raise RuntimeError("ranking died")

    monkeypatch.setattr(ys, "study_dispatch", boom)
    edited = _config(copy_of, k=3, from_dispatch=copy_of)
    with pytest.raises(RuntimeError):
        run_study(edited)
    st = stage_status(copy_of, inputs=run_inputs(edited))
    assert st["status"] != "completed"
    assert st["freshness"] == "current" and st["resumable"] is True
    assert all(
        st["stages"][s]["state"] != "done"
        for s in ("ranking", "loadflow", "screening", "handoff")
    )
