"""
Pack read-back (GC-07 part 5): judge the per-case results of a test pack.

A pack is a directory written by a pack writer (GC-06 ``pscad_emt``, GC-27
``psse``): its ``manifest.json`` lists every other file with its SHA-256 and a
``data_hash`` over them (``test_battery.files_hash``), and every listed file
must be present with those bytes (``pscad_emt`` version 1, written before
GC-27, has only its battery and ratings checked); ``battery.json`` holds the GC-04 test battery (contract version in
``test_battery.CONTRACT_VERSION``); the tool's results land in ``results/``,
one per case id:

- PSCAD: ``<case_id>.inf`` with ``<case_id>.out`` or ``<case_id>_01.out``,
  ``_02.out``, ... (both namings present is ambiguous and refused);
- any tool: ``<case_id>.csv`` with the contract channel names
  (``channels.read_csv``).

``judge_pack(pack_dir, profile, ratings)`` binds the battery to the manifest
(its SHA-256 must be the manifest's entry), maps each battery case to a judge
case and returns one judgment per case id. A case with no result file, or
whose file lacks a contract channel the case needs, is ``unknown``, never
``pass``. Every row carries the manifest's ``data_hash`` and the contract
version.

Battery kind to judge kind:

- ``fault_3ph`` / ``fault_1ph`` -> ``lvrt`` on ``v_poc_pu`` (positive-sequence
  voltage), ``t_clear = t_event_s + duration_s``. For a one-phase fault the
  rows say per-phase ride-through is not judged.
- ``v_step`` / ``q_step`` / ``p_step`` -> ``setpoint_step`` on ``v_poc_pu`` /
  ``q_poc_mvar`` / ``p_poc_mw``; the target is the battery's commanded step,
  the pre-step mean plus ``step_pu``, and the rows say so.
- ``f_step`` -> ``frequency_step`` on ``f_hz`` and ``p_poc_mw``.
- ``flat``, ``f_ramp``, ``phase_jump`` -> not judged by GC-07 (no rows, so
  ``unknown``).

A record that ends more than one of its steps before the case's ``t_end_s`` is
truncated: every pass in it becomes ``unknown``, and so does a failure that only
says "not reached by the end of the record" before the check's own time limit is
over. A violation the record shows stays ``fail``, also when the record ends
too early for the case to be judged (before the fault clears).

MW and Mvar channels become pu of the plant's rated active and apparent power
(``Ratings``); a case that needs a rating the caller has not given is
``unknown``. A pack written with ratings (GC-13: ``ratings.json``, listed with
its SHA-256 and repeated in the manifest) is judged on them, with no caller
input; a caller's ``Ratings`` that differ from them are refused, and every P-
and Q-based row and the header name the ``rating_source``.

Stays connected (GC-12). Every judged case gets a ``stays_connected``
obligation row. Under contract version 2 it reads the result's ``connected``
channel (unit ``status``; the PoC breaker status); an empty cell of a CSV
``connected`` column is a sample not read. Under version 1 the contract has
no such channel, so the row is ``unknown`` ("no connected channel (contract
v1)") and no case passes; a ``connected`` column in a version-1 result is not
read. A missing column, a unit other than ``status`` or a value other than
0/1 makes the row or the case ``unknown`` with the reason, never ``pass``.
A PSS/E script's ``<case_id>.status.txt`` (its failed status polls) is the
case's own file, not an extra one; its lines go into the ``stays_connected``
row's detail as a reason and are never read as samples.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
from pathlib import Path

import numpy as np

from gridspine.handoff.psspy_scripts import STATUS_SIDECAR
from gridspine.handoff.test_battery import (
    CONNECTED,
    CONTRACT_VERSIONS,
    RATING_KEYS,
    RATINGS_JSON,
    PackRatings,
    cases_from_json,
    contract_channels,
    file_sha256,
    files_hash,
    ratings_from_json,
)
from gridspine.readback.channels import (
    ChannelFrame,
    read_csv,
    read_pscad,
    refuse_status_marker,
)
from gridspine.readback.judge import (
    FAIL,
    PASS,
    PRE_WINDOW_S,
    UNKNOWN,
    case_status,
    judge,
)
from gridspine.schema.chain import check_fingerprint, check_stage
from gridspine.schema.contracts import ContractError, quoted

MANIFEST = "manifest.json"
BATTERY_JSON = "battery.json"
RESULTS_DIR = "results"
#: How many characters of a status sidecar a detail quotes before it marks the rest truncated.
POLL_LOG_CHARS = 2000
#: Pack kinds and versions this reader knows.
KNOWN_PACKS = {"pscad_emt": ("1", "2"), "psse": ("1",)}
#: packs written before GC-27 hashed each file's text, not its bytes on disk (a
#: Windows write may differ), so only ``battery.json`` and ``ratings.json`` are
#: checked for them, as before; every other known pack has each file checked
LEGACY_PACKS = {("pscad_emt", "1")}
#: the system cases' file (DC 47, ``psse_pack.SYSTEM_JSON``)
SYSTEM_JSON = "system_cases.json"
#: its .dyr (``psse_pack.SYSTEM_DYR``)
SYSTEM_DYR = "dispatch_points.dyr"
_ID = re.compile(r"[a-z0-9_]{1,64}")
_NO_RAW = object()  # equal to no RAW name
#: Channel-contract versions this reader knows.
KNOWN_CONTRACT_VERSIONS = CONTRACT_VERSIONS
NOT_JUDGED = ("flat", "f_ramp", "phase_jump")
#: Per battery kind, the checks that read active power: a genset without a governor keeps a constant power, so in a
#: pack that is ``incomplete`` they are no pass.
POWER_ROWS = {
    "fault_3ph": ("active_power_recovery", "active_power_ramp"),
    "fault_1ph": ("active_power_recovery", "active_power_ramp"),
    "p_step": ("rise_time", "settling_time", "overshoot"),
    "f_step": ("droop",),
}
NO_CONNECTED = "no connected channel (contract v1)"
CONNECTED_READ = (
    "stays_connected is judged from the contract's 'connected' channel "
    "(PoC breaker status; breaker status only)"
)
#: Checks whose limit is a time after ``t_event`` or ``t_clear``: on a truncated
#: record "not reached yet" is a violation only once that time is recorded.
DEADLINE_FROM = {
    "active_power_recovery": "t_clear",
    "rise_time": "t_event",
    "settling_time": "t_event",
}
ONE_PHASE = "positive-sequence voltage; per-phase ride-through not judged"


@dataclasses.dataclass(frozen=True)
class Ratings:
    """
    The plant's rated active (MW) and apparent (MVA) power, each with its source.

    ``mw_missing`` may say why there is no rated active power.
    """

    rated_mw: float | None = None
    mw_source: str = ""
    rated_mva: float | None = None
    mva_source: str = ""
    mw_missing: str = ""

    def __post_init__(self):
        if self.mw_missing and self.rated_mw is not None:
            raise ContractError("mw_missing is only for a missing rated_mw")
        for value, source, name in (
            (self.rated_mw, self.mw_source, "rated_mw"),
            (self.rated_mva, self.mva_source, "rated_mva"),
        ):
            if value is None:
                continue
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ContractError(
                    f"{name} must be a finite number > 0, got {value!r}"
                )
            if not isinstance(source, str) or not source.strip():
                raise ContractError(f"{name} needs a stated source")


def _sha256(path: Path) -> str:
    return file_sha256(path.read_bytes())


def _text(path: Path) -> str:
    """The file's text, refused by name when its bytes are not UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ContractError(f"{path.name} is not UTF-8: {exc.reason}") from None


