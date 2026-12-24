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
from dataclasses import dataclass, field

import yaml
from fastapi import HTTPException

from services.integrated_design import contracts as C
from services.integrated_design import normal_operation

logger = logging.getLogger(__name__)

NAME = "campus study"
#: The settings of the study besides the grid code.
SETTINGS = {"invest": False}
#: The file of the project's own model, in its folder.
CAMPUS_FILE = "campus_electrical/campus_input.yaml"
OWN_FILE = (
    "The electrical model is drafted from this design. The equipment in the project's own campus file is not used. Its "
    "frequency, and the values of the grid connection and the power factors with a stated source are"
)
CHOSEN_HOURS = "Judged in chosen hours, not in every hour"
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
_ALONE = {**_BRANCH, "unit": "*", "load": "*"}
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
ISLAND, N_1 = "island", "n_1"
#: The screens of the study: what each found, in the words the study uses.
_PROBLEM = {"flag", "fail", "reject", "very_weak", "weak"}
_FINE = {"clear", "pass", "strong", "moderate"}


def available() -> bool:
    from services import campus_electrical_service as ce

    return ce.CAMPUS_AVAILABLE


def run(n, cfg, island: Mapping | None, folder: pathlib.Path, code: Mapping | None, pin: str, design, *, stopped) -> tuple[C.Compliance, tuple[C.LeftOut, ...]]:  # fmt: skip
    """``n``: the network of the design, all sizes fixed; it is changed. ``cfg``: the project's settings.
    ``island``: those for running without the grid, for this set. ``code``: the grid code, its id and content, None for
    a site without a grid; ``pin``: its digest. The checks, and what they do not cover. Raises
    ``campus_electrical_service.CampusRunAborted`` when ``stopped`` says so."""
    from services import campus_electrical_service as ce

    strategy = C.Pinned("the settings of the campus study", C.fingerprint(SETTINGS))
    grid_code = C.Pinned(code["id"], pin) if code else None
    with tempfile.TemporaryDirectory(prefix="grid-checks-") as tmp:
        own = pathlib.Path(tmp)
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
        if island is not None:
            from services.adequacy.island_config import SIDECAR_NAME

            (own / SIDECAR_NAME).write_text(
                json.dumps(_of_units(n, island)), encoding="utf-8"
            )
        normal = normal_operation.dispatch(n, cfg, own, island=True)
        if normal.solved is None:
            why = f"The grid checks need a dispatch of this design, and there is none: {normal.reason}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why), ()
        with ce._netcdf_lock():
            n.export_to_netcdf(own / ce.NETWORK_FILE)
        settings = dict(SETTINGS)
        if code:
            settings["profile"] = code["id"]
            _own_profile(project, code)
        try:
            spec = yaml.safe_load(ce.draft(project, overwrite=True)["campus_yaml"])
            typed.into(spec["campus"])
            ce.save_campus(project, yaml.safe_dump(spec, sort_keys=False))
            study = ce.run(project, settings, should_stop=stopped)["results"]
        except HTTPException as exc:
            told = exc.detail
            told = told.get("message") if isinstance(told, dict) else told
            why = f"The electrical model of this design could not be checked: {_no_path(told, own)}"
            return C.Compliance(design, C.OPEN, (), grid_code, strategy, reason=why), ()
        campus = spec["campus"]
        rows = study.get("compliance") or []
        checks = [_check(x, study, campus, code) for x in rows if not _no_limit(x)]
        if not rows:
            checks = [_made(C.OPEN, id="load_flow", label="Load flow and fault level", detail="The study gave no result", engine=NAME, source=_SOURCE, assumed=None)]  # fmt: skip
        alone = None
        if island is not None:
            alone = _island(own / ce.SUBDIR / "run", campus)
            checks.append(alone)
        planning = dict(study.get("planning") or {})
        if planning.get("error"):
            planning["error"] = _no_path(planning["error"], own)
        checks.append(_n_1(planning, campus, alone))
    free = [LABELS.get(x["check"], "Grid check") for x in rows if _no_limit(x)]
    screens = _screens(study)
    told = [OWN_FILE]
    if free and code:
        told.append(f"No limit in the grid code {code['id']}: {', '.join(free)}")
    told.append(_overall(checks, screens))
    return C.Compliance(
        design,
        _worst(checks),
        tuple(checks),
        grid_code,
        strategy,
        reason=". ".join(told),
    ), not_covered(screens)


