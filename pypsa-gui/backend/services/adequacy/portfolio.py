"""
Phase 12c — the portfolio ELCC as a second opinion on the reserve margin.

Plan: docs/superpowers/plans/2026-09-03-fmea-phase12c-portfolio-elcc-v3.md
(v3.1 amendments A3–A9). The question: the reserve margin credits the
profile-bearing fleet by ``(1 − q) × mean(profile over the peak window)``;
what firm block would the sampler say that same group is worth, per
period, against its own loss-of-load? Two standards, neither a correction
of the other — the block carries three MW figures per period and no ratio.

Populations, capacity rules and refusals are the load-bearing part:

* **One population** (A3): the generators the membership walk admits whose
  ``p_max_pu`` COLUMN is informative (``copt.series_is_informative``), for
  BOTH halves — must-take farms (``kind="vre"``, un-netted from the residual)
  and profiled occurrence units (``kind="generator"``, set to 0 MW in place).
  A must-take with only a static value or no column stays an ELCC candidate
  on its own but is not in the portfolio; storage is out of scope.
* **Two capacity rules, and the rule for their disagreement** (A4): the
  engines' ``solved_capacity`` against the margin payload's vintage-aware
  built capacity, compared BY PARENT AGGREGATE per period (the restore
  writes the parent's ``p_nom_opt`` as the sum over vintages). A member
  with no payload row in a period, or a capacity-bearing GENERATOR row
  of the margin's that the snapshot does not know (storage rows are not
  checked — storage is out of scope), is an ``activity_mismatch`` (the engines
  ignore ``build_year``/``lifetime``; the margin masks them — a recorded
  MC-wide item); a disagreeing aggregate is ``capacity_basis_mismatch``;
  a payload whose network fingerprint differs from the snapshot's is
  ``stale_report``. Every refusal names what it saw and carries NO number.
* **Refusals are data** (A5): block-level ``ok | no_population |
  activity_mismatch | capacity_basis_mismatch | stale_report |
  margin_unavailable``; per period ``ok | unidentifiable | not_bracketed |
  no_contribution`` (a period where the group's availability is zero
  everywhere is a no-op removal, reported as such — never ``ok 0.0``).

Everything the worker needs is computed IN THE REQUEST from the network
(``portfolio_population``, ``network_fingerprint``); the worker sees plain
data and the frozen snapshot only (A9).
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, replace

import numpy as np

from services.adequacy.copt import _availability_mw, series_is_informative, solved_capacity
from services.adequacy.demand import loads_off
from services.adequacy.elcc import elcc_of_removal

#: The fingerprint's version tag. Bump whenever the fields hashed by
#: ``network_fingerprint`` change, so a payload written by an earlier
#: version is reported as such rather than as a changed network.
FINGERPRINT_VERSION = "v2"

#: rel tolerance for the by-parent capacity aggregate (A4).
_CAP_REL = 1e-9
_CAP_ABS = 1e-6


@dataclass(frozen=True)
class Member:
    kind: str            # "vre" | "generator"
    name: str
    capacity_mw: float   # max over the periods of the engines' per-period rule
    # Phase 12d: ``((label, c_P), …)`` — the capacity the engines give the
    # member in each period block (``services.adequacy.activity``); the
    # comparison with the margin is per period on this, not on the maximum.
    capacity_by_period: tuple = ()


# ── population (in-request) ────────────────────────────────────────────

def portfolio_population(n, inputs) -> dict:
    """
    ``{"members": [Member], "unbuilt": [names], "snapshot_names": set}`` —
    the profile-bearing population (A3) with the engines' capacity rule, and
    the full set of names the snapshot knows (for the activity check).

    ``inputs`` must have been snapshotted with ``vre_assets`` covering every
    must-take name whose column is informative (the route does that), or a
    must-take farm would be silently missing here.
    """
    from services.adequacy.activity import ActivityContext, block_capacity
    from services.adequacy.copt import must_take_generators

    gens = getattr(n, "generators", None)
    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    blocks = tuple(inputs.periods)

    def _informative(name) -> bool:
        return (p_max_pu_t is not None
                and name in getattr(p_max_pu_t, "columns", [])
                and series_is_informative(p_max_pu_t[name]))

    def _caps(cap_max: float, series) -> tuple:
        return tuple((str(label), block_capacity(cap_max, series, start, end))
                     for label, start, end in blocks)

    members: list[Member] = []
    unbuilt: list[str] = []
    must_take = list(must_take_generators(n))
    # Phase 12d: the must-take half's capacity per period comes from the
    # same function the walk and `snapshot_inputs` apply
    # (`ActivityContext.capacity_series`), so the member's `c_P` is the
    # capacity its preserved profile was built on.
    gen_ctx = (ActivityContext(n, "generators", blocks)
               if gens is not None and not gens.empty else None)
    for name in must_take:
        if name not in inputs.vre_profiles or not _informative(name):
            continue
        if gen_ctx is not None and name in gens.index:
            cap, series = gen_ctx.capacity_series(name, gens.loc[name])
        else:
            cap, series = 0.0, None
        if cap > 0.0:
            members.append(Member("vre", str(name), float(cap), _caps(cap, series)))
        else:
            unbuilt.append(str(name))
    for u in inputs.units:
        if getattr(u, "profile", None) is None:
            continue
        cap = float(u.capacity_mw)
        if cap > 0.0:
            members.append(Member("generator", str(u.name), cap,
                                  _caps(cap, getattr(u, "capacity_series", None))))
        else:
            unbuilt.append(str(u.name))
    # The two walks above run at the default `keep_zero_capacity=False`, so
    # a 0 MW row never reaches either half and `unbuilt` was unreachable
    # as first shipped (12c shipped-code review, finding 3). The unbuilt
    # names come from the SUPERSET walk instead: every generator the scope
    # tests admit whose column is informative and whose capacity is zero.
    from services.adequacy.copt import _membership_walk
    from services.carrier_kind import electric_buses
    buses = getattr(n, "buses", None)
    if buses is not None:
        elec = electric_buses(n)
        seen = {m.name for m in members} | set(unbuilt)
        for g, cap, _series, _row in _membership_walk(n, elec, keep_zero_capacity=True):
            if float(cap) <= 0.0 and str(g) not in seen and _informative(g):
                unbuilt.append(str(g))
    snapshot_names = set(must_take) | {str(u.name) for u in inputs.units} \
        | {str(s.name) for s in inputs.storage}
    return {"members": members, "unbuilt": unbuilt,
            "snapshot_names": snapshot_names}


def network_fingerprint(n) -> str:
    """sha256 over what the comparison depends on: generator names,
    carriers, capacities (``p_nom``, ``p_nom_opt``), activity, the RESOLVED
    outage parameters (rate, MTTR, source — half of every derate and the
    whole of the sampler's chain), every ``p_max_pu`` column, the load frame
    and static loads, storage sizes, and the snapshot weightings. Stamped
    on the margin payload at the report step and recomputed at request
    time; a difference is ``stale_report`` (A4, staleness). The outage
    half was missing as first shipped: a post-solve ``q`` edit — or outage
    data ADDED to a farm, flipping its kind — compared silently (12c
    shipped-code review, finding 1)."""
    h = hashlib.sha256()
    # Phase 12d: the digest is VERSIONED. The fields below changed in 12d
    # (`active`, storage build year / lifetime, the persisted vintage
    # breakdown), so every network's fingerprint moved — and
    # `last_reserve_margin` is persisted per project, so a report written
    # before the upgrade would otherwise be refused as "the network has
    # since changed", which is untrue. The prefix lets `portfolio_block`
    # tell the two apart and say which it is (shipped-code review,
    # finding 4).
    gens = getattr(n, "generators", None)
    if gens is not None and not gens.empty:
        # Phase 12d: the static `active` column too — the engines now mask
        # by it (E10).
        for col in ("p_nom", "p_nom_opt", "p_max_pu", "build_year", "lifetime", "active"):
            if col in gens.columns:
                h.update(col.encode())
                h.update(np.ascontiguousarray(
                    gens[col].to_numpy(dtype=np.float64, na_value=np.nan)).tobytes())
        h.update("\x1f".join(map(str, gens.index)).encode())
        if "carrier" in gens.columns:
            h.update("\x1f".join(map(str, gens["carrier"].to_numpy())).encode())
        try:
            from services.adequacy.occurrence import resolve_outage_params
            params = resolve_outage_params(n, "generators")
            for col in ("rate", "mttr_hours"):
                h.update(np.ascontiguousarray(
                    params[col].to_numpy(dtype=np.float64, na_value=np.nan)).tobytes())
            h.update("\x1f".join(map(str, params["source"].to_numpy())).encode())
        except Exception:                                     # noqa: BLE001
            h.update(b"\x1dno-outage-params")
    weights = getattr(n, "snapshot_weightings", None)
    if weights is not None and not getattr(weights, "empty", True):
        h.update(np.ascontiguousarray(
            weights.to_numpy(dtype=np.float64)).tobytes())
    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    if p_max_pu_t is not None and not p_max_pu_t.empty:
        for col in p_max_pu_t.columns:
            h.update(str(col).encode())
            h.update(np.ascontiguousarray(
                p_max_pu_t[col].to_numpy(dtype=np.float64)).tobytes())
    loads = getattr(n, "loads", None)
    if loads is not None and not loads.empty and "p_set" in loads.columns:
        h.update(np.ascontiguousarray(
            loads["p_set"].to_numpy(dtype=np.float64, na_value=np.nan)).tobytes())
    # Hashed only when a load is off: the fingerprint of a network with every
    # load on is unchanged.
    for name in loads_off(n):
        h.update(b"\x1dload_off" + name.encode())
    p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
    if p_set_t is not None and not p_set_t.empty:
        h.update(np.ascontiguousarray(
            p_set_t.to_numpy(dtype=np.float64)).tobytes())
    # E1-08: growth scales a constant load too. Whether a factor applies is the solver
    # config's, not known here, so each multi-period network with such a load is marked.
    from services.adequacy.demand import has_constant_loads
    if has_constant_loads(n):
        h.update(b"\x1dconstant-load-growth/1")
    su = getattr(n, "storage_units", None)
    if su is not None and not su.empty:
        for col in ("p_nom", "p_nom_opt", "max_hours", "build_year", "lifetime", "active"):
            if col in su.columns:
                h.update(col.encode())
                h.update(np.ascontiguousarray(
                    su[col].to_numpy(dtype=np.float64, na_value=np.nan)).tobytes())
    # AS-11: a StorageUnit's availability (p_max_pu, -p_min_pu) derates it
    # in the Monte Carlo; hashed only where it is not the default, so the
    # fingerprint of a network at full availability is unchanged.
    if su is not None and not su.empty:
        for attr, default in (("p_max_pu", 1.0), ("p_min_pu", -1.0)):
            if attr in su.columns:
                col = su[attr].to_numpy(dtype=np.float64, na_value=np.nan)
                if not np.all(col == default):
                    h.update(b"\x1dsu_" + attr.encode())
                    h.update(np.ascontiguousarray(col).tobytes())
            ts = getattr(getattr(n, "storage_units_t", None), attr, None)
            if ts is not None and not ts.empty and not (ts.to_numpy(dtype=np.float64) == default).all():
                for c in ts.columns:
                    h.update(b"\x1dsu_t_" + attr.encode() + str(c).encode())
                    h.update(np.ascontiguousarray(ts[c].to_numpy(dtype=np.float64)).tobytes())
    # AS-11: a split storage (Store + charger/discharger Links) is the same
    # battery in another layout; its sizes, efficiencies and vintages decide
    # the dispatch as a StorageUnit's do. Nothing is added without one, so
    # the fingerprint of a network without split storage is unchanged.
    from services.solver.split_storage import split_storage_tags
    tagged = split_storage_tags(n)
    if tagged is not None:
        for name in sorted(tagged.index):
            h.update(b"\x1dsplit_storage" + str(name).encode())
            if name in n.stores.index and "carrier" in n.stores.columns:
                h.update(b"carrier" + str(n.stores.at[name, "carrier"]).encode())
            rows = [(n.stores, name, ("e_nom", "e_nom_opt", "e_nom_extendable", "min_hours", "max_hours",
                                      "c_rate_max", "standing_loss", "build_year", "lifetime", "active"))]
            for link in (tagged.at[name, "charger"], tagged.at[name, "discharger"]):
                rows.append((n.links, link, ("p_nom", "p_nom_opt", "p_nom_extendable", "efficiency", "p_max_pu",
                                             "p_min_pu", "build_year", "lifetime", "active")))
            for frame, row, cols in rows:
                h.update(str(row).encode())
                if row not in frame.index:
                    continue
                if frame is n.links:        # the buses decide whether the storage is counted
                    h.update(f"{frame.at[row, 'bus0']}\x1f{frame.at[row, 'bus1']}".encode())
                for col in cols:
                    if col in frame.columns:
                        h.update(col.encode())
                        try:
                            v = float(frame.at[row, col])
                        except (TypeError, ValueError):
                            v = math.nan
                        h.update(np.float64(v).tobytes())
                for attr in ("p_max_pu", "p_min_pu"):   # time-varying, as the StorageUnit side is
                    ts = getattr(getattr(n, "links_t", None), attr, None)
                    if frame is n.links and ts is not None and row in ts.columns:
                        h.update(attr.encode() + b"_t")
                        h.update(np.ascontiguousarray(ts[row].to_numpy(dtype=np.float64)).tobytes())
    # DC chain 04: the battery role decides whether the Monte Carlo credits a
    # battery (`bess_roles.hourly_credit`), on a StorageUnit or on the Store
    # of a split one. Hashed only where a role is set, so the fingerprint of
    # a network without roles is unchanged.
    from services.solver.bess_roles import role_column
    for label, frame in (
        (b"\x1dbess_roles_su", su),
        (b"\x1dbess_roles_stores", getattr(n, "stores", None)),
    ):
        col = role_column(frame) if frame is not None else None
        if col is not None:
            h.update(label)
            h.update("\x1f".join(f"{i}={v}" for i, v in col.iloc[:, 0].items()).encode())
    _derived_store_roles(n, h)
    # The Links of one cable or transformer fail together, likewise.
    from services.adequacy.grid_connection import connection_groups
    if groups := connection_groups(n, n.links.index):
        h.update(b"\x1dphysical_connection" + repr(sorted(groups.items())).encode())
    # BATTERY-RELIEF-2: a battery's stated control, likewise only when entered.
    from services.adequacy.grid_connection import control_tags
    for label, tags in control_tags(n):
        h.update(b"\x1d" + label.encode() + tags.to_json().encode())
    # Phase 12d: the persisted vintage breakdown decides the engines'
    # per-period capacity; a breakdown that changes under an unchanged frame
    # (another solve) is a report the block must not compare against (E10).
    meta = getattr(n, "meta", None)
    vr = meta.get("vintage_results") if isinstance(meta, dict) else None
    if vr:
        import json
        h.update(b"\x1dvintage_results")
        h.update(json.dumps(vr, sort_keys=True, default=str).encode())
        # A block from before Links and Stores were read per period is out of date.
        if vr.get("Link") or vr.get("Store"):
            h.update(b"\x1dlinks_and_stores_by_period")
    return f"{FINGERPRINT_VERSION}:{h.hexdigest()}"


def _derived_store_roles(n, h) -> None:
    """DC chain 73b: the MC reads a split Store's role with `bess_roles.store_role`, so a role derived from the
    ``smoothing_tier`` flag decides its hourly credit as a set role does. Hashed after the role columns, only
    when a Store's role is derived, so a network with none keeps master's fingerprint. A contradiction is
    skipped here: the MC walk refuses it by name."""
    from services.solver import bess_roles

    stores = getattr(n, "stores", None)
    if stores is None or stores.empty:
        return
    derived = []
    for s in stores.index:
        try:
            role, source = bess_roles.store_role_source(stores, s)
        except ValueError:
            continue
        if source == bess_roles.DERIVED:
            derived.append(f"{s}={role}")
    if derived:
        h.update(b"\x1dbess_roles_stores_derived")
        h.update("\x1f".join(derived).encode())


# ── the group removal, per period ──────────────────────────────────────

def member_contributions(inputs, members) -> np.ndarray:
    """``(k, H)`` of ``a_{i,h}``: a must-take member's preserved
    ``profile × capacity``; a profiled unit's ``profile × capacity_mw``."""
    H = int(np.asarray(inputs.residual).shape[0])
    rows = []
    by_name = {u.name: u for u in inputs.units}
    for m in members:
        if m.kind == "vre":
            rows.append(np.asarray(inputs.vre_profiles[m.name], dtype=np.float64))
        elif m.kind == "generator":
            rows.append(_availability_mw(by_name[m.name], H))
        else:
            raise ValueError(f"portfolio member kind {m.kind!r} is not priceable")
    if not rows:
        return np.zeros((0, H), dtype=np.float64)
    return np.stack(rows)


def elcc_of_portfolio(inputs, members, *, seed, draws, cov_target: float = 0.05,
                      baseline=None, baseline_key=None, tol_mw=None,
                      max_draws: int | None = None, batch: int = 250,
                      stop_event=None, areas=(), cut_off=None,
                      **sim_kwargs) -> list[dict]:
    """
    One row per period label of ``inputs.periods``: the last-in credit of the
    whole group, priced against that period's LOLE (plan §3.2). The removal
    un-nets every vre member (``residual += Σ profile``) and excludes every
    generator member by position, in one ``elcc_of_removal`` call per period
    on ONE shared baseline and ONE shared Δ = 0 probe. The bracket top is the
    group's physical maximum in the period, ``max_{h∈P} Σ a_{i,h}`` — the
    dominance reason: a firm block of that size dominates the group hour by
    hour. A period where that maximum is zero is ``no_contribution``.

    Raises ``ValueError`` on an empty population: the block-level refusal
    is the caller's (``portfolio_block``), and pricing nothing as ``ok 0.0``
    is exactly what v2's review found the bare call would do.
    """
    members = list(members)
    if not members:
        raise ValueError("elcc_of_portfolio: empty population")
    contrib = member_contributions(inputs, members)
    total = contrib.sum(axis=0)
    vre_sum = np.zeros_like(total)
    exclude: set[int] = set()
    pos = {u.name: i for i, u in enumerate(inputs.units)}
    for m, row in zip(members, contrib):
        if m.kind == "vre":
            vre_sum = vre_sum + row
        else:
            exclude.add(pos[m.name])
    reduced = replace(inputs, residual=np.ascontiguousarray(inputs.residual + vre_sum))

    # ONE baseline (the caller's, keyed, or computed here once) and ONE Δ = 0
    # probe shared by every period: a single evaluation carries every
    # period's LOLE (A6 — the cost is n_periods × ~10 full evaluations plus
    # this baseline, and nothing is evaluated twice).
    from services.adequacy.elcc import _NEVER_CONVERGE, _without, cut_off_in, site_run, baseline_key as _key
    from services.adequacy.mc import MAX_DRAWS
    max_draws = MAX_DRAWS if max_draws is None else int(max_draws)
    if baseline is None:
        # stop_event is NEVER forwarded into mc_adequacy from here — see
        # its note: this baseline and every probe replay one batch sequence.
        baseline = site_run(inputs, areas, draws=draws, seed=seed, cov_target=cov_target,
                            max_draws=max_draws, batch=batch, stop_event=None,
                            **sim_kwargs)
        baseline_key = _key(inputs, draws=draws, seed=seed, cov_target=cov_target,
                            max_draws=max_draws, batch=batch, sim_kwargs=sim_kwargs,
                            areas=areas)
    n_fixed = int(baseline["n_samples"])
    # Phase 12e (shipped-code review, finding 6): BEFORE the shared Δ = 0
    # probe, not only between periods. That probe is a full `n_fixed`-draw
    # evaluation — minutes on a real study — and a run stopped before it
    # would otherwise pay for one it can never use: measured one complete
    # simulation with zero periods priced.
    if stop_event is not None and stop_event.is_set():
        return []
    zero_probe = site_run(
        _without(reduced, frozenset(exclude), frozenset()), areas, draws=draws, seed=seed,
        cov_target=_NEVER_CONVERGE, max_draws=n_fixed, batch=batch, stop_event=None,
        **sim_kwargs)

    rows: list[dict] = []
    for label, start, end in inputs.periods:
        # Phase 12e: between periods. A stopped run keeps the periods it
        # priced; `portfolio_block` marks the block `truncated` so a short
        # `periods` list is never mistaken for a complete one.
        if stop_event is not None and stop_event.is_set():
            break
        nameplate = float(np.max(total[start:end], initial=0.0)) if end > start else 0.0
        if not math.isfinite(nameplate) or nameplate <= 0.0:
            from services.adequacy.elcc import _lole_of
            always = cut_off_in(inputs, cut_off, label)
            rows.append({"period": str(label), "nameplate_mw": 0.0, "elcc_mw": None,
                         "elcc_share": None, "status": "no_contribution",
                         "reason": ("the group is available nowhere in this period "
                                    "(its summed availability is zero every hour), so "
                                    "removing it changes nothing and there is no "
                                    "credit to price"),
                         "baseline_lole_h": _lole_of(baseline, label) + always,
                         "baseline_lole_ci": tuple(float(v) + always for v in baseline["lole_ci"])})
            continue
        sizes = {m.name: float(x[start:end].max()) for m, x in zip(members, contrib)}
        row = elcc_of_removal(
            inputs, reduced=reduced, exclude=frozenset(exclude),
            nameplate_mw=nameplate, seed=seed, draws=draws,
            cov_target=cov_target, tol_mw=tol_mw, period=label,
            baseline=baseline, baseline_key=baseline_key,
            max_draws=max_draws, batch=batch, stop_event=stop_event,
            _zero_probe=zero_probe, areas=areas, cut_off=cut_off, member_mw=sizes,
            **sim_kwargs)
        rows.append({"period": str(label), **row})
    return rows


# ── the block: the comparison with the margin's own payload ────────────

def _parent(name: str) -> str:
    parent, sep, suffix = str(name).rpartition("@")
    if not sep:
        return str(name)
    try:
        int(suffix)
    except ValueError:
        return str(name)
    return parent


def portfolio_block(inputs, population: dict, *, margin_payload, snapshot_fingerprint,
                    seed, draws, cov_target, baseline, baseline_key,
                    stop_event=None, grid_side=frozenset(), margin_missing=None,
                    **sim_kwargs) -> dict:
    """
    The ``elcc_portfolio`` payload (A5): population, the comparison rows per
    period, and a status that names every refusal. ``margin_payload`` is the
    last solve's reserve-margin payload captured in the request (or None);
    ``snapshot_fingerprint`` is ``network_fingerprint(n)`` at request time.

    ``truncated`` (Phase 12e) says the run was stopped before every period was
    priced. It is a BOOLEAN beside the status, not a status of its own:
    ``status`` is already load-bearing on the success path — a block can be
    ``margin_unavailable`` and still carry period rows — so an ``aborted``
    status would erase a real disclosure, and the panel renders the periods it
    has regardless of it.

    ``grid_side`` (adequacy loops 03, GK A (25) C1) names the assets on the
    grid side of the import Link(s) the fleet splits at
    (``link_supply.grid_side_assets``). The margin credits them on its copper
    plate; the hub-side fleet does not hold them, so a margin row of theirs
    is left out of the "absent from the snapshot" check and named in
    ``notes`` instead. Every other absent row is still a mismatch.

    ``margin_missing``: why there is no ``margin_payload``, when it is not that
    the solve set no margin (dc-expert 02).
    """
    members: list[Member] = list(population.get("members") or [])
    unbuilt = list(population.get("unbuilt") or [])
    snapshot_names = set(population.get("snapshot_names") or ())
    block: dict = {
        "status": "ok",
        "reason": None,
        "population": {
            "members": [{"kind": m.kind, "name": m.name,
                         "capacity_mw": m.capacity_mw,
                         # Phase 12d: the capacity the engines gave the
                         # member in each period — what the comparison
                         # below actually uses, so a refusal's numbers are
                         # reproducible from the payload (shipped-code
                         # review, finding 9).
                         "capacity_by_period": [
                             {"period": str(p), "capacity_mw": float(c)}
                             for p, c in m.capacity_by_period]}
                        for m in members],
            "unbuilt": unbuilt,
            "n_vre": sum(1 for m in members if m.kind == "vre"),
            "n_generator": sum(1 for m in members if m.kind == "generator"),
        },
        "margin_available": margin_payload is not None,
        "periods": [],
        "truncated": False,
        "load_basis": "lp",
    }
    if not members:
        block.update(status="no_population",
                     reason=("no generator with both an informative availability "
                             "series and built capacity: nothing to price as a "
                             "portfolio" + (f" ({len(unbuilt)} unbuilt: "
                                            f"{', '.join(unbuilt[:10])})" if unbuilt else "")))
        return block

    credits: dict[str, dict] = {}
    if margin_payload is not None:
        payload_fp = margin_payload.get("fingerprint")
        if payload_fp != snapshot_fingerprint:
            old_version = not str(payload_fp or "").startswith(
                f"{FINGERPRINT_VERSION}:")
            block.update(
                status="stale_report",
                reason=(
                    # An unversioned (or older-versioned) fingerprint is not
                    # evidence the network changed — it is a report written
                    # before the engines learned to read it (shipped-code
                    # review, finding 4).
                    "the last solve's reserve-margin payload was written by an "
                    "earlier version of the adequacy engines, which described "
                    "the network differently; solve again before comparing"
                    if old_version else
                    "the last solve's reserve-margin payload describes a "
                    "network that has since changed (fingerprint "
                    f"{str(payload_fp)[:15]}… vs {snapshot_fingerprint[:15]}…); "
                    "solve again before comparing"))
            return block
        rows = list(margin_payload.get("assets") or [])
        by_period = {str(p.get("period")): p for p in (margin_payload.get("by_period") or [])}
        labels = [str(b[0]) for b in inputs.periods]
        activity: list[str] = []
        capacity: list[str] = []
        grid_rows: set[str] = set()
        for label in labels:
            rows_p = [r for r in rows if str(r.get("period")) == label
                      and str(r.get("kind")) == "generator"]
            names_p = {_parent(r.get("name")) for r in rows_p}
            for m in members:
                # Phase 12d: the engines' capacity IN THIS PERIOD. A member
                # the engines give 0 here (inactive by build year / lifetime)
                # and the margin has no row for is the two sides AGREEING —
                # its period row will be `no_contribution`; only a member
                # the engines count and the margin does not is a mismatch.
                c_p = float(dict(m.capacity_by_period).get(label, m.capacity_mw))
                mine = [r for r in rows_p if _parent(r.get("name")) == m.name]
                if not mine:
                    if c_p > 0.0:
                        activity.append(f"{m.name} has no margin row in {label}")
                    continue
                caps = [r.get("capacity_mw") for r in mine]
                if any(c is None for c in caps):
                    capacity.append(f"{m.name} in {label}: payload capacity unknown")
                    continue
                agg = float(sum(float(c) for c in caps))
                if not math.isclose(agg, c_p, rel_tol=_CAP_REL, abs_tol=_CAP_ABS):
                    capacity.append(f"{m.name} in {label}: margin {agg:.6g} MW vs "
                                    f"engines {c_p:.6g} MW")
            # A margin row the engines do not have is a mismatch only when
            # it carries capacity: an unbuilt extendable (0 MW) is in the
            # margin's walk (keep_zero_capacity) and legitimately absent from
            # the sampled fleet.
            credited = {_parent(r.get("name")) for r in rows_p
                        if float(r.get("capacity_mw") or 0.0) > 0.0}
            for nm in sorted(credited - snapshot_names):
                if nm in grid_side:
                    grid_rows.add(nm)
                    continue
                activity.append(f"margin row {nm} in {label} is absent from the snapshot")
        if grid_rows:
            block["notes"] = [
                "margin rows on the grid side of the import Link(s), left out "
                "of the comparison: " + ", ".join(sorted(grid_rows)),
                "two standards: the margin's derate and peak window are taken "
                "on the copper-plate group (grid side included), the ELCC "
                "against the hub-side residual; neither is rebased",
            ]
        if activity:
            block.update(status="activity_mismatch",
                         reason=("the margin and the engines disagree about who is "
                                 "present: " + "; ".join(activity[:8])
                                 + (" …" if len(activity) > 8 else "")))
            return block
        if capacity:
            block.update(status="capacity_basis_mismatch",
                         reason=("the margin's built capacity and the engines' "
                                 "solved capacity disagree: " + "; ".join(capacity[:8])
                                 + (" …" if len(capacity) > 8 else "")))
            return block
        member_names = {m.name for m in members}
        for label in labels:
            rows_p = [r for r in rows if str(r.get("period")) == label
                      and str(r.get("kind")) == "generator"
                      and _parent(r.get("name")) in member_names]
            gross = 0.0
            net = 0.0
            for r in rows_p:
                cap = float(r.get("capacity_mw") or 0.0)
                d = float(r.get("derate") or 0.0)
                dn = r.get("derate_net")
                gross += d * cap
                net += (float(dn) if dn is not None else d) * cap
            nw = (by_period.get(label) or {}).get("net_window") or {}
            credits[label] = {"credit_gross_mw": gross,
                              "credit_net_mw": net if nw.get("status") == "ok" else None}
    else:
        block["status"] = "margin_unavailable"
        block["reason"] = margin_missing or (
            "the last solve set no reserve margin, so there is "
            "nothing to compare the portfolio credit with; the "
            "ELCC rows stand alone")

    rows_out = elcc_of_portfolio(inputs, members, seed=seed, draws=draws,
                                 cov_target=cov_target, baseline=baseline,
                                 baseline_key=baseline_key,
                                 stop_event=stop_event, **sim_kwargs)
    for r in rows_out:
        c = credits.get(r["period"], {"credit_gross_mw": None, "credit_net_mw": None})
        r["credit_gross_mw"] = c["credit_gross_mw"]
        r["credit_net_mw"] = c["credit_net_mw"]
        r["baseline_lole_ci"] = list(r["baseline_lole_ci"])
    block["periods"] = rows_out
    # A short `periods` list must never read as a complete one.
    block["truncated"] = len(rows_out) < len(inputs.periods)
    return block
