"""
The study basis (DC chain 40): one project record of the system boundary and
the study criteria, so every chain stage reads the same limits.

- ``boundary``: the point of connection (``poc``: bus and link), the assets in
  the model, the assets left out and the grid role (island, grid-connected, or
  both).
- ``criteria``: one entry per id in ``CRITERIA``, each with a value, unit,
  pass rule, source and its citation. ``source`` is ``code`` (a public grid code
  or standard, named in ``cite``) or ``user_choice`` (the app's or the user's
  choice, explained in ``note``). A criterion with no target yet is
  ``reported`` with no value.

The basis is stored on the project meta inside the study chain's own key
(``study_chain.basis``, ``services.study_chain``). An absent basis reads as
``default_basis`` of the project's template; a stored one that fails
``validate`` is reported as invalid, never replaced by the default.

A stage reads its limits through ``limits_for(stage, basis)`` and pins the
criteria it judged in its stage record (``inputs.basis``, ``record.py``). The
pin is ``criterion_fingerprint``: the value, unit, metric and pass rule. A
change of citation, note or source alone does not change what a stage judged,
so it marks nothing out of date.

Confidentiality (SAGC-1, GC-TEXT-1): defaults cite public grid codes and
generic engineering only; a placeholder is a user choice with its note.
"""

from __future__ import annotations

import copy
import math
import re
from typing import Any
from collections.abc import Mapping

from harness.guards import fingerprint

SCHEMA_VERSION = 1

GRID_ROLES = ("island", "grid_connected", "both")
CODE, USER_CHOICE = "code", "user_choice"
SOURCES = (CODE, USER_CHOICE)
AT_MOST, AT_LEAST, WITHIN, REPORTED = "<=", ">=", "within", "reported"
PASS_RULES = (AT_MOST, AT_LEAST, WITHIN, REPORTED)

#: id → label, the unit a stored criterion must carry (None: any text), the
#: pass rules it may carry, and the value bounds a judged value keeps to.
CRITERIA: dict[str, dict[str, Any]] = {
    "availability": {
        "label": "Availability target",
        "unit": "h/yr",
        "rules": (AT_MOST, REPORTED),
        "min": 0.0,
        "max": 8760.0,
    },
    "poc_ramp": {
        "label": "Ramp limit at the point of connection",
        "unit": "MW/min",
        "rules": (AT_MOST,),
        "min": 0.0,
        # A ramp limit of 0 MW/min is no limit to judge against: refused at write, as a template row (DC 40c R1).
        "min_exclusive": True,
        "max": math.inf,
    },
    "thd": {
        "label": "Voltage THD at the point of connection",
        "unit": "%",
        "rules": (AT_MOST,),
        "min": 0.0,
        "max": 100.0,
    },
    "pst": {
        "label": "Short-term flicker severity",
        "unit": "Pst",
        "rules": (AT_MOST,),
        "min": 0.0,
        "max": math.inf,
    },
    "unbalance": {
        "label": "Voltage unbalance (negative sequence)",
        "unit": "%",
        "rules": (AT_MOST,),
        "min": 0.0,
        "max": 100.0,
    },
    "frequency_band": {
        "label": "Frequency band, continuous operation",
        "unit": "Hz",
        "rules": (WITHIN,),
        "min": 0.0,
        "max": math.inf,
    },
    "voltage_band": {
        "label": "Voltage band at the point of connection",
        "unit": "pu",
        "rules": (WITHIN,),
        "min": 0.0,
        "max": math.inf,
    },
    "co2": {
        "label": "CO2 cap",
        "unit": "t/yr",
        "rules": (AT_MOST, REPORTED),
        "min": 0.0,
        "max": math.inf,
    },
    "cfe": {
        "label": "Carbon-free energy share",
        "unit": "%",
        "rules": (AT_LEAST, REPORTED),
        "min": 0.0,
        "max": 100.0,
    },
    "cost_basis": {
        "label": "Cost basis (money year)",
        "unit": None,
        "rules": (REPORTED,),
        "min": 0.0,
        "max": math.inf,
    },
}

