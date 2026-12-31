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
import dataclasses
import json
import logging
import math
import pathlib
import shutil
import tempfile
import types
from collections.abc import Mapping
from dataclasses import dataclass, field

import yaml
from fastapi import HTTPException

from services.integrated_design import contracts as C
from services.integrated_design import normal_operation
from services.integrated_design.reliability import named

try:
    from gridspine.schema.refusal import load_yaml
    from gridspine.schema.sources import WRITTEN_BY_DRAFT, is_assumed
    from gridspine.static.planning_hours import INTACT_UNSOLVED, LOAD_LOST_TOL_MW
except ImportError:
    # A build without gridspine: ``available`` says no, and nothing here is asked.
    load_yaml = is_assumed = None
    WRITTEN_BY_DRAFT = frozenset()
    INTACT_UNSOLVED, LOAD_LOST_TOL_MW = "", 0.0

logger = logging.getLogger(__name__)

NAME = "campus study"
#: The settings of the study besides the grid code.
SETTINGS = {"invest": False}
OWN_FILE = (
    "The electrical model is drafted from this design. The equipment in the project's own campus file is not used. Its "
    "frequency, and the values of the grid connection and the power factors with a stated source are"
)
OLD_CUTS = "The frequency cuts that were applied to the site as it is are not used, because they were found for other units"
#: What the user knows of the grid connection from the operator, whatever stands behind it.
FROM_THE_OPERATOR = {
    "sk_max_mva": ("highest fault level", "MVA"),
    "sk_min_mva": ("lowest fault level", "MVA"),
    "rx_max": ("R/X at the highest fault level", ""),
    "rx_min": ("R/X at the lowest fault level", ""),
    "vm_pu": ("voltage", "pu"),
}
#: The values of the model that each check reads, by the kind of element. ``*``: all of them.
_BRANCH = {"transformers": "*", "cables": "*"}
_FLOW = {"pcc": ("vm_pu",), **_BRANCH, "load": ("pf",)}
_FAULT = {"pcc": ("sk_max_mva", "sk_min_mva", "rx_max", "rx_min"), **_BRANCH, "unit": ("s_mva", "xd_pp", "rx_sc", "k_sc")}  # fmt: skip
_ALONE = {**_BRANCH, "unit": "*", "load": ("pf",)}
ISLAND, N_1, UNIT_Q = "island", "n_1", "unit_q_curve"
LABELS = {
    "pcc_reactive": "Reactive power at the grid connection",
    "pcc_voltage": "Voltage at the grid connection",
    "campus_voltage": "Voltages inside the site",
    "transformer_loading": "Transformer loading",
    "switchgear": "Short circuit at the switchgear",
    "cable_loading": "Cable loading",
    "pcc_q_band": "Reactive power band at the grid connection",
    "pcc_power_factor": "Power factor at the grid connection",
    UNIT_Q: "Reactive power of the inverters",
}
#: The questions that a grid code can leave out, and what it has in its profile where it asks them.
ASKED_BY = {
    "pcc_q_band": ("q_capability_pq",),
    "pcc_power_factor": ("pf_min_lagging", "pf_min_leading"),
    UNIT_Q: ("q_capability_unit",),
}


def own_model(folder) -> pathlib.Path:
    """The file of the electrical model that the project in ``folder`` keeps, if it has one."""
    from services import campus_electrical_service as ce

    return pathlib.Path(folder) / ce.SUBDIR / ce.CAMPUS_FILE


def available() -> bool:
    from services import campus_electrical_service as ce

    return ce.CAMPUS_AVAILABLE


def _copied(folder: pathlib.Path, own: pathlib.Path):
    """The project's folder copied to ``own``, without its electrical study: the project to draft one in, and what of
    the project's campus file is to be put into the draft."""
    from services import campus_electrical_service as ce

    shutil.copytree(folder, own, dirs_exist_ok=True)
    typed = Typed.of(folder)
    shutil.rmtree(own / ce.SUBDIR, ignore_errors=True)
    project = types.SimpleNamespace(
        name="design", storage_path=str(own), id=0, org_id=0, project_kind=None
    )
    if typed.f_hz is not None:
        # A draft keeps the frequency of the file it replaces, and nothing else of it.
        (ce.campus_dir(project) / ce.CAMPUS_FILE).write_text(
            yaml.safe_dump({"campus": {"f_hz": typed.f_hz}}), encoding="utf-8"
        )
    return project, typed


def _export(n, own: pathlib.Path) -> None:
    from services import campus_electrical_service as ce
    from services.solver.partial_dispatch import FINGERPRINTS

    # A solve records the project it ran in, and the study holds the files beside the network against that. This
    # folder has the design without the project's settings, so the record says nothing about it.
    for key in FINGERPRINTS:
        n.meta.pop(key, None)
    with ce._netcdf_lock():
        n.export_to_netcdf(own / ce.NETWORK_FILE)


