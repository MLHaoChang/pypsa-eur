"""
BESS degradation from cycling (DC chain 45).

Equivalent full cycles (EFC) and depth of discharge (DoD) from the dispatch
(`case.StorageYear.cycles`, `.depth_of_discharge`) drive a capacity-fade
model; the fade sets the year the battery's energy part reaches end of life,
which becomes that part's lifetime in the case. The replacement schedule
(`replacements`, `part_lifetimes`), the storage LCOS, the remaining-life value
and the lifecycle cost (`study_chain.lifecycle_cost`) all read that one life,
so the replacement year and cost follow the cycling with no second reader.

Model (generic engineering, the power-law cycle-depth stress form):

    N(d)     = N_ref · (d_ref / d) ** k          cycles to end of life at depth d
    fade_y   = calendar_fade + EoL_fade · EFC_y / N(DoD_y)
    life     = the first operating year t (1-based from the asset's COD) whose
               cumulative fade Σ_{y ≤ t} fade_y reaches EoL_fade

Deeper cycling (larger d) gives a smaller N, more fade a year and a shorter
life; shallower cycling the reverse. The life is a whole number of years by
construction (the year the fade crosses end of life), so the re-buy year and
the annuity agree (`lifecycle_cost` refuses a fractional life with a re-buy).
The effective life is the shorter of that and the part's stated lifetime
(`binding` names which). Years after the last template's cycling repeat it.
Fade is reported, not fed back into the dispatch.

Pure: reads the `FinanceCase`, never a network.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

from services.finance.case import AssetPart, FinanceCase, StorageYear, effective_parts

#: The stated lifetime binds a cycling life longer than this many years: the
#: model is not run past it (no year table beyond a century).
_MAX_YEARS = 100


@dataclass(frozen=True)
class DegradationParams:
    """A cycle-life curve: `cycle_life` equivalent full cycles to end of life
    at depth `reference_dod`, the DoD stress exponent `dod_exponent` (k),
    `calendar_fade` (fraction of capacity a year at rest) and `eol_fade` (the
    fraction lost at end of life: 0.2 = 80 % state of health). `source` says
    where the numbers come from; the ledger shows it beside them."""

    cycle_life: float
    reference_dod: float
    dod_exponent: float
    calendar_fade: float
    eol_fade: float
    source: str

    def __post_init__(self):
        for f, ok in (("cycle_life", self.cycle_life > 0),
                      ("reference_dod", 0 < self.reference_dod <= 1),
                      ("dod_exponent", self.dod_exponent > 0),
                      ("calendar_fade", 0 <= self.calendar_fade < 1),
                      ("eol_fade", 0 < self.eol_fade < 1)):
            v = getattr(self, f)
            if not (math.isfinite(v) and ok):
                raise ValueError(f"degradation {f} {v} is out of range")
        if not self.source:
            raise ValueError("degradation parameters need a source")

    def cycles_to_eol(self, dod: float) -> float:
        """N(d) = N_ref · (d_ref / d) ** k."""
        return self.cycle_life * (self.reference_dod / dod) ** self.dod_exponent

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


#: The default curve: a generic lithium iron phosphate placeholder, not an
#: OEM's warranty. A study replaces it with the supplier's cycle-life curve.
GENERIC_LFP = DegradationParams(
    cycle_life=6000.0,
    reference_dod=0.8,
    dod_exponent=1.5,
    calendar_fade=0.005,
    eol_fade=0.2,
    source=("generic LFP placeholder, not an OEM warranty: power-law cycle-depth "
            "stress N(d) = N_ref·(d_ref/d)^k (Xu et al., 'Modeling of lithium-ion "
            "battery degradation for cell life assessment', IEEE Trans. Smart Grid "
            "9(2), 2018); end of life at 80 % state of health; replace with the "
            "supplier's cycle-life curve"),
)


@dataclass(frozen=True)
class FadeYear:
    """One operating year: its cycling, the fade it adds and the state of
    health at its end (1 = new; resets at a replacement)."""

    year: int
    cycles: float
    depth_of_discharge: float | None
    fade: float
    state_of_health: float


@dataclass(frozen=True)
class BessDegradation:
    """One storage asset's degradation: the part it replaces, the cycling life
    (None: end of life not reached within `_MAX_YEARS`), the stated life, the
    effective one (the shorter) and which binds, the first replacement year
    (the last service year of the first purchase, as `replacements` S5 pays it;
    None inside no horizon is judged here) and the first life's year table."""

    asset: str
    part: str
    params: DegradationParams
    cycling_life_years: int | None
    stated_life_years: float | None
    life_years: float | None
    binding: str                    # "cycling" or "stated"
    first_replacement_year: int | None
    by_year: tuple[FadeYear, ...]

    def to_dict(self) -> dict:
        return {
            "asset": self.asset, "part": self.part,
            "params": self.params.to_dict(),
            "cycling_life_years": self.cycling_life_years,
            "stated_life_years": self.stated_life_years,
            "life_years": self.life_years, "binding": self.binding,
            "first_replacement_year": self.first_replacement_year,
            "by_year": [dataclasses.asdict(y) for y in self.by_year],
        }


