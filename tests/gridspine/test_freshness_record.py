"""
`drivers.freshness` on its own: the record, the cache, the comparison.

No study runs here (`test_run_freshness.py` covers a real run end to end);
each test writes a record for a config and edits an input, so the module's
every branch is reached in well under a second.
"""

import json
import os

import pytest

from gridspine.drivers import freshness as fr
from gridspine.drivers.study import StudyConfig


def _cfg(outdir, **kw):
    return StudyConfig(
        outdir=outdir, **{"hours": 24, "k": 1, "window": 24, "overlap": 0, **kw}
    )


def _judge(outdir, cfg):
    return fr.compare(outdir, fr.run_inputs(cfg))


@pytest.fixture
def out(tmp_path):
    return tmp_path / "run"


def test_the_record_round_trips_and_reads_current(out):
    cfg = _cfg(out)
    fr.write_record(out, cfg)
    record, reason = fr.read_record(out)
    assert (record, reason) == (fr.run_inputs(cfg), None)
    assert record["version"] == fr.RECORD_VERSION
    assert _judge(out, cfg) == ("current", [], None)
    assert not list(out.glob(".*part"))


def test_the_record_is_path_free(tmp_path):
    a, b = tmp_path / "a" / "run", tmp_path / "b" / "run"
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "overlay.json").write_text("{}")
    assert fr.run_inputs(
        _cfg(a, templates_overlay=tmp_path / "a" / "overlay.json")
    ) == fr.run_inputs(_cfg(b, templates_overlay=tmp_path / "b" / "overlay.json"))


@pytest.mark.parametrize(
    "edit",
    [
        {"k": 2},
        {"screen": False},
        {"n2_prune_threshold_pct": 1.0},
        {"hours": 48},
        {"window": 48},
        {"overlap": 12},
    ],
)
def test_every_value_of_a_composed_run_counts(out, edit):
    fr.write_record(out, _cfg(out))
    assert _judge(out, _cfg(out, **edit)) == ("stale", ["config"], None)


@pytest.mark.parametrize("source", ["from_network", "from_external", "from_dispatch"])
def test_a_source_brings_its_own_hours_window_and_overlap(out, tmp_path, source):
    src = tmp_path / "src"
    src.mkdir() if source == "from_dispatch" else src.write_text("x")
    fr.write_record(out, _cfg(out, **{source: src}))
    assert (
        _judge(out, _cfg(out, hours=48, window=48, overlap=12, **{source: src}))[1]
        == []
    )
    assert _judge(out, _cfg(out, k=3, **{source: src}))[:2] == ("stale", ["config"])


def test_the_source_kind_counts_even_with_the_same_file(out, tmp_path):
    f = tmp_path / "f.nc"
    f.write_text("x")
    fr.write_record(out, _cfg(out, from_network=f))
    assert _judge(out, _cfg(out, from_external=f))[:2] == (
        "stale",
        ["config", "from_network", "from_external"],
    )


