"""
Twelve linked representative days (DC study chain issue 10, owner decision DC-CHAIN-D5).

`time_aggregation_service` picks one day per month (`lf_time_base="monthly_linked"`); this module makes the LP
treat those days as a chained year rather than as twelve independent days:

- `apply_linked_days(n, result)` puts a single-period network on the days: the objective and generator weights
  are their own weight times the days the month stands for, the store weight stays the step's hours (so the SOC
  moves by real hours within a day), and `n.meta["linked_days"]` records the day layout.
- `_wrap_with_linked_periods(network, user_fn)` (in `build_lp_chain`) rebuilds each StorageUnit's and Store's
  energy balance on that layout, after the superposition of Kotzur et al. (2018), "Time series aggregation for
  energy system design: modeling seasonal storage", Applied Energy 213:

  * one inter-day SOC variable ``E[m]`` per asset and day: the SOC at the start of day m's first occurrence.
    PyPSA's balance is kept except at each day's first step, whose previous SOC is ``E[m]`` instead of the prior
    day's last step. So ``soc[t] = D(t)·E[m] + intra[t]``, with ``D(t)`` the standing-loss decay since the day
    began, and PyPSA's own SOC bounds hold on the day's first occurrence;
  * the chain: the day repeats ``w`` times in its month, so
    ``E[m+1] = L^w·E[m] + Δ·(1 − L^w)/(1 − L)`` (``= E[m] + w·Δ`` without loss), with ``L = D(end)`` and
    ``Δ = soc[end] − L·E[m]`` the day's own SOC change. A cyclic asset (``cyclic_state_of_charge`` /
    ``e_cyclic``) wraps the last month onto ``E[0]``; any other starts at its initial SOC;
  * the SOC bounds also hold on the day's last repeat, ``soc[t] + D(t)·((L^k − 1)·E[m] + g_k·Δ)`` with
    ``k = w − 1``. The start-of-repeat SOC is monotone in the repeat index, so the first and last repeats bound
    every repeat in between.

  With linkage off each day is cyclic on its own (its first step follows its last), the classic typical-day
  form; no SOC moves between days.

The rebuilt ``{StorageUnit,Store}-energy_balance`` rows skip each day's first step (its row is
``linked_days-<component>-<asset>-d<m>-start``), so ``mu_energy_balance`` has no value there.

A cost on the stored level (``marginal_cost_storage``) is charged on the day's first-repeat SOC times the
objective weight, i.e. times ``w``: an approximation, since the later repeats' levels differ by the chain's drift.

Single-period networks only: a multi-investment network is refused.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

MARKER = "linked_days"
COMPONENTS = (
    # component, SOC variable, cyclic flag, initial SOC
    (
        "StorageUnit",
        "state_of_charge",
        "cyclic_state_of_charge",
        "state_of_charge_initial",
    ),
    ("Store", "e", "e_cyclic", "e_initial"),
)


def apply_linked_days(n, result, keep=None) -> None:
    """Put `n` (single period) on the representative days of a `monthly_linked` `AggregationResult` and record
    the layout for the LP. `keep` is the days' snapshots of `n` in the result's order (default: the result's
    timesteps, when they are `n`'s own snapshots)."""
    if getattr(result, "mode", None) != "monthly_linked":
        raise ValueError("apply_linked_days needs a monthly_linked aggregation")
    if isinstance(n.snapshots, pd.MultiIndex):
        raise ValueError("linked representative days solve one investment period")
    keep = pd.Index(result.snapshots.get_level_values(-1) if keep is None else keep)
    if len(keep) != len(result.snapshots):
        raise ValueError("the kept snapshots do not match the representative days")
    orig = n.snapshot_weightings.reindex(keep)
    if orig.isna().any().any():
        raise ValueError("the representative days are not snapshots of this network")
    n.set_snapshots(keep)
    bounds = list(result.day_starts) + [len(keep)]
    count = np.empty(len(keep))
    for m, w in enumerate(result.day_weights):
        count[bounds[m] : bounds[m + 1]] = float(w)
    # Each column takes the day's count x its own weight; the store weight (the hours a step lasts) stays.
    for col in n.snapshot_weightings.columns:
        n.snapshot_weightings[col] = orig[col].to_numpy(dtype=float) * (
            count if col != "stores" else 1.0
        )
    n.meta[MARKER] = {
        "day_starts": [int(s) for s in result.day_starts],
        "day_weights": [float(w) for w in result.day_weights],
        "linkage": bool(result.linkage),
        "snapshots": len(keep),
    }


def plain_solve_note(config) -> str | None:
    """The warning a plain solve logs when the time base is `monthly_linked`: only the sizing loop's inner rounds
    read it (GK A plan condition C4), so the plain solve runs on its own snapshots."""
    if str(getattr(config, "lf_time_base", "clustered")) != "monthly_linked":
        return None
    return (
        "the linked representative days (lf_time_base monthly_linked) apply to the sizing loop's inner rounds "
        "only; this solve ignores them and runs on the network's own snapshots"
    )


def layout(n) -> dict | None:
    """The day layout `apply_linked_days` recorded, or None when `n` is not on linked days (or its snapshots
    changed since)."""
    meta = getattr(n, "meta", None) or {}
    lay = meta.get(MARKER)
    if not lay or int(lay.get("snapshots", -1)) != len(n.snapshots):
        return None
    return lay


def _wrap_with_linked_periods(network, user_fn, log_queue=None):
    """`user_fn` followed by the linked-day storage rows; `user_fn` unchanged when `network` is not on linked
    days."""
    if layout(network) is None:
        return user_fn

    def fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_linked_storage_constraints(n, snapshots)

    return fn


def add_linked_storage_constraints(n, snapshots) -> None:
    """Rebuild every StorageUnit and Store energy balance on the day layout (see the module docstring)."""
    lay = layout(n)
    if lay is None:
        return
    if getattr(n, "_multi_invest", False) or isinstance(n.snapshots, pd.MultiIndex):
        raise ValueError("linked representative days solve one investment period")
    sns = pd.Index(snapshots)
    if len(sns) != len(n.snapshots):
        raise ValueError("linked representative days solve the whole day set at once")
    bounds = list(lay["day_starts"]) + [len(sns)]
    days = [
        (bounds[i], bounds[i + 1] - 1, float(w))
        for i, w in enumerate(lay["day_weights"])
    ]
    for comp, soc_attr, cyclic_attr, init_attr in COMPONENTS:
        var = f"{comp}-{soc_attr}"
        if var not in n.model.variables:
            continue
        _rebuild(
            n, comp, soc_attr, cyclic_attr, init_attr, sns, days, bool(lay["linkage"])
        )


def _dense(n, comp, attr, sns, names) -> pd.DataFrame:
    return (
        n.get_switchable_as_dense(comp, attr, sns).reindex(columns=names).astype(float)
    )


def _xr(df: pd.DataFrame):
    """A snapshot × name frame as the DataArray linopy multiplies a variable by."""
    import xarray as xr

    return xr.DataArray(
        df.to_numpy(),
        coords={"snapshot": df.index, "name": df.columns},
        dims=("snapshot", "name"),
    )


def _along(values, sns):
    """`values` as a DataArray over the snapshots `sns`."""
    import xarray as xr

    return xr.DataArray(
        np.asarray(values, dtype=float), coords={"snapshot": sns}, dims=("snapshot",)
    )


def _geom(L: float, k: float) -> float:
    """1 + L + … + L^(k−1) for a real k: the SOC change of k repeats of a day per unit of its own change."""
    return k if abs(1.0 - L) < 1e-12 else (1.0 - L**k) / (1.0 - L)


def _flows(n, comp, sns, names, eh):
    """[(coefficient frame, variable)] of the balance's flow terms, and its right-hand side, as PyPSA writes
    them (`define_storage_unit_constraints` / `define_store_constraints`)."""
    m = n.model
    ones = pd.DataFrame(np.outer(eh, np.ones(len(names))), index=sns, columns=names)
    if comp == "Store":
        return [(-ones, m["Store-p"])], ones * 0.0
    eff_d = _dense(n, comp, "efficiency_dispatch", sns, names)
    eff_s = _dense(n, comp, "efficiency_store", sns, names)
    flows = [
        (-ones / eff_d, m[f"{comp}-p_dispatch"]),
        (ones * eff_s, m[f"{comp}-p_store"]),
    ]
    if f"{comp}-spill" in m.variables:
        flows.append((-ones, m[f"{comp}-spill"]))
    return flows, -_dense(n, comp, "inflow", sns, names) * ones


def _sub(v, names) -> pd.Index:
    """The asset names `v` (a variable over a subset of the assets, e.g. spill) carries."""
    return pd.Index(v.coords["name"].values).intersection(names)


def _capacity(n, comp, name):
    """The SOC ceiling's capacity of one asset: the nominal size (a variable when extendable) and the per-unit
    factor (max_hours for a StorageUnit, 1 for a Store)."""
    static = n.static(comp)
    attr, factor = (
        ("p_nom", float(static.at[name, "max_hours"]))
        if comp == "StorageUnit"
        else ("e_nom", 1.0)
    )
    if bool(static.at[name, f"{attr}_extendable"]):
        return n.model[f"{comp}-{attr}"].sel(name=name), factor
    return float(static.at[name, attr]), factor


def _rebuild(n, comp, soc_attr, cyclic_attr, init_attr, sns, days, linkage) -> None:
    m = n.model
    soc = m[f"{comp}-{soc_attr}"]
    names = pd.Index(soc.coords["name"].values)
    static = n.static(comp)
    eh = n.snapshot_weightings["stores"].reindex(sns).to_numpy(dtype=float)
    eff_stand = (1.0 - _dense(n, comp, "standing_loss", sns, names)).pow(eh, axis=0)
    flows, rhs = _flows(n, comp, sns, names, eh)
    if comp == "StorageUnit":
        lo_pu = pd.DataFrame(0.0, index=sns, columns=names)
        hi_pu = pd.DataFrame(1.0, index=sns, columns=names)
    else:
        lo_pu = _dense(n, comp, "e_min_pu", sns, names)
        hi_pu = _dense(n, comp, "e_max_pu", sns, names)

    # Within a day: PyPSA's balance as is; each day's first step is rebuilt below.
    balance = f"{comp}-energy_balance"
    if balance not in m.constraints:
        # PyPSA names this row (`define_storage_unit_constraints` / `define_store_constraints`); a version that
        # renames it would leave its own balance next to ours. Refuse rather than solve both.
        raise RuntimeError(
            f"linked representative days: PyPSA's {balance} rows are missing, so they cannot be "
            "rebuilt on the day layout (PyPSA version change?)"
        )
    m.remove_constraints(balance)
    first = np.zeros(len(sns), dtype=bool)
    first[[a for a, _b, _w in days]] = True
    lhs = -1 * soc + _xr(eff_stand) * soc.shift(snapshot=1)
    for coef, v in flows:
        lhs = lhs + _xr(coef[_sub(v, names)]) * v
    inside = pd.DataFrame(
        np.repeat(~first[:, None], len(names), axis=1), index=sns, columns=names
    )
    m.add_constraints(
        lhs, "=", _xr(rhs), name=f"{comp}-energy_balance", mask=_xr(inside)
    )

    if linkage:
        E = m.add_variables(
            coords=[pd.RangeIndex(len(days), name="day"), names.rename("name")],
            name=f"{MARKER}-{comp}-{soc_attr}",
        )
    for s in names:
        s_soc = soc.sel(name=s)
        cap, factor = _capacity(n, comp, s)
        cyclic = bool(static.at[s, cyclic_attr])
        for d, (a, b, w) in enumerate(days):
            t0, t1 = sns[a], sns[b]
            tag = f"{MARKER}-{comp}-{s}-d{d}"
            start_prev = E.sel(name=s, day=d) if linkage else s_soc.sel(snapshot=t1)
            row = -1 * s_soc.sel(snapshot=t0) + float(eff_stand.at[t0, s]) * start_prev
            for coef, v in flows:
                if s in _sub(v, names):
                    row = row + float(coef.at[t0, s]) * v.sel(name=s, snapshot=t0)
            m.add_constraints(row, "=", float(rhs.at[t0, s]), name=f"{tag}-start")
            if not linkage:
                continue
            decay = (
                eff_stand[s].iloc[a : b + 1].cumprod()
            )  # D(t), from the day's start to t
            L = float(decay.iloc[-1])
            e_d = E.sel(name=s, day=d)
            delta = s_soc.sel(snapshot=t1) - L * e_d  # the day's own SOC change, Δ
            nxt = (
                E.sel(name=s, day=d + 1)
                if d + 1 < len(days)
                else (E.sel(name=s, day=0) if cyclic else None)
            )
            if nxt is not None:
                m.add_constraints(
                    nxt - L**w * e_d - _geom(L, w) * delta, "=", 0.0, name=f"{tag}-link"
                )
            if d == 0 and not cyclic:
                # As PyPSA: the first step starts from the initial SOC itself, with no standing loss on it.
                m.add_constraints(
                    float(eff_stand.at[t0, s]) * e_d,
                    "=",
                    float(static.at[s, init_attr]),
                    name=f"{MARKER}-{comp}-{s}-init",
                )
            k = w - 1.0
            if k <= 1e-9:
                continue
            # The day's last repeat in its month: soc[t] + D(t)·((L^k − 1)·E + g_k·Δ), within the SOC bounds.
            shift = (L**k - 1.0) * e_d + _geom(L, k) * delta
            day_sns = sns[a : b + 1]
            level = (
                s_soc.sel(snapshot=day_sns) + _along(decay.to_numpy(), day_sns) * shift
            )
            lo = _along(lo_pu[s].iloc[a : b + 1].to_numpy() * factor, day_sns)
            hi = _along(hi_pu[s].iloc[a : b + 1].to_numpy() * factor, day_sns)
            if isinstance(cap, float):
                m.add_constraints(level, ">=", lo * cap, name=f"{tag}-lower")
                m.add_constraints(level, "<=", hi * cap, name=f"{tag}-upper")
            else:
                m.add_constraints(level - lo * cap, ">=", 0.0, name=f"{tag}-lower")
                m.add_constraints(level - hi * cap, "<=", 0.0, name=f"{tag}-upper")
