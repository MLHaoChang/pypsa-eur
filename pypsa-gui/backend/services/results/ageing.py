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

A yearly target (`_TARGETS`, a CO2 cap among the global constraints) the aged
side cannot meet, or keeps only by leaving more load unserved than at full output
(`solve_sides`): both sides are then solved without their targets, aged and at full
output, and its effect is the difference of those two, so that missing the target
never reads as a saving. Each target missed is named.
"""

from __future__ import annotations

import copy
import bisect
import dataclasses
import hashlib
import json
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
    # A stage's build limit would open a second build on top of the fixed size.
    aged.meta = {**aged.meta, "vintage_bounds": {}}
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
    """The extendable flags and sizes of `original`, and what its stages built,
    back on the solved `aged` (its `*_opt` kept): the case reads what was built
    from them."""
    from services.results.baseline import _FRAMES

    for frame, col in _FRAMES.values():
        src, dst = getattr(original, frame), getattr(aged, frame)
        for c in (f"{col}_extendable", col, f"{col}_min", f"{col}_max"):
            if c in src.columns:
                dst.loc[src.index, c] = src[c]
    # What each stage built, which the solve on fixed sizes cleared.
    if built := original.meta.get("vintage_results"):
        aged.meta["vintage_results"] = copy.deepcopy(built)


#: A limit of 0 is a limit; a share or a permyriad of 0 is off.
_ZERO_IS_A_LIMIT = ("co2_limit_t_per_yr", "import_energy_cap_mwh_per_year")


def _set_targets(cfg) -> list[str]:
    return [
        t
        for t in _TARGETS
        if (v := getattr(cfg, t, None)) is not None and (v or t in _ZERO_IS_A_LIMIT)
    ]


def _targets(n, cfg) -> str:
    named = _set_targets(cfg)
    named += [str(g) for g in getattr(n, "global_constraints", pd.DataFrame()).index]
    return ",".join(named)


def _caps(n) -> list[str]:
    """The global constraints that are yearly emission limits."""
    rows = getattr(n, "global_constraints", None)
    if rows is None or rows.empty:
        return []
    return [str(g) for g in rows.index[rows["type"] == "primary_energy"]]


def without_targets(n, cfg):
    """`(network, config)` as `n` and `cfg` with every yearly target left out, or
    None when there is none to leave out."""
    from services.workflow_tools import _network_copy

    named, caps = _set_targets(cfg), _caps(n)
    if not named and not caps:
        return None
    conf = copy.copy(cfg)
    for name in named:
        setattr(conf, name, None)
    if "ens_cap_permyriad" in named:
        conf.ens_zone_cap_multiple = None
    if not caps:
        return n, conf
    free = _network_copy(n)
    free.remove("GlobalConstraint", caps)
    if facts := getattr(n, "_island_facts", None):
        free._island_facts = facts
    return free, conf


def _by_period(n) -> list:
    """`(period, snapshot mask, share of a year its snapshots stand for)`."""
    w = n.snapshot_weightings.generators
    if isinstance(n.snapshots, pd.MultiIndex):
        periods = sorted(set(n.snapshots.get_level_values(0)))
    else:
        periods = [None]
    return [(p, m, float(w[m].sum()) / 8760.0) for p, m in zip(periods, _periods(n))]


def _fraction_reached(n, cfg, lost_load) -> float | None:
    from services.solver.renewable_fraction import renewable_fraction_result

    got = renewable_fraction_result(
        n, {"lost_load_t": (lost_load or {}).get("lost_load_t")}, None
    )
    seen = [p["fraction"] for p in got["per_period"] if p["fraction"] is not None]
    return min(seen) if seen else got["fraction"]


def _cfe_reached(n, cfg, lost_load) -> float | None:
    from services.results.cfe_score import compute_cfe_score

    got = compute_cfe_score(n, cfg)
    seen = [p["score"] for p in (got or {}).get("per_period", {}).values()]
    seen = [v for v in seen if v is not None]
    return min(seen) if seen else None


def _co2_reached(n, cfg, lost_load) -> float | None:
    """The most t CO2 a year of any period, counted as the goal's row counts it."""
    from services.co2_override import has_override
    from services.solver import co2_cap

    p = n.generators_t.p
    fuel = n.generators.carrier.map(n.carriers.get("co2_emissions", pd.Series()))
    eff = n.get_switchable_as_dense("Generator", "efficiency")
    out = []
    for period, mask, year in _by_period(n):
        if not co2_cap._multi(n, cfg):
            period = None
        sns = n.snapshots[mask]
        total = 0.0
        for g in p.columns:
            if has_override(n, g):
                coef = co2_cap.target_coefficients(n, g, period, sns)
                years = 1.0 if period is None else co2_cap._years(n, period)
                total += float(coef @ p[g].loc[sns]) / years / year
            elif (t := fuel.get(g)) and not pd.isna(t):
                w = n.snapshot_weightings.generators.loc[sns]
                total += float((w * p[g].loc[sns] / eff[g].loc[sns]).sum() * t) / year
        out.append(total)
    return max(out) if out else None