def _read_object(path: Path) -> dict:
    """
    The JSON object in ``path``; anything else is refused by name: bytes that
    are not UTF-8, text that is not JSON, a number too long to convert, and
    values nested too deep to read.
    """
    text = _text(path)
    try:
        doc = json.loads(text)
    except RecursionError:
        raise ContractError(
            f"{path.name} does not parse: it is nested too deep"
        ) from None
    except ValueError as exc:  # not JSON, or a number too long
        raise ContractError(f"{path.name} does not parse: {exc}") from None
    if not isinstance(doc, dict):
        raise ContractError(f"{path.name} is not an object")
    return doc


def read_manifest(pack_dir) -> dict:
    """
    The pack's manifest, checked.

    A known pack and contract version, ``battery.json`` matching its SHA-256
    entry, and, except for a :data:`LEGACY_PACKS` pack, every other listed file
    inside the pack and matching its entry (GC-27): a missing or changed file
    is refused by name.
    """
    pack_dir = Path(pack_dir)
    path = pack_dir / MANIFEST
    if not path.is_file():
        raise ContractError(
            f"{pack_dir}: no {MANIFEST}; a pack is read through its manifest"
        )
    manifest = _read_object(path)
    pack, version = manifest.get("pack"), manifest.get("pack_version")
    if not isinstance(pack, str) or version not in KNOWN_PACKS.get(pack, ()):
        raise ContractError(
            f"pack {quoted(pack)} version {quoted(version)} is not one this reader knows: "
            f"{KNOWN_PACKS}"
        )
    contract = manifest.get("contract_version")
    if contract not in KNOWN_CONTRACT_VERSIONS:
        raise ContractError(
            f"contract_version {quoted(contract)} is not one this reader knows: "
            f"{list(KNOWN_CONTRACT_VERSIONS)}"
        )
    files = manifest.get("files")
    data_hash = manifest.get("data_hash")
    if not isinstance(files, dict) or not isinstance(data_hash, str) or not data_hash:
        raise ContractError(f"{MANIFEST} needs files {{name: sha256}} and a data_hash")
    battery = pack_dir / BATTERY_JSON
    if BATTERY_JSON not in files:
        raise ContractError(f"{MANIFEST} lists no {BATTERY_JSON}")
    if not battery.is_file():
        raise ContractError(f"{pack_dir}: {BATTERY_JSON} is missing")
    if _sha256(battery) != files[BATTERY_JSON]:
        raise ContractError(
            f"{BATTERY_JSON}'s SHA-256 is not the manifest's entry: the battery "
            "is not the one this pack was written with"
        )
    pack_ratings(pack_dir, manifest)  # a ratings file that is not bound is refused here
    if (pack, version) not in LEGACY_PACKS:
        for name, sha in sorted(files.items()):
            _check_listed(pack_dir, name, sha)
    if "chain_fingerprint" in manifest:
        check_fingerprint(MANIFEST, manifest["chain_fingerprint"])
    if (
        "chain_stage" in manifest
    ):  # DC 50; a DC 47 pack cites its record by the fingerprint alone
        check_stage(MANIFEST, manifest["chain_stage"])
    if SYSTEM_JSON in files or {"system_cases", "dispatch_points"} & set(manifest):
        # DC 47: only a pack written with system cases has any of them
        if (
            pack,
            version,
        ) in LEGACY_PACKS:  # its files are not checked, and none has any
            raise ContractError(
                f"{MANIFEST}: a {pack} version {version} pack has no system cases"
            )
        _check_system_cases(pack_dir, manifest)
    else:
        _refuse_stripped(pack_dir, pack, files)
    if "chain_stage" in manifest and "chain_fingerprint" not in manifest:
        raise ContractError(f"{MANIFEST}: chain_stage without a chain_fingerprint")
    return manifest


