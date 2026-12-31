"""Pure native screening rules; no authority, solver, HTTP or publication policy.

The caller supplies this result's own loss capture and admitted ENS targets.
Study-harness gate adapters consume this same service, never another rule set.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from numbers import Real

from services.adequacy.energization import energization_mw, energized_links
from services.adequacy.metrics import DEFAULT_SHED_THRESHOLD_MW
from services.period_utils import assumed_life, in_service, snapshot_weights

RULE_IDS = (
    "lost_load",
    "branch_overload",
    "curtailment_share",
    "storage_simultaneous",
    "build_at_bound",
)
# Numerical LP screens, not physical/compliance limits.
REL_TOL = 1e-6
ABS_POWER_TOL_MW = 1e-6
# Deliberately a heuristic: a least-cost design may curtail more than this.
CURTAILMENT_SHARE = 0.30
# Positive loss is a physical observation once LP dust is removed: shedding
# counts only above the repo's shed threshold (adequacy.metrics convention,
# "LP solutions carry ~1e-9 numerical dust"); |values| within it are zero.
SHED_THRESHOLD_MW = DEFAULT_SHED_THRESHOLD_MW
LOST_LOAD_MWH = 0.0


def _groups(n):
    if isinstance(n.snapshots, pd.MultiIndex):
        return [
            (str(p), n.snapshots[n.snapshots.get_level_values(0) == p])
            for p in n.snapshots.get_level_values(0).unique()
        ]
    return [(None, n.snapshots)]


def _stands(n, table):
    """``{period: which rows are in service in it}``, with ``_groups``' period names."""
    if not isinstance(n.snapshots, pd.MultiIndex) or "build_year" not in table.columns:
        return {str(p): {} for p, _ in _groups(n)}
    periods = n.snapshots.get_level_values(0).unique()
    return {
        str(p): in_service(table, int(p), int(min(periods)), assumed_life(n))
        for p in periods
    }


def _valid(frame):
    try:
        return (
            frame is not None
            and not frame.empty
            and np.isfinite(frame.to_numpy(dtype=float)).all()
        )
    except (TypeError, ValueError):
        return False


def _weights(n, column):
    # The generic results helper has legacy fallbacks. A screening rule must
    # not silently label objective or unit weights as generator energy weights.
    frame = n.snapshot_weightings
    if (
        column not in frame
        or not frame.index.equals(n.snapshots)
        or not _valid(frame[column])
    ):
        return pd.Series(dtype=float)
    if isinstance(n.snapshots, pd.MultiIndex):
        periods = n.snapshots.get_level_values(0).unique()
        ipw = n.investment_period_weightings
        if "years" not in ipw or not set(periods) <= set(ipw.index):
            return pd.Series(dtype=float)
        years = ipw.loc[periods, "years"]
        if not _valid(years) or (years <= 0).any():
            return pd.Series(dtype=float)
    return snapshot_weights(n, column)


def _fact(source, value, unit, **where):
    return {"source": source, "value": float(value), "unit": unit, **where}


def _finding(rule, severity, facts, threshold, basis, explanation):
    return dict(
        rule_id=rule,
        severity=severity,
        verdict="flagged",
        facts=facts,
        threshold=threshold,
        basis=basis,
        explanation="Native screening: " + explanation,
    )


