"""DC study-chain 72: the common-cause groups sidecar, its routes, and the
fmeca and MC reads of it."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import json
import warnings
from types import SimpleNamespace

import pytest

from services.adequacy import common_cause as cc
from services.adequacy import ram_inputs as R
from services.adequacy.common_cause import CommonCauseError, CommonCauseGroup

VOLL = 10000.0
PAIR = ["genset_1", "genset_2"]
# Last moved by master 5778188c (recorded there; DC chain 72 adds nothing
# to the key without groups).
BASELINE_KEY_NO_GROUPS = (
    "4770cce6f6104f70016b954b1303eab9adc53b88327ce2400f22ca55cd6df34f"
)


def _g(name="gas", kind="gas_supply", members=None, beta=0.1) -> dict:
    return {"name": name, "kind": kind, "members": list(members or PAIR), "beta": beta}


def _ok(_groups):
    return None


def _save(tmp_path, groups, expected=0, check=_ok):
    return R.save_groups(tmp_path, expected, groups, check)


def _kind(excinfo) -> str:
    return excinfo.value.kind


# ── The store ──────────────────────────────────────────────────────────────


def test_no_file_is_version_0_with_no_groups(tmp_path):
    assert R.load_groups(tmp_path) == R.StoredGroups(0, (), "")


def test_a_save_round_trips_and_bumps_the_version(tmp_path):
    s1 = _save(tmp_path, [_g()])
    assert s1.version == 1
    assert s1.groups == (CommonCauseGroup("gas", "gas_supply", tuple(PAIR), 0.1),)
    assert s1 == R.load_groups(tmp_path)
    assert len(s1.digest) == 64
    s2 = _save(tmp_path, [], expected=1)
    assert (s2.version, s2.groups) == (2, ())
    on_disk = json.loads((tmp_path / R.CC_FILE).read_text("utf-8"))
    assert on_disk == {"schema": 1, "version": 2, "groups": []}


def test_names_and_members_are_stored_stripped(tmp_path):
    s = _save(tmp_path, [_g(name="  gas ", members=[" genset_1", "genset_2 "])])
    assert s.groups[0].name == "gas"
    assert s.groups[0].members == tuple(PAIR)


@pytest.mark.parametrize("expected", [0, 1, 3])
def test_a_stale_expected_version_is_409_and_writes_nothing(tmp_path, expected):
    _save(tmp_path, [_g()])
    _save(tmp_path, [], expected=1)  # now at version 2
    before = (tmp_path / R.CC_FILE).read_bytes()
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_g(name="x")], expected=expected)
    assert (_kind(e), e.value.status) == ("cc_version_changed", 409)
    assert e.value.detail()["current_version"] == 2
    assert (tmp_path / R.CC_FILE).read_bytes() == before


def test_replace_unreadable_on_a_readable_or_absent_file_is_409(tmp_path):
    with pytest.raises(R.RamInputError) as e:
        R.save_groups(tmp_path, 0, [], _ok, replace_unreadable=True)
    assert (_kind(e), e.value.detail()["current_version"]) == ("cc_version_changed", 0)
    _save(tmp_path, [_g()])
    with pytest.raises(R.RamInputError) as e:
        R.save_groups(tmp_path, 1, [], _ok, replace_unreadable=True)
    assert (_kind(e), e.value.detail()["current_version"]) == ("cc_version_changed", 1)


def test_identical_groups_write_nothing_and_keep_the_version(tmp_path):
    s1 = _save(tmp_path, [_g()])
    mtime = (tmp_path / R.CC_FILE).stat().st_mtime_ns
    s2 = _save(tmp_path, [_g(name=" gas ")], expected=1)
    assert s2 == s1 and s2.version == 1
    assert (tmp_path / R.CC_FILE).stat().st_mtime_ns == mtime
    # A stale version is still refused, even for the same groups.
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_g()], expected=0)
    assert _kind(e) == "cc_version_changed"
    assert _save(tmp_path, [_g(beta=0.2)], expected=1).version == 2


@pytest.mark.parametrize("v", [-1, 1.0, True, "1", None])
def test_an_expected_version_that_is_not_a_whole_number_is_422(tmp_path, v):
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [], expected=v)
    assert (_kind(e), e.value.status) == ("cc_body_invalid", 422)
    if v is not True:  # the flag takes only true or false
        with pytest.raises(R.RamInputError) as e:
            R.save_groups(tmp_path, 0, [], _ok, replace_unreadable=v)
        assert _kind(e) == "cc_body_invalid"
    assert (_kind(e), e.value.status) == ("cc_body_invalid", 422)


@pytest.mark.parametrize(
    "raw, kind",
    [
        ({"a": 1}, "cc_body_invalid"),
        (None, "cc_body_invalid"),
        ([_g()] * (R.MAX_ENTRIES + 1), "cc_body_invalid"),
        (["gas"], "cc_body_invalid"),
        ([{**_g(), "extra": 1}], "cc_body_invalid"),
        ([{k: v for k, v in _g().items() if k != "beta"}], "cc_body_invalid"),
        ([_g(name="")], "cc_name_invalid"),
        ([_g(name="   ")], "cc_name_invalid"),
        ([_g(name=7)], "cc_name_invalid"),
        ([_g(name="x" * (R.MAX_NAME + 1))], "cc_name_invalid"),
        ([_g(kind=3)], "cc_kind_unknown"),
        ([{**_g(), "members": "genset_1"}], "cc_members_invalid"),
        ([_g(members=["genset_1", 2])], "cc_members_invalid"),
        ([_g(members=["genset_1", " "])], "cc_members_invalid"),
        ([_g(members=["genset_1", "m" * (R.MAX_MEMBER + 1)])], "cc_members_invalid"),
        (
            [_g(members=[f"m{i}" for i in range(R.MAX_MEMBERS + 1)])],
            "cc_members_invalid",
        ),
        ([_g(beta="0.1")], "cc_beta_out_of_range"),
        ([_g(beta=True)], "cc_beta_out_of_range"),
        ([_g(beta=float("nan"))], "cc_beta_out_of_range"),
        ([_g(beta=float("inf"))], "cc_beta_out_of_range"),
        ([_g(beta=None)], "cc_beta_out_of_range"),
    ],
)
def test_each_shape_refusal_has_its_literal_kind(tmp_path, raw, kind):
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, raw)
    assert (_kind(e), e.value.status) == (kind, 422)
    assert not (tmp_path / R.CC_FILE).exists()


def test_the_shape_cap_is_exact(tmp_path):
    groups = R.parse_groups([_g(name=f"g{i}") for i in range(R.MAX_ENTRIES)])
    assert len(groups) == R.MAX_ENTRIES
    assert R.parse_groups([_g(name="x" * R.MAX_NAME)])[0].name == "x" * R.MAX_NAME
    assert R.parse_groups([_g(beta=0)])[0].beta == 0.0
    many = [f"m{i}" for i in range(R.MAX_MEMBERS)]
    assert len(R.parse_groups([_g(members=many)])[0].members) == R.MAX_MEMBERS


def test_a_check_refusal_writes_nothing(tmp_path):
    def check(groups):
        raise CommonCauseError("cc_member_not_in_diagram", "no")

    with pytest.raises(CommonCauseError):
        _save(tmp_path, [_g()], check=check)
    assert not (tmp_path / R.CC_FILE).exists()


def test_the_check_sees_the_parsed_groups(tmp_path):
    seen = []
    _save(tmp_path, [_g()], check=seen.append)
    assert seen == [R.parse_groups([_g()])]


def test_a_busy_lock_is_409_cc_busy(tmp_path, monkeypatch):
    import contextlib

    from harness import durable

    @contextlib.contextmanager
    def busy(*_a, **_k):
        raise TimeoutError("busy")
        yield  # pragma: no cover

    monkeypatch.setattr(durable, "file_lock", busy)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [])
    assert (_kind(e), e.value.status) == ("cc_busy", 409)


@pytest.mark.parametrize(
    "error, words",
    [
        (lambda p: PermissionError(p), "the project folder is not writable"),
        (lambda p: FileNotFoundError(p), "the project folder is missing"),
        (lambda p: OSError(28, "No space left", p), "the disk is full"),
        (
            lambda p: OSError(5, "I/O error", p),
            "the disk or the project folder refused",
        ),
    ],
    ids=["permission", "missing", "disk-full", "other"],
)
@pytest.mark.parametrize("where", ["lock", "write"])
def test_an_os_error_on_the_lock_or_the_write_is_503_cc_write_failed(
    tmp_path, monkeypatch, where, error, words
):
    """GK B (99): a disk or permission fault on the lock or the write is a
    named kind, never a bare 500, and the file on disk is unchanged."""
    import contextlib

    from harness import durable

    _save(tmp_path, [_g()])
    before = (tmp_path / R.CC_FILE).read_bytes()
    if where == "lock":

        @contextlib.contextmanager
        def broken(*_a, **_k):
            raise error(f"{tmp_path}/secret-path")
            yield  # pragma: no cover

        monkeypatch.setattr(durable, "file_lock", broken)
    else:

        def broken(*_a, **_k):
            raise error(f"{tmp_path}/secret-path")

        monkeypatch.setattr(R, "atomic_write_text", broken)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [_g(beta=0.2)], expected=1)
    assert (_kind(e), e.value.status) == ("cc_write_failed", 503)
    # Words on screen (UX (51) rule 6), the class only in the model-facing
    # cause, never str(exc): no path leaks (GK B (99)).
    assert str(e.value).startswith(f"The groups could not be saved: {words}")
    assert str(e.value).endswith("Nothing was changed.")
    assert "Error" not in str(e.value)
    assert e.value.detail()["cause"] == type(error("x")).__name__
    assert "secret-path" not in repr(e.value.detail())
    assert (tmp_path / R.CC_FILE).read_bytes() == before


def test_a_lock_linked_outside_the_folder_is_409_cc_lock_unsafe(tmp_path):
    """GK B (98): file_lock's own refusal keeps its own kind, never another
    refusal's, and nothing is written."""
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    project = tmp_path / "p"
    project.mkdir()
    (project / R.LOCK_FILE).symlink_to(outside / "lock")
    with pytest.raises(R.RamInputError) as e:
        _save(project, [_g()])
    assert (_kind(e), e.value.status) == ("cc_lock_unsafe", 409)
    assert not (project / R.CC_FILE).exists()


