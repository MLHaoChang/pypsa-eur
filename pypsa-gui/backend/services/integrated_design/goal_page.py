# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The page where the user sets the goal of an integrated design, as plain JSON: every row with its value, its source and
what is wrong with it, the goal in one sentence, and the change of the solver settings that stores it.

``view`` is the whole page for Guided and Expert alike, so neither has words or rules of its own. It takes what the user
changed since the page was read (``Edits``) and stores nothing: ``patch`` in its answer is the body for
``PUT /simulation/solver_config``, and None when there is nothing to store or something is wrong.

The goal itself is only ever read by ``goal.read``, with the settings as they would be after the change. The rows a
site gets follow from what it can be judged on (``goal.Offer``); nothing here knows a type of site.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from services.integrated_design import contracts as C
from services.integrated_design import goal as G
from services.integrated_design import words as W

Scope = tuple[str, str, str | None, str]

#: The limits a site can be given, by what it can be judged on, in the order of the page.
OFFERED = {
    C.ALL_LOAD: ("lole", "eens"),
    C.CRITICAL_LOAD: ("lole",),
    C.HEAT: ("lole",),
    C.PRODUCT: ("share_delivered", "hours_below_contract"),
    C.EXPORT: ("share_delivered", "hours_below_contract"),
    C.WHOLE_SITE: ("co2",),
}
#: What a delivered share is a share of, unless a proposal or the stored goal says otherwise.
SHARE_OF = {C.PRODUCT: C.OF_CONTRACT, C.EXPORT: C.OF_NO_FAILURES}
TITLES = {
    C.ALL_LOAD: "All load",
    C.CRITICAL_LOAD: "Critical load",
    C.HEAT: "Heat load",
    C.EXPORT: "Export to the grid",
    C.WHOLE_SITE: "Sustainability",
}
HINTS = {
    ("lole", C.ALL_LOAD): "Hours in which some of the load is not served, on average per year. Great Britain’s standard for its national grid is 3 h a year.",
    ("lole", C.CRITICAL_LOAD): "Only the load marked as critical counts.",
    ("lole", C.HEAT): "Hours in which some of the heat is not served, on average per year.",
    ("eens", C.ALL_LOAD): "How much energy is missing, not only for how long.",
    ("share_delivered", C.PRODUCT): "From the site’s own production, on average per year.",
    ("share_delivered", C.EXPORT): "Energy that reaches the grid, on average per year.",
    ("hours_below_contract", C.PRODUCT): "Hours in which less is delivered than promised, however little is missing.",
    ("hours_below_contract", C.EXPORT): "Hours in which less is exported than promised, however little is missing.",
    ("co2", C.WHOLE_SITE): "The most CO₂ the site may emit in a year. It limits the cost optimisation too.",
}  # fmt: skip
MAKE_UP = "A missed delivery still counts if it is made up within"
MAKE_UP_HINT = "Only what the plant really makes on top counts. What a store delivers during an outage is on time."
MINIMISE = {
    C.CAPEX: ("Investment", "What the upgrades cost to buy and build. The default."),
    C.LIFETIME_COST: ("Lifetime cost", "Investment plus fuel, upkeep and replacements over the project’s life."),
}  # fmt: skip
#: What the run cannot minimise yet, with the reason.
NOT_YET_MINIMISED = {C.LIFETIME_COST: "Not available yet: the run can only search for the lowest investment."}  # fmt: skip
INTERRUPTIONS = {
    "name": "Interruptions",
    "why": "The outage simulation does not count single outages yet.",
}
NO_RELIABILITY = (
    "No reliability goal is ticked, so the cheapest design adds nothing for outages."
)
NO_PROPOSAL = "No proposal: type your own value."
NOT_SET = "not set"
#: Where a limit is edited that the goal does not hold.
PLACES = {**W.PLACES, "connection": "Connection & grid"}
DAMAGED = "The stored goal cannot be read, so the page starts from the project’s limits. Saving replaces it."


@dataclass(frozen=True)
class RowEdit:
    """What the user changed in one row; None is not touched. ``value`` as typed, in the unit the row shows."""

    on: bool | None = None
    value: str | None = None
    confirmed: bool | None = None


