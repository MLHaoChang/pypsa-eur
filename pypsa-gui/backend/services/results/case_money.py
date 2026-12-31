# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""The investment case's costs in the case's own money year (owner decisions MONEY-YEAR-2, MONEY-YEAR-3).

A cost the network records in another money year than the case's `currency_year` is converted at the
case's capex escalation, once, when the case is built: every reader after that (contingency, tax,
incentives, LCOS, terminal value, replacements, sensitivities) sees the converted cost, which then
escalates from the case's base year as before. The network and its stamps are never changed.

* An investment part takes the money year of its own provenance stamp. A cost a person typed records none.
* Yearly fixed upkeep takes its own stamp's year, else the year of the same asset's investment cost when
  both come from one source. An asset priced by parts takes its upkeep as a share of each part, so it
  follows the parts.
* Equipment of a grid study (`ExtraOwnerAsset`) states its own `money_year`.
* A variable cost (per MWh, per start or per hour) is never converted: the owner's decisions cover purchase
  costs and yearly upkeep. One recorded in another year or currency is named.

A cost in another currency than the case's is never converted, whatever its year: it counts as recorded, and
the report warns (`money_text.other_currency`). One with no recorded year or currency is used as recorded and
named. The case is refused, and gives no figure, when a conversion is due and cannot be made (`_refuse`)."""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

from services.asset_schema import provenance
from services.asset_schema.access import upfront_parts
from services.asset_schema.derive import has_parts, number
from services.asset_schema.fields import cost_units, fields_for
from services.asset_schema.schema import CLASS_ATTR, composite_parts
from services.finance import money_text
from services.finance.case import (
    AssetFinance,
    ExtraOwnerAsset,
    FinanceRefused,
    Template,
)
from services.finance.money_year import MoneyConversion, in_money_of
from services.library.reference_apply import _hand_typed

#: A stamp of the generic pack states no currency: its prices are EUR (`provenance.record`).
_PACK_SOURCE = "generic_defaults@"
_DUE = "due"
_VARIABLE = ("marginal_cost", "start_up_cost", "shut_down_cost", "stand_by_cost")
#: How the costs are converted, in the staleness key of a case that converts one: raise it when the same
#: recorded costs would give other figures, so stored cases go out of date (GK finance).
METHOD = 1


@dataclass(frozen=True)
class _Money:
    """The money a cost was recorded in; `note` is set when the year is assumed."""

    year: int | None
    currency: str | None
    note: str | None = None


_UNKNOWN = _Money(None, None)


@dataclass(frozen=True)
class CaseMoney:
    assets: tuple[AssetFinance, ...]
    templates: tuple[Template, ...]
    counterfactual: tuple[Template, ...]
    conversions: tuple[MoneyConversion, ...]


def _stamp_money(entry: dict | None) -> _Money:
    """The stamp can come from a file: a year or a currency that cannot be one is not recorded."""
    if not entry or _hand_typed(entry):
        return _UNKNOWN
    currency, source = entry.get("currency"), entry.get("source")
    pack = source.partition("#")[0] if isinstance(source, str) else ""
    if (
        currency in (None, "") and pack.startswith(_PACK_SOURCE) and "+" not in pack
    ):  # "+uk": a regional pack
        currency = "EUR"
    currency = money_text.short(currency, money_text.MAX_CURRENCY)
    return _Money(
        money_text.year(entry.get("currency_year")), currency and currency.upper()
    )


def _part_field(comp: str, part: str) -> str:
    """The column (and so the stamp) an investment part was read from."""
    return next(
        (s.column("overnight") for s in composite_parts(comp) if s.name == part),
        "overnight_cost",
    )


def _upkeep_money(stamps: dict) -> _Money:
    """A single-part asset's fixed upkeep (GK finance, condition 1)."""
    fom, inv = stamps.get("fom_cost"), stamps.get("overnight_cost")
    own = _stamp_money(fom)
    if own.year is not None or not fom or not inv or _hand_typed(fom):
        return own
    source, investment = fom.get("source"), _stamp_money(inv)
    if (
        not source
        or source != inv.get("source")
        or investment.year is None
        or (
            own.currency and investment.currency and own.currency != investment.currency
        )
    ):
        return own
    return dataclasses.replace(
        investment,
        currency=investment.currency or own.currency,
        note="year_from_investment",
    )


def _verdict(m: _Money, fin) -> str | None:
    """`_DUE`, None (the case's money already), or why the cost stays as recorded."""
    if m.currency is not None and m.currency != fin.currency.upper():
        return "other_currency"
    if m.year is None:
        return "no_money_year"
    if fin.currency_year is None:
        return "no_case_year"
    if m.year == fin.currency_year:
        return None
    return "no_currency" if m.currency is None else _DUE


