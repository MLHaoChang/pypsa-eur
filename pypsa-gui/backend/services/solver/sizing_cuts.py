"""The sizing loop's cuts as LP rows (AS-06).

The loop controller (`services.adequacy.sizing_loop`) keeps a cuts table; the runner writes it onto the network
copy it solves as tags, and `_wrap_with_sizing_cuts`, chained after the PCS/STATCOM rows (AS-05), reads them.
Cuts are never removed and only tighten, so each round's LP is the previous one's with a smaller feasible set.

Tags (custom columns, so the rows survive the project's .nc round-trip and enter the input fingerprint):

  * one grid-connection `Link` (bus0 grid, bus1 campus): `cut_import_cap_mw`, `cut_gfm_mva_min`,
    `cut_pst_rhs_mva`, and the Pst row's inputs `pst_swing_mw` (S + A, the envelope's worst phase),
    `pst_tan_phi_swing` (the load's reactive swing per MW, assumed until vendor data) and `pst_xr` (PoC X/R);
  * `Store`: `gfm_capable` (1 = a grid-forming split storage, AS-02).

`_wrap_with_sizing_cuts` adds, each only when its cut is set:

  * import_cap, per snapshot: p_tr(t) <= cut_import_cap_mw. It bounds the import flow at the PoC, never the
    transformer's p_nom, so a transformer the loop froze at a library size cannot contradict it;
  * gfm_floor: sum over `gfm_capable` stores k of P_k + S_x,k >= cut_gfm_mva_min, P_k the charger p_nom (AC
    MW) and S_x,k its PCS oversize (AS-05) when tagged: the ESCR cut, (S_sc + 1.2 GFM MVA) / P_n >= ESCR_min
    solved for the GFM MVA;
  * pst: P_res >= S + A - sum P_sm, Q_res >= tan phi_swing (S + A) - Q_dyn, P_res, Q_res >= 0 and
    cos psi P_res + sin psi Q_res <= cut_pst_rhs_mva, psi = atan(X/R). These are the AS-04 quantities of
    `services.adequacy.flicker_inputs` (`residual_swing`, `voltage_form_mva`); P_sm is AS-03's smoothing slice
    and Q_dyn AS-05's dynamic STATCOM slice, each 0 where its rows are not built. PCS Mvar and Q_ss are never
    in this row.

  * bess_floor (DC chain 73), one row per `cut_bess_*` floor: over the split Stores of its role group
    (`bess_group_stores`, by `bess_roles.store_role`), sum P_k, sum e_nom_k x (e_max_pu - e_min_pu) or
    sum (P_k + S_x,k) >= the floor: exactly what the four-stage table reads as held (`bess_held_lhs`). A floor
    with no store in its group, above what the group's caps reach, or on a time-varying usable window is refused.

The PQ cut is not a row here: it is AS-05's pq row with `pq_q_margin_mvar` added to Q_load(t). The smoothing
floors are `SolverConfig.envelope_floors` (AS-03). No row here carries a cost, so `pcs_statcom.cost_terms`
stays the whole PCS/STATCOM cost.

The Pst right-hand side (`pst_rhs_mva`) starts at d_lim x S_sc,min: d_lim the voltage change at which
gridspine's analytic Pst (`gridspine.static.flicker.pst`) meets the limit at the envelope's r changes per
minute, and S_sc,min = S_k'' / c_max, the IEC 60909 c factor (`gridspine.static.island_sc_seq.c_factor`). When
the forward pass still finds the voltage change d above d_lim, `tightened_pst_rhs` lowers it by the shortfall.

What the rows cannot hold is refused before the solve (`SizingCutsRefusal`). Every limit is a generic
engineering value marked "assumed" (SAGC-1).
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from services.adequacy.flicker_inputs import residual_swing, voltage_form_mva
from services.solver.envelope_floors import smoothing_by_period
from services.solver.pcs_statcom import LINK_COLUMNS as PQ_LINK_COLUMNS
from services.solver.pcs_statcom import _at, _p_nom, periods_of, stands
from services.solver.pcs_statcom import _tagged as _pq_tagged
from services.solver.runtime import _safe_log

if TYPE_CHECKING:
    import pypsa

#: Custom `Link` columns: the cuts and the Pst row's inputs.
#: `Network.meta`: the load swing of single investment periods (`tag_cuts`).
SWING_BY_PERIOD = "pst_swing_by_period"
LINK_COLUMNS = ("cut_import_cap_mw", "cut_gfm_mva_min", "cut_pst_rhs_mva", "pst_swing_mw", "pst_tan_phi_swing",
                "pst_xr")
#: Custom `Store` column: a grid-forming split storage.
STORE_COLUMNS = ("gfm_capable",)
#: DC chain 73: the BESS requirement floors per role group, on the same grid-connection Link. A tuple of their
#: own, so a network tagged before them keeps its `sizing_cuts_tags` hash (`bess_cut_tags` hashes these).
BESS_FLOORS = {"bess_load_p_mw": ("load_side", "power_mw"), "bess_load_e_mwh": ("load_side", "energy_mwh"),
               "bess_load_mva": ("load_side", "inverter_mva"), "bess_gen_p_mw": ("generation_side", "power_mw"),
               "bess_gen_e_mwh": ("generation_side", "energy_mwh"),
               "bess_gen_mva": ("generation_side", "inverter_mva")}
BESS_LINK_COLUMNS = tuple(f"cut_{k}" for k in BESS_FLOORS)
#: The cuts table key each Link column holds (`services.adequacy.sizing_loop.CUT_DIRECTIONS`).
CUT_COLUMNS = {"import_cap_mw": "cut_import_cap_mw", "gfm_mva_min": "cut_gfm_mva_min",
               "pst_rhs_mva": "cut_pst_rhs_mva", "pq_margin_mvar": "pq_q_margin_mvar",
               **{k: f"cut_{k}" for k in BESS_FLOORS}}
#: The rows `_add_rows` builds (tests drop one at a time to show each is needed).
ROWS = ("import_cap", "gfm_floor", "pst", "bess_floor")


class SizingCutsRefusal(ValueError):
    """The sizing cuts cannot be built as tagged."""


def pst_rhs_mva(pst_limit: float, changes_per_min: float, sk_mva: float, c_max: float | None = None) -> float:
    """d_lim x S_sc,min in MVA: d_lim (pu) the voltage change whose analytic Pst at `changes_per_min` equals
    `pst_limit`, S_sc,min = `sk_mva` / c_max. `c_max` defaults to gridspine's IEC 60909 c factor."""
    try:
        from gridspine.static import flicker as fl
        from gridspine.static.island_sc_seq import c_factor
    except ImportError as exc:  # pragma: no cover - build-shape branch
        raise SizingCutsRefusal(f"the Pst cut needs the grid study engine ({exc})") from exc

    c = c_factor(None, "max") if c_max is None else float(c_max)
    d_lim_pct = float(pst_limit) / fl.pst(1.0, float(changes_per_min))     # Pst is linear in d
    return d_lim_pct / 100.0 * float(sk_mva) / c


