"""
The RAM inputs a user enters per project, as versioned sidecars: the
common-cause groups (``adequacy_common_cause.json``) that ``fmeca`` and the
adequacy MC read (DC study-chain issue 72).

One file per input, ``{"schema": 1, "version": n, "groups": [...]}``. A
write states the version it was made against and is refused (409
``*_version_changed``) when the file moved since; the version goes up by one
on every write, under a cross-process lock, so two editors never lose each
other's change.

**One reader.** ``load_groups`` is the only reader. An absent file is
version 0 with no groups. A file it cannot read (not JSON, not an object,
wrong-typed fields, an entry that does not parse) is ``cc_sidecar_unreadable``
and one of another schema is ``cc_sidecar_schema_unknown``: each a refusal
with its own kind, never read as "no groups" (a silent drop would show a
result the user did not ask for) and never a 500. A write refuses over such a
file with the same kind unless it says ``replace_unreadable``.

This module checks the SHAPE (``parse_groups``); the engine rules (members in
the diagram, beta in [0, 1), disjoint groups, at most 10) are
``common_cause._check_groups``, which the caller runs against the network it
holds through ``check``.
"""

from __future__ import annotations

import errno
import hashlib
import json
import math
import pathlib
from collections.abc import Callable
from dataclasses import dataclass

from services.adequacy.common_cause import CommonCauseGroup
from services.atomic_io import atomic_write_text

CC_FILE = "adequacy_common_cause.json"
#: The one lock both RAM-input sidecars are written under.
LOCK_FILE = ".adequacy_ram_inputs.lock"
SCHEMA = 1
MAX_NAME = 80
MAX_MEMBER = 200
MAX_MEMBERS = 50
#: The shape check's own cap on a request body; the engine's group cap
#: (``common_cause.MAX_GROUPS``) is checked after it, with its own kind.
MAX_ENTRIES = 100


class RamInputError(ValueError):
    """A refused RAM input: ``kind`` is the response's ``error_kind``,
    ``status`` its HTTP status, ``extra`` more fields for its detail."""

    def __init__(self, kind: str, message: str, status: int = 422, **extra):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.extra = extra

    def detail(self) -> dict:
        return {"error_kind": self.kind, "message": self.message, **self.extra}


@dataclass(frozen=True)
class StoredGroups:
    version: int
    groups: tuple
    #: sha256 of the bytes read ("" for no file): a run's basis.
    digest: str = ""