def campus_units(n, folder: pathlib.Path) -> dict:
    """The entries of the units in the campus description drafted of ``n``, a network without a solver model, by the
    name of the component; none where there is no description."""
    try:
        from gridspine.producers.campus import draft_campus
        from gridspine.schema.contracts import ContractError
    except ImportError:
        return {}
    try:
        spec = draft_campus(n.copy()).spec
        Typed.of(folder).into(spec["campus"])
    except (ContractError, Unreadable, ValueError, LookupError, TypeError) as exc:
        logger.warning("integrated design: units are compared without the campus description: %s", exc)  # fmt: skip
        return {}
    return {
        u["pypsa_name"]: {k: v for k, v in u.items() if k != "pypsa_name"}
        for u in (spec["campus"].get("units") or {}).values()
        if u.get("pypsa_name")
    }


def room_of(n, folder: pathlib.Path) -> tuple[tuple, tuple[str, ...]]:
    """The parts of the site of ``n`` behind its grid import (``import_room.parts_of``), from the campus description
    that the grid checks draft of it, and why any part has no row. ``n`` is not changed."""
    from services.solver import import_room

    try:
        from gridspine.producers.campus import draft_campus
        from gridspine.schema.contracts import ContractError
    except ImportError:
        return (), (import_room.NO_STUDY,)

    try:
        spec = draft_campus(n.copy()).spec
        Typed.of(folder).into(spec["campus"])
        return import_room.parts_of(n, spec)
    except (ContractError, Unreadable, ValueError, LookupError, TypeError) as exc:
        logger.info("integrated design: no room is kept on the grid import: %s", exc)
        return (), ("the ratings of the grid connection could not be read",)


def run(n, cfg, island: Mapping | None, folder: pathlib.Path, code: Mapping | None, pin: str, design, *, stop, normal: normal_operation.Normal | None = None, kept: dict | None = None) -> tuple[C.Compliance, tuple[C.LeftOut, ...]]:  # fmt: skip
    """``n``: the network of the design, all sizes fixed; it is changed. ``cfg``: the project's settings.
    ``island``: those for running without the grid, for this set. ``code``: the grid code, its id and content, None for
    a site without a grid; ``pin``: its digest. The checks, and what they do not cover. Raises
    ``campus_electrical_service.CampusRunAborted`` or ``search.Stopped`` when ``stop`` is set.

    ``normal``: the dispatch of this design where there is one already. Where it keeps room on the grid import and the
    load flow still finds a transformer or cable of the import above its rating after the loss of one unit, the design
    is dispatched once more with the reactive power of that load flow, and checked again. ``kept`` gets the dispatch
    that the checks are of, under ``"normal"``."""
    from services import campus_electrical_service as ce

    from services.solver.island import CUTS_FILE, other_frequency

    strategy = C.Pinned("the settings of the campus study", C.fingerprint(SETTINGS))
    grid_code = C.Pinned(code["id"], pin) if code else None
    with tempfile.TemporaryDirectory(prefix="grid-checks-") as tmp:
        own = pathlib.Path(tmp)
        project, typed = _copied(folder, own)
        rules = None
        if island is not None:
            from services.adequacy.island_config import SIDECAR_NAME, load_island_config

            (own / SIDECAR_NAME).write_text(
                json.dumps(_of_units(n, island)), encoding="utf-8"
            )
            rules = load_island_config(own / SIDECAR_NAME)
        # Found for the site as it was, not for this design: its own study says whether it needs any.
        cuts = (own / CUTS_FILE).is_file()
        (own / CUTS_FILE).unlink(missing_ok=True)
        if normal is None:
            normal = normal_operation.dispatch(
                n.copy(), cfg, own, island=rules, stop=stop
            )
        if kept is not None:
            kept["normal"] = normal
        if normal.solved is None:
            why = f"The grid checks need a dispatch of this design, and there is none: {normal.reason}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why), ()
        _export(normal.solved, own)
        settings = dict(SETTINGS)
        if code:
            settings["profile"] = code["id"]
            _own_profile(project, code)
        try:
            spec = yaml.safe_load(ce.draft(project, overwrite=True)["campus_yaml"])
            typed.into(spec["campus"])
            ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))
            study = ce.run(project, settings, should_stop=stop.is_set)["results"]
        except HTTPException as exc:
            told = exc.detail
            told = told.get("message") if isinstance(told, dict) else told
            why = f"The electrical model of this design could not be checked: {_no_path(told, own)}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why), ()
        campus = spec["campus"]
        rows = study.get("compliance") or []
        checks = [
            _check(x, study, campus, code)
            for x in rows
            if not _no_limit(x["check"], code)
        ]
        if not rows:
            checks = [_made(C.OPEN, id="load_flow", label="Load flow and fault level", detail="The study gave no result", engine=NAME, source=_SOURCE, assumed=None)]  # fmt: skip
        alone = None
        if island is not None:
            alone = _island(own / ce.SUBDIR / "run", campus)
            alone = _with_rule(alone, cfg, normal)
            f_hz = float(campus.get("f_hz") or 50)
            if why := other_frequency(rules, f_hz):
                told = f"Not decided: {why}. {alone.detail}"
                alone = dataclasses.replace(alone, status=C.OPEN, detail=told)
            checks.append(alone)
        elif code is None:
            checks.append(_made(C.OPEN, id=ISLAND, label=ALONE, detail=NOT_ALONE, engine=NAME, source=_SOURCE, assumed=None))  # fmt: skip
        if (curve := _unit_q(study, campus, code)) is not None:
            checks.append(curve)
        checks = _other_power_factors(checks, study.get("load_pf"))
        planning = dict(study.get("planning") or {})
        if planning.get("error"):
            planning["error"] = _no_path(planning["error"], own)
        over = _over_after_loss(planning, campus, normal) if kept is not None else None
        if over:
            again = normal_operation.dispatch(n.copy(), cfg, own, island=rules, room=over, stop=stop)  # fmt: skip
            if again.solved is not None and again.without_room is None and again.without_rule == normal.without_rule:  # fmt: skip
                # One round: without ``kept`` the dispatch is not corrected again.
                made = run(n, cfg, island, folder, code, pin, design, stop=stop, normal=again)  # fmt: skip
                kept["normal"] = again
                return made
        checked = _n_1(planning, campus, alone)
        unkept = normal.without_room or (not normal.room)
        if (
            checked.status == C.FAIL
            and unkept
            and _import_overloaded(planning, campus, normal)
        ):
            why = f"{checked.detail}. The design keeps no room on the grid import for this"
            checked = dataclasses.replace(checked, detail=why)
        checks.append(checked)
    free = [LABELS[x] for x in ASKED_BY if _no_limit(x, code)]
    screens = _screens(study)
    told = [OWN_FILE]
    if cuts:
        told.append(OLD_CUTS)
    if free:
        told.append(f"No limit in the grid code {code['id']}: {', '.join(free)}")
    told += [x for x in (_with_other_loads(checks, study.get("load_pf")),) if x]
    told.append(_overall(checks, screens))
    return C.Compliance(
        design,
        _worst(checks),
        tuple(checks),
        grid_code,
        strategy,
        reason=". ".join(told),
    ), not_covered(screens, alone is not None)


