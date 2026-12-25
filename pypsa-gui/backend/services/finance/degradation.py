"""
BESS degradation from cycling (DC chain 45).

The dispatch's state of charge is rainflow-counted (ASTM E1049, three-point
method) into cycles by depth; Miner's rule sums their damage into a yearly
capacity fade; the fade sets the year the battery's energy part reaches end of
life, which becomes that part's lifetime in the case. The replacement schedule
(`replacements`, `part_lifetimes`), the storage LCOS, the remaining-life value
and the lifecycle cost (`study_chain.lifecycle_cost`) all read that one life,
so the replacement year and cost follow the cycling with no second reader.

Model (generic engineering: a power-law cycle-depth stress and Miner's rule):

    N(d)        = N_ref · (d_ref / d) ** k     cycles to end of life at depth d
    cycle_fade  = EoL_fade · Σ_i n_i / N(d_i)  = EoL_fade · Σ_i n_i (d_i/d_ref)^k / N_ref
    fade_y      = calendar_fade + cycle_fade_y               (additive)
    life        = the first operating year t (1-based from the asset's COD)
                  whose cumulative fade Σ_{y ≤ t} fade_y reaches (≥) EoL_fade

Damage is summed per counted cycle, never taken at a mean depth: with k > 1,
d^k is convex, so a mean depth would understate it. The throughput-weighted
mean depth (Σ n d² / Σ n d) is a display figure only. Deeper cycling gives a
smaller N, more fade a year and a shorter life; shallower the reverse.

The life is a whole number of years by construction (the year the fade
reaches end of life, never rounded up), so the re-buy year and the annuity
agree. The effective life is the shorter of that and the part's stated
lifetime (`binding`: "degradation", the fade model's life, calendar fade
included, or "stated"), so degradation only ever shortens a life. A sunk
part (overnight cost 0, an existing battery) keeps its life: its end of life
is reported, its re-buy is not costed and the ledger discloses that.
Years after the last template's first year repeat its cycling
(`cycling_repeats_from`). The fade is not fed back into the dispatch: later
years' energy is optimistic, disclosed as ignored (`IGNORED`; issue 57).
This fade also sets what the battery can still move in each year
(`capacity_by_year`, E5-23): everything it changes in the owner's
cash (`services.results.battery_fade`) and the LCOS throughput follow it. A stated yearly rate above 0
(`FinanceInputs.degradation_by_asset`) replaces the curve there; a stated 0 leaves
the curve in force, and a stated list of zeros says that no capacity is lost.

Pure: reads the `FinanceCase` and plain series, never a network.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from services.finance.case import (
    AssetPart,
    FinanceCase,
    StorageYear,
    cod_year_of,
    effective_parts,
)

#: The cycling model is not run past this many years: a life longer than it
#: is "not reached" and the stated life binds.
_MAX_YEARS = 100

#: What the degradation model leaves out, for the ledger's "disclosed as
#: ignored" rows.
IGNORED = (
    "capacity fade scales everything the battery changes in the site's cash, on "
    "the same schedule: its dispatch is not chosen again for the capacity left",
)
#: The disclosure an existing (zero-cost) battery adds.
SUNK_IGNORED = (
    "an existing battery's re-buy at its end of life is not costed (it is in "
    "the case at zero cost)"
)


@dataclass(frozen=True)
class DegradationParams:
    """A cycle-life curve: `cycle_life` cycles to end of life at depth
    `reference_dod`, the depth stress exponent `dod_exponent` (k),
    `calendar_fade` (fraction of capacity lost a year at rest) and `eol_fade`
    (the fraction lost at end of life: 0.2 = 80 % state of health). `source`
    says where the numbers come from and `assumed` that they are not the
    project's supplier data; the ledger shows both beside them."""

    cycle_life: float
    reference_dod: float
    dod_exponent: float
    calendar_fade: float
    eol_fade: float
    source: str
    assumed: bool = True

    def __post_init__(self):
        for f, lo, hi, lo_in, hi_in in (
            ("cycle_life", 0, math.inf, False, False),
            ("reference_dod", 0, 1, False, True),
            ("dod_exponent", 0, math.inf, False, False),
            ("calendar_fade", 0, 1, True, False),
            ("eol_fade", 0, 1, False, False),
        ):
            v = getattr(self, f)
            ok = (
                isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isfinite(v)
                and (v >= lo if lo_in else v > lo)
                and (v <= hi if hi_in else v < hi)
            )
            if not ok:
                raise ValueError(f"degradation {f} {v} is out of range")
        if not self.source:
            raise ValueError("degradation parameters need a source")

    def damage(self, depth: float) -> float:
        """One cycle's share of the life at `depth`: 1 / N(d) = (d/d_ref)^k / N_ref."""
        return (depth / self.reference_dod) ** self.dod_exponent / self.cycle_life

    def to_dict(self) -> dict:
        return {
            **dataclasses.asdict(self),
            "status": "assumed" if self.assumed else "stated",
        }