def discharge_depths(soc_mwh, e_nom_mwh: float) -> list[float]:
    """The depth of each discharge in a state-of-charge series, as a fraction
    of `e_nom_mwh`: every run of falling steps between two rises is one
    discharge (a flat step neither ends nor adds to it), its depth the energy
    the run took out. A standing loss reads as a shallow discharge."""
    import numpy as np

    if not (math.isfinite(e_nom_mwh) and e_nom_mwh > 0):
        raise ValueError(f"energy capacity {e_nom_mwh} is not > 0")
    d = np.diff(np.asarray(soc_mwh, dtype=float))
    out, run = [], 0.0
    for step in d:
        if step < 0:
            run -= step
        elif step > 0 and run > 0:
            out.append(run / e_nom_mwh)
            run = 0.0
    if run > 0:
        out.append(run / e_nom_mwh)
    return out


def cycling(discharged_mwh: float, soc_mwh, e_nom_mwh: float
            ) -> tuple[float, float | None]:
    """(equivalent full cycles, depth of discharge) of one year: EFC is the
    store-side energy discharged over the year (`discharged_mwh`, annualised
    and weighted as the cash is) over E; DoD the throughput-weighted mean
    depth of the series' discharges (Σd² / Σd), capped at 1. DoD None when the
    series holds no discharge."""
    if not (math.isfinite(discharged_mwh) and discharged_mwh >= 0):
        raise ValueError(f"discharged energy {discharged_mwh} is not a finite number ≥ 0")
    depths = discharge_depths(soc_mwh, e_nom_mwh)
    total = math.fsum(depths)
    dod = min(1.0, math.fsum(x * x for x in depths) / total) if total > 0 else None
    return discharged_mwh / e_nom_mwh, dod


def fade_by_year(params: DegradationParams, cycling: list[tuple[float, float | None]],
                 first_year: int) -> tuple[int | None, tuple[FadeYear, ...]]:
    """(cycling life, the year table up to it) for `cycling`, a list of
    (EFC, DoD) per operating year from `first_year`, the last repeated. A year
    with no cycles adds the calendar fade only."""
    if not cycling:
        raise ValueError("no cycling to degrade")
    out: list[FadeYear] = []
    lost = 0.0
    for t in range(_MAX_YEARS):
        efc, dod = cycling[min(t, len(cycling) - 1)]
        if efc < 0 or not math.isfinite(efc):
            raise ValueError(f"cycles {efc} is not a finite number ≥ 0")
        if efc > 0 and (dod is None or not (0 < dod <= 1)):
            raise ValueError(f"depth of discharge {dod} is not in (0, 1]")
        f = params.calendar_fade + (
            params.eol_fade * efc / params.cycles_to_eol(dod) if efc > 0 else 0.0)
        lost += f
        out.append(FadeYear(first_year + t, efc, dod, f, 1.0 - lost))
        # A tolerance so a hand-exact crossing (0.05 × 4 = 0.2) is not lost to
        # floating point.
        if lost >= params.eol_fade - 1e-12:
            return t + 1, tuple(out)
    return None, tuple(out)


