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
* A stored list is the whole goal: nothing is added to it. Without a list the limits set elsewhere hold, and what the
  site proposes stands beside them; a proposed limit never takes the place of one the project has.
* ``off`` keeps a target with its value and does not count it. ``confirmed`` says that the user looked at an assumed
  value and agrees; it stays assumed. The make-up days have a source of their own (``make_up_source``) and a mark of
  their own (``make_up_confirmed``).
* A proposed limit on the critical load does not count beside a looser one that the user set on all load, by the same
  index: the app never makes the user's goal stricter unasked. ``chosen`` says that the user ticked it, so it counts.
* A limit is in the unit of its index. The amount not delivered has the unit of the contract, so it is stored with that
  ``unit``, and another one at the site is refused: the same number would mean something else.
* A target that has no meaning for the site is refused by name, never 0. A limit the user set elsewhere that does not
  count here is named in ``Read.left_out``.

The solver's cap on energy not supplied (``ens_cap_permyriad``) is no target here: it binds the least-cost solve, where
nothing fails, and a target on ``eens`` is about the outages.

The caller says what the site is (``Offer``); nothing here knows a type of site.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from services import reliability_goal
from services.integrated_design import contracts as C
from services.study_chain.record import PROVENANCES

FIELD = "design_goal"
#: The source of a limit that the site type decides.
SITE_TYPE = C.Source(C.ASSUMED, "site type default")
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
    ("index", "subject", "product", "duration", "share_of", "limit", "unit", "source",
     "make_up_days", "make_up_source", "make_up_confirmed", "confirmed", "chosen", "off")
)  # fmt: skip
_MOST_TEXT = 200
#: A plant can deliver more than it would without failures, by a second unit say, but not by much. More than this is
#: percent typed as a number.
MOST_OF_NO_FAILURES = 2.0
BY_USER = C.Source("user", "set in the project")
STRICTER = (
    "it is stricter than your own value for all load, so the app does not tick it"
)
#: The indices of a proposal that ``beside_own`` can leave out.
_OF_CRITICAL = {"lole": "expected shortfall", "eens": "energy not supplied", "eens_share": "share of energy not supplied", "outage_frequency": "interruptions"}  # fmt: skip


class GoalError(ValueError):
    """A stored goal that breaks the schema, or that this site cannot have. The message is for the user."""


@dataclass(frozen=True)
class Offer:
    """What the site can be judged on: the ``subjects`` it has, its products, and the targets proposed for it.
    ``left_out``: what the site states and cannot have a target on, a product or a subject, each with the reason."""

    subjects: frozenset[str]
    products: tuple[C.Product, ...] = ()
    proposed: tuple[C.Target, ...] = ()
    left_out: tuple[tuple[str, str], ...] = ()


def offer_of(marker: Mapping | None, n: Any, config: Mapping) -> Offer:
    """What the site of the network ``n`` with the solver settings ``config`` can be judged on (``site_facts``)."""
    from services import site_facts

    cfg = SimpleNamespace(**config)
    products, left_out = site_facts.read_products(marker, n, cfg)
    goals = site_facts.goals_left_out(marker, n, cfg, products)
    return Offer(
        subjects=site_facts.subjects(marker, n, cfg, products),
        products=products,
        proposed=site_facts.proposed_targets(marker, n, cfg, products),
        left_out=(*left_out, *((SUBJECTS[s].capitalize(), why) for s, why in goals)),
    )


@dataclass(frozen=True)
class Read:
    """The goal, and what is not part of it though the project has it, each name with the reason: a limit the user set
    in another setting, and a proposal that is stricter than their own value (``beside_own``)."""

    goal: C.Goal
    left_out: tuple[tuple[str, str], ...] = ()


def _need(cond: bool, message: str) -> None:
    if not cond:
        raise GoalError(message)


def _text(x: Any) -> bool:
    """A short text that can be sent: half of a surrogate pair cannot."""
    return (
        isinstance(x, str)
        and 0 < len(x.strip()) <= _MOST_TEXT
        and not any("\ud800" <= c <= "\udfff" for c in x)
    )


def _target(raw: Mapping, limit: float, unit: str, source: C.Source) -> C.Target:
    """``raw`` as the contract's target; GoalError with the contract's own reason."""
    if raw.get("confirmed"):
        source = _agreed(source)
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
            make_up=_make_up(raw),
        )
    except C.ContractError as e:
        raise GoalError(str(e)) from None


def _make_up(raw: Mapping) -> C.MakeUp | None:
    """The make-up days an entry states or agrees to; without either the contract has its own."""
    days, out = raw.get("make_up_days"), None
    if days is not None:
        out = C.MakeUp(days, source_of(raw.get("make_up_source")))
    if raw.get("make_up_confirmed"):
        out = out or C.MakeUp()
        out = dataclasses.replace(out, source=_agreed(out.source))
    return out