@dataclass(frozen=True)
class Typed:
    """What the project's own campus file says with a stated source and what holds for every design: the frequency, the
    grid connection as the operator gave it, and the power factor of each load by its name in the network."""

    f_hz: float | None = None
    pcc: Mapping[str, Mapping] = field(default_factory=dict)
    power_factors: Mapping[str, Mapping] = field(default_factory=dict)

    @classmethod
    def of(cls, folder) -> Typed:
        """Raises ``Unreadable`` for a file that is there and is no campus."""
        path = own_model(folder)
        if load_yaml is None or not path.is_file():
            return cls()
        try:
            campus = load_yaml(path.read_bytes())["campus"]
            pcc, units = campus["pcc"], campus["units"]
            if campus.get("f_hz") is not None:
                _is_number(campus["f_hz"])
            return cls(
                campus.get("f_hz"),
                {k: pcc[k] for k in FROM_THE_OPERATOR if _stated(pcc.get(k))},
                {
                    str(u["pypsa_name"]): u["pf"]
                    for u in units.values()
                    if u.get("kind") == "load"
                    and u.get("pypsa_name")
                    and _stated(u.get("pf"))
                },
            )
        except (OSError, yaml.YAMLError, ValueError, LookupError, TypeError, AttributeError) as exc:  # fmt: skip
            raise Unreadable("The campus file of the project cannot be read") from exc

    def into(self, campus: dict) -> None:
        pcc = campus["pcc"]
        low, high = pcc["sk_min_mva"], pcc["sk_max_mva"]
        share = low["value"] / high["value"]
        pcc.update(copy.deepcopy(dict(self.pcc)))
        low, high = pcc["sk_min_mva"], pcc["sk_max_mva"]
        if low["value"] > high["value"]:
            # An assumed end that contradicts the stated one keeps its distance from it, and stays assumed. Two stated
            # ends that contradict each other, one of them perhaps by the project, are refused by the study.
            if is_assumed(high["source"]):
                high["value"] = low["value"] / share
            elif is_assumed(low["source"]):
                low["value"] = high["value"] * share
        for u in campus["units"].values():
            if u.get("kind") == "load" and u.get("pypsa_name") in self.power_factors:
                u["pf"] = copy.deepcopy(dict(self.power_factors[u["pypsa_name"]]))


