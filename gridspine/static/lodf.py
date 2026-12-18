"""DC sensitivities for the N-2 prune: PTDF, LODF, and double-outage flows.

Everything here is linear algebra over the DC model pandapower already builds
(``rundcpp`` leaves ``Bbus``, ``Bf`` and ``Pfinj`` in ``_ppc["internal"]``), so
a full year of single outages is one dense multiply per hour — which is what
lets N-1 severity rank all 8760 hours (task 8) while AC verifies only the
selected ones.

    PTDF        = Bf @ inv(Bbus)      (reference column zero)
    D[l, k]     = PTDF[l, from_k] - PTDF[l, to_k]
    LODF[l, k]  = D[l, k] / (1 - D[k, k]),   LODF[k, k] = -1
    f'_l        = f_l + LODF[l, k] f_k                          (single outage)
    [Δa, Δb]    = solve([[1, -L_ab], [-L_ba, 1]], [f_a, f_b])   (double outage)
    f'_l        = f_l + L_la Δa + L_lb Δb

ISLANDING IS DETECTED, NOT DIVIDED THROUGH. A radial branch has D[k,k] = 1 and
the LODF denominator vanishes; its column is NaN — never inf — and the branch
is flagged. A pair that islands only together makes the 2x2 system singular
and is reported as islanded. Both detections are proven against lightsim2grid's
AC connectivity over every one of case39's 1035 pairs.

Branch order is ``loadflow.branch_keys`` order — lines then transformers in
table order — which is also pandapower's ppc branch order (probed) and
lightsim2grid's id order, so a column index means the same thing in all three.
Every branch must be in service: pandapower drops dead branches from the ppc
and the columns would silently shift.

SERIES CAPACITORS (GC-01b; GC-01f slice 2c) are branches after the
transformers, in impedance order (``branch_keys``, pandapower's ppc impedance
rows). A capacitor's N-1 is its BYPASS, never its opening: its susceptance
goes to infinity, so the angle across it goes to zero and

    LODF[l, k]  = -D[l, k] / D[k, k],   LODF[k, k] = 1 / D[k, k] - 1

where row k is the corridor's total flow afterwards (the bypass switch's).
A bypass never islands. Refused by name: a capacitor whose loop has (almost)
no DC reactance left (series resonance: with ``x_k`` its reactance and
``Z_par`` the rest of the net's between its terminals, ``D[k, k] = Z_par /
(x_k + Z_par)``, refused when ``|x_k + Z_par| < RESONANCE_MARGIN x |Z_par|``,
i.e. ``|D[k, k]| > 1 / RESONANCE_MARGIN``; flows run toward infinity); a line
or transformer whose outage leaves such a loop, judged by the same margin on
the post-outage ``D'[k, k]`` (not islanding); and a capacitor whose terminals
a closed switch already joins, or a zero-reactance parallel path (another
capacitor cancelling a line) shorts (``|D[k, k]| < _ISLAND_TOL``: nothing to
bypass). Each refusal names only the branches that trip it. A pair with a capacitor in it is
solved on the transfers: an outage row keeps the branch's own flow at its
transfer, a bypass row keeps it at zero. A capacitor has no rating in the
net, so its ``rating_mva`` is NaN.

Flows are FROM/HV-side MW and ratings are FROM-side MVA (lines: sqrt(3) x
from-bus kV x max_i_ka x df x parallel; transformers: sn_mva x df x parallel),
so DC loading here is the DC analogue of ``contingency.branch_loading_pct``.

Imports pandapower (``static/``); never pypsa, never lightsim2grid.
"""
import copy
import dataclasses

import numpy as np
import pandapower as pp
import pandas as pd
from pandapower.pypower.idx_bus import BUS_TYPE, VA

from gridspine.schema.contracts import ContractError
from gridspine.schema.dc import DCSensitivities, validate_dc_sensitivities
from gridspine.static import series_caps as SC
from gridspine.static.loadflow import branch_keys

