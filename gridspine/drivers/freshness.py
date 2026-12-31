"""
What a run was computed from — so its status can say when that changed.

Project-io 07. `drivers.status.stage_status` judges a run by which files are
present, and an edit to a study's config or template overlay, or a re-saved
network it reads, leaves those files alone: the run read `completed` for
inputs it never saw. So a run writes `inputs.json` (`run_inputs` of its
config) when it starts, and the status compares it with `run_inputs` of the
config as it is now (`compare`).

The record is PATH-FREE. Paths are where a study happens to live (`outdir`,
the overlay beside it) or where a source was found; a byte-equal copy of a
study (bundle restore, Save-As) with the same inputs computes the same run,
so it is current. What counts is the config's values and the CONTENT of every
file the run reads: the overlay, and the dispatch source's files.

Only the standard library: `drivers.status` is on the boundary the backend
calls between runs, and this answers part of the same question.
"""

import hashlib
import json
import math
import os
from pathlib import Path

#: The record a run writes in its study directory when it starts.
INPUTS_RECORD = "inputs.json"

#: Record format; a record of another version is not compared ("unknown").
RECORD_VERSION = 1

#: The rule the outage screens, the connection check and the capacity search judge by. A run records it, and
#: one made under another rule reads out of date: raise it when a stored verdict could change.
#: 2: loading at the larger of both ends, and an outage without a load flow solution is not judged.
#: 3: such an outage says how far the grid itself holds it.
#: 4: every generator and the slack within their reactive power limits (``static/q_limits``).
JUDGING_RULES = 4

#: Config fields that are a file or directory the run reads (hashed by
#: content below), or where the run writes — never compared as strings.
_PATH_FIELDS = (
    "outdir",
    "templates_overlay",
    "from_dispatch",
    "from_network",
    "from_external",
    "from_external_loads",
)

#: Fields a dispatch source makes meaningless: the source brings its own hours
#: and the rolling unit commitment, which `window`/`overlap` steer, never runs
#: (`drivers.study.StudyConfig`). Changing one then changes nothing computed.
_SOURCE_DESCRIBED = ("hours", "window", "overlap")

#: The files `resume_from_dispatch` reads from a `from_dispatch` directory.
_DISPATCH_FILES = ("dispatch.csv", "loads.csv")

#: Beside `dispatch.csv` and `loads.csv`: whether the pair balances, what the
#: source project had that they do not carry, and which project that was. It
#: holds both digests, so a record left by another run is never read as this
#: pair's.
BALANCE_JSON = "dispatch_balance.json"
_NO_BALANCE = "none"

_HASH_CACHE: dict = {}
_HASH_CACHE_MAX = 64