def _plain(name) -> str:
    """An id as the writer makes them, or anything else quoted."""
    return name if _ID.fullmatch(name) else quoted(name)


def _refuse_stripped(pack_dir, pack, files) -> None:
    """
    Refuse a pack whose manifest states no system cases while their files are
    still there: ``system_cases.json`` beside the manifest, or a listed script,
    dispatch-point RAW or playback CSV of one. The manifest is not signed, so a
    pack from which every such file and entry was removed reads as one without
    system cases; nothing inside it can prove otherwise. Files under
    ``results/`` are the engineer's and are not looked at.
    """
    files = files if pack == "psse" else ()  # the only pack with system cases
    left = [n for n in files if n.endswith(".playback.csv")]
    left += [n for n in files if n.startswith("dp_") and n.endswith(".raw")]
    left += [n for n in files if n == SYSTEM_DYR]
    scripts = [n for n in files if n.startswith("run_") and n.endswith(".py")]
    if scripts:
        battery = {
            f"run_{c.case_id}.py"
            for c in cases_from_json(_text(pack_dir / BATTERY_JSON))
        }
        left += [n for n in scripts if n not in battery]
    if (pack_dir / SYSTEM_JSON).exists():
        left.append(SYSTEM_JSON)
    if left:
        raise ContractError(
            f"{MANIFEST} states no system cases, but the pack holds {quoted(sorted(left)[0])}, "
            "a system case's file"
        )


_POINT_KEYS = ("period", "hour", "network_sha256")


