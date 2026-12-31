"""PCS MVA and STATCOM coupling (AS-05).

The steady reactive need at the point of connection is met by two levers: PCS oversize S_x (MVA above the rated P
of a split storage, AS-02) and the steady slice Q_ss of a STATCOM. The STATCOM's dynamic slice Q_dyn is a separate
variable that no row here reads: AS-06 adds the Pst cut on it, and AS-04's Q_res uses its `q_dyn_mvar`. Keeping
Q_ss and Q_dyn apart means one Mvar is never counted in both the PQ and the Pst cut, the creep the prototype found
(`.scratch/datacenter-grid-readiness/research/prototype-as-loop/RESULTS.md`, section 3).

Tags (custom columns, so the rows survive the project's .nc round-trip and enter the input fingerprint):

  * `Store`: `pcs_r_max` (r, NaN = no oversize) and `pcs_capital_cost` (per MVA of S_x per year), on a split
    storage only. P is its charger p_nom, the AC-side MW (AS-02).
  * one grid-connection `Link` (bus0 grid, bus1 campus): `pq_x_pu`, `pq_pf`, `pq_s_n_mva`, `pq_p_cap_mw`,
    `pq_pf_req` and `statcom_capital_cost` (per Mvar per year). Q_load(t) is the reactive
    demand of the Loads that bus1 feeds, itself included (`load_reactive.behind`: stated, or by a power factor, LOAD-PF-2),
    and of the Links that draw power there, which follows their dispatch (`_drawn_by_links`).
  * optional on that Link: `pq_q_margin_mvar`, the sizing loop's PQ cut (AS-06), added to Q_load(t).

`_wrap_with_pcs_statcom` adds:

  * sx_cap, per store: S_x <= r x P. A PCS with no battery behind it (P = 0) carries no S_x, so its Mvar comes
    from Q_ss and is priced as a STATCOM;
  * abs_pos, abs_neg, per hour: a(t) >= p_tr(t) and a(t) >= -p_tr(t), with p_tr the Link's flow;
  * pq, per hour: Q_ss + sum_i c_i S_x,i - k_loss a(t) + tan(acos pf_req) p_tr(t) >= Q_load(t), with
    k_loss = x p_cap / (pf^2 S_n), the chord of the transformer's x (p / pf)^2 / S_n on |p| <= p_cap;
  * pcs_cost and statcom_cost: the capital costs of S_x and of Q_ss + Q_dyn in the objective, typed per year
    and charged x `fom_horizon_factor(n)` (years per modelled horizon), as the app charges typed annual costs.

c_i = sqrt(1 + 2 / r_i) is the chord of the PQ circle sqrt((P + S_x)^2 - P^2) on [0, r P]. The circle is
concave in S_x, so the chord is an inner bound: the LP credits PCS Q at rated P, the worst case, and never more
than the exact circle the forward check (`gridspine.static.campus_reactive`) uses. The PF allowance stays signed
on p_tr, so an export hour needs the loss and gets no allowance.

Several investment periods in one solve over the whole horizon (integrated-design 39): every row reads its own
period's hours. A converter's S_x counts in the periods its Store and its charger both stand in, never before
they are built or after they retire. The STATCOM is bought per period and stands from then on (the tags hold no
lifetime): its total Q_ss + Q_dyn never falls while the Link stands, and each period splits it anew between the
two slices; where the Link does not stand there is no pq row and no STATCOM. A size costs its typed annual cost
in every period it stands, times the period's objective weight, as PyPSA charges every other investment. An LP
over a part of the horizon that spans periods (the myopic look-ahead) is refused. A result over periods carries
`by_period`; `standing(n, period)` reads one of them.

After a successful solve `persist_solution` copies S_x, Q_ss and Q_dyn to the result columns (`pcs_s_x_opt` on the
Store, `statcom_q_ss_opt` and `statcom_q_dyn_opt` on the Link), which `cost_terms` reads for `cost_breakdown`.
A rolling or myopic run rebuilds the rows per LP, so the wrap reads each LP's sizes and the persisted size is the
largest over the LPs, its cost counted once (AS-14, owner decision AS14-MAX-1). Over investment periods that one
purchase runs on: each period counts the largest size up to it, for its years, as one solve over all periods does.

What the rows cannot hold is refused before the solve (`PcsStatcomRefusal`), never skipped: a skipped tag would
give a wrong size, not a no-op. Every limit is a generic engineering value marked "assumed" (SAGC-1).
"""
from __future__ import annotations

import math
import weakref
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from services import load_reactive
from services.period_utils import active_assets, period_years_map, years_for_period
from services.solver.periodized_costs import fom_horizon_factor
from services.solver.runtime import _safe_log

if TYPE_CHECKING:
    import pypsa