def _lost_load(n, capture, ens_targets, raw_prices, period_objective_weights):
    findings, missing = [], []
    frame = (capture or {}).get("lost_load_t")
    if (
        not _valid(frame)
        or not frame.index.equals(n.snapshots)
        or not frame.columns.is_unique
        or not set(frame.columns) <= set(n.buses.index) | set(n.loads.index)
        or (frame < -SHED_THRESHOLD_MW).any().any()
    ):
        return [], ["No complete finite lost-load capture for this result."]
    # Dust within the threshold (either sign) is no shedding.
    shed = frame > SHED_THRESHOLD_MW
    frame = frame.where(shed, 0.0)
    buses = {
        col: str(n.loads.at[col, "bus"]) if col in n.loads.index else str(col)
        for col in frame.columns
    }
    if not set(buses.values()) <= set(n.buses.index):
        return [], ["Lost-load locations cannot be resolved to this result network."]
    captured_energy = (capture or {}).get("lost_load_load_period_mwh")
    if captured_energy is not None and (
        not _valid(captured_energy)
        or set(captured_energy.columns) != set(frame.columns)
    ):
        return [], ["Solve-time loss energy capture is incomplete or non-finite."]
    w = (
        _weights(n, "generators").reindex(frame.index)
        if captured_energy is None
        else None
    )
    if w is not None and (not _valid(w) or (w < 0).any()):
        return [], ["Generator energy weightings are unavailable or invalid."]
    from services.adequacy.metrics import electrical_columns

    electrical = electrical_columns(n, list(frame.columns))
    for period, sns in _groups(n):
        if captured_energy is None:
            if w.loc[sns].sum() <= 0:
                missing.append(f"Period {period}: no positive energy weighting.")
                continue
            energy = frame.loc[sns].mul(w.loc[sns], axis=0).sum()
            energy_source = "capture.lost_load_t; generator weights"
        else:
            labels = [str(p) for p in captured_energy.index]
            label = "ALL" if period is None else period
            if labels.count(label) != 1:
                missing.append(
                    f"Period {period}: solve-time loss energy is unavailable."
                )
                continue
            energy = captured_energy.iloc[labels.index(label)].reindex(frame.columns)
            # Solve-time energy of a column with no snapshot above the threshold is dust.
            energy = energy.where(shed.loc[sns].any(), 0.0)
            energy_source = "capture.lost_load_load_period_mwh"
        if not _valid(energy) or (energy < 0).any():
            missing.append(f"Period {period}: loss energy is non-finite or negative.")
            continue
        total = float(energy.sum())
        if total > LOST_LOAD_MWH:
            target = (ens_targets or {}).get(period)
            cap = target.get("cap_mwh") if isinstance(target, dict) else None
            if (
                not isinstance(cap, Real)
                or isinstance(cap, bool)
                or not np.isfinite(cap)
                or cap < 0
            ):
                cap = None
            admitted = (
                cap is not None
                and target.get("source")
                and energy.drop(electrical, errors="ignore").sum() == 0
            )
            severity = "warning" if admitted and total <= cap else "error"
            facts = [_fact(energy_source, total, "MWh", period=period)]
            for col, value in energy.items():
                if value > 0:
                    at = frame.loc[sns, col].idxmax()
                    facts.append(
                        _fact(
                            energy_source,
                            value,
                            "MWh",
                            bus=buses[col],
                            period=period,
                            **({"load": str(col)} if col in n.loads.index else {}),
                            peak_snapshot=str(at[-1] if isinstance(at, tuple) else at),
                        )
                    )
            if admitted:
                facts.append(_fact(target["source"], cap, "MWh", period=period))
            findings.append(
                _finding(
                    "lost_load",
                    severity,
                    facts,
                    {
                        "positive_loss_mwh": LOST_LOAD_MWH,
                        "shed_threshold_mw": SHED_THRESHOLD_MW,
                        "cap_mwh": cap if admitted else None,
                    },
                    target["source"]
                    if admitted
                    else "No admitted ENS cap; observed unserved energy.",
                    f"{total:g} MWh of lost load"
                    + (
                        f" against the admitted {cap:g} MWh ENS cap."
                        if admitted
                        else " without an admitted ENS cap."
                    ),
                )
            )
    if findings:
        return findings, missing + [
            "Price trigger not evaluated separately: loss already reported."
        ]
    # Native nodal duals, NEVER an already normalised marginal-price table.
    if not _valid(raw_prices) or not raw_prices.index.equals(n.snapshots):
        missing.append(
            "Price trigger not evaluated: no admitted raw nodal duals and objective-weight basis."
        )
    else:
        weights = n.snapshot_weightings.objective.copy()
        if isinstance(n.snapshots, pd.MultiIndex):
            if period_objective_weights is None:
                missing.append(
                    "Price trigger not evaluated: solve-time investment objective weightings are unavailable."
                )
                return findings, missing
            weights *= pd.Series(
                [
                    period_objective_weights.get(p, np.nan)
                    for p in n.snapshots.get_level_values(0)
                ],
                index=n.snapshots,
            )
        voll = (capture or {}).get("voll_eur_per_mwh")
        if (
            not _valid(weights)
            or (weights <= 0).any()
            or voll is None
            or not np.isfinite(voll)
            or voll <= 0
        ):
            missing.append(
                "Price trigger not evaluated: positive objective weights and explicit VoLL are required."
            )
        elif not findings:
            prices = raw_prices.div(weights, axis=0)
            peak = float(prices.max().max())
            if peak >= voll * (1 - REL_TOL):
                findings.append(
                    _finding(
                        "lost_load",
                        "warning",
                        [
                            _fact(
                                "raw nodal dual / snapshot objective / investment objective",
                                peak,
                                "EUR/MWh",
                            ),
                            _fact("capture.voll_eur_per_mwh", voll, "EUR/MWh"),
                        ],
                        {"voll_relative_tolerance": REL_TOL},
                        "Raw nodal dual normalised by both objective weightings.",
                        "price at the value of lost load without shedding: an ENS cap or another constraint is binding.",
                    )
                )
    return findings, missing