def test_file_lock_refuses_a_linked_lock_with_its_own_class(tmp_path):
    from harness.durable import LockPathError, file_lock

    (tmp_path / "x.lock").symlink_to(tmp_path / "sub" / "x.lock")
    (tmp_path / "sub").mkdir()
    with pytest.raises(LockPathError):
        with file_lock(tmp_path / "x.lock"):
            pass
    assert issubclass(LockPathError, ValueError)


def test_the_write_holds_the_cross_process_lock(tmp_path, monkeypatch):
    import contextlib

    from harness import durable

    held = []
    real = durable.file_lock

    @contextlib.contextmanager
    def spy(path, **kw):
        with real(path, **kw):
            held.append(str(path))
            yield
            held.append("released")

    monkeypatch.setattr(durable, "file_lock", spy)
    monkeypatch.setattr(
        R,
        "atomic_write_text",
        lambda p, t: (held.append("write"), p.write_text(t, encoding="utf-8")),
    )
    _save(tmp_path, [_g()])
    assert held == [str(tmp_path / R.LOCK_FILE), "write", "released"]


# ── Corrupt and old-schema files ───────────────────────────────────────────


@pytest.mark.parametrize(
    "data",
    [
        b"{not json",
        b"\xff\xfe\x00",
        b"[]",
        b'"text"',
        json.dumps({"schema": 1, "groups": []}).encode(),
        json.dumps({"schema": 1, "version": -1, "groups": []}).encode(),
        json.dumps({"schema": 1, "version": True, "groups": []}).encode(),
        json.dumps({"schema": 1, "version": 1, "groups": {}}).encode(),
        json.dumps({"schema": 1, "version": 1, "groups": [{"name": "x"}]}).encode(),
    ],
)
def test_an_unreadable_file_is_its_own_422_never_empty(tmp_path, data):
    (tmp_path / R.CC_FILE).write_bytes(data)
    with pytest.raises(R.RamInputError) as e:
        R.load_groups(tmp_path)
    assert (_kind(e), e.value.status) == ("cc_sidecar_unreadable", 422)


def test_a_directory_in_place_of_the_file_is_unreadable(tmp_path):
    (tmp_path / R.CC_FILE).mkdir()
    with pytest.raises(R.RamInputError) as e:
        R.load_groups(tmp_path)
    assert _kind(e) == "cc_sidecar_unreadable"


def test_a_nesting_too_deep_to_parse_is_unreadable(tmp_path):
    """GK B (98): a deeply nested file is its kind, never a 500."""
    (tmp_path / R.CC_FILE).write_bytes(b"[" * 200_000 + b"]" * 200_000)
    with pytest.raises(R.RamInputError) as e:
        R.load_groups(tmp_path)
    assert (_kind(e), e.value.status) == ("cc_sidecar_unreadable", 422)


@pytest.mark.parametrize("schema", [0, 2, None, "1", True, 1.0])
def test_another_schema_is_its_own_409(tmp_path, schema):
    body = {"version": 1, "groups": []}
    if schema is not None:
        body["schema"] = schema
    (tmp_path / R.CC_FILE).write_text(json.dumps(body), "utf-8")
    with pytest.raises(R.RamInputError) as e:
        R.load_groups(tmp_path)
    assert (_kind(e), e.value.status) == ("cc_sidecar_schema_unknown", 409)