#: Custom `Store` columns of a PCS oversize.
STORE_COLUMNS = ("pcs_r_max", "pcs_capital_cost")
#: Custom `Link` columns of the PQ cut and the STATCOM.
LINK_COLUMNS = ("pq_x_pu", "pq_pf", "pq_s_n_mva", "pq_p_cap_mw", "pq_pf_req", "statcom_capital_cost")
#: Optional `Link` columns, part of the tags only where set, so a network without them keeps its fingerprint:
#: `pq_q_margin_mvar`, the sizing loop's PQ cut (AS-06), Mvar added to Q_load(t) in the pq row.
OPTIONAL_LINK_COLUMNS = ("pq_q_margin_mvar",)
#: The solved sizes, persisted by `persist_solution`. Never tags: they must stay out of `pcs_statcom_tags` and so
#: out of the input fingerprint.
RESULT_STORE_COLUMNS = ("pcs_s_x_opt",)
RESULT_LINK_COLUMNS = ("statcom_q_ss_opt", "statcom_q_dyn_opt")
#: The rows `_add_rows` builds (tests drop one at a time to show each is needed).
ROWS = ("sx_cap", "abs_pos", "abs_neg", "pq", "pcs_cost", "statcom_cost")


class PcsStatcomRefusal(ValueError):
    """The PCS/STATCOM rows cannot be built as tagged."""


def credit(r: float) -> float:
    """Mvar per MVA of PCS oversize under S_x <= r P: the chord sqrt(1 + 2 / r) of the PQ circle."""
    return math.sqrt(1.0 + 2.0 / r)


def tag_pcs(n: "pypsa.Network", store: str, *, r: float = 0.2, capital_cost: float) -> None:
    """Let split storage `store` carry a PCS oversize S_x <= r x P at `capital_cost` per MVA per year."""
    _set(n.stores, store, {"pcs_r_max": float(r), "pcs_capital_cost": float(capital_cost)}, STORE_COLUMNS)


def tag_pq_link(n: "pypsa.Network", link: str, *, x_pu: float, pf: float, s_n_mva: float, p_cap_mw: float,
                pf_req: float, statcom_capital_cost: float) -> None:
    """Make `link` (bus0 grid, bus1 campus) the transformer the per-hour PQ cut reads."""
    _set(n.links, link, {"pq_x_pu": x_pu, "pq_pf": pf, "pq_s_n_mva": s_n_mva, "pq_p_cap_mw": p_cap_mw,
                         "pq_pf_req": pf_req, "statcom_capital_cost": statcom_capital_cost}, LINK_COLUMNS)


def _set(frame: pd.DataFrame, name: str, values: dict, columns: tuple) -> None:
    for col in columns:
        if col not in frame.columns:
            frame[col] = np.nan
    for col, value in values.items():
        frame.at[name, col] = float(value)


def _tagged(frame: pd.DataFrame | None, columns: tuple) -> pd.DataFrame | None:
    """The rows of `frame` with any of `columns` set, or None."""
    if frame is None:
        return None
    present = [c for c in columns if c in frame.columns]
    if not present:
        return None
    mask = frame[present].notna().any(axis=1)
    return frame[mask] if mask.any() else None


def pcs_statcom_tags(n: "pypsa.Network") -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """(tagged stores, tagged links), each with only the tag columns, or None where nothing is tagged."""
    stores = _tagged(getattr(n, "stores", None), STORE_COLUMNS)
    links = _tagged(getattr(n, "links", None), LINK_COLUMNS)
    if links is not None:
        links = links.reindex(columns=list(LINK_COLUMNS) + [c for c in OPTIONAL_LINK_COLUMNS
                                                             if c in links.columns and links[c].notna().any()])
    return (None if stores is None else stores.reindex(columns=list(STORE_COLUMNS)), links)


def _loads_behind(n: pypsa.Network, link: str, period=None) -> pd.Index:
    """The loads the PQ Link's rows count: the ones on its bus1, the same in every period."""
    return n.loads.index[n.loads["bus"] == n.links.at[link, "bus1"]]


