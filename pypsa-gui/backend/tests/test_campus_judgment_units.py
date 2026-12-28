"""Fast unit tests of ``campus_judgment`` (grid-compliance GC-31, the mutant survivors).

``test_campus_judgment.py`` drives a real campus run per test (about 11 s of
setup each). These tests build the folders by hand and stand in for the
gridspine and campus-service calls, so each branch of the module is pinned in
milliseconds and the AST mutants of ``scripts/coord/mutants.py`` can run
against them.
"""

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import campus_judgment as cj

ce = cj.ce
MB = 1024 * 1024


def _kind(exc: pytest.ExceptionInfo) -> tuple[int, str]:
    return exc.value.status_code, exc.value.detail["error_kind"]


# --- _pack_dir ----------------------------------------------------------------


@pytest.fixture
def psse(tmp_path, monkeypatch):
    """A run with PSS/E bundles b1 (listed, a valid pack), b2 (a folder the listing omits), b3 (listed, no folder)."""
    run = tmp_path / "run"
    root = run / ce.cs.PSSE_DIR
    for name in ("b1", "b2"):
        (root / name).mkdir(parents=True)
    pack = root / "b1" / "emt"
    pack.mkdir()
    (pack / "manifest.json").write_text("{}")
    monkeypatch.setattr(cj, "_run_dir", lambda project: run)
    monkeypatch.setattr(
        ce, "psse_bundles", lambda p: {"bundles": [{"name": "b1"}, {"name": "b3"}]}
    )
    monkeypatch.setattr(
        ce, "_psse_bundle_dirs", lambda r: sorted(p for p in r.iterdir() if p.is_dir())
    )
    return SimpleNamespace(run=run, root=root, pack=pack)


def test_pack_dir_returns_the_listed_bundles_emt_folder(psse):
    assert cj._pack_dir(None, "b1") == psse.pack


@pytest.mark.parametrize("bundle", ["b2", "b3", "nope", "../b1", ""])
def test_pack_dir_refuses_a_bundle_the_listing_and_the_folders_do_not_both_name(
    psse, bundle
):
    with pytest.raises(HTTPException) as exc:
        cj._pack_dir(None, bundle)
    assert _kind(exc) == (404, "campus_bundle_not_found")


def test_pack_dir_refuses_a_pack_that_is_a_link(psse, tmp_path):
    real = tmp_path / "elsewhere"
    real.mkdir()
    (real / "manifest.json").write_text("{}")
    (psse.pack / "manifest.json").unlink()
    psse.pack.rmdir()
    psse.pack.symlink_to(real)
    with pytest.raises(HTTPException) as exc:
        cj._pack_dir(None, "b1")
    assert _kind(exc) == (404, "campus_pack_not_found")
    assert "b1" in exc.value.detail["message"]


def test_pack_dir_refuses_a_pack_without_a_manifest(psse):
    (psse.pack / "manifest.json").unlink()
    with pytest.raises(HTTPException) as exc:
        cj._pack_dir(None, "b1")
    assert _kind(exc) == (404, "campus_pack_not_found")


def test_pack_dir_refuses_a_bundle_with_no_pack(psse):
    (psse.pack / "manifest.json").unlink()
    psse.pack.rmdir()
    with pytest.raises(HTTPException) as exc:
        cj._pack_dir(None, "b1")
    assert _kind(exc) == (404, "campus_pack_not_found")


def test_pack_dir_refuses_a_pack_that_is_a_file(psse):
    (psse.pack / "manifest.json").unlink()
    psse.pack.rmdir()
    psse.pack.write_text("x")
    with pytest.raises(HTTPException) as exc:
        cj._pack_dir(None, "b1")
    assert _kind(exc) == (404, "campus_pack_not_found")


# --- _profile -----------------------------------------------------------------