#: What each stage judges. The report reads every criterion. A stage lists
#: only the criteria its runner reads (DC 40c, GK A (56) 1): the planning
#: solve applies no ramp limit at the point of connection, so planning does
#: not judge ``poc_ramp``.
STAGE_CRITERIA: dict[str, tuple[str, ...]] = {
    "inputs": (),
    "load": ("poc_ramp", "thd", "pst", "unbalance"),
    "time_base": (),
    "ram": ("availability",),
    "planning": ("availability", "co2", "cfe", "cost_basis"),
    "dispatch": ("co2", "cfe", "frequency_band", "voltage_band"),
    "dynamics": ("frequency_band", "voltage_band", "poc_ramp"),
    "report": tuple(CRITERIA),
}
#: The same for the steps of the integrated design (``record.DESIGN``): the
#: goal the upgrade has to reach.
DESIGN_CRITERIA: dict[str, tuple[str, ...]] = {
    "baseline": (),
    "upgrade": ("availability",),
    "compliance": (),
}

#: The criteria the project's settings hold (owner decision, DC 40b option (a):
#: one source). The Goal card and the finance settings set them; the basis
#: always carries the live values (``settings_criteria`` / ``with_settings``)
#: and an override of one is refused with where it is set.
SETTINGS_CRITERIA: dict[str, str] = {
    "availability": "the goal",
    "co2": "the goal",
    "cfe": "the goal",
    "cost_basis": "the finance settings",
}

#: The criteria a set grid-code profile can state (DC-COH-D3: one source), with
#: the profile's field in plain words. When the project has set a grid code
#: that states one, the basis reads it live (``with_grid_code``) and an
#: override or reset of it is refused, naming that field.
GRID_CODE_FIELDS: dict[str, str] = {
    "thd": "THD limit",
    "pst": "Pst flicker limit",
    "unbalance": "unbalance limit",
    "voltage_band": "voltage band",
    "frequency_band": "continuous frequency range",
}

#: The fields a criterion's fingerprint covers (what a stage judged by).
FINGERPRINT_FIELDS = ("value", "unit", "metric", "pass_rule")

#: The grid-code profiles the default reads (``gridspine/templates/data/grid_codes.yaml``).
PQ_PROFILE = "generic_assumed"
FREQUENCY_PROFILE = "eu_rfg_dcc_ce"
_FREQ_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*Hz unlimited")

_GRID_ROLE_OF = {
    "strong_grid": "grid_connected",
    "weak_flexible": "both",
    "off_grid": "island",
}


class BasisError(ValueError):
    """A study basis that breaks the schema. The message names the criterion
    (a known id only) and the field, never a stored value."""


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise BasisError(message)