@dataclass(frozen=True)
class Edits:
    """What the user changed since the page was read. ``rows`` by the id of a row, ``make_up`` by that of a product."""

    minimise: str | None = None
    rows: Mapping[str, RowEdit] = field(default_factory=dict)
    make_up: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _Row:
    """One target of the page. ``text`` is its value as typed; ``limit`` stays as stored until another is typed."""

    scope: Scope
    share_of: str | None = None
    text: str = ""
    limit: float | None = None
    source: C.Source | None = None
    on: bool = False
    confirmed: bool = False
    make_up: C.MakeUp | None = None
    #: The stored goal has it; a row that is only offered is not kept while it is off.
    kept: bool = False

    @property
    def id(self) -> str:
        return "/".join(x or "" for x in self.scope)

    @property
    def held(self) -> str | None:
        """The setting that has its value (``goal.SETTINGS``)."""
        index, subject, _, duration = self.scope
        return G.SETTINGS[index, subject][0] if (index, subject) in G.SETTINGS and duration == C.ANY_LENGTH else None  # fmt: skip


def _typed(value: float) -> str:
    """A number for an input field: no commas, no exponent, no noise of the computer."""
    return f"{Decimal(f'{value:.12g}'):f}"


def _scale(share_of: str | None) -> float:
    return 1.0 if share_of is None else 100.0


def _parsed(text: str, share_of: str | None) -> tuple[float | None, str]:
    """The limit a typed text stands for, or None with what is wrong."""
    if not text.strip():
        return None, "has no value yet"
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        return None, "needs a number of 0 or more"
    if value > C.LARGEST:
        return None, "is too large"
    if share_of == C.OF_CONTRACT and value > 100:
        return None, "cannot be more than 100 %"
    return round(value / _scale(share_of), 12), ""


# ── the rows ─────────────────────────────────────────────────────────────────


def _scopes(offer: G.Offer, stored: Iterable[Scope], proposed: Iterable[Scope]) -> list[Scope]:  # fmt: skip
    """The targets of the page: what is offered for this site, then what else is proposed or stored."""
    out: list[Scope] = []
    for subject, indices in OFFERED.items():
        if subject not in offer.subjects:
            continue
        for p in offer.products if subject == C.PRODUCT else (None,):
            out += [(i, subject, p and p.id, C.ANY_LENGTH) for i in indices]
    return list(dict.fromkeys((*out, *proposed, *stored)))


def _read_rows(config: Mapping, template: Mapping | None, offer: G.Offer, stored: Mapping) -> list[_Row]:  # fmt: skip
    """The rows as they are stored now."""
    settings = G._from_settings(config, template)
    entries = {_scope(x): x for x in stored.get("targets", ())}
    proposed = {t.scope: t for t in offer.proposed}
    listed = "targets" in stored
    out = []
    for s in _scopes(offer, entries, proposed):
        x, p = entries.get(s), proposed.get(s)
        row = _Row(s, kept=x is not None)
        if row.held is not None:
            found = settings.get(s[:2]) or (p and (p.limit, p.source))
        elif x is not None:
            found = x["limit"], G._source(x.get("source"))
        else:
            found = p and (p.limit, p.source)
        x = x or {}
        share = x.get("share_of") or (p and p.share_of)
        if share is None and C.INDICES[s[0]].unit == C.SHARE:
            share = SHARE_OF[s[1]]
        days = x.get("make_up_days")
        if days is not None:
            make_up = C.MakeUp(days, G._source(x.get("make_up_source")))
        else:
            make_up = (p and p.make_up) or (C.MakeUp() if s[1] == C.PRODUCT else None)
        limit, source = found or (None, None)
        on = not x.get("off", False) if row.kept else found is not None and not listed
        out.append(
            dataclasses.replace(
                row,
                share_of=share,
                text="" if limit is None else _typed(limit * _scale(share)),
                limit=limit,
                source=source,
                on=on,
                confirmed=x.get("confirmed", False),
                make_up=make_up,
            )
        )
    return out


def _scope(x: Mapping) -> Scope:
    return x["index"], x["subject"], x.get("product"), x.get("duration", C.ANY_LENGTH)