def pst_step_mva(swing_mw: float, p_sm_mw: float, q_dyn_mvar: float, tan_phi_swing: float, xr: float) -> float:
    """The Pst row's left side, cos psi P_res + sin psi Q_res, at solved P_sm and Q_dyn: AS-04's
    `residual_swing` and `voltage_form_mva` with S + A = `swing_mw`."""
    p_res, q_res = residual_swing(swing_mw, 0.0, p_sm_mw, tan_phi_swing, q_dyn_mvar)
    return voltage_form_mva(p_res, q_res, xr)


def gfm_mva_min(escr_min: float, p_n_mw: float, sk_mva: float, gfm_credit: float = 1.2) -> float:
    """The GFM MVA the ESCR cut asks for: (S_sc + credit x GFM MVA) / P_n >= escr_min solved for the GFM MVA,
    floored at 0. `gfm_credit` is the fault-current credit per MVA of grid-forming converter (assumed 1.2 pu)."""
    return max(0.0, (float(escr_min) * float(p_n_mw) - float(sk_mva)) / float(gfm_credit))


def tightened_pst_rhs(rhs: float | None, *, step_lp_mva: float, d_pct: float, d_lim_pct: float,
                      sk_min_mva: float) -> float:
    """rhs' = min(rhs, step_lp - (d - d_lim) / 100 x S_sc,min): the LP's own cos psi P_res + sin psi Q_res,
    less the MVA by which the forward pass found the voltage change d (%) over d_lim (%). Never looser."""
    new = float(step_lp_mva) - (float(d_pct) - float(d_lim_pct)) / 100.0 * float(sk_min_mva)
    return new if rhs is None else min(float(rhs), new)


