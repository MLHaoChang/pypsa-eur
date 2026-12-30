# SPDX-License-Identifier: MIT
"""E5-21: what the ageing of solar and wind costs the investment case.

Each side (the project, and the comparison site) is solved once more with the
ageing units' output lowered and every size fixed, and the difference of the
two cases' lines is what ageing does to each line, party by party. A unit is a
generator with a stated rate above 0 (`FinanceInputs.degradation_by_asset`).

The points solved (`LOSS_POINTS`): for each investment period, shares of the
loss a unit has reached in the last case year that period stands for, from the
unit's own first year (`cod_year_of`, `degradation_factor`). Each line gets one
pair per point from the whole difference Δ_i at that point:
`ageing_base:<point>:<key>` = +Δ_i and `ageing:<point>:<key>` = −Δ_i, the second
counted by its `year_weight`. The pair nets 0 in the template and leaves, in an
operating year, the share of Δ_i that the straight pieces through 0 and the
points give at the energy Σ_u w_u·(1 − f_u(k)) the units have lost by then. w is the energy a unit could give in the period on that side.
Between two points the true cost can bend away from the straight piece.
Only a loss of availability is
modelled: a unit that burns fuel and states a rate loses capacity, not
efficiency. A battery's life stays that of the plan's own solve.
"""

from __future__ import annotations

import copy
import bisect
import dataclasses
import threading
from dataclasses import dataclass

import numpy as np
import pandas as pd

from services.finance.case import (
    DEGRADATION_SOURCE,
    FinanceCase,
    TemplateLine,
    cod_year_of,
)
from services.finance.cashflow import degradation_factor

#: The shares of each period's last-year loss that are solved, rising to 1. More
#: points read the cost closer, one solve a side each.
LOSS_POINTS = (0.5, 1.0)
#: Money differences below this (case money per year) are solver noise.
_TOL = 1e-4
#: The solver-config fields that set a yearly target an aged site may miss.
_TARGETS = (
    "min_renewable_fraction",
    "min_cfe_share",
    "co2_limit_t_per_yr",
    "import_energy_cap_mwh_per_year",
    "ens_cap_permyriad",
)