def _rate(fin) -> float | None:
    return fin.escalation.get("capex")


def check_escalation(fin) -> None:
    """Refuse the case when prices would fall by all of their value a year or more: no amount is left to count,
    in this year's money or in another's."""
    for cls, r in sorted(fin.escalation.items()):
        if not r > -1:
            raise FinanceRefused(
                f"escalation_too_low:{cls}", money_text.refuse_rate_too_low(cls)
            )


def _convert(v: float, m: _Money, fin) -> float | None:
    try:
        new = in_money_of(v, m.year, fin.currency_year, _rate(fin))
    except OverflowError:
        new = math.inf
    if new is not None and not math.isfinite(new):
        raise FinanceRefused(
            "money_year_rate_too_high",
            money_text.refuse_rate_too_high(m.year, fin.currency_year, _rate(fin)),
        )
    return new


def _entry(asset: str, item: str, amount: float, m: _Money, fin, why: str | None,
           converted: float | None = None, period: str | None = None, price=None
           ) -> list[MoneyConversion]:  # fmt: skip
    """The record of one cost: none when it is in the case's money already."""
    if why is None:
        return []
    due = why == _DUE
    return [MoneyConversion(
        asset=asset, item=item, amount=amount, currency=m.currency, money_year=m.year,
        to_year=fin.currency_year, rate=_rate(fin) if due else None, converted=converted,
        note=m.note if due else why, period=period,
        price=price if why == "other_currency" else None,
    )]  # fmt: skip


def _refuse(due: list[tuple[str, int]], fin, base_year: int) -> None:
    """No figure when a conversion is due and cannot be made: `due` holds each (asset, money year)."""
    if not due:
        return
    to = fin.currency_year
    if fin.price_basis == "real":
        raise FinanceRefused(
            "money_year_real_basis", money_text.refuse_real_basis(due, to)
        )
    if to > base_year:
        raise FinanceRefused(
            f"money_year_after_base_year:{to}:{base_year}",
            money_text.refuse_after_base_year(due, to, base_year),
        )
    if _rate(fin) is None:
        raise FinanceRefused(
            "escalation_missing:capex", money_text.refuse_no_rate(due, to)
        )


def _stated_price(n, comp: str, name: str, field: str) -> tuple[float, str] | None:
    """What the asset's cost field shows: the unit price and what it is per ("per kW"); None when the
    asset has no such field (its cost is then an amount the page cannot name per unit)."""
    v = number(getattr(n, CLASS_ATTR[comp]).loc[name].get(field))
    spec = next((f for f in fields_for(comp) if f.key == field and not f.derived), None)
    if v is None or spec is None:
        return None
    own = cost_units(n, comp, name).get(field)
    unit, scale = (
        (own["unit"], own["scale"]) if own else (spec.unit_display, spec.scale)
    )
    currency, _, per = unit.partition("/")
    if currency != "EUR" or not per:
        return None
    return v * scale, "per " + per.replace("/yr", " per year")


def _converted_asset(n, a: AssetFinance, fin, due: list) -> tuple[AssetFinance, list]:
    """Each part by its own stamp; the asset's total stays the sum of its parts."""
    stamps = provenance.get(n, a.component, a.name)
    parts, records = [], []
    for p in a.parts:
        cost = p.overnight_cost
        if cost:  # neither not established nor free
            field = _part_field(a.component, p.name)
            m = _stamp_money(stamps.get(field))
            why, new = _verdict(m, fin), None
            if why == _DUE:
                due.append((a.name, m.year))
                new = _convert(cost, m, fin)
                p = dataclasses.replace(p, overnight_cost=new)
            records += _entry(a.name, p.name, cost, m, fin, why, new,
                              price=_stated_price(n, a.component, a.name, field))  # fmt: skip
        parts.append(p)
    if tuple(parts) == a.parts:
        return a, records
    costs = [p.overnight_cost for p in parts]
    total = None if any(c is None for c in costs) else float(sum(costs))
    return dataclasses.replace(a, overnight_cost=total, parts=tuple(parts)), records


@dataclass(frozen=True)
class _Upkeep:
    """What happens to one asset's yearly fixed upkeep: `factor` on every amount (None without a rate)."""

    money: _Money
    why: str | None
    factor: float | None = 1.0


