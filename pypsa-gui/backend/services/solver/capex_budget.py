"""Which assets the investment budget of a year covers (`SolverConfig.capex_budget_per_period`).

One reader for the solve (`objective._wrap_with_capex_budget`), the check before it
(`validation_service._check_capex_budget`) and the solve rule (`solve_rules`), so none of them can call a
budget held that another leaves out (E1-10).

A budget covers what the solve can build and what costs something. On a staged project that is every asset
whose build year is the budget's year. A project with a single period builds everything in it, so one
budget covers every asset whatever its year; several budgets are only clear when every asset's year has one.
A solve on fixed sizes builds nothing, so no budget applies to it.
"""

from __future__ import annotations

import math

from services.asset_schema.access import upfront_parts
from services.asset_schema.derive import number
from services.period_utils import assumed_life, life_is_assumed

#: Component -> (static frame, size) of every sizing decision that costs money. Same as `vintage_service`.
CAPACITY_ATTRS = (
    ("Generator", "generators", "p_nom"),
    ("StorageUnit", "storage_units", "p_nom"),
    ("Store", "stores", "e_nom"),
    ("Link", "links", "p_nom"),
    ("Line", "lines", "s_nom"),
    ("Transformer", "transformers", "s_nom"),
)


_FRAMES = {comp: attr for comp, attr, _size in CAPACITY_ATTRS}
_BRANCHES = ("Line", "Transformer")


NOT_APPLIED = "The investment budget is not applied: the sizes are fixed."
_WORDS = {"StorageUnit": "storage unit"}
#: `meta` key of a solved network whose solve left its budget out (`record`).
_META_KEY = "capex_budget_not_applied"


def budgets(cfg) -> dict[int, float]:
    """{year: EUR} of the budgets that limit something: a finite amount above 0. Keys come as text from JSON.
    None when sizing is off (`SolverConfig.fixed_sizes`)."""
    return {} if _fixed(cfg) else _entered(cfg)


def not_applied(cfg) -> bool:
    """Whether the project has a budget that this solve leaves out because its sizes are fixed."""
    return _fixed(cfg) and bool(_entered(cfg))


def record(n, cfg) -> None:
    """Keep with the network whether its solve leaves the budget out: the settings can be edited while its
    result is still shown."""
    n.meta.pop(_META_KEY, None)
    if not_applied(cfg):
        n.meta[_META_KEY] = True


def result_notes(n) -> list[str]:
    """What a result must say about its investment budget (`record`)."""
    return [NOT_APPLIED] if n.meta.get(_META_KEY) else []


def _fixed(cfg) -> bool:
    return (getattr(cfg, "fixed_sizes", "off") or "off") != "off"


def _entered(cfg) -> dict[int, float]:
    return _read(cfg)[0]


def unreadable(cfg) -> bool:
    """Whether the stored budget, or one of its years, is no amount. Settings read back from a file are not
    checked the way an edit is."""
    return _read(cfg)[1]


def _read(cfg) -> tuple[dict[int, float], bool]:
    """The budgets above 0, and whether something in there can't be read. An empty amount is no budget."""
    stored = getattr(cfg, "capex_budget_per_period", None)
    if not isinstance(stored, dict):
        return {}, bool(stored)
    out: dict[int, float] = {}
    bad = False
    for year, eur in stored.items():
        if eur is None:
            continue
        try:
            year, eur = int(year), float(eur)
        except (TypeError, ValueError, OverflowError):
            bad = True
            continue
        if math.isnan(eur):
            bad = True
        elif eur > 0 and math.isfinite(eur):
            out[year] = eur
    return out, bad


UNREADABLE = (
    "The stored investment budget can't be read, or one of its years can't. That part does not limit this run. "
    "Enter the budget again in the solver settings."
)


def build_year(row) -> int | None:
    """The asset's build year, None when it has none (PyPSA's 0 stays 0)."""
    year = number(row.get("build_year"))
    return int(year) if year is not None and math.isfinite(year) else None


def extendable(n) -> list[tuple[str, str, str, int | None]]:
    """(component, size, name, build year) of every asset the solve can size."""
    out = []
    for comp, attr, size in CAPACITY_ATTRS:
        df = getattr(n, attr, None)
        if df is None or df.empty or f"{size}_extendable" not in df.columns:
            continue
        can_build = df[f"{size}_extendable"].astype(bool)
        if comp in _BRANCHES:
            # Limits per period make a line or transformer extendable for the solve (`apply_vintage_bounds`).
            can_build |= df.index.isin(_with_period_limits(n, comp))
        if "active" in df.columns:
            can_build &= df["active"].astype(bool)
        rows = _cells(df[can_build], "build_year")
        out += [(comp, size, name, build_year(row)) for name, row in rows.items()]
    return out


def _cells(df, *columns) -> dict[str, dict]:
    """{asset: {column: value}}, read by column: one `loc` per asset takes a second on a few thousand."""
    return df[[c for c in columns if c in df.columns]].to_dict("index")


def _with_period_limits(n, comp: str) -> set[str]:
    """The assets of a staged project with a build limit in one of its investment periods."""
    if single_period(n):
        return set()
    from services.vintage_service import get_all_bounds

    periods = {str(int(p)) for p in n.investment_periods}
    return {
        name
        for name, limits in get_all_bounds(n).get(comp, {}).items()
        if any(v is not None for p in periods for v in (limits.get(p) or {}).values())
    }