class Unreadable(ValueError):
    """The project's campus file is there and cannot be read."""


def _no_path(text, folder: pathlib.Path) -> str:
    """A result is read by others too: the folder of the run says nothing to them."""
    return str(text).replace(str(folder), "the run")


def _stated(x) -> bool:
    if not isinstance(x, Mapping) or x.get("value") is None:
        return False
    # What a draft wrote from the project is in the new draft too, as the project is now.
    if is_assumed(x.get("source")) or x["source"] in WRITTEN_BY_DRAFT:
        return False
    _is_number(x["value"])
    return True


def _is_number(x) -> None:
    if isinstance(x, bool) or not isinstance(x, int | float) or not math.isfinite(x):
        raise ValueError("a value of the campus file is not a number")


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


def _assumed(campus: Mapping, reads: Mapping) -> tuple[str, ...]:
    """The elements of the model with a value that a check ``reads`` and nobody entered, by their names in the
    network."""

    def guessed(row: Mapping, kind: str) -> bool:
        keys = reads.get(kind, ())
        return _any_assumed(row if keys == "*" else {k: row.get(k) for k in keys})

    out = []
    if guessed(campus.get("pcc") or {}, "pcc"):
        out.append("data of the grid connection")
    for table in ("transformers", "cables", "units"):
        for key, row in (campus.get(table) or {}).items():
            kind = table
            if table == "units":
                kind = "load" if row.get("kind") == "load" else "unit"
            if guessed(row, kind):
                out.append(f"electrical data of {row.get('pypsa_name') or key}")
    return tuple(dict.fromkeys(out))


def _any_assumed(x) -> bool:
    if isinstance(x, Mapping):
        if "value" in x:
            return is_assumed(x.get("source"))
        return any(map(_any_assumed, x.values()))
    return isinstance(x, list) and any(map(_any_assumed, x))


def _number(x) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else float(x)


def _no_limit(check: str, code: Mapping | None) -> bool:
    """Whether the grid code does not ask this question. The study's row alone does not say it: one that could not be
    judged looks the same."""
    return code is not None and check in ASKED_BY and not any(k in code["profile"] for k in ASKED_BY[check])  # fmt: skip


def _made(status: str, **given) -> C.Check:
    try:
        return C.Check(status=status, **given)
    except C.ContractError:
        # Its value and its limits do not say what the study says, so nobody can check it here.
        logger.warning("grid checks: %s says %s beside its limits", given["id"], status)
        given |= dict(value=None, low_limit=None, high_limit=None)
        return C.Check(status=C.FAIL if status == C.FAIL else C.OPEN, **given)


_SOURCE = C.Source("calculated", "campus study of this design")


def _check(row: Mapping, study: Mapping, campus: Mapping, code: Mapping | None) -> C.Check:  # fmt: skip
    told = str(row.get("detail") or "") or "The campus study gives no reason"
    status = {"pass": C.PASS, "fail": C.FAIL}.get(row["status_as_is"], C.OPEN)
    if row["check"].startswith("pcc_") and code is None:
        status, told = C.DOES_NOT_APPLY, "The site runs without the grid"
        row = {**row, "value": None, "limit": None, "limit_min": None, "limit_max": None}  # fmt: skip
    if row["check"] == "switchgear" and status == C.OPEN:
        bare = [x["bus"] for x in study["short_circuit"] if x["rated_ka"] is None]
        if bare:
            told = f"No rating is entered for the switchgear at {named(bare)}"
    remedy = None
    if status == C.FAIL and row["status_with_measures"] == "pass":
        remedy = f"Proposal, not in the design's cost: {told}"
    elif status == C.FAIL and row["status_with_measures"] != "fail":
        told += ". Whether more equipment would help was not judged"
    low, high = _number(row.get("limit_min")), _number(row.get("limit_max"))
    if low is None and high is None:
        high = _number(row.get("limit"))
    return _made(
        status,
        id=row["check"],
        label=LABELS.get(row["check"], "Grid check"),
        detail=told,
        engine=NAME,
        source=_SOURCE,
        value=_number(row.get("value")),
        low_limit=low,
        high_limit=high,
        unit=row.get("unit") or None,
        remedy=remedy,
        assumed=_assumed(campus, _FAULT if row["check"] == "switchgear" else _FLOW),
    )


ALONE = "Frequency and voltage without the grid"
LOSS_OF_ONE = "Loss of one unit or branch"
NO_SETTINGS = "the project has no settings for running without the grid. Enter them, then start the run again"
NOT_ALONE = f"Not checked: {NO_SETTINGS}"