def _file_digest(path: Path):
    """
    sha256 of the file's bytes, or None when it is not a readable file.

    Cached on (path, inode, size, mtime_ns, ctime_ns): a status poll must not
    re-read a large network on every call. The mtime alone is not enough — it
    can be set back (`touch -r`, a copy that keeps times) after a same-size
    edit — but no user can set the ctime, and a replace changes the inode.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path):
        return None
    key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    hit = _HASH_CACHE.get(key)
    if hit is not None:
        return hit
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return None
    digest = h.hexdigest()
    # The status is read from request threads: evict without assuming the key
    # is still there, and answer with this call's own digest.
    while len(_HASH_CACHE) >= _HASH_CACHE_MAX:
        try:
            _HASH_CACHE.pop(next(iter(_HASH_CACHE)), None)
        except (StopIteration, RuntimeError):
            break
    _HASH_CACHE[key] = digest
    return digest


def _source_digests(config) -> dict:
    """Field -> content digest, for every path field the run reads."""
    out = {}
    if config.templates_overlay is not None:
        out["templates_overlay"] = _file_digest(config.templates_overlay)
    for name in ("from_network", "from_external", "from_external_loads"):
        value = getattr(config, name)
        if value is not None:
            out[name] = _file_digest(value)
    if config.from_dispatch is not None:
        src = Path(config.from_dispatch)
        out["from_dispatch"] = {
            **{n: _file_digest(src / n) for n in _DISPATCH_FILES},
            # Its notes are taken over, so they count too. A run made before
            # the record has none, which is a value and not a missing file.
            BALANCE_JSON: _file_digest(src / BALANCE_JSON) or _NO_BALANCE,
        }
    return out


def run_inputs(config) -> dict:
    """
    The record of what a run of `config` computes from, as JSON data.

    `{"version", "config", "sources", "rules"}`: `config` is the config's values minus
    its path fields (and minus `hours`/`window`/`overlap` when a dispatch
    source brings its own); `sources` maps each path field the run reads to
    its content digest (None when the file is missing); `rules` is the
    rule a run judges by (`JUDGING_RULES`): without a screen too, since the
    ranking picks its hours by the outage severity.
    """
    values = config.to_json()
    has_source = any(
        values.get(n) is not None
        for n in ("from_dispatch", "from_network", "from_external")
    )
    ignored = set(_PATH_FIELDS) | (set(_SOURCE_DESCRIBED) if has_source else set())
    kept = {k: v for k, v in sorted(values.items()) if k not in ignored}
    # Which source kind is set is a value, even though its path is not: a
    # study switched from its own dispatch to a network computes another run.
    kept["dispatch_source"] = next(
        (
            n
            for n in ("from_dispatch", "from_network", "from_external")
            if values.get(n) is not None
        ),
        None,
    )
    digest = hashlib.sha256(_canonical(kept).encode()).hexdigest()
    return {
        "version": RECORD_VERSION,
        "config": digest,
        "sources": _source_digests(config),
        "rules": JUDGING_RULES,
    }


def _canonical(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def write_record(outdir, config, inputs: dict | None = None) -> None:
    """
    Write `run_inputs(config)` into `outdir`, the first thing a run does.

    Atomically (a temporary file, then `os.replace`): a half-written record
    would read as unknown at best, and a run that dies before the record is
    in place leaves the previous run's record beside the previous run's
    artifacts, which still describes them.
    """
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    staged = out / f".{INPUTS_RECORD}.part"
    try:
        record = run_inputs(config) if inputs is None else inputs
        staged.write_text(json.dumps(record, indent=2, sort_keys=True))
        os.replace(staged, out / INPUTS_RECORD)
    finally:
        if staged.exists():
            staged.unlink()


#: The previous run's summary artifacts: the dispatch a resume would reuse,
#: and every stage's completion signal that `drivers.status` reads before the
#: per-hour files. Removing them makes every stage after `ingest` read
#: `pending` until this run writes its own.
SUPERSEDED_ARTIFACTS = (
    "dispatch.csv",
    "loads.csv",
    BALANCE_JSON,
    "metrics.csv",
    "selected.csv",
    "manifest.json",
)


def begin_run(outdir, config) -> None:
    """
    What a run does first: supersede a previous run made from other inputs,
    then record this run's inputs (GK A P07-6).

    The record goes in before anything is computed, so it describes the run
    in flight. A previous run's artifacts left beside it would then read as
    this run's — current, and `resumable` from the old dispatch — whenever
    this run fails, is stopped or killed before replacing them. So when the
    previous record differs (or there is none to say), the previous run's
    summary artifacts go first. A rerun of the same inputs keeps them: it
    computes the same tables. A run whose `from_dispatch` IS this directory
    keeps `dispatch.csv` and `loads.csv`, since they are its input, with their
    balance record, and loses the rest.
    """
    out = Path(outdir)
    inputs = run_inputs(config)
    previous, _reason = read_record(out)
    own_source = config.from_dispatch is not None and same_dir(
        config.from_dispatch, out
    )
    if previous != inputs:
        for name in SUPERSEDED_ARTIFACTS:
            # A run reading its own directory's tables keeps them: they are
            # its input. Everything after them still goes (GK A P07-8).
            if own_source and name in (*_DISPATCH_FILES, BALANCE_JSON):
                continue
            (out / name).unlink(missing_ok=True)
    write_record(out, config, inputs)


def same_dir(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def read_record(outdir):
    """
    `(record, reason)`: the run's own record, or None and why it is not
    usable — none written, unreadable, or a schema this module does not know.
    """
    path = Path(outdir) / INPUTS_RECORD
    if not path.is_file():
        return None, "no record of the run's inputs"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return None, "the record of the run's inputs is unreadable"
    if (
        not isinstance(data, dict)
        or data.get("version") != RECORD_VERSION
        or not isinstance(data.get("config"), str)
        or not isinstance(data.get("sources"), dict)
    ):
        return None, "the record of the run's inputs has an unknown format"
    return data, None


#: What is read of a record at most. A bundle brings its own, so the file is a
#: user's text: its size, its shape and its sentences are not taken on trust.
_BALANCE_MAX_BYTES = 1_000_000
_NOTES_MAX, _NOTE_MAX_CHARS = 50, 2_000


def _sentences(value) -> list:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TypeError("not a list of sentences")
    return [v[:_NOTE_MAX_CHARS] for v in value[:_NOTES_MAX]]


def said_of_dispatch(record):
    """
    What a balance record, or the `dispatch_source` of a manifest, says of its
    tables: `{"balance", "notes", "unchecked", "project"}`; None when it is
    not one, as in a run made before there were any.

    `project` is the project the tables were solved in, as `{"network_sha256"}`,
    with the `"years_rule"` they were read by (`service_years.YEARS_RULE`);
    `{}` when they were generated here or are a client's own; None when that is
    unknown. Never a path: nothing that a record names is opened.
    """
    try:
        balance, project = record["balance"], record["project"]
        gap = float(balance["largest_gap_mw"])
        if not math.isfinite(gap):
            return None
        if project:
            named = project
            project = {"network_sha256": str(named["network_sha256"])[:64]}
            if isinstance(named.get("years_rule"), int):
                project["years_rule"] = named["years_rule"]
        elif project not in ({}, None):
            return None
        return {
            "balance": {
                "checked": balance["checked"] is True,
                "largest_gap_mw": gap,
                "hour": int(balance["hour"]),
            },
            "notes": _sentences(record["notes"]),
            "unchecked": _sentences(record["unchecked"]),
            "project": project,
        }
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _read_json(path: Path):
    """The parsed file, or None: missing, unreadable, too large or nested too deep."""
    try:
        if path.stat().st_size > _BALANCE_MAX_BYTES:
            return None
        return json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return None


def read_balance(run):
    """
    `said_of_dispatch` of the record beside the tables in `run`; None too when
    it is that of other tables.
    """
    run = Path(run)
    record = _read_json(run / BALANCE_JSON)
    if not isinstance(record, dict):
        return None
    tables = [_file_digest(run / name) for name in _DISPATCH_FILES]
    if None in tables:
        return None
    if [record.get("dispatch_sha256"), record.get("loads_sha256")] != tables:
        return None
    return said_of_dispatch(record)


def project_of(run):
    """
    The `project` (`said_of_dispatch`) of a run without a balance record, from
    its own folder: its manifest, or for a run that ended before it the record
    of its inputs. A run that took its tables from another one does not know.
    """
    run = Path(run)
    if not (run / "manifest.json").is_file():
        record, _ = read_record(run)
        if record is None or "from_dispatch" in record["sources"]:
            return None
        if "from_network" not in record["sources"]:
            return {}
        digest = record["sources"]["from_network"]
        return {"network_sha256": digest} if isinstance(digest, str) else None
    manifest = _read_json(run / "manifest.json")
    if not isinstance(manifest, dict) or "dispatch_source" not in manifest:
        return None
    source = manifest["dispatch_source"]
    if source is None:
        return {}
    if not isinstance(source, dict) or "path" in source:
        return None
    if isinstance(source.get("network_sha256"), str):
        return {"network_sha256": source["network_sha256"]}
    return {} if "external" in source else None


def project_now(project, project_file=None) -> str:
    """
    `"same"`, `"changed"` or `"unknown"`: the project a dispatch was solved in,
    against `project_file` as it is now.

    `project_file` comes from the caller, who knows which project the study may
    read; None when there is none, and then only a dispatch that no project fed
    is the same.
    """
    if project == {}:
        return "same"
    digest = None if project_file is None else _file_digest(Path(project_file))
    if project is None or digest is None:
        return "unknown"
    return "same" if digest == project["network_sha256"] else "changed"


def _missing(digest) -> bool:
    """
    A source digest with a file that could not be read (None, or a None
    inside `from_dispatch`'s per-file map).
    """
    if isinstance(digest, dict):
        return any(v is None for v in digest.values())
    return digest is None


def compare(outdir, inputs: dict) -> tuple:
    """
    `(freshness, stale_inputs, reason)` of the run in `outdir` against
    `inputs`.

    `freshness` is three-valued (GK A ruling: any missing side is unknown):

    - `"stale"` when the config's values changed, or a source file the run
      read now has other content; `stale_inputs` names each (`"config"`, or a
      path field such as `"templates_overlay"` or `"from_network"`), or the
      run was judged by an earlier rule than this version's (`"rules"`);
    - `"unknown"` when that cannot be judged — the run has no readable record
      (never started, made before runs recorded one, corrupt, unknown schema)
      or a source file is missing or unreadable on either side — with
      `reason` saying which;
    - `"current"` otherwise.
    """
    record, reason = read_record(outdir)
    if record is None:
        return "unknown", [], reason
    changed = []
    if record["config"] != inputs.get("config"):
        changed.append("config")
    elif record.get("rules") != inputs.get("rules"):
        changed.append("rules")
    then, now = dict(record["sources"]), inputs.get("sources", {})
    if isinstance(then.get("from_dispatch"), dict):
        # A record from before the balance counted: the run saw no notes, so it
        # is stale once its source has some.
        then["from_dispatch"] = {BALANCE_JSON: _NO_BALANCE, **then["from_dispatch"]}
    unreadable = []
    for name in _PATH_FIELDS:
        if name not in then and name not in now:
            continue
        if name not in then or name not in now:
            # The config gained or lost this source: the run read something else.
            changed.append(name)
        elif _missing(then[name]) or _missing(now[name]):
            unreadable.append(name)
        elif then[name] != now[name]:
            changed.append(name)
    if changed:
        return "stale", changed, None
    if unreadable:
        return (
            "unknown",
            [],
            f"source file missing or unreadable: {', '.join(unreadable)}",
        )
    return "current", [], None
