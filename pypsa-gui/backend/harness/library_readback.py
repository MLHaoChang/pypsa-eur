"""Read-back for the two tools outside the network (AA 42, slice 2c).

`import_library_series` stores an uploaded file as a Library series of the
acting user's organization; `set_active_profile` writes the instance-wide
active LLM profile id. Neither touches the network, so neither can use the
series or pending read-backs. Each is read from its own store, independent of
the handler's result:

- the Library: the organization's series list (name, version, hash) before and
  after, and the stored values of the named series against the uploaded file
  parsed here (stamps and values, through the library's own parser and the call's `timezone`);
- the profile store: `llm_config.load_profiles()` before and after.

Extra edits: any other Library series that changed or appeared; any profile,
the requested one included, whose stored digest changed, appeared or vanished.
`note()` parses the upload before the handler's `read_capped`; that parse is
bounded by `parse_upload`'s max_points.
"""

from __future__ import annotations

import hashlib
import logging

logger = logging.getLogger(__name__)

LIBRARY_TOOLS = frozenset({"import_library_series"})
PROFILE_TOOLS = frozenset({"set_active_profile"})
_RTOL = 1e-9
_MAX_PATHS = 5


def _expected_series(data: bytes, filename: str, timezone: str | None):
    """The upload as the store would hold it: the library's own parser (zone
    rules, time order, refusals), so values and stamps both compare."""
    from services.library import series_io

    return series_io.parse_upload(data, filename, timezone)


def _stamps(series) -> tuple[bool, list[int]]:
    """Awareness and the instants (UTC nanoseconds for a zoned index, wall
    clock for a naive one), so a wrong zone or shifted date differs."""
    idx = series.index
    aware = idx.tz is not None
    return aware, (idx.tz_convert("UTC") if aware else idx).asi8.tolist()


def _library(db, user) -> tuple[object, dict]:
    from services import library_acl
    from services.library import series_store as S

    org = library_acl.org_of(db, user)
    refs = {r.id: (r.version, r.hash) for r in S.list_series(db, org)} if org else {}
    return org, refs


def _profiles() -> dict:
    from services import llm_config

    profiles, active = llm_config.load_profiles()
    digest = {
        p.id: hashlib.blake2b(repr(p).encode(), digest_size=12).hexdigest()
        for p in profiles
    }
    return {"active": active, "profiles": digest}


def note(tool: str, args: dict) -> dict:
    """The request and the store before the handler runs."""
    from services import chat_tools, upload_service

    try:
        args = args or {}
        if tool in PROFILE_TOOLS:
            return {
                "tool": tool,
                "want": str(args.get("profile_id") or ""),
                "before": _profiles(),
            }
        with chat_tools._acting() as (db, user):
            org, refs = _library(db, user)
            project = chat_tools._require_active_project()
            file_id = str(args.get("file_id") or "")
            data = upload_service.get_upload_bytes(project, file_id)
            filename = upload_service.get_upload_meta(project, file_id).filename
            from routers.library import _upload_name

            name = _upload_name(str(args.get("name") or ""))
            return {
                "tool": tool,
                "org": org,
                "name": name,
                "expected": _expected_series(
                    data, filename, args.get("timezone") or None
                ),
                "before": refs,
            }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("library read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def read(note_: dict | None) -> dict:
    from services import chat_tools
    from services.library import series_store as S

    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        if note_["tool"] in PROFILE_TOOLS:
            return {"after": _profiles()}
        with chat_tools._acting() as (db, user):
            org, refs = _library(db, user)
            if org != note_["org"]:
                return {"error": "other_org"}
            stored = None
            if note_["name"] in refs:
                ref = S.latest_ref(db, org, note_["name"])
                stored = S.resolve(db, org, ref)
            return {"after": refs, "stored": stored}
    except Exception:  # noqa: BLE001 - an unreadable store reads uncertain
        logger.warning("library read-back failed", exc_info=True)
        return {"error": "readback_failed"}


def _classify_library(note_: dict, read_: dict) -> dict:
    import numpy as np

    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    before, after, name = note_["before"], read_["after"], note_["name"]
    extra = sorted(
        f"/library/{k}"
        for k in set(before) | set(after)
        if k != name and before.get(k) != after.get(k)
    )[:_MAX_PATHS]
    if name not in after:
        return out("uncertain" if extra else "failed", "not_stored", paths_extra=extra)
    stored, expected = read_["stored"], note_["expected"]
    right = (
        stored is not None
        and len(stored) == len(expected)
        and len(expected) > 0
        and _stamps(stored) == _stamps(expected)
        and bool(
            np.allclose(
                stored.to_numpy(dtype=float),
                expected.to_numpy(dtype=float),
                rtol=_RTOL,
                atol=1e-12,
            )
        )
    )
    if not right:
        return out(
            "uncertain" if before.get(name) != after[name] else "failed",
            "not_as_requested",
            paths_not_done=[f"/library/{name}"],
        )
    if extra:
        return out("partial", "extra_edits", paths_extra=extra)
    return out("completed")


def _classify_profile(note_: dict, read_: dict) -> dict:
    def out(outcome, reason=None, **extra):
        return {"outcome": outcome, "reason": reason, **extra}

    before, after, want = note_["before"], read_["after"], note_["want"]
    extra = sorted(
        f"/profiles/{k}"
        for k in set(before["profiles"]) | set(after["profiles"])
        if before["profiles"].get(k) != after["profiles"].get(k)
    )[:_MAX_PATHS]
    if after["active"] != want:
        changed = after != before
        return out(
            "uncertain" if changed else "failed",
            "not_as_requested",
            paths_not_done=["/profiles/active"],
        )
    if extra:
        return out("partial", "extra_edits", paths_extra=extra)
    return out("completed")


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one call."""
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    if note_["tool"] in PROFILE_TOOLS:
        return _classify_profile(note_, read_)
    return _classify_library(note_, read_)


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the store is unchanged."""
    verdict = classify(note_, read(note_))
    if verdict["outcome"] == "failed":
        return {"outcome": "failed", "reason": None}
    return {"outcome": "uncertain", "reason": "changed_before_error"}
