# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The page where the user sets the goal of an integrated design, as plain JSON: every row with its value, its source and
what is wrong with it, the goal in one sentence, and the change of the solver settings that stores it.

``view`` has the rows and the rules of the page for Guided and Expert alike; the frontend adds only the headings of its
five parts and what happens to a save. It takes what the user changed since the page was read (``Edits``) and stores nothing: ``patch`` in its answer is the body for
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
from typing import Any

from services import reliability_goal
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
    ("share_delivered", C.EXPORT): "Energy that reaches the grid, on average per year. Published guarantees of plants count the time they can run, not the energy.",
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
    "why": "The outage simulation does not count single interruptions yet.",
}
NO_RELIABILITY = (
    "No reliability goal is ticked, so the cheapest design adds nothing for outages."
)
NO_PROPOSAL = "No proposal. Tick it to type your own value."
NO_VALUE = "has no value yet"
STRICTER = (
    " It is stricter than your own value for all load, so the app does not tick it."
)
NOT_SET = "not set"
#: Where a limit is edited that the goal does not hold.
PLACES = {
    "solver": W.PLACES["solver"],
    "cfe": "Scenarios & optimisation",
    "connection": "Connection & grid",
}
GONE = (
    "A target you changed is no longer on this page, so the change to it is not kept."
)
DAMAGED = "The stored goal cannot be read, so the page starts from the project’s limits. Saving replaces it."


@dataclass(frozen=True)
class RowEdit:
    """What the user changed in one row; None is not touched. ``value`` as typed, in the unit the row shows."""

    on: bool | None = None
    value: str | None = None
    confirmed: bool | None = None


@dataclass(frozen=True)
class Edits:
    """What the user changed since the page was read. ``rows`` by the id of a row, ``make_up`` by that of a product
    (without ``on``: the days hold as long as a target of the product counts)."""

    minimise: str | None = None
    rows: Mapping[str, RowEdit] = field(default_factory=dict)
    make_up: Mapping[str, RowEdit] = field(default_factory=dict)


@dataclass(frozen=True)
class _Row:
    """One target of the page. ``text`` is its value as typed; ``limit`` stays as stored until another is typed."""

    scope: Scope
    share_of: str | None = None
    text: str = ""
    limit: float | None = None
    source: C.Source | None = None
    #: For an index without a unit of its own: the unit the limit was set in, and the one the site counts in now.
    unit: str | None = None
    unit_now: str | None = None
    on: bool = False
    confirmed: bool = False
    #: The user ticked a proposal on the critical load, so it counts beside a looser value of theirs too.
    chosen: bool = False
    make_up: C.MakeUp | None = None
    make_up_confirmed: bool = False
    #: The stored goal has it; a row that is only offered is not kept while it is off.
    kept: bool = False

    @property
    def id(self) -> str:
        return "/".join(x or "" for x in self.scope)

    @property
    def held(self) -> str | None:
        """The setting that has its value (``goal.SETTINGS``)."""
        return G.SETTINGS.get(self.scope[:2], (None,))[0]


def _typed(value: float) -> str:
    """A number for an input field: no commas, no exponent, no noise of the computer."""
    return f"{Decimal(f'{value:.12g}'):f}"


def _scale(share_of: str | None) -> float:
    return 1.0 if share_of is None else 100.0


