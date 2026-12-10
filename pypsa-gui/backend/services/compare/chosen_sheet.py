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
import time
from pathlib import Path

from services import control_settings
from services.atomic_io import atomic_write_text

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


class ChooseRefusal(ValueError):
    """The pick cannot be kept; `status` is the HTTP code the route answers with."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class ChosenUnreadable(ValueError):
    """chosen.json or a sheet file it names cannot be read, or no longer matches its recorded sha256."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint(*, network_sha256: str | None, grid_code: str | None, request: dict) -> dict:
    """The comparison's input fingerprint. `request` is what the run was asked and resolved (intents, critical
    load, inputs used): kept as its sha256 for audit only; `stale` reads the network and the grid code."""
    canonical = json.dumps(request, sort_keys=True, separators=(",", ":"), default=str)
    return {"network_sha256": network_sha256, "grid_code": grid_code, "inputs_sha256": _sha256_text(canonical)}


def sheet_dir(project_dir) -> Path:
    return Path(project_dir) / SUBDIR


def choose(project_dir, record: dict | None, intent: str) -> dict:
    """Keep the sheet of `intent`'s row in the comparison `record` (`intent_jobs.snapshot`); returns chosen.json.

    Refuses (409) an unknown comparison or one that is not done, (404) an intent the comparison did not run and
    (422) a row with no sheet (not converged). The sheet files are written first and chosen.json last, each
    atomically, so a failure leaves the previous pick whole and readable or unreadable, never half-new."""
    if record is None:
        raise ChooseRefusal("That comparison is no longer held: run the comparison again, then pick a row.", 409)
    if record.get("status") != "done":
        raise ChooseRefusal(f"The comparison is {record.get('status')}: pick a row once it is done.", 409)
    row = next((r for r in record.get("rows") or [] if r.get("intent") == intent), None)
    if row is None:
        raise ChooseRefusal(f"The comparison has no intent {intent}.", 404)
    sheet = row.get("sheet")
    if row.get("status") != "converged" or not isinstance(sheet, dict):
        raise ChooseRefusal(f"Intent {intent} did not converge, so it has no control-settings sheet to keep.", 422)

    d = sheet_dir(project_dir)
    d.mkdir(parents=True, exist_ok=True)
    js_text, csv_text = control_settings.sheet_json(sheet), control_settings.sheet_csv(sheet)
    control_settings.write_sheet_files(sheet, d / SHEET_JSON, d / SHEET_CSV)
    chosen = {
        "format": FORMAT,
        "job_id": record.get("job_id"),
        "intent": intent,
        "status": row.get("status"),
        "outcome": row.get("outcome"),
        "sheet_ok": bool(sheet.get("ok")),
        "sheet_flag_count": len(sheet.get("flags") or []),
        "row": {k: v for k, v in row.items() if k != "sheet"},
        "fingerprint": record.get("fingerprint"),
        "comparison_started_at": record.get("started_at"),
        "chosen_at": time.time(),
        "files": {SHEET_JSON: _sha256_text(js_text), SHEET_CSV: _sha256_text(csv_text)},
    }
    atomic_write_text(d / CHOSEN_FILE, json.dumps(chosen, indent=2) + "\n")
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
        files = chosen["files"]
        for name in (SHEET_JSON, SHEET_CSV):
            if hashlib.sha256((d / name).read_bytes()).hexdigest() != files[name]:
                raise ChosenUnreadable(f"{name} no longer matches the picked row: pick the row again.")
    except ChosenUnreadable:
        raise
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ChosenUnreadable(f"The picked control-settings sheet cannot be read: {exc}") from exc
    return chosen


def stale(chosen: dict | None, *, network_sha256: str | None, grid_code: str | None) -> str:
    """The picked sheet against a campus run whose manifest holds `network_sha256` and was held to `grid_code`.

    ``"stale"`` when either is known on both sides and differs (the sheet's limits depend on the grid code);
    else ``"unknown"`` when any of them is missing (no pick, an unpinned network, no manifest or grid code);
    else ``"fresh"``."""
    fp = (chosen or {}).get("fingerprint") or {}
    pairs = [(fp.get("network_sha256"), network_sha256), (fp.get("grid_code"), grid_code)]
    if any(a is not None and b is not None and a != b for a, b in pairs):
        return STALE
    if chosen is None or any(a is None or b is None for a, b in pairs):
        return UNKNOWN
    return FRESH
