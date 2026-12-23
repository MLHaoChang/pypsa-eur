"""
The finance year axis (IC P4 plan C2).

Integer calendar years, each amount at its year's end. `y0` = the year of financial
close, at the latest the year before COD: the investment is paid a year before the
first full year of income, also when both fall in one calendar year (engine check
E5-12). Construction years run `y0 … cod_year − 1`; operating years
`cod_year … cod_year + analysis_years − 1`. Index 0 of every engine array is
`y0` (SAM's year 0 when there is one construction year).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from services.finance.case import FinanceCase, FinanceRefused, cod_year_of, staged_assets
from services.finance.money_year import typed_close_kept
from services.finance.replacements import counts_as_replaced, schedule


@dataclass(frozen=True)
class Timeline:
    y0: int
    cod_year: int
    base_year: int
    analysis_years: int

    @property
    def construction_years(self) -> list[int]:
        return list(range(self.y0, self.cod_year))

    @property
    def operating_years(self) -> list[int]:
        return list(range(self.cod_year, self.cod_year + self.analysis_years))

    @property
    def years(self) -> np.ndarray:
        return np.arange(self.y0, self.cod_year + self.analysis_years)

    @property
    def n(self) -> int:
        return len(self.years)

    def index(self, year: int) -> int:
        return year - self.y0

    def operating_mask(self) -> np.ndarray:
        return self.years >= self.cod_year

    def operating_k(self) -> np.ndarray:
        """Operating year number k (1 at COD; 0 before COD)."""
        return np.where(self.operating_mask(), self.years - self.cod_year + 1, 0)


def operating_years_of(case: FinanceCase, tl: Timeline, name: str) -> int:
    """The operating years of owner asset `name` on the axis: from its own
    COD (P5) to the end of the analysis period."""
    return tl.analysis_years - (cod_year_of(case, name, tl.cod_year) - tl.cod_year)


def build_timeline(case: FinanceCase) -> Timeline:
    """The case's axis (plan C2), or `FinanceRefused` with a stable code:
    `analysis_years_missing`, `financial_close_after_cod`, `cod_mismatch`,
    `capex_phasing_negative`, `capex_phasing_mismatch`,
    `replacement_unknown_asset`, `asset_lifetime_short`, `template_missing`,
    `contract_tenor_below_one`, the staged-build refusals (P5)
    `staged_cod_outside_axis:<asset>`, `staged_capex_before_close:<asset>` and
    `replacement_before_cod:<asset>:<year>`,
    and the schedule's `replacement_rule_conflict:<asset>`
    and `part_lifetime_too_short:<asset>:<part>` (IC S0b plan S5). An asset of
    unknown lifetime is not checked here; `build_operating` flags it
    (`asset_lifetime_unknown:<asset>`). Under `part_lifetimes` a short-lived
    asset counts as replaced when every effective part has a known lifetime
    (`replacements.counts_as_replaced`)."""
    fin = case.inputs
    if not case.templates:
        raise FinanceRefused("template_missing", "the case has no operating-year template")
    for t in case.templates:
        for ln in t.lines:
            if ln.tenor_years is not None and ln.tenor_years < 1:
                raise FinanceRefused("contract_tenor_below_one",
                                     f"{ln.contract_id or ln.key}: tenor {ln.tenor_years}")
    if fin.analysis_years is None:
        raise FinanceRefused("analysis_years_missing",
                             "state the analysis period (years of operation)")
    if fin.financial_close > case.cod:
        raise FinanceRefused("financial_close_after_cod",
                             f"financial close {fin.financial_close} is after COD {case.cod}")
    cods = set(fin.cod_by_asset.values())
    if case.asset_cod:
        # Staged builds (P5): one COD per asset, the earliest the case's; a
        # typed `cod_by_asset` must agree with the COD the case resolved.
        if min(case.asset_cod.values()) != case.cod:
            raise FinanceRefused("cod_mismatch",
                                 f"the earliest asset COD {min(case.asset_cod.values())} is not "
                                 f"the case COD {case.cod}")
        for asset, typed in sorted(fin.cod_by_asset.items()):
            resolved = case.asset_cod.get(asset, case.cod)
            if typed != resolved:
                raise FinanceRefused("cod_mismatch",
                                     f"cod_by_asset {asset}: {typed} differs from its resolved COD "
                                     f"{resolved}")
    else:
        if len(cods) > 1:
            raise FinanceRefused("cod_mismatch",
                                 f"the owner's assets have different CODs {sorted(cods)} (P5)")
        if cods and cods != {case.cod}:
            raise FinanceRefused("cod_mismatch",
                                 f"cod_by_asset {sorted(cods)} differs from the case COD {case.cod}")
    if any(x < 0 for x in fin.capex_phasing):
        raise FinanceRefused("capex_phasing_negative", f"{fin.capex_phasing}")
    cod_year = case.cod.year
    y0 = min(fin.financial_close.year, cod_year - 1)
    phases = len(fin.capex_phasing)
    construction = cod_year - y0
    if phases != construction:
        raise FinanceRefused("capex_phasing_mismatch",
                             f"{phases} phasing entries for {construction} construction year(s)")
    tl = Timeline(y0=y0, cod_year=cod_year, base_year=case.base_year,
                  analysis_years=int(fin.analysis_years))
    for asset in staged_assets(case, tl.cod_year):
        year = cod_year_of(case, asset, tl.cod_year)
        if year >= tl.cod_year + tl.analysis_years:
            raise FinanceRefused(f"staged_cod_outside_axis:{asset}",
                                 f"{asset}: COD {year} is after the last operating year "
                                 f"{tl.cod_year + tl.analysis_years - 1}")
        if year - fin.stage_capex_lead_years < tl.y0:
            raise FinanceRefused(f"staged_capex_before_close:{asset}",
                                 f"{asset}: its capex year {year - fin.stage_capex_lead_years} "
                                 f"(COD {year} − {fin.stage_capex_lead_years} lead years) is before "
                                 f"financial close {tl.y0}")
        for r_year, r_asset, _amount in fin.replacement_capex:
            if r_asset == asset and int(r_year) < year:
                raise FinanceRefused(f"replacement_before_cod:{asset}:{int(r_year)}",
                                     f"{asset}: a replacement in {int(r_year)} is before its "
                                     f"COD {year} (nothing is there yet to replace)")
    names = {a.name for a in case.assets}
    for _, asset, _ in fin.replacement_capex:
        if asset not in names:
            raise FinanceRefused("replacement_unknown_asset", asset)
    # The one replacement schedule (IC S0b plan S4); it refuses a
    # `part_lifetimes` conflict or a part lifetime below a year (S5).
    replacements = schedule(case, tl)
    for a in case.assets:
        years = operating_years_of(case, tl, a.name)
        if a.lifetime_years is not None and a.lifetime_years < years:
            if not counts_as_replaced(case, a, replacements):
                raise FinanceRefused("asset_lifetime_short",
                                     f"{a.name}: lifetime {a.lifetime_years:g} < its {years} "
                                     f"operating years in the case with no replacement")
    return tl


def axis_notes(case: FinanceCase, tl: Timeline) -> list[str]:
    """What whole years do to the typed dates (E5-12): the point the investment is at, and the money
    it is paid in, when the close falls in the start year; and a start after 1 January, which counts a full first year."""
    out = []
    if case.inputs.financial_close.year == tl.cod_year:
        out.append(f"close_in_start_year:{tl.y0}")
        if typed_close_kept(case.inputs, tl):
            out.append(f"investment_money_not_moved:{tl.cod_year}")
        else:
            out.append(f"investment_in_money_of:{tl.y0}")
    if (case.cod.month, case.cod.day) != (1, 1):
        out.append(f"cod_mid_year_counts_full:{case.cod}")
    return out