def _island(study: pathlib.Path, campus: Mapping) -> C.Check:
    """Whether frequency and voltage hold when the site runs without the grid."""
    from services import campus_island_verdict

    found = campus_island_verdict.judge(study)
    status = C.FAIL if found.fails else C.PASS if found.passes else C.OPEN
    text = found.verdict
    return C.Check(
        ISLAND,
        ALONE,
        status,
        f"{text[:1].upper()}{text[1:].rstrip('.')}",
        NAME,
        _SOURCE,
        assumed=_assumed(campus, _ALONE),
    )


def _with_rule(alone: C.Check, cfg, normal: normal_operation.Normal) -> C.Check:
    """``alone`` with what the dispatch it was judged on kept in reserve: the project's rule for running without the
    grid, or not, and why."""
    if not cfg.island_constraints:
        told = (
            "The project does not ask its optimisation to keep a reserve for running without the grid, so none was kept "
            "on purpose in the hours judged here. “Island limits in the optimisation” in the solver settings switches that on"
        )
        return dataclasses.replace(alone, detail=f"{alone.detail}. {told}")
    if normal.without_rule is None:
        return alone
    told = (
        f"{normal.without_rule}. So the project's rule for running without the grid is not kept, and the hours judged "
        "here are without its reserve"
    )
    worst = C.FAIL if normal.impossible or alone.status == C.FAIL else C.OPEN
    return dataclasses.replace(alone, status=worst, detail=f"{told}. {alone.detail}")


def _of_one_loss(r: Mapping, campus: Mapping) -> tuple[list[tuple[str, str]], list[tuple[str, str]], float | None]:  # fmt: skip
    """What fails and what stays open in the row of one loss, each with its hour, and the overload in %. Every kind of
    failure has an hour of its own, so an hour without a solution hides none of the others."""

    def at(column: str) -> str:
        return f" at hour {int(r[column])}"

    failed, open_ = [], []
    cut = _number(r["load_lost_mw"]) or 0.0
    if cut > LOAD_LOST_TOL_MW:
        failed.append((at("hour"), f"{cut:.1f} MW of load are cut off"))
    elif r["islanded"]:
        open_.append(("", "it cuts off a part without load, and the load flow of the rest of the site is not calculated"))  # fmt: skip
    elif r["worst_unsolved_cause"] not in (None, "", INTACT_UNSOLVED):
        open_.append((at("worst_unsolved_hour"), "the load flow has no solution"))
    pct = _number(r["worst_loading_pct"])
    if pct is not None and pct > 100:
        where = _name(campus, r["worst_loading_branch"])
        failed.append((at("worst_loading_hour"), f"{where} at {pct:.0f} % of its rating"))  # fmt: skip
    else:
        pct = None
    if (off := _number(r["worst_voltage_excursion_pu"])) is not None:
        failed.append((at("worst_voltage_hour"), f"a voltage is {off:.3f} pu outside its limits"))  # fmt: skip
    if (deg := _number(r["worst_angle_deg"])) is not None:
        failed.append((at("worst_angle_hour"), f"the voltage angle of {deg:.0f}° is above its limit"))  # fmt: skip
    return failed, open_, pct


def _import_overloaded(planning: Mapping, campus: Mapping, normal) -> bool:
    """Whether the loss of one unit takes a transformer or cable of the grid import above its rating."""
    description = campus
    pcc = str((description.get("pcc") or {}).get("bus"))
    names = {
        str(element.get("pypsa_name") or key)
        for section in ("transformers", "cables")
        for key, element in (description.get(section) or {}).items()
        if pcc
        in (
            str(element.get("hv_bus")),
            str(element.get("from_bus")),
            str(element.get("to_bus")),
        )
    }
    names |= {x for part in normal.room for x, _ in part.through}
    units = description.get("units") or {}
    return any(
        (_number(r.get("worst_loading_pct")) or 0.0) > 100
        and r.get("contingency_id") in units
        and _name(campus, r.get("worst_loading_branch")) in names
        for r in planning.get("rows") or []
    )


def _over_after_loss(planning: Mapping, campus: Mapping, normal) -> tuple | None:
    """The parts of ``normal.room``, lowered where the load flow finds the import above its rating after the loss of one
    unit; None where it finds that nowhere."""
    from services.solver import import_room

    if not normal.room or normal.without_room:
        return None
    parts, lowered = list(normal.room), False
    units = campus.get("units") or {}
    for r in planning.get("rows") or []:
        pct = _number(r.get("worst_loading_pct"))
        lost = (units.get(r["contingency_id"]) or {}).get("pypsa_name")
        if pct is None or pct <= 100 or lost is None:
            continue
        on = _name(campus, r.get("worst_loading_branch"))
        hour = int(r["worst_loading_hour"])
        for k, part in enumerate(normal.room):
            ratings = dict(part.through)
            if on not in ratings and on not in {f.name for f in part.imports}:
                continue
            after = import_room.carried(normal.solved, part)
            if lost in after:
                new = import_room.lowered(
                    part, hour, pct, float(after[lost].iloc[hour]), ratings.get(on)
                )
                if (new.limit < parts[k].limit - import_room.TOUCH_MW).any():
                    parts[k], lowered = new, True
    return tuple(parts) if lowered else None