def _import_reached(n, cfg, lost_load) -> float | None:
    links = [x for x in (cfg.import_energy_links or []) if x in n.links.index]
    if not links or n.links_t.p0.empty:
        return None
    eff = n.get_switchable_as_dense("Link", "efficiency")[links]
    drawn = (n.links_t.p0.reindex(columns=links).fillna(0.0) * eff).sum(axis=1)
    drawn = drawn * n.snapshot_weightings.generators
    return max(float(drawn[m].sum()) / y for _p, m, y in _by_period(n))


def _co2_cap_reached(n, row) -> float | None:
    """What the stored CO2 cap `row` counts of the solved `n`'s dispatch: its
    carriers' t per MWh of fuel."""
    if row["carrier_attribute"] != "co2_emissions":
        return None
    co2 = n.generators.carrier.map(n.carriers["co2_emissions"]).fillna(0.0)
    fuel = (
        n.generators_t.p
        / n.get_switchable_as_dense("Generator", "efficiency")[n.generators_t.p.columns]
    )
    t = (fuel * co2.reindex(fuel.columns)).sum(axis=1)
    t = t * n.snapshot_weightings.generators
    if isinstance(n.snapshots, pd.MultiIndex):
        level = n.snapshots.get_level_values(0)
        period = row.get("investment_period")
        if period is not None and not pd.isna(period):
            return float(t[level == period].sum())
        years = n.investment_period_weightings.years
        t = t * years.reindex(level).to_numpy()
    return float(t.sum())


def _covers(n, row) -> str:
    """The time the stored cap `row` counts over."""
    if not isinstance(n.snapshots, pd.MultiIndex):
        return "a year"
    period = row.get("investment_period")
    if period is not None and not pd.isna(period):
        return f"period {int(period)}"
    return "all modelled periods"


def _unserved(n, cfg, lost_load) -> tuple[float, float] | None:
    """`(MWh a year unserved, MWh a year the limit allows)` of the worst period."""
    from services.adequacy.solve_basis import _shed
    from services.carrier_kind import demand_buses

    shed = _shed(n, lost_load)
    if shed is None:
        return None
    buses = demand_buses(n)
    loads = [x for x in n.loads.index if str(n.loads.at[x, "bus"]) in buses]
    demand = n.get_switchable_as_dense("Load", "p_set")[loads].sum(axis=1)
    w = n.snapshot_weightings.generators
    got = [
        (
            float((shed.sum(axis=1) * w)[m].sum()) / y,
            cfg.ens_cap_permyriad / 1e4 * float((demand * w)[m].sum()) / y,
        )
        for _p, m, y in _by_period(n)
    ]
    return max(got, key=lambda g: g[0] - g[1])


def missed_targets(n, cfg, got: Aged, *, infeasible: bool = True) -> list[str]:
    """What the side solved without its targets (`got`) misses of `n`'s and
    `cfg`'s, as `<target>:<value reached>:<value asked>`; the unserved-load
    limit as MWh a year. A target that cannot be read is named alone. After an
    `infeasible` solve something is missed: where none reads so, all are named."""
    reads = {
        "min_renewable_fraction": (_fraction_reached, 1),
        "min_cfe_share": (_cfe_reached, 1),
        "co2_limit_t_per_yr": (_co2_reached, -1),
        "import_energy_cap_mwh_per_year": (_import_reached, -1),
    }
    out, unread = [], []
    for name in _set_targets(cfg):
        asked, reached, sign = getattr(cfg, name), None, -1
        if name == "ens_cap_permyriad":
            pair = _unserved(got.network, cfg, got.lost_load)
            if pair is not None:
                reached, asked = pair
        else:
            read, sign = reads[name]
            reached = read(got.network, cfg, got.lost_load)
        if reached is None:
            unread.append(name)
        elif sign * (asked - reached) > 1e-6 * max(1.0, abs(asked)):
            out.append(f"{name}:{_value(reached)}:{_value(asked)}")
    for name in _caps(n):
        row = n.global_constraints.loc[name]
        asked = float(row["constant"])
        reached = _co2_cap_reached(got.network, row)
        if reached is None:
            unread.append(name)
        elif reached - asked > 1e-6 * max(1.0, abs(asked)):
            out.append(f"{name} ({_covers(n, row)}):{_value(reached)}:{_value(asked)}")
    out += unread
    # Nothing read as missed, yet no solution with them: name what was left out.
    return out or (_targets(n, cfg).split(",") if infeasible else [])