def costs(n, cfg, comp: str, name: str) -> bool | None:
    """Whether building the asset costs something upfront. None when it has a cost but no upfront figure can
    be worked out from it: a cost per year with an endless life and a rate of 0 %."""
    from services.solver.periodized_costs import rates_on

    parts = upfront_parts(n, comp, name, discount_rate=rates_on(n, cfg))
    if parts is None:
        return (
            None
            if (number(getattr(n, _FRAMES[comp]).at[name, "capital_cost"]) or 0) > 0
            else False
        )
    return sum(p.upfront_per_unit for p in parts) > 0


def single_period(n) -> bool:
    return len(n.investment_periods) == 0


def without_a_year(n, cfg) -> list[str]:
    """On a project with a single period: the assets the solve can build whose year has no budget."""
    held = budgets(cfg)
    if not held or not single_period(n):
        return []
    return [
        _dated(comp, name, year)
        for comp, _size, name, year in extendable(n)
        if year not in held and costs(n, cfg, comp, name)
    ]


def unclear(n, cfg) -> list[str]:
    """`without_a_year` when several budgets are set: nothing says which of them those assets spend."""
    return without_a_year(n, cfg) if len(budgets(cfg)) > 1 else []


def unclear_message(names: list[str], cfg) -> str:
    years = ", ".join(str(y) for y in sorted(budgets(cfg)))
    return (
        f"This project has a single period but investment budgets for several years ({years}), and these "
        f"assets have a build year without a budget: {_first(names)}. Keep one budget, which then covers "
        "everything that can be built, or give each asset a build year that has a budget."
    )


def may_shrink(row, size: str) -> bool:
    """Whether the solve may make the asset smaller than what is there."""
    there = number(row.get(size)) or 0.0
    return there > 0 and (number(row.get(f"{size}_min")) or 0.0) < there


def shrinkable(n, cfg) -> list[str]:
    """The assets a budget covers that cost something and that the solve may make smaller."""
    held = budgets(cfg)
    if not held:
        return []
    covers_all = single_period(n) and len(held) == 1
    rows = {
        comp: _cells(getattr(n, attr), size, f"{size}_min")
        for comp, attr, size in CAPACITY_ATTRS
    }
    return [
        _named(comp, name)
        for comp, size, name, year in extendable(n)
        if (covers_all or year in held)
        and may_shrink(rows[comp][name], size)
        and costs(n, cfg, comp, name)
    ]


def without_an_upfront_cost(n, cfg) -> list[str]:
    """With a budget: the assets the solve can build whose cost it cannot count (`costs`)."""
    if not budgets(cfg):
        return []
    return [
        _named(comp, name)
        for comp, _size, name, _year in extendable(n)
        if costs(n, cfg, comp, name) is None
    ]


def without_an_upfront_cost_message(names: list[str]) -> str:
    return (
        f"No investment budget covers these assets: {_first(names)}. They have a cost per year, but with an "
        "endless lifetime and a discount rate of 0 % it gives no upfront cost. Enter an upfront cost or a "
        "lifetime."
    )


def outside_the_periods(n, cfg) -> list[str]:
    """On a staged project with a budget: the assets the solve can build whose build year is no period, but
    which run in one. No period's budget covers them."""
    if not budgets(cfg) or single_period(n):
        return []
    periods = sorted(int(p) for p in n.investment_periods)
    # An asset with limits per period is built as one row per period, each with that year. Lines and
    # transformers keep one size and their own year.
    staged = {
        comp: _with_period_limits(n, comp) for comp in _FRAMES if comp not in _BRANCHES
    }
    out = []
    for comp, _size, name, year in extendable(n):
        if (
            year in periods
            or name in staged.get(comp, ())
            or not costs(n, cfg, comp, name)
        ):
            continue
        row = getattr(n, _FRAMES[comp]).loc[name]
        life = number(row.get("lifetime"))
        if life is None or not math.isfinite(life):
            assumes = life_is_assumed(getattr(n, _FRAMES[comp]).loc[[name]]).iloc[0]
            life = assumed_life(n, cfg) if assumes else math.inf
        # In no period at all: without a build year it counts from the first one, whose budget covers it; with one
        # it takes no part (`period_utils.assume_build_years`, `left_out`).
        if any((year or 0) <= p < (year or 0) + life for p in periods):
            out.append(_dated(comp, name, year))
    return out


def outside_the_periods_message(names: list[str]) -> str:
    return (
        f"No investment budget covers these assets: {_first(names)}. Their build year is not one of the "
        "investment periods, so what they cost is not limited. Set the build year to an investment period."
    )


def _named(comp: str, name: str) -> str:
    """The asset as a reader sees it: generator “gas_1”."""
    return f"{_WORDS.get(comp, comp.lower())} “{name}”"


def _dated(comp: str, name: str, year: int | None) -> str:
    """`_named` with its build year, where that is the reason."""
    return f"{_named(comp, name)} ({year or 'no build year'})"


def _first(names: list[str], limit: int = 5) -> str:
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more