#: The default curve: a generic lithium iron phosphate placeholder, not a
#: supplier's warranty curve; a study replaces it with the supplier's.
GENERIC_LFP = DegradationParams(
    cycle_life=6000.0,
    reference_dod=0.8,
    dod_exponent=1.5,
    calendar_fade=0.005,
    eol_fade=0.2,
    source=(
        "assumed generic LFP placeholder: power-law cycle-depth stress "
        "N(d) = N_ref·(d_ref/d)^k with Miner's rule (Xu et al., 'Modeling of "
        "lithium-ion battery degradation for cell life assessment', IEEE Trans. "
        "Smart Grid 9(2), 2018); end of life at 80 % state of health; replace "
        "with the supplier's cycle-life curve"
    ),
)


# ── counting ────────────────────────────────────────────────────────────────


def reversals(series: Iterable[float]) -> list[float]:
    """The series' turning points (its first and last points included): flat
    steps and points inside a monotonic run are dropped."""
    out: list[float] = []
    for x in series:
        x = float(x)
        if not math.isfinite(x):
            raise ValueError(f"series value {x} is not finite")
        if out and x == out[-1]:
            continue
        if len(out) >= 2 and (out[-1] - out[-2]) * (x - out[-1]) > 0:
            out[-1] = x  # the run continues
        else:
            out.append(x)
    return out


def rainflow(series: Iterable[float]) -> list[tuple[float, float]]:
    """(range, count) of each cycle in `series` by the ASTM E1049-85 (2017)
    three-point rainflow method (§5.4.4): a full cycle counts 1.0, a half
    cycle 0.5, in the order counted. The residue's ranges are half cycles."""
    out: list[tuple[float, float]] = []
    stack: list[float] = []
    for p in reversals(series):
        stack.append(p)
        while len(stack) >= 3:
            x = abs(stack[-1] - stack[-2])
            y = abs(stack[-2] - stack[-3])
            if x < y:
                break
            if len(stack) == 3:  # Y holds the starting point: a half cycle
                out.append((y, 0.5))
                stack.pop(0)
            else:  # a full cycle; drop Y's two points
                out.append((y, 1.0))
                del stack[-3:-1]
    out += [(abs(b - a), 0.5) for a, b in zip(stack, stack[1:])]
    return out


def cycle_counts(
    soc_mwh: Sequence[float], e_nom_mwh: float, scale: float = 1.0
) -> tuple[tuple[float, float], ...]:
    """(depth, cycles) of the state of charge's rainflow cycles, depth as a
    fraction of `e_nom_mwh`, each count × `scale` (the hours the series
    represents over the hours it spans: representative days, sub-hourly
    steps); equal depths merged, by depth."""
    if not (math.isfinite(e_nom_mwh) and e_nom_mwh > 0):
        raise ValueError(f"energy capacity {e_nom_mwh} is not > 0")
    if not (math.isfinite(scale) and scale > 0):
        raise ValueError(f"cycle scale {scale} is not > 0")
    merged: dict[float, float] = {}
    for rng, n in rainflow(soc_mwh):
        if rng > 0:
            d = rng / e_nom_mwh
            merged[d] = merged.get(d, 0.0) + n * scale
    return tuple(sorted(merged.items()))


def mean_depth(counts: Iterable[tuple[float, float]]) -> float | None:
    """The throughput-weighted mean depth Σ n d² / Σ n d (display only); None
    without cycles."""
    counts = list(counts)
    through = math.fsum(n * d for d, n in counts)
    if through <= 0:
        return None
    return math.fsum(n * d * d for d, n in counts) / through


def cycle_fade(
    params: DegradationParams, counts: Iterable[tuple[float, float]]
) -> float:
    """Miner's sum of one year's cycles as capacity lost: EoL_fade · Σ n / N(d)."""
    return params.eol_fade * math.fsum(n * params.damage(d) for d, n in counts)


# ── the year table ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FadeYear:
    """One operating year: its equivalent full cycles and mean depth (display),
    the fade its cycles and the calendar add, and the state of health at its
    end (1 = new)."""

    year: int
    cycles: float
    depth_of_discharge: float | None
    cycle_fade: float
    calendar_fade: float
    fade: float
    state_of_health: float