_ISLAND_TOL = 1e-8
#: Series resonance, per capacitor and unit-free: refused when its loop's net DC reactance
#: |x_k + Z_par| is below this fraction of the parallel path's |Z_par| (|D[k,k]| above its
#: inverse), or, for a line, when its outage leaves 1 - D[l,l] below it with the terminals still
#: connected. Probed on a two-branch loop, a bypass column matched rundcpp to 1e-10 MW at a
#: margin of 1e-5 and 2e-5 MW at 1e-10; the loop's flows are already 1e5x the load at 1e-5.
RESONANCE_MARGIN = 1e-5

N2_LEDGER = (
    "N-2 candidates are estimated with DC LODF before any AC solve: post-outage "
    "flows from the base-case DC solution and the line outage distribution "
    "factors; a pair is ISLANDED when either branch is radial (LODF denominator "
    "zero) or the pair's 2x2 system is singular — detected, never divided through",
    "the prune metric is the DC-estimated max loading over branches NOT already "
    "over their rating in the base case: case39 at hour 0 carries three lines "
    "above 100 % before any outage (L11 127.6 %, L21 127.1 %, L19 111.7 %, "
    "measured), so an absolute threshold keeps every pair and only NEW "
    "violations can be screened",
    "the prune threshold is MEASURED, not chosen: the full AC N-2 on the fixture "
    "is the ground truth, and the threshold is the largest value that keeps every "
    "pair which creates a violation the base case did not already have; pairs "
    "flagged by voltage alone are counted separately",
    "measured on case39 at hour 0 (2026-09-05): threshold 92.2 %, which prunes "
    "NOTHING — 520 of 561 connected pairs create a new AC violation, none by "
    "voltage alone, and the lowest DC estimate among them is the lowest over all "
    "pairs; the pairs at the bottom sit at 92 % in DC with no predicted new "
    "overload while AC finds one, so the DC blind spot on this fixture is "
    "UNDERESTIMATED loading on the critical branch, and no lossless prune exists",
)


@dataclasses.dataclass
class DCState:
    flows_mw: np.ndarray        # base-case from/HV-side MW, branch order
    ptdf: np.ndarray            # n_branch x n_bus, bus-table order, ref column zero
    lodf: np.ndarray            # n_branch x n_branch, NaN columns for islanding branches
    islanding: np.ndarray       # bool per branch
    rating_mva: np.ndarray      # from-side MVA rating per branch
    ref_bus: int                # position of the reference bus in bus-table order
    bus_names: list
    branch_keys: pd.DataFrame   # loadflow.branch_keys(net)
    bypass: np.ndarray          # bool per branch: a series capacitor, whose N-1 is its bypass
    transfer: np.ndarray        # D, n_branch x n_branch: flow on l per MW moved across k


def _ratings(net) -> np.ndarray:
    line, trafo = net.line, net.trafo
    l_df = line["df"].values if "df" in line.columns else 1.0
    l_par = line["parallel"].values if "parallel" in line.columns else 1.0
    vn_from = net.bus.loc[line["from_bus"].values, "vn_kv"].values
    line_mva = np.sqrt(3.0) * vn_from * line["max_i_ka"].values * l_df * l_par
    t_df = trafo["df"].values if "df" in trafo.columns else 1.0
    t_par = trafo["parallel"].values if "parallel" in trafo.columns else 1.0
    n_caps = len(SC.series_caps(net, live_only=False))
    return np.concatenate([line_mva, trafo["sn_mva"].values * t_df * t_par, np.full(n_caps, np.nan)])


def _check_caps(net) -> int:
    """The series-capacitor count; refuses by name what would shift the ppc rows."""
    imp = net.impedance
    caps = SC.series_caps(net, live_only=False)
    other = sorted(map(str, imp.loc[imp.index.difference(caps.index), "name"]))
    if other:
        raise ContractError(
            f"dc_base: impedance(s) {other} are not series capacitors; only a capacitor has a "
            "branch key, so their ppc rows would shift the LODF columns"
        )
    dead = sorted(map(str, caps.loc[~caps["in_service"].astype(bool), "name"]))
    if dead:
        raise ContractError(
            f"dc_base: series capacitor(s) {dead} out of service (bypassed); dc_base requires "
            "every branch in service, and a capacitor's bypass is its N-1 here"
        )
    joined = _switched_caps(net, caps)
    if joined:
        raise ContractError(
            f"dc_base: series capacitor(s) {joined} have their terminals joined by a closed switch "
            "already; there is nothing to bypass"
        )
    return len(caps)