@pytest.fixture
def profile_env(monkeypatch):
    prof = {"name": "p"}
    monkeypatch.setattr(
        ce, "_profile_used", lambda run: {"profile": "gc", "sha256": "h"}
    )
    monkeypatch.setattr(ce, "grid_codes_dir", lambda project: Path("/codes"))
    monkeypatch.setattr(ce, "_fingerprint", lambda p: "h")
    seen = {}

    def load(name, extra_dirs=()):
        seen["args"] = (name, extra_dirs)
        return prof

    monkeypatch.setattr(ce.cs, "load_grid_code", load)
    return SimpleNamespace(profile=prof, seen=seen)


def test_profile_is_returned_when_it_still_reads_the_same(profile_env):
    assert cj._profile(None, Path("r")) is profile_env.profile
    assert profile_env.seen["args"] == ("gc", (Path("/codes"),))


def test_profile_not_recorded_is_refused(profile_env, monkeypatch):
    monkeypatch.setattr(ce, "_profile_used", lambda run: None)
    with pytest.raises(HTTPException) as exc:
        cj._profile(None, Path("r"))
    assert _kind(exc) == (409, "campus_judgment_no_profile")


def test_profile_that_no_longer_loads_is_refused(profile_env, monkeypatch):
    def boom(name, extra_dirs=()):
        raise RuntimeError("gone")

    monkeypatch.setattr(ce.cs, "load_grid_code", boom)
    with pytest.raises(HTTPException) as exc:
        cj._profile(None, Path("r"))
    assert _kind(exc) == (409, "campus_judgment_profile_changed")
    assert "gc no longer loads" in exc.value.detail["message"]


def test_profile_with_other_content_is_refused(profile_env, monkeypatch):
    monkeypatch.setattr(ce, "_fingerprint", lambda p: "other")
    with pytest.raises(HTTPException) as exc:
        cj._profile(None, Path("r"))
    assert _kind(exc) == (409, "campus_judgment_profile_changed")
    assert "has changed" in exc.value.detail["message"]


# --- _check_files -------------------------------------------------------------


@pytest.fixture
def battery(tmp_path, monkeypatch):
    pack = tmp_path / "pack"
    pack.mkdir()
    (pack / cj._gp.BATTERY_JSON).write_text("{}")
    monkeypatch.setattr(
        cj._tb,
        "cases_from_json",
        lambda text: [SimpleNamespace(case_id="c1"), SimpleNamespace(case_id="c2")],
    )
    return pack


def _refused(pack, files, status, kind):
    with pytest.raises(HTTPException) as exc:
        cj._check_files(pack, files)
    assert _kind(exc) == (status, kind)
    return exc.value.detail["message"]


def test_check_files_accepts_claimed_names_once_each(battery):
    cj._check_files(
        battery, [("c1.csv", b"x"), ("c1_01.out", b"x"), ("c2.status.txt", b"x")]
    )


def test_check_files_constants_are_the_documented_caps():
    assert cj.MAX_RESULT_FILE_BYTES == 64 * MB
    assert cj.MAX_RESULT_BYTES == 256 * MB
    assert cj.MAX_RESULT_FILES == 400


def test_check_files_refuses_an_empty_upload(battery):
    _refused(battery, [], 422, "campus_results_empty")


def test_check_files_count_cap_is_inclusive(battery, monkeypatch):
    monkeypatch.setattr(cj, "MAX_RESULT_FILES", 2)
    cj._check_files(battery, [("c1.csv", b""), ("c2.csv", b"")])
    msg = _refused(
        battery,
        [("c1.csv", b""), ("c2.csv", b""), ("c1.inf", b"")],
        413,
        "campus_results_too_many",
    )
    assert "at most 2 result files" in msg


def test_check_files_total_size_cap_is_inclusive(battery, monkeypatch):
    monkeypatch.setattr(cj, "MAX_RESULT_BYTES", 3 * MB)
    cj._check_files(battery, [("c1.csv", b"x" * MB), ("c2.csv", b"x" * (2 * MB))])
    msg = _refused(
        battery,
        [("c1.csv", b"x" * MB), ("c2.csv", b"x" * (2 * MB + 1))],
        413,
        "campus_results_too_large",
    )
    assert "3 MB together" in msg