def _branches(n, source, schedule_known=False):
    findings, missing = [], []
    if source != "lopf":
        return [], ["No labelled LOPF results; AC PF apparent power is not covered."]
    for table, dynamic in ((n.lines, n.lines_t), (n.transformers, n.transformers_t)):
        stands = _stands(n, table)
        for name, row in table.iterrows():
            rating = (
                row.get("s_nom_opt")
                if row.get("s_nom_extendable")
                else row.get("s_nom")
            )
            for period, sns in _groups(n):
                if period is not None and not stands[period].get(name, True):
                    missing.append(
                        f"{name}, period {period}: outside build year/lifetime."
                    )
                    continue
                if period is not None and row.get("s_nom_extendable"):
                    missing.append(
                        f"{name}, period {period}: effective branch capacity is not covered."
                    )
                    continue
                p0, p1 = (
                    dynamic.p0.reindex(index=sns).get(name),
                    dynamic.p1.reindex(index=sns).get(name),
                )
                limit_pu = (
                    dynamic.s_max_pu.reindex(index=sns).get(name)
                    if "s_max_pu" in dynamic
                    else None
                )
                if limit_pu is None:
                    limit_pu = pd.Series(row.get("s_max_pu", 1.0), index=sns)
                if (
                    rating is None
                    or not np.isfinite(rating)
                    or rating <= 0
                    or not _valid(p0)
                    or not _valid(p1)
                    or not _valid(limit_pu)
                    or (limit_pu <= 0).any()
                ):
                    missing.append(
                        f"{name}, period {period}: missing finite endpoint flows or positive planning rating."
                    )
                    continue
                limit = limit_pu * rating
                util = pd.concat([p0.abs(), p1.abs()], axis=1).max(axis=1) / limit
                if util.max() > 1 + REL_TOL:
                    at = util.idxmax()
                    facts = [
                        _fact(
                            "LOPF endpoint flows / planning limit",
                            util.at[at],
                            "p.u.",
                            component=str(name),
                            snapshot=str(at[-1] if isinstance(at, tuple) else at),
                            period=period,
                        ),
                        _fact(
                            "s_nom_opt" if row.get("s_nom_extendable") else "s_nom",
                            rating,
                            "MVA",
                        ),
                        _fact("s_max_pu * rating", limit.at[at], "MW"),
                    ]
                    findings.append(
                        _finding(
                            "branch_overload",
                            "error",
                            facts,
                            {"utilisation": 1 + REL_TOL},
                            "LOPF active power / (s_max_pu * rating).",
                            f"{name} exceeds its LOPF active-power planning limit; a numerical or solver sanity check, not grid-code compliance.",
                        )
                    )
    _links(n, findings, missing, schedule_known)
    return findings, missing or (
        [] if len(n.lines) + len(n.transformers) + len(n.links) else ["No branches."]
    )


def _pu(frame, static, attr, name, sns, default):
    series = frame.get(name) if frame is not None else None
    return pd.Series(static.get(attr, default), index=sns) if series is None else series


