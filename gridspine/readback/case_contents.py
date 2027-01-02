"""Read the inventory of a campus handoff and the open work it records."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path, PureWindowsPath

from gridspine.schema.contracts import ContractError

MAX_MANIFEST_BYTES = 5_000_000
MAX_HASH_BYTES = 1_000_000_000
MAX_FILES = 500
MAX_DIRECTORIES = 500
MAX_JSON_DEPTH = 64
HASH_BLOCK_BYTES = 64 * 1024
MANIFEST = "manifest.json"
PACKS = {
    "bundle": MANIFEST,
    "psse_v35": "psse_v35/manifest.json",
    "emt": "emt/manifest.json",
}
SUPPLY = "emt/to_be_supplied.csv"
SUPPLY_COLUMNS = ("sheet", "element", "param", "why")
UNKNOWN = "unknown"
NO_CHECK = "no check value"

# Exact names take precedence over endings, with the latter used for case-specific artifacts.
PURPOSES = {
    MANIFEST: "Records the package inventory and its export metadata.",
    "README.md": "Explains how to use the exported files and documents their assumptions.",
    "RSCAD_NOTES.md": "Explains how to build the EMT case in RSCAD.",
    "gfm_models.csv": "Lists grid-forming converter parameters by name.",
    "dc_load_models.csv": "Lists dynamic parameters for the exported load models.",
    "model_assignment.csv": "Records the assigned dynamic models and each assignment's status.",
    "build_network.py": "Provides a PSCAD automation stub for assembling the EMT network.",
    "run_schedule.py": "Provides a PSCAD automation stub for the test schedule.",
    "cables.csv": "Lists cable parameters for the EMT workbook.",
    "converter_controls.csv": "Lists the converter control parameters for the EMT workbook.",
    "converters.csv": "Lists the converters and their ratings for the EMT workbook.",
    "earthing_transformers.csv": "Lists earthing transformer parameters for the EMT workbook.",
    "filters.csv": "Lists filter parameters for the EMT workbook.",
    "gensets.csv": "Lists generator set parameters for the EMT workbook.",
    "insulation.csv": "Lists insulation and surge arrester inputs for the EMT workbook.",
    "plant_units.csv": "Lists the plant units for the EMT workbook.",
    "protection_relays.csv": "Lists protection relay inputs for the EMT workbook.",
    "series_capacitors.csv": "Lists series capacitor parameters for the EMT workbook.",
    "transformers.csv": "Lists transformer parameters for the EMT workbook.",
    "buses.csv": "Lists the EMT network buses.",
    "branches.csv": "Lists the EMT network branches.",
    "excluded.csv": "Identifies network elements excluded from the EMT network.",
    "injections.csv": "Lists load and generation injections for the EMT network.",
    "shunts.csv": "Lists shunts for the EMT network.",
    "case_schedule.json": "Describes the EMT test cases and settings for automation.",
    "case_schedule.csv": "Tabulates the EMT test cases and settings.",
    "battery.json": "Defines the test battery and its channel contract.",
    "ratings.json": "Records declared plant ratings and their sources.",
    "system_cases.json": "Binds system-level PSS/E tests to their dispatch points and scripts.",
    "thevenin_set.csv": "Tabulates grid equivalents for the EMT cases.",
    "thevenin_set.json": "Describes grid equivalents for the EMT cases in structured form.",
    "thevenin_stages.csv": "Lists the grid equivalents by stage.",
    "to_be_supplied.csv": "Lists the inputs still needed for the EMT case.",
    "windows.csv": "Lists the EMT playback windows and the source of each trace.",
    "emt/playback/window-": "Tabulates the time-series samples for one EMT playback window.",
    ".py": "Provides Python source code.",
    ".raw": "Defines the steady-state network and dispatch in PSS/E RAW format.",
    ".dyr": "Defines the PSS/E dynamic model records.",
    ".seq": "Provides sequence network data for PSS/E fault studies.",
    ".con": "Defines contingencies for PSS/E screening.",
    ".conmap.csv": "Maps PSS/E contingency labels to the source identifiers.",
    ".mon": "Defines the quantities PSS/E monitors during contingency screening.",
    ".sub": "Defines PSS/E subsystems for contingency screening.",
}


@dataclass(frozen=True)
class FileEntry:
    pack: str
    path: str
    purpose: str
    size: int
    listed: bool | str
    matches: str


@dataclass(frozen=True)
class PackRefusal:
    pack: str
    reason: str


@dataclass(frozen=True)
class OpenItem:
    kind: str
    path: str
    text: str
    subject: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseClaim:
    path: str
    case: str


@dataclass(frozen=True)
class Contents:
    case: str
    hour: str
    f_hz: int | float | str
    files: tuple[FileEntry, ...]
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    not_written: tuple[PackRefusal, ...]
    still_open: tuple[OpenItem, ...]
    contradictions: tuple[CaseClaim, ...]
    complete: bool | str
    check_scope: str

    def to_dict(self) -> dict:
        return asdict(self)


class CaseContentsError(ContractError):
    """The case directory or one of its files could not be inspected."""


def _error(name, detail):
    return CaseContentsError(f"{name[:200]!r}: {detail}")


def _name(name, source):
    if not isinstance(name, str):
        raise _error(source, "file names must be text")
    windows = PureWindowsPath(name)
    if windows.anchor:
        raise _error(windows.name, "absolute or drive-qualified file name")
    if "\\" in name or "\x00" in name or any(p in {"", ".", ".."} for p in name.split("/")):
        raise _error(name, "not a file name inside the pack")
    try:
        lengths = [len(os.fsencode(part)) for part in name.split("/")]
    except UnicodeError:
        raise _error(name, "invalid file name encoding") from None
    if max(lengths) > 255:
        raise _error(name, "file name component is too long")
    return name


# On servers with POSIX directory descriptors, hold each parent open without
# following links. The path-based desktop fallback also refuses reparse points.
_DIR_FDS = (
    os.open in os.supports_dir_fd
    and os.scandir in os.supports_fd
    and hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
)


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


@contextmanager
def _directory(folder, name):
    with ExitStack() as stack:
        parent = folder
        if _DIR_FDS:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            parent = os.open(folder, flags)
            stack.callback(os.close, parent)
        elif _is_link(folder.lstat()):
            raise _error("case folder", "directory link refused")
        for part in name.split("/") if name else ():
            if _DIR_FDS:
                parent = os.open(part, flags, dir_fd=parent)
                stack.callback(os.close, parent)
            else:
                parent = parent / part
                info = parent.lstat()
                if _is_link(info) or not stat.S_ISDIR(info.st_mode):
                    raise _error(name, "directory must be inside the case folder")
        yield parent


def _inventory(folder):
    files, dirs = {}, set()
    pending = [""]
    while pending:
        directory = pending.pop()
        try:
            with _directory(folder, directory) as parent, os.scandir(parent) as entries:
                for entry in entries:
                    name = f"{directory}/{entry.name}" if directory else entry.name
                    info = entry.stat(follow_symlinks=False)
                    if _is_link(info):
                        raise _error(name, "links are refused inside the case folder")
                    if stat.S_ISDIR(info.st_mode):
                        dirs.add(name)
                        if len(dirs) > MAX_DIRECTORIES:
                            raise _error(name, "directory limit exceeded")
                        pending.append(name)
                    elif stat.S_ISREG(info.st_mode):
                        files[name] = info.st_size
                        if len(files) > MAX_FILES:
                            raise _error(name, "file limit exceeded")
                    else:
                        raise _error(name, "regular file required")
        except OSError:
            raise _error(directory or "case folder", "cannot enumerate directory") from None
    return files, dirs


@contextmanager
def _open_file(folder, name):
    directory, _, leaf = name.rpartition("/")
    try:
        with _directory(folder, directory) as parent:
            flags = os.O_RDONLY | getattr(os, "O_NOATIME", 0) | getattr(os, "O_BINARY", 0)
            if _DIR_FDS:
                fd = os.open(leaf, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            else:
                path = parent / leaf
                info = path.lstat()
                if _is_link(info) or not stat.S_ISREG(info.st_mode):
                    raise _error(name, "regular file inside the case folder required")
                fd = os.open(path, flags)
            with os.fdopen(fd, "rb", buffering=0) as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise _error(name, "regular file required")
                yield stream, info.st_size
                if os.fstat(fd).st_size != info.st_size:
                    raise _error(name, "file size changed during inspection")
    except OSError:
        raise _error(name, "cannot read file") from None


def _read(folder, name, limit):
    with _open_file(folder, name) as (stream, size):
        if size > limit:
            raise _error(name, "size limit exceeded")
        raw = stream.read(size)
        if len(raw) != size:
            raise _error(name, "file size changed during inspection")
    return raw


def _json_object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON key")
    return data


def _check_depth(data, depth=0):
    if depth > MAX_JSON_DEPTH:
        raise ValueError("manifest is too deeply nested")
    if isinstance(data, (dict, list)):
        for item in data.values() if isinstance(data, dict) else data:
            _check_depth(item, depth + 1)


def _manifest(folder, name, files, dirs):
    if name in dirs:
        raise _error(name, "regular manifest file required")
    if name not in files:
        return {}
    raw = _read(folder, name, MAX_MANIFEST_BYTES)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_object)
        _check_depth(data)
    except (ValueError, RecursionError):
        raise _error(name, "cannot parse JSON manifest") from None
    if not isinstance(data, dict):
        raise _error(name, "manifest must be an object")
    return data


def _listing(data, pack, source):
    if "files" not in data:
        return None
    files = data["files"]
    if not (isinstance(files, list) or pack != "bundle" and isinstance(files, dict)):
        raise _error(source, "invalid files inventory")
    if len(files) > MAX_FILES:
        raise _error(source, "file limit exceeded")
    prefix = "" if pack == "bundle" else f"{pack}/"
    legacy_emt = pack == "emt" and data.get("pack_version") == "1"
    names = {}
    for name in files:
        path = prefix + _name(name, source)
        sha = files[name] if isinstance(files, dict) else None
        if isinstance(files, dict) and (not isinstance(sha, str) or re.fullmatch("[0-9a-fA-F]{64}", sha) is None):
            raise _error(path, "invalid SHA-256 check value")
        if legacy_emt and name not in {"battery.json", "ratings.json"}:
            sha = None  # Legacy writers hashed text for these files.
        names[path] = sha.lower() if sha else None
    return names


def _text(data, key, source):
    if key not in data:
        return None
    value = data[key]
    if not isinstance(value, str):
        raise _error(source, f"{key} must be text")
    return value


def _frequency(data, source):
    if "f_hz" not in data:
        return None
    value = data["f_hz"]
    try:
        if type(value) in (int, float) and math.isfinite(value):
            return value
    except OverflowError:
        pass
    raise _error(source, "f_hz must be a finite number")


def _pack_summary(outer, pack, files):
    key = {"psse_v35": "psse_pack", "emt": "emt_pack"}[pack]
    section = outer.get(key, {})
    source = PACKS[pack]
    if not isinstance(section, dict):
        raise _error(MANIFEST, f"{key} must be an object")
    if "manifest" in section and _name(section["manifest"], MANIFEST) != source:
        raise _error(section["manifest"], "unexpected pack manifest name")
    if "not_written" in section:
        not_written = section["not_written"]
        if not isinstance(not_written, str) and type(not_written) is not bool:
            raise _error(MANIFEST, f"{key} has an invalid not_written value")
        if not_written is not False:
            reason = not_written if isinstance(not_written, str) and not_written else UNKNOWN
            return section, False, PackRefusal(pack, reason)
    return section, key in outer or source in files, None


def _open_items(manifests, folder, files, dirs):
    for path, data in manifests:
        for key in ("omitted", "pending_verification", "not_for_submission"):
            if key not in data or key == "not_for_submission" and data[key] is None:
                continue
            value = data[key]
            if key == "not_for_submission" and not isinstance(value, str):
                raise _error(path, f"invalid {key} entry")
            values = [value] if isinstance(value, str) and key != "omitted" else value
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise _error(path, f"invalid {key} entry")
            for text in values:
                yield OpenItem(key, path, text)
    if SUPPLY in dirs:
        raise _error(SUPPLY, "regular file required")
    if SUPPLY in files:
        raw = _read(folder, SUPPLY, MAX_MANIFEST_BYTES)
        try:
            table = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""), strict=True)
            if tuple(next(table, ())) != SUPPLY_COLUMNS:
                raise _error(SUPPLY, "invalid supply columns")
            for row in table:
                if len(row) != len(SUPPLY_COLUMNS):
                    raise _error(SUPPLY, "invalid supply row")
                yield OpenItem("to_be_supplied", SUPPLY, row[3], tuple(row[:3]))
        except (UnicodeError, csv.Error):
            raise _error(SUPPLY, "cannot parse supply CSV") from None


def _digest(folder, path, budget):
    with _open_file(folder, path) as (stream, size):
        if size > budget:
            raise _error(path, "hash byte limit exceeded")
        digest = hashlib.sha256()
        remaining = size
        while remaining:
            block = stream.read(min(remaining, HASH_BLOCK_BYTES))
            if not block:
                raise _error(path, "file size changed during inspection")
            digest.update(block)
            remaining -= len(block)
    return digest.hexdigest(), budget - size


def _entries(folder, files, expected, known, references):
    budget = MAX_HASH_BYTES
    for path, size in sorted(files.items()):
        parent = path.split("/", 1)[0]
        pack = parent if parent != "bundle" and parent in PACKS else "bundle"
        listed = path in references
        matches = NO_CHECK
        if check := expected.get(path):
            digest, budget = _digest(folder, path, budget)
            matches = "yes" if digest == check else "no"
        base = path.rsplit("/", 1)[-1]
        if re.fullmatch(r"emt/playback/window-[0-9]+\.csv", path):
            base = "emt/playback/window-"
        purpose = next(
            (text for key, text in PURPOSES.items() if base == key or key.startswith(".") and base.endswith(key)),
            "not described",
        )
        yield FileEntry(pack, path, purpose, size, listed if listed or known[pack] else UNKNOWN, matches)


def contents(folder) -> Contents:
    """Inspect the folder produced by export_campus_bundle."""
    folder = Path(folder)
    files, dirs = _inventory(folder)
    outer = _manifest(folder, MANIFEST, files, dirs)
    manifests = [(MANIFEST, outer)]
    outer_files = _listing(outer, "bundle", MANIFEST)
    expected = dict(outer_files or {})
    known = {"bundle": outer_files is not None}
    references = set(expected)
    refusals = []
    for pack in ("psse_v35", "emt"):
        source = PACKS[pack]
        data = _manifest(folder, source, files, dirs)
        section, declared, refusal = _pack_summary(outer, pack, files)
        if pack == "emt" and "to_be_supplied" in data:
            if _name(data["to_be_supplied"], source) != "to_be_supplied.csv":
                raise _error(source, "unexpected supply file name")
            references.add(SUPPLY)
            expected.setdefault(SUPPLY, None)
        if refusal:
            refusals.append(refusal)
        if declared:
            expected.setdefault(source, None)
            if "manifest" in section:
                references.add(source)
        local_files = _listing(data, pack, source)
        summary_files = _listing(section, pack, MANIFEST)
        if local_files is None:
            local_files = summary_files
        expected.update(local_files or {})
        references.update(local_files or {})
        known[pack] = local_files is not None or refusal is not None
        manifests.append((source, data))
        if pack == "psse_v35":
            manifests.append((MANIFEST, {key: value for key, value in section.items() if key not in data or data[key] != value}))
    if len(files.keys() | expected.keys()) > MAX_FILES:
        raise _error(MANIFEST, "file limit exceeded")

    claims, hours, frequencies = [], [], []
    for source, data in manifests:
        if (case := _text(data, "case", source)) is not None:
            claims.append(CaseClaim(source, case))
        if (hour := _text(data, "hour", source)) is not None:
            hours.append(hour)
        if (frequency := _frequency(data, source)) is not None:
            frequencies.append(frequency)
    still_open = tuple(_open_items(manifests, folder, files, dirs))
    entries = tuple(_entries(folder, files, expected, known, references))
    missing = tuple(sorted(expected.keys() - files.keys()))
    extra = tuple(f.path for f in entries if f.listed is False and f.path not in PACKS.values())
    complete = (
        False if missing or any(f.matches == "no" for f in entries) else (True if all(known.values()) else UNKNOWN)
    )
    checked = any(f.matches != NO_CHECK for f in entries)
    check_scope = (
        "Available file hashes were compared." if checked else "File contents were not checked."
    ) + " The data values were not validated."
    contradictions = tuple(dict.fromkeys(claims)) if len({claim.case for claim in claims}) > 1 else ()
    return Contents(
        claims[0].case if claims else UNKNOWN, hours[0] if hours else UNKNOWN,
        frequencies[0] if frequencies else UNKNOWN, entries, missing, extra,
        tuple(refusals), still_open, contradictions, complete, check_scope,
    )