def _value(v: float) -> str:
    return f"{round(float(v), 4):.10g}"


_CACHE: dict[str, Aged] = {}
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 24  # a sensitivity chain's steps, so the base's entries outlast them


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


#: Cost columns the LP does not read once every size is fixed, as in the aged solve.
_FIXED_COSTS = ("capital_cost", "overnight_cost", "fom_cost")
#: `n.meta` entries that only say when a solve ran and of what.
_SOLVE_STAMPS = (
    "assistant_solve_at",
    "assistant_solve_input_fingerprint",
    "assistant_solve_exact_input_fingerprint",
    "solve_snapshot_tag",
)


def _lp_inputs(n) -> str:
    """A digest of what the aged LP is built from: every input column and time
    series but the fixed-cost columns (`_FIXED_COSTS`, `*_fom_share`), the
    hours, their weights and `n.meta`. Solved outputs are left out, so the
    same LP gives the same digest."""
    h = hashlib.sha256()

    def add(label, frame):
        frame = frame[sorted(frame.columns, key=str)]
        frame = frame.astype(
            {c: str for c in frame.columns if frame[c].dtype == object}
        )
        h.update(json.dumps([label, [str(c) for c in frame.columns]]).encode())
        h.update(pd.util.hash_pandas_object(frame, index=True).to_numpy().tobytes())

    add("snapshots", n.snapshot_weightings)
    add("periods", n.investment_period_weightings)
    for c in sorted(n.components, key=lambda c: c.name):
        attrs = c.defaults
        out = set(attrs.index[attrs.status.str.startswith("Output")])
        if len(c.static):
            add(
                c.name,
                c.static[
                    [
                        x
                        for x in c.static.columns
                        if x not in out
                        and x not in _FIXED_COSTS
                        and not x.endswith("_fom_share")
                    ]
                ],
            )
        for attr, frame in sorted(c.dynamic.items()):
            if attr not in out and attr not in _FIXED_COSTS and len(frame.columns):
                add(f"{c.name}.{attr}", frame)
    meta = {k: v for k, v in n.meta.items() if k not in _SOLVE_STAMPS}
    if isinstance(meta.get("sizing_record"), dict):
        meta["sizing_record"] = {
            k: v
            for k, v in meta["sizing_record"].items()
            if k not in ("solved_at", "revision")
        }
    h.update(json.dumps(meta, sort_keys=True, default=str).encode())
    return h.hexdigest()


def _lp_config(cfg) -> dict:
    """The solver settings the aged LP reads: of the money inputs only whether
    worn cells are replaced (battery wear is charged only then), not the goal,
    and not the price of a PPA that leaves dispatch alone (the case reads it
    from `cfg` itself)."""
    from services.reliability_goal import goal_free_config
    from services.solver.battery_wear import replaces_worn_cells

    try:
        conf = dataclasses.asdict(cfg)
    except TypeError:
        conf = dict(vars(cfg))
    conf.pop("finance", None)
    conf["replaces_worn_cells"] = replaces_worn_cells(cfg)
    conf = goal_free_config(conf)
    com = conf.get("commercial")
    if com:
        com = com.model_dump(mode="json") if hasattr(com, "model_dump") else dict(com)
        com["contracts"] = [
            {k: v for k, v in c.items() if k not in ("price", "premium_eur_per_mwh")}
            if c.get("type", "ppa") == "ppa" and not c.get("changes_dispatch")
            else c
            for c in com.get("contracts") or []
        ]
        conf["commercial"] = com
    return conf


def _key(aged, cfg, points, island) -> str:
    blob = {
        "inputs": _lp_inputs(aged),
        "config": _lp_config(cfg),
        "island": island,
        "points": [sorted(p.items()) for p in points],
    }
    return hashlib.sha256(
        json.dumps(blob, sort_keys=True, default=str).encode()
    ).hexdigest()


def _reused(solved, aged, n):
    """A stored aged solve for the same LP, carrying the current network's fixed
    costs and extendable flags: the case prices what was built from those."""
    net = solved.copy()
    for c in aged.components:
        if not len(c.static):
            continue
        for col in c.static.columns:
            if col in _FIXED_COSTS or col.endswith("_fom_share"):
                net.components[c.name].static[col] = c.static[col]
    _restore_flags(net, n)
    return net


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
    key = _key(aged, cfg, points, B._island_sidecar(storage))
    with _CACHE_LOCK:
        hit = _CACHE.pop(key, None)
        if hit is not None:
            _CACHE[key] = hit  # last used is last dropped
    if hit is not None:
        return dataclasses.replace(hit, network=_reused(hit.network, aged, n), solves=0)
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
    aged._model = (
        None  # the LP itself: large, read by nothing here, and `copy` refuses it
    )
    got = Aged(network=aged, lost_load=sink.get("last_lost_load"))
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = got
    return dataclasses.replace(got, solves=1)


