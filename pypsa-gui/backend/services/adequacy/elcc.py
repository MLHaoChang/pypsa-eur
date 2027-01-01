"""
ELCC — effective load-carrying capability, by bisection at constant LOLE.

Design: docs/superpowers/specs/2026-08-28-sequential-mc-engine-spec.md §3
(including both **[v1.1]** amendments) and the T-elcc block of §6; plan
docs/superpowers/plans/2026-08-28-fmea-phase6-sequential-mc.md Task 4.

**The question.** "What is this battery worth in firm MW?" is the question the
COPT structurally cannot answer (no memory) and the LP proxy answers
optimistically (perfect foresight). ELCC is the honest form of it: the
LAST-IN CREDIT of a named existing asset — remove the asset, then find the
block of perfectly firm capacity that restores the system's baseline LOLE.
"Last-in" is not a detail: the credit is conditional on everything else that is
already built, which is why these numbers do not add up (see
``elcc_of_removal``'s note on non-additivity).

**Why the answer is a PREDICATE, not an equation.** On finitely many draws
``LOLE_reduced(Δ)`` is a monotone non-increasing STEP function of Δ: it moves
only when Δ crosses a level at which some (hour, draw)'s deficit changes sign.
Exact equality with the baseline is therefore ill-posed — generically no Δ
attains it. The spec's predicate is the smallest Δ with
``LOLE_reduced(Δ) ≤ LOLE_baseline``, and bisection on it converges to the step
edge, which is the answer a reliability engineer means by "restores the
baseline".

**Common random numbers are the load-bearing part, and they are fragile in
two different places.**

1. *At the sampler.* ``mc.sample_capacity`` keys every unit's RNG substream to
   its POSITION IN THE FULL FLEET, and a removed unit keeps its place with
   0 MW (``_without``), so removing an asset does not move any other asset's
   draws by a bit. That is what makes ``LOLE_reduced(Δ)`` monotone rather than
   monotone-plus-noise, and it is pinned by T-CRN in ``test_adequacy_mc.py``.
2. *At the aggregator.* **[v1.1]** ``mc.mc_adequacy``'s adaptive batching is
   CRN-HOSTILE: two evaluations that stop at different ``n_samples`` are
   averages over different sample sets, and the difference between them is
   noise of order ``1.96·sem`` — on the fixtures in the test module, several
   MW of Δ. So the baseline may adapt, and then EVERY candidate evaluation is
   pinned to the baseline's final ``n_samples`` at the same seed. The run
   with a grid side (``mc_zonal.zonal_mc_adequacy``) batches the same way.

**The site (E4-13).** Baseline and candidates run the site of the Monte Carlo
run: ``site_shortfall.for_credits`` gives it, ``site_run`` simulates it.

**Deviation from the letter of §3 [v1.1], recorded (spec > plan, and a
deviation needs a reason, not a silent fix).** The spec writes the pinned
evaluation as ``mc_adequacy(draws=N, max_draws=N, seed=seed, ...)`` — a SINGLE
batch of N. That couples the candidates to each other but NOT to the baseline
whenever the baseline needed more than one batch, because ``mc_adequacy``
derives batch k's seed by spawning the k-th child of ``SeedSequence(seed)``: a
single batch of 750 draws consumes child 0 only, while an adaptive baseline of
500 + 250 consumed children 0 and 1. The baseline LOLE is the RIGHT-HAND SIDE
of the predicate, so a baseline drawn from a different sample set reintroduces
exactly the noise the amendment exists to remove — and would, for instance,
make ``LOLE_reduced(nameplate) > LOLE_baseline`` (a spurious
``not_bracketed``) a coin flip. This module therefore REPLAYS the baseline's
batch sequence instead: same ``draws``, same ``batch``, ``max_draws = N``, and
a never-satisfiable ``cov_target`` so the run cannot stop early. That
reproduces the baseline's batch sizes and hence its children exactly, so the
candidates are bit-identical to the baseline AND to each other. When the
baseline converges in its first batch (the common case) the two formulations
are the same call. The spec's requirement — "every candidate evaluation runs
at the baseline's final n_samples with the same seed" — is met either way.

**What ``not_bracketed`` is.** With the above discipline it is a TRIPWIRE, not
an expected outcome: at Δ = nameplate the reduced system's post-firm capacity
dominates the baseline's in every hour of every draw (a two-state unit
contributes ``c·state ≤ c``; a store delivers at most ``p_nom`` and only ever
charges out of surplus, so its removal can never help; a must-take profile
contributes at most ``max(profile)``), so on identical draws the top probe
cannot fail. If it does fail, the draws diverged. The status is kept, and
tested, because the alternative — extrapolating past the nameplate — invents
credit the bracket never priced (spec §3: exceedance rejected in v1).

**For the endpoint (spec §§3–4).** Exceptions are the route's status codes:
``KeyError`` → 404 (unknown asset), ``ValueError`` → 422 (unknown kind, a
must-take request for an occurrence-bearing name, a bad tolerance).
``MAX_ELCC_ASSETS`` is exported for the route to enforce on the request body;
it is not enforced here because this function prices ONE asset. Every returned
row carries the same nine keys whatever the outcome — a payload whose shape
depends on the answer is a payload the panel has to branch on.
"""
from __future__ import annotations

import hashlib

import logging
import math
from dataclasses import fields, is_dataclass, replace
from functools import partial

import numpy as np