def _edited(row: _Row, edits: Edits) -> _Row:
    e = edits.rows.get(row.id, RowEdit())
    if e.value is not None and e.value.strip() != row.text:
        text = e.value.strip()
        row = dataclasses.replace(
            row,
            text=text,
            limit=_parsed(text, row.share_of)[0],
            source=G._BY_USER if text else None,
            confirmed=False,
        )
    elif e.confirmed is not None and _assumed(row):
        row = dataclasses.replace(row, confirmed=e.confirmed)
    if e.on is not None:
        row = dataclasses.replace(row, on=e.on)
    days = edits.make_up.get(row.scope[2] or "")
    if days is not None and row.make_up is not None and days.strip() != _typed(row.make_up.days):  # fmt: skip
        value = _parsed(days, None)[0]
        # A wrong number is named by the make-up row; until then the target keeps the days it had.
        if value is not None:
            row = dataclasses.replace(row, make_up=C.MakeUp(value, G._BY_USER))
    return row


def _assumed(row: _Row) -> bool:
    return row.source is not None and row.source.kind == C.ASSUMED


# ── what is stored ───────────────────────────────────────────────────────────


def _stored_form(row: _Row) -> dict:
    index, subject, product, duration = row.scope
    out = {"index": index, "subject": subject, "confirmed": row.confirmed, "off": not row.on}  # fmt: skip
    if row.held is not None:
        return out
    out |= {"product": product, "duration": duration, "share_of": row.share_of, "limit": row.limit}  # fmt: skip
    if row.source != G._BY_USER:
        out["source"] = {"kind": row.source.kind, "text": row.source.text}
    if row.make_up is not None and row.make_up != C.MakeUp():
        out["make_up_days"] = row.make_up.days
        if row.make_up.source != G._BY_USER:
            out["make_up_source"] = {"kind": row.make_up.source.kind, "text": row.make_up.source.text}  # fmt: skip
    return out


def _patch(minimise: str, rows: list[_Row], before: list[_Row]) -> dict:
    """The solver settings that hold these rows. One that is off is kept only when it says more than the offer."""
    was = {r.id: r for r in before}
    keep = [
        r
        for r in rows
        if r.limit is not None
        and (r.on or r.kept or r.held is not None or r.source == G._BY_USER)
    ]
    out: dict[str, Any] = {
        G.FIELD: {"minimise": minimise, "targets": [_stored_form(r) for r in keep]}
    }
    for r in rows:
        if r.held is not None and r.limit != was[r.id].limit:
            out[r.held] = r.limit
    return out


# ── the page ─────────────────────────────────────────────────────────────────


def view(config: Mapping, template: Mapping | None, offer: G.Offer, periods: tuple[str, ...] = (), edits: Edits = Edits()) -> dict:  # fmt: skip
    """The page for the solver settings ``config``, with ``edits`` on top."""
    raw, notes, damaged = config.get(G.FIELD), [], False
    try:
        stored = {"minimise": C.CAPEX} if raw is None else G.validate(raw)
    except G.GoalError:
        stored, damaged = {"minimise": C.CAPEX}, True
        config = {**config, G.FIELD: None}
        notes.append(DAMAGED)
    before = _read_rows(config, template, offer, stored)
    rows = [_edited(r, edits) for r in before]
    minimise = edits.minimise or stored["minimise"]

    of = SimpleNamespace(goal=C.Goal(C.CAPEX, (), _products(rows, offer)), short_interruption=None)  # fmt: skip
    told = {r.id: W._Of(_shape(r, of.goal.products), of) for r in rows}
    wrong = {r.id: why for r in rows if r.on and (why := _wrong(r, offer))}
    days = _make_up_rows(rows, edits)
    problems = [(x, f"“{told[x].name}” {why}.") for x, why in wrong.items()]
    problems += [(x["id"], f"“{MAKE_UP}” {x['problem']}.") for x in days.values() if x["problem"]]  # fmt: skip
    changed = damaged or bool(problems) or rows != before or minimise != stored["minimise"]  # fmt: skip

    patch, sentence, now = None, "", config
    if changed:
        # A row with a wrong number is not in the sentence, and one that is off as well is not kept.
        patch = _patch(minimise, [r for r in rows if r.id not in wrong], before)
        now = {**config, **patch}
    try:
        found = G.read(now, template, offer)
        sentence = W.goal_sentence(W.Draft(found.goal, periods))
        if wrong:
            sentence += f" Not counted yet: {W._and(told[x].inside for x in wrong)}."
        notes += [f"The {name.replace('CO2', 'CO₂')} set in the project is not part of the goal: {why}." for name, why in found.left_out]  # fmt: skip
        if patch is not None:
            patch[G.FIELD] = G.validate(patch[G.FIELD])
    except G.GoalError as e:
        problems.append((None, W._sentence(W._capital(str(e)))))
    counted = any(r.on for r in rows if r.scope[1] != C.WHOLE_SITE)
    return {
        "sentence": sentence,
        "changed": changed,
        "problem": {"id": problems[0][0], "text": problems[0][1]} if problems else None,
        "patch": None if problems else patch,
        "minimise": {
            "value": minimise,
            "options": [
                {"id": k, "name": name, "text": text, "not_yet": NOT_YET_MINIMISED.get(k, "")}
                for k, (name, text) in MINIMISE.items()
            ],
        },
        "every_period": _every_period(periods),
        "groups": _groups(rows, told, wrong, days, offer),
        "no_reliability": "" if counted else NO_RELIABILITY,
        "not_yet": [INTERRUPTIONS] if offer.subjects - {C.WHOLE_SITE} else [],
        "elsewhere": _elsewhere(config),
        "notes": [W._sentence(x) for x in notes],
    }  # fmt: skip