def _links(n, findings, missing, schedule_known):
    """Link p0 against p_nom(_opt) * p_max_pu(t) forward and p_min_pu(t) in reverse.

    Only p0 is limited: p1 carries the efficiency losses. The tolerance is
    max(ABS_POWER_TOL_MW, REL_TOL * the larger directional limit), so LP dust
    against a zero bound (p_min_pu = 0, an unbuilt link) is not an overload. A
    committable link's limits scale with its on/off status, so its screen
    widens each limit to include zero.

    A connection schedule (``energization``, MW) lowers the forward limit where
    it is below that. The p0 of a link built in steps is the sum over them, as
    the schedule is. ``schedule_known``: whether the schedule is the one the
    solve used; without that a schedule edited since would read as a solver
    error, so it is reported as not evaluated.
    """
    scheduled = set(energized_links(n))
    # Reindex each time-series table once per period, not once per Link.
    frames = {
        period: {
            attr: frame.reindex(index=sns) if frame is not None else None
            for attr in ("p0", "p_max_pu", "p_min_pu")
            for frame in [getattr(n.links_t, attr, None)]
        }
        for period, sns in _groups(n)
    }
    stands = _stands(n, n.links)
    for name, row in n.links.iterrows():
        extendable = row.get("p_nom_extendable")
        rating = row.get("p_nom_opt") if extendable else row.get("p_nom")
        for period, sns in _groups(n):
            if period is not None and not stands[period].get(name, True):
                missing.append(f"{name}, period {period}: outside build year/lifetime.")
                continue
            schedule = None
            if name in scheduled:
                if schedule_known:
                    mw = pd.Series(energization_mw(n, name), index=n.snapshots)
                    # An hour without a value is not limited by the schedule.
                    schedule = mw.reindex(sns).clip(lower=0).fillna(np.inf)
                else:
                    missing.append(
                        f"{name}, period {period}: it is not known whether its connection schedule changed since the solve, so the import was not checked against it."
                    )
            frame = frames[period]
            p0 = frame["p0"].get(name)
            if period is not None and extendable:
                missing.append(
                    f"{name}, period {period}: effective branch capacity is not covered."
                )
                # The schedule alone still limits it, whatever was built by then.
                if schedule is None:
                    continue
                if not _valid(p0):
                    missing.append(
                        f"{name}, period {period}: missing finite p0 for its connection schedule."
                    )
                    continue
                _link_overload(
                    n, name, row, period, p0, None, None, schedule, None, findings
                )
                continue
            hi = _pu(frame["p_max_pu"], row, "p_max_pu", name, sns, 1.0)
            lo = _pu(frame["p_min_pu"], row, "p_min_pu", name, sns, 0.0)
            if (
                rating is None
                or not np.isfinite(rating)
                or rating < 0
                or not _valid(p0)
                or not _valid(hi)
                or not _valid(lo)
            ):
                missing.append(
                    f"{name}, period {period}: missing finite p0, p_min_pu/p_max_pu or nonnegative planning rating."
                )
                continue
            crossed = lo > hi
            if crossed.any():
                first = crossed.idxmax()
                missing.append(
                    f"{name}, period {period}: p_min_pu > p_max_pu at {first[-1] if isinstance(first, tuple) else first}."
                )
                continue
            upper, lower = hi * rating, lo * rating
            if row.get("committable"):
                upper, lower = upper.clip(lower=0), lower.clip(upper=0)
            _link_overload(
                n,
                name,
                row,
                period,
                p0,
                upper,
                lower,
                schedule,
                ("p_nom_opt" if extendable else "p_nom", rating),
                findings,
            )


def _link_overload(n, name, row, period, p0, upper, lower, schedule, rating, findings):
    """The worst hour of one link's p0 in one period beyond the limits given, as
    a finding. ``upper``, ``lower`` and ``rating`` are None where only the
    schedule is known (a staged link the solve sizes), ``schedule`` without one."""
    limits = {
        "p_max_pu": upper,
        "p_min_pu": lower,
        "connection schedule": schedule,
    }
    limits = {k: v for k, v in limits.items() if v is not None}
    beyond = pd.DataFrame(
        {k: (v - p0 if k == "p_min_pu" else p0 - v) for k, v in limits.items()}
    )
    excess = beyond.max(axis=1)
    # The schedule sets the scale only where nothing else does; inf: no limit.
    own = [v.abs() for v in (upper, lower) if v is not None] or [schedule]
    span = pd.concat(own, axis=1).max(axis=1)
    relative = REL_TOL * span.where(np.isfinite(span), 0.0)
    tolerance = relative.clip(lower=ABS_POWER_TOL_MW)
    if not (excess > tolerance).any():
        return
    at = (excess / tolerance).idxmax()
    # On a tie the first: the link's own limit before an equal schedule.
    bound = beyond.loc[[at]].iloc[0].idxmax()
    facts = [
        _fact(
            "LOPF p0",
            p0.at[at],
            "MW",
            component=str(name),
            snapshot=str(at[-1] if isinstance(at, tuple) else at),
            period=period,
            bus0_carrier=str(n.buses.carrier.get(row.get("bus0"), "")),
        ),
        *([] if rating is None else [_fact(*rating, "MW")]),
        _fact(
            bound if bound == "connection schedule" else f"{bound} * rating",
            limits[bound].at[at],
            "MW",
        ),
        _fact("p0 beyond the limit", excess.at[at], "MW"),
        _fact(
            "tolerance (relative)"
            if relative.at[at] > ABS_POWER_TOL_MW
            else "tolerance (absolute)",
            tolerance.at[at],
            "MW",
        ),
    ]
    basis = "Link LOPF p0 against p_max_pu * rating forward and p_min_pu * rating in reverse, beyond max(absolute, relative * larger directional limit), in MW of bus0's carrier. p1 (after efficiency) is not limited."
    said = (
        f"“{name}” imports more than its connection schedule allows"
        if bound == "connection schedule"
        else f"{name} p0 is outside its LOPF {bound} planning limit"
    )
    if schedule is not None:
        basis += " A connection schedule in MW is the forward limit where it is lower."
    findings.append(
        _finding(
            "branch_overload",
            "error",
            facts,
            {"absolute_mw": ABS_POWER_TOL_MW, "relative": REL_TOL},
            basis,
            f"{said}; a numerical or solver sanity check, not grid-code compliance.",
        )
    )