@dataclass(frozen=True)
class Typed:
    """What the project's own campus file says with a stated source and what holds for every design: the frequency, the
    grid connection as the operator gave it, and the power factor of each load by its name in the network."""

    f_hz: float | None = None
    pcc: Mapping[str, Mapping] = field(default_factory=dict)
    pf: Mapping[str, Mapping] = field(default_factory=dict)

    @classmethod
    def of(cls, folder) -> Typed:
        """Raises ``Unreadable`` for a file that is there and is no campus."""
        path = pathlib.Path(folder) / CAMPUS_FILE
        if not path.is_file():
            return cls()
        from gridspine.schema.refusal import load_yaml

        try:
            campus = load_yaml(path.read_bytes())["campus"]
            pcc, units = campus["pcc"], campus["units"]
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
            # One end is from the operator and the assumed other one contradicts it: it keeps its distance, and stays
            # assumed. Two stated ends that contradict each other are refused by the study.
            if "sk_max_mva" not in self.pcc:
                high["value"] = low["value"] / share
            elif "sk_min_mva" not in self.pcc:
                low["value"] = high["value"] * share
        for u in campus["units"].values():
            if u.get("kind") == "load" and u.get("pypsa_name") in self.pf:
                u["pf"] = copy.deepcopy(dict(self.pf[u["pypsa_name"]]))


class Unreadable(ValueError):
    """The project's campus file is there and cannot be read."""


def _no_path(text, folder: pathlib.Path) -> str:
    """A result is read by others too: the folder of the run says nothing to them."""
    return str(text).replace(str(folder), "the run")


def _stated(x) -> bool:
    from gridspine.schema.sources import WRITTEN_BY_DRAFT, is_assumed

    if not isinstance(x, Mapping) or x.get("value") is None:
        return False
    # What a draft wrote from the project is in the new draft too, as the project is now.
    return not is_assumed(x.get("source")) and x["source"] not in WRITTEN_BY_DRAFT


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
        # "calculated" has an assumed factor in it (gridspine.schema.sources).
        return x.get("source") in ("assumed", "calculated") or any(
            map(_any_assumed, x.values())
        )
    return isinstance(x, list) and any(map(_any_assumed, x))


def _number(x) -> float | None:
    return None if x is None or not math.isfinite(float(x)) else float(x)


def _no_limit(row: Mapping) -> bool:
    """A question the grid code does not ask: the study could not judge it and has no limit for it."""
    limits = (row.get(k) for k in ("limit", "limit_min", "limit_max"))
    return row["status_as_is"] == "unknown" and all(_number(x) is None for x in limits) and _number(row.get("value")) is None  # fmt: skip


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
        told = f"No rating is entered for the switchgear at {', '.join(bare)}"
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


def _island(study: pathlib.Path, campus: Mapping) -> C.Check:
    """Whether frequency and voltage hold when the site runs without the grid."""
    from services import campus_island_verdict

    found = campus_island_verdict.judge(study)
    status = C.FAIL if found.fails else C.PASS if found.passes else C.OPEN
    text = found.verdict
    return C.Check(
        ISLAND,
        "Frequency and voltage without the grid",
        status,
        f"{text[:1].upper()}{text[1:].rstrip('.')}. {CHOSEN_HOURS}",
        NAME,
        _SOURCE,
        assumed=_assumed(campus, _ALONE),
    )


