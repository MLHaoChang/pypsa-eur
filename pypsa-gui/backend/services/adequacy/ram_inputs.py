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
import pathlib
import re
from collections.abc import Callable
from dataclasses import dataclass

from services.adequacy.common_cause import CommonCauseGroup
from services.adequacy.lole_verdict import finite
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
MW_FILE = "adequacy_maintenance.json"
#: Window hours are hours of a 365-day year (Feb 29 reads as Feb 28).
YEAR_H = 8760
MAX_WINDOWS = 100
MAX_PER_COMPONENT = 12
#: Saving windows opened with DC chain 72 PR 2b: the MC models them and every
#: view that does not says so (``maintenance_note``; GK A (55) M1). The closed
#: branch stays, read under the lock at write time, for a later gate.
MW_WRITES_OPEN = True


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

    @property
    def items(self) -> tuple:
        return self.groups


def _is_version(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _text(v, limit: int) -> str | None:
    """``v`` stripped when it is a non-empty string of at most ``limit``
    characters, else None. Half of a surrogate pair is no character."""
    if not isinstance(v, str):
        return None
    v = v.strip()
    try:
        v.encode()
    except UnicodeEncodeError:
        return None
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
        if g["kind"] != "" and _text(g["kind"], MAX_NAME) is None:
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
        beta = finite(g["beta"])
        if beta is None:
            raise RamInputError(
                "cc_beta_out_of_range", f"Beta: group “{name}” needs a number."
            )
        out.append(
            CommonCauseGroup(
                name=name,
                kind=g["kind"],
                members=tuple(m.strip() for m in members),
                beta=beta,
            )
        )
    return tuple(out)


def group_dicts(groups) -> list:
    """``groups`` as the sidecar and the API carry them."""
    return [
        {"name": g.name, "kind": g.kind, "members": list(g.members), "beta": g.beta}
        for g in groups
    ]


def member_candidates(model, *, for_windows: bool = False) -> list:
    """The elements of ``model`` (an ``rbd.RBDModel``) a group may name, in
    diagram order, as ``{name, why}``: ``why`` None for an element the engine
    admits, else the engine's own reason it is refused (standby, unknown
    reliability). Not-credited elements are not in the diagram at all.
    ``for_windows``: the same elements, with the reasons in a window's words
    (DC chain 72 2b, GK B (100)); the groups' words are unchanged."""
    from services.adequacy import common_cause, rbd

    refused = common_cause.standby_members(model.root)
    out = []
    for c in rbd.components(model.root):
        why = refused.get(c.name)
        if why is not None and for_windows:
            why = WINDOW_STANDBY
        if why is None and float(c.q) >= 1.0:
            why = (
                WINDOW_NO_DATA
                if for_windows
                else ("has no failure data, so its reliability is unknown")
            )
        out.append({"name": c.name, "why": why})
    return out


# ── Maintenance windows ───────────────────────────────────────────────────

#: A window candidate's reasons (``member_candidates(for_windows=True)``).
WINDOW_STANDBY = "is in a standby block, which cannot model a planned outage yet"
WINDOW_NO_DATA = "has no failure data, so a window on it cannot be modelled"


@dataclass(frozen=True, order=True)
class Window:
    """One component out for the whole hours ``[start_h, end_h)`` of a
    365-day year (``YEAR_H`` hours), every modelled year."""

    component: str
    start_h: int
    end_h: int


@dataclass(frozen=True)
class StoredWindows:
    version: int
    windows: tuple
    #: sha256 of the bytes read ("" for no file): a run's basis.
    digest: str = ""

    @property
    def items(self) -> tuple:
        return self.windows


def parse_windows(raw) -> tuple:
    """``raw`` (a JSON list of ``{component, start_h, end_h}``) as
    ``Window``s sorted by component and start, so the same set in another
    order is the same save; or a ``RamInputError`` naming the first entry
    that does not have that shape. Overlaps and whether the component may
    take a window are the engine's (``maintenance._calendar``)."""
    if not isinstance(raw, list):
        raise RamInputError("mw_body_invalid", "Windows: the windows must be a list.")
    if len(raw) > MAX_WINDOWS:
        raise RamInputError("mw_too_many", f"Windows: at most {MAX_WINDOWS} windows.")
    out = []
    per: dict = {}
    for i, w in enumerate(raw, start=1):
        if not isinstance(w, dict) or set(w) != {"component", "start_h", "end_h"}:
            raise RamInputError(
                "mw_body_invalid",
                f"Windows: window {i} needs exactly a component, a start_h and an end_h.",
            )
        comp = _text(w["component"], MAX_MEMBER)
        if comp is None:
            raise RamInputError(
                "mw_component_invalid",
                f"Component: window {i} needs an element name of 1 to "
                f"{MAX_MEMBER} characters.",
            )
        start, end = w["start_h"], w["end_h"]
        if not (_is_version(start) and _is_version(end) and start < end <= YEAR_H):
            raise RamInputError(
                "mw_window_invalid",
                f"Hours: the window of “{comp}” must be whole hours with "
                f"0 ≤ start < end ≤ {YEAR_H}; a window across the year end "
                "is two windows.",
            )
        per[comp] = per.get(comp, 0) + 1
        if per[comp] > MAX_PER_COMPONENT:
            raise RamInputError(
                "mw_too_many_for_component",
                f"Windows: “{comp}” takes at most {MAX_PER_COMPONENT} windows.",
            )
        out.append(Window(comp, start, end))
    return tuple(sorted(out))


def window_dicts(windows) -> list:
    """``windows`` as the sidecar and the API carry them."""
    return [
        {"component": w.component, "start_h": w.start_h, "end_h": w.end_h}
        for w in windows
    ]


def windows_map(windows) -> dict:
    """``{component: [(start_h, end_h), ...]}``, the engine's form
    (``maintenance.calendar_availability``)."""
    out: dict = {}
    for w in windows:
        out.setdefault(w.component, []).append((w.start_h, w.end_h))
    return out


@dataclass(frozen=True)
class _Sidecar:
    """One RAM-input sidecar for the shared load/save core: its file, the
    key of its list, how to parse and write that list, the words its
    refusals use, and each refusal's kind. The kinds are literals here, at
    construction, so the error-kind manifest scan reads them
    (``SIDECAR_KIND_FIELDS``; GK A (55) M7)."""

    file: str
    key: str
    parse: Callable
    dicts: Callable
    make: Callable
    noun: str  # "common-cause groups"
    short: str  # "groups"
    unreadable: str
    schema_unknown: str
    body_invalid: str
    busy: str
    lock_unsafe: str
    write_failed: str
    version_changed: str
    #: True while saving is closed (read under the lock, at write time).
    closed: Callable[[], bool] = lambda: False
    writes_closed: str = ""
    closed_text: str = ""


#: The ``_Sidecar`` fields that hold a kind.
SIDECAR_KIND_FIELDS = frozenset(
    {
        "unreadable",
        "schema_unknown",
        "body_invalid",
        "busy",
        "lock_unsafe",
        "write_failed",
        "version_changed",
        "writes_closed",
    }
)

_CC = _Sidecar(
    file=CC_FILE,
    key="groups",
    parse=parse_groups,
    dicts=group_dicts,
    make=StoredGroups,
    noun="common-cause groups",
    short="groups",
    unreadable="cc_sidecar_unreadable",
    schema_unknown="cc_sidecar_schema_unknown",
    body_invalid="cc_body_invalid",
    busy="cc_busy",
    lock_unsafe="cc_lock_unsafe",
    write_failed="cc_write_failed",
    version_changed="cc_version_changed",
)
_MW = _Sidecar(
    file=MW_FILE,
    key="windows",
    parse=parse_windows,
    dicts=window_dicts,
    make=StoredWindows,
    noun="maintenance windows",
    short="windows",
    unreadable="mw_sidecar_unreadable",
    schema_unknown="mw_sidecar_schema_unknown",
    body_invalid="mw_body_invalid",
    busy="mw_busy",
    lock_unsafe="mw_lock_unsafe",
    write_failed="mw_write_failed",
    version_changed="mw_version_changed",
    closed=lambda: not MW_WRITES_OPEN,
    writes_closed="mw_writes_closed",
    closed_text=(
        "Maintenance windows cannot be saved yet: the views that read them "
        "do not all say so. Nothing was written."
    ),
)


def _unreadable(why: str, spec: _Sidecar) -> RamInputError:
    return RamInputError(
        spec.unreadable,
        f"The saved {spec.noun} cannot be read ({why}). Replace them to go on.",
    )


def _load(spec: _Sidecar, project_dir):
    path = pathlib.Path(project_dir) / spec.file
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return spec.make(0, ())
    except OSError:
        raise _unreadable("the file cannot be opened", spec) from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise _unreadable("not text", spec) from None
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError, OverflowError):
        # A reader refuses every bad content by kind, a nesting too deep to
        # parse included, never a 500 (GK B (95)).
        raise _unreadable("not JSON", spec) from None
    if not isinstance(raw, dict):
        raise _unreadable("not an object", spec)
    schema = raw.get("schema")
    # An int, never a bool or 1.0 standing in for schema 1 (GK B (98)).
    if type(schema) is not int or schema != SCHEMA:
        stated = type(schema) is int and 0 <= schema < 1000
        named = f"schema {schema}" if stated else "an unknown schema"
        raise RamInputError(
            spec.schema_unknown,
            f"The saved {spec.noun} are in {named}; "
            f"this version reads schema {SCHEMA}. Replace them to go on.",
            status=409,
        )
    if not _is_version(raw.get("version")):
        raise _unreadable("no version", spec)
    try:
        items = spec.parse(raw.get(spec.key))
    except RamInputError as exc:
        raise _unreadable(exc.message, spec) from None
    return spec.make(raw["version"], items, hashlib.sha256(data).hexdigest())