def _set(frame: pd.DataFrame, name: str, values: dict) -> None:
    for col, v in values.items():
        if col not in frame.columns:
            frame[col] = np.nan
        frame.at[name, col] = float(v)


def tag_cuts(n: "pypsa.Network", link: str, cuts: dict, *, swing_mw: float | None = None,
             tan_phi_swing: float | None = None, xr: float | None = None, swing_by_period: dict | None = None) -> None:
    """Write the cuts table's LP keys (`CUT_COLUMNS`) and the Pst row's inputs onto `link`. ``swing_by_period``: the
    swing of single investment periods, where it differs from `swing_mw`; kept on the network, which here is the sizing
    loop's own copy."""
    unknown = sorted(set(cuts) - set(CUT_COLUMNS))
    if unknown:
        raise ValueError(f"unknown LP cut(s) {', '.join(unknown)}; the floors go in SolverConfig.envelope_floors")
    values = {CUT_COLUMNS[k]: v for k, v in cuts.items()}
    for col, v in (("pst_swing_mw", swing_mw), ("pst_tan_phi_swing", tan_phi_swing), ("pst_xr", xr)):
        if v is not None:
            values[col] = v
    _set(n.links, link, values)
    n.meta[SWING_BY_PERIOD] = {str(period): float(mw) for period, mw in (swing_by_period or {}).items()}


def pst_swing(n: "pypsa.Network", period, swing_mw: float) -> float:
    """The swing that the Pst row of ``period`` takes: its own where it has one, else `swing_mw`."""
    return (n.meta.get(SWING_BY_PERIOD) or {}).get(str(period), swing_mw)


def tag_gfm(n: "pypsa.Network", store: str, on: bool = True) -> None:
    """Flag split storage `store` as grid-forming (its P and S_x count toward the GFM floor)."""
    _set(n.stores, store, {"gfm_capable": 1.0 if on else 0.0})


def _tagged(frame: pd.DataFrame | None, columns: tuple) -> pd.DataFrame | None:
    rows = _pq_tagged(frame, columns)
    return None if rows is None else rows.reindex(columns=list(columns))


def sizing_cuts_tags(n: "pypsa.Network") -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    """(tagged stores, tagged links), each with only the tag columns, or None where nothing is tagged."""
    return _tagged(getattr(n, "stores", None), STORE_COLUMNS), _tagged(getattr(n, "links", None), LINK_COLUMNS)


def bess_group_stores(n: "pypsa.Network", group: str) -> list[str]:
    """The split Stores (a charger Link) in role group `group`, by `bess_roles.store_role`, the reader the
    four-stage table uses (`bess_four_stage.units_from_network`). A contradicting role is refused by name."""
    from services.adequacy.bess_four_stage import groups_of
    from services.solver.bess_roles import store_role

    if "charger" not in n.stores.columns:
        return []
    out = []
    for s in n.stores.index:
        if n.stores.at[s, "charger"] not in n.links.index:
            continue
        try:
            role = store_role(n.stores, s)
        except ValueError as exc:
            raise SizingCutsRefusal(str(exc)) from None
        if group in groups_of(role):
            out.append(str(s))
    return out


def _window(n, s: str) -> float:
    """The usable fraction the table reads, e_max_pu - e_min_pu (static only: a time-varying one is refused)."""
    return float(n.stores.at[s, "e_max_pu"]) - float(n.stores.at[s, "e_min_pu"])