from services.adequacy.mc import MAX_DRAWS, mc_adequacy, relief_key

logger = logging.getLogger(__name__)

# Spec §3. A product cap on the study, enforced at the route: each asset costs
# a baseline plus ~10 full MC evaluations, so ten assets is already a hundred
# simulations of a job the user is watching a spinner for.
MAX_ELCC_ASSETS = 10

# A CoV target no run can satisfy: ``mc._cov`` returns 0.0 for a
# zero-mean/zero-spread batch and ``inf`` otherwise, and neither is ≤ −1. This
# is how a candidate evaluation is pinned to a draw count instead of a
# convergence criterion (see the module docstring on the [v1.1] amendment).
_NEVER_CONVERGE = -1.0

# Bisection on [0, nameplate] to a tolerance of at least 0.5 MW needs
# ceil(log2(nameplate/tol)) steps — 12 for a 2 GW asset at 0.5 MW. The guard is
# a loop-safety net, not a policy: it can only trip if tol is denormal.
_MAX_BISECTION_STEPS = 64

_KINDS = ("generator", "storage_unit", "vre")


def unit_nameplate_mw(u) -> float:
    """The capacity a firm block must bracket for one sampled unit: its
    nameplate, or for a profiled unit (Phase 12c-pre) its best hour
    ``max_h(profile_h) × cap`` — never a ``(1−q)``-derated figure. With a
    capacity series (Phase 12d) it is the best ACTIVE hour,
    ``max_h(profile_h × c_h)``: a unit built in one period brackets at its
    full size there, not at a horizon average (E9)."""
    prof = getattr(u, "profile", None)
    cs = getattr(u, "capacity_series", None)
    if prof is None and cs is None:
        return float(u.capacity_mw)
    if cs is None:
        arr = np.asarray(prof, dtype=np.float64)
        finite = arr[np.isfinite(arr)]
        peak = float(finite.max()) if finite.size else 0.0
        nameplate = max(peak, 0.0) * float(u.capacity_mw)
    else:
        arr = np.asarray(cs, dtype=np.float64)
        if prof is not None:
            arr = np.asarray(prof, dtype=np.float64) * arr
        finite = arr[np.isfinite(arr)]
        nameplate = max(float(finite.max()) if finite.size else 0.0, 0.0)
    # The product, not only the peak, must be finite: a non-finite nameplate
    # is not JSON and brackets nothing (shipped-code review, finding 1).
    return nameplate if math.isfinite(nameplate) else 0.0


def elcc_candidates(n, cfg=None, island=None) -> list[dict]:
    """
    Every asset in ``n`` whose capacity credit this module can price, as
    ``[{kind, name, nameplate_mw}, …]`` sorted by nameplate DESCENDING with
    ties broken by name.

    **Agreement by construction is the entire contract.** This list is what a
    picker offers; the names come back as ``elcc_assets`` on
    ``POST /results/mc`` and every one of them must resolve. So membership is
    not re-derived here — it is READ OFF the very structures the run itself
    resolves against:

    * ``kind="generator"`` — the occurrence-bearing units of the sampled
      fleet (``link_supply.assemble_fleet``), i.e. ``inputs.units``, which is
      exactly the list ``_resolve`` scans for a generator name. A sampled
      supplying Link is one of them, as ``link:<name>``. Nameplate =
      ``capacity_mw``.
    * ``kind="storage_unit"`` — the storage rows ``snapshot_inputs`` built,
      i.e. ``inputs.storage``, the list ``_resolve`` scans by name.
      Nameplate = ``p_nom_mw``.
    * ``kind="vre"`` — the must-take generators (``copt.must_take_generators``,
      the complement of the unit branch in the SAME membership walk), passed
      straight back into ``snapshot_inputs`` as ``vre_assets`` so the profile
      whose peak we report is bit-for-bit the profile ``_resolve`` un-nets.
      Nameplate = the PEAK must-take contribution over the horizon — the
      bracket top the bisection actually prices, not the installed capacity
      (spec §3 [v1.2]).

    A must-take generator whose peak contribution is ZERO is EXCLUDED: an
    all-zero profile contributes nothing to net out, so there is no credit to
    measure, and ``_resolve`` would hand the bisection a degenerate ``[0, 0]``
    bracket whose only possible answer is 0 MW. Offering it would spend a
    baseline plus a bracket probe to print a number that is a property of the
    missing profile, not of the asset.

    Cheap and read-only: one snapshot, no sampling. The caller holds the
    PyPSAService lock for the duration (same discipline as ``post_mc``).
    """
    from services.adequacy.copt import must_take_generators
    from services.adequacy.link_supply import (
        assemble_fleet,
        fleet_side,
        loop_scope,
    )

    # Adequacy loops 03: the fleet `start_mc` samples — the hub side of a
    # trusted import Link, with the Link (``link:<name>``) as a unit — so a
    # sampled Link is offered as a generator and a grid-side asset is not.
    scope = loop_scope(n)
    side = fleet_side(n, scope)
    must_take = must_take_generators(side)
    inputs = assemble_fleet(n, scope, side=side, vre_assets=must_take, cfg=cfg,
                            island=island)

    # Phase 12c-pre: a profiled unit's nameplate for the bracket is its
    # best hour, max_h(a_{i,h}) — the firm block then dominates the unit
    # hour by hour and the dominance tripwire holds; a (1−q)-derated peak
    # would make `not_bracketed` reachable on the unit's best hour. A
    # zero-peak profile has nothing to price and is excluded, as the vre
    # branch below excludes it — and so is a unit folded to zero capacity by
    # a static `p_max_pu` of 0 (IEEE 39-bus review, N-h). The exclusion used
    # to require a profile, so the folded unit was offered in the picker at
    # 0 MW: a candidate whose credit is 0 by construction and whose study is
    # a run for nothing.
    rows: list[dict] = []
    for u in inputs.units:
        nameplate = unit_nameplate_mw(u)
        if nameplate <= 0.0:
            continue
        rows.append({"kind": "generator", "name": str(u.name),
                     "nameplate_mw": nameplate})
    rows += [
        {"kind": "storage_unit", "name": str(s.name),
         "nameplate_mw": float(s.p_nom_mw)}
        for s in inputs.storage
    ]
    for name in must_take:
        profile = inputs.vre_profiles.get(name)
        if profile is None:               # renamed between the two reads
            continue
        peak = float(np.asarray(profile, dtype=np.float64).max(initial=0.0))
        if peak <= 0.0:
            continue                      # see the docstring: nothing to price
        rows.append({"kind": "vre", "name": str(name), "nameplate_mw": peak})

    # Descending nameplate puts the assets whose credit moves the answer at the
    # top of a list the user may only tick MAX_ELCC_ASSETS of; the name
    # tie-break makes the order stable across requests rather than an artefact
    # of the component frames' insertion order.
    rows.sort(key=lambda r: (-r["nameplate_mw"], r["name"]))
    return rows