def fade_by_year(
    params: DegradationParams, years: Sequence[StorageYear], first_year: int
) -> tuple[int | None, tuple[FadeYear, ...]]:
    """(cycling life, the year table up to it) for `years`, one `StorageYear`
    per operating year from `first_year`, the last repeated. The life is None
    when the fade does not reach end of life within `_MAX_YEARS`."""
    if not years:
        raise ValueError("no cycling to degrade")
    out: list[FadeYear] = []
    fades: list[float] = []
    for t in range(_MAX_YEARS):
        sy = years[min(t, len(years) - 1)]
        cf = cycle_fade(params, sy.cycle_counts)
        f = params.calendar_fade + cf
        fades.append(f)
        lost = math.fsum(fades)
        out.append(
            FadeYear(
                first_year + t,
                sy.cycles or 0.0,
                sy.depth_of_discharge,
                cf,
                params.calendar_fade,
                f,
                1.0 - lost,
            )
        )
        if lost >= params.eol_fade:
            return t + 1, tuple(out)
    return None, tuple(out)


@dataclass(frozen=True)
class BessDegradation:
    """One storage asset's degradation: the part that fades, the cycling life
    (None: end of life not reached within `_MAX_YEARS`), the stated life, the
    effective one (the shorter) and which binds, the first replacement year
    (the last service year of the first purchase, as `replacements` S5 pays
    it), the first year whose cycling repeats the last template's (None: no
    year does) and the first life's year table."""

    asset: str
    part: str
    params: DegradationParams
    cycling_life_years: int | None
    stated_life_years: float | None
    life_years: float | None
    binding: str  # "degradation" or "stated"
    first_replacement_year: int | None
    cycling_repeats_from: int | None
    by_year: tuple[FadeYear, ...]
    #: Why the life is reported but not applied: "fixed" (`replacement_rule`
    #: `fixed`: the stated entries are what the case pays) or "sunk" (the part
    #: costs 0: an existing battery whose re-buy is not costed); None = applied.
    not_scheduled: str | None = None

    @property
    def scheduled(self) -> bool:
        return self.not_scheduled is None

    def to_dict(self) -> dict:
        return {
            "asset": self.asset,
            "part": self.part,
            "params": self.params.to_dict(),
            "cycling_life_years": self.cycling_life_years,
            "stated_life_years": self.stated_life_years,
            "life_years": self.life_years,
            "binding": self.binding,
            "first_replacement_year": self.first_replacement_year,
            "cycling_repeats_from": self.cycling_repeats_from,
            "by_year": [dataclasses.asdict(y) for y in self.by_year],
            "scheduled": self.scheduled,
            "not_scheduled": self.not_scheduled,
            "ignored": list(IGNORED)
            + ([SUNK_IGNORED] if self.not_scheduled == "sunk" else []),
        }


def _part(a) -> AssetPart | None:
    """The part that fades: the `energy` part, else a sole part."""
    parts = effective_parts(a)
    named = [p for p in parts if p.name == "energy"]
    if named:
        return named[0]
    return parts[0] if len(parts) == 1 else None


def _years(case: FinanceCase, asset: str, cod_year: int) -> list[StorageYear] | None:
    """The asset's `StorageYear` per operating year from `cod_year` to the last
    template's first year, each from the template in force; None when one of
    them has no established cycling."""
    temps = sorted(case.templates, key=lambda t: t.first_year)
    out = []
    for y in range(cod_year, max(cod_year, temps[-1].first_year) + 1):
        inforce = [t for t in temps if t.first_year <= y] or temps[:1]
        sy = inforce[-1].storage.get(asset)
        if sy is None or sy.cycles is None:
            return None
        out.append(sy)
    return out


def states_a_rate(spec) -> bool:
    """Whether a stated yearly rate replaces the fade curve: a rate above 0, or a list of yearly
    steps, whose zeros say that no capacity is lost. A plain 0 leaves the curve in force."""
    return isinstance(spec, list) or (spec is not None and float(spec) > 0.0)