def _switched_caps(net, caps) -> list:
    pairs = SC._switched(net)
    return sorted(str(r["name"]) for _, r in caps.iterrows() if frozenset((r["from_bus"], r["to_bus"])) in pairs)


def dc_base(net) -> DCState:
    n_caps = _check_caps(net)
    if not (net.line["in_service"].all() and net.trafo["in_service"].all()):
        raise ContractError(
            "dc_base requires every branch in service: pandapower drops dead "
            "branches from the ppc and the LODF columns would silently shift. "
            "Remove out-of-service branches from the contingency set instead."
        )
    w = copy.deepcopy(net)
    pp.rundcpp(w)
    ppc = w._ppc
    internal = ppc["internal"]
    bus = ppc["bus"]
    n_bus = bus.shape[0]
    Bbus = internal["Bbus"].toarray() if hasattr(internal["Bbus"], "toarray") else np.asarray(internal["Bbus"])
    Bf = internal["Bf"].toarray() if hasattr(internal["Bf"], "toarray") else np.asarray(internal["Bf"])
    Pfinj = np.asarray(internal.get("Pfinj", np.zeros(Bf.shape[0]))).ravel()
    n_lt = len(w.line) + len(w.trafo)
    n_branch = n_lt + n_caps
    if n_caps and tuple(w._pd2ppc_lookups["branch"].get("impedance", ())) != (n_lt, n_branch):
        raise ContractError(
            f"dc_base: the ppc impedance rows are {w._pd2ppc_lookups['branch'].get('impedance')}, "
            f"not ({n_lt}, {n_branch}) after the lines and transformers; the capacitor columns would shift"
        )
    if Bf.shape != (n_branch, n_bus):
        raise ContractError(f"DC model has {Bf.shape} but the net has {n_branch} branches x {n_bus} buses")

    ref_ppc = int(np.where(bus[:, BUS_TYPE] == 3)[0][0])
    keep = np.arange(n_bus) != ref_ppc
    Binv = np.zeros((n_bus, n_bus))
    try:
        Binv[np.ix_(keep, keep)] = np.linalg.inv(Bbus[np.ix_(keep, keep)])
    except np.linalg.LinAlgError:
        if not n_caps:
            raise
        names = sorted(map(str, SC.series_caps(net, live_only=False)["name"]))
        raise ContractError(
            f"dc_base: series resonance - the DC susceptance matrix is exactly singular; one of the "
            f"series capacitors {names} cancels its loop's reactance"
        ) from None
    ptdf_ppc = Bf @ Binv

    # ppc bus order -> bus-table order
    lookup = w._pd2ppc_lookups["bus"]
    ppc_of_pd = lookup[w.bus.index.values]
    ptdf = ptdf_ppc[:, ppc_of_pd]
    ref_pd = int(np.where(ppc_of_pd == ref_ppc)[0][0])

    flows_mw = (Bf @ np.deg2rad(bus[:, VA]) + Pfinj) * float(ppc["baseMVA"])

    keys = branch_keys(w)
    pos = {name: i for i, name in enumerate(w.bus["name"].values)}
    f_idx = np.array([pos[b] for b in keys["from_bus"]])
    t_idx = np.array([pos[b] for b in keys["to_bus"]])
    D = ptdf[:, f_idx] - ptdf[:, t_idx]           # D[l, k]
    bypass = np.arange(n_branch) >= n_lt
    dkk = np.diag(D)
    shorted = bypass & (np.abs(dkk) < _ISLAND_TOL)
    if shorted.any():
        names = sorted(f"{r.from_bus}-{r.to_bus}-{r.ckt}" for r in keys[shorted].itertuples(index=False))
        raise ContractError(
            f"dc_base: series capacitor(s) {names} sit across a parallel path with no DC reactance "
            f"(|D[k,k]| < {_ISLAND_TOL}, e.g. another capacitor cancelling a line); there is nothing to bypass"
        )
    refuse_resonance(
        "dc_base",
        net.impedance.loc[keys.loc[bypass, "element_index"], "name"],
        dkk[bypass],
    )
    denom = np.where(bypass, -dkk, 1.0 - dkk)
    _refuse_post_outage_resonance(net, keys, D, bypass, denom)
    islanding = ~bypass & (np.abs(denom) < _ISLAND_TOL)
    lodf = np.full_like(D, np.nan)
    live = ~islanding
    lodf[:, live] = D[:, live] / denom[live][None, :]
    lodf[live, live] = np.where(bypass[live], 1.0 / dkk[live] - 1.0, -1.0)

    return DCState(
        flows_mw=flows_mw, ptdf=ptdf, lodf=lodf, islanding=islanding,
        rating_mva=_ratings(w), ref_bus=ref_pd,
        bus_names=list(w.bus["name"].values), branch_keys=keys, bypass=bypass, transfer=D,
    )