def _curtailment(n):
    from services.results.curtailment import curtailment_frame

    if not _valid(n.generators_t.p) or not n.generators_t.p.index.equals(n.snapshots):
        return [], ["No complete finite generator dispatch."]
    availability = n.get_switchable_as_dense("Generator", "p_max_pu")
    if not _valid(availability) or (availability < 0).any().any():
        return [], ["Generator availability is missing, negative or non-finite."]
    curtailed = curtailment_frame(n)
    if curtailed is None or curtailed.empty:
        return [], ["No native curtailable generators."]
    w = _weights(n, "generators")
    if not _valid(w) or (w < 0).any():
        return [], ["Invalid generator energy weightings."]
    findings, missing = [], []
    carriers = n.generators.reindex(curtailed.columns).carrier
    for period, sns in _groups(n):
        for carrier in carriers.unique():
            cols = list(carriers[carriers == carrier].index)
            dispatch = n.generators_t.p.loc[sns, cols]
            energy = float(curtailed.loc[sns, cols].mul(w.loc[sns], axis=0).sum().sum())
            available = energy + float(dispatch.mul(w.loc[sns], axis=0).sum().sum())
            if (
                not np.isfinite(available)
                or available <= 0
                or (dispatch < 0).any().any()
            ):
                missing.append(
                    f"{carrier}, period {period}: no positive admitted available energy."
                )
                continue
            if energy / available > CURTAILMENT_SHARE:
                findings.append(
                    _finding(
                        "curtailment_share",
                        "warning",
                        [
                            _fact(
                                "curtailment_frame; generator weights",
                                energy / available,
                                "fraction",
                                carrier=str(carrier),
                                period=period,
                            ),
                            _fact(
                                "curtailment_frame; generator weights", energy, "MWh"
                            ),
                            _fact(
                                "curtailment_frame + dispatch; generator weights",
                                available,
                                "MWh",
                            ),
                        ],
                        {"share": CURTAILMENT_SHARE},
                        "Per-investment-period screening heuristic.",
                        f"{carrier} curtailment exceeds {CURTAILMENT_SHARE:.0%}: screening heuristic; high curtailment can be the least-cost design.",
                    )
                )
    return findings, missing


def _storage(n):
    findings, missing = [], []
    for name, row in n.storage_units.iterrows():
        capacity = (
            row.get("p_nom_opt") if row.get("p_nom_extendable") else row.get("p_nom")
        )
        charge, discharge = (
            n.storage_units_t.p_store.get(name),
            n.storage_units_t.p_dispatch.get(name),
        )
        if (
            capacity is None
            or not np.isfinite(capacity)
            or capacity < 0
            or not _valid(charge)
            or not _valid(discharge)
            or not charge.index.equals(n.snapshots)
            or not discharge.index.equals(n.snapshots)
        ):
            missing.append(
                f"{name}: separate finite StorageUnit charge/discharge and capacity are required."
            )
            continue
        tolerance = max(ABS_POWER_TOL_MW, REL_TOL * capacity)
        simultaneous = pd.concat([charge, discharge], axis=1).min(axis=1)
        if simultaneous.max() > tolerance:
            at = simultaneous.idxmax()
            findings.append(
                _finding(
                    "storage_simultaneous",
                    "warning",
                    [
                        _fact(
                            "storage_units_t.p_store",
                            charge.at[at],
                            "MW",
                            component=str(name),
                            snapshot=str(at[-1] if isinstance(at, tuple) else at),
                            period=str(at[0]) if isinstance(at, tuple) else None,
                        ),
                        _fact("storage_units_t.p_dispatch", discharge.at[at], "MW"),
                        _fact(
                            "max(absolute tolerance, relative tolerance * capacity)",
                            tolerance,
                            "MW",
                        ),
                    ],
                    {"absolute_mw": ABS_POWER_TOL_MW, "relative": REL_TOL},
                    "Separate StorageUnit flows, not signed net dispatch.",
                    f"{name} is charging and discharging: with efficiency below one a StorageUnit can dissipate surplus; Store/Link cycling is not covered.",
                )
            )
    return findings, missing or (
        []
        if len(n.storage_units)
        else ["No StorageUnits; Store/Link cycling is not covered."]
    )