def _check_system_cases(pack_dir, manifest) -> None:
    """
    Each system case's RAW and playback CSV are the pack's listed files, by the
    SHA-256 its ``dispatch_points`` and ``playback`` entries give, and both
    objects and the fingerprint are ``system_cases.json``'s (DC 47); each case's
    script is listed; anything else is refused by name.
    """
    files, points = manifest["files"], manifest.get("dispatch_points")
    cases = manifest.get("system_cases")
    if not isinstance(cases, dict) or not isinstance(points, dict):
        raise ContractError(
            f"{MANIFEST} needs a system_cases and a dispatch_points object"
        )

    def bound(where, entry, key):
        name = entry.get(key) if isinstance(entry, dict) else None
        if not isinstance(name, str) or name not in files:
            raise ContractError(
                f"{MANIFEST}: {where} names {quoted(name)}, which is not a listed file"
            )
        if entry.get("sha256") != files[name]:
            raise ContractError(
                f"{MANIFEST}: {where}: the SHA-256 of {name} is not its files entry"
            )
        return name

    raws = {}
    for p, e in points.items():
        where = f"dispatch point {_plain(p)}"
        raws[p] = bound(where, e, "raw")
        for key, kind in zip(_POINT_KEYS, (int, int, str)):
            if type(e.get(key)) is not kind:
                raise ContractError(
                    f"{MANIFEST}: {where} states no {key}: {quoted(e.get(key))}"
                )
    for cid, case in cases.items():
        where = f"system case {_plain(cid)}"
        outputs = case.get("outputs") if isinstance(case, dict) else None
        if not isinstance(outputs, list) or not all(
            isinstance(f, str) for f in outputs
        ):
            raise ContractError(f"{MANIFEST}: {where} is not a case entry")
        if case.get("grid_corner") not in ("minimum", "maximum"):
            raise ContractError(
                f"{MANIFEST}: {where} states no grid corner ({quoted(case.get('grid_corner'))}); "
                "write the pack again"
            )
        if f"run_{cid}.py" not in files:
            raise ContractError(
                f"{MANIFEST} lists no run_{_plain(cid)}.py, {where}'s script"
            )
        point = case.get("dispatch_point")
        if not isinstance(point, str) or case.get("raw") != raws.get(point, _NO_RAW):
            raise ContractError(
                f"{MANIFEST}: {where} runs on {quoted(case.get('raw'))}, not on the RAW of its "
                f"dispatch point {quoted(point)}"
            )
        if case.get("playback") is not None or case.get("kind") == "load_playback":
            bound(f"{where}: playback", case.get("playback"), "file")
            source = case["playback"].get("source")
            if not isinstance(source, dict):
                raise ContractError(
                    f"{MANIFEST}: {where}: playback names no source; write the pack again"
                )
            for key in _POINT_KEYS:
                if source.get(key) != points[point][key]:
                    raise ContractError(
                        f"{MANIFEST}: {where}: the playback's {key} {quoted(source.get(key))} is "
                        f"not its dispatch point's {quoted(points[point][key])}"
                    )
    if SYSTEM_JSON not in files:
        raise ContractError(f"{MANIFEST} lists no {SYSTEM_JSON}")
    written = _read_object(pack_dir / SYSTEM_JSON)
    for key in ("dispatch_points", "system_cases", "chain_fingerprint", "chain_stage"):
        if manifest.get(key) != written.get(key):
            raise ContractError(f"{MANIFEST}: {key} differs from {SYSTEM_JSON}")


def _check_listed(pack_dir: Path, name, sha) -> None:
    """
    One ``files`` entry (GC-27): a plain name inside the pack whose bytes are
    its SHA-256, or a ContractError naming it.
    """
    if not isinstance(name, str) or not isinstance(sha, str):
        raise ContractError(
            f"{MANIFEST}: files entry {quoted(name)}: {quoted(sha)} is not name: sha256"
        )
    parts = Path(name).parts
    if (
        not parts
        or Path(name).is_absolute()
        or ".." in parts
        or not name.isprintable()  # NUL and lone surrogates name no file
        or len(name) > 255
        or "\\" in name
    ):
        raise ContractError(
            f"{MANIFEST} lists {quoted(name)}, which is not a file inside the pack"
        )
    path = pack_dir / name
    if not path.resolve().is_relative_to(pack_dir.resolve()):  # e.g. a symlink out
        raise ContractError(
            f"{MANIFEST} lists {name!r}, which is not a file inside the pack"
        )
    if not path.is_file():
        raise ContractError(f"{pack_dir}: {name} is listed in {MANIFEST} but missing")
    if _sha256(path) != sha:
        raise ContractError(
            f"{name}'s SHA-256 is not the manifest's entry: the file is not the one "
            "this pack was written with"
        )


def pack_ratings(pack_dir, manifest) -> PackRatings | None:
    """
    The ratings a pack was written with (GC-13), or None for a pack with none.

    ``ratings.json`` must match its SHA-256 entry, the ``data_hash`` must be
    the hash of the file list (so it binds the ratings; checked for a rated
    pack only, an unrated one reads as before), and the manifest's copy of its keys must equal it; a manifest that
    carries a rating key without the file is refused.
    """
    pack_dir = Path(pack_dir)
    files = manifest["files"]
    stated = sorted(k for k in RATING_KEYS if k in manifest)
    if RATINGS_JSON not in files:
        if stated:
            raise ContractError(
                f"{MANIFEST} states {stated} but lists no {RATINGS_JSON}: the ratings "
                "are not under the pack's data_hash"
            )
        return None
    path = pack_dir / RATINGS_JSON
    if not path.is_file():
        raise ContractError(f"{pack_dir}: {RATINGS_JSON} is missing")
    if _sha256(path) != files[RATINGS_JSON]:
        raise ContractError(
            f"{RATINGS_JSON}'s SHA-256 is not the manifest's entry: the ratings "
            "are not the ones this pack was written with"
        )
    if _files_hash(files) != manifest["data_hash"]:
        raise ContractError(
            f"{MANIFEST}'s data_hash is not the hash of its file list: the ratings "
            "are not bound by it"
        )
    ratings = ratings_from_json(_text(path))
    if {k: manifest.get(k) for k in RATING_KEYS} != ratings.as_dict():
        raise ContractError(f"{MANIFEST}'s ratings differ from {RATINGS_JSON}'s")
    return ratings


