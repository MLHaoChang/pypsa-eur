"""
Resolve a jurisdiction pack and the case inputs into tax layers (IC P4 plan
WP4.3a; C7, C11, C12).

`resolve_tax_layers(pack, fin, assets, cod)` returns the layers, the flags and
the list of what is MISSING — a missing case input or pack rule makes the tax
section not established (the caller reports it); nothing is assumed.

Depreciation class strings (per asset, `FinanceInputs.depreciation_class_by_
asset`, or the pack's default for the carrier): `macrs_<n>` (the pack's Table
A-1), `sl_<n>` (straight-line, half-year convention), `afa_<n>` (straight-line
pro rata by month from COD, §7 Abs. 1 EStG), `db_<rate>_<n>` (declining
balance at `rate`, switching to straight-line, the first year pro rata by
month from COD — §7 Abs. 2 EStG; WP4.3a review B1), `slm_<n>` (straight-line
pro rata by month from COD — the Dutch time-proportional convention),
`cca_<class>` (Canadian CCA: the pack's class rate, declining balance, the
half-year rule or the enhanced first-year allowance by acquisition and
available-for-use dates — WP4.3b). Every schedule is checked
(years ≥ 1, 0 < rate ≤ 1, entries ≥ 0, summing to 1 — review B7).

Each purchase takes the write-off open in its OWN year (engine check E5-07). The
resolver gets the years in which an asset is bought again or, for a later stage,
bought at all, and works out one schedule per asset and year, dated the COD's month
of that year. A dated class that is closed then takes the pack's ordinary one, and a
flag says so: `depreciation_class_closed:<asset>:<when>:<class used>` (German `db_`
outside the pack's §7 Abs. 2 windows: `afa_` over the same years, also for the first
build; Canadian Class 43.2 for a later purchase: Class 43.1), or
`first_year_allowance_closed:<asset>:<when>` (Canada, the class stays). `<when>` is the
purchase years, joined by commas, or for the first build its acquisition date.

Whenever anything is MISSING the resolver returns NO layers (review B3): a
partial set (a missing asset's share undepreciated, a missing state layer,
bonus taken as 0) would look usable and be wrong.

Deviation from plan C7 (review B8, recorded): the layer STRUCTURE (which
layers, their order and deductibility wiring, the US state slot) is code per
jurisdiction here; the pack carries the rates, schedules and rules it cites
and its hash covers those. A new jurisdiction (WP4.3b) adds a branch.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date

from models.finance import FinanceInputs
from services.finance.packs.base import JurisdictionPack, Rule, RuleLookup
from services.finance.tax import (
    DepreciationClass, InterestCap, LossRule, TaxLayer, cca_declining, declining_balance,
    normalised, sl_half_year, sl_pro_rata,
)


@dataclass(frozen=True)
class OwnerAsset:
    name: str
    carrier: str
    basis: float            # depreciable basis (installed cost incl. contingency, + IDC)
    campus_kind: str | None = None          # a campus study's equipment (`ExtraOwnerAsset.kind`) ...
    voltage_kv: float | None = None         # ... and a cable's rated voltage: its useful life depends on it
    only_plant: bool = False                # ... that serves only a plant: it follows the plant's life


@dataclass
class ResolvedTax:
    layers: tuple[TaxLayer, ...] = ()
    flags: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    sources: dict[str, str] = field(default_factory=dict)
    # A write-off closed for a purchase: (flag, asset, class used or "") -> its years or date.
    closed: dict[tuple[str, str, str], set[str]] = field(default_factory=dict)


def _sched_dict(v) -> float | dict[int, float]:
    return {int(k): float(x) for k, x in v.items()} if isinstance(v, dict) else float(v)


logger = logging.getLogger("pypsa_gui.results")


class ClassRefused(ValueError):
    """A depreciation class that cannot be applied, said in words the user can read."""


def _refused_for(name: str, e: Exception) -> str:
    """The `missing` entry of an asset whose class cannot be applied: with the reason when it is in
    words, else without one and the reason in the log."""
    if isinstance(e, ClassRefused):
        return f"depreciation_class:{name}: {e}"       # ": " ends the name, which may hold a ":" itself
    logger.warning("the depreciation class of %s cannot be applied: %r", name, e)
    return f"depreciation_class:{name}"


def _years(v: str, cls: str) -> int:
    n = int(v)
    if n < 1:
        raise ClassRefused(f"the class “{cls}” needs at least one year")
    if n > 100:
        raise ClassRefused(f"the class “{cls[:40]}” can have at most 100 years")
    return n


def _cca(rest: str, pack: JurisdictionPack, cod: date, acquired: date | None) -> tuple[float, ...]:
    classes = pack.rule("cca_classes")
    if classes.status != "ok" or rest not in classes.value:
        raise ClassRefused(f"this tax pack has no class “cca_{rest}”")
    c = classes.value[rest]
    if acquired is None:
        raise ClassRefused("it needs the acquisition date")
    if "acquired_before" in c and not (
            date.fromisoformat(c["acquired_after"]) < acquired < date.fromisoformat(c["acquired_before"])):
        raise ClassRefused(f"Class {rest} applies to property acquired after {c['acquired_after']} "
                         f"and before {c['acquired_before']}")
    first = None
    progs = pack.rule("first_year_programs")
    for prog in (progs.value if progs.status == "ok" else []):
        if rest not in prog["classes"] or acquired <= date.fromisoformat(prog["acquired_after"]):
            continue
        if "acquired_before" in prog and acquired >= date.fromisoformat(prog["acquired_before"]):
            continue
        by = {int(k): v for k, v in prog["by_available_for_use_year"].items()}
        if cod.year <= max(by):
            first = by.get(cod.year, by[min(by)] if cod.year < min(by) else None)
        break
    return cca_declining(float(c["rate"]), first)


def schedule_for(cls: str, pack: JurisdictionPack, cod: date,
                 acquired: date | None = None) -> tuple[float, ...]:
    kind, _, rest = cls.partition("_")
    months = 13 - cod.month                     # months in the year of COD, COD's month included
    if kind == "macrs":
        table = pack.rule("macrs_half_year_percent")
        if table.status != "ok" or rest not in table.value:
            raise ClassRefused(f"this tax pack has no class “{cls}”")
        # Table A-1 is rounded to 2–3 decimals of a percent.
        return normalised([p / 100.0 for p in table.value[rest]], tol=1e-4)
    if kind == "sl":
        return normalised(sl_half_year(_years(rest, cls)))
    if kind in ("afa", "slm"):
        return normalised(sl_pro_rata(_years(rest, cls), months_first_year=months))
    if kind == "cca":
        return normalised(_cca(rest, pack, cod, acquired))
    if kind == "db":
        rate, _, years = rest.partition("_")
        if not 0 < float(rate) <= 1:
            raise ClassRefused(f"the class “{cls}” needs a rate above 0 and at most 1")
        return normalised(declining_balance(float(rate), _years(years, cls),
                                            months_first_year=months))
    raise ClassRefused(f"the class “{cls}” is not known")


#: Canadian class -> the class that takes the property once it has closed (Reg. Schedule II).
_CCA_ORDINARY = {"43.2": "43.1"}


def _open_class(cls: str, pack: JurisdictionPack, acquired: date | None, *, later: bool) -> str:
    """`cls`, or the pack's ordinary class where `cls` is closed for property acquired on
    `acquired`. A closed Canadian class is replaced for a later purchase only; for the first
    build `_cca` refuses it, as the case's own choice."""
    kind, _, rest = cls.partition("_")
    if kind == "db":
        if pack.rule("degressive_afa").status == "ok" and acquired is not None \
                and _degressive_window(pack, acquired) is None:
            return f"afa_{rest.partition('_')[2]}"
    if later and kind == "cca" and rest in _CCA_ORDINARY:
        classes = pack.rule("cca_classes")
        ends = classes.value.get(rest, {}).get("acquired_before") if classes.status == "ok" else None
        if ends is not None and acquired is not None and acquired >= date.fromisoformat(ends):
            return f"cca_{_CCA_ORDINARY[rest]}"
    return cls