def _cap(frame, name: str, attr: str) -> float:
    """The most `attr` can reach: its fixed value, or its `_max` when extendable."""
    ext = bool(frame.at[name, f"{attr}_extendable"])
    return float(frame.at[name, f"{attr}_max"] if ext else frame.at[name, attr])


def _bess_caps(n, key: str, stores: list[str]) -> float:
    """The largest held value the group's stores can reach for floor `key`."""
    from services.solver.pcs_statcom import STORE_COLUMNS as PCS_STORE_COLUMNS

    quantity = BESS_FLOORS[key][1]
    if quantity == "energy_mwh":
        return sum(_cap(n.stores, s, "e_nom") * _window(n, s) for s in stores)
    total = 0.0
    for s in stores:
        p = _cap(n.links, n.stores.at[s, "charger"], "p_nom")
        r = n.stores.at[s, PCS_STORE_COLUMNS[0]] if PCS_STORE_COLUMNS[0] in n.stores.columns else np.nan
        total += p * (1.0 + float(r)) if quantity == "inverter_mva" and pd.notna(r) else p
    return total


def _bess_refusals(n, link: str, tags: dict) -> None:
    for col, value in tags.items():
        key = col[len("cut_"):]
        if key not in BESS_FLOORS or value <= 0:
            continue
        group, quantity = BESS_FLOORS[key]
        stores = bess_group_stores(n, group)
        if not stores:
            raise SizingCutsRefusal(f"link {link}: {key} = {value:g} is set but no split Store is in the {group} "
                                    "group")
        if quantity == "energy_mwh":
            varying = [s for s in stores for a in ("e_min_pu", "e_max_pu")
                       if s in getattr(n.stores_t, a, pd.DataFrame()).columns]
            if varying:
                raise SizingCutsRefusal(f"link {link}: {key} reads a static usable window, but store(s) "
                                        f"{', '.join(sorted(set(varying)))} have a time-varying e_min_pu/e_max_pu")
        cap = _bess_caps(n, key, stores)
        if cap < value - 1e-9 * max(1.0, value):
            raise SizingCutsRefusal(f"link {link}: the {group} group's {key} floor {value:g} is above what its "
                                    f"stores can reach, {cap:g}")


def bess_cut_tags(n: "pypsa.Network") -> list[tuple[str, pd.DataFrame]]:
    """What the BESS floor rows read beyond PyPSA's inputs, as `_network_input_fingerprint` hashes it: the
    cut_bess_* columns of the one cut Link, and each split Store's role by `bess_roles.store_role` (the rows
    group by it). Empty when no Link carries a BESS floor, so a network without one hashes as before."""
    links = _tagged(getattr(n, "links", None), BESS_LINK_COLUMNS)
    if links is None:
        return []
    from services.solver.bess_roles import store_role

    stores = [s for s in n.stores.index if "charger" in n.stores.columns and n.stores.at[s, "charger"] in n.links.index]
    roles = pd.DataFrame({"role": [store_role(n.stores, s) for s in stores]}, index=pd.Index(stores, name="Store"))
    return [("sizing-cuts-bess/1", links), ("sizing-cuts-bess-roles/1", roles)]


def _gfm_stores(n) -> list[str]:
    if "gfm_capable" not in n.stores.columns:
        return []
    on = pd.to_numeric(n.stores["gfm_capable"], errors="coerce").fillna(0.0) > 0
    return [str(s) for s in n.stores.index[on]]