def _is_version(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _text(v, limit: int) -> str | None:
    """``v`` stripped when it is a non-empty string of at most ``limit``
    characters, else None."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    return v if 0 < len(v) <= limit else None


def parse_groups(raw) -> tuple:
    """``raw`` (a JSON list of ``{name, kind, members, beta}``) as
    ``CommonCauseGroup``s, or a ``RamInputError`` naming the first entry that
    does not have that shape. Kind and beta values are the engine's to
    judge; here only their types."""
    if not isinstance(raw, list):
        raise RamInputError("cc_body_invalid", "Groups: the groups must be a list.")
    if len(raw) > MAX_ENTRIES:
        raise RamInputError(
            "cc_body_invalid", f"Groups: at most {MAX_ENTRIES} entries."
        )
    out = []
    for i, g in enumerate(raw, start=1):
        if not isinstance(g, dict) or set(g) != {"name", "kind", "members", "beta"}:
            raise RamInputError(
                "cc_body_invalid",
                f"Groups: group {i} needs exactly a name, a kind, members and a beta.",
            )
        name = _text(g["name"], MAX_NAME)
        if name is None:
            raise RamInputError(
                "cc_name_invalid",
                f"Name: group {i} needs a name of 1 to {MAX_NAME} characters.",
            )
        if not isinstance(g["kind"], str):
            raise RamInputError(
                "cc_kind_unknown", f"Kind: group “{name}” needs a kind."
            )
        members = g["members"]
        if (
            not isinstance(members, list)
            or len(members) > MAX_MEMBERS
            or any(_text(m, MAX_MEMBER) is None for m in members)
        ):
            raise RamInputError(
                "cc_members_invalid",
                f"Members: group “{name}” takes a list of at most "
                f"{MAX_MEMBERS} element names.",
            )
        beta = g["beta"]
        if (
            isinstance(beta, bool)
            or not isinstance(beta, (int, float))
            or not math.isfinite(beta)
        ):
            raise RamInputError(
                "cc_beta_out_of_range", f"Beta: group “{name}” needs a number."
            )
        out.append(
            CommonCauseGroup(
                name=name,
                kind=g["kind"],
                members=tuple(m.strip() for m in members),
                beta=float(beta),
            )
        )
    return tuple(out)


def group_dicts(groups) -> list:
    """``groups`` as the sidecar and the API carry them."""
    return [
        {"name": g.name, "kind": g.kind, "members": list(g.members), "beta": g.beta}
        for g in groups
    ]


def member_candidates(model) -> list:
    """The elements of ``model`` (an ``rbd.RBDModel``) a group may name, in
    diagram order, as ``{name, why}``: ``why`` None for an element the engine
    admits, else the engine's own reason it is refused (standby, unknown
    reliability). Not-credited elements are not in the diagram at all."""
    from services.adequacy import common_cause, rbd

    refused = common_cause.standby_members(model.root)
    out = []
    for c in rbd.components(model.root):
        why = refused.get(c.name)
        if why is None and float(c.q) >= 1.0:
            why = "has no failure data, so its reliability is unknown"
        out.append({"name": c.name, "why": why})
    return out


def _unreadable(why: str) -> RamInputError:
    return RamInputError(
        "cc_sidecar_unreadable",
        f"The saved common-cause groups cannot be read ({why}). Replace them to go on.",
    )


def load_groups(project_dir) -> StoredGroups:
    """The project's common-cause groups and their version; version 0 and
    no groups when it has none. ``RamInputError`` for a file it cannot read
    or of another schema (see the module docstring)."""
    path = pathlib.Path(project_dir) / CC_FILE
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return StoredGroups(0, ())
    except OSError:
        raise _unreadable("the file cannot be opened") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _unreadable("not text") from None
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError, OverflowError):
        # A reader refuses every bad content by kind, a nesting too deep to
        # parse included, never a 500 (GK B (95)).
        raise _unreadable("not JSON") from None
    if not isinstance(raw, dict):
        raise _unreadable("not an object")
    schema = raw.get("schema")
    # An int, never a bool or 1.0 standing in for schema 1 (GK B (98)).
    if type(schema) is not int or schema != SCHEMA:
        raise RamInputError(
            "cc_sidecar_schema_unknown",
            f"The saved common-cause groups are in schema {schema}; "
            f"this version reads schema {SCHEMA}. Replace them to go on.",
            status=409,
        )
    if not _is_version(raw.get("version")):
        raise _unreadable("no version")
    try:
        groups = parse_groups(raw.get("groups"))
    except RamInputError as exc:
        raise _unreadable(exc.message) from None
    return StoredGroups(raw["version"], groups, hashlib.sha256(data).hexdigest())


def save_groups(
    project_dir,
    expected_version,
    raw_groups,
    check: Callable[[tuple], object],
    *,
    replace_unreadable: bool = False,
) -> StoredGroups:
    """Parse ``raw_groups``, run ``check`` on them (the engine's rules against
    the caller's network; it raises with a kind) and write them as version
    ``expected_version + 1``.

    * 409 ``cc_version_changed`` (with ``current_version``) when the stored
      version is not ``expected_version``.
    * A file that cannot be read, or of another schema, refuses with its own
      kind; ``replace_unreadable`` replaces it (as version 1), and only it: on
      a readable file the flag is the same 409.
    * 409 ``cc_lock_unsafe`` for a lock file linked outside the folder.
    * Groups equal to the stored ones write nothing and keep the version, so
      a run made before reads current (pinned).
    """
    from harness.durable import LockPathError, file_lock

    if not _is_version(expected_version) or not isinstance(replace_unreadable, bool):
        raise RamInputError(
            "cc_body_invalid",
            "expected_version must be a whole number from 0, "
            "replace_unreadable true or false",
        )
    groups = parse_groups(raw_groups)
    check(groups)
    project_dir = pathlib.Path(project_dir)
    try:
        with file_lock(project_dir / LOCK_FILE, busy="common-cause groups busy"):
            return _write_checked(
                project_dir, expected_version, groups, replace_unreadable
            )
    except TimeoutError:
        raise RamInputError(
            "cc_busy", "Another save of these groups is running. Try again.", 409
        ) from None
    except LockPathError:
        # A lock that leaves the project folder (a symlink): its own kind,
        # never another refusal's (GK B (98)).
        raise RamInputError(
            "cc_lock_unsafe",
            "The groups' lock file points outside the project folder. "
            "Nothing was written; remove that link to go on.",
            409,
        ) from None
    except OSError as exc:
        # After TimeoutError (a subclass): a disk or permission fault on the
        # lock or the write is a named kind, never a bare 500 (GK B (99)).
        # Words for the user (UX (51) rule 6); the class name only in the
        # model-facing ``cause``, never str(exc), so no path leaks (GK B (99)).
        raise RamInputError(
            "cc_write_failed",
            f"The groups could not be saved: {_write_failure_words(exc)}. "
            "Nothing was changed.",
            503,
            cause=type(exc).__name__,
        ) from exc


def _write_failure_words(exc: OSError) -> str:
    if isinstance(exc, PermissionError):
        return "the project folder is not writable"
    if isinstance(exc, FileNotFoundError):
        return "the project folder is missing"
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return "the disk is full"
    return "the disk or the project folder refused the write"


def _changed(current) -> RamInputError:
    return RamInputError(
        "cc_version_changed",
        "The common-cause groups changed since you opened them. Reload and try again.",
        409,
        current_version=current,
    )


def _write_checked(
    project_dir: pathlib.Path, expected_version, groups, replace_unreadable: bool
) -> StoredGroups:
    """Compare and write; the caller holds the lock. Returns what is stored."""
    try:
        stored = load_groups(project_dir)
    except RamInputError:
        if not replace_unreadable:
            raise
        stored = None
    if stored is not None:
        if replace_unreadable or stored.version != expected_version:
            raise _changed(stored.version)
        if stored.groups == groups:
            return stored
    version = 1 if stored is None else stored.version + 1
    body = {"schema": SCHEMA, "version": version, "groups": group_dicts(groups)}
    atomic_write_text(project_dir / CC_FILE, json.dumps(body, indent=2, sort_keys=True))
    # Read back under the lock: the digest is of the bytes on disk.
    return load_groups(project_dir)


# ── Run currency and the fleet MC ─────────────────────────────────────────


def inputs_basis(stored: StoredGroups) -> dict:
    """What a run that read ``stored`` records as its RAM-input basis."""
    return {CC_FILE: stored.digest}


def record_basis(record: dict):
    """The RAM-input basis ``record`` read: its ``ram_inputs_basis``, or for
    an MC record from before DC chain 72 (a result with ``engine: "mc"`` and
    no basis) the basis of "no groups file", since that run read none (GK A
    (55) Q2-1). Any other record read none: None."""
    basis = record.get("ram_inputs_basis")
    if basis is not None:
        return basis
    result = record.get("result")
    if isinstance(result, dict) and result.get("engine") == "mc":
        return inputs_basis(StoredGroups(0, ()))
    return None


def inputs_changed(project_dir, basis) -> bool:
    """Whether the project's RAM inputs differ from ``basis`` (a run's
    ``inputs_basis``): False for a run that recorded none (it read none).
    A file there but unreadable now is True: no run read it (Q2-2)."""
    if not isinstance(basis, dict) or not project_dir:
        return False
    try:
        data = (pathlib.Path(project_dir) / CC_FILE).read_bytes()
    except FileNotFoundError:
        data = None
    except OSError:
        return True
    now = hashlib.sha256(data).hexdigest() if data is not None else ""
    return now != basis.get(CC_FILE)


#: What a view that does not model the groups says when some are stored.
NOT_MODELLED = "common-cause groups stored, not modelled here"


def not_modelled_note(project_dir) -> str | None:
    """The disclosure for an engine that never reads the groups (DC chain
    72 PR 1b, GK A (54) item 6): None for no project folder, no file or no
    groups; "N common-cause groups stored, not modelled here" otherwise. A
    file that cannot be read is disclosed as such, never dropped: the view
    does not read it, so it neither refuses nor stays silent."""
    if not project_dir:
        return None
    try:
        stored = load_groups(project_dir)
    except RamInputError:
        return f"{NOT_MODELLED} (the saved groups cannot be read)"
    n = len(stored.groups)
    if not n:
        return None
    return f"{n} common-cause group{'' if n == 1 else 's'} stored, not modelled here"


def note_field(note: str | None) -> dict:
    """``{"common_cause_note": note}``, or ``{}`` for no note: a record or
    payload made with no groups stored keeps exactly the keys it had."""
    return {"common_cause_note": note} if note else {}


def apply_to_fleet(inputs, groups, diagram_names=frozenset()) -> tuple:
    """``(inputs, block)``: the adequacy MC's fleet with the groups whose
    members are all fleet units (``common_cause.mc_inputs``), and the block
    its result carries: ``applied`` and ``not_in_fleet`` by group name and the
    ``summary`` "k of g groups modelled" ("" for no groups).

    A group is applied whole or not at all (GK A (54) Q2). A member that is
    neither a fleet unit nor in ``diagram_names`` (the network's diagram) no
    longer exists: ``cc_member_not_in_diagram`` naming it, never a smaller
    group. A group naming an element the fleet does not sample (a feeder, a
    switchboard) is listed as not applied. No groups leaves the inputs as
    they are (bit-identical draws)."""
    from services.adequacy import common_cause

    names = {u.name for u in inputs.units}
    known = names | set(diagram_names)
    for g in groups:
        missing = [m for m in g.members if m not in known]
        if missing:
            raise common_cause.CommonCauseError(
                "cc_member_not_in_diagram",
                f"Members: group “{g.name}” names "
                f"{', '.join(f'“{m}”' for m in missing)}, no longer in the network.",
            )
    applied = tuple(g for g in groups if all(m in names for m in g.members))
    block = {
        "applied": [g.name for g in applied],
        "not_in_fleet": [g.name for g in groups if g not in applied],
        "summary": (
            f"{len(applied)} of {len(groups)} common-cause groups modelled"
            if groups
            else ""
        ),
    }
    if applied:
        inputs = common_cause.mc_inputs(inputs, applied)
    return inputs, block