@pytest.mark.parametrize(
    "data, kind",
    [
        (b"{not json", "cc_sidecar_unreadable"),
        (b'{"schema": 2, "version": 1}', "cc_sidecar_schema_unknown"),
    ],
)
def test_a_write_over_an_unreadable_file_needs_the_flag(tmp_path, data, kind):
    (tmp_path / R.CC_FILE).write_bytes(data)
    with pytest.raises(R.RamInputError) as e:
        _save(tmp_path, [], expected=0)
    assert e.value.kind == kind
    assert (tmp_path / R.CC_FILE).read_bytes() == data
    s = R.save_groups(tmp_path, 0, [_g()], _ok, replace_unreadable=True)
    assert (s.version, len(s.groups)) == (1, 1)


# ── Engine kinds (common_cause._check_groups) ──────────────────────────────


def _unit(name, q=0.01):
    return SimpleNamespace(name=name, q=q, mttr_hours=24.0)


_UNITS = {n: _unit(n) for n in ("a", "b", "c", "d")}
_UNITS["unknown"] = _unit("unknown", q=1.0)


def _G(name="g", kind="gas_supply", members=("a", "b"), beta=0.1):
    return CommonCauseGroup(name, kind, tuple(members), beta)


@pytest.mark.parametrize(
    "groups, kind",
    [
        (
            [_G(name=f"g{i}", members=()) for i in range(cc.MAX_GROUPS + 1)],
            "cc_too_many_groups",
        ),
        (["x"], "cc_body_invalid"),
        ([_G(), _G(members=("c", "d"))], "cc_name_repeated"),
        ([_G(kind="weather")], "cc_kind_unknown"),
        ([_G(beta=1.0)], "cc_beta_out_of_range"),
        ([_G(beta=-0.1)], "cc_beta_out_of_range"),
        ([_G(members=("a",))], "cc_too_few_members"),
        ([_G(members=("a", "a"))], "cc_member_repeated"),
        ([_G(members=("a", "b", "a"))], "cc_member_repeated"),
        ([_G(name="Gas"), _G(name="gas", members=("c", "d"))], "cc_name_repeated"),
        ([_G(members=("a", "refused"))], "cc_member_refused"),
        ([_G(members=("a", "zz"))], "cc_member_not_in_diagram"),
        ([_G(members=("a", "unknown"))], "cc_member_unknown_reliability"),
        ([_G(), _G(name="h", members=("b", "c"))], "cc_member_in_two_groups"),
    ],
)
def test_each_engine_refusal_has_its_literal_kind(groups, kind):
    with pytest.raises(CommonCauseError) as e:
        cc._check_groups(groups, _UNITS, {"refused": "is refused"})
    assert e.value.kind == kind


def test_the_engine_kinds_keep_their_messages():
    with pytest.raises(CommonCauseError, match="needs two or more different elements"):
        cc._check_groups([_G(members=("a",))], _UNITS, {})
    with pytest.raises(CommonCauseError, match="Members: group “g” names “a” twice"):
        cc._check_groups([_G(members=("a", "b", "a"))], _UNITS, {})


# ── Run currency and the fleet ─────────────────────────────────────────────


def test_inputs_changed_after_an_edit_only(tmp_path):
    assert R.inputs_changed(tmp_path, None) is False
    assert R.inputs_changed(None, {R.CC_FILE: ""}) is False
    basis = R.inputs_basis(R.load_groups(tmp_path))
    assert basis == {R.CC_FILE: ""}
    assert R.inputs_changed(tmp_path, basis) is False
    _save(tmp_path, [_g()])
    assert R.inputs_changed(tmp_path, basis) is True
    basis = R.inputs_basis(R.load_groups(tmp_path))
    assert R.inputs_changed(tmp_path, basis) is False
    _save(tmp_path, [_g()], expected=1)  # the same groups: nothing written
    assert R.inputs_changed(tmp_path, basis) is False
    _save(tmp_path, [_g(beta=0.3)], expected=1)
    assert R.inputs_changed(tmp_path, basis) is True


def test_an_unreadable_or_misshapen_file_reads_stale(tmp_path):
    """GK A (55) Q2-2: no run read a file it could not parse, so whatever the
    record holds, such a file reads stale."""
    basis = R.inputs_basis(R.load_groups(tmp_path))
    for data in (b"{not json", json.dumps({"schema": 1, "groups": 3}).encode()):
        (tmp_path / R.CC_FILE).write_bytes(data)
        assert R.inputs_changed(tmp_path, basis) is True
    (tmp_path / R.CC_FILE).unlink()
    (tmp_path / R.CC_FILE).mkdir()
    assert R.inputs_changed(tmp_path, {R.CC_FILE: ""}) is True


def test_study_state_reads_a_run_stale_after_an_edit(tmp_path, monkeypatch):
    from services import dirty_state, study_state

    monkeypatch.setattr(dirty_state, "revision", lambda: 7)
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda r: False)
    rec = {
        "status": "done",
        "network_revision": 7,
        "project_dir": str(tmp_path),
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
        "ram_inputs_basis": R.inputs_basis(R.load_groups(tmp_path)),
    }
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_g()])
    assert study_state.edited_since(rec) is True
    (tmp_path / R.CC_FILE).unlink()
    (tmp_path / R.CC_FILE).mkdir()
    assert study_state.edited_since(rec) is True
    # A record that read no RAM inputs is not judged by them.
    assert study_state.edited_since({**rec, "ram_inputs_basis": None}) is False


def test_a_groups_edit_leaves_every_study_basis_as_it_was(tmp_path, monkeypatch):
    """GK A (55) Q2-4: the groups are a RAM input, not a solve sidecar. The
    ``study_basis`` the EH, front, FMEA-sweep and margin studies record is the
    same whole dict before and after a groups edit, and a marked record that
    read no groups stays current."""
    from services import dirty_state, solve_capture, study_state
    from services.adequacy import front_runner

    assert R.CC_FILE not in solve_capture.sidecars()
    before = front_runner.study_basis(tmp_path)
    monkeypatch.setattr(dirty_state, "revision", lambda: 7)
    marked = {
        "status": "done",
        "network_revision": 7,
        "project_dir": str(tmp_path),
        "sidecar_digests": before,
        "result": {"engine": "margin"},
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
    }
    eh = {
        "status": "done",
        "network_revision": 7,
        "project_dir": str(tmp_path),
        "sidecar_digests": before,
        "study": "eh_study",
        "report": {},
    }
    # A coupling record that disclosed stored groups (1b): the note is not
    # a basis, so an edit leaves it current too (GK A (55) C3).
    noted = {
        **marked,
        "result": {"engine": "coupling"},
        "common_cause_note": "1 common-cause group stored, not modelled here",
    }
    assert [study_state.edited_since(x) for x in (marked, eh, noted)] == [False] * 3
    _save(tmp_path, [_g()])
    assert front_runner.study_basis(tmp_path) == before
    assert front_runner.study_basis_changed(tmp_path, before) is False
    assert [study_state.edited_since(x) for x in (marked, eh, noted)] == [False] * 3