def refuse_resonance(what: str, names, dkk) -> None:
    """
    Refuse by name each series capacitor whose loop resonates: ``dkk`` its
    ``D[k, k]`` (``names`` in the same order), refused when ``|D[k, k]| > 1 /
    RESONANCE_MARGIN`` or not finite (an exactly singular loop). Shared by
    ``dc_base`` and the PyPSA nodal export (GC-01f slice 6), ``what`` naming the
    caller.
    """
    hit = ~(np.abs(np.asarray(dkk, dtype=float)) <= 1.0 / RESONANCE_MARGIN)
    if hit.any():
        names = sorted(str(n) for n, h in zip(names, hit) if h)
        raise ContractError(
            f"{what}: series resonance - series capacitor(s) {names} cancel their loop's DC reactance "
            f"(|x_k + Z_par| below {RESONANCE_MARGIN:g} of the parallel path's, |D[k,k]| > "
            f"{1.0 / RESONANCE_MARGIN:g})"
        )


def _refuse_post_outage_resonance(net, keys, D, bypass, denom) -> None:
    """Refuse by name each (line or transformer l, capacitor k) where l's
    outage leaves k's loop resonating, judged as N1 in the post-outage net:
    ``D'[k,k] = D[k,k] + D[k,l] D[l,k] / (1 - D[l,l])`` above ``1 /
    RESONANCE_MARGIN``, compared multiplied out by ``|1 - D[l,l]|`` so that
    a radial outage (``D[k,l] = D[l,k] = 0``: it islands) never trips it; the
    bound is floored at ``_ISLAND_TOL`` for the rounding left there."""
    caps, lines = np.flatnonzero(bypass), np.flatnonzero(~bypass)
    if not len(caps):
        return
    dl = denom[lines][None, :]
    cross = D[np.ix_(caps, lines)] * D[np.ix_(lines, caps)].T
    lhs = np.abs(np.diag(D)[caps][:, None] * dl + cross)
    # floored at _ISLAND_TOL: a radial outage has 1 - D[l,l] = 0 and only rounding across it
    hits = np.argwhere(lhs > np.maximum(np.abs(dl) / RESONANCE_MARGIN, _ISLAND_TOL))
    if len(hits):
        pairs = sorted(
            f"{_key_of(keys, lines[b])} leaves {net.impedance.at[keys.iloc[caps[a]]['element_index'], 'name']}"
            for a, b in hits
        )
        raise ContractError(
            f"dc_base: series resonance after an outage - {pairs}: the capacitor's loop keeps no DC "
            f"reactance (|x_k + Z'_par| below {RESONANCE_MARGIN:g} of the post-outage parallel path's); "
            "this is not islanding"
        )


def _key_of(keys, k: int) -> str:
    r = keys.iloc[k]
    return f"{r['from_bus']}-{r['to_bus']}-{r['ckt']}"