def write_off_notes(flags) -> list[str]:
    """What the flags say about write-offs, in words: one line for all the assumed
    ones, then each closed one."""
    assumed = [f.partition(":")[2].rpartition(":") for f in dict.fromkeys(flags)
               if f.startswith("depreciation_class_assumed:")]
    notes = [w for w in map(write_off_words, flags) if w]
    if not assumed:
        return notes
    names = [f"“{name}” ({years.removeprefix('macrs_')} years)" for name, _, years in assumed[:5]]
    if len(assumed) > 5:
        names.append(f"{len(assumed) - 5} more")
    said = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    which = "its depreciation class" if len(assumed) == 1 else "their depreciation classes"
    if assumed[0][2].startswith("macrs_"):
        return [f"The tax write-off of {said} is assumed from IRS asset class 00.4, a plant's own power "
                f"distribution above 500 kW, by analogy: set {which} to replace it, for example for a smaller "
                "system. In this class the whole cost can be written off in the first year; as part of a building "
                "(39 years) it cannot. Equipment that serves only one plant follows that plant's class instead.", *notes]
    return [f"The tax write-off of {said} is assumed from the German table for public energy supply, "
            f"by analogy: set {which} to replace it. "
            "Equipment that serves only one plant follows that plant's life instead.", *notes]