def default_tol_mw(nameplate_mw) -> float:
    """``max(0.5, 0.001·nameplate)`` (spec §3).

    RELATIVE, so a 5 GW nuclear unit is not bisected to half a megawatt (each
    halving is a full MC evaluation; 0.1 % is ~10 steps, 0.5 MW would be ~13).
    With an ABSOLUTE FLOOR, so a 10 MW asset is not "resolved" to 10 kW — a
    precision the sampler's own resolution floor cannot support and which would
    read as false confidence in the payload.
    """
    nameplate = float(nameplate_mw)
    if not math.isfinite(nameplate):
        raise ValueError(f"nameplate {nameplate_mw!r} is not a capacity")
    return max(0.5, 0.001 * abs(nameplate))


def _ci_of(metrics: dict, period) -> tuple:
    """The interval that belongs beside ``_lole_of(metrics, period)``: the
    horizon's, or the period's own (``by_period[P]["lole_ci"]``, Phase 12c)."""
    if period is None:
        return tuple(float(v) for v in metrics["lole_ci"])
    by = metrics.get("by_period") or {}
    for k, v in by.items():
        if k == period or str(k) == str(period):
            ci = v.get("lole_ci")
            if ci is not None:
                return tuple(float(x) for x in ci)
            break
    raise KeyError(f"no per-period interval for {period!r} in the MC payload")


def _row(*, nameplate, baseline, elcc_mw=None, status="ok", reason=None,
         period=None, cut_off=0.0):
    """The row shape, in one place so every exit builds the same nine keys
    (spec §3's eight, plus ``reason`` — spec §5 renders it for status rows).
    With ``period`` both the baseline LOLE and its interval are that
    period's own. ``cut_off``: the hours feeders alone take on top."""
    share = None
    if elcc_mw is not None and nameplate > 0:
        share = float(elcc_mw) / float(nameplate)
    return {
        "nameplate_mw": float(nameplate),
        "elcc_mw": None if elcc_mw is None else float(elcc_mw),
        "elcc_share": share,
        "status": status,
        "reason": reason,
        "baseline_lole_h": _lole_of(baseline, period) + cut_off,
        "baseline_lole_ci": tuple(x + cut_off for x in _ci_of(baseline, period)),
    }


def site_run(inputs, areas=(), *, stop_event, **sampling) -> dict:
    """One simulation of the hub ``inputs`` with the grid behind it (``areas``, ``mc_zonal.GridArea``), if any.
    ``stop_event``: None for every replay, as for ``mc.mc_adequacy``."""
    if not areas:
        return mc_adequacy(inputs, stop_event=stop_event, **sampling)
    from services.adequacy.mc_zonal import ZonalInputs, zonal_mc_adequacy

    return zonal_mc_adequacy(ZonalInputs(hub=inputs, areas=tuple(areas)), stop_event=stop_event, **sampling)


def _without(inputs, exclude, exclude_storage):
    """``inputs`` without units (by position) and stores (by position or name). A unit keeps its place with 0 MW, so
    every other unit draws the same outages; it charges no store behind a shut connection either (``aside``)."""
    if exclude:
        inputs = replace(inputs, units=tuple(
            replace(u, capacity_mw=0.0, profile=None, capacity_series=None,
                    aside=None if u.aside is None else np.zeros_like(u.aside)) if i in exclude else u
            for i, u in enumerate(inputs.units)))
    if gone := {s.name for i, s in enumerate(inputs.storage) if i in exclude_storage or s.name in exclude_storage}:
        inputs = replace(
            inputs, storage=tuple(s for s in inputs.storage if s.name not in gone),
            pockets=tuple(replace(p, stores=tuple(x for x in p.stores if x not in gone)) for p in inputs.pockets))
    return inputs