def test_check_files_per_file_cap_is_inclusive(battery, monkeypatch):
    monkeypatch.setattr(cj, "MAX_RESULT_FILE_BYTES", 2 * MB)
    cj._check_files(battery, [("c1.csv", b"x" * (2 * MB))])
    msg = _refused(
        battery, [("c1.csv", b"x" * (2 * MB + 1))], 413, "campus_result_too_large"
    )
    assert "c1.csv exceeds 2 MB" in msg


def test_check_files_refuses_a_pack_with_no_battery(battery):
    (battery / cj._gp.BATTERY_JSON).unlink()
    _refused(battery, [("c1.csv", b"x")], 409, "campus_pack_no_battery")


def test_check_files_refuses_a_battery_that_is_a_link(battery, tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}")
    (battery / cj._gp.BATTERY_JSON).unlink()
    (battery / cj._gp.BATTERY_JSON).symlink_to(real)
    _refused(battery, [("c1.csv", b"x")], 409, "campus_pack_no_battery")


@pytest.mark.parametrize(
    "error",
    [
        cj.ContractError("x"),
        ValueError("x"),
        KeyError("x"),
        TypeError("x"),
        AttributeError("x"),
    ],
)
def test_check_files_refuses_a_battery_that_cannot_be_read(battery, monkeypatch, error):
    def boom(text):
        raise error

    monkeypatch.setattr(cj._tb, "cases_from_json", boom)
    _refused(battery, [("c1.csv", b"x")], 422, "campus_pack_battery_unreadable")


@pytest.mark.parametrize(
    "name",
    [
        "",
        "a/c1.csv",
        "\\c1.csv",
        "c1..csv",
        ".c1.csv",
        "c1é.csv",
        "c1.csv ",
        " c1.csv",
        "c1.csv\n",
    ],
)
def test_check_files_refuses_a_name_that_is_not_plain(battery, name):
    msg = _refused(battery, [(name, b"x")], 422, "campus_result_name")
    assert "is not a plain file name" in msg


def test_check_files_refuses_a_name_no_case_claims(battery):
    msg = _refused(battery, [("c3.csv", b"x")], 422, "campus_result_name")
    assert "c3.csv is not a result of any case" in msg


def test_check_files_refuses_a_name_twice(battery):
    msg = _refused(
        battery, [("c1.csv", b"x"), ("c1.csv", b"y")], 422, "campus_result_name"
    )
    assert "c1.csv is uploaded twice" in msg


# --- _swap_in / _swap_back / _restore ------------------------------------------


@pytest.fixture
def pack(tmp_path):
    run = tmp_path / "run"
    p = run / "psse" / "b1" / "emt"
    p.mkdir(parents=True)
    return p


def _old_results(pack):
    (pack / cj.RESULTS_DIR).mkdir()
    (pack / cj.RESULTS_DIR / "old.csv").write_text("old")


def test_swap_in_replaces_the_results_and_returns_the_old_folder(pack):
    _old_results(pack)
    aside = cj._swap_in(pack, [("c1.csv", b"new")])
    assert [p.name for p in (pack / cj.RESULTS_DIR).iterdir()] == ["c1.csv"]
    assert (pack / cj.RESULTS_DIR / "c1.csv").read_bytes() == b"new"
    assert (aside / "old.csv").read_text() == "old"
    assert aside.parent == pack.parents[2] / cj.STAGING_DIR


def test_swap_in_without_earlier_results_returns_none(pack):
    assert cj._swap_in(pack, [("c1.csv", b"new")]) is None
    assert (pack / cj.RESULTS_DIR / "c1.csv").read_bytes() == b"new"