#: the ``data_hash`` recipe every pack writer uses (``test_battery.files_hash``)
_files_hash = files_hash


def _pscad_result(inf, outs) -> ChannelFrame:
    """A PSCAD result; it has no blank cells, so no status sample may read as one."""
    frame = read_pscad(inf, outs)
    if CONNECTED in frame and frame.units[CONNECTED] == "status":
        refuse_status_marker(frame.channel(CONNECTED), CONNECTED, inf.name)
    return frame


def _result_files(results: Path, case_id: str):
    """``(reader, label)`` for the case's result, or ``None`` when there is none."""
    inf = results / f"{case_id}.inf"
    single = results / f"{case_id}.out"
    numbered = sorted(results.glob(f"{case_id}_[0-9][0-9].out"))
    csv = results / f"{case_id}.csv"
    found = []
    if inf.is_file():
        if single.is_file() and numbered:
            raise ContractError(
                f"{case_id}: both {single.name} and {numbered[0].name}... are present; "
                "which run is the result is ambiguous"
            )
        outs = [single] if single.is_file() else None
        found.append((lambda: _pscad_result(inf, outs), inf.name))
    if csv.is_file():
        found.append((lambda: read_csv(csv, blank_status=(CONNECTED,)), csv.name))
    if len(found) > 1:
        raise ContractError(
            f"{case_id}: both a PSCAD and a CSV result are present; which is the result "
            "is ambiguous"
        )
    return found[0] if found else None


def _pu(frame: ChannelFrame, name: str, unit: str, rating, label: str, missing=""):
    """Channel ``name`` in pu of ``rating``, or the reason it cannot be."""
    if name not in frame:
        return None, f"the result has no {name!r} channel"
    if frame.units[name] != unit:
        return None, f"{name!r} is in {frame.units[name]!r}, expected {unit!r}"
    if rating is None:
        return None, missing or f"no {label} given: {name!r} cannot be put in pu"
    return frame.channel(name) / rating, ""


def _pre_mean(frame: ChannelFrame, values, t_event: float, window: float):
    sel = (frame.time >= t_event - window) & (frame.time < t_event)
    return float(np.mean(values[sel])) if sel.any() else None


def _p_base(ratings: Ratings) -> str:
    return (
        f"rated P = {ratings.mw_source}"
        if ratings.rated_mw is not None
        else ratings.mw_missing or "no rated P"
    )


def _mva_base(ratings: Ratings) -> str:
    return (
        f"rated MVA = {ratings.mva_source}"
        if ratings.rated_mva is not None
        else "no rated MVA"
    )


def _bases(ratings: Ratings, own: PackRatings | None) -> tuple:
    """
    ``(p_base, q_base)``: the text a P- and a Q-based row carries. A rated
    pack names each value with its ``rating_source``, so a reader sees it is
    stated, not derived from the campus; an unrated one keeps the text it had
    before GC-13 (no Q text).
    """
    if own is None:
        return _p_base(ratings), None
    where = f"{own.rating_source}; pack {RATINGS_JSON}"
    return (
        f"rated P {own.rated_mw:g} MW = {where}",
        f"rated MVA {own.rated_mva:g} MVA = {where}",
    )


def _unknown_case(case_id, kind, why) -> dict:
    return {
        "case_id": case_id,
        "kind": kind,
        "status": UNKNOWN,
        "rows": [],
        "detail": why,
    }


def _connected_why(frame: ChannelFrame, contract_version: str):
    """Why the result's ``connected`` channel cannot be read, or None."""
    if CONNECTED not in contract_channels(contract_version):
        return NO_CONNECTED
    if CONNECTED not in frame:
        return f"the result has no {CONNECTED!r} channel"
    if frame.units[CONNECTED] != "status":
        return f"{CONNECTED!r} is in {frame.units[CONNECTED]!r}, expected 'status'"
    return None


def _truncated(frame: ChannelFrame, t_end_s: float) -> str:
    """
    Why the record is not the whole case, or "": it ends more than one of its
    own (median) steps before ``t_end_s``. The battery states no solver step;
    the runs write a sample every step or coarser, so the record's is the larger.
    """
    end = float(frame.time[-1])
    step = float(np.median(np.diff(frame.time)))
    if end >= t_end_s - step * (1 + 1e-6):
        return ""
    return f"the record ends at {end:g} s, before the case's end at {t_end_s:g} s"


def _seen(row: dict, jc: dict, end: float) -> bool:
    """Whether a failed row's violation lies inside a record that ends at ``end``."""
    if row["check"] == "droop":  # read off the end-of-record mean
        return False
    if row["measured"] is not None:
        return True
    if row["check"] == "active_power_ramp":  # no recovery yet, so no rate
        return False
    start = DEADLINE_FROM.get(row["check"])
    return start is None or end >= jc[start] + row["limit"]