def _check(n: "pypsa.Network") -> tuple[pd.DataFrame, str] | None:
    """The tagged stores and the PQ Link, or None when nothing is tagged. Refuses what the rows cannot hold."""
    stores, links = pcs_statcom_tags(n)
    if stores is None and links is None:
        return None
    if links is None:
        raise PcsStatcomRefusal(f"store(s) {', '.join(stores.index)} carry a PCS oversize tag but no Link carries "
                                f"the PQ tags ({', '.join(LINK_COLUMNS)})")
    if len(links) > 1:
        raise PcsStatcomRefusal(f"links {', '.join(links.index)} all carry PQ tags; one grid connection is "
                                "supported")
    link = links.index[0]
    tags = links.loc[link]
    missing = [c for c in LINK_COLUMNS if not np.isfinite(tags[c])]
    if missing:
        raise PcsStatcomRefusal(f"link {link}: PQ tag(s) {', '.join(missing)} not set")
    bad = [c for c, ok in (("pq_x_pu", tags["pq_x_pu"] >= 0), ("pq_pf", 0 < tags["pq_pf"] <= 1),
                           ("pq_s_n_mva", tags["pq_s_n_mva"] > 0), ("pq_p_cap_mw", tags["pq_p_cap_mw"] > 0),
                           ("pq_pf_req", 0 < tags["pq_pf_req"] <= 1),
                           ("statcom_capital_cost", tags["statcom_capital_cost"] >= 0)) if not ok]
    margin = tags.get("pq_q_margin_mvar", np.nan)
    if not (np.isnan(margin) or (np.isfinite(margin) and margin >= 0)):
        bad.append("pq_q_margin_mvar")
    if bad:
        raise PcsStatcomRefusal(f"link {link}: {', '.join(f'{c} = {tags[c]:g}' for c in bad)} out of range")
    s = n.links.loc[link]
    if _loads_behind(n, link).empty:
        raise PcsStatcomRefusal(f"link {link}: bus1 {s['bus1']} carries no Load; the PQ Link must run grid (bus0) -> "
                                "campus (bus1)")
    p_nom = float(s["p_nom_max"] if s["p_nom_extendable"] else s["p_nom"])
    pu = n.get_switchable_as_dense("Link", "p_max_pu")[link].abs().max()
    pu = max(pu, n.get_switchable_as_dense("Link", "p_min_pu")[link].abs().max())
    reach = p_nom * pu
    if not reach <= tags["pq_p_cap_mw"] * (1 + 1e-9):
        raise PcsStatcomRefusal(f"link {link}: the flow can reach {reach:g} MW, beyond pq_p_cap_mw = "
                                f"{tags['pq_p_cap_mw']:g} MW, where the loss chord is no longer an upper bound")
    if stores is None:
        stores = pd.DataFrame(columns=list(STORE_COLUMNS))
    split = n.stores["min_hours"] if "min_hours" in n.stores.columns else pd.Series(np.nan, n.stores.index)
    for name, t in stores.iterrows():
        if not np.isfinite(split.get(name, np.nan)):
            raise PcsStatcomRefusal(f"store {name}: a PCS oversize needs a split storage (AS-02), whose charger "
                                    "p_nom is the rated P")
        if not (np.isfinite(t["pcs_r_max"]) and t["pcs_r_max"] > 0):
            raise PcsStatcomRefusal(f"store {name}: pcs_r_max = {t['pcs_r_max']:g} must be > 0")
        if not (np.isfinite(t["pcs_capital_cost"]) and t["pcs_capital_cost"] >= 0):
            raise PcsStatcomRefusal(f"store {name}: pcs_capital_cost = {t['pcs_capital_cost']:g} must be >= 0")
        if n.stores.at[name, "charger"] not in n.links.index:
            raise PcsStatcomRefusal(f"store {name}: its charger link is missing")
    chargers = n.stores.loc[stores.index, "charger"] if len(stores) else pd.Series(dtype=object)
    shared = chargers[chargers.duplicated(keep=False)]
    if len(shared):
        names = [f"“{s}”" for s in shared.index[shared == shared.iloc[0]]]
        raise PcsStatcomRefusal(f"Stores {', '.join(names[:-1])} and {names[-1]} share the charger "
                                f"“{shared.iloc[0]}”, so its extra converter size would count once for each of "
                                "them. Give each store its own charger.")
    return stores, link


def _wrap_with_pcs_statcom(network: "pypsa.Network", user_fn, log_queue=None):
    """Chain the PCS/STATCOM rows after `user_fn`. Returns `user_fn` unchanged when nothing is tagged; refuses
    (`PcsStatcomRefusal`) what the rows cannot hold, before the solve."""
    checked = _check(network)
    if checked is None:
        return user_fn

    def emit(msg: str) -> None:
        _safe_log(log_queue, f"[PQ] {msg}")

    lps = _SolvedLps()
    network._pcs_statcom_lps = lps

    def pcs_statcom_fn(n, snapshots):
        lps.read(n.model)
        if user_fn is not None:
            user_fn(n, snapshots)
        stores, link = _check(n)
        _add_rows(n, snapshots, stores, link, emit)
        lps.built(n.model, _period_of(snapshots), _standing_stores(n, periods_of(snapshots)))

    return pcs_statcom_fn


def _plain(period):
    return period.item() if hasattr(period, "item") else period


def periods_of(snapshots) -> list:
    """The investment periods `snapshots` span, in order; [None] on flat snapshots."""
    if not isinstance(snapshots, pd.MultiIndex):
        return [None]
    return [_plain(p) for p in snapshots.get_level_values(0).unique()]


def _period_of(snapshots):
    """The investment period an LP decides: its only one, or the first of several. None on flat snapshots."""
    return periods_of(snapshots)[0]


def hours_in(index, period) -> np.ndarray:
    """The positions in `index` of the hours of `period` (all of them for None)."""
    if period is None:
        return np.arange(len(index))
    return np.flatnonzero(index.get_level_values(0) == period)


def stands(n, component: str, name: str, period) -> bool:
    """Whether the asset is built and not retired in `period`, by the solve's rule (`period_utils.active_assets`)."""
    return bool(active_assets(n, component, period).get(name, False))


def store_stands(n, store: str, period) -> bool:
    """Whether a split storage's converter stands in `period`: its Store and its charger both do."""
    return stands(n, "Store", store, period) and stands(n, "Link", n.stores.at[store, "charger"], period)


def _standing_stores(n, periods: list) -> dict:
    """{period: [tagged stores whose converter stands in it]}."""
    stores, _ = pcs_statcom_tags(n)
    names = [] if stores is None else list(stores.index)
    return {p: [s for s in names if store_stands(n, s, p)] for p in periods}