def test_swap_in_sets_aside_a_dangling_results_link(pack):
    (pack / cj.RESULTS_DIR).symlink_to(pack / "nowhere")
    aside = cj._swap_in(pack, [("c1.csv", b"new")])
    assert aside is not None and aside.is_symlink()
    assert not (pack / cj.RESULTS_DIR).is_symlink()


def test_swap_in_write_failure_leaves_the_old_results_and_no_stage(pack, monkeypatch):
    _old_results(pack)

    def full(self, data):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_bytes", full)
    with pytest.raises(
        OSError, match="disk full"
    ):  # the write's own error, not a later one
        cj._swap_in(pack, [("c1.csv", b"x")])
    assert (pack / cj.RESULTS_DIR / "old.csv").read_text() == "old"
    assert list((pack.parents[2] / cj.STAGING_DIR).iterdir()) == []


@pytest.mark.parametrize("had_results", [True, False])
def test_swap_in_rename_failure_puts_the_old_results_back(
    pack, monkeypatch, had_results
):
    if had_results:
        _old_results(pack)
    real = Path.rename

    def rename(self, target):
        if self.name.startswith("stage."):
            raise OSError("no")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    with pytest.raises(OSError):
        cj._swap_in(pack, [("c1.csv", b"new")])
    if had_results:
        assert (pack / cj.RESULTS_DIR / "old.csv").read_text() == "old"
    else:
        assert not (pack / cj.RESULTS_DIR).exists()
    assert list((pack.parents[2] / cj.STAGING_DIR).iterdir()) == []


def test_swap_back_puts_the_old_results_back(pack):
    _old_results(pack)
    aside = cj._swap_in(pack, [("c1.csv", b"new")])
    cj._swap_back(pack, aside)
    assert [p.name for p in (pack / cj.RESULTS_DIR).iterdir()] == ["old.csv"]


def test_swap_back_without_old_results_leaves_none(pack):
    cj._swap_in(pack, [("c1.csv", b"new")])
    cj._swap_back(pack, None)
    assert not (pack / cj.RESULTS_DIR).exists()


def test_restore_writes_back_or_removes_each_file(tmp_path):
    keep, gone = tmp_path / "keep", tmp_path / "gone"
    keep.write_text("changed")
    gone.write_text("made")
    cj._restore({keep: b"orig", gone: None})
    assert keep.read_bytes() == b"orig"
    assert not gone.exists()


def test_restore_tries_every_file_when_one_fails(tmp_path, monkeypatch, caplog):
    a, b = tmp_path / "a", tmp_path / "b"
    real = cj.atomic_write_bytes

    def write(path, data):
        if path == a:
            raise OSError("disk")
        real(path, data)

    monkeypatch.setattr(cj, "atomic_write_bytes", write)
    with caplog.at_level(logging.ERROR, logger=cj.__name__):
        cj._restore({a: b"1", b: b"2"})
    assert b.read_bytes() == b"2"
    assert "could not restore" in caplog.text


def test_snapshot_reads_each_judgment_file_or_none(tmp_path):
    run = tmp_path / "run"
    (run / cj._rb.COMPLIANCE_DIR).mkdir(parents=True)
    (run / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON).write_bytes(b"j")
    snap = cj._snapshot(run)
    assert snap == {
        run / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON: b"j",
        run / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_CSV: None,
        run / cj.JUDGMENT_SOURCE_FILE: None,
    }


# --- _read_back ---------------------------------------------------------------