def write_off_words(flag: str) -> str | None:
    """A flag of a write-off that is closed for a purchase, in words; None for any other flag.
    The finance page says the same (`financeModel.ts` PROJECT_FLAG_WORDS)."""
    code, _, rest = flag.partition(":")
    if code == "first_year_allowance_closed":
        asset, _, when = rest.rpartition(":")
        return (f"The first-year tax allowance is not available for “{asset}” in {_years_words(when)}: "
                "the ordinary half-year rule is used instead.")
    if code != "depreciation_class_closed":
        return None
    asset, when, cls = rest.rsplit(":", 2)
    if "-" in when:
        day = date.fromisoformat(when)
        bought = f"a purchase on {day.day} {day:%B %Y}"
    else:
        bought = f"purchases in {_years_words(when)}"
    kind, _, tail = cls.partition("_")
    used = f"straight-line over {tail} years" if kind == "afa" else f"Class {tail}"
    return f"The tax write-off set for “{asset}” is not available for {bought}: {used} is used instead."


def _years_words(when: str) -> str:
    """"2039", "2039 and 2051"; at most five years, then "and N more"."""
    years = when.split(",")
    if len(years) > 5:
        return f"{', '.join(years[:5])} and {len(years) - 5} more"
    return " and ".join([", ".join(years[:-1]), years[-1]] if len(years) > 1 else years)


def _degressive_window(pack: JurisdictionPack, acquired: date) -> Rule | RuleLookup | None:
    """The §7 Abs. 2 EStG rule open on `acquired`, None between two windows or after the last.
    Before the first window the pack holds, the law of the day is not in the pack: refused."""
    windows = [pack.rule("degressive_afa"), *pack.earlier.get("degressive_afa", ())]
    first = min(w.value["acquired_from"] for w in windows)
    if acquired < date.fromisoformat(first):
        raise ClassRefused(f"the tax pack does not hold the declining-balance rule for property bought before {first}")
    return next((w for w in windows if date.fromisoformat(w.value["acquired_from"]) <= acquired
                 <= date.fromisoformat(w.value["acquired_to"])), None)


def _campus_life(pack: JurisdictionPack, asset: OwnerAsset, res: ResolvedTax) -> int | None:
    """The useful life of campus equipment by kind, a cable's by its voltage; None for any other asset.
    Refused, with the reason, where the table gives no default."""
    lives, kind = pack.rule("afa_campus_useful_life_years"), asset.campus_kind
    if asset.only_plant:
        raise ClassRefused("it serves only a plant, so it follows that plant's life and not the table")
    if kind == "cable":
        if asset.voltage_kv is None:
            raise ClassRefused("its voltage is not known: enter it in the asset library, or set the class")
        kind = "cable_above_1kv" if asset.voltage_kv > 1.0 else "cable_low_voltage"
    if lives.status != "ok" or kind is None:
        return None
    if kind not in lives.value:
        raise ClassRefused("the German table has no line for it")
    res.sources["afa_campus_useful_life_years"] = lives.source
    return int(lives.value[kind])