class _SolvedLps:
    """The sizes each LP of one run solved, as plain numbers, in order, with its period (AS-14). A rolling or
    myopic run builds a new model per window or period and keeps only the last, so the LP built last is read at
    the first line of the next call, before anything is built (and the final one by `persist_solution`). The
    model is dropped as soon as it is read, so at most the solved model and the one being built are alive.

    `skipped` lists, 1-based, the LPs built but with no solution (a build PyPSA abandoned and retried); they are
    left out of the max and named in the cost note. A failed window or period fails the whole solve before
    anything is persisted (`_RollingWindowFailureCatcher`, the myopic status check)."""

    def __init__(self):
        self.solved: list[tuple[object, dict]] = []
        self.skipped: list[int] = []
        self.built_count = 0
        self._pending = None            # (model, period, standing stores) of the LP built last, not yet read
        self._last = None               # weakref to the model built last, to match it in `persist_solution`

    def built(self, model, period, stores: dict | None = None) -> None:
        self.built_count += 1
        self._pending = (model, period, stores)     # held until read: PyPSA drops its own reference at the next build
        self._last = weakref.ref(model)

    def is_last(self, model) -> bool:
        return self._last is not None and self._last() is model

    def read(self, current, *, final: bool = False) -> None:
        """Fold the LP built last into the record. `current` is the model now being built, whose own pending
        entry is never read then; `persist_solution` passes the solved final model with `final=True`."""
        if self._pending is None:
            return
        model, period, stores = self._pending
        if model is current and not final:
            return                      # this call's own model: it has no solution yet
        self._pending = None
        sol = _model_solution(model, stores)
        del model
        if sol is None:
            self.skipped.append(self.built_count)
        else:
            self.solved.append((period, sol))


def _p_nom(n, link: str):
    """The charger's p_nom: its LP variable when extendable, else the fixed value."""
    if bool(n.links.at[link, "p_nom_extendable"]):
        return n.model.variables["Link-p_nom"].sel(name=link)
    return float(n.links.at[link, "p_nom"])


def _add_rows(n, snapshots, stores: pd.DataFrame, link: str, emit) -> None:
    periods = periods_of(snapshots)
    if len(periods) > 1 and len(snapshots) != len(n.snapshots):
        raise PcsStatcomRefusal("The sizing of battery converters and the STATCOM works over several investment "
                                "periods only when all of them are solved at once, or one at a time. Under Solver "
                                "settings choose “Full LP”, or “Myopic foresight” with “Limited foresight” switched "
                                "off.")
    m = n.model
    t = n.links.loc[link]
    # Both costs are typed per year, like every annual capital_cost the GUI asks for; the LP charges them per
    # modelled horizon, as the periodized-cost fill does for the typed component columns, and in each period the
    # size stands, at the weight PyPSA gives the period's other investments.
    years = fom_horizon_factor(n)
    weight = {p: float(n.investment_period_weightings.at[p, "objective"]) if p is not None and n._multi_invest else 1.0
              for p in periods}
    k_loss = t["pq_x_pu"] * t["pq_p_cap_mw"] / (t["pq_pf"] ** 2 * t["pq_s_n_mva"])
    tan_req = math.tan(math.acos(t["pq_pf_req"]))
    link_on = [p for p in periods if stands(n, "Link", link, p)]
    q_all, loads, unread = load_reactive.behind(n, link)
    linked = load_reactive.link_terms(n, link, loads)
    n._pcs_statcom_loads = load_reactive.sizing_note(n, link, loads, unread)      # `persist_solution` keeps it
    if n._pcs_statcom_loads:
        emit(f"PCS/STATCOM: {n._pcs_statcom_loads}.")
    q_load = q_all.loc[snapshots]
    margin = float(t.get("pq_q_margin_mvar", np.nan))
    if np.isfinite(margin) and margin > 0:
        q_load = q_load + margin

    q_ss, q_dyn = (_statcom_size(m, name, periods, link_on) for name in ("Statcom-q_ss", "Statcom-q_dyn"))
    for before, after in zip(periods, periods[1:]):         # what is bought stays, for either slice
        if before in link_on and after in link_on:
            m.add_constraints(_at(q_ss, after) + _at(q_dyn, after) - _at(q_ss, before) - _at(q_dyn, before) >= 0,
                              name=f"Statcom-stays-{after}")
    abs_p = m.add_variables(lower=0, coords=[snapshots], name="PQ-abs_p")
    rows = 0
    if link_on:                     # PyPSA gives a Link that stands in none of the periods no flow variable
        p_tr = m.variables["Link-p"].sel(name=link)
        if "abs_pos" in ROWS:
            m.add_constraints(abs_p - p_tr >= 0, name="PQ-abs_pos")
            rows += 1
        if "abs_neg" in ROWS:
            m.add_constraints(abs_p + p_tr >= 0, name="PQ-abs_neg")
            rows += 1
    drawn = _drawn_by_links(n, snapshots, linked) if link_on and "pq" in ROWS else []
    cost = 0
    if "statcom_cost" in ROWS:
        for p in periods:
            cost = cost + years * weight[p] * float(t["statcom_capital_cost"]) * (_at(q_ss, p) + _at(q_dyn, p))
    on = _standing_stores(n, periods)
    built = [s for s in stores.index if any(s in names for names in on.values())]
    if built:
        idx = pd.Index(built, name="Store")
        s_x = m.add_variables(lower=0, coords=[idx], name="PCS-s_x")
        r = stores.loc[built, "pcs_r_max"].astype(float)
        if "pcs_cost" in ROWS:
            charged = pd.Series({s: years * sum(weight[p] for p in periods if s in on[p]) for s in built})
            cost = cost + (_as_array(charged * stores.loc[built, "pcs_capital_cost"].astype(float), idx) * s_x).sum()
        if "sx_cap" in ROWS:
            for name in built:
                p = _p_nom(n, n.stores.at[name, "charger"])
                m.add_constraints(s_x.sel(Store=name) - float(r[name]) * p <= 0, name=f"PCS-sx_cap-{name}")
                rows += 1
    if "pq" in ROWS:
        for period in link_on:
            hours = hours_in(snapshots, period)
            a = abs_p.isel(snapshot=hours)
            lhs = _at(q_ss, period) - k_loss * a + tan_req * p_tr.isel(snapshot=hours)
            if on[period]:
                here = pd.Index(on[period], name="Store")
                lhs = lhs + (_as_array(r.map(credit), here) * s_x.sel(Store=here)).sum()
            for q in drawn:
                lhs = lhs - q.isel(snapshot=hours)
            # On the LP's own snapshot coordinate: a period-level (MultiIndex) snapshot index cannot be renamed
            # to the single name "snapshot".
            rhs = a.lower.copy(data=q_load.to_numpy(dtype=float)[hours])
            m.add_constraints(lhs >= rhs, name="PQ-pq" if len(periods) == 1 else f"PQ-pq-{period}")
            rows += 1
    if not isinstance(cost, int):
        m.add_objective(m.objective.expression + cost, overwrite=True)
    emit(f"{rows} PCS/STATCOM rows on link {link} and {len(built)} store(s)")