def load_groups(project_dir) -> StoredGroups:
    """The project's common-cause groups and their version; version 0 and
    no groups when it has none. ``RamInputError`` for a file it cannot read
    or of another schema (see the module docstring)."""
    return _load(_CC, project_dir)


def load_windows(project_dir) -> StoredWindows:
    """The project's maintenance windows and their version, as
    ``load_groups`` reads the groups (``mw_*`` kinds)."""
    return _load(_MW, project_dir)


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
    return _save(
        _CC, project_dir, expected_version, raw_groups, check, replace_unreadable
    )


def save_windows(
    project_dir,
    expected_version,
    raw_windows,
    check: Callable[[tuple], object],
    *,
    replace_unreadable: bool = False,
) -> StoredWindows:
    """``save_groups`` for the maintenance windows (``mw_*`` kinds), under
    the same lock. 409 ``mw_writes_closed`` while ``MW_WRITES_OPEN`` is
    False, read under the lock at write time (GK A (55) M1)."""
    return _save(
        _MW, project_dir, expected_version, raw_windows, check, replace_unreadable
    )


def _save(spec, project_dir, expected_version, raw, check, replace_unreadable):
    from harness.durable import LockPathError, file_lock

    if not _is_version(expected_version) or not isinstance(replace_unreadable, bool):
        raise RamInputError(
            spec.body_invalid,
            "expected_version must be a whole number from 0, "
            "replace_unreadable true or false",
        )
    items = spec.parse(raw)
    check(items)
    project_dir = pathlib.Path(project_dir)
    try:
        with file_lock(project_dir / LOCK_FILE, busy=f"{spec.noun} busy"):
            return _write_checked(
                spec, project_dir, expected_version, items, replace_unreadable
            )
    except TimeoutError:
        raise RamInputError(
            spec.busy,
            f"Another save of these {spec.short} is running. Try again.",
            409,
        ) from None
    except LockPathError:
        # A lock that leaves the project folder (a symlink): its own kind,
        # never another refusal's (GK B (98)).
        raise RamInputError(
            spec.lock_unsafe,
            f"The {spec.short}' lock file points outside the project folder. "
            "Nothing was written; remove that link to go on.",
            409,
        ) from None
    except OSError as exc:
        # After TimeoutError (a subclass): a disk or permission fault on the
        # lock or the write is a named kind, never a bare 500 (GK B (99)).
        # Words for the user (UX (51) rule 6); the class name only in the
        # model-facing ``cause``, never str(exc), so no path leaks (GK B (99)).
        raise RamInputError(
            spec.write_failed,
            f"The {spec.short} could not be saved: {_write_failure_words(exc)}. "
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


def _changed(current, spec: _Sidecar) -> RamInputError:
    return RamInputError(
        spec.version_changed,
        f"The {spec.noun} changed since you opened them. Reload and try again.",
        409,
        current_version=current,
    )


def _write_checked(
    spec: _Sidecar,
    project_dir: pathlib.Path,
    expected_version,
    items,
    replace_unreadable: bool,
):
    """Compare and write; the caller holds the lock. Returns what is stored."""
    if spec.closed():
        raise RamInputError(spec.writes_closed, spec.closed_text, 409)
    try:
        stored = _load(spec, project_dir)
    except RamInputError:
        if not replace_unreadable:
            raise
        stored = None
    if stored is not None:
        if replace_unreadable or stored.version != expected_version:
            raise _changed(stored.version, spec)
        if stored.items == items:
            return stored
    version = 1 if stored is None else stored.version + 1
    body = {"schema": SCHEMA, "version": version, spec.key: spec.dicts(items)}
    atomic_write_text(
        project_dir / spec.file, json.dumps(body, indent=2, sort_keys=True)
    )
    # Read back under the lock: the digest is of the bytes on disk.
    return _load(spec, project_dir)


# ── Run currency and the fleet MC ─────────────────────────────────────────


def inputs_basis(stored: StoredGroups, windows: StoredWindows | None = None) -> dict:
    """What a run that read ``stored`` (and ``windows``) records as its
    RAM-input basis. The windows' digest is a key only when their file was
    there, so a basis made without one is byte-identical to before DC chain
    72 PR 2a (GK A (55) M4, pinned)."""
    basis = {CC_FILE: stored.digest}
    if windows is not None and windows.digest:
        basis[MW_FILE] = windows.digest
    return basis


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
    if now != basis.get(CC_FILE):
        return True
    # The windows: a basis without the key read no file, so a file there now
    # is a change; an unreadable one is too (GK A (55) M4).
    try:
        data = (pathlib.Path(project_dir) / MW_FILE).read_bytes()
    except FileNotFoundError:
        return MW_FILE in basis
    except OSError:
        return True
    return hashlib.sha256(data).hexdigest() != basis.get(MW_FILE)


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


#: What a view that does not model the windows says when some are stored.
MW_NOT_MODELLED = "maintenance windows stored, not modelled here"


def maintenance_note(project_dir, without=frozenset()) -> str | None:
    """``not_modelled_note`` for the maintenance windows (DC chain 72 PR 2b):
    None for no project folder, no file or no windows; "N maintenance
    windows stored, not modelled here" otherwise, counts only (no component
    or hours). A file that cannot be read is disclosed as such."""
    if not project_dir:
        return None
    try:
        stored = load_windows(project_dir)
    except RamInputError:
        return f"{MW_NOT_MODELLED} (the saved windows cannot be read)"
    # ``without``: units whose windows the view does count (task 83: the
    # process units, in a study that solves the plan).
    n = sum(w.component not in without for w in stored.windows)
    if not n:
        return None
    return f"{n} maintenance window{'' if n == 1 else 's'} stored, not modelled here"


def mw_note_field(note: str | None) -> dict:
    """``{"maintenance_note": note}``, or ``{}`` for no note."""
    return {"maintenance_note": note} if note else {}


_MW_NOTE_RE = re.compile(
    r"^(\d+ maintenance windows?|maintenance windows) stored, not modelled here"
    # Task 83: the plan's own lines, where no other window is stored.
    r"|^(Planned stops of process units are not in this plan|The saved planned stops cannot be read)"
)


def recorded_maintenance_note(notes) -> str | None:
    """The maintenance note a stored study report kept in its ``notes`` (the
    sentence ``maintenance_note`` made when the study started), or None. A
    stored study is shown with the note it ran with, never the live file's
    (DC chain 72 PR 2d, GK B (101) item 1)."""
    for line in notes if isinstance(notes, (list, tuple)) else ():
        if isinstance(line, str) and _MW_NOTE_RE.match(line):
            return line
    return None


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


def process_units(n) -> frozenset:
    """The process units of ``n`` (a mill, an electrolyser: links marked
    ``eh_process``) that its reliability diagram does not hold. A window may
    name one (task 83): the product simulation takes it out, the electricity
    views do not sample it and say so."""
    from services.adequacy import rbd
    from services.solver.process_uc import process_mask

    links = getattr(n, "links", None)
    if links is None or not len(links):
        return frozenset()
    names = set(links.index[process_mask(links)].astype(str))
    if not names:
        return frozenset()
    try:
        names -= {c.name for c in rbd.components(rbd.template_rbd(n).root)}
    except ValueError:  # no diagram
        pass
    return frozenset(names)


def without_process_units(windows, units) -> tuple:
    """``windows`` without those on the process units ``units``: what a view
    of the electricity diagram can place."""
    return tuple(w for w in windows if w.component not in units)


#: Beside a figure of the electricity views when windows name process units.
PROCESS_WINDOWS = (
    "{n} planned stop{s} of process units {are} not part of this figure: it is "
    "about the electricity supply. The product simulation counts them."
)


def process_windows_note(windows, units) -> str | None:
    """``PROCESS_WINDOWS`` for the windows on ``units``, None for none."""
    n = sum(w.component in units for w in windows)
    if not n:
        return None
    return PROCESS_WINDOWS.format(
        n=n, s="" if n == 1 else "s", are="is" if n == 1 else "are"
    )


def missing_components(windows, known, refused=None) -> None:
    """``MaintenanceError`` ``mw_component_not_in_diagram`` naming every
    window component not in ``known`` (renamed or deleted since the save):
    never a smaller calendar (GK A (55) E6). ``refused``
    (``common_cause.diagram_root``) maps a component the network holds but the
    diagram does not credit to why: ``mw_component_refused`` says that instead."""
    from services.adequacy.maintenance import MaintenanceError

    for name in sorted({w.component for w in windows} - set(known)):
        if name in (refused or {}):
            raise MaintenanceError(
                "mw_component_refused",
                f"Component: “{name}” {refused[name]}, so it cannot have a maintenance window.",
            )
    missing = sorted({w.component for w in windows} - set(known))
    if missing:
        raise MaintenanceError(
            "mw_component_not_in_diagram",
            "Component: "
            + ", ".join(f"“{m}”" for m in missing)
            + (" is" if len(missing) == 1 else " are")
            + " no longer in the network; its maintenance windows cannot be read.",
        )


def _step_starts(snapshots, weights) -> tuple:
    """``(hour_of_year, step_h, weighted)`` per snapshot, stage by stage (E4-10).

    ``hour_of_year`` is the hour of a 365-day year the step starts in
    (``Window`` hours): Feb 29 reads as Feb 28, and every later day of a leap
    year one day back, so a window recurs on the same dates every modelled
    year (GK A (55) M3). A step lasts until the next one. ``weighted`` marks
    a stage whose steps count for more (or less) time than they last: it
    stands for the year, so its dates place nothing. ``MaintenanceError``
    ``mw_horizon_not_hourly`` without timestamps, or for a weighted stage
    made of several stretches: which part of the year each stands for is not
    recorded."""
    import numpy as np
    import pandas as pd

    from services.adequacy.activity import period_blocks
    from services.adequacy.maintenance import MaintenanceError

    idx = snapshots
    if isinstance(idx, pd.MultiIndex):
        idx = idx.get_level_values(-1)
    if not isinstance(idx, pd.DatetimeIndex) or not len(idx):
        raise MaintenanceError(
            "mw_horizon_not_hourly",
            "The network's snapshots have no dates, so a maintenance window's hours "
            "cannot be placed on them.",
        )
    w = np.asarray(weights, dtype=float)
    step = np.ones(len(idx))
    weighted = np.zeros(len(idx), dtype=bool)
    for _label, start, end in period_blocks(snapshots):
        gap = (idx[start + 1 : end] - idx[start : end - 1]) / pd.Timedelta(hours=1)
        gap = np.array(gap, dtype=float)
        # A leap year without its 29 February runs on in the 365-day year.
        a, b = idx[start : end - 1], idx[start + 1 : end]
        gap[(a.month == 2) & (a.day == 28) & (b.month == 3) & a.is_leap_year] -= 24.0
        # A full year of 8,784 or 8,736 hours scaled to 8,760 keeps its dates.
        lasts = gap.sum() + (gap[-1] if gap.size else 1.0)
        near = 0.01 if abs(lasts / YEAR_H - 1.0) < 0.01 else 1e-6
        if (
            gap.size
            and (gap > 0).all()
            and np.allclose(w[start : end - 1], gap, rtol=near)
            # The last step may be cut short by the end of the year.
            and 0 < w[end - 1] <= gap.max() * (1 + near)
        ):
            # On its dates, whether its steps are equally long or not.
            step[start:end] = [*gap, min(w[end - 1], gap.max())]
            continue
        if gap.size and not ((gap > 0).all() and np.allclose(gap, gap[0])):
            raise MaintenanceError(
                "mw_horizon_not_hourly",
                "The modelled time is several stretches, and which part of the year "
                "each stands for is not recorded, so a maintenance window cannot be "
                "placed on them. Model a full year, or one stretch.",
            )
        step[start:end] = gap[0] if gap.size else 1.0
        weighted[start:end] = not np.allclose(w[start:end], step[start:end], rtol=1e-6)
    doy = idx.dayofyear.to_numpy()
    leap = idx.is_leap_year
    doy = doy - (leap & (doy >= 60)).astype(int)
    return (doy - 1) * 24 + idx.hour.to_numpy(), step, weighted


#: Different copies of a representative week the windows may make, each a run.
MAX_RUNS = 40
#: Tails of the MC summary, a sentence each. Hours that stand for more time than
#: they last:
REPEATED = (
    ". The modelled hours are repeated over the year, and each window falls on its "
    "dates there. The modelled hours have no season, so a window has none either"
)
#: Steps longer than an hour:
WHOLE_STEPS = ". A step that a window touches counts as out in full"
#: A window on an element the MC does not sample:
NOT_IN_FLEET_WINDOWS = (
    ". Windows on elements the MC does not sample as units (storage, feeders) "
    "are not modelled, and storage stays fully credited"
)


def _outside(n: int) -> str:
    """The tail for ``n`` windows on none of the modelled dates."""
    return f". {n} {'is' if n == 1 else 'are'} outside the modelled hours" if n else ""


def on_steps(spans, hour_of_year, step_h):
    """Per step, whether one of ``spans`` (``[start_h, end_h)`` of the
    365-day year) takes any hour of it: the one rule by which a window is
    placed, for the electricity simulation and for the products' (task 83).
    ``hour_of_year``: the hour each step starts in; ``step_h``: how long it
    lasts. A step that a window touches is out in full."""
    import numpy as np

    hoy, step = np.asarray(hour_of_year), np.asarray(step_h, dtype=float)
    year = np.zeros(YEAR_H, dtype=bool)
    for start, end in spans:
        year[start:end] = True
    out = np.zeros(len(hoy), dtype=bool)
    for k in range(int(np.ceil(step.max()))) if len(hoy) else ():
        out |= year[(hoy + k) % YEAR_H] & (k < step)
    return out


def apply_windows_to_fleet(
    inputs, windows, snapshots, diagram_names=frozenset()
) -> tuple:
    """``(inputs, block)``: the adequacy MC's fleet with each window on a
    fleet unit as that unit's planned outage (``MCInputs.planned_out``), and
    the block its result carries: ``applied`` and ``not_in_fleet`` by
    component and the ``summary`` "k of w maintenance windows modelled" (""
    for none). A component neither a fleet unit nor in ``diagram_names``
    refuses (``missing_components``); one the fleet does not sample (a
    feeder) is listed as not applied. No windows leaves the inputs as they
    are (bit-identical draws).

    E4-10: a stage whose steps stand for more time than they last (a
    representative week) is repeated over the year (``window_runs``). It is
    simulated once for each different copy, and ``MCInputs.planned_states``
    carries each with its share of the year; a stage on dates is the same in
    every run. The block then has ``runs``, how many there are."""
    from dataclasses import replace

    from services.adequacy.maintenance import MaintenanceError

    if not windows:
        return inputs, {"applied": [], "not_in_fleet": [], "summary": ""}
    index = {u.name: i for i, u in enumerate(inputs.units)}
    missing_components(windows, set(index) | set(diagram_names))
    if len(snapshots) != len(inputs.residual):
        raise MaintenanceError(
            "mw_horizon_not_hourly",
            "Maintenance windows: the study's hours do not match the network's "
            "snapshots, so a window's hours cannot be placed on them.",
        )
    by_comp = windows_map(windows)
    applied = [c for c in sorted(by_comp) if c in index]
    not_in_fleet = [c for c in sorted(by_comp) if c not in index]
    hoy, step, weighted = _step_starts(snapshots, inputs.weights)

    def on_dates(spans):
        return on_steps(spans, hoy, step) & ~weighted

    planned = [(index[c], on_dates(by_comp[c])) for c in applied]
    if weighted.any() and applied:
        return _over_the_year(
            inputs,
            windows,
            by_comp,
            planned,
            snapshots,
            (hoy, step, weighted),
            not_in_fleet,
        )
    n_applied = sum(bool(on_dates([s]).any()) for c in applied for s in by_comp[c])
    summary = f"{n_applied} of {len(windows)} maintenance windows modelled"
    summary += _outside(sum(len(by_comp[c]) for c in applied) - n_applied)
    if n_applied and step.max() > 1.0:
        summary += WHOLE_STEPS
    if not_in_fleet:
        # GK A (56) on 2a: a window on storage is not a unit's planned outage;
        # the storage walk still credits it in full, and the summary says so.
        summary += NOT_IN_FLEET_WINDOWS
    block = {"applied": applied, "not_in_fleet": not_in_fleet, "summary": summary}
    if planned:
        inputs = replace(inputs, planned_out=tuple(planned))
    return inputs, block


def _repeated(snapshots, hoy, step, weighted) -> tuple:
    """``(hour of the year it starts in, steps, step in hours)`` of the hours
    that stand for the year; ``MaintenanceError`` when two stages differ."""
    from services.adequacy.activity import period_blocks
    from services.adequacy.maintenance import MaintenanceError

    kinds = {
        (int(hoy[a]), b - a, float(step[a]))
        for _, a, b in period_blocks(snapshots)
        if weighted[a]
    }
    if len(kinds) > 1:
        raise MaintenanceError(
            "mw_stages_differ",
            "The stages model stretches of different length or start, so a "
            "maintenance window cannot be placed the same way in each. Model the "
            "same hours in every stage, or a full year.",
        )
    return kinds.pop()


def window_runs(by_comp: dict, first: int, n: int, step: float) -> list:
    """``window_copies`` without the order."""
    return window_copies(by_comp, first, n, step)[0]


def window_copies(by_comp: dict, first: int, n: int, step: float) -> tuple:
    """``[(share of the year, {component: mask over the n steps}), ...]`` (E4-10).

    The year is the modelled hours repeated: they start in hour ``first`` of
    it and copies follow without a gap before and after. Each copy the windows
    touch is a run of its own with its share of the year, copies with equal
    masks are one, and the rest of the year is the run without windows. Of a
    copy cut off by the year's end only the hours within the year can be out;
    it counts in full like the others, so the shares of the touched copies can
    add up to a little over 1 and the run without windows then takes that off
    again: hour by hour, what a window changes counts once.

    With them each copy's place in that list, in the order of the year: what
    was out in the weeks before is what the stores start from (E4-35)."""
    import numpy as np

    length = n * step
    before = int(np.ceil(first / length))
    after = int(np.ceil((YEAR_H - first) / length))
    # Every hour each step of each copy touches.
    start = first + np.arange(-before, after)[:, None] * length + np.arange(n) * step
    hours = np.floor(start[..., None] + np.arange(int(np.ceil(step)))).astype(int)
    inside = (hours >= 0) & (hours < YEAR_H)
    comps = sorted(by_comp)
    masks = []
    for comp in comps:
        year = np.zeros(YEAR_H, dtype=bool)
        for a, b in by_comp[comp]:
            year[a:b] = True
        masks.append((year[hours % YEAR_H] & inside).any(axis=2))
    kinds, order, count = np.unique(
        np.concatenate(masks, axis=1), axis=0, return_inverse=True, return_counts=True
    )
    share = count * length / YEAR_H
    hit = kinds.any(axis=1)
    rest = 1.0 - float(share[hit].sum())
    runs = [
        (float(x), dict(zip(comps, np.split(row, len(comps)))))
        for x, row in zip(share[hit], kinds[hit])
    ]
    place = np.cumsum(hit) - 1
    if abs(rest) > 1e-9 or not runs or not hit.all():
        runs.insert(0, (rest, {c: np.zeros(n, dtype=bool) for c in comps}))
        place = np.where(hit, place + 1, 0)
    return runs, tuple(int(place[k]) for k in np.ravel(order))


def _too_many(n: int) -> str:
    return (
        f"The study can't run with these windows: they make {n} different copies of "
        f"the modelled hours, and at most {MAX_RUNS} can be simulated. The modelled "
        "hours stand for the whole year, so each different copy is a simulation of "
        "its own. Let windows share dates, or model a full year."
    )


def simulation_note(windows, snapshots, weights, may_sample, *, stores=False) -> dict:
    """What the reliability simulation will do with the saved windows, said
    before it starts (E4-10): ``simulation_note``, with ``simulation_refused``
    when it cannot run with them; empty where it simply places them on dates.
    ``may_sample``: the elements it can sample as units. "Up to": it may
    sample fewer, and a window on another adds no run. ``stores``: whether the
    network has storage."""
    from services.adequacy.maintenance import MaintenanceError

    mine = {c: spans for c, spans in windows_map(windows).items() if c in may_sample}
    if not mine:
        return {}
    try:
        hoy, step, weighted = _step_starts(snapshots, weights)
        if not weighted.any():
            return {}
        n = len(window_runs(mine, *_repeated(snapshots, hoy, step, weighted)))
    except MaintenanceError as exc:
        return {"simulation_note": str(exc), "simulation_refused": True}
    if n > MAX_RUNS:
        return {"simulation_note": _too_many(n), "simulation_refused": True}
    said = REPEATED.removeprefix(". ")
    # E4-35: the stores start a copy from what the copies before left them.
    again = (
        ". Storage can add runs to these: a copy starts with what the copies before "
        "it left in store, so it runs once for each different past"
        if stores
        else ""
    )
    return {
        "simulation_note": f"{said}. The reliability simulation "
        f"runs up to {n} {'time' if n == 1 else 'times'}, once for each different copy "
        f"the windows make{again}. Capacity credit (ELCC) with these windows needs a full "
        "modelled year."
    }


def _over_the_year(
    inputs, windows, by_comp, dated, snapshots, axis, not_in_fleet
) -> tuple:
    """``apply_windows_to_fleet`` where a stage stands for the year (E4-10).
    ``dated``: each unit's mask on the stages that have dates; ``axis``:
    ``_step_starts``' result."""
    from dataclasses import replace

    import numpy as np
    from services.adequacy.activity import period_blocks
    from services.adequacy.maintenance import MaintenanceError

    index = {u.name: i for i, u in enumerate(inputs.units)}
    mine = {c: spans for c, spans in by_comp.items() if c in index}
    runs, order = window_copies(mine, *_repeated(snapshots, *axis))
    if len(runs) > MAX_RUNS:
        raise MaintenanceError("mw_too_many_states", _too_many(len(runs)))
    weighted = axis[2]
    stages = [(a, b) for _, a, b in period_blocks(snapshots) if weighted[a]]
    masks = dict(dated)

    def everywhere(name, copy):
        out = np.array(masks[index[name]], dtype=bool)
        for a, b in stages:
            out[a:b] = copy
        return out

    planned = tuple(
        (
            share,
            tuple(
                (index[name], mask)
                for name, copy in sorted(out.items())
                if (mask := everywhere(name, copy)).any()
            ),
        )
        for share, out in runs
    )
    n = sum(len(spans) for spans in mine.values())
    summary = f"{n} of {len(windows)} maintenance windows modelled{REPEATED}"
    if axis[1][weighted].max() > 1.0:
        summary += WHOLE_STEPS
    if not_in_fleet:
        summary += NOT_IN_FLEET_WINDOWS
    return replace(inputs, planned_states=planned, planned_year=order), {
        "applied": sorted(mine),
        "not_in_fleet": not_in_fleet,
        "summary": summary,
        "runs": len(runs),
    }