def _n_1(planning: Mapping | None, campus: Mapping, alone: C.Check | None) -> C.Check:
    """Whether the site holds when any one unit or branch is lost. A case that only cuts it off from the grid is the
    question of ``alone``, when that has an answer."""
    failed, open_, loading = [], [], []
    if not planning or planning.get("error") or not planning.get("rows"):
        why = (planning or {}).get("error")
        open_.append(f"The study gave no result{f': {why}' if why else ''}")
    else:
        for r in planning["rows"]:
            lost = _name(campus, r["contingency_id"])
            when = f"Loss of {lost} at hour {r['hour']}"
            if r["islanded"] and _only_the_grid(campus, r["contingency_id"]):
                if alone is None or alone.status == C.OPEN:
                    open_.append(
                        f"{when}: whether the site can then run without the grid is not judged"
                    )
            elif r["verdict"] == "fail" and r["islanded"]:
                failed.append(
                    f"{when}: {_number(r['load_lost_mw']) or 0:.1f} MW of load are cut off"
                )
            elif not r["converged"]:
                open_.append(f"{when}: the load flow has no solution")
            elif r["verdict"] == "fail":
                pct = max((_number(r[f"stage{k}_loading_pct"]) or 0.0, k) for k in (1, 2))  # fmt: skip
                if pct[0] > 100:
                    loading.append(pct[0])
                    at = _name(campus, r[f"stage{pct[1]}_branch"])
                    failed.append(f"{when}: {at} at {pct[0]:.0f} % of its rating")
                else:
                    failed.append(f"{when}: {_first(r)}")
            elif r["verdict"] != "pass":
                open_.append(f"{when}: {_first(r)}")
        open_ += [f"{x} was not judged" for x in _named(planning, "excluded", "unscreened")]  # fmt: skip
    status = C.FAIL if failed else C.OPEN if open_ else C.PASS
    told = list(dict.fromkeys(failed + open_))
    more = [f"{len(told) - SHOWN} more"] if len(told) > SHOWN else []
    return _made(
        status,
        id=N_1,
        label="Loss of one unit or branch",
        detail=". ".join([*told[:SHOWN], *more, CHOSEN_HOURS]),
        engine=NAME,
        source=_SOURCE,
        value=max(loading) if loading and len(loading) == len(failed) else None,
        high_limit=100.0 if loading and len(loading) == len(failed) else None,
        unit="%" if loading and len(loading) == len(failed) else None,
        assumed=_assumed(campus, _FLOW),
    )


SHOWN = 4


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
    at_grid = [x for x in _pairs(campus) if grid in x[:2]]
    if len(at_grid) != 1 or at_grid[0][2] != _name(campus, element):
        return False
    rest = {b for b in campus["buses"] if b != grid}
    seen, ahead = set(), [next(iter(rest))] if rest else []
    while ahead:
        here = ahead.pop()
        seen.add(here)
        ahead += [x for a, b, _ in _pairs(campus) for x in ((b,) if a == here else (a,) if b == here else ()) if x not in seen and x != grid]  # fmt: skip
    return seen == rest


def _screens(study: Mapping) -> dict[str, tuple[bool | None, str]]:
    """What each screen found: whether it shows a problem, None where it gave no answer."""

    def rows(part: str, *tables: str):
        found = study.get(part) or {}
        return [r for t in tables for r in found.get(t) or ()]

    ssti = study.get("ssti_screens") or {}
    found = {
        "Voltage stability": [
            "flag" if r.get("nose_below_planned") else "clear" if r.get("verdict") == "solved" else None
            for r in rows("voltage_stability", "rows")
        ],
        "Torsional interaction with converters": [
            (ssti.get("uif") or {}).get("verdict"),
            (ssti.get("uif") or {}).get("island_verdict"),
            (ssti.get("subsync") or {}).get("verdict"),
        ],
        "System strength": [r.get("band_worst") for r in rows("strength", "rows", "groups")],
        "Harmonics": [r.get("verdict") for r in [*rows("harmonic_scan", "resonance"), *rows("harmonic_emission", "rows")]],
        "Voltage dips": [r.get("verdict") for r in rows("dips_restart", "dip_trips")],
        "Restart": [r.get("start_verdict") for r in rows("dips_restart", "restart")],
    }  # fmt: skip
    out = {}
    for name, words in found.items():
        if _PROBLEM & set(words):
            out[name] = (True, "shows a problem")
        elif words and set(words) <= _FINE:
            out[name] = (False, "shows no problem")
        elif _FINE & set(words):
            out[name] = (None, "shows no problem in what it could judge, and could not judge all")  # fmt: skip
        else:
            out[name] = (None, "gave no answer")
    return out


def not_covered(screens: Mapping[str, tuple[bool | None, str]]) -> tuple[C.LeftOut, ...]:  # fmt: skip
    """What the grid checks do not decide, each screen with its own result."""
    out = [
        C.LeftOut(
            f"screen:{k}",
            f"{name} is only screened and does not count here: the screen {told}. A dynamic study decides it",
            C.WORSE,
        )
        for k, (name, (_, told)) in enumerate(screens.items())
    ]
    text = "The moment in which the grid is lost is judged by a frequency model of the whole site only, without voltages"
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
