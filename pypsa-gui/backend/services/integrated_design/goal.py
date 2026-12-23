# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The stored goal of an integrated design, and the one place that reads it (``read``).

The solver settings hold it in ``design_goal``; None is a project that has not set one. It says what is minimised and
lists the targets the user chose:

    {"minimise": "capex", "targets": [{"index": "share_delivered", "subject": "product", "product": "h2",
                                       "share_of": "contract", "limit": 0.99, "make_up_days": 30.0}, ...]}

* A limit with a setting of its own keeps it there (``SETTINGS``), so no goal has two values. The list only says that
  such a target is part of the goal, and has no limit.
* A stored list is the whole goal: a target that is not in it is not wanted, and nothing is added to it.
* Without a stored goal the limits set elsewhere hold, and what the site proposes stands beside them. A proposed limit
  never takes the place of one the project has.
* A target that has no meaning for the site is refused by name. It is never left out in silence, and never 0.

The caller says what the site is (``Offer``); nothing here knows a type of site.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from services import reliability_goal
from services.integrated_design import contracts as C
from services.study_chain.record import PROVENANCES

FIELD = "design_goal"
#: The targets whose limit is a setting of its own, by index and subject, with that setting and its name in the app.
SETTINGS = {
    ("lole", C.ALL_LOAD): ("target_lole_h", "allowed shortfall"),
    ("co2", C.WHOLE_SITE): ("co2_limit_t_per_yr", "CO2 limit"),
}
SUBJECTS = {
    C.ALL_LOAD: "load",
    C.CRITICAL_LOAD: "critical load",
    C.HEAT: "heat load",
    C.PRODUCT: "product",
    C.EXPORT: "export to the grid",
    C.WHOLE_SITE: "site",
}
_KEYS = frozenset(
    ("index", "subject", "product", "duration", "share_of", "limit", "make_up_days", "source")
)  # fmt: skip
_MOST_TEXT = 200
_BY_USER = C.Source("user", "set in the project")


class GoalError(ValueError):
    """A stored goal that breaks the schema, or that this site cannot have. The message is for the user."""


@dataclass(frozen=True)
class Offer:
    """What the site can be judged on: the ``subjects`` it has, its products, and the targets proposed for it."""

    subjects: frozenset[str]
    products: tuple[C.Product, ...] = ()
    proposed: tuple[C.Target, ...] = ()


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise GoalError(message)


def _held(index: Any, subject: Any) -> tuple[str, str] | None:
    return SETTINGS.get((index, subject))


def _target(raw: Mapping, limit: float, unit: str, source: C.Source) -> C.Target:
    """``raw`` as the contract's target; GoalError with the contract's own reason."""
    days = raw.get("make_up_days")
    try:
        return C.Target(
            index=raw["index"],
            subject=raw["subject"],
            rule=C.INDICES[raw["index"]].rule,
            limit=limit,
            unit=unit,
            source=source,
            product=raw.get("product"),
            duration=raw.get("duration", C.ANY_LENGTH),
            share_of=raw.get("share_of"),
            make_up=None if days is None else C.MakeUp(days, source),
        )
    except C.ContractError as e:
        raise GoalError(str(e)) from None


def _source(raw: Any) -> C.Source:
    """Who set a limit: the user, unless the entry says otherwise."""
    if raw is None:
        return _BY_USER
    _need(
        isinstance(raw, Mapping)
        and set(raw) == {"kind", "text"}
        and raw["kind"] in PROVENANCES
        and isinstance(raw["text"], str)
        and 0 < len(raw["text"].strip()) <= _MOST_TEXT,
        f"a target's source has a kind ({', '.join(PROVENANCES)}) and a text of at most {_MOST_TEXT} characters",
    )
    return C.Source(raw["kind"], raw["text"])


def _entry(raw: Any) -> dict:
    """One target of the stored list, without the keys that say nothing."""
    _need(isinstance(raw, Mapping), "a target must be an object")
    out = {k: v for k, v in raw.items() if v is not None}
    _need(set(out) <= _KEYS, "a target has a field nobody knows")
    index, subject = out.get("index"), out.get("subject")
    _need(isinstance(index, str) and index in C.INDICES, "a target needs an index the app knows")  # fmt: skip
    _need(isinstance(subject, str) and subject in SUBJECTS, "a target needs a subject the app knows")  # fmt: skip
    for key in ("product", "duration", "share_of"):
        text = out.get(key, "x")
        _need(isinstance(text, str) and 0 < len(text) <= _MOST_TEXT, f"a target's {key} must be a text")  # fmt: skip
    _need(index not in C.NOT_YET_JUDGED, f"no simulation can judge a target on {index} yet")  # fmt: skip
    held = _held(index, subject)
    if held is not None:
        _need(
            not set(out) - {"index", "subject"},
            f"the {held[1]} has a setting of its own ({held[0]}); the goal only says that it counts",
        )
        return out
    _need("limit" in out, f"a target on {index} needs a limit")
    _target(out, out["limit"], C.INDICES[index].unit or "-", _source(out.get("source")))  # fmt: skip
    return out