def _places(inputs, mw: dict) -> dict:
    """Pocket name -> the share of the firm block that stands there, as the removed assets do with their ``mw`` by
    name. The rest is at the hub."""
    inside = {p.name: sum(mw.get(x, 0.0) for x in (*p.units, *p.stores)) for p in inputs.pockets}
    return {name: x / sum(mw.values()) for name, x in inside.items() if x > 0.0}


def _sizes_of(inputs, exclude, exclude_storage) -> dict:
    """MW by name of the units and stores that go."""
    mw = {u.name: unit_nameplate_mw(u) for i, u in enumerate(inputs.units) if i in exclude}
    return mw | {s.name: float(s.p_nom_mw) for i, s in enumerate(inputs.storage)
                 if i in exclude_storage or s.name in exclude_storage}


def cut_off_in(inputs, cut_off, period=None) -> float:
    """Hours that the feeders counted in closed form take in ``period`` (None: in all). ``cut_off``: per snapshot
    (``site_shortfall.for_credits``)."""
    if cut_off is None:
        return 0.0
    return float(cut_off.sum() if period is None else cut_off[slice(*_period_slice(inputs, period))].sum())


def _with_firm(inputs, mw: float, places: dict):
    """``inputs`` with a block of ``mw`` that never fails, in the pockets of ``places`` and at the hub."""
    if mw == 0.0:
        return inputs
    pockets = inputs.pockets
    if places:
        pockets = tuple(replace(p, firm=mw * places.get(p.name, 0.0)) for p in pockets)
    return replace(inputs, residual=np.ascontiguousarray(inputs.residual - mw), pockets=pockets)


def baseline_key(inputs, *, draws, seed, cov_target, max_draws, batch,
                 sim_kwargs=None, areas=()) -> str:
    """
    sha256 over EVERYTHING the baseline evaluation depends on (Phase 12c,
    plan v3.1 A7): every unit (name, capacity, q, MTTR, profile bytes), every
    store, the residual and weight bytes, the period blocks, and the sampling
    parameters plus the simulation kwargs. A baseline injected into
    ``elcc_of_removal`` must carry the key its callee recomputes, or the
    replay that CRN rests on could silently run against a different sample
    set — the v2 review's MINOR 10, closed by construction rather than by
    trust. Content, never ``id()``.
    """
    from services.adequacy.plant_chain import plant_key
    from services.adequacy.starts import key as starts_key

    h = hashlib.sha256()
    for u in inputs.units:
        prof = getattr(u, "profile", None)
        cs = getattr(u, "capacity_series", None)
        h.update(f"{u.name}\x1f{float(u.capacity_mw)!r}\x1f{float(u.q)!r}\x1f"
                 f"{float(u.mttr_hours)!r}\x1e".encode())
        if (k := getattr(u, "machines", 1)) > 1:
            by_step = getattr(u, "machines_by_step", None)
            h.update(f"machines={k}\x1e".encode() + (b"" if by_step is None else by_step.tobytes()))
        h.update(b"" if prof is None else np.asarray(prof, dtype=np.float64).tobytes())
        h.update(b"\x1e")
        # Phase 12d: the sampler reads the capacity series too (plan v1
        # review, finding 4).
        h.update(b"" if cs is None else np.asarray(cs, dtype=np.float64).tobytes())
        if getattr(u, "aside", None) is not None and getattr(inputs, "aside", ()):
            h.update(b"\x13" + np.asarray(u.aside, dtype=np.float64).tobytes())
        h.update(b"\x1e")
        h.update(plant_key(u))
    for a in getattr(inputs, "aside", ()):
        h.update(b"\x12" + a.key())
    h.update(b"\x1d")
    for st in inputs.storage:
        cs = getattr(st, "capacity_series", None)
        h.update(f"{st.name}\x1f{float(st.p_nom_mw)!r}\x1f{float(st.e_nom_mwh)!r}\x1f"
                 f"{float(st.eff_store)!r}\x1f{float(st.eff_dispatch)!r}\x1f"
                 f"{float(getattr(st, 'q', 0.0))!r}\x1e".encode())
        h.update(b"" if cs is None else np.asarray(cs, dtype=np.float64).tobytes())
        es = getattr(st, "energy_series", None)
        h.update(b"" if es is None else b"\x1f" + np.asarray(es, dtype=np.float64).tobytes())
        if getattr(st, "connected", None) is not None:  # only then, so every other key stays as it was
            h.update(b"\x1c" + np.asarray(st.connected, dtype=bool).tobytes())
        if getattr(st, "chargeable", None) is not None:
            h.update(b"\x1b" + np.asarray(st.chargeable, dtype=bool).tobytes())
        for group, most in getattr(st, "limits", ()):
            h.update(b"\x1a" + group.encode() + np.asarray(most, dtype=float).tobytes())
        h.update(b"\x1e")
    h.update(b"\x1d")
    h.update(np.ascontiguousarray(inputs.residual, dtype=np.float64).tobytes())
    h.update(np.ascontiguousarray(inputs.weights, dtype=np.float64).tobytes())
    h.update(repr(tuple(inputs.periods)).encode())
    # E4-40: the sets that can fail to start, only when there are any.
    h.update(starts_key(inputs))
    if starts := getattr(inputs, "stretches", ()):  # E4-35, only when there are any
        h.update(f"\x17{tuple(int(x) for x in starts)}".encode())
    # DC chain 72: the common-cause events, only when there are any, so a key
    # without groups is the key it always was; two groupings with the same β
    # differ by their members, rates and repair times.
    for e in getattr(inputs, "common_cause", ()) or ():
        h.update(f"\x1c{e.name!r}\x1f{float(e.q)!r}\x1f{float(e.mttr_hours)!r}"  # repr-ok: key
                 f"\x1f{tuple(e.members)!r}".encode())  # repr-ok: hash key material
    # DC COH 28 (GK A C3): the sampled pockets, only when there are any, so
    # a key without pockets is the key it always was.
    for p in getattr(inputs, "pockets", ()) or ():
        if p.firm:
            h.update(f"\x1bfirm\x1f{float(p.firm)!r}".encode())  # repr-ok: key
        h.update(f"\x1b{p.name!r}\x1f{tuple(p.feeders)!r}\x1f"  # repr-ok: key
                 f"{tuple(p.units)!r}\x1f{tuple(p.stores)!r}\x1f".encode())  # repr-ok: key
        h.update(np.ascontiguousarray(p.load, dtype=np.float64).tobytes())
        for mw in p.feeder_mw:  # E4-06
            h.update(np.ascontiguousarray(mw, dtype=np.float64).tobytes())
        if p.back_mw:  # E4-28
            h.update(f"\x1bback\x1f{tuple(p.outlets)!r}".encode())  # repr-ok: key
            for mw in (*p.back_mw, *p.back_eff):
                h.update(np.ascontiguousarray(mw, dtype=np.float64).tobytes())
    # DC chain 72 PR 2a (GK A (55) M2): the planned outages, only when there
    # are any, so a key without windows is the key it always was.
    for i, m in getattr(inputs, "planned_out", ()) or ():
        m = np.asarray(m, dtype=bool)
        h.update(f"\x1a{int(i)}\x1f{m.size}\x1f".encode())
        h.update(np.packbits(m).tobytes())
    # E4-03: the steps' length, only when it is not one hour, so an hourly
    # key is the key it always was.
    step_h = getattr(inputs, "step_h", None)
    if step_h is not None:
        h.update(b"\x19")
        h.update(np.ascontiguousarray(step_h, dtype=np.float64).tobytes())
    h.update(relief_key(inputs))
    # E4-13: the grid behind the import, only when it is simulated.
    for a in areas:
        h.update(b"\x16")
        h.update(_area_bytes(a))
    # E4-10: and where the hours stand for the year, each set of units out.
    for share, out in getattr(inputs, "planned_states", ()) or ():
        h.update(f"\x18{float(share)!r}".encode())  # repr-ok: hash key material
        for i, m in out:
            h.update(f"\x1a{int(i)}\x1f{len(m)}\x1f".encode())
            h.update(np.packbits(np.asarray(m, dtype=bool)).tobytes())
    if year := getattr(inputs, "planned_year", ()):  # E4-35: and their order
        h.update(f"\x15{tuple(int(x) for x in year)}".encode())
    h.update(f"\x1d{int(draws)}\x1f{seed!r}\x1f{float(cov_target)!r}\x1f"
             f"{int(max_draws)}\x1f{int(batch)}".encode())
    for k in sorted(sim_kwargs or {}):
        v = (sim_kwargs or {})[k]
        v = sorted(v) if isinstance(v, (set, frozenset)) else v
        h.update(f"\x1f{k}={v!r}".encode())
    return h.hexdigest()