def dc_loading_pct(state: DCState, flows_mw) -> np.ndarray:
    return np.abs(np.asarray(flows_mw, dtype=float)) / state.rating_mva * 100.0


def lodf_column(state: DCState, k: int) -> np.ndarray:
    if state.islanding[k]:
        raise ContractError(
            f"branch {k} ({_key(state, k)}) is radial: its outage islands the grid "
            "and its LODF column is undefined"
        )
    return state.lodf[:, k]


def n1_dc_flows(state: DCState, k: int) -> np.ndarray:
    col = lodf_column(state, k)
    out = state.flows_mw + col * state.flows_mw[k]
    if not state.bypass[k]:
        out[k] = 0.0  # a bypassed capacitor's row is its corridor's flow (the lodf diagonal)
    return out


def n2_dc_flows(state: DCState, a: int, b: int):
    """(post-outage flows, islanded). Flows are None when the pair islands."""
    if a == b:
        raise ContractError(f"a pair needs two distinct branches, got {a} twice")
    if state.islanding[a] or state.islanding[b]:
        return None, True
    if state.bypass[a] or state.bypass[b]:
        return _n2_on_transfers(state, a, b)
    L = state.lodf
    det = 1.0 - L[a, b] * L[b, a]
    if abs(det) < _ISLAND_TOL:
        return None, True
    M = np.array([[1.0, -L[a, b]], [-L[b, a], 1.0]])
    delta = np.linalg.solve(M, np.array([state.flows_mw[a], state.flows_mw[b]]))
    out = state.flows_mw + L[:, a] * delta[0] + L[:, b] * delta[1]
    out[a] = 0.0
    out[b] = 0.0
    return out, False


def _n2_on_transfers(state: DCState, a: int, b: int):
    """A pair with a series capacitor in it, solved on the transfers t moved
    across each member: an outage row's own flow equals its transfer (the
    branch then carries nothing), a bypass row's own flow is zero (no angle
    across it; the corridor's flow is -t, through the bypass)."""
    idx = [a, b]
    f, D = state.flows_mw, state.transfer
    A = D[np.ix_(idx, idx)].copy()
    for m, k in enumerate(idx):
        if not state.bypass[k]:
            A[m, m] -= 1.0
    if abs(np.linalg.det(A)) < _ISLAND_TOL:
        raise ContractError(
            f"pair {_key(state, a)} + {_key(state, b)}: the 2x2 transfer system is singular "
            "with a series capacitor's bypass in it"
        )
    t = np.linalg.solve(A, -f[idx])
    out = f + D[:, idx] @ t
    out[idx] -= t  # an outaged branch carries nothing; a bypassed corridor carries -t
    return out, False


def _key(state: DCState, k: int) -> str:
    r = state.branch_keys.iloc[k]
    return f"{r['from_bus']}-{r['to_bus']}-{r['ckt']}"


def to_sensitivities(state: DCState) -> DCSensitivities:
    """The engine-free artifact ``ranking/`` consumes; branch ids are the N-1
    contingency ids, built from the keys rather than parsed. Known edge: a net
    with a series capacitor is refused by name. The artifact has no bypass
    mask, and ranking divides by a rating a capacitor does not have
    (filed as GC-01m)."""
    if state.bypass.any():
        names = [_key(state, k) for k in np.flatnonzero(state.bypass)]
        raise ContractError(
            f"DC sensitivities artifact: series capacitor(s) {names} not carried yet "
            "(the artifact has no bypass mask, and ranking needs a rating a capacitor does not have)"
        )
    ids = [f"{r.from_bus}-{r.to_bus}-{r.ckt}" for r in state.branch_keys.itertuples(index=False)]
    return validate_dc_sensitivities(DCSensitivities(
        ptdf=state.ptdf, lodf=state.lodf, islanding=state.islanding, rating_mva=state.rating_mva,
        bus_names=list(state.bus_names), branch_ids=ids, ref_bus=state.ref_bus,
    ))