def _judge_cut(view: ChannelFrame, jc: dict, profile: dict, t_end_s: float, why):
    """
    The judgment of a record too short for ``judge``: only the violations it
    shows. The last sample is held to ``t_end_s`` so the case can be read, and
    every row but a failure timed inside the record is dropped. Raises ``why``
    when there is none.
    """
    held = ChannelFrame(
        np.append(view.time, t_end_s),
        {k: np.append(v, v[-1]) for k, v in view.channels.items()},
        view.units,
        view.source,
    )
    result = judge(held, jc, profile)
    result["rows"] = [
        row
        for row in result["rows"]
        if row["status"] == FAIL
        and row["check"] in ("voltage_within_curve", "stays_connected")
        and row["at_s"] <= view.time[-1]
    ]
    if not result["rows"]:
        raise why
    return result


def _judge_one(
    case,
    frame: ChannelFrame,
    profile: dict,
    ratings: Ratings,
    contract_version: str,
    bases: tuple,
) -> dict:
    """The judgment of one battery case on its result frame; ``bases`` from ``_bases``."""
    channels, units = {}, {}
    p = case.params
    # judge default pre-window; stays_connected is an obligation on every kind (GK A2 D-2)
    jc = {"id": case.case_id, "t_event": case.t_event_s, "connected_required": True}
    note = ""
    p_rows = ()  # the checks that read P in pu of the rated P
    q_rows = ()  # the checks that read Q in pu of the rated MVA

    def take(role, values, unit):
        name = role.upper()
        channels[name], units[name] = values, unit
        jc["channels"][role] = name

    jc["channels"] = {}
    need = []
    if case.kind in ("fault_3ph", "fault_1ph"):
        jc.update(kind="lvrt", t_clear=case.t_event_s + p["duration_s"])
        need = [("v_poc_pu", "pu")]
        for role, name in (("v1", "v_poc_pu"), ("iq", "iq_pu")):
            if name in frame:
                take(role, frame.channel(name), frame.units[name])
        pmw, _ = _pu(frame, "p_poc_mw", "MW", ratings.rated_mw, "rated P")
        if pmw is not None:
            take("p", pmw, "pu")
            p_rows = POWER_ROWS[case.kind]
        if case.kind == "fault_1ph":
            note = ONE_PHASE
    elif case.kind in ("v_step", "q_step", "p_step"):
        jc["kind"] = "setpoint_step"
        if case.kind == "v_step":
            if "v_poc_pu" not in frame:
                return _unknown_case(
                    case.case_id, case.kind, "the result has no 'v_poc_pu' channel"
                )
            if frame.units["v_poc_pu"] != "pu":
                return _unknown_case(
                    case.case_id,
                    case.kind,
                    f"'v_poc_pu' is in {frame.units['v_poc_pu']!r}, expected 'pu'",
                )
            y = frame.channel("v_poc_pu")
        else:
            name, unit, rating, label = (
                ("q_poc_mvar", "Mvar", ratings.rated_mva, "rated MVA")
                if case.kind == "q_step"
                else ("p_poc_mw", "MW", ratings.rated_mw, "rated P")
            )
            missing = ratings.mw_missing if case.kind == "p_step" else ""
            y, why = _pu(frame, name, unit, rating, label, missing)
            if y is None:
                return _unknown_case(case.case_id, case.kind, why)
        take("y", y, "pu")
        if case.kind == "p_step":
            p_rows = POWER_ROWS[case.kind]
        elif case.kind == "q_step":
            q_rows = ("rise_time", "settling_time", "overshoot")
        y0 = _pre_mean(frame, y, case.t_event_s, PRE_WINDOW_S)
        if y0 is None:
            return _unknown_case(
                case.case_id,
                case.kind,
                f"no sample in the {PRE_WINDOW_S:g} s before the step",
            )
        jc["target"] = y0 + p["step_pu"]
        note = (
            f"target {jc['target']:g} pu = pre-step mean {y0:g} pu over {PRE_WINDOW_S:g} s "
            f"+ the battery's commanded step_pu {p['step_pu']:g}"
        )
    elif case.kind == "f_step":
        jc["kind"] = "frequency_step"
        if "f_hz" not in frame:
            return _unknown_case(
                case.case_id, case.kind, "the result has no 'f_hz' channel"
            )
        pmw, why = _pu(
            frame, "p_poc_mw", "MW", ratings.rated_mw, "rated P", ratings.mw_missing
        )
        if pmw is None:
            return _unknown_case(case.case_id, case.kind, why)
        take("f", frame.channel("f_hz"), frame.units["f_hz"])
        take("p", pmw, "pu")
        p_rows = POWER_ROWS[case.kind]
    else:
        return _unknown_case(
            case.case_id, case.kind, f"kind {case.kind!r} is not judged by GC-07"
        )
    for name, unit in need:
        if name not in frame:
            return _unknown_case(
                case.case_id, case.kind, f"the result has no {name!r} channel"
            )
        if frame.units[name] != unit:
            return _unknown_case(
                case.case_id,
                case.kind,
                f"{name!r} is in {frame.units[name]!r}, expected {unit!r}",
            )
    why = _connected_why(frame, contract_version)
    if why is None:
        take("connected", frame.channel(CONNECTED), "status")
    view = ChannelFrame(frame.time, channels, units, frame.source)
    cut = _truncated(frame, case.t_end_s)
    try:
        result = judge(view, jc, profile)
    except ContractError as exc:
        if not cut:
            raise
        why = ContractError(f"{cut}; {exc}")
        result = _judge_cut(view, jc, profile, case.t_end_s, why)
        cut = f"{cut}; only the violations it shows are judged"
    for row in result["rows"]:
        if note:
            row["detail"] = f"{row['detail']}; {note}" if row["detail"] else note
        for rows, base in ((p_rows, bases[0]), (q_rows, bases[1])):
            if base is not None and row["check"] in rows:
                row["detail"] = f"{row['detail']}; {base}" if row["detail"] else base
        if row["check"] == "stays_connected" and why is not None:
            row["detail"] = f"{row['detail']}; {why}" if row["detail"] else why
    if cut:  # what the record does not show is neither met nor missed
        for row in result["rows"]:
            if row["status"] == PASS or (
                row["status"] == FAIL and not _seen(row, jc, float(frame.time[-1]))
            ):
                row["status"] = UNKNOWN
                row["detail"] = f"{cut}; {row['detail']}" if row["detail"] else cut
    result["kind"] = case.kind
    result["judge_kind"] = jc["kind"]
    result["detail"] = cut
    if ratings.mw_missing:
        for row in result["rows"]:
            if row["check"] == "active_power_recovery":
                row["detail"] = f"{row['detail']}; {ratings.mw_missing}"
                result["detail"] = (
                    f"{cut}; {ratings.mw_missing}" if cut else ratings.mw_missing
                )
    return result