@pytest.fixture
def rb(tmp_path, monkeypatch):
    """A run with one pack, the heavy calls stubbed; ``calls`` records what ran."""
    run = tmp_path / "run"
    pack = run / "psse" / "b1" / "emt"
    pack.mkdir(parents=True)
    (run / cj._rb.COMPLIANCE_DIR).mkdir()
    calls = SimpleNamespace(check=[], judged=[], ratings=0)
    state = SimpleNamespace(fail=None)
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda p: None)
    monkeypatch.setattr(cj, "_run_dir", lambda p: run)
    monkeypatch.setattr(cj, "_pack_dir", lambda p, b: pack)
    monkeypatch.setattr(cj, "_profile", lambda p, r: {"profile": 1})
    monkeypatch.setattr(cj, "_check_files", lambda pk, files: calls.check.append(files))
    monkeypatch.setattr(cj, "get_judgment", lambda p: {"answer": "read"})

    def ratings(r):
        calls.ratings += 1
        return "run-ratings"

    monkeypatch.setattr(cj, "_ratings", ratings)

    def judge(r, pk, profile, ratings):
        calls.judged.append(
            (
                sorted(p.name for p in (pk / cj.RESULTS_DIR).glob("*"))
                if (pk / cj.RESULTS_DIR).exists()
                else None,
                ratings,
            )
        )
        (r / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON).write_text("new judgment")
        if state.fail:
            raise state.fail

    monkeypatch.setattr(cj._rb, "judge_pack_results", judge)
    return SimpleNamespace(run=run, pack=pack, calls=calls, state=state)


def test_read_back_judges_the_uploaded_results_and_records_the_source(rb):
    out = cj.add_results(None, "b1", [("c1.csv", b"x")])
    assert out == {"answer": "read"}
    assert rb.calls.check == [[("c1.csv", b"x")]]
    assert rb.calls.judged == [(["c1.csv"], "run-ratings")]
    source = json.loads((rb.run / cj.JUDGMENT_SOURCE_FILE).read_text())
    assert source["bundle"] == "b1" and source["judged_at"].endswith("+00:00")
    assert list((rb.run / cj.STAGING_DIR).iterdir()) == []  # the old folder is gone


def test_read_back_without_files_judges_the_results_as_they_are(rb):
    (rb.pack / cj.RESULTS_DIR).mkdir()
    (rb.pack / cj.RESULTS_DIR / "held.csv").write_text("h")
    (rb.run / cj.JUDGMENT_SOURCE_FILE).write_text('{"bundle": "older"}')
    assert cj.judge(None, "b1") == {"answer": "read"}
    assert rb.calls.check == []
    assert rb.calls.judged == [(["held.csv"], "run-ratings")]
    assert not (rb.run / cj.STAGING_DIR).exists()
    assert json.loads((rb.run / cj.JUDGMENT_SOURCE_FILE).read_text())["bundle"] == "b1"


def test_read_back_judges_a_rated_pack_on_its_own_ratings(rb):
    (rb.pack / cj._gp.RATINGS_JSON).write_text("{}")
    cj.judge(None, "b1")
    assert rb.calls.judged == [(None, None)]
    assert rb.calls.ratings == 0


def test_read_back_refuses_when_the_read_back_is_not_installed(rb, monkeypatch):
    monkeypatch.setattr(cj, "_rb", None)
    with pytest.raises(HTTPException) as exc:
        cj.judge(None, "b1")
    assert _kind(exc) == (503, "campus_judgment_unavailable")


def test_read_back_refuses_while_a_study_runs_and_keeps_that_lock(rb):
    lock = ce._lock(rb.run)
    assert lock.acquire(blocking=False)
    try:
        with pytest.raises(HTTPException) as exc:
            cj.judge(None, "b1")
        assert _kind(exc) == (409, "campus_run_in_progress")
        assert lock.locked()
    finally:
        lock.release()


def test_read_back_releases_the_lock(rb):
    cj.judge(None, "b1")
    assert not ce._lock(rb.run).locked()


def test_read_back_refuses_a_results_folder_that_is_a_link(rb):
    (rb.pack / cj.RESULTS_DIR).symlink_to(rb.pack)
    with pytest.raises(HTTPException) as exc:
        cj.judge(None, "b1")
    assert _kind(exc) == (409, "campus_pack_results_link")
    assert not ce._lock(rb.run).locked()