def _drawn_by_links(n, snapshots, terms: list) -> list:
    """The Mvar that `load_reactive.link_terms` draw per hour, as terms of the LP. A Link that can run both ways draws
    max(0, per_mw x p): a variable that nothing in the LP gains from raising above that, and that is 0 in an hour
    where the Link feeds in, so feeding in never counts as Mvar supplied."""
    import xarray as xr
    p_all = n.model.variables["Link-p"]
    low, high = (n.get_switchable_as_dense("Link", c) for c in ("p_min_pu", "p_max_pu"))
    one_way, layers = {}, []            # {Link: Mvar per MW}; a second port of a Link needs a second layer
    for name, per_mw in terms:
        if name not in p_all.indexes["name"]:       # stands in none of the periods
            continue
        if min((per_mw * low[name]).min(), (per_mw * high[name]).min()) >= 0:
            one_way[name] = one_way.get(name, 0.0) + per_mw
            continue
        layer = next((x for x in layers if name not in x), None)
        if layer is None:
            layers.append(layer := {})
        layer[name] = per_mw

    def mvar(rates: dict):
        names = pd.Index(rates, name="name")
        rate = np.column_stack([r.loc[snapshots].to_numpy(dtype=float) for r in rates.values()])
        coords = {"snapshot": p_all.coords["snapshot"], "name": names}
        return xr.DataArray(rate, dims=["snapshot", "name"], coords=coords) * p_all.sel(name=names), names

    out = [mvar(one_way)[0].sum("name")] if one_way else []
    for i, layer in enumerate(layers):
        q, names = mvar(layer)
        drawn = n.model.add_variables(lower=0, coords=[snapshots, names], name=f"PQ-link_q-{i}")
        n.model.add_constraints(drawn - q >= 0, name=f"PQ-link_draws-{i}")
        out.append(drawn.sum("name"))
    return out


#: The dimension of a STATCOM size over several periods.
_PERIOD_DIM = "statcom_period"


def _statcom_size(m, name: str, periods: list, link_on: list):
    """One STATCOM slice: a single variable for one period, else one per period, 0 where the Link does not stand."""
    if len(periods) == 1:
        return m.add_variables(lower=0, upper=np.inf if link_on else 0, name=name)
    upper = pd.Series([np.inf if p in link_on else 0.0 for p in periods], pd.Index(periods, name=_PERIOD_DIM))
    return m.add_variables(lower=0, upper=upper, name=name)


def _at(size, period):
    """A STATCOM slice's size (variable or solved value) in `period`."""
    return size.sel({_PERIOD_DIM: period}) if _PERIOD_DIM in size.dims else size


def _as_array(series: pd.Series, idx: pd.Index):
    """`series` as a DataArray on `idx`, for a per-store coefficient."""
    import xarray as xr
    return xr.DataArray(series.reindex(idx).to_numpy(), coords=[idx])


def solution(n: "pypsa.Network") -> dict:
    """The solved S_x per store (MVA), Q_ss and Q_dyn (Mvar), read from the model after the solve. Over several
    periods Q_ss and Q_dyn are those of the period with the largest STATCOM, and `by_period` holds what stands in
    each: {period: {"q_ss", "q_dyn", "s_x"}}."""
    return _read_solution(n.model, _standing_stores(n, periods_of(n.snapshots)))


def standing(n: pypsa.Network, period=None) -> dict:
    """`solution(n)` as it stands in `period`: S_x of the converters built and not retired by then, and the
    STATCOM bought by then."""
    sol = solution(n)
    return sol["by_period"][period] if "by_period" in sol else sol


def _model_solution(m, stores: dict | None = None) -> dict | None:
    """`_read_solution(m, stores)`, or None when `m` holds no finite solution (not solved, or the solve failed)."""
    try:
        sol = _read_solution(m, stores)
    except Exception:  # noqa: BLE001 — linopy raises when the model was never optimized
        return None
    values = [sol["q_ss"], sol["q_dyn"], *sol["s_x"].tolist()]
    return sol if all(np.isfinite(v) for v in values) else None