def test_a_run_made_before_the_project_had_a_folder_reads_the_active_one(
    tmp_path, monkeypatch
):
    """GK B (98): an MC run made while the project was unsaved recorded no
    folder; once saved and given groups it reads stale, never current."""
    from services import dirty_state, study_state
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(dirty_state, "revision", lambda: 7)
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda r: False)
    rec = {
        "status": "done",
        "network_revision": 7,
        "project_dir": None,
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
        "ram_inputs_basis": R.inputs_basis(R.StoredGroups(0, ())),
    }
    ctx = PyPSAService.get_active_context()
    monkeypatch.setattr(ctx, "storage_dir", None)
    assert study_state.edited_since(rec) is False
    monkeypatch.setattr(ctx, "storage_dir", str(tmp_path))
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_g()])
    assert study_state.edited_since(rec) is True


@pytest.mark.parametrize("groups_in", ["named", "active"])
def test_a_folderless_record_reads_its_own_contexts_folder(
    tmp_path, monkeypatch, groups_in
):
    """GK B (99): a caller that names the record's context (another project
    than the active one) reads that context's folder for a run made before
    it had one, never the active project's; and the converse."""
    import types

    from services import dirty_state, study_state
    from services.pypsa_service import PyPSAService

    monkeypatch.setattr(dirty_state, "revision", lambda *_: 7)
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda r: False)
    rec = {
        "status": "done",
        "network_revision": 7,
        "project_dir": None,
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
        "ram_inputs_basis": R.inputs_basis(R.StoredGroups(0, ())),
    }
    named_dir, active_dir = tmp_path / "named", tmp_path / "active"
    named_dir.mkdir()
    active_dir.mkdir()
    named = types.SimpleNamespace(storage_dir=str(named_dir))
    monkeypatch.setattr(
        PyPSAService.get_active_context(), "storage_dir", str(active_dir)
    )
    _save(named_dir if groups_in == "named" else active_dir, [_g()])
    # The named context's record follows its own folder only.
    assert study_state.edited_since(rec, revision=7, ctx=named) is (
        groups_in == "named"
    )
    # No context named: the active project's folder, as before.
    assert study_state.edited_since(rec) is (groups_in == "active")


@pytest.mark.parametrize("engine, stale_with_file", [("mc", True), ("copt", False)])
def test_an_mc_record_without_a_basis_reads_stale_once_a_file_exists(
    tmp_path, monkeypatch, engine, stale_with_file
):
    """GK A (55) Q2-1: an MC record from before DC chain 72 (no
    ``ram_inputs_basis``) read no groups. It is unchanged while there is no
    file and stale once there is one; any other record is not judged by them."""
    from services import dirty_state, study_state

    monkeypatch.setattr(dirty_state, "revision", lambda: 7)
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda r: False)
    rec = {
        "status": "done",
        "network_revision": 7,
        "project_dir": str(tmp_path),
        study_state.FRESHNESS_KEY: study_state.FRESHNESS_STUDY_BASIS,
        "result": {"engine": engine},
    }
    assert study_state.edited_since(rec) is False
    _save(tmp_path, [_g()])
    assert study_state.edited_since(rec) is stale_with_file


def _fleet(names):
    import numpy as np

    from services.adequacy import copt, mc

    units = tuple(copt.CoptUnit(n, 10.0, 0.02, mttr_hours=24.0) for n in names)
    return mc.MCInputs(
        units=units,
        residual=np.full(8, 5.0),
        weights=np.ones(8),
        periods=(("ALL", 0, 8),),
    )


def test_no_groups_leaves_the_fleet_as_it_is():
    inputs = _fleet(["genset_1", "genset_2"])
    out, block = R.apply_to_fleet(inputs, ())
    assert out is inputs
    assert block == {"applied": [], "not_in_fleet": [], "summary": ""}


def test_a_member_that_no_longer_exists_refuses_by_name():
    inputs = _fleet(["genset_1", "genset_2"])
    groups = R.parse_groups([_g(members=["genset_1", "genset_9", "feeder_x"])])
    with pytest.raises(CommonCauseError) as e:
        R.apply_to_fleet(inputs, groups, {"feeder_x"})
    assert e.value.kind == "cc_member_not_in_diagram"
    assert "genset_9" in str(e.value) and "feeder_x" not in str(e.value)
    with pytest.raises(CommonCauseError, match="feeder_x"):
        R.apply_to_fleet(inputs, groups, set())


def test_a_fleet_group_is_applied_and_a_feeder_group_named():
    inputs = _fleet(["genset_1", "genset_2", "genset_3"])
    groups = R.parse_groups(
        [
            _g(),
            _g(
                name="board",
                kind="shared_switchgear",
                members=["genset_3", "MV switchgear (dc_mv)"],
            ),
        ]
    )
    out, block = R.apply_to_fleet(inputs, groups, {"MV switchgear (dc_mv)"})
    assert block == {
        "applied": ["gas"],
        "not_in_fleet": ["board"],
        "summary": "1 of 2 common-cause groups modelled",
    }
    want = cc.mc_inputs(inputs, groups[:1])
    assert (out.units, out.common_cause) == (want.units, want.common_cause)
    assert out.units[0].q < inputs.units[0].q
    assert len(out.common_cause) == 1 and out.common_cause[0].members == (0, 1)
    assert out.units[2] == inputs.units[2]


def test_a_fleet_refusal_keeps_its_kind():
    inputs = _fleet(["genset_1", "genset_2"])
    groups = R.parse_groups([_g(beta=1.5)])
    with pytest.raises(CommonCauseError) as e:
        R.apply_to_fleet(inputs, groups)
    assert e.value.kind == "cc_beta_out_of_range"


# ── fmeca and the routes ───────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dc_network():
    from project_templates import eh_templates as T

    n = T.BUILDERS["eh_datacenter"]()
    # The servers alone, as pinned; the template marks its cooling too (``test_critical_load``).
    n.loads["eh_critical"] = False
    return n


def fmeca_shock(name):
    from services.adequacy import fmeca

    return fmeca.shock_name(name)


def _payload(n, groups=()):
    from services.adequacy.fmea_sweep_runner import build_fmeca_payload

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build_fmeca_payload(
            n, SimpleNamespace(voll=VOLL), sweep_record=None, groups=groups
        )