def _default_class(pack: JurisdictionPack, acq: date | None, asset: OwnerAsset,
                   res: ResolvedTax) -> str | None:
    if pack.jurisdiction != "eu_de":
        # US: the 2025 act changed energy classes — the case states it. Only campus equipment has a default.
        campus = pack.rule("macrs_campus_class")
        if campus.status != "ok" or asset.campus_kind is None:
            return None
        if asset.only_plant:
            raise ClassRefused("it serves only a plant, so it follows that plant's class")
        res.sources["macrs_campus_class"] = campus.source
        return str(campus.value)
    lives = pack.rule("afa_useful_life_years")
    if lives.status == "ok" and asset.carrier in lives.value:
        res.sources["afa_useful_life_years"] = lives.source
        n = int(lives.value[asset.carrier])
    elif (n := _campus_life(pack, asset, res)) is None:
        return None
    deg = pack.rule("degressive_afa")
    if deg.status == "ok":
        if acq is None:
            # The date decides linear vs degressive — never assumed (review B2).
            res.missing.append("acquisition_date")
            return None
        res.sources["degressive_afa"] = deg.source
        if window := _degressive_window(pack, acq):
            res.sources["degressive_afa"] = window.source
            rate = min(window.value["multiple_of_sl"] / n, window.value["max_rate"])
            # Degressive AfA is an election (§7 Abs. 2 "kann"): taken, stated by `_class_at`.
            return f"db_{rate!r}_{n}"
    return f"afa_{n}"


@dataclass(frozen=True)
class _Purchases:
    """When the case buys each asset after its first build: `years` by asset name, and the
    names whose FIRST purchase is one of them (a later stage)."""

    cod: date
    years: dict[str, tuple[int, ...]] = field(default_factory=dict)
    staged: frozenset[str] = frozenset()

    def on(self, year: int) -> date:
        """The date of a purchase in `year`: the COD's month, so a straight-line schedule is
        the same in every year."""
        return date(year, self.cod.month, 1)


def _class_at(pack, fin, a: OwnerAsset, in_service: date, acquired: date | None,
              bonus: Callable[[date | None, date], float] | None, res: ResolvedTax, *,
              later: bool, first: DepreciationClass | None = None) -> DepreciationClass | None:
    """The asset's class for one purchase, with share 1; None (and a `missing` entry) without one.
    `first` is the class of the asset's first purchase, None when this is that purchase."""
    typed = fin.depreciation_class_by_asset.get(a.name)
    try:
        cls = typed or _default_class(pack, acquired, a, res)
    except ValueError as e:
        res.missing.append(_refused_for(a.name, e))
        return None
    if cls is None:
        res.missing.append(f"depreciation_class:{a.name}")
        return None
    if typed is None and cls.startswith("db_") and f"degressive_afa_elected:{a.name}" not in res.flags:
        res.flags.append(f"degressive_afa_elected:{a.name}")    # an election taken by default: said, with its asset
    if acquired is None and cls.startswith("db_") and pack.rule("degressive_afa").status == "ok":
        res.missing.append("acquisition_date")      # the date decides whether it is open
        return None
    wanted = typed or (first.name.rsplit(":", 1)[1] if first else cls)
    try:
        cls = _open_class(cls, pack, acquired, later=later)
        sched = schedule_for(cls, pack, in_service, acquired)
        cap = pack.rule("depreciation_max_rate")
        if cap.status == "ok" and max(sched) > cap.value + 1e-12:
            raise ClassRefused(f"it exceeds the {cap.value:.0%} a year cap ({cap.source})")
        if cls.startswith("macrs_"):
            res.sources["macrs_half_year_percent"] = pack.rule("macrs_half_year_percent").source
    except (KeyError, ValueError, ZeroDivisionError) as e:
        res.missing.append(_refused_for(a.name, e))
        return None
    if typed is None and a.campus_kind and first is None:      # CAMPUS-DEPR-1: said, with its years, never silent
        years = wanted if wanted.startswith("macrs_") else wanted.rsplit("_", 1)[1]
        assumed = f"depreciation_class_assumed:{a.name}:{years}"
        res.flags.extend([assumed] if assumed not in res.flags else [])
    if cls != wanted and wanted.startswith(("db_", "cca_")):
        when = str(in_service.year) if later else acquired.isoformat()
        res.closed.setdefault(("depreciation_class_closed", a.name, cls), set()).add(when)
    elif later and cls.startswith("cca_"):
        rest = cls.partition("_")[2]
        half_year = 0.5 * float(pack.rule("cca_classes").value[rest]["rate"]) + 1e-12
        # A stage has no earlier purchase to lose the allowance against: said where the class ever had one.
        had_one = (first.schedule[0] > half_year if first is not None else
                   any(rest in prog["classes"] for prog in pack.rule("first_year_programs").value or ()))
        if sched[0] <= half_year and had_one:
            res.closed.setdefault(("first_year_allowance_closed", a.name, ""), set()).add(str(in_service.year))
    share = bonus(acquired, in_service) if bonus and cls.startswith("macrs_") else 0.0
    return DepreciationClass(name=f"{a.name}:{cls}", share=1.0, schedule=sched, bonus=share)


