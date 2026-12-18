"""
DC 10a: the control-settings sheet of the intent-comparison row the user picked, kept in the project folder.

The sheet (`control_settings.FORMAT`) is built by the sizing loop of a converged intent and travels on the row
in the comparison's in-memory record (`intent_jobs`). `choose` copies the picked row's sheet to
``<project>/control_settings/`` with the comparison's input fingerprint. It is the only writer: the sheet is
never rebuilt from the current hub, so it cannot disagree with the comparison the user saw (GK A).

`stale` reads the copy against a campus run: ``"fresh"``, ``"stale"`` or ``"unknown"`` (unknown is never read
as fresh).

Nothing here imports a router.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from services import control_settings
from services.atomic_io import atomic_write_bytes

SUBDIR = "control_settings"
CHOSEN_FILE = "chosen.json"
SHEET_JSON = "control_settings.json"
SHEET_CSV = "control_settings.csv"

FORMAT = (
    "chosen_sheet v1. chosen.json holds {format, job_id, intent, status, outcome, sheet_ok, sheet_flag_count, "
    "row, fingerprint, comparison_started_at, chosen_at, files}. row is the picked intent-comparison row without "
    "its sheet; fingerprint is {network_sha256, grid_code, inputs_sha256} of the comparison (network_sha256 is "
    "the full-file sha256 of the project's saved network.nc that ran, null when it could not be pinned); files "
    "maps control_settings.json and control_settings.csv (the sheet, control_settings v1) to their sha256."
)

FRESH, STALE, UNKNOWN = "fresh", "stale", "unknown"

#: One pick writes at a time in this process, so two overlapping picks never mix their files. Across processes
#: the sha256 check in `read_chosen` fails closed: mixed files read unreadable, never as either pick.
_WRITE_LOCK = threading.Lock()


class ChooseRefusal(ValueError):
    """The pick cannot be kept; `status` is the HTTP code the route answers with."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class ChosenUnreadable(ValueError):
    """chosen.json or a sheet file it names cannot be read, or no longer matches its recorded sha256."""


def fingerprint(
    *, network_sha256: str | None, grid_code: str | None, request: dict
) -> dict:
    """The comparison's input fingerprint. `request` is what the run was asked and resolved (intents, critical
    load, inputs used): kept as its sha256 for audit only; `stale` reads the network and the grid code."""
    canonical = json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    return {
        "network_sha256": network_sha256,
        "grid_code": grid_code,
        "inputs_sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def sheet_dir(project_dir) -> Path:
    return Path(project_dir) / SUBDIR


def choose(project_dir, record: dict | None, intent: str) -> dict:
    """Keep the sheet of `intent`'s row in the comparison `record` (`intent_jobs.snapshot`); returns chosen.json.

    Refuses (409) an unknown comparison or one that is not done, (404) an intent the comparison did not run and
    (422) a row with no sheet (not converged). The sheet files are written first and chosen.json last, each
    atomically, so a failure leaves the previous pick whole and readable or unreadable, never half-new."""
    if record is None:
        raise ChooseRefusal(
            "That comparison is no longer held: run the comparison again, then pick a row.",
            409,
        )
    if record.get("status") != "done":
        raise ChooseRefusal(
            f"The comparison is {record.get('status')}: pick a row once it is done.",
            409,
        )
    row = next((r for r in record.get("rows") or [] if r.get("intent") == intent), None)
    if row is None:
        raise ChooseRefusal(f"The comparison has no intent {intent}.", 404)
    sheet = row.get("sheet")
    if row.get("status") != "converged" or not isinstance(sheet, dict):
        raise ChooseRefusal(
            f"Intent {intent} did not converge, so it has no control-settings sheet to keep.",
            422,
        )

    d = sheet_dir(project_dir)
    chosen = {
        "format": FORMAT,
        "job_id": record.get("job_id"),
        "intent": intent,
        "status": row.get("status"),
        "outcome": row.get("outcome"),
        "sheet_ok": bool(sheet.get("ok")),
        "sheet_flag_count": len(sheet.get("flags") or []),
        # DC chain 19: the BESS requirement table stays out of the pick record (GK A F7); its route serves it.
        "row": {k: v for k, v in row.items() if k not in ("sheet", "bess_requirement")},
        "fingerprint": record.get("fingerprint"),
        "comparison_started_at": record.get("started_at"),
        "chosen_at": time.time(),
    }
    with _WRITE_LOCK:
        d.mkdir(parents=True, exist_ok=True)
        written = control_settings.write_sheet_files(
            sheet, d / SHEET_JSON, d / SHEET_CSV
        )
        # The sha256 of the bytes on disk, which `read_chosen` checks.
        chosen["files"] = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in written
        }
        atomic_write_bytes(
            d / CHOSEN_FILE, (json.dumps(chosen, indent=2) + "\n").encode("utf-8")
        )
    return chosen


def read_chosen(project_dir) -> dict | None:
    """chosen.json, or None when no row was picked. ChosenUnreadable when it or a sheet file it names cannot
    be read or no longer matches the sha256 it recorded (a pick interrupted between its writes)."""
    d = sheet_dir(project_dir)
    path = d / CHOSEN_FILE
    if not path.exists():
        return None
    try:
        chosen = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(chosen, dict) or chosen.get("format") != FORMAT:
            raise ChosenUnreadable(
                "The picked control-settings sheet is of another format: pick the row again."
            )
        if not isinstance(chosen.get("fingerprint"), dict):
            raise ChosenUnreadable(
                "The picked control-settings sheet has no fingerprint: pick the row again."
            )
        files = chosen["files"]
        for name in (SHEET_JSON, SHEET_CSV):
            if hashlib.sha256((d / name).read_bytes()).hexdigest() != files[name]:
                raise ChosenUnreadable(
                    f"{name} no longer matches the picked row: pick the row again."
                )
    except ChosenUnreadable:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ChosenUnreadable(
            f"The picked control-settings sheet cannot be read: {exc}"
        ) from exc
    return chosen


def stale(
    chosen: dict | None, *, network_sha256: str | None, grid_code: str | None
) -> str:
    """The picked sheet against a campus run whose manifest holds `network_sha256` and was held to `grid_code`.

    ``"stale"`` when either is known on both sides and differs (the sheet's limits depend on the grid code);
    else ``"unknown"`` when any of them is missing (no pick, an unpinned network, no manifest or grid code);
    else ``"fresh"``."""
    fp = chosen.get("fingerprint") if isinstance(chosen, dict) else None
    if not isinstance(fp, dict):
        return UNKNOWN
    pairs = [
        (fp.get("network_sha256"), network_sha256),
        (fp.get("grid_code"), grid_code),
    ]
    if any(a is not None and b is not None and a != b for a, b in pairs):
        return STALE
    if any(a is None or b is None for a, b in pairs):
        return UNKNOWN
    return FRESH


def state(project_dir, *, network_sha256: str | None, grid_code: str | None) -> str:
    """`stale` of the project's pick as read from disk: ``"unknown"`` when there is none or it is unreadable."""
    try:
        return stale(
            read_chosen(project_dir), network_sha256=network_sha256, grid_code=grid_code
        )
    except ChosenUnreadable:
        return UNKNOWN