def _area_bytes(x) -> bytes:
    """Everything in a ``mc_zonal.GridArea``, its units and stores included."""
    if isinstance(x, np.ndarray):
        return repr((x.dtype.str, x.shape)).encode() + np.ascontiguousarray(x).tobytes()  # repr-ok: hash key
    if is_dataclass(x):
        return b"\x15".join(f.name.encode() + b"\x1f" + _area_bytes(getattr(x, f.name)) for f in fields(x))
    if isinstance(x, (tuple, list)):
        return b"(" + b"\x1e".join(map(_area_bytes, x)) + b")"
    return repr(x).encode()  # repr-ok: hash key material


# `elcc_of_removal` takes a kwarg named `baseline_key`, which would shadow
# the function inside its body; the body uses this alias.
baseline_key_for = baseline_key


def _period_slice(inputs, period):
    """``(start, end)`` of the period block labelled ``period`` in
    ``inputs.periods``; ``KeyError`` when there is no such block."""
    for label, start, end in inputs.periods:
        if label == period or str(label) == str(period):
            return int(start), int(end)
    raise KeyError(f"no period {period!r} in the snapshot "
                   f"(periods: {[b[0] for b in inputs.periods]})")


def _lole_of(metrics: dict, period) -> float:
    """The LOLE the predicate compares: the horizon's, or one period's
    (Phase 12c §3.2 — the margin is enforced per period, and a horizon-wide
    credit beside a per-period proxy is the Phase-4 mistake)."""
    if period is None:
        return float(metrics["lole_hours"])
    by = metrics.get("by_period") or {}
    if period in by:
        return float(by[period]["lole_hours"])
    for k, v in by.items():
        if str(k) == str(period):
            return float(v["lole_hours"])
    raise KeyError(f"no period {period!r} in the MC payload ({list(by)})")


