"""
The one stored undo of a taken design: ``<project>/integrated_design_undo/``.

``take.put`` writes what its in-memory undo step holds (``before.nc``, ``before.json``) and, in ``record.json``, a
fingerprint of everything that step puts back, as it is right after the take. The stored undo is offered only while
the open project still has that fingerprint, so it cannot overwrite a later change. JSON and netCDF only: nothing
read from disk is unpickled. The folder stays with this project: no export, copy, fork, snapshot or template
carries it (``project_contents``).
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import pathlib
import pickle
import shutil
import tempfile
from types import SimpleNamespace

from services.integrated_design import take

logger = logging.getLogger(__name__)

FOLDER = "integrated_design_undo"
_NC, _BEFORE, _RECORD = "before.nc", "before.json", "record.json"
_RECORD_BYTES = 4096

CAN = "can be undone"
CHANGED = "the project changed since"
NEVER = "taken, cannot be undone"
NOT_TAKEN = "not taken"
DAMAGED = "cannot be read"


def note(ctx) -> dict | None:
    held = (getattr(ctx.network, "meta", None) or {}).get(take.NOTE)
    return held if isinstance(held, dict) else None


#: Records a solve writes into the network. An undo of the take clears the results they belong to, so they are no
#: change to the project. One that is missing here only makes the stored undo refuse.
_SOLVE_RECORDS = (
    "assistant_",
    "assumed_lifetime",
    "battery_wear",
    "built_rings",
    "capex_budget_not_applied",
    "contingency_dispatch",
    "dc_curtailment",
    "firm_power",
    "ic_",
    "island_reserve",
    "module_plan_gap",
    "operational_",
    "pypsa_gui_solve_",
    "scuc",
    "sizing_record",
    "solve_snapshot",
)


def _without_solve_records(table: dict) -> None:
    from services import network_table

    record = f"{network_table._RECORD}: "
    for part in (table["others"], table["whole"]):
        for key in [k for k in part if str(k).startswith(record)]:
            if key.removeprefix(record).startswith(_SOLVE_RECORDS):
                del part[key]
    for rows in table["components"].values():
        for row in rows.values():
            # The price and limit series a solve sets on a connection point; a series a user uploaded is compared
            # in ``series`` below.
            for field in [f for f in row if f.startswith("ic_") and "(series)" in f]:
                del row[field]


def fingerprint(ctx, directory) -> str | None:
    """Everything an undo of the take puts back, as ``ctx`` holds it now. Solve results and the take's note are not in
    it. None: something cannot be read, so nobody can say that nothing changed."""
    from services.integrated_design import inputs
    from services.profile_gen import weather_prefs
    from services.pypsa_service import PyPSAService
    from services import network_table
    from services.user_timeseries import (
        _backup_network_ts_to_user_ts,
        _serialize_user_ts,
        _user_ts_lock,
    )

    directory = pathlib.Path(directory)
    try:
        with PyPSAService.get_lock():
            with PyPSAService.get_solver_state_lock():
                config = ctx.solver_state.get("solver_config")
            table = network_table.table(
                SimpleNamespace(network=ctx.network, config=config, problems=[]),
                directory,
            )
            with _user_ts_lock:
                store, meta = dict(ctx.user_ts), dict(ctx.user_ts_meta)
            # The form an undo step keeps them in, the same before a save and after a reopen.
            _backup_network_ts_to_user_ts(ctx.network, store, meta)
            series = _serialize_user_ts(store, meta)
        if table["problems"] or None in table["files"].values():
            return None
        table.pop("defaults")
        table.pop("problems")
        _without_solve_records(table)
        table["others"].pop(f"{network_table._RECORD}: {take.NOTE}", None)
        island = take._island_bytes(directory)
        # The comparison of branches leaves ``control`` out, but the user can set it and the undo puts it back.
        controls = {
            c.list_name: {str(k): str(v) for k, v in c.static["control"].items()}
            for c in ctx.network.components
            if "control" in c.static.columns
        }
        cutouts = weather_prefs.snapshot_cutouts(directory)
        said = json.dumps(
            [
                table,
                series,
                controls,
                cutouts,
                None if island is None else hashlib.sha256(island).hexdigest(),
                inputs.files(directory),
            ],
            sort_keys=True,
            default=str,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("fingerprint of a taken design: %s", type(exc).__name__)
        return None
    return hashlib.sha256(said.encode()).hexdigest()


def _b64(data: bytes | None) -> str | None:
    return None if data is None else base64.b64encode(data).decode()


def _bytes(text: str | None) -> bytes | None:
    return None if text is None else base64.b64decode(text, validate=True)


def drop(directory) -> None:
    shutil.rmtree(pathlib.Path(directory) / FOLDER, ignore_errors=True)


def write(ctx, directory, token: tuple, stored_at: str) -> bool:
    """Keep the undo step ``token`` of the take that just went in. False: it cannot be kept, and no older record is
    left. The take stands either way."""
    from services import undo_service

    drop(directory)
    temp = None
    try:
        held = pickle.loads(token[0])  # our own entry, from memory
        netcdf = held.pop("netcdf")
        taken = dict(held["taken"], island=_b64(held["taken"]["island"]))
        before = json.dumps(
            {**held, "template_meta": _b64(held["template_meta"]), "taken": taken}
        ).encode()
        now = fingerprint(ctx, directory)
        if now is None or len(netcdf) + len(before) > undo_service.MAX_BYTES:
            return False
        record = {
            "version": 1,
            "id": note(ctx)["id"],
            "stored_at": stored_at,
            "fingerprint": now,
            _NC: hashlib.sha256(netcdf).hexdigest(),
            _BEFORE: hashlib.sha256(before).hexdigest(),
        }
        temp = pathlib.Path(tempfile.mkdtemp(prefix=f".{FOLDER}-", dir=directory))
        (temp / _NC).write_bytes(netcdf)
        (temp / _BEFORE).write_bytes(before)
        (temp / _RECORD).write_text(json.dumps(record))
        os.rename(temp, pathlib.Path(directory) / FOLDER)
    except Exception as exc:  # noqa: BLE001
        logger.warning("stored undo not written: %s", type(exc).__name__)
        if temp is not None:
            shutil.rmtree(temp, ignore_errors=True)
        return False
    return True


def _read(directory, name: str, limit: int) -> bytes:
    path = pathlib.Path(directory) / FOLDER / name
    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > limit:
        raise ValueError(name)
    return path.read_bytes()


def _record(directory) -> dict:
    record = json.loads(_read(directory, _RECORD, _RECORD_BYTES))
    if not isinstance(record, dict) or record.get("version") != 1:
        raise ValueError(_RECORD)
    return record


def status(ctx, directory) -> str:
    """Whether the design taken into ``ctx`` can be undone from the stored record."""
    said = note(ctx)
    if said is None:
        return NOT_TAKEN
    if not os.path.lexists(pathlib.Path(directory) / FOLDER):
        return NEVER
    try:
        record = _record(directory)
        if record.get("id") != said.get("id") or record.get("stored_at") != said.get(
            "stored_at"
        ):
            return NEVER
        now = fingerprint(ctx, directory)
        if now is None:
            return DAMAGED
    except Exception:  # noqa: BLE001
        return DAMAGED
    return CAN if now == record.get("fingerprint") else CHANGED


def _step(directory) -> dict:
    """The stored undo step, as ``undo_service.push`` takes it."""
    from services import undo_service

    record = _record(directory)
    netcdf = _read(directory, _NC, undo_service.MAX_BYTES)
    before = _read(directory, _BEFORE, undo_service.MAX_BYTES)
    if (
        hashlib.sha256(netcdf).hexdigest() != record[_NC]
        or hashlib.sha256(before).hexdigest() != record[_BEFORE]
    ):
        raise ValueError("changed on disk")
    held = json.loads(before)
    taken = dict(held["taken"], island=_bytes(held["taken"]["island"]))
    _check_kinds(held, taken)
    return {
        "netcdf_bytes": netcdf,
        "user_ts_data": held["user_ts"],
        "template_meta": _bytes(held["template_meta"]),
        "profile_cutouts": held["profile_cutouts"],
        "candidate_config": held["candidate_config"],
        "unit_sizes": held["unit_sizes"],
        "taken": taken,
    }


def _check_kinds(held: dict, taken: dict) -> None:
    """``ValueError`` (or ``KeyError``) when a field of a stored step is not of its kind. The hashes only say that the
    files are the ones written: this is asked before anything changes, so that no undo stops half done."""
    from services import dc_candidates
    from services.user_timeseries import _restore_user_ts

    def names(value) -> bool:
        return isinstance(value, list) and all(isinstance(x, str) for x in value)

    config = held["candidate_config"]
    if not (
        isinstance(held["user_ts"], dict)
        and all(
            held[k] is None or isinstance(held[k], dict)
            for k in ("profile_cutouts", "unit_sizes", "candidate_config")
        )
        and set(config or ()) <= set(dc_candidates.config_fields())
        and all(v is None or isinstance(v, dict) for v in (config or {}).values())
        and names(taken["new"])
        and names(taken["gone"])
        and isinstance(taken["id"], str)
        and isinstance(taken["config"], dict)
        and (taken["island"] is None or isinstance(json.loads(taken["island"]), dict))
    ):
        raise ValueError(_BEFORE)
    # Read the series into stores that are thrown away: what would fail then, fails now.
    _restore_user_ts(held["user_ts"], {}, {})


def undo(ctx, directory, idle) -> list[str]:
    """Undo the stored take, all of it or nothing (``take.Refused``). Returns the units that left the settings.
    ``idle`` raises when something runs: it is asked again under the lock, as ``take.put`` does."""
    from services import undo_service
    from services.network_undo import apply_undo
    from services.pypsa_service import PyPSAService

    with PyPSAService.get_lock():  # compare and apply: no edit comes between
        idle()
        said = status(ctx, directory)
        if said != CAN:
            raise take.Refused(_WHY[said])
        try:
            step = _step(directory)
        except Exception as exc:  # noqa: BLE001
            raise take.Refused(_WHY[DAMAGED]) from exc
        # The same take as an in-memory step, and what came on top of it, would undo it twice.
        undo_service.drop_taken(note(ctx)["id"])
        undo_service.push(**step)
        apply_undo()
    return list(step["taken"]["new"])


_WHY = {
    NOT_TAKEN: "No design is taken into this project. Nothing was undone.",
    NEVER: "This design was taken and cannot be undone: no stored undo of it is kept. Nothing was undone.",
    CHANGED: "The project changed since the design was taken, so undoing it could overwrite that change. Nothing was "
    "undone.",
    DAMAGED: "The stored undo cannot be read. Nothing was undone.",
}