def judge_pack(pack_dir, profile: dict, ratings: Ratings | None = None) -> dict:
    """
    ``{header, cases}``: the header names the pack, its ``data_hash``, the
    contract version, the ratings with their sources (and, for a pack written
    with ratings, its ``rating_source`` and ``campus_data_hash``) and the
    results files no case claimed; ``cases`` has one judgment per battery
    case id. A pack's own ratings are used when it has them; ``ratings``
    is then optional and refused when it differs from them.
    """
    if ratings is not None and not isinstance(ratings, Ratings):
        raise ContractError(f"ratings must be a Ratings, got {type(ratings).__name__}")
    pack_dir = Path(pack_dir)
    manifest = read_manifest(pack_dir)
    own = pack_ratings(pack_dir, manifest)
    if own is not None:
        mine = Ratings(
            own.rated_mw, own.rating_source, own.rated_mva, own.rating_source
        )
        if ratings is not None and ratings != mine:
            raise ContractError(
                f"the caller's ratings {dataclasses.asdict(ratings)} differ from the "
                f"pack's {dataclasses.asdict(mine)} ({RATINGS_JSON}); a pack is judged "
                "on the ratings it was written with"
            )
        ratings = mine
    elif ratings is None:
        ratings = Ratings()
    bases = _bases(ratings, own)
    battery = cases_from_json(_text(pack_dir / BATTERY_JSON))
    results = pack_dir / RESULTS_DIR
    cases = []
    for case in battery:
        if case.kind in NOT_JUDGED:
            cases.append(
                _unknown_case(
                    case.case_id,
                    case.kind,
                    f"kind {case.kind!r} is not judged by GC-07",
                )
            )
            continue
        found = _result_files(results, case.case_id) if results.is_dir() else None
        if found is None:
            cases.append(_unknown_case(case.case_id, case.kind, "no result file"))
            continue
        read, label = found
        try:
            frame = read()
        except ContractError as exc:
            cases.append(
                _unknown_case(case.case_id, case.kind, f"{label} unreadable: {exc}")
            )
            continue
        try:
            cases.append(
                _judge_one(
                    case, frame, profile, ratings, manifest["contract_version"], bases
                )
            )
        except ContractError as exc:
            cases.append(_unknown_case(case.case_id, case.kind, f"not judged: {exc}"))
    for c in cases:  # every case, judged or not, carries its status sidecar as a reason
        _add_poll_log(c, results, c["case_id"])
    stamp = {
        "data_hash": manifest["data_hash"],
        "contract_version": manifest["contract_version"],
    }
    for c in cases:
        if "incomplete" in manifest:
            _no_power_pass(c, _lacks(manifest["incomplete"]))
        c.update(stamp)
        c["status"] = case_status(c["rows"])
        for row in c["rows"]:
            row.update(stamp)
    ids = [c.case_id for c in battery]
    extra = sorted(
        f.name
        for f in (results.iterdir() if results.is_dir() else ())
        if not any(_claims(f.name, i) for i in ids)
    )
    header = {
        "pack": manifest["pack"],
        "pack_version": manifest["pack_version"],
        **stamp,
        "ratings": {  # why there is no rated P stands in rated_p_base
            k: v for k, v in dataclasses.asdict(ratings).items() if k != "mw_missing"
        },
        "rated_p_base": bases[0],
        "rated_mva_base": _mva_base(ratings) if own is None else bases[1],
        "connected": (
            CONNECTED_READ
            if CONNECTED in contract_channels(manifest["contract_version"])
            else NO_CONNECTED
        ),
        "extra_files": extra,
    }
    if "system_cases" in manifest:  # their results are not judged here (DC 47)
        outputs = {
            f
            for c in manifest["system_cases"].values()
            for f in c["outputs"]
            if isinstance(f, str)
        }
        header["extra_files"] = [
            f for f in extra if f"{RESULTS_DIR}/{f}" not in outputs
        ]
        header["system_case_results"] = [
            f for f in extra if f"{RESULTS_DIR}/{f}" in outputs
        ]
    if "incomplete" in manifest:
        header["incomplete"] = manifest["incomplete"]
    if own is not None:  # an unrated pack's header keeps master's keys (GK A R6)
        header["rating_source"] = own.rating_source
        header["campus_data_hash"] = own.campus_data_hash
    return {"header": header, "cases": cases}