class AgeingRefused(Exception):
    """The effect of ageing cannot be established; `reason` says why."""

    def __init__(self, reason: str, *, solves: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.solves = solves


@dataclass(frozen=True)
class Aged:
    network: object
    lost_load: dict | None
    solves: int = 0  # the LPs this call ran (0: cached)


def ageing_units(n, fin) -> list[str]:
    """The generators of `n` with a stated rate above 0."""

    def ages(spec) -> bool:
        return any(float(v) > 0.0 for v in (spec if isinstance(spec, list) else [spec]))

    return sorted(
        g
        for g, spec in (getattr(fin, "degradation_by_asset", None) or {}).items()
        if g in n.generators.index and spec is not None and ages(spec)
    )


def unit_losses(case: FinanceCase, unit: str, years: np.ndarray) -> np.ndarray:
    """What `unit` has lost of its output in each calendar year of `years`, from
    its own first year (`cod_year_of`, `degradation_factor`)."""
    k = np.maximum(years - cod_year_of(case, unit, case.cod.year) + 1, 0)
    spec = case.inputs.degradation_by_asset[unit]
    return np.where(k > 0, 1.0 - degradation_factor(spec, k), 0.0)


def period_losses(
    case: FinanceCase, units: list[str], years: list[int]
) -> list[dict[str, float]]:
    """Per investment period (`years`: their first years, in order), each unit's
    loss in the last case year the period stands for."""
    last = [y - 1 for y in years[1:]] + [case.cod.year + case.inputs.analysis_years - 1]
    return [
        {u: float(unit_losses(case, u, np.array([end]))[0]) for u in units}
        for end in last
    ]


def loss_points(losses: list[dict[str, float]]) -> list[list[dict[str, float]]]:
    """Per `LOSS_POINTS` share, the losses per period that solve is run at."""
    return [
        [{u: share * v for u, v in period.items()} for period in losses]
        for share in LOSS_POINTS
    ]


def _periods(n) -> list:
    """One boolean snapshot mask per investment period, in order."""
    if isinstance(n.snapshots, pd.MultiIndex):
        level = n.snapshots.get_level_values(0)
        return [np.asarray(level == p) for p in sorted(set(level))]
    return [np.ones(len(n.snapshots), dtype=bool)]


def available(n, units: list[str]) -> list[dict[str, float]]:
    """Per period, the energy each unit of the solved `n` could give."""
    if not units:
        return []
    pu = n.get_switchable_as_dense("Generator", "p_max_pu")[units]
    size = n.generators.p_nom_opt.reindex(units).fillna(0.0)
    weight = n.snapshot_weightings.generators
    return [
        {u: float((pu.loc[m, u] * weight[m]).sum() * size[u]) for u in units}
        for m in _periods(n)
    ]


def aged_network(n, points: list[dict[str, float]]):
    """A copy of the solved `n` with every size fixed and each unit's
    availability, minimum and fixed output scaled per period by 1 − its loss."""
    from services.results.baseline import _FRAMES, BaselinePlan, baseline_network

    fixed = []
    for comp, (frame, col) in _FRAMES.items():
        df = getattr(n, frame)
        if f"{col}_extendable" in df.columns:
            fixed += [
                (comp, name, float(df.at[name, f"{col}_opt"]))
                for name in df.index[df[f"{col}_extendable"].astype(bool)]
            ]
    aged = baseline_network(
        n, BaselinePlan(removed=(), kept=(), flags=(), fixed=tuple(fixed))
    )
    units = sorted({u for point in points for u in point})
    for attr in ("p_max_pu", "p_min_pu", "p_set"):
        dense = aged.get_switchable_as_dense("Generator", attr)
        for u in units:
            if u not in dense.columns or dense[u].isna().all() or (dense[u] == 0).all():
                continue
            series = dense[u].astype(float).copy()
            for mask, point in zip(_periods(aged), points):
                series[mask] *= 1.0 - point.get(u, 0.0)
            aged.generators_t[attr][u] = series
    return aged


def _restore_flags(aged, original) -> None:
    """The extendable flags and sizes of `original` back on the solved `aged`
    (its `*_opt` kept): the case reads what was built from them."""
    from services.results.baseline import _FRAMES

    for frame, col in _FRAMES.values():
        src, dst = getattr(original, frame), getattr(aged, frame)
        for c in (f"{col}_extendable", col, f"{col}_min", f"{col}_max"):
            if c in src.columns:
                dst.loc[src.index, c] = src[c]


def _targets(n, cfg) -> str:
    named = [t for t in _TARGETS if getattr(cfg, t, None)]
    named += [str(g) for g in getattr(n, "global_constraints", pd.DataFrame()).index]
    return ",".join(named)


_CACHE: dict[str, Aged] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 8


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _island_settings(storage) -> dict | None:
    """The project's island sidecar, read as its solve reads it."""
    from services.pypsa_service import PyPSAService
    from services.solver import island as rows

    ctx = PyPSAService.build_context()
    ctx.storage_dir = storage
    with PyPSAService.solving_context(ctx):
        return rows.load_project_island()


def solve_aged(
    n, cfg, points, storage, *, solve=None, allow_solve: bool = True
) -> Aged:
    """The solved `n` solved again with the units aged by `points`, under the
    same rules (`cfg`, the project's `storage` folder). `AgeingRefused` when it
    does not solve, drops the island rule, or no solve is allowed."""
    from services.results import baseline as B

    aged = aged_network(n, points)
    from services.solver import island as rows
    from services.solver import stopped_solves

    try:
        settings = (
            _island_settings(storage)
            if getattr(cfg, "island_constraints", False)
            else None
        )
    except (rows.IslandRefusal, ValueError) as exc:
        raise AgeingRefused("island_settings_unreadable") from exc
    # A reloaded project has lost the solve's note that it skipped the rule; the
    # extendable flags say the same, so a dispatch-only plan is not ruled here.
    ruled = (
        getattr(cfg, "island_constraints", False)
        and not (getattr(n, "_island_facts", None) or {}).get("skipped")
        and not (settings is not None and rows.dispatch_only(n, settings))
    )
    # The points too: the digest reads the solved frames, which a copy of `n`
    # carries over unchanged, so another rate would hit the old solve.
    key = B._key(
        aged,
        cfg,
        B.BaselinePlan(removed=(), kept=(), flags=()),
        B._island_sidecar(storage),
        supplies=[sorted(p.items()) for p in points],
    )
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is not None:
        return dataclasses.replace(hit, solves=0)
    if not allow_solve:
        raise AgeingRefused("no_solve_left_in_run_budget")
    # Every size is fixed there, so the solve would read itself as dispatch-only
    # and add no rows: hold it to the settings.
    if ruled and settings is not None:
        setattr(aged, rows.HELD_ATTR, settings)
    sink, status, condition = B.solve_isolated(aged, copy.copy(cfg), storage, solve)
    if status not in ("ok", "optimal"):
        targets = _targets(n, cfg)
        raise AgeingRefused(
            f"aged_solve_failed:{condition or status}"
            + (f":targets={targets}" if targets else ""),
            solves=1,
        )
    if stop := stopped_solves.stopped(aged, condition):
        raise AgeingRefused(f"aged_solve_stopped:{stop}", solves=1)
    skipped = (getattr(aged, "_island_facts", None) or {}).get("skipped")
    if ruled and skipped:
        raise AgeingRefused(f"island_rule_dropped:{skipped}", solves=1)
    _restore_flags(aged, n)
    got = Aged(network=aged, lost_load=sink.get("last_lost_load"))
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = got
    return dataclasses.replace(got, solves=1)


def unserved_mwh(n, lost_load) -> float:
    """The unserved energy of a solve's capture, weighted by snapshot hours."""
    from services.adequacy.solve_basis import _shed

    frame = _shed(n, lost_load)
    if frame is None:
        return 0.0
    return float(
        frame.sum(axis=1).to_numpy() @ n.snapshot_weightings.objective.to_numpy()
    )


# ── the lines ────────────────────────────────────────────────────────────────


def _money(ln: TemplateLine) -> dict:
    return dict(
        amount=ln.amount,
        legs=None if ln.price_qty_mwh is None else ln.price * ln.price_qty_mwh,
        years=dict(ln.amount_by_year),
    )


def _difference(
    before: TemplateLine | None, after: TemplateLine | None
) -> TemplateLine | None:
    """The line `after − before` (a missing line is 0), or None when there is
    none. Keeps every field that steers the money over the years."""
    ref = after if after is not None else before
    if before is not None and before.amount is None:
        return None  # the case is already not established on this line
    if after is not None and after.amount is None:
        raise AgeingRefused(f"line_not_established:{ref.key}")
    a = _money(after) if after is not None else dict(amount=0.0, legs=None, years={})
    b = _money(before) if before is not None else dict(amount=0.0, legs=None, years={})
    amount = a["amount"] - b["amount"]
    years = tuple(
        (y, a["years"].get(y, 0.0) - b["years"].get(y, 0.0))
        for y in sorted({*a["years"], *b["years"]})
    )
    qty = None
    if ref.price_qty_mwh is not None and ref.price:
        qty = ((a["legs"] or 0.0) - (b["legs"] or 0.0)) / ref.price
    if (
        abs(amount) <= _TOL
        and all(abs(v) <= _TOL for _y, v in years)
        and (qty is None or abs(qty * ref.price) <= _TOL)
    ):
        return None
    return dataclasses.replace(
        ref, amount=amount, amount_by_year=years, price_qty_mwh=qty, battery=()
    )


def _weights_at(xs: np.ndarray, x: np.ndarray, j: int) -> np.ndarray:
    """What the point `j` of `xs` counts for at each of `x`, read on the straight
    pieces between the points (the last one carried on beyond it)."""
    value = np.zeros(len(xs))
    value[j] = 1.0
    seg = np.clip(np.searchsorted(xs, x, side="right") - 1, 0, len(xs) - 2)
    t = (x - xs[seg]) / (xs[seg + 1] - xs[seg])
    return (1.0 - t) * value[seg] + t * value[seg + 1]


def _aged_lines(
    t0,
    ref,
    others: list,
    units: list[str],
    points: list[dict[str, float]],
    weights: dict[str, float],
    lost: dict[str, np.ndarray],
    case_years: np.ndarray,
) -> list[TemplateLine]:
    """`t0`'s lines, plus for each loss point the change from `ref` to the
    template solved at it, counted in each year for as much as that year's lost
    energy sits at the point. The number of lines does not grow with the units."""
    plain = [
        dataclasses.replace(ln, degrades_with=None) if ln.degrades_with in units else ln
        for ln in t0.lines
    ]
    # Lost energy, summed over the units: at each point, and in each case year.
    xs, at = [0.0], []
    for j, point in enumerate(points):
        total = sum(weights.get(u, 0.0) * h for u, h in point.items())
        if total > xs[-1]:
            xs.append(total)
            at.append(j)
    if not at:
        return plain
    x = sum(weights.get(u, 0.0) * lost[u] for u in units)
    before = {ln.key: ln for ln in ref.lines}
    after = [{ln.key: ln for ln in others[j].lines} for j in at]
    for key in dict.fromkeys([*before, *(k for lines in after for k in lines)]):
        # A penalty price on unserved load is not money (finance): its MWh is flagged instead.
        if key == "counterfactual:shed_at_voll":
            continue
        for node, (j, lines) in enumerate(zip(at, after), start=1):
            diff = _difference(before.get(key), lines.get(key))
            if diff is None:
                continue
            share = _weights_at(np.array(xs), x, node)
            common = dict(
                source=DEGRADATION_SOURCE, source_id=str(j + 1), degrades_with=None
            )
            # A pair that nets 0 for anything that adds up a template's amounts;
            # year by year it leaves `share` of the difference.
            plain += [
                dataclasses.replace(
                    diff.scaled(-1.0),
                    key=f"ageing:{j + 1}:{diff.key}",
                    year_weight=tuple(
                        (int(y), 1.0 - float(v)) for y, v in zip(case_years, share)
                    ),
                    **common,
                ),
                dataclasses.replace(
                    diff, key=f"ageing_base:{j + 1}:{diff.key}", **common
                ),
            ]
    return plain


def with_ageing(
    case: FinanceCase,
    aged: list[FinanceCase],
    units: list[str],
    points: list[list[dict[str, float]]],
    weights: list[dict[str, float]],
    cf_weights: list[dict[str, float]],
    years: list[int],
) -> FinanceCase:
    """`case` with every unit's ageing effect, from the lines of the `aged`
    cases (one per loss point, in `points`' order)."""
    case_years = np.arange(case.cod.year, case.cod.year + case.inputs.analysis_years)
    lost = {u: unit_losses(case, u, case_years) for u in units}

    def sides(templates, others, w):
        # A period can be more than one template (a listed CO2 price year splits it).
        if any(len(templates) != len(o) for o in others):
            raise AgeingRefused("aged_case_periods_differ")
        out = []
        for index, t0 in enumerate(templates):
            solved = [o[index] for o in others]
            if any(t0.first_year != t.first_year for t in solved):
                raise AgeingRefused("aged_case_periods_differ")
            i = max(bisect.bisect_right(years, t0.first_year) - 1, 0)
            lines = _aged_lines(
                t0,
                t0,
                solved,
                units,
                [p[i] for p in points],
                w[i],
                lost,
                case_years,
            )
            out.append(dataclasses.replace(t0, lines=tuple(lines)))
        return tuple(out)

    return dataclasses.replace(
        case,
        templates=sides(case.templates, [a.templates for a in aged], weights),
        counterfactual=sides(
            case.counterfactual, [a.counterfactual for a in aged], cf_weights
        ),
    )


def not_established(case: FinanceCase, units: list[str], reason: str) -> FinanceCase:
    """`case` with the effect of ageing stated as unknown (never 0): a line with
    no amount in every template, so no figure that would need it is shown."""

    def mark(t):
        line = TemplateLine(
            key=f"ageing_not_established:{reason}",
            stream="other",
            amount=None,
            esc_class="opex",
            source=DEGRADATION_SOURCE,
            source_id=reason,
            money_year=t.money_year,
        )
        kept = tuple(
            dataclasses.replace(ln, degrades_with=None)
            if ln.degrades_with in units
            else ln
            for ln in t.lines
        )
        return dataclasses.replace(t, lines=kept + (line,))

    return dataclasses.replace(
        case,
        templates=tuple(mark(t) for t in case.templates),
        flags=tuple(dict.fromkeys(case.flags + (f"ageing_not_established:{reason}",))),
    )