def test_fmeca_without_groups_is_unchanged(dc_network):
    from services.adequacy import rbd
    from tests import _fmeca_master_pin as pin
    from tests._outage_data_before import with_former_outage_data

    n = with_former_outage_data(dc_network)
    body = _payload(n)
    # E4-12: the supply's 0.487 h counted as an hour. That is the only change.
    with pin.one_hour_floor():
        before = _payload(n)
    # Recorded from master 5778188c on this exact call: no groups is master.
    assert pin.digest(before) == pin.MASTER_SHA256
    moved = {
        (r["name"], k)
        for r, was in zip(body["rows"], before["rows"])
        for k in r
        if r[k] != was[k]
    }
    # The euros a year stay, so twice the failures cost half as much each.
    assert moved == {
        ("grid_supply", "occurrence_per_year"),
        ("grid_supply", "severity_eur"),
    }
    assert {**body, "rows": 0} == {**before, "rows": 0}
    assert body["system_availability"] == rbd.availability(rbd.template_rbd(n).root)


def test_fmeca_reads_the_groups(dc_network):
    from services.adequacy import fmeca, rbd

    groups = R.parse_groups([_g(members=["genset_1", "genset_2"], beta=0.2)])
    base, got = _payload(dc_network), _payload(dc_network, groups)
    model = rbd.template_rbd(dc_network)
    assert got["system_availability"] == cc.availability(model.root, groups)
    assert got["system_availability"] != base["system_availability"]
    shock = fmeca.shock_name("gas")
    assert shock in {r["name"] for r in got["rows"]}
    assert shock not in {r["name"] for r in base["rows"]}


def test_fmeca_refuses_a_group_the_network_no_longer_admits(dc_network):
    for members, kind in (
        (["genset_1", "gone"], "cc_member_not_in_diagram"),
        (["genset_1", "rooftop_pv"], "cc_member_refused"),
    ):
        with pytest.raises(CommonCauseError) as e:
            _payload(dc_network, R.parse_groups([_g(members=members)]))
        assert e.value.kind == kind


@pytest.fixture
def ram_dir(tmp_path, monkeypatch):
    import routers.results as rr

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    return tmp_path


def _install(client, install_network, n):
    install_network(n.copy())
    cfg = client.get("/api/simulation/solver_config").json()
    cfg.update(voll=VOLL)
    assert client.put("/api/simulation/solver_config", json=cfg).status_code == 200


def test_routes_round_trip_and_feed_fmeca(client, install_network, dc_network, ram_dir):
    _install(client, install_network, dc_network)
    r = client.get("/api/results/fmeca/common_cause")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["version"], body["groups"], body["saved"]) == (0, [], True)
    assert body["kinds"] == list(cc.KINDS) and body["max_groups"] == cc.MAX_GROUPS
    assert {"name": "genset_1", "why": None} in body["candidates"]
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": 0, "groups": [_g()]},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"version": 1, "groups": [_g()]}
    assert client.get("/api/results/fmeca/common_cause").json()["groups"] == [_g()]
    f = client.get("/api/results/fmeca")
    assert f.status_code == 200
    assert fmeca_shock("gas") in {r["name"] for r in f.json()["rows"]}


def test_put_answers_each_kind(client, install_network, dc_network, ram_dir):
    _install(client, install_network, dc_network)
    url = "/api/results/fmeca/common_cause"
    cases = [
        (
            {"expected_version": 0, "groups": [_g(members=["genset_1", "gone"])]},
            422,
            "cc_member_not_in_diagram",
        ),
        ({"expected_version": 0, "groups": [_g(beta=1)]}, 422, "cc_beta_out_of_range"),
        ({"expected_version": 0, "groups": [_g(kind="x")]}, 422, "cc_kind_unknown"),
        ({"expected_version": 0, "groups": [_g(name="")]}, 422, "cc_name_invalid"),
        ({"expected_version": 3, "groups": []}, 409, "cc_version_changed"),
    ]
    for body, status, kind in cases:
        r = client.put(url, json=body)
        assert r.status_code == status, (kind, r.text)
        assert r.json()["detail"]["error_kind"] == kind
    assert not (ram_dir / R.CC_FILE).exists()
    r = client.put(url, json={"expected_version": 0, "groups": [], "x": 1})
    assert r.status_code == 422


def test_put_refuses_a_network_without_a_diagram(client, install_network, ram_dir):
    import pandas as pd
    import pypsa

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=2, freq="h"))
    n.add("Bus", "b")
    install_network(n)
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": 0, "groups": [_g()]},
    )
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "cc_no_diagram"
    g = client.get("/api/results/fmeca/common_cause")
    assert (g.status_code, g.json()["detail"]["error_kind"]) == (422, "cc_no_diagram")


@pytest.mark.parametrize(
    "data, status, kind",
    [
        (b"{oops", 422, "cc_sidecar_unreadable"),
        (
            b'{"schema": 0, "version": 1, "groups": []}',
            409,
            "cc_sidecar_schema_unknown",
        ),
    ],
)
def test_a_bad_file_is_its_kind_on_every_read_never_500(
    client, install_network, dc_network, ram_dir, data, status, kind
):
    _install(client, install_network, dc_network)
    (ram_dir / R.CC_FILE).write_bytes(data)
    for url in (
        "/api/results/fmeca/common_cause",
        "/api/results/fmeca",
        "/api/results/fmeca.xlsx",
    ):
        r = client.get(url)
        assert r.status_code == status, (url, r.text)
        assert r.json()["detail"]["error_kind"] == kind
    r = client.put(
        "/api/results/fmeca/common_cause", json={"expected_version": 0, "groups": []}
    )
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (status, kind)
    assert (ram_dir / R.CC_FILE).read_bytes() == data
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": 0, "groups": [], "replace_unreadable": True},
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/results/fmeca").status_code == 200


def test_fmeca_route_names_a_group_the_network_no_longer_admits(
    client, install_network, dc_network, ram_dir
):
    _install(client, install_network, dc_network)
    _save(ram_dir, [_g(members=["genset_1", "gone"])])
    r = client.get("/api/results/fmeca")
    assert r.status_code == 422
    assert r.json()["detail"]["error_kind"] == "cc_member_not_in_diagram"
    # The editor still opens, so the user can fix it.
    assert client.get("/api/results/fmeca/common_cause").status_code == 200


def test_put_without_a_project_folder_is_409(
    client, install_network, dc_network, monkeypatch
):
    import routers.results as rr

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: None)
    _install(client, install_network, dc_network)
    r = client.put(
        "/api/results/fmeca/common_cause", json={"expected_version": 0, "groups": []}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["error_kind"] == "cc_no_project_folder"
    g = client.get("/api/results/fmeca/common_cause").json()
    assert (g["saved"], g["version"], g["groups"]) == (False, 0, [])


def test_a_viewer_cannot_write_the_groups(world, as_user):
    """GK B (98): a viewer of the open project is refused by the role gate
    and nothing is written. No other-org case: the route acts on the
    caller's own active project, never on a named one."""
    from services.project_write_gate import KIND

    viewer = as_user(world["viewer"])
    assert viewer.post(f"/api/projects/{world['project']}/activate").status_code == 200
    r = viewer.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": 0, "groups": [_g()]},
    )
    assert r.status_code == 403 and r.json()["detail"]["error_kind"] == KIND, r.text
    assert not (world["path"] / R.CC_FILE).exists()