def _classes(pack, fin, assets, buys: _Purchases, res: ResolvedTax, *, bonus=None) -> dict:
    """A layer's `depreciation` (the first build) and `later` (each later purchase)."""
    total = sum(a.basis for a in assets)
    first: dict[str, DepreciationClass] = {}
    for a in assets:
        years = buys.years.get(a.name, ())
        if a.name in buys.staged and years:
            # Not bought at the case COD: its class is that of its own first year.
            when = buys.on(min(years))
            c = _class_at(pack, fin, a, when, when, bonus, res, later=True)
        else:
            c = _class_at(pack, fin, a, buys.cod, fin.acquisition_date, bonus, res, later=False)
        if c is not None:
            first[a.name] = replace(c, share=a.basis / total if total else 0.0)
    later = []
    for name, years in buys.years.items():
        # A purchase that names no asset of the case is spread over all of them, as the first build is.
        for a in [a for a in assets if a.name == name] or assets:
            if a.name not in first:
                continue
            share = 1.0 if a.name == name else first[a.name].share
            for year in sorted(set(years)):
                when = buys.on(year)
                c = _class_at(pack, fin, a, when, when, bonus, res, later=True,
                              first=first[a.name])
                if c is not None:
                    later.append((name, year, replace(c, share=share)))
    for (flag, name, cls), dates in res.closed.items():
        # The first build has a line of its own, by its date; the later purchases share one by year.
        for when in (sorted(d for d in dates if "-" in d), sorted(d for d in dates if "-" not in d)):
            if when:
                res.flags.append(":".join([flag, name, ",".join(when), *([cls] if cls else [])]))
    return {"depreciation": tuple(first.values()), "later": tuple(later)}


def _us_bonus(pack, fin, res: ResolvedTax) -> Callable[[date | None, date], float]:
    """The federal bonus share of a purchase, by its acquisition and in-service dates."""
    rule = pack.rule("bonus_depreciation")
    if rule.status != "ok":
        res.missing.append("pack_rule:bonus_depreciation")
        return lambda acquired, in_service: 0.0
    res.sources["bonus_depreciation"] = rule.source
    if fin.acquisition_date is None:
        res.missing.append("acquisition_date")

    def share(acquired: date | None, in_service: date) -> float:
        if acquired is None:
            return 0.0
        if acquired > date.fromisoformat(rule.value["acquired_after"]):
            return float(rule.value["share"])
        by_year = rule.value["earlier_by_placed_in_service_year"]
        return float(by_year.get(str(in_service.year), 0.0))

    return share