def _n_1(planning: Mapping | None, campus: Mapping, alone: C.Check | None) -> C.Check:
    """Whether the site holds when any one unit or branch is lost, in every hour. The study gives one row per loss,
    with the worst hour of each kind of failure. A loss that only cuts the site off from the grid is the question of
    ``alone``, when that has an answer."""
    failed, open_, loading = [], [], []
    rows = (planning or {}).get("rows") or []
    if why := (planning or {}).get("not_judged_reason"):
        # The study lists such cases without a result.
        open_.append(f"No loss was judged: {why.rstrip('.')}")
        rows = []
    elif not planning or planning.get("error") or not rows:
        why = (planning or {}).get("error")
        open_.append(f"The study gave no result{f': {why}' if why else ''}")
    unsolved = _named(planning or {}, "not_converged")
    missing = _named(planning or {}, "hours_missing")
    for x in unsolved:
        open_.append(f"{x[:1].upper()}{x[1:]}: the load flow has no solution with everything in service")  # fmt: skip
    for r in rows:
        lost = f"Loss of {_name(campus, r['contingency_id'])}"
        if r["islanded"] and _only_the_grid(campus, r["contingency_id"]):
            if alone is None or alone.status == C.OPEN:
                open_.append(
                    f"{lost}: whether the site can then run without the grid is not judged"
                )
            continue
        found, undecided, pct = _of_one_loss(r, campus)
        # The study fails every loss at an hour without a solution before any: that is no fault of this loss.
        before = r["worst_unsolved_cause"] == INTACT_UNSOLVED
        if r["verdict"] == "fail" and not found and not undecided and not before:
            found = [("", _first(r))]
        if before and not unsolved:
            open_.append("In some hours the load flow has no solution with everything in service")  # fmt: skip
        if pct is not None:
            loading.append(pct)
        n, due = int(r["hours_failed"]), int(r["hours_due"])
        many = f" ({n} of {due} hours do not pass)" if n > 1 else ""
        for told, into in ((found, failed), (undecided, open_)):
            for at, what in told:
                into.append(f"{lost}{at}{many}: {what}")
                many = ""
        if left := due - int(r["hours_judged"]):
            if not missing:
                open_.append(f"{lost}: {left} of {due} hours were not judged")
        elif r["verdict"] not in ("pass", "fail"):
            open_.append(f"{lost}: {_first(r)}")
    if rows:
        open_ += [f"Not judged: {x}" for x in (*missing, *_named(planning, "excluded", "unscreened"))]  # fmt: skip
    status = C.FAIL if failed else C.OPEN if open_ else C.PASS
    return _made(
        status,
        id=N_1,
        label=LOSS_OF_ONE,
        detail=_shown(failed + open_),
        engine=NAME,
        source=_SOURCE,
        value=max(loading) if loading and len(loading) == len(failed) else None,
        high_limit=100.0 if loading and len(loading) == len(failed) else None,
        unit="%" if loading and len(loading) == len(failed) else None,
        assumed=_assumed(campus, _FLOW),
    )


def _unit_q(study: Mapping, campus: Mapping, code: Mapping | None) -> C.Check | None:
    """Each inverter against the curve that the grid code asks of it. None where nobody asks, or no inverter is there."""
    if code is None or _no_limit(UNIT_Q, code):
        return None
    rows = study.get("ibr_q_curve") or ()
    if not rows and not study.get("ibr_q_curve_not_computed"):
        return None
    by = {
        k: [str(r["detail"]).replace(str(r["unit"]), _name(campus, r["unit"])) for r in rows if r["status"] == k]
        for k in ("fail", "reported", "pass")
    }  # fmt: skip
    status = C.FAIL if by["fail"] else C.PASS if by["pass"] and len(by["pass"]) == len(rows) else C.OPEN  # fmt: skip
    told = by["fail"] + by["reported"]
    if not told:
        told = [f"{len(rows)} points of the curve"] if rows else ["The study gave no result"]  # fmt: skip
    units = {str(r["unit"]) for r in rows}
    own = {**campus, "units": {k: v for k, v in campus["units"].items() if k in units}}
    return _made(status, id=UNIT_Q, label=LABELS[UNIT_Q], detail=_shown(told), engine=NAME, source=_SOURCE, assumed=_assumed(own, {"unit": ("s_mva",)}))  # fmt: skip


_CASES = {
    "lower": "with a lower power factor of the loads than assumed",
    "unity": "with a power factor of 1 at the loads",
}