@pytest.mark.parametrize("had_results", [True, False])
def test_a_failed_upload_read_back_restores_results_and_judgment(rb, had_results):
    if had_results:
        (rb.pack / cj.RESULTS_DIR).mkdir()
        (rb.pack / cj.RESULTS_DIR / "old.csv").write_text("old")
    judgment = rb.run / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON
    judgment.write_text("kept")
    (rb.run / cj.JUDGMENT_SOURCE_FILE).write_text('{"bundle": "b0"}')
    rb.state.fail = RuntimeError("solver")
    with pytest.raises(RuntimeError):
        cj.add_results(None, "b1", [("c1.csv", b"new")])
    assert judgment.read_text() == "kept"
    assert (rb.run / cj.JUDGMENT_SOURCE_FILE).read_text() == '{"bundle": "b0"}'
    if had_results:
        assert [p.name for p in (rb.pack / cj.RESULTS_DIR).iterdir()] == ["old.csv"]
    else:
        assert not (rb.pack / cj.RESULTS_DIR).exists()
    assert not ce._lock(rb.run).locked()


def test_a_failed_judge_without_files_leaves_the_results_alone(rb):
    (rb.pack / cj.RESULTS_DIR).mkdir()
    (rb.pack / cj.RESULTS_DIR / "held.csv").write_text("h")
    rb.state.fail = RuntimeError("solver")
    with pytest.raises(RuntimeError):
        cj.judge(None, "b1")
    assert [p.name for p in (rb.pack / cj.RESULTS_DIR).iterdir()] == ["held.csv"]


def test_a_contract_error_is_a_plain_422(rb):
    rb.state.fail = cj.ContractError("bad pack")
    with pytest.raises(HTTPException) as exc:
        cj.judge(None, "b1")
    assert exc.value.status_code == 422
    assert isinstance(exc.value.__cause__, cj.ContractError)


def test_a_leftover_aside_folder_does_not_fail_the_read_back(rb, monkeypatch, caplog):
    def boom(path):
        raise OSError("busy")

    (rb.pack / cj.RESULTS_DIR).mkdir()
    monkeypatch.setattr(ce, "_remove_tree", boom)
    with caplog.at_level(logging.WARNING, logger=cj.__name__):
        assert cj.add_results(None, "b1", [("c1.csv", b"x")]) == {"answer": "read"}
    assert "could not remove" in caplog.text


def test_ratings_that_do_not_read_are_a_plain_422(monkeypatch):
    import yaml

    def boom(run):
        raise yaml.YAMLError("bad")

    monkeypatch.setattr(cj._rb, "run_ratings", boom)
    with pytest.raises(HTTPException) as exc:
        cj._ratings(Path("r"))
    assert _kind(exc) == (422, "campus_run_unreadable")
    ok = {"r": 1}
    monkeypatch.setattr(cj._rb, "run_ratings", lambda run: ok)
    assert cj._ratings(Path("r")) is ok


# --- _is_stale ----------------------------------------------------------------


@pytest.fixture
def stale_env(monkeypatch):
    manifest = {"data_hash": "d", "contract_version": "v"}
    monkeypatch.setattr(cj, "_pack_dir", lambda p, b: Path("pack"))
    monkeypatch.setattr(cj._gp, "read_manifest", lambda pack: manifest)
    monkeypatch.setattr(cj._rb, "run_data_hash", lambda run: "c")
    return manifest


def _header(**extra):
    return {"header": {"data_hash": "d", "contract_version": "v", **extra}}


def test_a_judgment_matching_its_pack_is_not_stale(stale_env):
    assert cj._is_stale(None, Path("r"), _header(), "b1") is False
    assert cj._is_stale(None, Path("r"), _header(campus_data_hash="c"), "b1") is False


