"""The assistant's copy of a model-import preview (project-io 05 S3; GK B plan GO R1-R5).

The store unit: path and key safety, no existence oracle, unreadable is its own
refusal, a failed write never fails the caller, TTL, the per-user cap and the
cross-process lock.
"""

from __future__ import annotations

import json
import logging
import multiprocessing
from pathlib import Path

import pytest

from services import model_import_previews as store

A = "a" * 64
B = "b" * 64
USER = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"
T0 = 1_000_000.0


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "root", lambda: tmp_path / "previews")
    return tmp_path / "previews"


def _preview(sha=A, **extra):
    return {"sha256": sha, "unmapped": [], "assumed": [], **extra}


def _sha(i: int) -> str:
    return f"{i:064x}"


# R1: the sha is checked before any path is built; user id is the session's.
@pytest.mark.parametrize(
    "bad", ["../" + "a" * 61, "A" * 64, "a" * 63, "a" * 65, "a" * 63 + "/", "", None, 7]
)
def test_malformed_sha_is_unknown_and_reads_no_file(root, monkeypatch, bad):
    reads = []
    monkeypatch.setattr(Path, "read_bytes", lambda self: reads.append(self) or b"")
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, bad, now=T0)
    assert reads == []


def test_malformed_sha_is_never_saved(root):
    store.save(USER, _preview(sha="../" + "a" * 61), now=T0)
    store.save(USER, _preview(sha="A" * 64), now=T0)
    assert not root.exists() or not any(root.rglob("*.json"))


@pytest.mark.parametrize("bad_user", ["..", "../x", "a/b", "", "x" * 65])
def test_a_user_id_that_is_not_an_id_builds_no_path(root, bad_user):
    store.save(bad_user, _preview(), now=T0)
    assert not root.exists() or not any(root.rglob("*.json"))
    with pytest.raises(store.PreviewUnknown):
        store.load(bad_user, A, now=T0)


def test_round_trip_and_digest_of_the_stored_bytes(root):
    store.save(USER, _preview(warnings=["w"]), now=T0)
    preview, digest = store.load(USER, A, now=T0 + 1)
    assert preview == _preview(warnings=["w"])
    import hashlib

    assert (
        digest == hashlib.sha256((root / USER / f"{A}.json").read_bytes()).hexdigest()
    )


# R4: a re-preview of the same sha with other content changes the digest.
def test_overwrite_changes_the_digest(root):
    store.save(USER, _preview(warnings=["one"]), now=T0)
    _, first = store.load(USER, A, now=T0)
    store.save(USER, _preview(warnings=["two"]), now=T0)
    preview, second = store.load(USER, A, now=T0)
    assert preview["warnings"] == ["two"] and first != second


# R2: another user's, an expired and a never-made preview are one refusal.
def test_no_existence_oracle(root):
    store.save(USER, _preview(), now=T0)
    for user, sha, now in (
        (OTHER, A, T0),
        (USER, A, T0 + store.TTL_SECONDS + 1),
        (USER, B, T0),
    ):
        with pytest.raises(store.PreviewUnknown) as err:
            store.load(user, sha, now=now)
        assert type(err.value) is store.PreviewUnknown


def test_ttl_edge(root):
    store.save(USER, _preview(), now=T0)
    store.load(USER, A, now=T0 + store.TTL_SECONDS)
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, A, now=T0 + store.TTL_SECONDS + 0.5)


# R3: only FileNotFoundError is unknown; each unreadable class is its own refusal.
@pytest.mark.parametrize(
    "raw",
    [
        b"{not json",
        b"\xff\xfe",
        b"[]",
        json.dumps({"saved_at": T0}).encode(),
        json.dumps({"saved_at": T0, "preview": []}).encode(),
        json.dumps({"saved_at": T0, "preview": _preview(sha=B)}).encode(),
        json.dumps({"saved_at": "soon", "preview": _preview()}).encode(),
        json.dumps({"saved_at": True, "preview": _preview()}).encode(),
        b'{"saved_at": NaN, "preview": {"sha256": "' + A.encode() + b'"}}',
        b'{"saved_at": Infinity, "preview": {"sha256": "' + A.encode() + b'"}}',
        json.dumps({"preview": _preview()}).encode(),
        b'{"saved_at": 1'
        + b"0" * 400
        + b', "preview": {"sha256": "'
        + A.encode()
        + b'"}}',
        b"[" * 200_000 + b"]" * 200_000,
    ],
    ids=[
        "corrupt",
        "not-utf8",
        "not-object",
        "no-preview",
        "preview-not-object",
        "other-sha",
        "stamp-text",
        "stamp-bool",
        "stamp-nan",
        "stamp-inf",
        "no-stamp",
        "stamp-huge-int",
        "nested-too-deep",
    ],
)
def test_unreadable_entry_is_its_own_refusal(root, caplog, raw):
    (root / USER).mkdir(parents=True)
    (root / USER / f"{A}.json").write_bytes(raw)
    with caplog.at_level(logging.WARNING), pytest.raises(store.PreviewUnreadable):
        store.load(USER, A, now=T0)
    assert any(r.exc_info for r in caplog.records)