def elcc_of_removal(inputs, *, nameplate_mw, seed, draws, reduced=None,
                    exclude=frozenset(), exclude_storage=frozenset(),
                    tol_mw=None, cov_target: float = 0.05,
                    max_draws: int = MAX_DRAWS, batch: int = 250,
                    period=None, baseline=None, baseline_key=None,
                    _zero_probe=None, stop_event=None, areas=(), cut_off=None,
                    member_mw=None, **sim_kwargs) -> dict:
    """
    The credit of an arbitrary REMOVAL, expressed as firm MW (spec §3).

    ``inputs`` is the system as built (the baseline); ``reduced`` is the
    residual the system faces once the asset is gone (defaults to ``inputs``;
    only must-take VRE needs a different one, because un-netting its profile
    changes the residual rather than the fleet). ``exclude`` /
    ``exclude_storage`` name the units and stores that go; a unit keeps its
    place with 0 MW, so every other unit draws the same outages.

    **The site (E4-13).** ``inputs`` with its pockets, ``areas`` and
    ``cut_off`` come from ``site_shortfall.for_credits``: the credit is priced
    on the shortfall the run shows. The firm block stands where the asset
    stood: behind a drawn feeder it carries that load, and the rest leaves
    through the feeder with its limits. ``member_mw``: MW by name that split
    the block of several assets over their places (default: their sizes).

    This is the entry point for anything that is not a single named asset —
    notably a PORTFOLIO removal, which is what makes ELCC's non-additivity
    testable. The SIGN of that non-additivity is not a law. On fixtures whose
    members share peak hours the sum of last-in credits UNDERSTATES the
    portfolio, because each marginal evaluation charges the asset for
    standing behind the others. It OVERSTATES when members do not overlap —
    by up to k× for k such members, since each marginal is bracketed by its
    own peak (``max_h(profile_i)``) while the group is capped at the most it
    can deliver at once (``max_h(Σ profile_i)``) — and the effect GROWS as
    the fleet loosens. Measured: two 100 MW farms, A available hours 0–9 and
    B hours 10–19, flat 250 MW load, five 30 MW units at q = 0.15 (seed 0,
    draws 64): marginals 60.16 + 60.16 = 120.31 against a portfolio of
    100.00; with six units instead of five, 100 + 100 = 200 against 100.
    ``elcc_for_asset`` is this function plus name resolution.

    ``sim_kwargs`` (e.g. ``initial_soc_frac``) reaches the simulation through
    ``site_run`` and is applied IDENTICALLY to the baseline and to every
    candidate — an ELCC run at a different initial SoC than its own baseline
    would price the free initial cycle rather than the asset (plan review
    finding 5).

    **Phase 12c.** ``period``: compare the predicate on ONE period's LOLE
    (``by_period[period]``) with that period's resolution floor — the
    margin is enforced per period; a firm block in every hour cannot raise
    any period's LOLE, the periods are chronologically independent (states
    and SoC restart at the boundary), and CRN holds per period, so
    ``LOLE_P(Δ)`` is the same monotone step function the horizon predicate
    rests on. ``baseline`` / ``baseline_key``: a caller that already ran the
    identical ``site_run`` (the ``/mc`` worker, once for all assets) passes it in with ``baseline_key(...)``; the key is
    recomputed here and a mismatch raises, so the CRN replay can never run
    against a baseline from another sample set. ``_zero_probe``: the
    Δ = 0 evaluation, shareable across periods since one call returns every
    period's LOLE.
    """
    nameplate = float(nameplate_mw)
    if not math.isfinite(nameplate) or nameplate < 0.0:
        raise ValueError(f"nameplate {nameplate_mw!r} is not a capacity")
    tol = default_tol_mw(nameplate) if tol_mw is None else float(tol_mw)
    if not math.isfinite(tol) or tol <= 0.0:
        raise ValueError(f"tol_mw {tol_mw!r} must be a positive MW tolerance")

    # ── the baseline: the ONLY evaluation allowed to adapt (spec §3 [v1.1]) ──
    if baseline is not None:
        expected = baseline_key_for(inputs, draws=draws, seed=seed,
                                    cov_target=cov_target, max_draws=max_draws,
                                    batch=batch, sim_kwargs=sim_kwargs, areas=areas)
        if baseline_key != expected:
            raise ValueError(
                "elcc_of_removal: the injected baseline's key does not match "
                "this evaluation's inputs and sampling parameters — a "
                "baseline from another sample set would break the CRN replay")
    else:
        # stop_event is NEVER forwarded: this call and every probe below
        # replay one batch sequence, and a truncated replay breaks CRN
        # (mc_adequacy's own note). An abort is honoured between PROBES.
        baseline = site_run(inputs, areas, draws=draws, seed=seed,
                            cov_target=cov_target, max_draws=max_draws,
                            batch=batch, stop_event=None, **sim_kwargs)
    row = partial(_row, nameplate=nameplate, baseline=baseline, period=period,
                  cut_off=cut_off_in(inputs, cut_off, period))
    lole_base = _lole_of(baseline, period)
    n_fixed = int(baseline["n_samples"])
    floor = baseline["resolution_floor_h"]
    if period is not None or cut_off is not None:
        # The period's own floor: its smallest positive weight over the
        # sample count — `resolution_floor_h`'s definition, restricted. A
        # step counts whole there: that feeders cut a part of it off makes
        # nothing finer that the draws can tell apart.
        w = np.asarray(inputs.weights, dtype=np.float64)
        w = w if cut_off is None else w + cut_off
        if period is not None:
            w = w[slice(*_period_slice(inputs, period))]
        w_pos = w[w > 0]
        floor = (float(w_pos.min()) / n_fixed) if (w_pos.size and n_fixed) else None

    if cut_off is not None:
        left = np.asarray(inputs.weights, dtype=np.float64)
        if not (left if period is None else left[slice(*_period_slice(inputs, period))]).any():
            return row(status="unidentifiable",
                       reason="feeders alone cut a load off in every hour here, so no asset changes the shortfall")

    # ── honest refusal 1: nothing to hold constant (spec §3) ────────────────
    # Compared against the RESOLUTION FLOOR, not against zero. A baseline of
    # one shed hour in 500 draws is not a small LOLE, it is a LOLE this many
    # draws cannot distinguish from zero; bisecting against it would price an
    # asset off a single sampled hour. A horizon of unknown length (floor None,
    # nyears ≤ 0) states no floor, so only an exact zero refuses there.
    refuse_at = float(floor) if floor is not None else 0.0
    if lole_base <= refuse_at:
        shown = "unknown" if floor is None else f"{refuse_at:.4g} h"
        aside = "" if cut_off is None else "beside the hours that feeders alone take, the "
        return row(
            status="unidentifiable",
            reason=(aside + f"baseline LOLE {lole_base:.4g} h is at or below the "
                    f"resolution floor ({shown}) at {n_fixed} draws — no "
                    "shortfall to hold constant, so no credit is "
                    "identifiable; raise the draw count or study a tighter "
                    "system"))

    reduced_inputs = _without(inputs if reduced is None else reduced, exclude, exclude_storage)
    places = _places(inputs, member_mw or _sizes_of(inputs, exclude, exclude_storage))

    def metrics_at(delta_mw: float) -> dict:
        """One candidate evaluation, PINNED to the baseline's sample set.

        ``cov_target=_NEVER_CONVERGE`` + ``max_draws=n_fixed`` replays the
        baseline's batch sizes, so this run spawns the same RNG children in the
        same order and sees bit-identical outage paths (module docstring).
        ``seed`` is the caller's, unmodified, on every single call — that is
        the CRN contract in one line.
        """
        return site_run(_with_firm(reduced_inputs, float(delta_mw), places), areas,
                        draws=draws, seed=seed, cov_target=_NEVER_CONVERGE,
                        max_draws=n_fixed, batch=batch, stop_event=None,
                        **sim_kwargs)

    def lole_at(delta_mw: float) -> float:
        return _lole_of(metrics_at(delta_mw), period)

    # ── Δ = 0: does the asset carry any LOLE credit at all? ─────────────────
    # Probed explicitly so a worthless asset reads exactly 0.0 rather than the
    # half-tolerance crumb a bare bisection would return. (Under CRN
    # LOLE_reduced(0) ≥ LOLE_baseline always — removing capacity cannot help —
    # so this is an equality test in all but name.) Shareable across periods
    # through `_zero_probe`: one Δ = 0 call carries every period's LOLE.
    zero = _zero_probe if _zero_probe is not None else metrics_at(0.0)
    if _lole_of(zero, period) <= lole_base:
        return row(elcc_mw=0.0)

    # ── the bracket [0, nameplate]; NEVER extrapolate past it (spec §3) ─────
    if lole_at(nameplate) > lole_base:
        return row(
            status="not_bracketed",
            reason=(f"a firm block of {nameplate:.4g} MW — the asset's full "
                    "nameplate — does not restore the baseline LOLE of "
                    f"{lole_base:.4g} h; v1 rejects exceedance rather than "
                    "extrapolating a credit the bracket never priced"))

    # ── bisection on the predicate: smallest Δ with LOLE_reduced ≤ baseline ─
    # INVARIANT: lo fails the predicate, hi satisfies it. Both ends are probed
    # above, so the invariant holds on entry and the answer is always `hi` —
    # the smallest Δ KNOWN to restore the baseline. Returning the midpoint (or
    # `lo`) would report a credit that has not been demonstrated.
    lo, hi = 0.0, nameplate
    steps = 0
    while hi - lo > tol and steps < _MAX_BISECTION_STEPS:
        # Phase 12e: INSIDE the loop, after both bracket ends were probed
        # above. `hi` is by the loop's own invariant the smallest Δ KNOWN to
        # restore the baseline, so it is a true upper bound — but a bracket
        # that was never closed is not a credit, so the row says `aborted`
        # and carries `[lo, hi]` in its reason rather than a number. Checked
        # between PROBES, each of which is a complete evaluation: the flag
        # must not reach `mc_adequacy` itself (see its note).
        if stop_event is not None and stop_event.is_set():
            return row(
                status="aborted",
                reason=(f"the study was stopped mid-bisection: the credit is "
                        f"between {lo:.4g} and {hi:.4g} MW, and only the upper "
                        "end has been shown to restore the baseline LOLE"))
        mid = 0.5 * (lo + hi)
        if lole_at(mid) <= lole_base:
            hi = mid
        else:
            lo = mid
        steps += 1
    if steps >= _MAX_BISECTION_STEPS:                       # pragma: no cover
        logger.warning("adequacy ELCC: bisection hit its step guard at "
                       "tol %.4g MW on a %.4g MW bracket", tol, nameplate)
    return row(elcc_mw=hi)


