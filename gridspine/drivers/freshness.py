"""What a run was computed from — so its status can say when that changed.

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
import os
from pathlib import Path

#: The record a run writes in its study directory when it starts.
INPUTS_RECORD = "inputs.json"

#: Record format; a record of another version is not compared ("unknown").
RECORD_VERSION = 1

#: Config fields that are a file or directory the run reads (hashed by
#: content below), or where the run writes — never compared as strings.
_PATH_FIELDS = ("outdir", "templates_overlay", "from_dispatch", "from_network",
                "from_external", "from_external_loads")

#: Fields a dispatch source makes meaningless: the source brings its own hours
#: and the rolling unit commitment, which `window`/`overlap` steer, never runs
#: (`drivers.study.StudyConfig`). Changing one then changes nothing computed.
_SOURCE_DESCRIBED = ("hours", "window", "overlap")

#: The files `resume_from_dispatch` reads from a `from_dispatch` directory.
_DISPATCH_FILES = ("dispatch.csv", "loads.csv")

_HASH_CACHE: dict = {}
_HASH_CACHE_MAX = 64


def _file_digest(path: Path):
    """sha256 of the file's bytes, or None when it is not a readable file.

    Cached on (path, size, mtime_ns): a status poll must not re-read a large
    network on every call, and a re-save changes the stat.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not os.path.isfile(path):
        return None
    key = (str(path), st.st_size, st.st_mtime_ns)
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
    if len(_HASH_CACHE) >= _HASH_CACHE_MAX:
        _HASH_CACHE.pop(next(iter(_HASH_CACHE)))
    _HASH_CACHE[key] = h.hexdigest()
    return _HASH_CACHE[key]


def _source_digests(config) -> dict:
    """field -> content digest, for every path field the run reads."""
    out = {}
    if config.templates_overlay is not None:
        out["templates_overlay"] = _file_digest(config.templates_overlay)
    for name in ("from_network", "from_external", "from_external_loads"):
        value = getattr(config, name)
        if value is not None:
            out[name] = _file_digest(value)
    if config.from_dispatch is not None:
        src = Path(config.from_dispatch)
        out["from_dispatch"] = {n: _file_digest(src / n) for n in _DISPATCH_FILES}
    return out


def run_inputs(config) -> dict:
    """The record of what a run of `config` computes from, as JSON data.

    `{"version", "config", "sources"}`: `config` is the config's values minus
    its path fields (and minus `hours`/`window`/`overlap` when a dispatch
    source brings its own); `sources` maps each path field the run reads to
    its content digest (None when the file is missing).
    """
    values = config.to_json()
    has_source = any(values.get(n) is not None
                     for n in ("from_dispatch", "from_network", "from_external"))
    ignored = set(_PATH_FIELDS) | (set(_SOURCE_DESCRIBED) if has_source else set())
    kept = {k: v for k, v in sorted(values.items()) if k not in ignored}
    # Which source kind is set is a value, even though its path is not: a
    # study switched from its own dispatch to a network computes another run.
    kept["dispatch_source"] = next(
        (n for n in ("from_dispatch", "from_network", "from_external") if values.get(n) is not None),
        None,
    )
    digest = hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()
    return {"version": RECORD_VERSION, "config": digest, "sources": _source_digests(config)}


def write_record(outdir, config) -> None:
    """Write `run_inputs(config)` into `outdir`, the first thing a run does."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / INPUTS_RECORD).write_text(json.dumps(run_inputs(config), indent=2))


def read_record(outdir):
    """The run's own record, or None when there is none or it is unreadable."""
    try:
        data = json.loads((Path(outdir) / INPUTS_RECORD).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != RECORD_VERSION:
        return None
    if not isinstance(data.get("sources"), dict):
        return None
    return data


def compare(outdir, inputs: dict) -> tuple:
    """`(freshness, stale_inputs)` of the run in `outdir` against `inputs`.

    `freshness` is `"current"`, `"stale"`, or `"unknown"` when the run has no
    readable record (never started, or made before runs recorded one).
    `stale_inputs` names what changed: `"config"`, or a path field
    (`"templates_overlay"`, `"from_network"`, ...) whose file differs, appeared
    or went missing.
    """
    record = read_record(outdir)
    if record is None:
        return "unknown", []
    changed = []
    if record.get("config") != inputs.get("config"):
        changed.append("config")
    then, now = record["sources"], inputs.get("sources", {})
    changed += [name for name in _PATH_FIELDS if name in then or name in now
                if then.get(name) != now.get(name)]
    return ("stale" if changed else "current"), changed