def test_the_config_digest_is_canonical(out):
    inputs = fr.run_inputs(_cfg(out))
    assert len(inputs["config"]) == 64
    kept = {
        "dispatch_source": None,
        "hours": 24,
        "k": 1,
        "n2_prune_threshold_pct": 0.0,
        "overlap": 0,
        "screen": True,
        "window": 24,
    }
    import hashlib

    assert (
        inputs["config"]
        == hashlib.sha256(
            json.dumps(kept, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


@pytest.mark.parametrize(
    "field", ["templates_overlay", "from_network", "from_external"]
)
def test_each_file_s_content_counts(out, tmp_path, field):
    f = tmp_path / "f"
    f.write_text("one")
    kw = {field: f}
    if field == "from_external":
        loads = tmp_path / "loads"
        loads.write_text("l")
        kw["from_external_loads"] = loads
    fr.write_record(out, _cfg(out, **kw))
    f.write_text("two")
    assert _judge(out, _cfg(out, **kw)) == ("stale", [field], None)


def test_the_external_loads_file_counts(out, tmp_path):
    ext, loads = tmp_path / "ext", tmp_path / "loads"
    ext.write_text("e")
    loads.write_text("l")
    cfg = _cfg(out, from_external=ext, from_external_loads=loads)
    fr.write_record(out, cfg)
    loads.write_text("L")
    assert _judge(out, cfg) == ("stale", ["from_external_loads"], None)


def test_each_dispatch_file_counts(out, tmp_path):
    src = tmp_path / "base"
    src.mkdir()
    for n in ("dispatch.csv", "loads.csv"):
        (src / n).write_text(n)
    cfg = _cfg(out, from_dispatch=src)
    fr.write_record(out, cfg)
    assert fr.read_record(out)[0]["sources"]["from_dispatch"].keys() == {
        "dispatch.csv",
        "loads.csv",
        fr.BALANCE_JSON,
    }
    (src / "loads.csv").write_text("other")
    assert _judge(out, cfg) == ("stale", ["from_dispatch"], None)
    (src / "loads.csv").unlink()
    freshness, changed, reason = _judge(out, cfg)
    assert (freshness, changed) == ("unknown", []) and "from_dispatch" in reason


def test_the_balance_record_of_a_reused_run_counts(out, tmp_path):
    src = tmp_path / "base"
    src.mkdir()
    for n in ("dispatch.csv", "loads.csv"):
        (src / n).write_text(n)
    cfg = _cfg(out, from_dispatch=src)
    fr.write_record(out, cfg)
    assert _judge(out, cfg) == ("current", [], None)  # none then, none now
    (src / fr.BALANCE_JSON).write_text("a")
    assert _judge(out, cfg) == ("stale", ["from_dispatch"], None)
    fr.write_record(out, cfg)
    assert _judge(out, cfg) == ("current", [], None)
    (src / fr.BALANCE_JSON).write_text("b")
    assert _judge(out, cfg) == ("stale", ["from_dispatch"], None)


def test_a_record_from_before_the_balance_counted_reads_as_none_seen(out, tmp_path):
    src = tmp_path / "base"
    src.mkdir()
    for n in ("dispatch.csv", "loads.csv"):
        (src / n).write_text(n)
    cfg = _cfg(out, from_dispatch=src)
    old = fr.run_inputs(cfg)
    del old["sources"]["from_dispatch"][fr.BALANCE_JSON]
    fr.write_record(out, cfg, old)
    assert _judge(out, cfg) == ("current", [], None)
    (src / fr.BALANCE_JSON).write_text("a")
    assert _judge(out, cfg) == ("stale", ["from_dispatch"], None)


def test_a_stale_value_outranks_an_unreadable_source(out, tmp_path):
    f = tmp_path / "f.nc"
    f.write_text("x")
    fr.write_record(out, _cfg(out, from_network=f))
    f.unlink()
    assert _judge(out, _cfg(out, from_network=f))[0] == "unknown"
    assert _judge(out, _cfg(out, from_network=f, k=4))[:2] == ("stale", ["config"])


def test_the_cache_sees_an_edit_with_the_mtime_set_back(tmp_path):
    f = tmp_path / "f"
    f.write_bytes(b"AAAA")
    st = f.stat()
    first = fr._file_digest(f)
    f.write_bytes(b"BBBB")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert fr._file_digest(f) != first


def test_the_cache_is_bounded_and_answers_from_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "_HASH_CACHE", {})
    files = []
    for i in range(fr._HASH_CACHE_MAX + 5):
        f = tmp_path / f"f{i}"
        f.write_text(str(i))
        files.append(f)
        fr._file_digest(f)
    assert len(fr._HASH_CACHE) == fr._HASH_CACHE_MAX
    key = next(k for k in fr._HASH_CACHE if k[0] == str(files[-1]))
    fr._HASH_CACHE[key] = "from-cache"
    assert fr._file_digest(files[-1]) == "from-cache"
    assert all(k[0] != str(files[0]) for k in fr._HASH_CACHE)  # oldest evicted


def test_a_large_file_is_hashed_whole(tmp_path):
    import hashlib

    f = tmp_path / "big"
    body = os.urandom((1 << 20) + 17)
    f.write_bytes(body)
    assert fr._file_digest(f) == hashlib.sha256(body).hexdigest()


def test_a_missing_file_or_a_directory_has_no_digest(tmp_path):
    assert fr._file_digest(tmp_path / "nope") is None
    assert fr._file_digest(tmp_path) is None


@pytest.mark.parametrize(
    "body,word",
    [
        (None, "no record"),
        ("{bad", "unreadable"),
        ("[]", "unknown format"),
        (json.dumps({"version": 2, "config": "x", "sources": {}}), "unknown format"),
        (json.dumps({"version": 1, "config": 3, "sources": {}}), "unknown format"),
        (json.dumps({"version": 1, "config": "x", "sources": None}), "unknown format"),
    ],
)
def test_an_unusable_record_reads_unknown_with_why(out, body, word):
    out.mkdir()
    if body is not None:
        (out / fr.INPUTS_RECORD).write_text(body)
    freshness, changed, reason = _judge(out, _cfg(out))
    assert (freshness, changed) == ("unknown", [])
    assert word in reason


def test_a_failed_write_leaves_the_previous_record_and_no_part_file(out, monkeypatch):
    fr.write_record(out, _cfg(out))
    before = (out / fr.INPUTS_RECORD).read_text()

    def refuse(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(fr.os, "replace", refuse)
    with pytest.raises(OSError):
        fr.write_record(out, _cfg(out, k=2))
    monkeypatch.undo()
    assert (out / fr.INPUTS_RECORD).read_text() == before
    assert not list(out.glob(".*part"))


@pytest.mark.parametrize("screen", [True, False])
def test_a_run_of_an_earlier_judging_rule_reads_stale(out, screen):
    """
    Loading at one end only (E2-09): the stored verdicts could change, and
    without a screen the hours the ranking picks by the outage severity.
    """
    cfg = _cfg(out, screen=screen)
    fr.write_record(out, cfg)
    path = out / fr.INPUTS_RECORD
    record = json.loads(path.read_text())
    assert record["rules"] == fr.JUDGING_RULES
    for old in (
        {k: v for k, v in record.items() if k != "rules"},
        {**record, "rules": 1},
        {**record, "rules": 2},
    ):
        path.write_text(json.dumps(old))
        assert _judge(out, cfg) == ("stale", ["rules"], None)