def _agreed(source: C.Source) -> C.Source:
    """The source of an assumed value the user agreed to; any other stays as it is."""
    if source.kind != C.ASSUMED:
        return source
    return dataclasses.replace(source, text=f"{source.text}, confirmed")


def source_of(raw: Any) -> C.Source:
    """Who set a value: the user, unless the entry says otherwise."""
    if raw is None:
        return BY_USER
    _need(
        isinstance(raw, Mapping)
        and set(raw) == {"kind", "text"}
        and raw["kind"] in PROVENANCES
        and _text(raw["text"]),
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
    for key in ("product", "duration", "share_of", "unit"):
        _need(_text(out.get(key, "x")), f"a target's {key} must be a text")
    for key in ("confirmed", "make_up_confirmed", "chosen", "off"):
        _need(isinstance(out.get(key, False), bool), f"a target's {key} is true or false")  # fmt: skip
    _need("make_up_days" in out or "make_up_source" not in out, "a source of the make-up days needs the days")  # fmt: skip
    _need(index not in C.NOT_YET_JUDGED, f"no simulation can judge a target on {index} yet")  # fmt: skip
    # What is said by leaving it out is left out, so one goal has one form.
    for key, usual in (("confirmed", False), ("make_up_confirmed", False), ("chosen", False), ("off", False), ("duration", C.ANY_LENGTH)):  # fmt: skip
        if out.get(key) == usual:
            del out[key]
    _need("chosen" not in out or subject == C.CRITICAL_LOAD, "only a target on the critical load can be chosen beside one on all load")  # fmt: skip
    held = SETTINGS.get((index, subject))
    if held is not None:
        _need(
            not set(out) - {"index", "subject", "confirmed", "off"},
            f"the {held[1]} has a setting of its own ({held[0]}); the goal only says that it counts",
        )
        return out
    _need("limit" in out, f"a target on {index} needs a limit")
    unit = C.INDICES[index].unit
    _need(("unit" in out) == (unit is None), f"a target on {index} " + (f"is in {unit}, so it says no unit" if unit else "needs the unit of its limit"))  # fmt: skip
    target = _target(out, out["limit"], unit or out["unit"], source_of(out.get("source")))  # fmt: skip
    _need(target.share_of != C.OF_NO_FAILURES or target.limit <= MOST_OF_NO_FAILURES, "a share of the failure-free amount is at most 2; 0.99 is 99 %")  # fmt: skip
    _need(unit != "h/yr" or target.limit <= C.HOURS_A_YEAR, f"a year has {C.HOURS_A_YEAR:,} h, so a target cannot allow more")  # fmt: skip
    return out


def validate(raw: Any) -> dict:
    """The stored goal in canonical form; GoalError saying what is wrong."""
    _need(isinstance(raw, Mapping), "the goal must be an object")
    _need(set(raw) <= {"minimise", "targets"}, "the goal has a field nobody knows")
    minimise, targets = raw.get("minimise", C.CAPEX), raw.get("targets")
    _need(minimise in C.MINIMISE, f"what is minimised is one of {', '.join(C.MINIMISE)}")  # fmt: skip
    if targets is None:
        return {"minimise": minimise}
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


def settings_of(config: Mapping, template: Mapping | None, offer: Offer) -> dict[tuple[str, str], tuple[float, C.Source]]:  # fmt: skip
    """The limits that are a setting, with their source, where there is a value; the site type's own is assumed, and
    so is what is proposed for a limit that nothing else sets."""
    out = {
        key: (config[field], BY_USER)
        for key, (field, _) in SETTINGS.items()
        if config.get(field) is not None
    }
    # The hours have a reader of their own, which also knows the template's and the site type's.
    hours = "lole", C.ALL_LOAD
    lole = reliability_goal.effective_goal(dict(config), dict(template or {}))["target_lole_h"]  # fmt: skip
    if lole["source"] != reliability_goal.STORED:
        out.pop(hours, None)
        if lole["value"] is not None:
            out[hours] = lole["value"], C.Source(C.ASSUMED, "template value")
        elif lole["assumed"] is not None:
            out[hours] = lole["assumed"], SITE_TYPE
    for t in offer.proposed:
        if t.duration == C.ANY_LENGTH and (t.index, t.subject) in SETTINGS:
            out.setdefault((t.index, t.subject), (t.limit, t.source))
    return {key: out[key] for key in SETTINGS if key in out}


def _of_setting(x: Mapping, settings: Mapping) -> C.Target:
    key = x["index"], x["subject"]
    name = SETTINGS[key][1]
    _need(key in settings, f"the {name} is part of the goal but has no value")
    limit, source = settings[key]
    try:
        return _target(x, limit, C.INDICES[key[0]].unit, source)
    except GoalError as e:
        raise GoalError(f"the {name}: {e}") from None


def read(config: Mapping, template: Mapping | None, offer: Offer) -> Read:
    """The goal of the project with the solver settings ``config``, for the site of ``offer``. GoalError when the
    stored goal cannot be read, holds a target this site cannot have, or counts a limit that has no value."""
    raw = config.get(FIELD)
    stored = {"minimise": C.CAPEX} if raw is None else validate(raw)
    settings = settings_of(config, template, offer)
    if "targets" in stored:
        targets = [(counted(x, settings, offer), x) for x in stored["targets"] if not x.get("off")]  # fmt: skip
    else:
        own = [{"index": i, "subject": s} for i, s in settings if s in offer.subjects]
        targets = [(_of_setting(x, settings), x) for x in own]
        scopes = {t.scope for t, _ in targets}
        targets += [(t, {}) for t in offer.proposed if t.scope not in scopes]
    stricter = _stricter(targets)
    targets = [t for t, _ in targets if t not in stricter]
    scoped = {(t.index, t.subject) for t in targets}
    listed = {(x["index"], x["subject"]) for x in stored.get("targets", ())}
    left_out = [
        (SETTINGS[key][1], _why_not(key, listed, offer))
        for key, (_, source) in settings.items()
        if key not in scoped and source == BY_USER
    ]
    left_out += [(f"{_OF_CRITICAL[t.index]} of the critical load", STRICTER) for t in stricter]  # fmt: skip
    try:
        goal = C.Goal(stored["minimise"], tuple(targets), offer.products)
    except C.ContractError as e:
        raise GoalError(str(e)) from None
    return Read(goal, tuple(left_out))


def per_need(read: Read) -> dict[tuple[str, str | None], tuple[C.Target, ...]]:
    """The targets of ``read`` by what they are about: ``(subject, None)`` for a load, ``(product, its id)`` for a
    product, and ``(site, None)`` for what is about the whole site, export with it."""
    out: dict[tuple[str, str | None], list[C.Target]] = {}
    for t in read.goal.targets:
        own = t.subject in (C.ALL_LOAD, C.CRITICAL_LOAD, C.HEAT, C.PRODUCT)
        key = (t.subject, t.product) if own else (C.WHOLE_SITE, None)
        out.setdefault(key, []).append(t)
    return {k: tuple(v) for k, v in out.items()}


def is_own(source: C.Source | None, confirmed: bool | None) -> bool:
    """Whether the user stands behind a value: it is their own, or they confirmed it."""
    return bool(confirmed) or source is not None and source.kind != C.ASSUMED


def beside_own(subject: str, limit: float | None, own: float | None) -> bool:
    """Whether a proposed ``limit`` is not to count by itself: it is on the critical load and stricter than ``own``,
    the user's limit on all load by the same index. The app never makes a goal the user set stricter unasked."""
    return subject == C.CRITICAL_LOAD and None not in (limit, own) and limit < own


def _stricter(targets: list[tuple[C.Target, Mapping]]) -> list[C.Target]:
    """The targets that do not count, of these with their stored entries (``beside_own``)."""
    own = {(t.index, t.duration): t.limit for t, x in targets if t.subject == C.ALL_LOAD and is_own(t.source, x.get("confirmed"))}  # fmt: skip
    return [
        t
        for t, x in targets
        if not x.get("chosen")
        and not is_own(t.source, x.get("confirmed"))
        and beside_own(t.subject, t.limit, own.get((t.index, t.duration)))
    ]


def _why_not(key: tuple[str, str], listed: set, offer: Offer) -> str:
    """Why a limit does not count. One in the list counts unless it is off."""
    if key[1] not in offer.subjects:
        return f"this site has no {SUBJECTS[key[1]]}"
    return (
        "it is switched off in the goal" if key in listed else "it is not in the goal"
    )


def unit_of(index: str, product: str | None, offer: Offer) -> str | None:
    """The unit this site counts an index without a unit of its own in: a product as its contract, export in MWh."""
    if C.INDICES[index].unit is not None:
        return None
    return {p.id: p.contract_unit for p in offer.products}.get(product, "MWh/yr")


def counted(x: Mapping, settings: Mapping, offer: Offer) -> C.Target:
    """The target of one stored entry; GoalError when this site cannot have it, or its setting is empty."""
    index, subject, product = x["index"], x["subject"], x.get("product")
    known = {p.id for p in offer.products}
    _need(subject in offer.subjects, f"this site has no {SUBJECTS[subject]}, so it cannot have a target on it")  # fmt: skip
    _need(product is None or product in known, f"this site has no product “{product}”")  # fmt: skip
    if (index, subject) in SETTINGS:
        return _of_setting(x, settings)
    unit = unit_of(index, product, offer) or C.INDICES[index].unit
    _need(x.get("unit") in (None, unit), f"the limit was set in {x.get('unit')} and is counted in {unit} now, so it has to be set again")  # fmt: skip
    return _target(x, x["limit"], unit, source_of(x.get("source")))