def _refuse_unsampled_link(inputs, name: str) -> None:
    """A supplying Link the fleet knows but does not sample, refused by name
    with the fleet's own reason (GK A (25) C2, C3) rather than a bare 404:

    * an import Link taken as a firm block: un-netting it is well defined,
      but its ELCC would only restate the never-failing assumption;
    * a firm backup AL-1 withholds, or an import Link not counted: it is not
      in the sampled fleet, so it has no credit to price.
    """
    lk = name[len("link:") :] if name.startswith("link:") else name
    if lk not in tuple(getattr(inputs, "supply_links", ()) or ()):
        return
    notes = [str(x) for x in (getattr(inputs, "fleet_notes", ()) or ())]
    firm_block = "grid import taken as never failing: "
    for note in notes:
        if note.startswith(firm_block) and note.endswith(f" for {lk}"):
            cause = note[len(firm_block) : -len(f" for {lk}")]
            raise ValueError(
                f"{lk} is taken as never failing ({cause}); its credit would "
                "restate that assumption, so none is priced")
    for prefix in (f"firm Link {lk}: ", f"import Link {lk}: "):
        for note in notes:
            if note.startswith(prefix):
                raise ValueError(
                    f"{prefix[:-2]} is not in the sampled fleet "
                    f"({note[len(prefix):]}), so no credit is priced")
    raise ValueError(
        f"Link {lk} supplies the fleet but is not a sampled unit, so no "
        "credit is priced")