def _read_solution(m, stores: dict | None = None) -> dict:
    q_ss, q_dyn = (m.variables[name].solution for name in ("Statcom-q_ss", "Statcom-q_dyn"))
    s_x = m.variables["PCS-s_x"].solution.to_pandas() if "PCS-s_x" in m.variables else pd.Series(dtype=float)
    if _PERIOD_DIM not in q_ss.dims:
        return {"q_ss": float(q_ss), "q_dyn": float(q_dyn), "s_x": s_x}
    by_period = {p: {"q_ss": float(_at(q_ss, p)), "q_dyn": float(_at(q_dyn, p)), "s_x": s_x.loc[names]}
                 for p, names in stores.items()}
    largest = max(by_period.values(), key=lambda at: at["q_ss"] + at["q_dyn"])
    return {"q_ss": largest["q_ss"], "q_dyn": largest["q_dyn"], "s_x": s_x, "by_period": by_period}


#: `n.meta` key naming what the persisted sizes cover: "horizon" (one LP sized the whole run) or
#: "max_over_solves" (rolling horizon or myopic: the largest size over the window or period LPs, AS-14).
#: "last_solve" is what a network persisted before AS-14 carries: the last LP's sizes only.
BASIS_KEY = "pcs_statcom_basis"
HORIZON_BASIS = "horizon"
MAX_BASIS = "max_over_solves"
LAST_SOLVE_BASIS = "last_solve"
#: `n.meta` keys: how many LPs the sizes are the max over; the LPs (1-based) built with no solution and left
#: out; and, on a network with investment periods, each cost's split {"statcom": [[period, share], ...],
#: "stores": {name: [[period, share], ...]}} (`_max_over`).
LPS_KEY = "pcs_statcom_lps"
SKIPPED_KEY = "pcs_statcom_skipped_lps"
PERIODS_KEY = "pcs_statcom_periods"
#: `n.meta` key: what the sizes assumed of the loads' reactive demand (`load_reactive.sizing_note`), absent for nothing.
LOADS_KEY = "pcs_statcom_loads"
#: `n.meta` key: what stands in each investment period, after one solve over all of them or one per period,
#: {"statcom": [[period, Mvar], ...], "stores": {name: [[period, MVA], ...]}}. A record without it (no periods,
#: or older) is read as before.
STANDING_KEY = "pcs_statcom_standing"
LAST_SOLVE_NOTE = "PCS/STATCOM sizes and cost are from the last solve only (rolling/myopic)"
#: A size at or below this (MVA or Mvar) counts as zero.
_ZERO_SIZE_TOL = 1e-6


def clear_solution(n: "pypsa.Network") -> None:
    """Blank the persisted sizes, so a solve that fails leaves none of the previous run's behind."""
    for frame, columns in ((n.stores, RESULT_STORE_COLUMNS), (n.links, RESULT_LINK_COLUMNS)):
        for col in columns:
            if col in frame.columns:
                frame[col] = np.nan
    for key in (BASIS_KEY, LPS_KEY, SKIPPED_KEY, PERIODS_KEY, STANDING_KEY, LOADS_KEY):
        n.meta.pop(key, None)


def _increments(values: list[tuple[object, float]]) -> list[list]:
    """[[period, share], ...]: the share of the largest value each period adds over the running max before it,
    Δ_k = max(0, v_k - max_{j<k} v_j), so the shares sum to 1 and the size is still costed once (GK A condition 3).
    Periods in LP order, repeated ones merged; a largest value of 0 books its (zero) cost in the first period."""
    top = max(v for _, v in values)
    if top <= _ZERO_SIZE_TOL:
        return [[values[0][0], 1.0]]
    out: dict = {}
    running = 0.0
    for period, v in values:
        delta = max(0.0, v - running)
        running = max(running, v)
        if delta > 0:
            out[period] = out.get(period, 0.0) + delta / top
    return [[p, share] for p, share in out.items()]


def _max_over(readings: list[tuple[object, dict]]) -> tuple[dict, dict]:
    """The largest S_x per store, Q_ss and Q_dyn over `readings` (period, solution), in LP order, and how each
    cost splits over the periods: one build at the largest size, each period paying what it adds over the
    running max before it (`_increments`). Q_ss and Q_dyn are maxed apart, so the pair can come from two LPs."""
    stores = pd.Index([]).append([sol["s_x"].index for _, sol in readings]).unique()
    s_x = pd.Series({s: max(float(sol["s_x"].get(s, 0.0)) for _, sol in readings) for s in stores}, dtype=float)
    out = {"q_ss": max(sol["q_ss"] for _, sol in readings), "q_dyn": max(sol["q_dyn"] for _, sol in readings),
           "s_x": s_x}
    # The STATCOM cost is on Q_ss + Q_dyn, each maxed apart: its increment in a period is the sum of theirs.
    statcom = {}
    for key in ("q_ss", "q_dyn"):
        for period, share in _increments([(p, sol[key]) for p, sol in readings]):
            statcom[period] = statcom.get(period, 0.0) + share * out[key]
    total = out["q_ss"] + out["q_dyn"]
    split = {"statcom": ([[p, v / total] for p, v in statcom.items() if v > 0] if total > _ZERO_SIZE_TOL
                         else [[readings[0][0], 1.0]]),
             "stores": {str(s): _increments([(p, float(sol["s_x"].get(s, 0.0))) for p, sol in readings])
                        for s in stores}}
    return out, split