#: The study runs these cases over the hours of its selection, not over every hour.
_CHOSEN = "judged in chosen hours only"


def _turned(load_pf: Mapping | None) -> dict[str, list[tuple[str, Mapping]]]:
    """By check, each case of another power factor of the loads in which it does not pass."""
    out: dict[str, list[tuple[str, Mapping]]] = {}
    for r in (load_pf or {}).get("rows") or ():
        if r["status"] != "pass":
            out.setdefault(r["check"], []).append((_CASES.get(r["case"], "with another power factor of the loads"), r))  # fmt: skip
    return out


def _other_power_factors(checks: list[C.Check], load_pf: Mapping | None) -> list[C.Check]:  # fmt: skip
    """A check that passes only with the assumed power factor of the loads says so."""
    turned = _turned(load_pf)
    out = []
    for x in checks:
        told = [
            f"{'Fails' if r['status'] == 'fail' else 'Not decided'} {when}" + (f": {_number(r['value']):.4g} {r['unit'] or ''}".rstrip() if _number(r["value"]) is not None else "") + f", {_CHOSEN}"
            for when, r in turned.get(x.id, ())
        ]  # fmt: skip
        if told and x.status == C.PASS:
            x = dataclasses.replace(x, detail=". ".join([*told, *([x.detail] if x.detail else [])]))  # fmt: skip
        out.append(x)
    return out


def _with_other_loads(checks: list[C.Check], load_pf: Mapping | None) -> str | None:
    """One sentence on the cases with another power factor of the loads. None where every power factor is stated."""
    if not load_pf or load_pf.get("error"):
        return "Whether the checks hold with another power factor of the loads was not judged"  # fmt: skip
    if not load_pf.get("rows"):
        return None
    turned, passed = _turned(load_pf), [x for x in checks if x.status == C.PASS]
    fail = [x.label for x in passed if any(r["status"] == "fail" for _, r in turned.get(x.id, ()))]  # fmt: skip
    open_ = [x.label for x in passed if x.id in turned and x.label not in fail]
    if not fail and not open_:
        return f"No check that passes fails with another power factor of the loads, {_CHOSEN}"
    words = (("fail", fail), ("are not decided", open_))
    return f"With another power factor of the loads, {_CHOSEN}, of the checks that pass, " + " and ".join(f"these {w}: {', '.join(names)}" for w, names in words if names)  # fmt: skip


SHOWN = 4


def _shown(told: list[str]) -> str:
    told = list(dict.fromkeys(told))
    more = [f"{len(told) - SHOWN} more"] if len(told) > SHOWN else []
    return ". ".join([*told[:SHOWN], *more])


def _first(row: Mapping) -> str:
    return str(row.get("note") or "").split(";")[0].strip() or "no reason was given"


def _named(planning: Mapping, *keys: str) -> list[str]:
    return [str(x) for k in keys for x in planning.get(k) or ()]


def _pairs(campus: Mapping) -> list[tuple[str, str, str]]:
    """Each branch: its two buses and its name in the network."""
    out = []
    ends = {"transformers": ("hv_bus", "lv_bus"), "lines": ("from_bus", "to_bus"), "cables": ("from_bus", "to_bus")}  # fmt: skip
    for table, (a, b) in ends.items():
        for key, row in (campus.get(table) or {}).items():
            out.append((row[a], row[b], str(row.get("pypsa_name") or key)))
    return out


def _name(campus: Mapping, element) -> str:
    """The name in the network of a unit, or of a branch that the study calls by its buses and a number."""
    unit = campus["units"].get(element)
    if unit is not None:
        return str(unit.get("pypsa_name") or element)
    for a, b, _ in _pairs(campus):
        for one, other in ((a, b), (b, a)):
            ends, _, number = str(element).rpartition("-")
            if ends == f"{one}-{other}" and number.isdigit():
                alike = [n for x, y, n in _pairs(campus) if {x, y} == {a, b}]
                if 0 < int(number) <= len(alike):
                    return alike[int(number) - 1]
    return str(element)


def _only_the_grid(campus: Mapping, element) -> bool:
    """Whether the loss of this branch leaves the site in one piece, without the grid."""
    grid = campus["pcc"]["bus"]
    if _name(campus, element) not in {n for a, b, n in _pairs(campus) if grid in (a, b)}:  # fmt: skip
        return False
    rest = {b for b in campus["buses"] if b != grid}
    seen, ahead = set(), [next(iter(rest))] if rest else []
    while ahead:
        here = ahead.pop()
        seen.add(here)
        ahead += [x for a, b, _ in _pairs(campus) for x in ((b,) if a == here else (a,) if b == here else ()) if x not in seen and x != grid]  # fmt: skip
    return seen == rest