def _resolve(inputs, kind: str, name: str):
    """(reduced inputs, exclude, exclude_storage, nameplate) for one asset.

    Removal semantics are per kind (spec §3) and each one is a different
    statement about how the asset entered the model in the first place:

    * ``generator`` — an occurrence-bearing unit in the sampled fleet. Removal
      is BY POSITION: ``_without`` leaves it there with 0 MW, so every other
      unit's draws are untouched (mc §2.3).
    * ``storage_unit`` — removal from the dispatch, by name.
    * ``vre`` — must-take, already NETTED OUT of the residual by
      ``fleet_and_residual``. Removal is un-netting: ``residual += profile``,
      where the profile is the contribution (profile × capacity) that
      ``snapshot_inputs(n, vre_assets=[...])`` preserved for this purpose.
    """
    if kind == "generator":
        for i, u in enumerate(inputs.units):
            if u.name == name:
                return inputs, frozenset({i}), frozenset(), unit_nameplate_mw(u)
        _refuse_unsampled_link(inputs, name)
        raise KeyError(f"no occurrence-bearing generator named {name!r} in the "
                       "sampled fleet")

    if kind == "storage_unit":
        for s in inputs.storage:
            if s.name == name:
                return inputs, frozenset(), frozenset({name}), float(s.p_nom_mw)
        raise KeyError(f"no storage unit named {name!r} in the snapshot")

    if kind == "vre":
        # **[v1.1]** (spec §3). A name that is in the sampled fleet was NEVER
        # netted into the residual — it is an occurrence-bearing unit with an
        # outage chain. Un-netting a profile for it would put its output into
        # the load while leaving the unit in the fleet: the asset counted
        # twice, and a credit near twice its capacity. 422, naming the unit.
        if any(u.name == name for u in inputs.units):
            raise ValueError(
                f"{name!r} is an occurrence-bearing generator in the sampled "
                "fleet, not must-take: its output was never netted into the "
                "residual, so crediting it as kind='vre' would double-count "
                "it — ask for it as kind='generator'")
        profile = inputs.vre_profiles[name]      # KeyError → 404 at the route
        profile = np.asarray(profile, dtype=np.float64)
        # Nameplate = the PEAK must-take contribution. FINDING (recorded, not
        # silently resolved): MCInputs carries profile × capacity only, so the
        # installed capacity is not recoverable here; this equals it exactly
        # when the profile attains 1.0 somewhere in the horizon (it does for
        # any real wind/solar trace) and is otherwise conservative — a
        # narrower bracket, never a wider one.
        aside = tuple(a.without(name) for a in inputs.aside)
        return (replace(inputs, residual=inputs.residual + profile, aside=aside),
                frozenset(), frozenset(), float(profile.max(initial=0.0)))

    raise ValueError(f"unknown ELCC asset kind {kind!r} (expected one of "
                     f"{', '.join(_KINDS)})")


def elcc_for_asset(inputs, kind: str, name: str, *, seed, draws,
                   tol_mw=None, **kwargs) -> dict:
    """
    The last-in credit of ONE named asset, as the payload row (spec §3).

    Row: ``{kind, name, nameplate_mw, elcc_mw, elcc_share, status, reason,
    baseline_lole_h, baseline_lole_ci}`` — always all nine keys.
    ``status`` is ``"ok"`` (``elcc_mw``/``elcc_share`` are numbers, ``reason``
    is None), ``"unidentifiable"`` or ``"not_bracketed"`` (both carry None for
    the numbers and a sentence for the panel to render).

    Raises ``KeyError`` for an unknown asset (404) and ``ValueError`` for an
    unknown kind, a must-take request for an occurrence-bearing name, or a
    non-positive tolerance (422).
    """
    reduced, exclude, exclude_storage, nameplate = _resolve(inputs, kind, name)
    row = elcc_of_removal(inputs, reduced=reduced, exclude=exclude,
                          exclude_storage=exclude_storage,
                          nameplate_mw=nameplate, seed=seed, draws=draws,
                          tol_mw=tol_mw, **kwargs)
    return {"kind": kind, "name": name, **row}
