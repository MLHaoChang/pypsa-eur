"""Which assets the investment budget of a year covers (`SolverConfig.capex_budget_per_period`).

One reader for the solve (`objective._wrap_with_capex_budget`), the check before it
(`validation_service._check_capex_budget`) and the solve rule (`solve_rules`), so none of them can call a
budget held that another leaves out (E1-10).

A budget covers what the solve can build and what costs something. On a staged project that is every asset
whose build year is the budget's year. A project with a single period builds everything in it, so one
budget covers every asset whatever its year; several budgets are only clear when every asset's year has one.
"""

from __future__ import annotations

import math

from services.asset_schema.access import upfront_parts
from services.asset_schema.derive import number

#: Component -> (static frame, size) of every sizing decision that costs money. Same as `vintage_service`.
CAPACITY_ATTRS = (
    ("Generator", "generators", "p_nom"),
    ("StorageUnit", "storage_units", "p_nom"),
    ("Store", "stores", "e_nom"),
    ("Link", "links", "p_nom"),
    ("Line", "lines", "s_nom"),
    ("Transformer", "transformers", "s_nom"),
)


def budgets(cfg) -> dict[int, float]:
    """{year: EUR} of the budgets that limit something: a finite amount above 0. Keys come as text from JSON."""
    out: dict[int, float] = {}
    for year, eur in (getattr(cfg, "capex_budget_per_period", None) or {}).items():
        try:
            year, eur = int(year), float(eur)
        except (TypeError, ValueError):
            continue
        if eur > 0 and math.isfinite(eur):
            out[year] = eur
    return out


def build_year(row) -> int | None:
    """The asset's build year, None when it has none (PyPSA's 0 stays 0)."""
    year = number(row.get("build_year"))
    return int(year) if year is not None and math.isfinite(year) else None


def buildable(n, cfg) -> list[tuple[str, str, int | None]]:
    """(component, name, build year) of every extendable asset with a known cost above 0."""
    from services.solver.periodized_costs import rates_on

    rate = rates_on(n, cfg)
    out = []
    for comp, attr, size in CAPACITY_ATTRS:
        df = getattr(n, attr, None)
        if df is None or df.empty or f"{size}_extendable" not in df.columns:
            continue
        can_build = df[f"{size}_extendable"].astype(bool)
        if "active" in df.columns:
            can_build &= df["active"].astype(bool)
        for name in df.index[can_build]:
            parts = upfront_parts(n, comp, name, discount_rate=rate) or []
            if sum(p.upfront_per_unit for p in parts) > 0:
                out.append((comp, name, build_year(df.loc[name])))
    return out


def single_period(n) -> bool:
    return len(n.investment_periods) == 0


def without_a_year(n, cfg) -> list[str]:
    """On a project with a single period: the assets the solve can build whose year has no budget."""
    held = budgets(cfg)
    if not held or not single_period(n):
        return []
    return [f"{comp} {name}" for comp, name, year in buildable(n, cfg) if year not in held]


def unclear(n, cfg) -> list[str]:
    """`without_a_year` when several budgets are set: nothing says which of them those assets spend."""
    return without_a_year(n, cfg) if len(budgets(cfg)) > 1 else []


def unclear_message(names: list[str], cfg) -> str:
    years = ", ".join(str(y) for y in sorted(budgets(cfg)))
    return (
        f"This project has a single period but investment budgets for several years ({years}), and these "
        f"assets have a build year without a budget: {_list(names)}. Keep one budget, which then covers "
        "everything that can be built, or give each asset a build year that has a budget."
    )


def between_periods(n, cfg) -> list[str]:
    """On a staged project with a budget: the assets the solve can build whose build year is no period, but
    which run in one. No period's budget covers them."""
    if not budgets(cfg) or single_period(n):
        return []
    from services.vintage_service import get_all_bounds

    periods = sorted(int(p) for p in n.investment_periods)
    # An asset with limits per period is built as one row per period, each with that year. Lines and
    # transformers keep one size and their own year.
    staged = {
        (comp, name)
        for comp, by_asset in get_all_bounds(n).items() if comp not in ("Line", "Transformer")
        for name, limits in by_asset.items() if any(int(p) in periods for p in limits)
    }
    frames = {comp: attr for comp, attr, _size in CAPACITY_ATTRS}
    out = []
    for comp, name, year in buildable(n, cfg):
        if year in periods or (comp, name) in staged:
            continue
        row = getattr(n, frames[comp]).loc[name]
        life = number(row.get("lifetime"))
        if life is None or not math.isfinite(life):
            # The solve fills it only beside an upfront cost (`fill_periodized_cost_defaults`).
            typed = number(row.get("overnight_cost")) is not None
            life = float(cfg.default_lifetime) if typed else math.inf
        # In no period at all: the solve moves it to the first one (`apply_modelling_assumptions`).
        if any((year or 0) <= p < (year or 0) + life for p in periods):
            out.append(f"{comp} {name} ({'no build year' if not year else year})")
    return out


def between_message(names: list[str]) -> str:
    return (
        f"No investment budget covers these assets: {_list(names)}. Their build year is not one of the "
        "investment periods, so what they cost is not limited. Set the build year to an investment period."
    )


def _list(names: list[str], limit: int = 20) -> str:
    return ", ".join(names[:limit]) + (" …" if len(names) > limit else "")