def _text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _finite(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _check_value(cid: str, spec: dict, rule: str, value: Any) -> Any:
    lo, hi = spec["min"], spec["max"]
    if rule == REPORTED:
        _need(
            value is None or _text(value) or _finite(value),
            f"criterion {cid}: a reported value is empty, text or a finite number",
        )
        _need(
            not _finite(value) or lo <= value <= hi,
            f"criterion {cid}: the value is outside {lo:g} to {hi:g}",
        )
        return value
    if rule == WITHIN:
        _need(
            isinstance(value, (list, tuple)) and len(value) == 2,
            f"criterion {cid}: the 'within' rule needs a band [low, high]",
        )
        _need(
            all(_finite(v) for v in value),
            f"criterion {cid}: both band ends must be finite numbers",
        )
        _need(
            value[0] <= value[1],
            f"criterion {cid}: the band's low end is above its high end",
        )
        _need(
            lo <= value[0] and value[1] <= hi,
            f"criterion {cid}: the band is outside {lo:g} to {hi:g}",
        )
        return [value[0], value[1]]
    _need(
        not isinstance(value, (list, tuple)),
        f"criterion {cid}: a band needs the 'within' rule, not '{rule}'",
    )
    _need(_finite(value), f"criterion {cid}: the value must be a finite number")
    _need(lo <= value <= hi, f"criterion {cid}: the value is outside {lo:g} to {hi:g}")
    if spec.get("min_exclusive"):
        _need(value > lo, f"criterion {cid}: the value must be above {lo:g}")
    return value


def _criterion(cid: str, raw: Any) -> dict:
    spec = CRITERIA[cid]
    _need(isinstance(raw, Mapping), f"criterion {cid} must be an object")
    unit = raw.get("unit")
    _need(_text(unit), f"criterion {cid} has no unit")
    _need(
        spec["unit"] is None or unit == spec["unit"],
        f"criterion {cid}: the unit must be {spec['unit']}",
    )
    rule = raw.get("pass_rule")
    _need(rule is not None, f"criterion {cid} has no pass rule")
    _need(
        rule in spec["rules"],
        f"criterion {cid}: the pass rule must be one of {', '.join(spec['rules'])}",
    )
    source = raw.get("source")
    _need(source is not None, f"criterion {cid} has no source")
    _need(
        source in SOURCES,
        f"criterion {cid}: the source must be one of {', '.join(SOURCES)}",
    )
    if source == CODE:
        _need(
            _text(raw.get("cite")),
            f"criterion {cid}: a grid-code criterion cites its code or standard",
        )
    else:
        _need(
            _text(raw.get("note")),
            f"criterion {cid}: a user choice says where its value comes from (note)",
        )
    value = _check_value(cid, spec, rule, raw.get("value"))
    out = {"value": value, "unit": unit, "pass_rule": rule, "source": source}
    for key in ("metric", "cite", "note"):
        if raw.get(key) is not None:
            _need(_text(raw.get(key)), f"criterion {cid}: {key} must be text")
            out[key] = raw[key]
    return out


def _names(raw: Any, what: str) -> list[str]:
    _need(
        isinstance(raw, list) and all(_text(v) for v in raw),
        f"boundary {what} must be a list of names",
    )
    return list(raw)


def _boundary(raw: Any) -> dict:
    _need(isinstance(raw, Mapping), "the boundary must be an object")
    poc = raw.get("poc")
    if poc is not None:
        _need(isinstance(poc, Mapping), "the boundary's poc must be an object")
        for key in ("bus", "link"):
            _need(
                poc.get(key) is None or _text(poc.get(key)),
                f"the boundary's poc {key} must be a name",
            )
        poc = {"bus": poc.get("bus"), "link": poc.get("link")}
    role = raw.get("grid_role")
    _need(role in GRID_ROLES, f"the grid role must be one of {', '.join(GRID_ROLES)}")
    out = {
        "poc": poc,
        "assets_in": _names(raw.get("assets_in"), "assets_in"),
        "assets_out": _names(raw.get("assets_out"), "assets_out"),
        "grid_role": role,
    }
    # Why the boundary was changed (DC 40b S2b); absent on a default or a
    # basis stored before, so those keep their bytes.
    if raw.get("note") is not None:
        _need(_text(raw.get("note")), "the boundary's note must be text")
        out["note"] = raw["note"]
    return out


def validate(raw: Any) -> dict:
    """The basis in canonical form; BasisError naming the criterion and the
    field when it breaks the schema. Every id in ``CRITERIA`` is present and
    no other."""
    _need(isinstance(raw, Mapping), "a study basis must be an object")
    _need(
        raw.get("schema_version") == SCHEMA_VERSION,
        f"a study basis has schema version {SCHEMA_VERSION}",
    )
    criteria = raw.get("criteria")
    _need(isinstance(criteria, Mapping), "the criteria must be an object")
    _need(all(k in CRITERIA for k in criteria), "the criteria hold an unknown id")
    missing = [cid for cid in CRITERIA if cid not in criteria]
    _need(not missing, f"the criteria miss {', '.join(missing)}")
    return {
        "schema_version": SCHEMA_VERSION,
        "boundary": _boundary(raw.get("boundary")),
        "criteria": {cid: _criterion(cid, criteria[cid]) for cid in CRITERIA},
    }


def criterion_fingerprint(criterion: Mapping | None) -> str:
    """What a stage pins a criterion with: ``FINGERPRINT_FIELDS`` only; an
    absent criterion has its own."""
    if criterion is None:
        return fingerprint(None)
    return fingerprint({k: criterion.get(k) for k in FINGERPRINT_FIELDS})


def limits_for(stage: str, basis: Mapping) -> dict[str, dict]:
    """The criteria ``stage`` judges (``STAGE_CRITERIA``, or
    ``DESIGN_CRITERIA`` for a step of the integrated design), read from
    ``basis`` (validated here), each with its label."""
    judges = {**STAGE_CRITERIA, **DESIGN_CRITERIA}
    _need(stage in judges, "unknown stage")
    criteria = validate(basis)["criteria"]
    return {
        cid: {**criteria[cid], "label": CRITERIA[cid]["label"]} for cid in judges[stage]
    }


def not_held(cid: str, held_by: str | None) -> None:
    """Refuse ``cid`` when a set grid code (titled ``held_by``) states it."""
    field = str(GRID_CODE_FIELDS.get(cid))
    _need(
        held_by is None,
        f"{field[0].upper()}{field[1:]}: set by the grid code {held_by}. "
        "Change the grid code in Grid connection, not the study basis.",
    )


def override(
    basis: Mapping,
    cid: str,
    value: Any,
    note: str,
    held: Mapping[str, str] | None = None,
) -> dict:
    """``basis`` with criterion ``cid`` set to ``value`` as a user choice.
    Unit and pass rule stay as they are; the result is validated. A criterion
    the settings hold (``SETTINGS_CRITERIA``) is refused with where it is set.
    An unchanged value with an unchanged note returns the basis as it is; an
    unchanged value with a new note stores the note on a user choice (the note
    is outside ``FINGERPRINT_FIELDS``, so nothing goes out of date) and is
    refused on a cited code, which only a new value overrides. A criterion
    the set grid code states (``held``: id → the code's title) is refused
    naming the profile field."""
    current = validate(basis)
    _need(cid in CRITERIA, "unknown criterion id")
    _need(
        cid not in SETTINGS_CRITERIA,
        f"criterion {cid} is set in {SETTINGS_CRITERIA.get(cid)}, not in the study basis",
    )
    not_held(cid, (held or {}).get(cid))
    _need(_text(note), f"criterion {cid}: an override says why (note)")
    old = current["criteria"][cid]
    if isinstance(value, tuple):
        value = list(value)
    if value == old["value"]:
        if old["source"] == CODE:
            _need(
                False,
                f"criterion {cid}: the value is the cited code's; change the value to override it",
            )
        if note == old.get("note"):
            return current
        out = copy.deepcopy(current)
        out["criteria"][cid] = {**old, "note": note}
        return validate(out)
    new = {k: v for k, v in old.items() if k != "cite"}
    new.update(value=value, source=USER_CHOICE, note=note)
    out = copy.deepcopy(current)
    out["criteria"][cid] = new
    return validate(out)


def settings_criteria(template: Mapping | None, solver_config: Mapping | None) -> dict:
    """The criteria the settings hold (``SETTINGS_CRITERIA``), built from the
    project's template marker and solver settings: availability from the
    reliability goal, CO2, CFE and the cost basis from the solver settings.
    ``default_basis`` and ``with_settings`` both build them here (one builder).
    A setting that is there but cannot be read raises BasisError naming it."""
    from services.reliability_goal import availability_criterion, effective_goal

    config = dict(solver_config or {})
    goal = effective_goal(config, dict(template or {}))
    return {
        "availability": availability_criterion(goal),
        "co2": _co2(config),
        "cfe": _cfe(config),
        "cost_basis": _cost_basis(config),
    }


def with_boundary(basis: Mapping, boundary: Any, note: str) -> dict:
    """``basis`` with its boundary replaced by ``boundary`` and why
    (``note``, required), validated (the criteria stay as they are)."""
    _need(_text(note), "the boundary: a change says why (note)")
    _need(isinstance(boundary, Mapping), "the boundary must be an object")
    out = copy.deepcopy(validate(basis))
    out["boundary"] = {**boundary, "note": note}
    return validate(out)


def reset(
    basis: Mapping, default: Mapping, cid: str, held: Mapping[str, str] | None = None
) -> dict:
    """``basis`` with criterion ``cid`` back to ``default``'s (the template
    default), validated. A criterion the settings hold, or the set grid code
    states (``held``), is refused with where it is set, as ``override``
    refuses it."""
    current = validate(basis)
    _need(cid in CRITERIA, "unknown criterion id")
    _need(
        cid not in SETTINGS_CRITERIA,
        f"criterion {cid} is set in {SETTINGS_CRITERIA.get(cid)}, not in the study basis",
    )
    not_held(cid, (held or {}).get(cid))
    out = copy.deepcopy(current)
    out["criteria"][cid] = copy.deepcopy(dict(validate(default)["criteria"][cid]))
    return validate(out)


def validate_settings(live: Mapping) -> dict:
    """``live`` (``settings_criteria``) with each criterion validated, so a
    setting that breaks the schema is a named problem, never a 500."""
    return {cid: _criterion(cid, live.get(cid)) for cid in SETTINGS_CRITERIA}


def with_settings(basis: Mapping, live: Mapping) -> dict:
    """``basis`` with the ``SETTINGS_CRITERIA`` replaced by ``live``
    (``settings_criteria``), validated: a stored copy of a setting never
    stands for the setting."""
    out = copy.deepcopy(validate(basis))
    for cid in SETTINGS_CRITERIA:
        out["criteria"][cid] = copy.deepcopy(dict(live[cid]))
    return validate(out)


def with_grid_code(basis: Mapping, held: Mapping[str, Mapping]) -> dict:
    """``basis`` with each criterion the set grid code states (``held``,
    from ``grid_code_limits``) replaced by the code's, validated: a stored
    copy of a code's limit never stands for the code (DC-COH-D3)."""
    out = copy.deepcopy(validate(basis))
    for cid, criterion in held.items():
        out["criteria"][cid] = copy.deepcopy(dict(criterion))
    return validate(out)


# ── defaults ─────────────────────────────────────────────────────────────────


def _grid_codes():
    """``gridspine.templates.grid_codes``; BasisError when this build has no
    gridspine (packaging test: OPTIONAL_AT_RUNTIME), so the default basis is
    a named problem, never a 500."""
    try:
        from gridspine.templates import grid_codes
    except ImportError as exc:
        raise BasisError(
            "the grid-code profiles need the grid study engine, which this build does not have"
        ) from exc
    return grid_codes


def _load_profile(name: str) -> dict:
    return _grid_codes().load_grid_code(name)


def load_project_profile(name: str, profile_dirs=()) -> dict:
    """``_load_profile``, or a project's published profile when ``profile_dirs`` is given (GRID-04)."""
    if not profile_dirs:
        return _load_profile(name)
    return _grid_codes().load_grid_code(name, extra_dirs=profile_dirs)


def _from_limit(profile: dict, lim: Mapping, value: Any, unit: str, rule: str) -> dict:
    """One profile limit as a criterion: ``code`` cites the profile and clause;
    ``assumed`` (and ``extracted``, not yet confirmed) is a user choice whose
    note is the clause."""
    clause = str(lim.get("clause") or "")
    out = {"value": value, "unit": unit, "pass_rule": rule}
    if lim.get("source") == "code":
        return {**out, "source": CODE, "cite": f"{profile.get('title', '')}: {clause}"}
    prefix = (
        ""
        if lim.get("source") == "assumed"
        else "read from a document, not yet confirmed: "
    )
    return {**out, "source": USER_CHOICE, "note": f"{prefix}{clause}"}


def study_limits(profile: dict, poc_kv: float | None = None) -> dict[str, dict]:
    """The criteria a grid-code profile sets, through grid_codes' public API:
    THD, Pst, unbalance, the voltage band (at ``poc_kv``, or the profile's
    only band) and the continuous frequency band. A limit the profile does not
    set is left out."""
    band_for = _grid_codes().band_for

    out: dict[str, dict] = {}
    for cid, key, unit in (
        ("thd", "thd_limit_pct", "%"),
        ("pst", "pst_limit", "Pst"),
        ("unbalance", "unbalance_limit_pct", "%"),
    ):
        lim = profile.get(key)
        if isinstance(lim, Mapping) and _finite(lim.get("value")):
            out[cid] = _from_limit(profile, lim, float(lim["value"]), unit, AT_MOST)
    bands = profile.get("voltage_bands") or []
    band = (
        band_for(profile, poc_kv)
        if poc_kv is not None
        else (bands[0] if len(bands) == 1 else None)
    )
    if band is not None:
        out["voltage_band"] = _from_limit(
            profile, band, [float(band["v_min"]), float(band["v_max"])], "pu", WITHIN
        )
    for req in profile.get("dynamic_requirements") or []:
        m = (
            _FREQ_RE.match(str(req.get("value", "")))
            if req.get("id") == "frequency_ranges"
            else None
        )
        if m:
            out["frequency_band"] = _from_limit(
                profile, req, [float(m[1]), float(m[2])], "Hz", WITHIN
            )
    return out


#: Neither shipped profile sets a voltage-unbalance limit: a generic placeholder.
UNBALANCE_PLACEHOLDER = {
    "value": 2.0,
    "unit": "%",
    "pass_rule": AT_MOST,
    "source": USER_CHOICE,
    "note": (
        "generic engineering placeholder until a grid code is supplied: EN 50160 "
        "supply-voltage characteristic, negative-sequence unbalance up to 2 % "
        "(a network characteristic, not an emission limit allocated to this site)"
    ),
}


def _ledger_row(template: Mapping, item: str) -> Mapping | None:
    for row in template.get("ledger") or []:
        if isinstance(row, Mapping) and row.get("item") == item:
            return row
    return None


def _poc_ramp(template: Mapping) -> dict:
    """The ramp limit at the point of connection: the template's
    ``connection_ramp`` ledger row, else the PQ profile's load ramp, assumed and
    not scaled to the connection. A row that is there but is not a finite MW/min
    above 0 is refused by name, never read as absent (DC 40c R1)."""
    row = _ledger_row(template, "connection_ramp")
    if row is not None:
        # GK A D5: the refusal names the template and the row's unit or value (template data, not user input).
        whose = (
            f"the template {template['id']}'s"
            if _text(template.get("id"))
            else "the template's"
        )
        _need(
            row.get("unit") == "MW/min",
            f"{whose} connection ramp row is in {row.get('unit') or 'no unit'}, not MW/min",
        )
        _need(
            _finite(row.get("value")) and row["value"] > 0,
            f"{whose} connection ramp row reads {row.get('value')}, not a number above 0 MW/min",
        )
        return {
            "value": float(row["value"]),
            "unit": "MW/min",
            "pass_rule": AT_MOST,
            "source": USER_CHOICE,
            "note": str(row.get("note") or "the template's connection ramp row"),
        }
    load_variation_limits = _grid_codes().load_variation_limits

    profile = _load_profile(PQ_PROFILE)
    lim = load_variation_limits(profile)["load_ramp_mw_per_min"]
    return _from_limit(profile, lim, float(lim["value"]), "MW/min", AT_MOST)


def _unreadable(field: str) -> BasisError:
    """A saved setting that is there but cannot be read is named, never read
    as "not set" (review-gk N2b)."""
    return BasisError(f"the solver settings' {field} cannot be read")


def _co2(config: Mapping) -> dict:
    cap = config.get("co2_limit_t_per_yr")
    if cap is None or cap == 0:
        # None or 0 is "no cap" (reliability_goal.OFF_WHEN_FALSY).
        return {
            "value": None,
            "unit": "t/yr",
            "pass_rule": REPORTED,
            "source": USER_CHOICE,
            "note": "no CO₂ limit set in Goal: emissions are reported, not judged",
        }
    if not (_finite(cap) and cap > 0):
        raise _unreadable("co2_limit_t_per_yr")
    return {
        "value": float(cap),
        "unit": "t/yr",
        "pass_rule": AT_MOST,
        "source": USER_CHOICE,
        "note": "the project's CO₂ limit, set in Goal",
    }


def _cfe(config: Mapping) -> dict:
    share = config.get("min_cfe_share")
    if share is None or share == 0:
        # None or 0 is "off" (services.solver.cfe_constraint.target_of).
        return {
            "value": None,
            "unit": "%",
            "pass_rule": REPORTED,
            "source": USER_CHOICE,
            "note": "no carbon-free energy target set in Goal: the share is reported, not judged.",
        }
    if not (_finite(share) and 0 < share <= 1):
        raise _unreadable("min_cfe_share")
    return {
        "value": round(100.0 * share, 9),
        "unit": "%",
        "pass_rule": AT_LEAST,
        "source": USER_CHOICE,
        "note": "the project's carbon-free energy target, set in Goal.",
    }


def _cost_basis(config: Mapping) -> dict:
    finance = config.get("finance", {})
    if finance is None:
        finance = {}
    if not isinstance(finance, Mapping):
        raise _unreadable("finance")
    currency = finance.get("currency", "EUR")
    if not _text(currency):
        raise _unreadable("finance.currency")
    year = finance.get("currency_year")
    if year is None:
        return {
            "value": None,
            "unit": f"{currency} money year",
            "pass_rule": REPORTED,
            "source": USER_CHOICE,
            "note": "no money year set in the project's finance settings",
        }
    if not (_finite(year) and year == int(year) and year > 0):
        raise _unreadable("finance.currency_year")
    return {
        "value": int(year),
        "unit": f"{currency} money year",
        "pass_rule": REPORTED,
        "source": USER_CHOICE,
        "note": f"the project's cost basis: {currency} of {int(year)} (finance settings)",
    }


def _boundary_default(template: Mapping, archetype: str) -> dict:
    ramp, fault = (
        _ledger_row(template, "connection_ramp"),
        _ledger_row(template, "fault_level"),
    )
    link = ramp.get("entity") if ramp is not None else None
    bus = fault.get("entity") if fault is not None else None
    return {
        "poc": {"bus": bus, "link": link} if (bus or link) else None,
        "assets_in": ["every component in the project network"],
        "assets_out": ["the public network beyond the point of connection"],
        "grid_role": _GRID_ROLE_OF[archetype],
    }


def default_basis(
    template: Mapping | None,
    solver_config: Mapping | None = None,
    frequency_profile: str = FREQUENCY_PROFILE,
    profile_dirs=(),
) -> dict:
    """The basis a project starts from, built without user input from its
    template marker (``eh_template.json``, None without one) and its solver
    settings: power quality and the voltage band from the ``PQ_PROFILE``
    grid-code profile, the frequency band from ``frequency_profile`` (the
    project's grid code when one is set and states the band, else
    ``FREQUENCY_PROFILE``), the
    ramp limit from the template's ledger, availability and the grid role
    from the project's reliability goal (``reliability_goal.effective_goal``)
    and CO2, CFE and the cost basis from the solver settings. A setting that
    is there but cannot be read raises BasisError naming it."""
    from services.reliability_goal import effective_goal

    template = dict(template or {})
    config = dict(solver_config or {})
    goal = effective_goal(config, template)
    pq = study_limits(_load_profile(PQ_PROFILE))
    freq = study_limits(load_project_profile(frequency_profile, profile_dirs))
    if "frequency_band" not in freq and frequency_profile != FREQUENCY_PROFILE:
        # GRID-04: the project's code states no continuous band in the form read here (only "<a>-<b> Hz
        # unlimited" is). The band stays FREQUENCY_PROFILE's, as before the setting, but as an assumed
        # user choice whose note says so, never a cite of either code (GK A).
        set_title = load_project_profile(frequency_profile, profile_dirs).get(
            "title", frequency_profile
        )
        fallback = _load_profile(FREQUENCY_PROFILE)
        frequency_profile, freq = FREQUENCY_PROFILE, study_limits(fallback)
        if "frequency_band" in freq:
            band = {
                k: v
                for k, v in freq["frequency_band"].items()
                if k not in ("cite", "note")
            }
            freq["frequency_band"] = {
                **band,
                "source": USER_CHOICE,
                "note": f"{set_title} states no continuous frequency band; the band is "
                f"{fallback.get('title', FREQUENCY_PROFILE)}'s (assumed).",
            }
    _need(
        "frequency_band" in freq,
        f"the {frequency_profile} profile no longer states its continuous frequency band",
    )
    settings = settings_criteria(template, config)
    criteria = {
        "availability": settings["availability"],
        "poc_ramp": _poc_ramp(template),
        "thd": pq["thd"],
        "pst": pq["pst"],
        "unbalance": pq.get("unbalance", UNBALANCE_PLACEHOLDER),
        "frequency_band": freq["frequency_band"],
        "voltage_band": pq["voltage_band"],
        "co2": settings["co2"],
        "cfe": settings["cfe"],
        "cost_basis": settings["cost_basis"],
    }
    return validate(
        {
            "schema_version": SCHEMA_VERSION,
            "boundary": _boundary_default(template, goal["site_archetype"]["value"]),
            "criteria": criteria,
        }
    )