def resolve_tax_layers(pack: JurisdictionPack, fin: FinanceInputs, assets: list[OwnerAsset],
                       cod: date, *, purchases: dict[str, tuple[int, ...]] | None = None,
                       staged: tuple[str, ...] = ()) -> ResolvedTax:
    """`purchases`: the years after the first build in which each asset is bought (again);
    `staged`: the assets whose first purchase is one of those."""
    res = ResolvedTax()
    buys = _Purchases(cod, purchases or {}, frozenset(staged))
    if fin.tax_losses is None:
        res.missing.append("tax_losses")
    carry = fin.tax_losses == "carryforward"

    def need(name: str):
        r = pack.rule(name)
        if r.status != "ok":
            res.missing.append(f"pack_rule:{name}")
            return None
        res.sources[name] = r.source
        return r.value

    if pack.jurisdiction == "us_federal":
        rate, nol, cap = need("corporate_rate"), need("nol"), need("interest_limit")
        itc_red = need("itc_basis_reduction")
        if itc_red is not None and itc_red != 0.5:
            # The tax engine reduces by exactly ½ the credit (SAM, §50(c)(3)).
            res.missing.append(f"pack_rule:itc_basis_reduction:unsupported_share:{itc_red}")
        bonus = _us_bonus(pack, fin, res)
        fed_classes = _classes(pack, fin, assets, buys, res, bonus=bonus)
        cap_obj = None
        if carry and cap is not None:
            if fin.small_business_163j is None:
                res.missing.append("small_business_163j")
            elif not fin.small_business_163j:
                cap_obj = InterestCap(share=cap["share"], carryforward=cap["carryforward"])
        layers = []
        if fin.state_rate is None:
            res.missing.append("state_rate")
        elif fin.state_rate > 0:
            # State packs are slots: the state layer decouples from bonus (as
            # most states do), follows the federal interest limit and, in
            # carryforward mode, carries losses without a limit — all stated.
            if bonus(fin.acquisition_date, cod) > 0 or any(
                    c.bonus > 0 for _, _, c in fed_classes["later"]):
                res.flags.append("state_bonus_decoupled")
            if cap_obj is not None:
                res.flags.append("state_interest_limit_follows_federal")
            if carry:
                res.flags.append("state_loss_rule_not_modelled")
            layers.append(TaxLayer(
                name="state", rate=fin.state_rate,
                **_classes(pack, fin, assets, buys, ResolvedTax()),
                deductible_in_later_layers=True, loss=LossRule(), interest_cap=cap_obj))
        if rate is not None and nol is not None:
            # The federal basis is reduced by 50 % of an ITC (§50(c)); the
            # state slot is not (a state that conforms is not modelled — WP4.5
            # flags it when an ITC is claimed).
            layers.append(TaxLayer(
                name="federal", rate=rate, **fed_classes,
                itc_basis_reduction=True,
                loss=LossRule(allowance=nol["allowance"], limit_share=nol["limit_share"],
                              years=nol["years"]),
                interest_cap=cap_obj))
        res.layers = tuple(layers)
    elif pack.jurisdiction == "eu_de":
        messzahl, gew_loss, addback = need("gewst_messzahl"), need("gewst_loss"), \
            need("gewst_interest_addback")
        kst, solz, kst_loss, zins = need("kst_rate"), need("solz_share"), need("kst_loss"), \
            need("zinsschranke")
        deductible = need("gewst_deductible")
        classes = _classes(pack, fin, assets, buys, res)
        if fin.hebesatz_pct is None:
            res.missing.append("hebesatz_pct")
        elif fin.hebesatz_pct < 200.0:
            res.missing.append("hebesatz_pct:below_statutory_minimum_200")   # §16 Abs. 4 GewStG
        cap_obj = (InterestCap(share=zins["share"], freigrenze=zins["freigrenze"],
                               carryforward=bool(zins["carryforward"]),
                               simplified_flag="zinsschranke_simplified")
                   if carry and zins is not None else None)
        if None not in (messzahl, gew_loss, addback, kst, solz, kst_loss, zins, deductible) \
                and fin.hebesatz_pct is not None:
            res.layers = (
                TaxLayer(name="gewst", rate=messzahl * fin.hebesatz_pct / 100.0,
                         **classes, deductible_in_later_layers=bool(deductible),
                         loss=LossRule(allowance=gew_loss["allowance"],
                                       limit_share=_sched_dict(gew_loss["limit_share"]),
                                       years=gew_loss["years"]),
                         interest_addback_share=addback["share"],
                         interest_addback_allowance=addback["allowance"],
                         interest_cap=cap_obj),
                TaxLayer(name="kst", rate=_sched_dict(kst), **classes,
                         surcharge_share=float(solz),
                         loss=LossRule(allowance=kst_loss["allowance"],
                                       limit_share=_sched_dict(kst_loss["limit_share"]),
                                       years=kst_loss["years"]),
                         interest_cap=cap_obj),
            )
            if carry:
                res.flags.append("gewst_addback_interest_only")
    elif pack.jurisdiction == "eu_nl":
        brackets, loss, strip = need("vpb_brackets"), need("vpb_loss"), need("earnings_stripping")
        need("depreciation_max_rate")
        classes = _classes(pack, fin, assets, buys, res)
        if None not in (brackets, loss, strip):
            cap_obj = (InterestCap(share=strip["share"], allowance=strip["allowance"],
                                   carryforward=bool(strip["carryforward"])) if carry else None)
            res.layers = (TaxLayer(
                name="vpb", rate=float(brackets[-1][1]), **classes,
                brackets=tuple((float(t), float(r)) for t, r in brackets),
                loss=LossRule(allowance=loss["allowance"], limit_share=loss["limit_share"],
                              years=loss["years"]),
                interest_cap=cap_obj),)
            res.flags.append("nl_residual_value_not_modelled")
            if not carry:
                # Offset mode assumes other income, yet a positive year takes
                # the stand-alone brackets (WP4.3b review, non-binding #1).
                res.flags.append("nl_brackets_standalone_in_offset_mode")
            if carry:
                res.flags.append("nl_loss_carryback_not_modelled")
    elif pack.jurisdiction == "ca_federal":
        rate, loss, red = need("federal_rate"), need("non_capital_loss"), \
            need("itc_capital_cost_reduction")
        need("cca_classes")
        classes = _classes(pack, fin, assets, buys, res)
        if fin.state_rate is None:
            res.missing.append("state_rate")          # the provincial rate (0 = none)
        if None not in (rate, loss, red):
            lr = LossRule(allowance=loss["allowance"], limit_share=loss["limit_share"],
                          years=loss["years"])
            itc = dict(itc_basis_reduction=True, itc_basis_reduction_share=float(red["share"]),
                       itc_basis_reduction_lag=int(red["lag_years"]))
            layers = [TaxLayer(name="federal", rate=rate, **classes,
                               deductible_in_later_layers=False, loss=lr, **itc)]
            if fin.state_rate:
                layers.append(TaxLayer(name="provincial", rate=fin.state_rate,
                                       **classes, deductible_in_later_layers=False,
                                       loss=lr, **itc))
                res.flags.append("provincial_layer_follows_federal_cca_and_losses")
            res.layers = tuple(layers)
            if carry:
                res.flags += ["ca_eifel_not_modelled", "ca_loss_carryback_not_modelled"]
            if pack.valid_from < date(2026, 3, 26) and fin.acquisition_date is not None and \
                    fin.acquisition_date >= date(2025, 1, 1):
                # S.C. 2026, c. 3 later changed this retroactively (from 2025).
                res.flags.append("ca_first_year_superseded_retroactively")
    else:
        res.missing.append(f"pack_not_resolvable:{pack.jurisdiction}")
    res.missing = sorted(set(res.missing))
    res.flags = sorted(set(res.flags))
    if res.missing:
        res.layers = ()                      # never a partial, usable-looking set (review B3)
    return res