def _parsed(
    text: str, share_of: str | None = None, hours: bool = False
) -> tuple[float | None, str]:
    """The limit a typed text stands for, or None with what is wrong. ``hours``: hours of a year."""
    if not text.strip():
        return None, NO_VALUE
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        return None, "needs a number of 0 or more"
    if value >= C.LARGEST:
        return None, "is too large"
    if share_of == C.OF_CONTRACT and value > 100:
        return None, "cannot be more than 100 %"
    if share_of == C.OF_NO_FAILURES and value > G.MOST_OF_NO_FAILURES * 100:
        return None, f"cannot be more than {G.MOST_OF_NO_FAILURES * 100:.0f} %"
    if hours and value > C.HOURS_A_YEAR:
        return None, f"cannot be more than the {C.HOURS_A_YEAR:,} h of a year"
    return round(value / _scale(share_of), 12) + 0.0, ""  # never -0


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
    settings = G.settings_of(config, template, offer)
    entries = {_scope(x): x for x in stored.get("targets", ())}
    proposed = {t.scope: t for t in offer.proposed}
    listed = "targets" in stored
    out: list[_Row] = []
    for s in _scopes(offer, entries, proposed):
        x, p = entries.get(s), proposed.get(s)
        row = _Row(s, kept=x is not None)
        if row.held is not None:
            found = settings.get(s[:2])
        elif x is not None:
            found = x["limit"], G.source_of(x.get("source"))
        else:
            found = p and (p.limit, p.source)
        x = x or {}
        share = x.get("share_of") or (p and p.share_of)
        if share is None and C.INDICES[s[0]].unit == C.SHARE:
            share = SHARE_OF[s[1]]
        make_up = None
        if s[1] == C.PRODUCT:
            days = x.get("make_up_days")
            make_up = C.MakeUp() if days is None else C.MakeUp(days, G.source_of(x.get("make_up_source")))  # fmt: skip
            if not row.kept and p:
                make_up = p.make_up
        limit, source = found or (None, None)
        unit = G.unit_of(s[0], s[2], offer)
        on = not x.get("off", False) if row.kept else found is not None and not listed
        out.append(
            dataclasses.replace(
                row,
                share_of=share,
                text="" if limit is None else _typed(limit * _scale(share)),
                limit=limit,
                source=source,
                unit=x.get("unit", unit),
                unit_now=unit,
                on=on,
                confirmed=x.get("confirmed", False),
                chosen=x.get("chosen", False),
                make_up=make_up,
                make_up_confirmed=x.get("make_up_confirmed", False),
            )
        )
    # The page has the days once for a product, so a target that is ticked anew takes those of the others.
    own = _days(out)
    return [r if r.on or r.make_up is None else _with_days(r, own[r.scope[2]]) for r in out]  # fmt: skip


def _beside_own(r: _Row, rows: Iterable[_Row]) -> bool:
    """Whether the row is a proposal the user has not chosen that is stricter than their own value (``G.beside_own``)."""
    index, subject, _, duration = r.scope
    whole = next((x for x in rows if x.scope == (index, C.ALL_LOAD, None, duration)), None)  # fmt: skip
    own = whole.limit if whole and whole.on and G.is_own(whole.source, whole.confirmed) else None  # fmt: skip
    return not r.chosen and not G.is_own(r.source, r.confirmed) and G.beside_own(subject, r.limit, own)  # fmt: skip


def _held_back(rows: list[_Row]) -> list[_Row]:
    """The rows without a tick that only the app set, where it would make the user's own goal stricter."""
    return [dataclasses.replace(r, on=False) if _beside_own(r, rows) else r for r in rows]  # fmt: skip


def _days(rows: Iterable[_Row]) -> dict[str, _Row]:
    """The row that speaks for the make-up days of each product: one that counts, else one that is stored."""
    out: dict[str, _Row] = {}
    for r in sorted(rows, key=lambda r: (not r.on, not r.kept)):
        if r.make_up is not None:
            out.setdefault(r.scope[2], r)
    return out


def _with_days(row: _Row, of: _Row) -> _Row:
    return dataclasses.replace(row, make_up=of.make_up, make_up_confirmed=of.make_up_confirmed)  # fmt: skip


def _scope(x: Mapping) -> Scope:
    return x["index"], x["subject"], x.get("product"), x.get("duration", C.ANY_LENGTH)


def _value(row: _Row, text: str) -> tuple[float | None, str]:
    return _parsed(text, row.share_of, C.INDICES[row.scope[0]].unit == "h/yr")


def _edited(row: _Row, e: RowEdit) -> _Row:
    """The row as edited. A wrong number in one that is off changes nothing: what is stored stays, since nothing on the
    page says otherwise."""
    before = row
    text = row.text if e.value is None else e.value.strip()
    limit = _value(row, text)[0]
    # “3.0” is no other value than “3”: an assumed one stays assumed.
    typed_again = e.value is not None and row.unit != row.unit_now
    if typed_again or text != row.text and (limit is None or limit != row.limit):
        row = dataclasses.replace(
            row,
            unit=row.unit_now,
            text=text,
            limit=limit,
            source=G.BY_USER if text else None,
            confirmed=False,
            chosen=False,
        )
    elif e.confirmed is not None and _assumed(row):
        row = dataclasses.replace(row, confirmed=e.confirmed)
    if e.on is not None:
        ticked = e.on and row.scope[1] == C.CRITICAL_LOAD and _assumed(row)
        row = dataclasses.replace(row, on=e.on, chosen=ticked)
    if row.text and row.limit is None and not row.on:
        return dataclasses.replace(before, on=False)
    return row