def capacity_by_year(case: FinanceCase, tl, asset: str):
    """The share of its first capacity that storage `asset` has left, on the case's axis: per
    operating year the mean of its start and its end, by the fade curve, or by a stated rate as
    `cashflow.degradation_factor` reads one. It is full again in the year after the schedule buys
    new cells (`replacements.schedule`), and only then: cells nobody replaces go on fading, to 0 at
    the least. None: no rate is stated and the curve does not reach the asset."""
    import numpy as np

    from services.finance.cashflow import degradation_factor
    from services.finance.replacements import schedule

    spec = case.inputs.degradation_by_asset.get(asset)
    a = next((x for x in case.assets if x.name == asset), None)
    report = next((r for r in case.degradation if r.asset == asset), None)
    if a is None or (spec is None and report is None):
        return None
    cod = cod_year_of(case, asset, tl.cod_year)
    part = _part(a)
    bought = sorted(
        x.year + 1
        for x in schedule(case, tl)
        if x.asset == asset and (x.part is None or part is None or x.part == part.name)
    )
    since = np.array(
        [max([y for y in bought if y <= t], default=cod) for t in tl.years], dtype=int
    )
    k = np.where(tl.years >= cod, tl.years - since + 1, 0)
    if report is None or states_a_rate(spec):
        return degradation_factor(0.0 if spec is None else spec, k)
    years = _years(case, asset, cod)
    fades = [
        report.params.calendar_fade + cycle_fade(report.params, y.cycle_counts)
        for y in years
    ]
    out, lost = np.zeros(tl.n), 0.0
    for i, t in enumerate(tl.years):
        if not k[i]:
            continue
        fade = fades[min(int(t) - cod, len(fades) - 1)]
        lost = fade if k[i] == 1 else lost + fade
        out[i] = max(0.0, 1.0 - lost + fade / 2.0)
    return out


def apply(
    case: FinanceCase, params: DegradationParams = GENERIC_LFP
) -> tuple[FinanceCase, list[str]]:
    """(the case with each cycling storage asset's fading part at its
    effective life, flags). A case with no cycling (`StorageYear.cycles` None
    everywhere: a hand or SAM case) is returned as it is. Flags:
    `degradation_part_ambiguous:<asset>` (no `energy` part and several
    parts), `degradation_sunk_part:<asset>` (the fading part costs 0: an
    existing battery the owner does not re-buy),
    `degradation_not_established:<asset>` (a year in force has no
    cycling) and, under `replacement_rule` `fixed`, where the life is reported
    but not applied, `degradation_not_scheduled:<asset>` (the stated entries
    govern)."""
    from services.finance.replacements import PART_LIFETIMES, replacement_year

    storage = {
        name
        for t in case.templates
        for name, sy in t.storage.items()
        if sy.cycles is not None
    }
    if not storage:
        return case, []
    flags: list[str] = []
    reports: list[BessDegradation] = []
    assets = list(case.assets)
    last_first = max(t.first_year for t in case.templates)
    for i, a in enumerate(assets):
        if a.name not in storage:
            continue
        p = _part(a)
        if p is None:
            flags.append(f"degradation_part_ambiguous:{a.name}")
            continue
        cod = cod_year_of(case, a.name, case.cod.year)
        years = _years(case, a.name, cod)
        if years is None:
            flags.append(f"degradation_not_established:{a.name}")
            continue
        if case.inputs.degradation_by_asset.get(a.name) == 0:
            flags.append(f"battery_fade_curve_over_zero:{a.name}")
        cyc_life, table = fade_by_year(params, years, cod)
        stated = p.lifetime_years
        if cyc_life is not None and (stated is None or cyc_life <= stated):
            life, binding = float(cyc_life), "degradation"
        else:
            life, binding = stated, "stated"
        shown = (
            table[: int(life)] if life is not None and math.isfinite(life) else table
        )
        repeats = max(cod, last_first) + 1
        if p.overnight_cost == 0:
            # A sunk (existing) battery: the owner buys no replacement, so the
            # case books none (a free "re-buy" would mislead); its end of life
            # is still reported, with the uncosted re-buy disclosed.
            not_scheduled = "sunk"
        elif case.inputs.replacement_rule != PART_LIFETIMES:
            not_scheduled = "fixed"
        else:
            not_scheduled = None
        reports.append(
            BessDegradation(
                a.name,
                p.name,
                params,
                cyc_life,
                stated,
                life,
                binding,
                replacement_year(cod, 1, life)
                if life is not None and math.isfinite(life)
                else None,
                repeats if shown and shown[-1].year >= repeats else None,
                shown,
                not_scheduled,
            )
        )
        if not_scheduled == "sunk":
            flags.append(f"degradation_sunk_part:{a.name}")
            continue
        if not_scheduled == "fixed":
            flags.append(f"degradation_not_scheduled:{a.name}")
            continue
        if binding == "degradation" and life != stated:
            parts = tuple(
                dataclasses.replace(q, lifetime_years=life) if q is p else q
                for q in effective_parts(a)
            )
            assets[i] = (
                dataclasses.replace(a, parts=parts)
                if a.parts
                else dataclasses.replace(a, lifetime_years=life)
            )
    return dataclasses.replace(
        case, assets=tuple(assets), degradation=tuple(reports)
    ), flags
