# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The grid checks of one design: the app's own campus study, on a model drafted from exactly the units of the design.

The study runs in a private folder that is removed afterwards, so the project's own campus file and its last study stay
as they are, and neither is read: what a user entered in that file by hand belongs to another set of units. It buys no
equipment, so a check says what the design does as it is, and its ``remedy`` what would help.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import pathlib
import shutil
import tempfile
import types
from collections.abc import Mapping

import yaml
from fastapi import HTTPException

from services.integrated_design import contracts as C
from services.integrated_design import normal_operation

logger = logging.getLogger(__name__)

NAME = "campus study"
#: The settings of the study besides the grid code.
SETTINGS = {"invest": False}
OWN_FILE = "These checks use an electrical model drafted from this design. The campus file of the project is not used"
LABELS = {
    "pcc_reactive": "Reactive power at the grid connection",
    "pcc_voltage": "Voltage at the grid connection",
    "campus_voltage": "Voltages inside the site",
    "transformer_loading": "Transformer loading",
    "switchgear": "Short circuit at the switchgear",
    "cable_loading": "Cable loading",
    "pcc_q_band": "Reactive power band at the grid connection",
    "pcc_power_factor": "Power factor at the grid connection",
}
ISLAND = "island"


def available() -> bool:
    from services import campus_electrical_service as ce

    return ce.CAMPUS_AVAILABLE


def run(n, cfg, island: Mapping | None, folder: pathlib.Path, code: Mapping | None, pin: str, design, *, stopped) -> C.Compliance:  # fmt: skip
    """``n``: the network of the design, all sizes fixed; it is changed. ``cfg``: the project's settings. ``island``: the project's settings for running without the
    grid, for this set. ``code``: the grid code, its id and content, None for a site without a grid; ``pin``: its
    digest. Raises ``campus_electrical_service.CampusRunAborted`` when ``stopped`` says so."""
    from services import campus_electrical_service as ce

    strategy = C.Pinned("the settings of the campus study", C.fingerprint(SETTINGS))
    grid_code = C.Pinned(code["id"], pin) if code else None
    with tempfile.TemporaryDirectory(prefix="grid-checks-") as tmp:
        own = pathlib.Path(tmp)
        shutil.copytree(folder, own, dirs_exist_ok=True)
        shutil.rmtree(own / ce.SUBDIR, ignore_errors=True)
        if island is not None:
            from services.adequacy.island_config import SIDECAR_NAME

            (own / SIDECAR_NAME).write_text(
                json.dumps(_of_units(n, island)), encoding="utf-8"
            )
        normal = normal_operation.dispatch(n, cfg, own, island=True)
        if normal.solved is None:
            why = f"The grid checks need a dispatch of this design, and there is none: {normal.reason}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why)
        with ce._netcdf_lock():
            n.export_to_netcdf(own / ce.NETWORK_FILE)
        project = types.SimpleNamespace(
            name="design", storage_path=str(own), id=0, org_id=0, project_kind=None
        )
        settings = dict(SETTINGS)
        if code:
            settings["profile"] = code["id"]
            _own_profile(project, code)
        try:
            ce.draft(project)
            study = ce.run(project, settings, should_stop=stopped)["results"]
        except HTTPException as exc:
            told = exc.detail
            told = told.get("message") if isinstance(told, dict) else told
            why = f"The electrical model of this design could not be checked: {told}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why)
        spec = yaml.safe_load(
            (own / ce.SUBDIR / ce.CAMPUS_FILE).read_text(encoding="utf-8")
        )
        assumed = _assumed(spec["campus"])
        checks = [_check(x, study, assumed, code is not None) for x in study["compliance"]]  # fmt: skip
        if island is not None:
            checks.append(_island(own / ce.SUBDIR / "run", assumed))
    return C.Compliance(
        design, _worst(checks), tuple(checks), grid_code, strategy, reason=OWN_FILE
    )


def _of_units(n, island: Mapping) -> dict:
    """The settings of the units that are in ``n``: those of one that is not built have no place in its model."""
    out = copy.deepcopy(dict(island))
    there = {str(x) for c in n.components.values() for x in c.static.index}
    out["units"] = {k: v for k, v in (out.get("units") or {}).items() if k in there}
    needs = out.get("requirements")
    if isinstance(needs, dict) and not needs.get("ride_through_storage", True):
        del needs["ride_through_storage"]
    return out