def _edited_days(rows: list[_Row], edits: Mapping[str, RowEdit]) -> list[_Row]:
    """The rows with the days typed for their product. A wrong number is named by the make-up row (``_make_up_rows``);
    until it is put right the targets keep the days they had."""
    new = {}
    for product, r in _days(rows).items():
        e = edits.get(product, RowEdit())
        days = None if e.value is None else _parsed(e.value)[0]
        if days is not None and days != r.make_up.days:
            new[product] = dataclasses.replace(r, make_up=C.MakeUp(days, G.BY_USER), make_up_confirmed=False)  # fmt: skip
        elif e.confirmed is not None and r.make_up.source.kind == C.ASSUMED:
            new[product] = dataclasses.replace(r, make_up_confirmed=e.confirmed)
    return [_with_days(r, new[r.scope[2]]) if r.scope[2] in new else r for r in rows]  # fmt: skip


def _assumed(row: _Row) -> bool:
    return row.source is not None and row.source.kind == C.ASSUMED


# ── what is stored ───────────────────────────────────────────────────────────


def _stored_form(row: _Row) -> dict:
    index, subject, product, duration = row.scope
    out = {"index": index, "subject": subject, "confirmed": row.confirmed, "chosen": row.chosen, "off": not row.on}  # fmt: skip
    if row.held is not None:
        return out
    out |= {"product": product, "duration": duration, "share_of": row.share_of, "limit": row.limit, "unit": row.unit}  # fmt: skip
    if row.source != G.BY_USER:
        out["source"] = {"kind": row.source.kind, "text": row.source.text}
    if row.make_up is not None and row.make_up != C.MakeUp():
        out["make_up_days"] = row.make_up.days
        if row.make_up.source != G.BY_USER:
            out["make_up_source"] = {"kind": row.make_up.source.kind, "text": row.make_up.source.text}  # fmt: skip
    if row.make_up is not None:
        out["make_up_confirmed"] = row.make_up_confirmed
    return out


def _patch(minimise: str, rows: list[_Row], before: list[_Row]) -> dict:
    """The solver settings that hold these rows. One that is off is kept only when it says more than the offer."""
    was = {r.id: r for r in before}
    keep = [
        r
        for r in rows
        if r.limit is not None
        and (r.on or r.kept or r.held is not None or r.source == G.BY_USER)
    ]
    out: dict[str, Any] = {
        G.FIELD: {"minimise": minimise, "targets": [_stored_form(r) for r in keep]}
    }
    for r in rows:
        if r.held is not None and r.limit != was[r.id].limit:
            out[r.held] = r.limit
    return out


def _removed(rows: list[_Row], before: list[_Row]) -> list[str]:
    """A limit whose field was emptied and unticked goes from the project, not only from the goal."""
    was = {r.id: r for r in before}
    gone = [r for r in rows if r.held and not r.on and not r.text and was[r.id].source == G.BY_USER]  # fmt: skip
    names = (_setting_name(G.SETTINGS[r.scope[:2]][1]) for r in gone)
    return [f"Saving removes the {x} from the project." for x in names]


#: What a limit still does that is not part of the goal.
STILL = {
    "lole": "the project’s other reliability studies still use it",
    "co2": "it still limits the cost optimisation",
}


def _left_out(name: str, why: str, config: Mapping) -> str:
    """A limit of the project that the goal does not count: what it still does, and how to remove it. A row the site
    cannot have is not on the page, so its limit cannot be emptied there."""
    index, field = next((k[0], f) for k, (f, n) in G.SETTINGS.items() if n == name)
    amount = f"{W._plain(config[field], 12)} {W._UNITS[C.INDICES[index].unit]}"
    said = f"The {_setting_name(name)} of {amount} is not part of the goal, but {STILL[index]}."  # fmt: skip
    if why.startswith("this site has no"):
        return f"{said} The goal leaves it out because {why}."
    return f"{said} To remove it, tick it, empty its field and untick it again."


def _setting_name(name: str) -> str:
    return name.replace("CO2", "CO₂")


# ── the page ─────────────────────────────────────────────────────────────────


#: The settings beside the goal that the page reads: a number, or one for each period.
NUMBERS = {
    "target_lole_h": "limit on hours without supply",
    "co2_limit_t_per_yr": "CO₂ limit",
    "min_cfe_share": "carbon-free energy target",
    "min_renewable_fraction": "minimum renewable share",
    "co2_price": "CO₂ price",
}
BY_PERIOD = {
    "capex_budget_per_period": "budget",
    "co2_price_per_period": "CO₂ price for each period",
}