@pytest.mark.parametrize(
    "judgment,bundle",
    [
        (_header(), None),
        (_header(), 3),
        ({"header": None}, "b1"),
        ({"header": []}, "b1"),
        ({}, "b1"),
        (_header(data_hash="x"), "b1"),
        (_header(contract_version="x"), "b1"),
        (_header(data_hash="x", contract_version="x"), "b1"),
        (_header(campus_data_hash="other"), "b1"),
    ],
)
def test_a_judgment_that_no_longer_matches_is_stale(stale_env, judgment, bundle):
    assert cj._is_stale(None, Path("r"), judgment, bundle) is True


@pytest.mark.parametrize(
    "error",
    [
        HTTPException(404),
        cj.ContractError("x"),
        OSError("x"),
        ValueError("x"),
        KeyError("x"),
        TypeError("x"),
    ],
)
def test_a_pack_that_cannot_be_read_makes_the_judgment_stale(
    stale_env, monkeypatch, error
):
    def boom(pack):
        raise error

    monkeypatch.setattr(cj._gp, "read_manifest", boom)
    assert cj._is_stale(None, Path("r"), _header(), "b1") is True


@pytest.mark.parametrize(
    "judgment,bundle,cause",
    [
        (_header(data_hash="x"), "b1", cj.JUDGE_AGAIN),
        (_header(contract_version="x"), "b1", cj.JUDGE_AGAIN),
        ({}, "b1", cj.JUDGE_AGAIN),
        (_header(), None, cj.JUDGE_AGAIN),
        (_header(campus_data_hash="other"), "b1", cj.NEW_RUN),
        (_header(data_hash="x", campus_data_hash="other"), "b1", cj.NEW_RUN),
    ],
)
def test_the_remedy_of_a_stale_judgment(
    stale_env, monkeypatch, judgment, bundle, cause
):
    monkeypatch.setattr(cj, "_run_dir", lambda p: Path("r"))
    got = {"judgment": judgment, "source": {"bundle": bundle}}
    assert cj.remedy(None, got) == cause


def test_a_judgment_whose_pack_cannot_be_read_needs_a_new_run(stale_env, monkeypatch):
    monkeypatch.setattr(cj, "_run_dir", lambda p: Path("r"))
    del stale_env["data_hash"]
    got = {"judgment": _header(), "source": {"bundle": "b1"}}
    assert cj.remedy(None, got) == cj.NEW_RUN


def test_a_judgment_without_its_run_is_told_apart_from_none(tmp_path, monkeypatch):
    monkeypatch.setattr(cj, "_run_dir", lambda p: tmp_path)
    assert cj.judgment_without_run(None) is False
    path = cj._judgment_files(tmp_path)[0]
    path.parent.mkdir(parents=True)
    path.write_text("{}")
    assert cj.judgment_without_run(None) is True
    (tmp_path / cj.ce.cs.CAMPUS_MANIFEST).write_text("{}")
    assert cj.judgment_without_run(None) is False
    path.unlink()
    assert cj.judgment_without_run(None) is False
    monkeypatch.setattr(cj, "_rb", None)
    assert cj.judgment_without_run(None) is False


def test_a_missing_manifest_key_makes_the_judgment_stale(stale_env):
    del stale_env["contract_version"]
    assert cj._is_stale(None, Path("r"), _header(), "b1") is True


# --- counts / stored / get_judgment ---------------------------------------------


def test_counts_reads_an_unknown_or_missing_status_as_unknown():
    cases = [
        {"status": "pass"},
        {"status": "pass"},
        {"status": "fail"},
        {"status": "unknown"},
        {"status": "weird"},
        {},
        {"status": None},
    ]
    assert cj.counts(cases) == {"pass": 2, "fail": 1, "unknown": 4}
    assert cj.counts([]) == {"pass": 0, "fail": 0, "unknown": 0}


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    run = tmp_path / "run"
    (run / cj._rb.COMPLIANCE_DIR).mkdir(parents=True)
    (run / ce.cs.CAMPUS_MANIFEST).write_text("{}")
    monkeypatch.setattr(cj, "_run_dir", lambda p: run)
    monkeypatch.setattr(cj, "_is_stale", lambda *a: ("stale", a[3]))
    monkeypatch.setattr(ce, "require_capacity_expansion", lambda p: None)
    monkeypatch.setattr(ce, "campus_dir", lambda p: run.parent)
    monkeypatch.setattr(ce, "_stale", lambda p, d: "run-stale")
    return run