def _check(n: "pypsa.Network") -> tuple[str, dict] | None:
    """The cut Link and its finite tags, or None when nothing asks for a row. Refuses what the rows cannot hold."""
    stores, _ = sizing_cuts_tags(n)
    links = _tagged(getattr(n, "links", None), LINK_COLUMNS + BESS_LINK_COLUMNS)
    if "pq_q_margin_mvar" in n.links.columns:
        pq = n.links[[c for c in PQ_LINK_COLUMNS if c in n.links.columns]].notna().any(axis=1) \
            if any(c in n.links.columns for c in PQ_LINK_COLUMNS) else pd.Series(False, n.links.index)
        orphan = [str(k) for k, v in n.links["pq_q_margin_mvar"].items() if pd.notna(v) and not pq.get(k, False)]
        if orphan:
            raise SizingCutsRefusal(f"link(s) {', '.join(orphan)} carry pq_q_margin_mvar but not the AS-05 PQ tags "
                                    f"({', '.join(PQ_LINK_COLUMNS)}) the margin adds to")
    if links is None:
        return None
    if len(links) > 1:
        raise SizingCutsRefusal(f"links {', '.join(links.index)} all carry sizing cut tags; one grid connection is "
                                "supported")
    link = str(links.index[0])
    tags = {c: float(v) for c, v in links.loc[link].items() if pd.notna(v)}
    bad = [c for c, v in tags.items()
           if not math.isfinite(v) or v < 0 or (c == "pst_xr" and v <= 0)]
    if bad:
        raise SizingCutsRefusal(f"link {link}: {', '.join(f'{c} = {tags[c]:g}' for c in bad)} out of range")
    if "cut_pst_rhs_mva" in tags:
        missing = [c for c in ("pst_swing_mw", "pst_xr") if c not in tags]
        if missing:
            raise SizingCutsRefusal(f"link {link}: the Pst cut needs {' and '.join(missing)}")
    if "cut_gfm_mva_min" in tags and tags["cut_gfm_mva_min"] > 0:
        gfm = _gfm_stores(n)
        if not gfm:
            raise SizingCutsRefusal(f"link {link}: cut_gfm_mva_min is set but no Store is flagged gfm_capable")
        for s in gfm:
            if "charger" not in n.stores.columns or n.stores.at[s, "charger"] not in n.links.index:
                raise SizingCutsRefusal(f"store {s}: gfm_capable needs a split storage (AS-02) with a charger Link")
    _bess_refusals(n, link, tags)
    return link, tags


def _wrap_with_sizing_cuts(network: "pypsa.Network", user_fn, log_queue=None):
    """Chain the sizing-cut rows after `user_fn`; `user_fn` unchanged when no cut is set. Refuses
    (`SizingCutsRefusal`) what the rows cannot hold, before the solve."""
    checked = _check(network)
    if checked is None or not any(c.startswith("cut_") for c in checked[1]):
        return user_fn

    def emit(msg: str) -> None:
        _safe_log(log_queue, f"[SIZING] {msg}")

    def sizing_cuts_fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        link, tags = _check(n)
        _add_rows(n, snapshots, link, tags, emit)

    return sizing_cuts_fn


def pst_periods(n, link: str, snapshots=None) -> list:
    """The investment periods with a flicker limit: the load swings and the grid Link stands. Every one with the swing
    where the Link stands in none of them; ``[None]`` without periods. ``snapshots``: only the periods of these."""
    periods = periods_of(n.snapshots if snapshots is None else snapshots)
    if len(periods) == 1:
        return periods
    swings = [p for p in periods if p in smoothing_by_period(n)]
    return [p for p in swings if stands(n, "Link", link, p)] or swings


def pst_leaves_out_a_period(n) -> bool:
    """Whether a flicker limit with a reactive swing holds in some of the plan's investment periods only."""
    links = _tagged(n.links, LINK_COLUMNS)
    if links is None:
        return False
    held = links[links["cut_pst_rhs_mva"].notna() & (links["pst_tan_phi_swing"].fillna(0.0) != 0)]
    return any(len(pst_periods(n, link)) < len(n.investment_periods) for link in held.index)