def _part(a) -> AssetPart | None:
    """The part that fades: the `energy` part, else a sole part."""
    parts = effective_parts(a)
    named = [p for p in parts if p.name == "energy"]
    if named:
        return named[0]
    return parts[0] if len(parts) == 1 else None


def _cycling(case: FinanceCase, asset: str, cod_year: int
             ) -> list[tuple[float, float | None]] | None:
    """(EFC, DoD) per operating year from `cod_year` to the last template's
    first year, each year from the template in force; None when a template in
    force has no established cycling for the asset."""
    temps = sorted(case.templates, key=lambda t: t.first_year)
    if not temps:
        return None
    last = max(cod_year, temps[-1].first_year)
    out = []
    for y in range(cod_year, last + 1):
        inforce = [t for t in temps if t.first_year <= y] or temps[:1]
        sy: StorageYear | None = inforce[-1].storage.get(asset)
        if sy is None or sy.cycles is None:
            return None
        out.append((sy.cycles, sy.depth_of_discharge))
    return out


def apply(case: FinanceCase, params: DegradationParams = GENERIC_LFP
          ) -> tuple[FinanceCase, list[str]]:
    """(the case with each cycling storage asset's fading part at its
    effective life, flags). Assets with no cycling in their `StorageYear`s are
    left alone; one whose fading part cannot be told apart is flagged
    `degradation_part_ambiguous:<asset>`. Under `replacement_rule` `fixed` the
    life is reported but not applied (`degradation_not_scheduled:<asset>`):
    the stated entries govern."""
    from services.finance.case import cod_year_of
    from services.finance.replacements import PART_LIFETIMES, replacement_year

    storage = {name for t in case.templates for name, sy in t.storage.items()
               if sy.cycles is not None}
    flags: list[str] = []
    reports: list[BessDegradation] = []
    assets = list(case.assets)
    for i, a in enumerate(assets):
        if a.name not in storage:
            continue
        p = _part(a)
        if p is None:
            flags.append(f"degradation_part_ambiguous:{a.name}")
            continue
        cod = cod_year_of(case, a.name, case.cod.year)
        cycling = _cycling(case, a.name, cod)
        if cycling is None:
            flags.append(f"degradation_not_established:{a.name}")
            continue
        cyc_life, table = fade_by_year(params, cycling, cod)
        stated = p.lifetime_years
        cands = [x for x in (cyc_life, stated) if x is not None]
        life = min(cands) if cands else None
        binding = "cycling" if cyc_life is not None and (stated is None or cyc_life <= stated) \
            else "stated"
        reports.append(BessDegradation(
            a.name, p.name, params, cyc_life, stated, life, binding,
            None if life is None or not math.isfinite(life) else replacement_year(cod, 1, life),
            table[: int(life)] if life is not None and math.isfinite(life) else table))
        if case.inputs.replacement_rule != PART_LIFETIMES:
            flags.append(f"degradation_not_scheduled:{a.name}")
            continue
        if binding == "cycling" and cyc_life != stated:
            parts = tuple(dataclasses.replace(q, lifetime_years=float(cyc_life))
                          if q is p else q for q in effective_parts(a))
            assets[i] = dataclasses.replace(a, parts=parts) if a.parts else \
                dataclasses.replace(a, lifetime_years=float(cyc_life))
    return dataclasses.replace(case, assets=tuple(assets), degradation=tuple(reports)), flags
