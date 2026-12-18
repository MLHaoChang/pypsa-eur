"""Read-back for the nine grid-code tools (AA 40, PR b).

The grid codes of a project live in files under `campus_electrical/grid_codes/`:
`documents/<sha>.pdf` + `.json` (uploads), `drafts/<id>.yaml` + `.review.json`
(drafts) and `<id>.yaml` (published). Every service write goes through one
lock and an atomic replace. Each tool is read back from those files, never from
the handler's result (RESULT-KEY-NOT-EVIDENCE-1):

- upload / delete document: the PDF's hash is its id; the metadata names the
  hash, the size and the page selection the service would keep, or both files
  are gone;
- new / save / confirm draft: the draft's bytes against the text the service's
  own pure functions give (`_dump(_validate(...))`, `check_draft_text`,
  `cs.confirm_limit`), computed from the request and the bytes read before the
  call; a delete: both draft files gone;
- extract: the text is the model's, so it is not known beforehand. The draft is
  read back as a draft the service accepts (valid, naming the document), with a
  review file for that document, and not the draft that was there before;
- publish / delete published: the profile's bytes against the validated draft,
  or the file gone.

The whole `grid_codes/` tree is hashed (bytes read once, under the service lock
with a bounded acquire), so any file outside the tool's own targets that
changed is an extra edit and is named by its relative path. Only a missing file
or folder is absent; any other read error reads uncertain (MARKER-UNREADABLE-1).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import PurePosixPath

from harness.campus_file_readback import _held, _sha, _Unreadable

logger = logging.getLogger(__name__)

_MAX_PATHS = 5


def _tree(root) -> dict:
    """Relative posix path -> (sha256, bytes) for every file under `root`
    (none when the folder is missing), with the bytes read."""
    out = {}

    def fail(exc):
        if not isinstance(exc, FileNotFoundError):
            raise _Unreadable("walk") from exc

    for here, _dirs, names in os.walk(root, onerror=fail):
        for name in names:
            path = os.path.join(here, name)
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise _Unreadable(name) from exc
            rel = PurePosixPath(os.path.relpath(path, root).replace(os.sep, "/"))
            out[str(rel)] = (hashlib.sha256(data).hexdigest(), data)
    return out


def _snapshot(root, lock) -> dict:
    with _held([lock]):
        return _tree(root)


def _hashes(tree: dict) -> dict:
    return {rel: h for rel, (h, _data) in tree.items()}


def _targets(tool: str, args: dict, extra: dict) -> list[str]:
    """The files the tool may change, relative to the grid-codes folder."""
    pid, doc = str(args.get("profile_id") or ""), extra.get("doc_id", "")
    draft = [f"drafts/{pid}.yaml", f"drafts/{pid}.review.json"]
    return {
        "campus_upload_grid_code_document": [
            f"documents/{doc}.pdf",
            f"documents/{doc}.json",
        ],
        "campus_delete_grid_code_document": [
            f"documents/{args.get('document_id')}.pdf",
            f"documents/{args.get('document_id')}.json",
        ],
        "campus_extract_grid_code": draft,
        "campus_new_grid_code_draft": draft,
        "campus_save_grid_code_draft": draft,
        "campus_confirm_grid_code_limit": draft,
        "campus_delete_grid_code_draft": draft,
        "campus_publish_grid_code": [f"{pid}.yaml"],
        "campus_delete_published_grid_code": [f"{pid}.yaml"],
    }[tool]


def _expectation(tool: str, args: dict, project, tree: dict, extra: dict) -> dict:
    """What the folder must hold afterwards, from the request and `tree`."""
    from services import campus_grid_code_service as G

    pid = str(args.get("profile_id") or "")
    draft = f"drafts/{pid}.yaml"
    if tool == "campus_upload_grid_code_document":
        data = extra["pdf"]
        sha = _sha(data)
        ranges = None
        if str(args.get("page_ranges") or "").strip():
            pages = G._count_pages(data)
            ranges = G._format_ranges(G.parse_page_ranges(args["page_ranges"], pages))
        return {
            "bytes": {f"documents/{sha}.pdf": sha},
            "meta": (f"documents/{sha}.json", sha, len(data), ranges),
        }
    if tool == "campus_delete_grid_code_document":
        doc = G._doc_id(args.get("document_id"))
        return {"bytes": {f"documents/{doc}.pdf": None, f"documents/{doc}.json": None}}
    if tool in ("campus_delete_grid_code_draft", "campus_delete_published_grid_code"):
        gone = (
            [draft, f"drafts/{pid}.review.json"]
            if tool == "campus_delete_grid_code_draft"
            else [f"{pid}.yaml"]
        )
        return {"bytes": {rel: None for rel in gone}}
    if tool == "campus_new_grid_code_draft":
        profile = G._template()
        profile["title"] = (args.get("title") or "").strip()[
            :200
        ] or "Project grid code (to be filled in by hand)"
        text = G._dump(G._validate(G._profile_id(pid), profile))
        return {
            "bytes": {draft: _sha(text.encode()), f"drafts/{pid}.review.json": None}
        }
    if tool == "campus_save_grid_code_draft":
        text = G._dump(G.check_draft_text(pid, args["yaml"]))
        return {"bytes": {draft: _sha(text.encode())}}
    if tool == "campus_confirm_grid_code_limit":
        import yaml

        profile = yaml.safe_load(tree[draft][1])
        confirmed = G.ce.cs.confirm_limit(G._validate(pid, profile), args["limit"])
        text = G._dump(G._validate(pid, confirmed))
        return {"bytes": {draft: _sha(text.encode())}}
    if tool == "campus_publish_grid_code":
        import yaml

        text = G._dump(G._validate(pid, yaml.safe_load(tree[draft][1])))
        return {"bytes": {f"{pid}.yaml": _sha(text.encode())}}
    doc = G._doc_id(args.get("document_id"))  # extract
    return {"draft_of": (draft, f"drafts/{pid}.review.json", pid, doc)}


def _paths(project):
    from services import campus_electrical_service as C
    from services import project_registry

    root = project_registry.project_dir(project) / C.SUBDIR / C.GRID_CODES_SUBDIR
    return root, C._lock(root)


def note(tool: str, args: dict) -> dict:
    """The request and the folder before the handler runs."""
    try:
        from harness.campus_file_readback import _project

        args = dict(args or {})
        project = _project(args)
        root, lock = _paths(project)
        extra = {}
        if tool == "campus_upload_grid_code_document":
            from services import chat_tools, upload_service

            active = chat_tools._require_active_project()
            extra["pdf"] = upload_service.get_upload_bytes(active, str(args["file_id"]))
            extra["doc_id"] = _sha(extra["pdf"])
        if tool == "campus_extract_grid_code":
            args["profile_id"] = args.get("profile_id") or _default_id(args)
        tree = _snapshot(root, lock)
        want = _expectation(tool, args, project, tree, extra)
        return {
            "tool": tool,
            "root": root,
            "lock": lock,
            "targets": _targets(tool, args, extra),
            "want": want,
            "before": _hashes(tree),
        }
    except Exception:  # noqa: BLE001 - no note reads uncertain later
        logger.warning("grid code read-back: no note for %s", tool, exc_info=True)
        return {"tool": tool, "error": True}


def _default_id(args: dict) -> str:
    from services import campus_grid_code_service as G

    return G.default_profile_id(G._doc_id(args.get("document_id")))


def read(note_: dict | None) -> dict:
    if not note_ or note_.get("error"):
        return {"error": "no_note"}
    try:
        tree = _snapshot(note_["root"], note_["lock"])
    except (_Unreadable, OSError):
        logger.warning("grid code read-back failed", exc_info=True)
        return {"error": "readback_failed"}
    return {"after": _hashes(tree), "tree": tree}


def _json(raw: bytes | None):
    try:
        return json.loads(raw) if raw is not None else None
    except ValueError:
        return None


def _not_done(note_: dict, read_: dict) -> list[str]:
    want, after, tree = note_["want"], read_["after"], read_["tree"]
    bad = [rel for rel, h in want.get("bytes", {}).items() if after.get(rel) != h]
    if "meta" in want:
        rel, sha, size, ranges = want["meta"]
        meta = _json(tree[rel][1] if rel in tree else None)
        ok = (
            isinstance(meta, dict)
            and meta.get("id") == sha
            and meta.get("sha256") == sha
            and meta.get("size") == size
            and meta.get("page_ranges") == ranges
        )
        if not ok:
            bad.append(rel)
    if "draft_of" in want:
        bad += _extract_not_done(note_, read_, *want["draft_of"])
    return bad


def _extract_not_done(note_, read_, draft, review, pid, doc) -> list[str]:
    import yaml

    from services import campus_grid_code_service as G

    after, tree, before = read_["after"], read_["tree"], note_["before"]
    bad = []
    try:
        profile = yaml.safe_load(tree[draft][1]) if draft in tree else None
        G._validate(pid, profile)
        named = profile["document"]["sha256"] == doc
    except Exception:  # noqa: BLE001 - not a draft the service accepts
        named = False
    if not named or after.get(draft) == before.get(draft):
        bad.append(draft)
    meta = _json(tree[review][1] if review in tree else None)
    if not isinstance(meta, dict) or meta.get("document") != doc:
        bad.append(review)
    return bad


def classify(note_: dict | None, read_: dict | None) -> dict:
    """Pure: completed / partial / failed / uncertain for one call."""
    if not note_ or note_.get("error"):
        return {"outcome": "uncertain", "reason": "no_submission"}
    if not isinstance(read_, dict) or "error" in read_:
        return {"outcome": "uncertain", "reason": "readback_failed"}
    before, after = note_["before"], read_["after"]
    bad = _not_done(note_, read_)
    if bad:
        changed = any(after.get(r) != before.get(r) for r in set(after) | set(before))
        return {
            "outcome": "uncertain" if changed else "failed",
            "reason": "not_as_requested",
            "paths_not_done": sorted(bad),
        }
    own = set(note_["targets"])
    extra = sorted(
        r
        for r in set(after) | set(before)
        if r not in own and after.get(r) != before.get(r)
    )
    if extra:
        return {
            "outcome": "partial",
            "reason": "extra_edits",
            "paths_extra": extra[:_MAX_PATHS],
        }
    return {"outcome": "completed", "reason": None}


def project(note_: dict | None) -> dict:
    return classify(note_, read(note_))


def project_raised(note_: dict | None) -> dict:
    """A call whose handler raised: failed only when the folder is unchanged."""
    read_ = read(note_)
    verdict = classify(note_, read_)
    if (
        isinstance(read_, dict)
        and "after" in read_
        and read_["after"] == note_["before"]
    ):
        return {"outcome": "failed", "reason": None}
    if verdict["reason"] in ("no_submission", "readback_failed"):
        return verdict
    return {"outcome": "uncertain", "reason": "changed_before_error"}