def _bounds(n):
    findings, missing, count = [], [], 0
    for kind, table, nominal in (
        ("Generator", n.generators, "p_nom"),
        ("StorageUnit", n.storage_units, "p_nom"),
        ("Line", n.lines, "s_nom"),
        ("Transformer", n.transformers, "s_nom"),
        ("Link", n.links, "p_nom"),
        ("Store", n.stores, "e_nom"),
    ):
        for name, row in table.iterrows():
            if not row.get(nominal + "_extendable", False):
                continue
            count += 1
            if isinstance(n.snapshots, pd.MultiIndex):
                missing.append(
                    f"{kind} {name}: multi-period effective-capacity facts are not covered."
                )
                continue
            opt = row.get(nominal + "_opt")
            if opt is None or not np.isfinite(opt) or opt < 0:
                missing.append(
                    f"{kind} {name}: no finite nonnegative optimised capacity."
                )
                continue
            for suffix in ("max", "min"):
                bound = row.get(f"{nominal}_{suffix}")
                if bound is None or not np.isfinite(bound) or bound <= 0:
                    continue
                if abs(opt - bound) <= max(ABS_POWER_TOL_MW, REL_TOL * abs(bound)):
                    unit = (
                        "MWh"
                        if nominal == "e_nom"
                        else "MVA"
                        if nominal == "s_nom"
                        else "MW"
                    )
                    findings.append(
                        _finding(
                            "build_at_bound",
                            "warning",
                            [
                                _fact(
                                    nominal + "_opt",
                                    opt,
                                    unit,
                                    component=str(name),
                                    component_class=kind,
                                ),
                                _fact(f"{nominal}_{suffix}", bound, unit),
                            ],
                            {"absolute": ABS_POWER_TOL_MW, "relative": REL_TOL},
                            "A capacity boundary is a design signal, not an invalid solution.",
                            f"{kind} {name} reaches its upper capacity bound."
                            if suffix == "max"
                            else f"{kind} {name} is a forced build at its positive lower capacity bound.",
                        )
                    )
                    break
    return findings, missing or ([] if count else ["No extendable capacity bounds."])


def evaluate(
    n,
    *,
    capture,
    ens_targets=None,
    raw_prices=None,
    period_objective_weights=None,
    source="lopf",
    schedule_known=False,
) -> dict:
    """Return flagged native facts plus explicit per-rule/partial coverage.

    ens_targets maps a period (None for one period) to cap_mwh and its native
    source. It must come from this solve's adequacy report, never a draft goal.
    Raw prices are UNNORMALISED nodal duals; multi-period objective weights
    must be the solve-time values (restored input weights are insufficient).
    schedule_known: the connection schedule on the network is the solve's own.
    """
    findings, rules = [], {}
    readers = (
        lambda: _lost_load(
            n, capture, ens_targets, raw_prices, period_objective_weights
        ),
        lambda: _branches(n, source, schedule_known),
        lambda: _curtailment(n),
        lambda: _storage(n),
        lambda: _bounds(n),
    )
    for rule, reader in zip(RULE_IDS, readers, strict=True):
        try:
            found, missing = (
                reader()
                if source == "lopf"
                else ([], ["LOPF result provenance is unavailable."])
            )
        except (KeyError, ValueError, TypeError, AttributeError):
            found, missing = (
                [],
                ["Native facts are missing or malformed for this screening rule."],
            )
        findings.extend(found)
        rules[rule] = {
            "verdict": "flagged" if found else "not_evaluated" if missing else "passed",
            "not_evaluated": missing,
        }
    findings.sort(
        key=lambda f: (f["severity"] != "error", RULE_IDS.index(f["rule_id"]))
    )
    return {
        "findings": findings,
        "coverage": {
            "rules": rules,
            "not_covered": [
                "AC PF apparent power and grid-code compliance.",
                "Store/Link cycling; StorageUnits only.",
                "Strict publication (unsupported).",
                "Zone ENS limits and LOLE-to-energy conversion.",
            ],
        },
    }