def _products(rows: list[_Row], offer: G.Offer) -> tuple[C.Product, ...]:
    """The site's products, and by its id one that only the stored goal still knows."""
    known = {p.id for p in offer.products}
    gone = dict.fromkeys(p for r in rows if (p := r.scope[2]) and p not in known)
    none = C.Source(C.ASSUMED, "not in the project")
    return (*offer.products, *(C.Product(p, p, "-", 0.0, "-", False, none) for p in gone))[: C.MAX_PRODUCTS]  # fmt: skip


def _shape(row: _Row, products: tuple[C.Product, ...]) -> C.Target:
    """The row as a target, whatever its value: only its names and units are used."""
    index, subject, product, duration = row.scope
    units = {p.id: p.contract_unit for p in products}
    unit = C.INDICES[index].unit or units.get(product, "MWh/yr")
    return C.Target(index, subject, C.INDICES[index].rule, 0.0, unit, G._BY_USER, product, duration, row.share_of)  # fmt: skip


def _wrong(row: _Row, offer: G.Offer) -> str:
    """Why the value of a ticked row cannot stand; empty when it can."""
    limit, why = _parsed(row.text, row.share_of)
    if limit is None:
        return why
    settings = {row.scope[:2]: (row.limit, row.source)} if row.held else {}
    try:
        G._counted(_stored_form(row), settings, offer)
    except G.GoalError as e:
        return f"cannot be in the goal: {e}"
    return ""


def _make_up_rows(rows: list[_Row], edits: Edits) -> dict[str, dict]:
    """The days to make up a missed delivery, one row per product whose rows have them."""
    out: dict[str, dict] = {}
    for r in rows:
        product = r.scope[2]
        if r.make_up is None or product is None or product in out:
            continue
        text = edits.make_up.get(product, _typed(r.make_up.days)).strip()
        out[product] = {
            "id": product,
            "name": MAKE_UP,
            "hint": MAKE_UP_HINT,
            "value": text,
            "unit": "days",
            "source": _source(r.make_up.source, False),
            "problem": _parsed(text, None)[1],
        }
    return out


def _source(s: C.Source | None, confirmed: bool) -> dict | None:
    if s is None:
        return None
    return {"text": W._clean(s.text), "typed": s.kind == "user", "confirmed": confirmed}


def _every_period(periods: tuple[str, ...]) -> str:
    if len(periods) < 2:
        return ""
    names = W._and(W._clean(p) for p in periods)
    return f"Each value has to hold in every period: {names}. There is no average over the years."  # fmt: skip