def persist_solution(n: "pypsa.Network", basis: str = HORIZON_BASIS) -> list[str]:
    """Write the solved S_x (MVA, per tagged store) and Q_ss, Q_dyn (Mvar, on the PQ Link) to the result columns,
    so they outlive `n.model` and survive the project's .nc round-trip (AS-12). Called after a successful solve,
    with `basis` "max_over_solves" for a rolling or myopic one, which persists the largest size over its LPs
    (AS-14); clears the columns first, so a solve without the rows
    leaves no stale sizes. A network that never had the columns gains none unless the rows were built.

    A tagged store or Link whose variable is not in the model stays NaN, never 0; the returned warnings name it."""
    clear_solution(n)
    stores, links = pcs_statcom_tags(n)
    m = getattr(n, "model", None)
    if m is None or "Statcom-q_ss" not in m.variables:
        tagged = [*([] if stores is None else [f"store {s}" for s in stores.index]),
                  *([] if links is None else [f"link {k}" for k in links.index])]
        return [f"{t}: tagged for PCS/STATCOM but the solve built no rows for it; its size is left blank"
                for t in tagged]
    lps = getattr(n, "_pcs_statcom_lps", None)
    skipped: list[int] = []
    if lps is not None and lps.is_last(m):
        lps.read(m, final=True)
        readings, skipped = list(lps.solved), list(lps.skipped)
    else:
        readings = []
    warnings = []
    if not readings:  # rows built outside this wrap's record (by hand, or by an earlier wrap): this model alone
        readings = [(None, solution(n))]
        if basis == MAX_BASIS:
            warnings.append("the PCS/STATCOM sizes of the earlier windows or periods were not recorded; the "
                            "persisted sizes are the last LP's only")
    if basis != MAX_BASIS:
        readings, skipped = readings[-1:], []
    else:       # an LP that looked ahead over later periods decides only its own
        readings = [(p, sol["by_period"][p] if "by_period" in sol else sol) for p, sol in readings]
    sol, split = _max_over(readings)
    link = links.index[0]
    _set(n.links, link, {"statcom_q_ss_opt": sol["q_ss"], "statcom_q_dyn_opt": sol["q_dyn"]}, RESULT_LINK_COLUMNS)
    for store, s_x in sol["s_x"].items():
        _set(n.stores, store, {"pcs_s_x_opt": s_x}, RESULT_STORE_COLUMNS)
    n.meta[BASIS_KEY] = basis
    n.meta[LPS_KEY] = len(readings)
    if said := getattr(n, "_pcs_statcom_loads", None):
        n.meta[LOADS_KEY] = said
    if skipped:
        n.meta[SKIPPED_KEY] = skipped
    if basis != MAX_BASIS and isinstance(n.snapshots, pd.MultiIndex):
        n.meta[STANDING_KEY] = _standing_record(n, readings[0][1])
    elif n._multi_invest and all(p is not None for p, _ in readings):
        n.meta[STANDING_KEY] = _held_record(n, readings)
    elif any(p is not None for p, _ in [*split["statcom"], *(x for v in split["stores"].values() for x in v)]):
        n.meta[PERIODS_KEY] = split
    missing = [] if stores is None else [s for s in stores.index if s not in sol["s_x"].index]
    return warnings + [f"store {s}: tagged for a PCS oversize but the solve built no S_x for it; its size is left "
                       "blank" for s in missing]


def _standing_record(n, sol: dict) -> dict:
    """`STANDING_KEY`'s value for the one solve `sol` over the whole horizon."""
    by_period = sol.get("by_period") or {p: sol for p in periods_of(n.snapshots)}
    on = _standing_stores(n, list(by_period))
    return {"statcom": [[p, at["q_ss"] + at["q_dyn"]] for p, at in by_period.items()],
            "stores": {str(s): [[p, float(v)] for p in by_period if s in on[p]] for s, v in sol["s_x"].items()}}


def _held_record(n, readings: list[tuple[object, dict]]) -> dict:
    """`STANDING_KEY`'s value for one LP per period (`readings`, in order): each period holds the largest size up to
    it, Q_ss and Q_dyn each on its own as in `_max_over`, for as long as the converter or the grid Link stands."""
    on = _standing_stores(n, [p for p, _ in readings])
    link = pcs_statcom_tags(n)[1].index[0]
    q_ss = q_dyn = 0.0
    s_x: dict = {}
    statcom, stores = {}, {}
    for p, sol in readings:         # a period solved twice keeps its last entry
        q_ss, q_dyn = max(q_ss, sol["q_ss"]), max(q_dyn, sol["q_dyn"])
        statcom[p] = q_ss + q_dyn if stands(n, "Link", link, p) else 0.0
        for s in on[p]:
            s_x[s] = max(s_x.get(s, 0.0), float(sol["s_x"].get(s, 0.0)))
            stores.setdefault(str(s), {})[p] = s_x[s]
    return {"statcom": [[p, v] for p, v in statcom.items()],
            "stores": {s: [[p, v] for p, v in held.items()] for s, held in stores.items()}}