def test_a_non_holder_cannot_write_the_groups(
    _auth_db, seeded_identity, foreign_locked_project, tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    import main
    import routers.results as rr
    from tests.conftest import attach_session

    monkeypatch.setattr(rr, "_ram_project_dir", lambda: tmp_path)
    _engine, session_local = _auth_db
    with TestClient(main.app) as c:
        client = attach_session(c, session_local, seeded_identity["user_id"])
        r = client.put(
            "/api/results/fmeca/common_cause",
            json={"expected_version": 0, "groups": []},
        )
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "project_locked"
    assert not (tmp_path / R.CC_FILE).exists()


from tests.test_results_study_foreign_lock import foreign_locked_project  # noqa: E402,F401
from tests.test_viewer_role_gate import as_user, baseline, world  # noqa: E402,F401


# ── The fleet MC run ──────────────────────────────────────────────────────


def test_an_mc_run_reads_the_groups_and_reads_stale_after_an_edit(
    client, install_network, session_ctx
):
    import pathlib

    from tests.test_adequacy_mc_endpoint import COV, DRAWS, SEED, _network, _poll

    install_network(_network())
    r = client.post(
        "/api/projects/ram-inputs-mc", params={"force": True, "rebind": True}
    )
    assert r.status_code == 200, r.text
    d = pathlib.Path(session_ctx(client).storage_dir)

    def run():
        r = client.post(
            "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
        )
        assert r.status_code == 200, r.text
        body = _poll(client)
        assert body["status"] == "done", body
        return body

    base = run()
    assert base["result"]["common_cause"] == {
        "applied": [],
        "not_in_fleet": [],
        "summary": "",
    }
    # No groups file. By hand: short while either unit of 60 MW is out, (1 - 0.9^2) x 24 h, and by
    # (0.18 x 40 + 0.01 x 100) MW x 24 h.
    alone = base["result"]["metrics"]
    assert alone["lole_hours"] == pytest.approx(4.56, rel=0.15)
    assert alone["eue_mwh"] == pytest.approx(196.8, rel=0.15)
    assert "common_cause_modelled" not in (base["result"]["goal"] or {})
    assert base["edited_since_study"] is False
    _save(d, [_g(members=["g1", "g2"], beta=0.3)])
    # A run made before the first save reads stale (no file → a file).
    assert client.get("/api/results/mc").json()["edited_since_study"] is True
    body = run()
    res = body["result"]
    assert res["common_cause"] == {
        "applied": ["gas"],
        "not_in_fleet": [],
        "summary": "1 of 1 common-cause groups modelled",
    }
    assert res["metrics"]["lole_hours"] != base["result"]["metrics"]["lole_hours"]
    assert body["edited_since_study"] is False
    # Q2-3: an identical save writes nothing, so the run stays current.
    assert _save(d, [_g(members=["g1", "g2"], beta=0.3)], expected=1).version == 1
    assert client.get("/api/results/mc").json()["edited_since_study"] is False
    _save(d, [], expected=1)
    assert client.get("/api/results/mc").json()["edited_since_study"] is True
    body = run()
    assert body["result"]["metrics"]["lole_hours"] == alone["lole_hours"]
    assert body["edited_since_study"] is False
    # A renamed member refuses the run by name.
    _save(d, [_g(members=["g1", "g9"])], expected=2)
    r = client.post(
        "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "cc_member_not_in_diagram"
    assert "g9" in r.json()["detail"]["message"]


def test_an_mc_run_refuses_an_unreadable_groups_file(
    client, install_network, session_ctx
):
    import pathlib

    from tests.test_adequacy_mc_endpoint import COV, DRAWS, SEED, _network

    install_network(_network())
    r = client.post(
        "/api/projects/ram-inputs-bad", params={"force": True, "rebind": True}
    )
    assert r.status_code == 200, r.text
    d = pathlib.Path(session_ctx(client).storage_dir)
    (d / R.CC_FILE).write_bytes(b"{oops")
    r = client.post(
        "/api/results/mc", json={"draws": DRAWS, "seed": SEED, "cov_target": COV}
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "cc_sidecar_unreadable"


# ── Carried with the project ───────────────────────────────────────────────


def test_the_groups_are_registered_on_purpose():
    from services import project_contents as PC

    entry = next(e for e in PC.TABLE if e.path == R.CC_FILE)
    assert entry.carried_by == frozenset({PC.BUNDLE, PC.SAVE_AS, PC.FORK, PC.SNAPSHOT})
    assert R.LOCK_FILE in PC.NOT_CARRIED


def test_the_groups_survive_a_bundle_round_trip(
    client, api_project, project_storage_dir
):
    import io
    import zipfile

    name = api_project("cc-bundle")
    _save(project_storage_dir(name), [_g()])
    raw = (project_storage_dir(name) / R.CC_FILE).read_bytes()
    r = client.get(f"/api/projects/{name}/bundle")
    assert r.status_code == 200
    assert R.CC_FILE in zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    r = client.post(
        "/api/projects/import_bundle?name=cc-bundle-in",
        files={"file": ("b.pypsaproj.zip", r.content, "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    dest = project_storage_dir("cc-bundle-in")
    assert (dest / R.CC_FILE).read_bytes() == raw
    assert R.load_groups(dest).groups == R.parse_groups([_g()])


def test_the_groups_survive_a_save_as(client, api_project, project_storage_dir):
    name = api_project("cc-save")
    _save(project_storage_dir(name), [_g()])
    raw = (project_storage_dir(name) / R.CC_FILE).read_bytes()
    r = client.post(
        "/api/projects/cc-save-copy", params={"force": True, "rebind": True}
    )
    assert r.status_code == 200, r.text
    assert (project_storage_dir("cc-save-copy") / R.CC_FILE).read_bytes() == raw


def test_the_groups_survive_a_scenario_fork(client, api_project, project_storage_dir):
    name = api_project("cc-fork")
    _save(project_storage_dir(name), [_g()])
    raw = (project_storage_dir(name) / R.CC_FILE).read_bytes()
    r = client.post(f"/api/projects/{name}/scenarios", json={"name": "cc-fork-child"})
    assert r.status_code in (200, 201), r.text
    child = project_storage_dir("cc-fork-child")
    assert (child / R.CC_FILE).read_bytes() == raw
    assert R.load_groups(child).groups == R.parse_groups([_g()])


def test_a_snapshot_restore_brings_the_groups_back(
    client, api_project, project_storage_dir
):
    name = api_project("cc-snap")
    d = project_storage_dir(name)
    _save(d, [_g()])
    raw = (d / R.CC_FILE).read_bytes()
    r = client.post(f"/api/projects/{name}/snapshots", json={"label": "v1"})
    assert r.status_code == 200, r.text
    snap = r.json()["id"]
    _save(d, [_g(beta=0.2)], expected=1)
    assert (d / R.CC_FILE).read_bytes() != raw
    r = client.post(f"/api/projects/{name}/snapshots/{snap}/restore")
    assert r.status_code == 200, r.text
    assert (d / R.CC_FILE).read_bytes() == raw
    assert R.load_groups(d).version == 1


def test_a_template_build_carries_no_groups(tmp_path):
    from project_templates import eh_templates as T

    for tid in T.TEMPLATE_META:
        out = tmp_path / tid
        out.mkdir()
        T.write_sidecars(out, tid)
        assert not (out / R.CC_FILE).exists(), tid


def test_get_names_members_the_network_lost(
    client, install_network, dc_network, ram_dir
):
    n = dc_network.copy()
    _install(client, install_network, n)
    _save(ram_dir, [_g(members=["genset_1", "genset_2"])])
    assert client.get("/api/results/fmeca/common_cause").json()["unknown_members"] == {}
    n2 = dc_network.copy()
    n2.generators.rename(index={"genset_2": "genset_2b"}, inplace=True)
    _install(client, install_network, n2)
    body = client.get("/api/results/fmeca/common_cause").json()
    assert body["unknown_members"] == {"gas": ["genset_2"]}
    r = client.get("/api/results/fmeca")
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "cc_member_not_in_diagram",
    )
    assert "genset_2" in r.json()["detail"]["message"]


@pytest.mark.parametrize("repair", ["rename", "delete"])
def test_a_put_repairs_a_group_the_network_outgrew(
    client, install_network, dc_network, ram_dir, repair
):
    """GK B (99): the legacy repair path. A member renamed in the network
    refuses the FMECA; a PUT against the version GET returned, naming the
    new member or deleting the group, lets the FMECA run again."""
    _install(client, install_network, dc_network.copy())
    _save(ram_dir, [_g(members=["genset_1", "genset_2"])])
    n2 = dc_network.copy()
    n2.generators.rename(index={"genset_2": "genset_2b"}, inplace=True)
    _install(client, install_network, n2)
    assert client.get("/api/results/fmeca").status_code == 422
    got = client.get("/api/results/fmeca/common_cause").json()
    groups = [] if repair == "delete" else [_g(members=["genset_1", "genset_2b"])]
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": got["version"], "groups": groups},
    )
    assert r.status_code == 200, r.text
    assert client.get("/api/results/fmeca/common_cause").json()["unknown_members"] == {}
    assert client.get("/api/results/fmeca").status_code == 200


def test_the_routes_are_409_while_a_gated_write_runs(
    client, install_network, dc_network, ram_dir, monkeypatch
):
    from services import network_read

    _install(client, install_network, dc_network)

    def busy(ctx, fn):
        raise network_read.NetworkBusy()

    monkeypatch.setattr(network_read, "ctx_read", busy)
    r = client.get("/api/results/fmeca/common_cause")
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    r = client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": 0, "groups": [_g()]},
    )
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (409, "network_busy")
    assert not (ram_dir / R.CC_FILE).exists()


def test_the_elcc_key_hashes_the_events_only_when_there_are_any():
    from services.adequacy import elcc as E

    kw = dict(draws=8, seed=0, cov_target=1.0, max_draws=64, batch=8)
    inputs = _fleet(["a", "b", "c", "d"])
    # Recorded from master 5778188c on this exact call: no groups is master.
    assert E.baseline_key(inputs, **kw) == BASELINE_KEY_NO_GROUPS
    ab = cc.mc_inputs(inputs, [_G(members=("a", "b"))])
    cd = cc.mc_inputs(inputs, [_G(members=("c", "d"))])
    keys = {E.baseline_key(x, **kw) for x in (inputs, ab, cd)}
    assert len(keys) == 3
    # The members' scaled rates are the same; only the events differ.
    renamed = cc.mc_inputs(inputs, [_G(name="other", members=("a", "b"))])
    assert E.baseline_key(renamed, **kw) != E.baseline_key(ab, **kw)
    # GK A (55) E1: the same event (name, q, repair time) on other members,
    # with every unit rate unchanged, is another key.
    import dataclasses

    (event,) = ab.common_cause
    moved = dataclasses.replace(
        ab, common_cause=(dataclasses.replace(event, members=("c", "d")),)
    )
    assert E.baseline_key(moved, **kw) != E.baseline_key(ab, **kw)


def test_the_workbook_reads_the_groups_and_names_a_refusal(
    dc_network, tmp_path, monkeypatch
):
    import contextlib

    from services.results_workbook import views_adequacy as V

    run = SimpleNamespace(
        network=dc_network,
        cfg=SimpleNamespace(voll=VOLL),
        context=SimpleNamespace(storage_dir=tmp_path),
    )
    lock = contextlib.nullcontext
    table, note = V._fmeca(run, {}, lock)
    base_rows = len(table.frame)
    _save(tmp_path, [_g()])
    table, note = V._fmeca(run, {}, lock)
    assert len(table.frame) == base_rows + 1  # the group's shock row
    _save(tmp_path, [_g(members=["genset_1", "gone"])], expected=1)
    table, note = V._fmeca(run, {}, lock)
    assert table is None
    assert note.startswith("FMECA: not shown, the common-cause groups are refused (")
    assert "gone" in note


def test_the_goal_block_says_how_many_groups_were_modelled():
    from services.adequacy.mc_loop_runner import _with_common_cause

    goal = {"target_lole_h": 1.0, "verdict": "meets"}
    block = {
        "applied": ["a"],
        "not_in_fleet": ["b"],
        "summary": "1 of 2 common-cause groups modelled",
    }
    assert _with_common_cause(goal, block) == {
        **goal,
        "common_cause_modelled": "1 of 2 common-cause groups modelled",
    }
    assert _with_common_cause(goal, {**block, "summary": ""}) is goal
    assert _with_common_cause(None, block) is None


# ── Stored, not modelled here (PR 1b, GK A (54) item 6) ────────────────────


def test_the_note_counts_the_stored_groups_and_is_none_without_them(tmp_path):
    assert R.not_modelled_note(None) is None
    assert R.not_modelled_note(tmp_path) is None
    (tmp_path / R.CC_FILE).write_text(
        json.dumps({"schema": R.SCHEMA, "version": 1, "groups": []})
    )
    assert R.not_modelled_note(tmp_path) is None
    (tmp_path / R.CC_FILE).unlink()
    _save(tmp_path, [_g()])
    assert R.not_modelled_note(tmp_path) == (
        "1 common-cause group stored, not modelled here"
    )
    _save(tmp_path, [_g(), _g("cool", "shared_cooling", ["genset_3", "genset_4"])], 1)
    assert R.not_modelled_note(tmp_path) == (
        "2 common-cause groups stored, not modelled here"
    )


@pytest.mark.parametrize("body", [b"{", json.dumps({"schema": 99}).encode()])
def test_an_unreadable_file_is_disclosed_never_dropped(tmp_path, body):
    (tmp_path / R.CC_FILE).write_bytes(body)
    assert R.not_modelled_note(tmp_path) == (
        "common-cause groups stored, not modelled here "
        "(the saved groups cannot be read)"
    )


def test_copt_names_stored_groups_in_its_assumptions(
    client, install_network, dc_network, ram_dir
):
    from services.adequacy.run_assumptions import common_cause_row

    _install(client, install_network, dc_network)
    before = client.get("/api/results/copt")
    assert before.status_code == 200, before.text
    assert before.json()["assumptions"] == []
    _save(ram_dir, [_g()])
    after = client.get("/api/results/copt")
    assert after.status_code == 200, after.text
    a, b = after.json(), before.json()
    assert a.pop("assumptions") == [
        common_cause_row("1 common-cause group stored, not modelled here")
    ]
    b.pop("assumptions")
    assert a == b


# ── 1b: every refusal on the PUT path keeps its own kind (GK B (99)) ───────


def _put(client, groups, expected=0):
    return client.put(
        "/api/results/fmeca/common_cause",
        json={"expected_version": expected, "groups": groups},
    )


def test_a_diagram_the_engine_refuses_is_422_cc_diagram_invalid(
    client, install_network, dc_network, ram_dir, monkeypatch
):
    """A plain ValueError out of split_tree (its own diagram checks, after
    template_rbd built the diagram) is its own kind, never a 500."""
    _install(client, install_network, dc_network)

    def bad(_b):
        raise ValueError("component x: unavailability 2 must be in [0, 1]")

    monkeypatch.setattr(cc, "diagram_root", bad)
    r = _put(client, [_g()])
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["error_kind"] == "cc_diagram_invalid"
    assert not (ram_dir / R.CC_FILE).exists()


def test_the_put_names_a_linked_lock(
    client, install_network, dc_network, ram_dir, tmp_path_factory
):
    _install(client, install_network, dc_network)
    (ram_dir / R.LOCK_FILE).symlink_to(tmp_path_factory.mktemp("away") / "lock")
    r = _put(client, [_g()])
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "cc_lock_unsafe"
    assert not (ram_dir / R.CC_FILE).exists()


def test_a_stored_file_with_names_equal_but_for_case_reads_and_is_refused_by_name(
    client, install_network, dc_network, ram_dir
):
    """A file written before names were compared ignoring case still reads,
    the FMECA refuses it by kind (never a 500), and saving it again is
    refused, never merged."""
    _install(client, install_network, dc_network)
    groups = [_g("Gas"), _g("gas", members=["genset_3", "genset_4"])]
    body = json.dumps({"schema": R.SCHEMA, "version": 1, "groups": groups})
    (ram_dir / R.CC_FILE).write_text(body)
    g = client.get("/api/results/fmeca/common_cause")
    assert g.status_code == 200, g.text
    assert [x["name"] for x in g.json()["groups"]] == ["Gas", "gas"]
    f = client.get("/api/results/fmeca")
    assert (f.status_code, f.json()["detail"]["error_kind"]) == (
        422,
        "cc_name_repeated",
    )
    r = _put(client, groups, expected=1)
    assert (r.status_code, r.json()["detail"]["error_kind"]) == (
        422,
        "cc_name_repeated",
    )
    assert (ram_dir / R.CC_FILE).read_text() == body


@pytest.mark.parametrize("repair", ["rename", "drop"])
def test_a_put_repairs_a_stored_file_with_names_equal_but_for_case(
    client, install_network, dc_network, ram_dir, repair
):
    """GK B (99): the legacy repair path for a case-fold duplicate. Renaming
    "gas" to "Gas 2", or dropping it, against the version GET returned,
    saves, and the FMECA runs again."""
    _install(client, install_network, dc_network)
    groups = [_g("Gas"), _g("gas", members=["genset_3", "genset_4"])]
    (ram_dir / R.CC_FILE).write_text(
        json.dumps({"schema": R.SCHEMA, "version": 1, "groups": groups})
    )
    assert client.get("/api/results/fmeca").status_code == 422
    version = client.get("/api/results/fmeca/common_cause").json()["version"]
    fixed = [groups[0]] + (
        [{**groups[1], "name": "Gas 2"}] if repair == "rename" else []
    )
    r = _put(client, fixed, expected=version)
    assert r.status_code == 200, r.text
    assert [
        x["name"]
        for x in client.get("/api/results/fmeca/common_cause").json()["groups"]
    ] == [x["name"] for x in fixed]
    assert client.get("/api/results/fmeca").status_code == 200


#: Every module that makes a LOLE-vs-goal verdict, and how it treats stored
#: common-cause groups and maintenance windows (GK A (55) C1; DC 72 2b). A
#: new caller fails the guard below until it is classified here and given
#: its disclosure.
VERDICT_MAKERS = {
    # The adequacy MC applies both: "k of g groups modelled", "k of w
    # maintenance windows modelled".
    ("services/adequacy/mc_loop_runner.py", "site_shortfall.draw"): "models them",
    # Coupling and margin loop iterates apply both too (E4-22): the warning
    # says how many.
    ("services/adequacy/coupling.py", "lole_verdict"): "models them",
    (
        "services/adequacy/coupling_loop_runner.py",
        "site_shortfall.draw",
    ): "models them",
    (
        "services/adequacy/margin_loop_runner.py",
        "site_shortfall.draw",
    ): "models them",
    # EH certification: the payload's notes and the report notes.
    ("services/adequacy/eh_study.py", "site_shortfall.draw"): "certification note",
    ("services/adequacy/eh_study.py", "bounded_verdict"): "certification note",
    # E4-13: the one simulation behind the four above.
    ("services/adequacy/site_shortfall.py", "draw_plan"): "its callers' notes",
    ("services/adequacy/site_shortfall.py", "bounded_verdict"): "its callers' notes",
}


def test_every_lole_verdict_maker_is_classified():
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[1]
    names = {name for _f, name in VERDICT_MAKERS}
    found = set()
    for top in ("services", "routers", "harness"):
        for path in (root / top).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    f = node.func
                    name = getattr(f, "id", None) or getattr(f, "attr", None)
                    if name == "draw":  # by its module, not a random generator's
                        name = f"{getattr(getattr(f, 'value', None), 'id', '')}.draw"
                    if name in names:
                        found.add((path.relative_to(root).as_posix(), name))
    assert found == set(VERDICT_MAKERS)