def _groups(rows: list[_Row], told: Mapping, wrong: Mapping, days: Mapping, offer: G.Offer) -> list[dict]:  # fmt: skip
    products = {p.id: p for p in offer.products}
    out: dict[tuple, dict] = {}
    for r in rows:
        _, subject, product, _ = r.scope
        if (subject, product) not in out:
            p, reference = products.get(product), ""
            if p is not None:
                unit = W._UNITS.get(p.contract_unit, W._clean(p.contract_unit, 20))
                reference = f"Contract: {W._plain(p.contract)} {unit}."
            elif subject == C.EXPORT:
                reference = "A share is counted against what the plant as first dimensioned would export without failures, on the same weather."
            out[subject, product] = {
                "id": f"{subject}/{product or ''}",
                "title": W._clean(p.label if p else product or TITLES[subject]),
                "part": "sustainability" if subject == C.WHOLE_SITE else "reliability",
                "reference": reference,
                "rows": [],
                "make_up": days.get(product),
            }
        out[subject, product]["rows"].append(_row(r, rows, told, wrong))
    return list(out.values())


def _row(r: _Row, rows: list[_Row], told: Mapping, wrong: Mapping) -> dict:
    index, subject, _, duration = r.scope
    of = told[r.id]
    name = of.name
    if duration != C.ANY_LENGTH:
        name += f" ({duration} interruptions only)"
    amount = "" if r.limit is None else f"{W._plain(r.limit * of.scale)} {of.long}"
    return {
        "id": r.id,
        "name": name,
        "hint": HINTS.get((index, subject), ""),
        "word": "at most" if of.at_most else "at least",
        "value": r.text,
        "unit": of.long,
        "on": r.on,
        "source": _source(r.source, r.confirmed),
        "can_confirm": r.on and _assumed(r) and not r.confirmed,
        "off_note": "" if r.on else _off_note(r, amount),
        "within": _within(r, rows, told, wrong),
        "problem": wrong.get(r.id, ""),
    }


def _off_note(r: _Row, amount: str) -> str:
    if not amount:
        return NO_PROPOSAL
    if r.source == G._BY_USER:
        return f"Your value: {amount}."
    return f"Proposed: {amount}. {W._sentence(W._capital(W._clean(r.source.text)))}"


def _within(r: _Row, rows: list[_Row], told: Mapping, wrong: Mapping) -> str:
    """The critical load is part of the load, so a limit on it that is no stricter asks for nothing more."""
    index, subject, _, duration = r.scope
    whole = next((x for x in rows if x.scope == (index, C.ALL_LOAD, None, duration)), None)  # fmt: skip
    if subject != C.CRITICAL_LOAD or whole is None or not (r.on and whole.on):
        return ""
    if r.id in wrong or whole.id in wrong or r.limit < whole.limit:
        return ""
    of = told[whole.id]
    return f"Asks for nothing more: the critical load is part of “{of.name}”, which already has to stay within {W._plain(whole.limit)} {of.long}."  # fmt: skip


def _elsewhere(config: Mapping) -> list[dict]:
    """Limits of the project that the goal does not hold: shown where the user looks for them, edited in their place."""

    def percent(key: str) -> str:
        return f"at least {W._plain(round(config[key] * 100, 9))} %" if config.get(key) else NOT_SET  # fmt: skip

    budgets = config.get("capex_budget_per_period") or {}
    prices = config.get("co2_price_per_period") or {}
    price = config.get("co2_price") or 0.0
    rows = (
        ("sustainability", "Carbon-free energy target", percent("min_cfe_share"), "Supply and use must match in the same hour.", "solver"),
        ("sustainability", "Minimum renewable share", percent("min_renewable_fraction"), "Counted over the whole year.", "solver"),
        ("sustainability", "CO₂ price", "set for each period" if prices else f"€ {W._plain(price)} a tonne" if price else NOT_SET, "Emissions cost money, but there is no fixed limit.", "solver"),
        ("limits", "Budget", "; ".join(f"{W._clean(k)}: {W._money(v, 'EUR')}" for k, v in budgets.items()) or NOT_SET, "The most that may be invested in each period.", "solver"),
        ("limits", "Grid connection", "", "The design keeps to the connection the project has.", "connection"),
    )  # fmt: skip
    keys = ("part", "name", "value", "hint")
    return [
        dict(zip(keys, r)) | {"place": {"id": r[4], "name": PLACES[r[4]]}} for r in rows
    ]