def _standing_read(n) -> dict | None:
    """The stored `STANDING_KEY` record; None when the network has none. One that cannot be read books nothing,
    and `cost_notes` says so."""
    if STANDING_KEY not in n.meta:
        return None
    raw = n.meta[STANDING_KEY]
    try:
        return {"statcom": [(p, float(v)) for p, v in raw["statcom"]],
                "stores": {str(s): [(p, float(v)) for p, v in rows] for s, rows in raw["stores"].items()}}
    except (TypeError, ValueError, KeyError, AttributeError):
        return {"statcom": [], "stores": {}, "unreadable": True}


def cost_notes(n: "pypsa.Network") -> list[str]:
    """What `cost_terms` leaves out or how it is based: tagged rows with no persisted size, and the max-over-LPs
    basis of a rolling or myopic run (the last-solve basis of a network persisted before AS-14)."""
    stores, links = pcs_statcom_tags(n)
    notes = []
    for frame, tagged, cols, what in ((n.stores, stores, RESULT_STORE_COLUMNS, "store"),
                                      (n.links, links, RESULT_LINK_COLUMNS, "link")):
        if tagged is None:
            continue
        sized = frame.reindex(columns=list(cols)).loc[tagged.index].notna().all(axis=1)
        notes += [f"{what} {name}: tagged for PCS/STATCOM but no solved size; its cost is not counted"
                  for name in sized.index[~sized]]
    if said := n.meta.get(LOADS_KEY):
        notes.append(f"PCS/STATCOM sizes: {said}")
    if (_standing_read(n) or {}).get("unreadable"):
        notes.append("the record of the PCS/STATCOM sizes per period cannot be read; their cost is not counted. "
                     "Run again")
    if n.meta.get(BASIS_KEY) == LAST_SOLVE_BASIS:
        notes.append(LAST_SOLVE_NOTE)
    if n.meta.get(BASIS_KEY) == MAX_BASIS:
        counted = ("each period counts the largest size up to it, for the years it stands for"
                   if STANDING_KEY in n.meta else
                   "the investment is counted once, at that size, each period paying what it adds over the periods "
                   "before it")
        notes.append(f"PCS/STATCOM sizes are the largest over {n.meta.get(LPS_KEY, '?')} LPs (rolling windows or "
                     "myopic periods), Q_ss and Q_dyn each on its own, so the pair can come from two LPs; "
                     f"{counted}. Each LP charged the size it chose for its own window or period, so this total "
                     "differs from the sum of the window objectives")
        skipped = n.meta.get(SKIPPED_KEY)
        if isinstance(skipped, list) and skipped and all(isinstance(i, (int, float)) and abs(i) < 1e6 for i in skipped):
            notes.append(f"PCS/STATCOM: {len(skipped)} LP(s) built with no solution (LP "
                         f"{', '.join(str(int(i)) for i in skipped)}, a build the solver retried) are not in the max")
    return notes


def cost_items(n: "pypsa.Network", weight=None) -> list[tuple[str, object, float]]:
    """The PCS and STATCOM cost of the persisted sizes, from the typed annual costs x `fom_horizon_factor(n)`, as
    `_add_rows` put them in the objective: (label, period, EUR) with label "PCS oversize" (per store) or
    "STATCOM", each only when its size is persisted. The period is the investment period the cost is booked in
    (None on flat snapshots).

    Over investment periods each size is charged in every period it stands, x `weight(period)`: the years the
    period stands for by default, as the cost breakdown counts every other asset; the objective comparison passes
    the weights the LP used. After one LP per period that is the largest size up to it (`_held_record`). Without
    periods, and on a record from before, the largest size's cost is counted once (AS14-MAX-1), split over the
    periods the size grew in."""
    if weight is None:
        years_map = period_years_map(n)

        def weight(period):
            return years_for_period(years_map, period)

    record = _standing_read(n)
    split = n.meta.get(PERIODS_KEY) or {}
    years = fom_horizon_factor(n)

    def book(label, unit_cost, size, held, shares):
        if record is not None:
            return [(label, p, years * unit_cost * float(v) * weight(p)) for p, v in held]
        return [(label, p, years * unit_cost * size * float(share)) for p, share in shares or [[None, 1.0]]]

    items = []
    stores = n.stores
    if all(c in stores.columns for c in ("pcs_s_x_opt", "pcs_capital_cost")):
        for name, s_x in stores["pcs_s_x_opt"].dropna().items():
            items += book("PCS oversize", float(stores.at[name, "pcs_capital_cost"]), float(s_x),
                          record and record["stores"].get(str(name), []),
                          (split.get("stores") or {}).get(str(name)))
    links = n.links
    if all(c in links.columns for c in (*RESULT_LINK_COLUMNS, "statcom_capital_cost")):
        for name, q in links[list(RESULT_LINK_COLUMNS)].dropna().iterrows():
            items += book("STATCOM", float(links.at[name, "statcom_capital_cost"]), float(q.sum()),
                          record and record["statcom"], split.get("statcom"))
    return items


def cost_terms(n: "pypsa.Network", weight=None) -> dict:
    """The PCS and STATCOM cost of the persisted sizes (`cost_items` summed per label): {"PCS oversize": EUR,
    "STATCOM": EUR}, each only when its size is persisted."""
    out: dict[str, float] = {}
    for label, _period, eur in cost_items(n, weight):
        out[label] = out.get(label, 0.0) + eur
    return out