def test_an_os_error_other_than_absent_is_unreadable(root, monkeypatch, caplog):
    store.save(USER, _preview(), now=T0)

    def denied(self):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", denied)
    with caplog.at_level(logging.WARNING), pytest.raises(store.PreviewUnreadable):
        store.load(USER, A, now=T0)
    assert any(r.exc_info for r in caplog.records)


# R5: a failed write is logged and never raised.
def test_a_failed_write_never_raises(root, monkeypatch, caplog):
    def full(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store.tempfile, "mkstemp", full)
    with caplog.at_level(logging.WARNING):
        store.save(USER, _preview(), now=T0)
    assert any(r.exc_info for r in caplog.records)
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, A, now=T0)
    assert not list((root / USER).glob(".tmp-*"))


def test_cap_drops_the_oldest_on_a_real_ninth_write(root):
    for i in range(store.MAX_PER_USER + 1):
        store.save(USER, _preview(sha=_sha(i)), now=T0 + i)
    kept = sorted(p.stem for p in (root / USER).glob("*.json"))
    assert kept == sorted(_sha(i) for i in range(1, store.MAX_PER_USER + 1))
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, _sha(0), now=T0 + 9)


def test_cap_is_per_user(root):
    for i in range(store.MAX_PER_USER):
        store.save(USER, _preview(sha=_sha(i)), now=T0 + i)
    store.save(OTHER, _preview(sha=_sha(99)), now=T0 + 10)
    assert len(list((root / USER).glob("*.json"))) == store.MAX_PER_USER


def test_a_write_drops_expired_entries(root):
    store.save(USER, _preview(sha=_sha(1)), now=T0)
    store.save(USER, _preview(sha=_sha(2)), now=T0 + store.TTL_SECONDS + 1)
    assert [p.stem for p in (root / USER).glob("*.json")] == [_sha(2)]


# GK B R3 on #2664: clear_stale runs on every user's preview and import, so one
# poisoned entry or folder must never raise, and other users' entries still clear.
POISON = {
    "huge": b'{"saved_at": 1' + b"0" * 400 + b', "preview": {}}',
    "nested": b"[" * 200_000 + b"]" * 200_000,
}


def test_poisoned_entries_never_break_clear_stale_or_a_save(root):
    (root / USER).mkdir(parents=True)
    for name, raw in POISON.items():
        (root / USER / f"{name}.json").write_bytes(raw)
    store.save(OTHER, _preview(sha=_sha(1)), now=T0)
    store.clear_stale(now=T0 + store.TTL_SECONDS + 1)
    assert not list((root / OTHER).glob("*.json"))
    store.save(USER, _preview(sha=_sha(2)), now=T0)
    assert store.load(USER, _sha(2), now=T0)[0]["sha256"] == _sha(2)


def test_clear_stale_logs_any_failure_per_folder_and_goes_on(root, monkeypatch, caplog):
    store.save(USER, _preview(sha=_sha(1)), now=T0)
    store.save(OTHER, _preview(sha=_sha(2)), now=T0)
    real, seen = store._prune, []

    def prune(folder, now, keep):
        seen.append(folder.name)
        if folder.name == USER:
            raise RuntimeError("not an OSError")
        real(folder, now, keep)

    monkeypatch.setattr(store, "_prune", prune)
    with caplog.at_level(logging.WARNING):
        store.clear_stale(now=T0 + store.TTL_SECONDS + 1)
    assert sorted(seen) == sorted([USER, OTHER])
    assert not list((root / OTHER).glob("*.json"))
    assert any(r.exc_info and USER in r.getMessage() for r in caplog.records)


def test_clear_stale_logs_an_unlistable_root(root, monkeypatch, caplog):
    def boom():
        raise RuntimeError("store root gone")

    monkeypatch.setattr(store, "root", boom)
    with caplog.at_level(logging.WARNING):
        store.clear_stale(now=T0)
    assert any(r.exc_info for r in caplog.records)


def test_clear_stale_drops_expired_entries_of_every_user(root):
    store.save(USER, _preview(sha=_sha(1)), now=T0)
    store.save(OTHER, _preview(sha=_sha(2)), now=T0 + 100)
    store.clear_stale(now=T0 + store.TTL_SECONDS + 50)
    assert not list((root / USER).glob("*.json"))
    assert [p.stem for p in (root / OTHER).glob("*.json")] == [_sha(2)]


def test_clear_stale_staging_calls_the_preview_sweep(monkeypatch, tmp_path):
    from services import model_import_service as svc

    calls = []
    monkeypatch.setattr(svc, "staging_root", lambda: tmp_path)
    monkeypatch.setattr(store, "clear_stale", lambda *a, **k: calls.append(1))
    svc.clear_stale_staging()
    assert calls == [1]