def _upkeep(n, comp: str, name: str, fin) -> _Upkeep:
    stamps = provenance.get(n, comp, name)
    row = getattr(n, CLASS_ATTR[comp]).loc[name]
    if not has_parts(comp, row):
        m = _upkeep_money(stamps)
        why = _verdict(m, fin)
        return _Upkeep(m, why, _convert(1.0, m, fin) if why == _DUE else 1.0)
    # Priced by parts: the upkeep is Σ fom_share x part cost (`asset_schema.derive`), so it follows them.
    weights, factors, seen = [], [], []
    for p in upfront_parts(n, comp, name) or ():
        w = (p.fom_share or 0.0) * p.upfront_per_unit
        if not w > 0:
            continue
        m = _stamp_money(stamps.get(_part_field(comp, p.name)))
        why = _verdict(m, fin)
        weights.append(w)
        factors.append(_convert(1.0, m, fin) if why == _DUE else 1.0)
        seen.append((m, why))
    if not seen:
        return _Upkeep(_UNKNOWN, _verdict(_UNKNOWN, fin))
    due = [m for m, why in seen if why == _DUE]
    if not due:
        m, why = next((x for x in seen if x[1] == "other_currency"),
                      next((x for x in seen if x[1]), seen[0]))  # fmt: skip
        return _Upkeep(m, why)
    factor = None if None in factors else \
        sum(w * f for w, f in zip(weights, factors)) / sum(weights)  # fmt: skip
    return _Upkeep(
        dataclasses.replace(due[0], note="year_from_investment"), _DUE, factor
    )


def _upkeep_lines(t: Template, plan: dict[str, _Upkeep]) -> Template:
    def moved(ln):
        up = (
            plan.get(ln.source_id)
            if ln.source == "asset" and ln.stream == "fom"
            else None
        )
        if up is None or up.why != _DUE or ln.amount is None:
            return ln
        return dataclasses.replace(
            ln, amount=None if up.factor is None else ln.amount * up.factor
        )

    return dataclasses.replace(t, lines=tuple(moved(ln) for ln in t.lines))


def _upkeep_records(
    name: str, key: str, up: _Upkeep, templates, fin, price=None
) -> list[MoneyConversion]:
    """One record per period, or one for all of them when the yearly amount is the same."""
    paid = [(ln.period, -ln.amount) for t in templates for ln in t.lines
            if ln.source == "asset" and ln.source_id == key and ln.amount]  # fmt: skip
    if len({v for _p, v in paid}) == 1:
        paid = [(None, paid[0][1])]
    out = []
    for period, v in paid:
        new = v * up.factor if up.why == _DUE and up.factor is not None else None
        out += _entry(name, "fixed_om", v, up.money, fin, up.why, new, period, price)
    return out


def _variable_records(n, comp: str, name: str, fin) -> list[MoneyConversion]:
    """The asset's variable costs recorded in another money than the case's: used as recorded, and named.
    One without a recorded year or currency counts as the case's own, as before."""
    stamps, row = provenance.get(n, comp, name), getattr(n, CLASS_ATTR[comp]).loc[name]
    out = []
    for field in _VARIABLE:
        v, m = number(row.get(field)), _stamp_money(stamps.get(field))
        why = _verdict(m, fin)
        if v and why in (_DUE, "other_currency"):
            why = "variable_cost" if why == _DUE else why
            out += _entry(
                name, field, v, m, fin, why, price=_stated_price(n, comp, name, field)
            )
    return out


def to_case_money(
    n, owned, assets, templates, counterfactual, fin, base_year: int
) -> CaseMoney:
    """The network's part of the case: `assets` (the invested ones), and the fixed upkeep of every owned
    asset in `templates` and in `counterfactual`, where a kept asset pays it too. Refused by `_refuse`.
    Call it once, before the case is built. `owned` is the owner's `(component, name)` pairs."""
    due: list[tuple[str, int]] = []
    out, records = [], []
    for a in assets:
        new, got = _converted_asset(n, a, fin, due)
        out.append(new)
        records += got
    plan: dict[str, _Upkeep] = {}
    lines = {ln.source_id for t in (*templates, *counterfactual)
             for ln in t.lines if ln.source == "asset" and ln.amount}  # fmt: skip
    for comp, name in owned:
        if comp in CLASS_ATTR and f"opex:{comp}:{name}" in lines:
            records += _variable_records(n, comp, name, fin)
        key = f"fom:{comp}:{name}"
        paid = key in lines
        if not paid or comp not in CLASS_ATTR:
            continue
        plan[key] = up = _upkeep(n, comp, name, fin)
        if up.why == _DUE:
            due.append((name, up.money.year))
        records += _upkeep_records(
            name, key, up, templates, fin, _stated_price(n, comp, name, "fom_cost")
        )
    _refuse(due, fin, base_year)
    return CaseMoney(tuple(out), tuple(_upkeep_lines(t, plan) for t in templates),
                     tuple(_upkeep_lines(t, plan) for t in counterfactual), tuple(records))  # fmt: skip