def validate(raw: Any) -> dict:
    """The stored goal in canonical form; GoalError saying what is wrong."""
    _need(isinstance(raw, Mapping), "the goal must be an object")
    _need(set(raw) <= {"minimise", "targets"}, "the goal has a field nobody knows")
    minimise, targets = raw.get("minimise", C.CAPEX), raw.get("targets", [])
    _need(isinstance(minimise, str) and minimise in C.MINIMISE, f"what is minimised is one of {', '.join(C.MINIMISE)}")  # fmt: skip
    _need(
        isinstance(targets, (list, tuple)) and len(targets) <= C.MAX_TARGETS,
        f"the targets must be a list of at most {C.MAX_TARGETS}",
    )
    entries = [_entry(x) for x in targets]
    scopes = [
        (x["index"], x["subject"], x.get("product"), x.get("duration", C.ANY_LENGTH))
        for x in entries
    ]
    _need(len(set(scopes)) == len(scopes), "each target can be in the goal once")
    return {"minimise": minimise, "targets": entries}


def valid(raw: Any) -> bool:
    try:
        validate(raw)
    except GoalError:
        return False
    return True


def _from_settings(config: Mapping, template: Mapping | None) -> dict[tuple[str, str], C.Target]:  # fmt: skip
    """The targets whose limit is a setting, where that has a value; the site type's own shortfall is assumed."""
    lole = reliability_goal.effective_goal(dict(config), dict(template or {}))["target_lole_h"]
    if lole["source"] == reliability_goal.STORED:
        found = lole["value"], _BY_USER
    elif lole["value"] is not None:
        found = lole["value"], C.Source(C.ASSUMED, "template value")
    else:
        found = lole["assumed"], C.Source(C.ASSUMED, "the app's default for this type of site")  # fmt: skip
    limits = {
        ("lole", C.ALL_LOAD): found,
        ("co2", C.WHOLE_SITE): (config.get("co2_limit_t_per_yr"), _BY_USER),
    }
    return {
        (index, subject): _target({"index": index, "subject": subject}, limit, C.INDICES[index].unit, source)
        for (index, subject), (limit, source) in limits.items()
        if limit is not None
    }  # fmt: skip


def _can_have(t: C.Target, offer: Offer) -> bool:
    known = {p.id for p in offer.products}
    return t.subject in offer.subjects and (t.product is None or t.product in known)


def read(config: Mapping, template: Mapping | None, offer: Offer) -> C.Goal:
    """The goal of the project with the solver settings ``config``, for the site of ``offer``. GoalError when the
    stored goal cannot be read, holds a target this site cannot have, or counts a limit that has no value."""
    raw = config.get(FIELD)
    stored = None if raw is None else validate(raw)
    settings = _from_settings(config, template)
    if stored is None:
        own = [t for t in settings.values() if _can_have(t, offer)]
        scopes = {t.scope for t in own}
        targets = own + [t for t in offer.proposed if t.scope not in scopes]
        return _goal(C.CAPEX, targets, offer)
    units = {p.id: p.contract_unit for p in offer.products}
    targets = []
    for x in stored["targets"]:
        index, subject, product = x["index"], x["subject"], x.get("product")
        _need(subject in offer.subjects, f"this site has no {SUBJECTS[subject]}, so it cannot have a target on it")  # fmt: skip
        _need(product is None or product in units, f"this site has no product “{product}”")  # fmt: skip
        held = _held(index, subject)
        if held is None:
            # Export is counted in MWh, a product in the unit of its contract.
            unit = C.INDICES[index].unit or units.get(product, "MWh/yr")
            targets.append(_target(x, x["limit"], unit, _source(x.get("source"))))
            continue
        _need((index, subject) in settings, f"the {held[1]} is part of the goal but has no value")  # fmt: skip
        targets.append(settings[index, subject])
    return _goal(stored["minimise"], targets, offer)


def _goal(minimise: str, targets: list[C.Target], offer: Offer) -> C.Goal:
    try:
        return C.Goal(minimise, tuple(targets), offer.products)
    except C.ContractError as e:
        raise GoalError(str(e)) from None