@dataclass(frozen=True)
class Side:
    aged: list[Aged]  # one per loss point, in their order
    full: Aged | None = None  # at full output, when the targets were left out
    missed: tuple[str, ...] = ()  # `missed_targets`


def solve_sides(
    sides,
    points,
    storage,
    *,
    solve=None,
    room: bool = True,
    budget: int | None = None,
) -> tuple[list[Side], int]:
    """The aged solves (`solve_aged`) of each side `(n, cfg, lost_load)` (its
    own solved network and capture), one per loss point of `points`, the last
    the full loss.

    Each side's full loss is solved first. Where one has no solution with the
    yearly targets, or leaves more load unserved than that side's own solve,
    every side is solved without them (`without_targets`), at those points and
    at full output: one side held to a target and the other not would compare
    unlike things. Also gives the new LPs run. `room` False or `budget` new LPs spent: no more solves."""
    spent = 0

    def one(network, conf, point) -> Aged:
        nonlocal spent
        allow = room and (budget is None or spent < budget)
        try:
            got = solve_aged(
                network, conf, point, storage, solve=solve, allow_solve=allow
            )
        except AgeingRefused as exc:
            spent += exc.solves
            exc.solves = spent
            raise
        spent += got.solves
        return got

    firsts = []  # (full loss, its refusal, misses a target, itself without them)
    for n, cfg, lost_load in sides:
        last = refused = free = None
        try:
            last = one(n, cfg, points[-1])
        except AgeingRefused as exc:
            head, _, rest = exc.reason.partition(":")
            if head != "aged_solve_failed" or "infeasible" not in rest.split(":")[0]:
                raise
            free = without_targets(n, cfg)
            if free is None:
                raise
            refused = exc
        else:
            # A target kept by switching load off would read as a saving.
            served = unserved_mwh(n, lost_load)
            more = unserved_mwh(last.network, last.lost_load) - served
            if more > max(1e-3, 1e-6 * served):
                free = without_targets(n, cfg)
        firsts.append((last, refused, free is not None, free))

    alike = any(misses for _last, _refused, misses, _free in firsts)
    out = []
    for (n, cfg, _lost), (last, refused, misses, free) in zip(sides, firsts):
        if alike and not misses:
            free = without_targets(n, cfg)
        if not alike or free is None:  # nothing of this side's to leave out
            aged = [one(n, cfg, p) for p in points[:-1]] + [last]
            out.append(Side(aged))
            continue
        try:
            aged = [one(*free, p) for p in points]
            full = one(*free, [dict.fromkeys(p, 0.0) for p in points[-1]])
        except AgeingRefused as again:
            if refused is None or not again.reason.startswith("aged_solve_failed"):
                raise
            refused.solves = spent
            raise refused from again
        # A side that kept its targets misses none, though its twin is solved without.
        missed = (
            missed_targets(n, cfg, aged[-1], infeasible=refused is not None)
            if misses
            else []
        )
        out.append(Side(aged, full, tuple(missed)))
    return out, spent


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
    if ref is None:
        return None  # a line only another loss point has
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
    ref: FinanceCase | None = None,
) -> FinanceCase:
    """`case` with every unit's ageing effect, from the lines of the `aged`
    cases (one per loss point, in `points`' order), each less those of `ref`
    (`case` itself unless a side was solved without its targets)."""
    case_years = np.arange(case.cod.year, case.cod.year + case.inputs.analysis_years)
    lost = {u: unit_losses(case, u, case_years) for u in units}

    ref = case if ref is None else ref

    def sides(templates, refs, others, w):
        # A period can be more than one template (a listed CO2 price year splits it).
        if any(len(templates) != len(o) for o in [refs, *others]):
            raise AgeingRefused("aged_case_periods_differ")
        out = []
        for index, t0 in enumerate(templates):
            solved = [o[index] for o in others]
            if any(t0.first_year != t.first_year for t in [refs[index], *solved]):
                raise AgeingRefused("aged_case_periods_differ")
            i = max(bisect.bisect_right(years, t0.first_year) - 1, 0)
            lines = _aged_lines(
                t0,
                refs[index],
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
        templates=sides(
            case.templates, ref.templates, [a.templates for a in aged], weights
        ),
        counterfactual=sides(
            case.counterfactual,
            ref.counterfactual,
            [a.counterfactual for a in aged],
            cf_weights,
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