def _write(run, judgment, source=None):
    (run / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON).write_text(
        json.dumps(judgment)
    )
    if source is not None:
        (run / cj.JUDGMENT_SOURCE_FILE).write_text(
            source if isinstance(source, str) else json.dumps(source)
        )


def test_stored_gives_the_judgment_source_and_staleness(run_dir):
    judgment = {"header": {}, "cases": [{"status": "pass"}]}
    _write(run_dir, judgment, {"bundle": "b1", "judged_at": "t"})
    assert cj.stored(None) == {
        "judgment": judgment,
        "source": {"bundle": "b1", "judged_at": "t"},
        "stale": ("stale", "b1"),
    }


def test_stored_accepts_a_judgment_with_no_cases(run_dir):
    _write(run_dir, {"cases": []}, {"bundle": "b1"})
    assert cj.stored(None)["judgment"] == {"cases": []}


@pytest.mark.parametrize("source", [None, "not json", "[1]", '"s"', "null"])
def test_stored_reads_a_missing_or_unusable_source_as_empty(run_dir, source):
    _write(run_dir, {"cases": []}, source)
    got = cj.stored(None)
    assert got["source"] == {}
    assert got["stale"] == ("stale", None)


def test_stored_is_none_without_a_read_back(run_dir, monkeypatch):
    assert cj.stored(None) is None  # no judgment file yet
    _write(run_dir, {"cases": []})
    (run_dir / ce.cs.CAMPUS_MANIFEST).unlink()
    assert cj.stored(None) is None  # no campus manifest
    (run_dir / ce.cs.CAMPUS_MANIFEST).write_text("{}")
    assert cj.stored(None) is not None
    monkeypatch.setattr(cj, "_rb", None)
    assert cj.stored(None) is None


@pytest.mark.parametrize(
    "bad",
    [[], "x", {"cases": None}, {"cases": {}}, {"cases": ["x"]}, {"cases": [{}, 1]}, {}],
)
def test_stored_refuses_a_file_that_is_not_a_judgment(run_dir, bad):
    _write(run_dir, bad)
    with pytest.raises(ValueError, match="is not a judgment"):
        cj.stored(None)


def test_get_judgment_serves_the_stored_judgment(run_dir):
    judgment = {"header": {"h": 1}, "cases": [{"status": "pass"}, {"status": "fail"}]}
    _write(run_dir, judgment, {"bundle": "b1", "judged_at": "t"})
    assert cj.get_judgment(None) == {
        "has_judgment": True,
        "bundle": "b1",
        "judged_at": "t",
        "stale": ("stale", "b1"),
        "run_stale": "run-stale",
        "header": {"h": 1},
        "cases": judgment["cases"],
        "status_counts": {"pass": 1, "fail": 1, "unknown": 0},
    }


def test_get_judgment_without_a_read_back(run_dir):
    assert cj.get_judgment(None) == {"has_judgment": False}


def test_get_judgment_refuses_an_unreadable_file(run_dir):
    _write(run_dir, [])
    with pytest.raises(HTTPException) as exc:
        cj.get_judgment(None)
    assert _kind(exc) == (409, "campus_judgment_unreadable")
    assert "is not a judgment" in exc.value.detail["message"]
    (run_dir / cj._rb.COMPLIANCE_DIR / cj._rb.JUDGMENT_JSON).write_text("{bad")
    with pytest.raises(HTTPException) as exc:
        cj.get_judgment(None)
    assert _kind(exc) == (409, "campus_judgment_unreadable")