def test_the_cap_holds_the_cross_process_lock(root, monkeypatch):
    held = []
    real = store._prune

    def spy(folder, now, keep):
        from harness.durable import file_lock

        # Under the writer's lock a second taker times out.
        with pytest.raises(TimeoutError):
            with file_lock(str(folder / store.LOCK_FILE), timeout=0.05):
                pass
        held.append(1)
        real(folder, now, keep)

    monkeypatch.setattr(store, "_prune", spy)
    store.save(USER, _preview(), now=T0)
    assert held == [1]


def _writer(root_dir: str, start: int, n: int) -> None:
    from services import model_import_previews as s

    s.root = lambda: Path(root_dir)
    for i in range(start, start + n):
        s.save(USER, {"sha256": f"{i:064x}"}, now=T0 + i)


def test_two_writer_processes_keep_the_cap(root):
    ctx = multiprocessing.get_context("spawn")
    procs = [
        ctx.Process(target=_writer, args=(str(root), k * 20, 20)) for k in range(2)
    ]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
        assert p.exitcode == 0
    assert len(list((root / USER).glob("*.json"))) == store.MAX_PER_USER
    assert not list((root / USER).glob(".tmp-*"))


def test_a_future_stamp_beyond_the_ttl_is_unknown_and_pruned(root):
    store.save(USER, _preview(sha=_sha(1)), now=T0 + store.TTL_SECONDS + 1)
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, _sha(1), now=T0)
    store.clear_stale(now=T0)
    assert not list((root / USER).glob("*.json"))


# The TTL is thirty minutes, as a number: neither a half nor a double of it.
def test_a_preview_lives_thirty_minutes(root):
    store.save(USER, _preview(), now=T0)
    store.load(USER, A, now=T0 + 29 * 60 + 59)
    store.load(USER, A, now=T0 - (29 * 60 + 59))
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, A, now=T0 + 30 * 60 + 1)


# R5: a write that fails after the temporary file exists drops it and is logged.
def test_a_failed_replace_drops_the_temporary_file_and_is_logged(
    root, monkeypatch, caplog
):
    def refused(*a, **k):
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(store.os, "replace", refused)
    with caplog.at_level(logging.WARNING, logger=store.log.name):
        store.save(USER, _preview(), now=T0)
    [record] = [
        r
        for r in caplog.records
        if r.getMessage() == "model-import preview not kept for the assistant"
    ]
    assert record.exc_info and isinstance(record.exc_info[1], OSError)
    assert not list((root / USER).glob(".tmp-*"))
    with pytest.raises(store.PreviewUnknown):
        store.load(USER, A, now=T0)


def test_view_keeps_scalars_and_a_string_of_exactly_max_text():
    edge = "x" * store.MAX_TEXT
    got = store.view(
        {
            "sha256": A,
            "assumed": [
                {"asset": edge, "parameter": "p", "value": 12.5, "why": None},
                {"asset": "y" * (store.MAX_TEXT + 1), "value": True},
                {"asset": {"b": 1, "a": [2]}, "value": 3},
            ],
        }
    )
    assert got["rows"] == [
        {
            "row_id": "assumed-1",
            "section": "assumed",
            "asset": edge,
            "parameter": "p",
            "value": 12.5,
            "why": None,
        },
        {
            "row_id": "assumed-2",
            "section": "assumed",
            "asset": "y" * (store.MAX_TEXT - 1) + "…",
            "parameter": None,
            "value": True,
            "why": None,
        },
        {
            "row_id": "assumed-3",
            "section": "assumed",
            "asset": '{"a": [2], "b": 1}',
            "parameter": None,
            "value": 3,
            "why": None,
        },
    ]


def test_a_warning_row_is_its_text_only():
    got = store.view({"sha256": A, "warnings": ["w one", 7, None]})
    assert got["rows"] == [
        {"row_id": "warning-1", "section": "warning", "text": "w one"},
        {"row_id": "warning-2", "section": "warning", "text": 7},
        {"row_id": "warning-3", "section": "warning", "text": None},
    ]


def test_view_lists_eight_files_and_counts_them_all():
    names = [f"f{i}.raw" for i in range(11)]
    got = store.view({"sha256": A, "files": names, "format_label": "PSS/E"})
    assert got["files"] == names[:8]
    assert got["files_total"] == 11
    assert got["format_label"] == "PSS/E"
    empty = store.view({"sha256": A})
    assert empty["files"] == [] and empty["files_total"] == 0


def test_exactly_max_rows_is_not_truncated():
    got = store.view(
        {"sha256": A, "warnings": [f"w{i}" for i in range(store.MAX_ROWS)]}
    )
    assert len(got["rows"]) == got["rows_total"] == store.MAX_ROWS
    assert got["truncated"] is False