def _add_rows(n, snapshots, link: str, tags: dict, emit) -> None:
    m = n.model
    rows = 0
    if "import_cap" in ROWS and "cut_import_cap_mw" in tags:
        p_tr = m.variables["Link-p"].sel(name=link)
        m.add_constraints(p_tr <= tags["cut_import_cap_mw"], name="Sizing-import_cap")
        rows += 1
    if "gfm_floor" in ROWS and tags.get("cut_gfm_mva_min", 0.0) > 0:
        lhs = 0
        s_x = m.variables["PCS-s_x"] if "PCS-s_x" in m.variables else None
        for s in _gfm_stores(n):
            lhs = lhs + _p_nom(n, n.stores.at[s, "charger"])
            if s_x is not None and s in s_x.indexes["Store"]:
                lhs = lhs + s_x.sel(Store=s)
        if isinstance(lhs, (int, float)):
            if lhs < tags["cut_gfm_mva_min"]:
                raise SizingCutsRefusal(f"the GFM stores are fixed at {lhs:g} MVA, below cut_gfm_mva_min = "
                                        f"{tags['cut_gfm_mva_min']:g}")
        else:
            m.add_constraints(lhs >= tags["cut_gfm_mva_min"], name="Sizing-gfm_floor")
            rows += 1
    if "pst" in ROWS and "cut_pst_rhs_mva" in tags:
        tan_phi = tags.get("pst_tan_phi_swing", 0.0)
        psi = math.atan(tags["pst_xr"])
        held = m.variables["EnvelopeFloor-p_smooth"] if "EnvelopeFloor-p_smooth" in m.variables else None
        by_period = smoothing_by_period(n)
        periods = pst_periods(n, link, snapshots)
        # Each period has its own residual pair: what its batteries leave of the active swing and its STATCOM of the
        # reactive one. The active part of one period never adds to the reactive part of another.
        for period in periods:
            tag, swing = "" if len(periods) == 1 else f"-{period}", pst_swing(n, period, tags["pst_swing_mw"])
            p_res = m.add_variables(lower=0, name=f"Sizing-p_res{tag}")
            q_res = m.add_variables(lower=0, name=f"Sizing-q_res{tag}")
            names = [] if held is None else [b for b in by_period.get("ALL" if period is None else period, [])
                                             if b in held.indexes["name"]]
            p_sm = held.sel(name=names).sum() if names else 0
            q = _at(m.variables["Statcom-q_dyn"], period) if "Statcom-q_dyn" in m.variables else 0
            m.add_constraints(p_res + p_sm >= swing, name=f"Sizing-pst_p_res{tag}")
            m.add_constraints(q_res + q >= tan_phi * swing, name=f"Sizing-pst_q_res{tag}")
            m.add_constraints(math.cos(psi) * p_res + math.sin(psi) * q_res <= tags["cut_pst_rhs_mva"],
                              name=f"Sizing-pst{tag}")
        rows += 3 * len(periods)
    if "bess_floor" in ROWS:
        rows += _bess_rows(n, m, tags)
    emit(f"{rows} sizing-cut rows on link {link}")


def _e_nom(n, store: str):
    if bool(n.stores.at[store, "e_nom_extendable"]):
        return n.model.variables["Store-e_nom"].sel(name=store)
    return float(n.stores.at[store, "e_nom"])


def bess_held_lhs(n, m, key: str, stores: list[str]):
    """The held value of floor `key` over `stores`, as the four-stage table reads it on the solved plant
    (`bess_four_stage._solved_p`, `_solved_e`, held inverter_mva): sum P (charger p_nom), sum e_nom x
    (e_max_pu - e_min_pu), or sum (P + S_x) with S_x the PCS oversize where the store has one."""
    quantity = BESS_FLOORS[key][1]
    s_x = m.variables["PCS-s_x"] if "PCS-s_x" in m.variables else None
    lhs = 0
    for s in stores:
        if quantity == "energy_mwh":
            lhs = lhs + _window(n, s) * _e_nom(n, s)
            continue
        lhs = lhs + _p_nom(n, n.stores.at[s, "charger"])
        if quantity == "inverter_mva" and s_x is not None and s in s_x.indexes["Store"]:
            lhs = lhs + s_x.sel(Store=s)
    return lhs


def _bess_rows(n, m, tags: dict) -> int:
    rows = 0
    for key in BESS_FLOORS:
        value = tags.get(f"cut_{key}", 0.0)
        if value <= 0:
            continue
        lhs = bess_held_lhs(n, m, key, bess_group_stores(n, BESS_FLOORS[key][0]))
        if isinstance(lhs, (int, float)):
            continue                     # every store fixed: `_bess_refusals` already showed it reaches the floor
        m.add_constraints(lhs >= value, name=f"Sizing-{key}")
        rows += 1
    return rows