@dataclass(frozen=True)
class _Words:
    """What one screen can say. ``closer``: it needs a closer study. ``open``: it had nothing to judge."""

    problem: frozenset[str]
    fine: frozenset[str]
    closer: frozenset[str] = frozenset()
    open: frozenset[str] = frozenset()


def _w(*sets) -> _Words:
    return _Words(*(frozenset(x) for x in sets))


SCREENS = {
    "Voltage stability": _w({"no_operating_point", "nose_below_planned"}, {"solved"}, (), {"not_solved"}),
    "Torsional interaction with converters": _w({"flag"}, {"clear"}, {"check"}, {"not evaluated", "error"}),
    "System strength": _w({"very_weak", "weak"}, {"moderate", "strong"}),
    "Harmonics": _w({"flag", "fail"}, {"clear", "pass"}, (), {"unknown"}),
    "Voltage dips": _w({"trips"}, {"rides"}, (), {"unknown"}),
    "Restart": _w({"fail"}, {"pass"}, (), {"unknown"}),
}  # fmt: skip


def _found(study: Mapping) -> dict[str, list]:
    """The words of each screen, None where a row has none."""

    def rows(part: str, *tables: str):
        found = study.get(part) or {}
        return [r for t in tables for r in found.get(t) or ()]

    ssti = study.get("ssti_screens") or {}
    uif, subsync = ssti.get("uif") or {}, ssti.get("subsync") or {}
    return {
        "Voltage stability": ["nose_below_planned" if r.get("nose_below_planned") else r.get("verdict") for r in rows("voltage_stability", "rows")],
        "Torsional interaction with converters": [uif.get("verdict"), uif.get("island_verdict"), subsync.get("verdict")],
        "System strength": [r.get("band_worst") for r in rows("strength", "rows", "groups")],
        "Harmonics": [r.get("verdict") for r in [*rows("harmonic_scan", "resonance"), *rows("harmonic_emission", "rows")]],
        "Voltage dips": [r.get("verdict") for r in rows("dips_restart", "dip_trips")],
        "Restart": [r.get("start_verdict") for r in rows("dips_restart", "restart")],
    }  # fmt: skip


def _screens(study: Mapping) -> dict[str, tuple[bool | None, str]]:
    """What each screen found: whether it shows a problem, None where it gave no whole answer."""
    out = {}
    for name, found in _found(study).items():
        words, known = {x for x in found if x is not None}, SCREENS[name]
        new = words - known.problem - known.fine - known.closer - known.open
        if new:
            logger.warning("grid checks: %s says %s, which is not known here", name, new)  # fmt: skip
        if words & known.problem:
            out[name] = (True, "shows a problem")
        elif new:
            out[name] = (None, "gave an answer that this version does not know")
        elif words & known.closer:
            out[name] = (None, "needs a closer study")
        elif words and words <= known.fine and None not in found:
            out[name] = (False, "shows no problem")
        elif words & known.fine:
            out[name] = (None, "shows no problem in what it could judge, and could not judge all")  # fmt: skip
        else:
            out[name] = (None, "gave no answer")
    return out


def not_covered(screens: Mapping[str, tuple[bool | None, str]], alone: bool) -> tuple[C.LeftOut, ...]:  # fmt: skip
    """What the grid checks do not decide, each screen with its own result. ``alone``: whether running without the grid
    was checked."""
    out = [
        C.LeftOut(
            f"screen:{k}",
            f"{name} is only screened and does not count here: the screen {told}. A dynamic study decides it",
            C.WORSE,
        )
        for k, (name, (_, told)) in enumerate(screens.items())
    ]
    text = (
        "The moment in which the grid is lost is judged by a frequency model of the whole site only, without voltages"
        if alone
        else f"Frequency and voltage without the grid are not judged: {NO_SETTINGS}"
    )
    return (*out, C.LeftOut("grid_loss", text, C.WORSE))


def _overall(checks: list[C.Check], screens: Mapping) -> str:
    """One line for all of it, which never says that the checks pass while a screen shows a problem."""
    parts = []
    for status, word in ((C.FAIL, "Failed"), (C.OPEN, "Not decided"), (C.PASS, "Passed")):  # fmt: skip
        names = [x.label for x in checks if x.status == status]
        if names:
            parts.append(f"{word}: {', '.join(names)}")
    bad = [name for name, (problem, _) in screens.items() if problem]
    text = f"{len(screens)} screens do not count here"
    if bad:
        text += f"; {len(bad)} of them {'shows' if len(bad) == 1 else 'show'} a problem: {', '.join(bad).lower()}"  # fmt: skip
    return ". ".join([*parts, text])


def _worst(checks: list[C.Check]) -> str:
    found = {x.status for x in checks}
    if C.FAIL in found:
        return C.FAIL
    if C.OPEN in found or C.PASS not in found:
        return C.OPEN
    return C.PASS