def _is_number(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < C.LARGEST  # fmt: skip


def planning_years(config: Mapping) -> tuple[tuple[str, ...], bool]:
    """The periods of a staged project, and whether the setting could be read."""
    years = config.get("investment_periods")
    if not config.get("multi_investment_periods") or years is None:
        return (), True
    kept = [x for x in years if type(x) is int and 0 < x < 10_000] if isinstance(years, list) else []  # fmt: skip
    return tuple(map(str, kept)), isinstance(years, list) and len(kept) == len(years)


def _usable(config: Mapping) -> tuple[dict, list[str]]:
    """The settings without a value of the wrong kind, which a saved file can hold, and the names of those: such a one
    is not set. The goal itself has a check of its own (``goal.validate``)."""
    out, unread = dict(config), []
    for key, name in NUMBERS.items():
        if out.get(key) is not None and not _is_number(out[key]):
            out[key] = None
            unread.append(name)
    for key, name in BY_PERIOD.items():
        if (x := out.get(key)) is not None:
            kept = {k: v for k, v in x.items() if _is_number(v)} if isinstance(x, Mapping) else {}  # fmt: skip
            if kept != x:
                out[key] = kept
                unread.append(name)
    if not planning_years(config)[1]:
        unread.append("planning years")
    return out, unread


def view(config: Mapping, template: Mapping | None, offer: G.Offer, periods: tuple[str, ...] = (), edits: Edits = Edits()) -> dict:  # fmt: skip
    """The page for the solver settings ``config``, with ``edits`` on top."""
    config, unread = _usable(config)
    notes = [f"These settings of the project cannot be read and count as not set: {', '.join(unread)}."] if unread else []  # fmt: skip
    raw, damaged = config.get(G.FIELD), False
    try:
        stored = {"minimise": C.CAPEX} if raw is None else G.validate(raw)
    except G.GoalError:
        stored, damaged = {"minimise": C.CAPEX}, True
        config = {**config, G.FIELD: None}
        notes.append(DAMAGED)
    read = _read_rows(config, template, offer, stored)
    before = _held_back(read)
    rows = _edited_days([_edited(r, edits.rows.get(r.id, RowEdit())) for r in read], edits.make_up)  # fmt: skip
    rows = _held_back(rows)
    minimise = edits.minimise or stored["minimise"]
    if edits.rows.keys() - {r.id for r in before}:
        notes.append(GONE)
    notes += [f"“{W._clean(name)}” cannot have a goal: {W._clean(why)}." for name, why in offer.left_out]  # fmt: skip

    draft = W.Draft(C.Goal(C.CAPEX, (), _products(rows, offer)))
    told = {r.id: W._Of(_shape(r, draft.goal.products), draft) for r in rows}
    wrong = {r.id: why for r in rows if r.on and (why := _wrong(r, offer))}
    days = _make_up_rows(rows, edits)
    problems = [(x, f"“{told[x].name}” {why}.") for x, (why, _) in wrong.items()]
    problems += [(x["id"], f"“{MAKE_UP}” {x['why']}.") for x in days.values() if x["why"]]  # fmt: skip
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
        # One with a wrong number is left out for now only, and that is said already.
        said = {G.SETTINGS[r.scope[:2]][1] for r in rows if r.held and r.id in wrong}
        notes += [_left_out(name, why, now) for name, why in found.left_out if name not in said]  # fmt: skip
        if patch is not None:
            patch[G.FIELD] = G.validate(patch[G.FIELD])
    except G.GoalError as e:
        problems.append((None, W._sentence(W._capital(str(e)))))
    notes += _removed(rows, before)
    counted = any(r.on for r in rows if r.scope[1] != C.WHOLE_SITE)
    return {
        "sentence": sentence,
        "stored": raw is not None and not damaged,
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
        "site_type": reliability_goal.effective_goal(config, template)["site_archetype"]["value"],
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
    return C.Target(index, subject, C.INDICES[index].rule, 0.0, unit, G.BY_USER, product, duration, row.share_of)  # fmt: skip


def _wrong(row: _Row, offer: G.Offer) -> tuple[str, str] | None:
    """Why a ticked row cannot stand: after its name, and as the sentence beside it. None when it can."""
    limit, why = _value(row, row.text)
    if limit is None:
        return why, f"This {why}." + (" Type one, or untick it." if why == NO_VALUE else "")  # fmt: skip
    settings = {row.scope[:2]: (row.limit, row.source)} if row.held else {}
    try:
        G.counted(_stored_form(row), settings, offer)
    except G.GoalError as e:
        return "does not fit this site", W._sentence(W._capital(str(e)))
    return None


def _make_up_rows(rows: list[_Row], edits: Edits) -> dict[str, dict]:
    """The days to make up a missed delivery, for every product with a target that counts."""
    out: dict[str, dict] = {}
    for product, r in _days(rows).items():
        if not r.on:
            continue
        typed = edits.make_up.get(product, RowEdit()).value
        text = _typed(r.make_up.days) if typed is None else typed.strip()
        why = _parsed(text)[1]
        out[product] = {
            "id": product,
            "name": MAKE_UP,
            "hint": MAKE_UP_HINT,
            "value": text,
            "unit": "days",
            "source": _source(r.make_up.source, r.make_up_confirmed),
            "can_confirm": r.make_up.source.kind == C.ASSUMED
            and not r.make_up_confirmed,
            "why": why,
            "problem": why
            and f"This {why}." + (" Type one." if why == NO_VALUE else ""),  # fmt: skip
        }
    return out


def _source(s: C.Source | None, confirmed: bool) -> dict | None:
    if s is None:
        return None
    return {
        "text": W._clean(s.text),
        "typed": s.kind == "user",
        "confirmed": confirmed,
        "site_type": s == G.SITE_TYPE,
    }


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
                reference = f"Contract: {_contract(p)}."
            elif subject == C.EXPORT:
                reference = "A share is counted against what the plant as first sized would export without failures, on the same weather."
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


def _whole(amount: float) -> str:
    """An amount worked out from the model: no more digits than it has a meaning in."""
    return W._plain(round(amount) if amount >= 1000 else amount, 4)


def _contract(p: C.Product) -> str:
    """The amount promised in a year, or that of each period."""
    unit = W._UNITS.get(p.contract_unit, W._clean(p.contract_unit, 20))
    amounts = {k: _whole(x) for k, x in (p.contract_by_period or {}).items()}
    if len(set(amounts.values())) < 2:
        return f"{_whole(p.contract)} {unit}"
    return W._and(
        f"{x}{'' if i else f' {unit}'} in {W._clean(k)}"
        for i, (k, x) in enumerate(amounts.items())
    )


def _row(r: _Row, rows: list[_Row], told: Mapping, wrong: Mapping) -> dict:
    index, subject, _, duration = r.scope
    of = told[r.id]
    name = of.name
    if duration != C.ANY_LENGTH:
        name += f" ({duration} interruptions only)"
    amount = "" if r.limit is None else f"{W._plain(r.limit * of.scale, 12)} {of.long}"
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
        "off_note": ""
        if r.on
        else _off_note(r, amount) + (STRICTER if _beside_own(r, rows) else ""),
        "within": _within(r, rows, told, wrong),
        "problem": wrong[r.id][1] if r.id in wrong else "",
    }


def _off_note(r: _Row, amount: str) -> str:
    if not amount:
        return NO_PROPOSAL
    if r.source == G.BY_USER:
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
    return f"Asks for nothing more: the critical load is part of “{of.name}”, which already has to stay within {W._plain(whole.limit, 12)} {of.long}."  # fmt: skip


def _elsewhere(config: Mapping) -> list[dict]:
    """Limits of the project that the goal does not hold: shown where the user looks for them, edited in their place."""

    def percent(key: str) -> str:
        return f"at least {W._plain(round(config[key] * 100, 9))} %" if config.get(key) else NOT_SET  # fmt: skip

    budgets = config.get("capex_budget_per_period") or {}
    prices = config.get("co2_price_per_period") or {}
    price = config.get("co2_price") or 0.0
    rows = (
        ("sustainability", "Carbon-free energy target", percent("min_cfe_share"), "Supply and use must match in the same hour.", "cfe"),
        ("sustainability", "Minimum renewable share", percent("min_renewable_fraction"), "Counted over the whole year.", "solver"),
        ("sustainability", "CO₂ price", "set for each period" if prices else f"€ {W._plain(price)} a tonne" if price else NOT_SET, "Emissions cost money, but there is no fixed limit.", "solver"),
        ("limits", "Budget", " · ".join(f"{W._clean(k)}: {W._money(v, 'EUR')}" for k, v in budgets.items()) or NOT_SET, "The most that may be invested in each period.", "solver"),
        ("limits", "Grid connection", "", "The design keeps to the connection the project has.", "connection"),
    )  # fmt: skip
    keys = ("part", "name", "value", "hint")
    return [
        dict(zip(keys, r)) | {"place": {"id": r[4], "name": PLACES[r[4]]}} for r in rows
    ]