def cost_in_case_money(n, a: AssetFinance, fin, base_year: int) -> float | None:
    """The purchase cost of an asset that nobody in the case buys, as `to_case_money` would convert it; None
    where that would refuse the case, since a cost outside the case is no reason to give no figure."""
    due: list[tuple[str, int]] = []
    try:
        new, _records = _converted_asset(n, a, fin, due)
        _refuse(due, fin, base_year)
    except FinanceRefused:
        return None
    return new.overnight_cost


def extras_to_case_money(extras, fin, base_year: int
                         ) -> tuple[tuple[ExtraOwnerAsset, ...], tuple[MoneyConversion, ...]]:  # fmt: skip
    """The same for equipment outside the network, in the case's currency (the route checks it): its unit
    prices and its renewals, unescalated as before. `money_year` is None once it is in the case's money.
    Its upkeep is a share of its price (`finance_case._extra_fom_lines`), so it follows."""
    due: list[tuple[str, int]] = []
    out, records = [], []
    for e in extras:
        if e.money_year is None:
            out.append((e, None))
            continue
        m = _Money(e.money_year, fin.currency.upper())
        why = _verdict(m, fin)
        convert = why == _DUE
        if convert:
            due.append((e.name, m.year))
        q, upkeep = float(e.quantity), 0.0
        for p in e.parts:
            cost = p.upfront_per_unit * q
            upkeep += p.fom_share * cost
            if cost:
                records += _entry(
                    e.name,
                    p.name,
                    cost,
                    m,
                    fin,
                    why,
                    _convert(cost, m, fin) if convert else None,
                )
        for r in e.renewals:
            if r.amount:
                records += _entry(e.name, f"{r.part}, bought {r.build_year}", r.amount, m, fin, why,
                                  _convert(r.amount, m, fin) if convert else None)  # fmt: skip
        if upkeep:
            records += _entry(e.name, "fixed_om", upkeep, m, fin, why,
                              _convert(upkeep, m, fin) if convert else None)  # fmt: skip
        out.append((e, m if convert else None))
    _refuse(due, fin, base_year)

    def moved(e, m):
        if m is None:
            return dataclasses.replace(e, money_year=None)
        return dataclasses.replace(
            e, money_year=None,
            parts=tuple(dataclasses.replace(p, upfront_per_unit=_convert(p.upfront_per_unit, m, fin))
                        for p in e.parts),
            renewals=tuple(dataclasses.replace(r, amount=_convert(r.amount, m, fin)) for r in e.renewals),
        )  # fmt: skip

    return tuple(moved(e, m) for e, m in out), tuple(records)


def worth_naming(records) -> tuple[MoneyConversion, ...]:
    """The records the report shows: all of them, or none when costs without a recorded year are the only
    thing there is to say (a case of typed costs, read in the case's money as before)."""
    return tuple(records) if any(r.note != "no_money_year" for r in records) else ()


def money_years_digest(n, commercial, fin) -> str | None:
    """The `money_years` part of a stored case's staleness key: every cost a conversion is due for, owned or
    named as built without an owner, with the money it was recorded in, and `METHOD`; None (no part, the key from
    before) when none is. A case that is now refused has it too, since it gave a figure before. `value_flows.asset_owners` is read as
    `finance_case.owner_assets_digest` reads it: every owner, never raising; the caller holds the lock."""
    from services.finance.investment_case_runner import json_digest
    from services.results.finance_case import _unowned_entries

    if fin is None or fin.currency_year is None:
        return None
    try:
        vf = commercial.get("value_flows") if isinstance(commercial, dict) else None
        entries = vf.get("asset_owners") if isinstance(vf, dict) else None
        due = []
        entries = entries if isinstance(entries, list) else []
        for o in (*entries, *_unowned_entries(n, commercial)):
            comp, name = (
                (o.get("component"), o.get("asset_id"))
                if isinstance(o, dict)
                else (None, None)
            )
            if comp not in CLASS_ATTR or not isinstance(name, str):
                continue
            df = getattr(n, CLASS_ATTR[comp])
            if name not in df.index:
                continue
            stamps = provenance.get(n, comp, name)
            for p in upfront_parts(n, comp, name) or ():
                m = _stamp_money(stamps.get(_part_field(comp, p.name)))
                if p.upfront_per_unit and _verdict(m, fin) == _DUE:
                    due.append([comp, name, p.name, m.year, m.currency])
            if number(df.loc[name].get("fom_cost")):
                up = _upkeep(n, comp, name, fin)
                if up.why == _DUE:
                    due.append(
                        [comp, name, "fixed_om", up.money.year, up.money.currency]
                    )
        return json_digest({"method": METHOD, "costs": sorted(due)}) if due else None
    except Exception as exc:  # noqa: BLE001 — a digest never raises
        return json_digest({"error": type(exc).__name__})
