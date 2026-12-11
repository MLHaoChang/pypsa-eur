"""A run records what it was computed from; its status says when that stopped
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
    return StudyConfig(outdir=outdir, **{"hours": HOURS, "k": K, "window": 24, "overlap": 0, **kw})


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
    nc.write_bytes(b"solved network B")          # same size, new content
    os.utime(nc, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_network"])


def test_a_missing_source_reads_stale(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network")
    cfg = _config(copy_of, from_network=nc)
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(cfg)))
    nc.unlink()
    st = stage_status(copy_of, inputs=run_inputs(cfg))
    assert (st["freshness"], st["stale_inputs"]) == ("stale", ["from_network"])


def test_hours_do_not_matter_once_a_source_brings_its_own(copy_of, tmp_path):
    nc = tmp_path / "network.nc"
    nc.write_bytes(b"solved network")
    (copy_of / INPUTS_RECORD).write_text(json.dumps(run_inputs(_config(copy_of, from_network=nc))))
    st = stage_status(copy_of, inputs=run_inputs(_config(copy_of, from_network=nc, hours=48, window=48)))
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
    assert st["resumable"] is True


def test_an_unreadable_record_reads_unknown(copy_of):
    (copy_of / INPUTS_RECORD).write_text("{not json")
    assert stage_status(copy_of, inputs=run_inputs(_config(copy_of)))["freshness"] == "unknown"


def test_a_run_never_started_reads_unknown(tmp_path):
    st = stage_status(tmp_path, inputs=run_inputs(_config(tmp_path)))
    assert (st["status"], st["freshness"]) == ("not started", "unknown")


def test_without_current_inputs_the_status_makes_no_freshness_claim(done_run):
    assert "freshness" not in stage_status(done_run)