def _lacks(incomplete: dict) -> str:
    """Why an ``incomplete`` pack passes no check on active power, short: which gensets lack what."""
    said = []
    for key, what in (("no_governor", "governor"), ("no_dynamics", "dynamic model")):
        if units := [str(u) for u in incomplete.get(key) or ()]:
            names = [f"“{u}”" for u in units[:5]]
            names += [f"{len(units) - 5} more"] if len(units) > 5 else []
            before = ", ".join(names[:-1])
            said.append(
                f"no {what} for {before + ' and ' if before else ''}{names[-1]}"
            )
    return f"Not judged: {', '.join(said) or 'the case is incomplete'}."


def _no_power_pass(case: dict, why: str) -> None:
    """
    A pass that rests on the active power becomes unknown, for the reason ``why``; a fail stays, and a case
    that fails keeps its own detail.
    """
    fails = any(row["status"] == FAIL for row in case["rows"])
    for row in case["rows"]:
        if row["check"] in POWER_ROWS.get(case["kind"], ()) and row["status"] == PASS:
            row["status"] = UNKNOWN
            row["detail"] = f"{row['detail']}; {why}" if row["detail"] else why
            if not fails:
                case["detail"] = why


def _add_poll_log(result: dict, results: Path, case_id: str) -> None:
    """
    Add the case's failed-poll sidecar (``<case_id>.status.txt``, written by the
    PSS/E scripts) to its ``stays_connected`` row, or to the case detail when
    there is no such row, as a reason: text, never read as a sample.
    """
    side = results / STATUS_SIDECAR.format(case_id=case_id)
    if not side.is_file():
        return
    try:
        lines = [ln.strip() for ln in side.read_text(encoding="utf-8").splitlines()]
    except (OSError, UnicodeDecodeError) as exc:
        lines = [f"unreadable ({exc})"]
    text = "; ".join(ln for ln in lines if ln)
    if not text:
        return
    if len(text) > POLL_LOG_CHARS:
        text = text[:POLL_LOG_CHARS] + f" ... (truncated, {len(text)} characters)"
    note = f"{side.name}: {text}"
    rows = [r for r in result["rows"] if r["check"] == "stays_connected"]
    for row in rows:
        row["detail"] = f"{row['detail']}; {note}" if row["detail"] else note
    if not rows:
        result["detail"] = f"{result['detail']}; {note}" if result["detail"] else note


def _claims(name: str, case_id: str) -> bool:
    if name == STATUS_SIDECAR.format(case_id=case_id):
        return True
    stem = name.rsplit(".", 1)[0]
    if name.endswith((".inf", ".csv", ".out")) and stem == case_id:
        return True
    return (
        name.endswith(".out")
        and stem.startswith(f"{case_id}_")
        and stem[len(case_id) + 1 :].isdigit()
        and len(stem) == len(case_id) + 3
    )


def status_counts(judgment: dict) -> dict:
    """``{pass, fail, unknown}`` case counts of a :func:`judge_pack` result."""
    counts = {"pass": 0, "fail": 0, "unknown": 0}
    for c in judgment["cases"]:
        counts[c["status"]] += 1
    return counts