def _own_profile(project, code: Mapping) -> None:
    """The project's own grid code as it was read for this run, where the study finds it. A shipped one is in the app."""
    from services import campus_electrical_service as ce

    if code["id"] in ce.cs.grid_code_profiles():
        return
    there = ce.grid_codes_dir(project)
    there.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(dict(code["profile"]), sort_keys=False)
    (there / f"{code['id']}.yaml").write_text(text, encoding="utf-8")


def _assumed(campus: Mapping) -> tuple[str, ...]:
    """The elements of the model with a value nobody entered, by their names in the network."""
    out = []
    if _any_assumed(campus.get("pcc")):
        out.append("data of the grid connection")
    for table in ("transformers", "cables", "lines", "units", "loads"):
        for key, row in (campus.get(table) or {}).items():
            if _any_assumed(row):
                name = row.get("pypsa_name") if isinstance(row, Mapping) else None
                out.append(f"electrical data of {name or key}")
    return tuple(dict.fromkeys(out))


def _any_assumed(x) -> bool:
    if isinstance(x, Mapping):
        return x.get("source") == "assumed" or any(map(_any_assumed, x.values()))
    return isinstance(x, list) and any(map(_any_assumed, x))


def _number(x) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else float(x)


def _check(row: Mapping, study: Mapping, assumed: tuple[str, ...], connected: bool) -> C.Check:  # fmt: skip
    from gridspine.static.campus_compliance import NO_LIMIT

    told = str(row.get("detail") or "")
    status = {"pass": C.PASS, "fail": C.FAIL}.get(row["status_as_is"], C.OPEN)
    if status == C.OPEN and told == NO_LIMIT:
        status = C.DOES_NOT_APPLY
    if row["check"].startswith("pcc_") and not connected:
        status, told = C.DOES_NOT_APPLY, "The site runs without the grid"
        row = {**row, "value": None, "limit": None, "limit_min": None, "limit_max": None}  # fmt: skip
    if row["check"] == "switchgear" and status == C.OPEN:
        bare = [x["bus"] for x in study["short_circuit"] if x["rated_ka"] is None]
        told = f"No rating is entered for the switchgear at {', '.join(bare)}"
    low, high = _number(row.get("limit_min")), _number(row.get("limit_max"))
    if low is None and high is None:
        high = _number(row.get("limit"))
    check = dict(
        id=row["check"],
        label=LABELS.get(row["check"], "Grid check"),
        detail=told or "The campus study gives no reason",
        engine=NAME,
        source=C.Source("calculated", "campus study of this design"),
        value=_number(row.get("value")),
        low_limit=low,
        high_limit=high,
        unit=row.get("unit") or None,
        remedy=told if status == C.FAIL and row["status_with_measures"] == "pass" else None,
        assumed=assumed,
    )  # fmt: skip
    try:
        return C.Check(status=status, **check)
    except C.ContractError:
        # Its value and its limits do not say what the study says, so nobody can check it here.
        logger.warning("grid checks: %s says %s beside its limits", row["check"], status)  # fmt: skip
        check |= dict(value=None, low_limit=None, high_limit=None)
        return C.Check(status=C.FAIL if status == C.FAIL else C.OPEN, **check)


def _island(study: pathlib.Path, assumed: tuple[str, ...]) -> C.Check:
    """Whether frequency and voltage hold when the site runs without the grid."""
    from services import campus_island_verdict

    found = campus_island_verdict.judge(study)
    status = C.FAIL if found.fails else C.PASS if found.passes else C.OPEN
    text = found.verdict
    return C.Check(
        ISLAND,
        "Frequency and voltage without the grid",
        status,
        text[:1].upper() + text[1:],
        NAME,
        C.Source("calculated", "campus study of this design"),
        assumed=assumed,
    )


def _worst(checks: list[C.Check]) -> str:
    found = {x.status for x in checks}
    if C.FAIL in found:
        return C.FAIL
    if C.OPEN in found or C.PASS not in found:
        return C.OPEN
    return C.PASS
