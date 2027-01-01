"""
Sequential Monte Carlo adequacy — the chronological engine.

Design: docs/superpowers/specs/2026-08-28-sequential-mc-engine-spec.md §§1–2;
plan docs/superpowers/plans/2026-08-28-fmea-phase6-sequential-mc.md Tasks 1–3.
This is the engine that can answer the question the other two structurally
cannot — *what is a battery worth in firm MW?* — because it is the only one
with **memory**:

* The **COPT** (``copt.py``) is a distribution over available capacity *in one
  hour*. A battery is nothing but memory; forcing one into a convolution
  asserts it can deliver its power in every hour of an event, so a 4 h battery
  would "cover" a 12 h Dunkelflaute — wrong in the dangerous (optimistic)
  direction.
* The **LP proxy** is storage-aware but has **perfect foresight**: it saves
  energy on Monday for Thursday's Dunkelflaute because it has seen Thursday.
  Real operators haven't. Optimistic again, by a different mechanism.

So: persistent two-state outage chains, a **non-anticipative** greedy storage
dispatch, hourly shortfall counting, per-draw metrics with a confidence
interval that is part of the number.

WHAT THIS ENGINE IS NOT (the standing warning, ``MC_WARNING_V1``, ships with
every payload): single-area copper plate, electrical-only, ONE weather
realisation (the modelled horizon's profiles), INDEPENDENT unit outages (no
common-mode / cold-snap-correlated derating — exactly the class-C motivation
that independent two-state chains cannot produce), and DSR not modelled as a
resource. That last clause matters for reading the MC-vs-proxy gap: DSR slacks
are rightly excluded as slacks, but in the LP they SERVE demand, so without the
warning a user attributes to foresight what is actually a missing resource.

**The MC never mutates the network** (spec §1). Every input is snapshotted
under the PyPSAService lock exactly once by ``snapshot_inputs`` into plain
numpy arrays; everything after that is lock-free arithmetic on copies. Unlike
the contingency sweep there is no undo machinery to get wrong — that property
is what makes this study safe to run beside an editing user.

**Membership is not re-derived here.** ``fleet_and_residual`` (the COPT's) is
consumed VERBATIM: same units, same must-take-netted residual, same weights.
Scope/slack/VRE-netting therefore cannot disagree between the two engines —
the provable-membership invariant the cross-check (T2) rests on. Only storage
extraction is new.

**Weights scale ACCOUNTING, not dynamics** (spec §2.4): shortfall hours and
energy are weighted in the sums exactly as the COPT weights them, while MTTR,
sojourns and SoC evolve in MODELLED hours. A 52×-weighted representative week
is one week of chronology standing for 52, not a stretched year. How many
hours one step lasts is read from the time index (``step_clock``, E4-03) and
carried as ``MCInputs.step_h``. When every step is one hour, a short hour counts
whole; otherwise the dispatch is followed inside the step, and only the
time without supply counts (``_follow_step``).
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field, replace
from functools import partial

import numpy as np
import pandas as pd

from services.adequacy.assumed_ranges import machines_in
from services.adequacy.battery_relief import Relief, ReliefControl, Split, refuse_worse_order
from services.adequacy.grid_connection import battery_field, beside_helps, with_range_note

logger = logging.getLogger(__name__)

# Numerical dust must not count as a loss-of-load hour (spec §2.4 step 5); the
# same reasoning as metrics.DEFAULT_SHED_THRESHOLD_MW, one order tighter
# because nothing here comes out of an LP.
SHORTFALL_TOL = 1e-6

# Product cap on the adaptive batching. The BENCHMARK draw budget is a
# separate harness parameter (plan Task 7) precisely so this cap can stay a
# product decision without capping validation.
MAX_DRAWS = 2000


def exactly(draws: int, batch: int = MAX_DRAWS) -> dict:
    """The arguments of a run of ``draws`` draws, no fewer, of which at most ``batch`` are in memory at once: the
    run with more failed starts (``start_range.line``) takes up to 40 times those of the run before it."""
    return {"draws": min(draws, batch), "max_draws": draws, "batch": batch, "cov_target": -1.0}

# One string, three clauses (spec §2.5). Every one of them is a way the number
# is optimistic or incomplete, stated where the number is read.
MC_WARNING_V1 = (
    "Sequential MC results rest on ONE weather realisation (the modelled "
    "horizon's profiles — no inter-annual variability); unit outages are drawn "
    "INDEPENDENT of one another (no common-mode or cold-snap-correlated "
    "derating); and demand response is EXCLUDED as a resource (DSR slacks are "
    "excluded as slacks here, but in the LP they serve demand — so part of any "
    "MC-vs-LP-proxy gap is a missing resource, not foresight)."
)


def mc_warning(inputs) -> str:
    """``MC_WARNING_V1``, true where units can fail together too (E4-40, and common causes)."""
    starts = getattr(inputs, "starts", None)
    if not (starts and starts.groups) and not getattr(inputs, "common_cause", ()):
        return MC_WARNING_V1
    return MC_WARNING_V1.replace(
        "unit outages are drawn INDEPENDENT of one another (no common-mode or cold-snap-correlated derating)",
        "apart from the failures that units share, unit outages are drawn INDEPENDENT of one another "
        "(no cold-snap-correlated derating)")


# ── §2.1 input snapshot ───────────────────────────────────────────────────

@dataclass(frozen=True)
class StorageSpec:
    """One dispatchable store, flattened out of ``n.storage_units`` and the
    split storages (AS-11: a ``Store`` with charger and discharger ``Link``s,
    read through ``services.solver.storage_inventory.list_storages``).

    A split storage's P is AC-side: its charger's size and its discharger's
    size × efficiency, the smaller when they differ (named in
    ``MCInputs.storage_notes``), each derated by its Link's ``p_max_pu``
    (``_split_capacity``). Its E is the Store's size, scaled by the same
    max-over-blocks P ratio as a StorageUnit's ``max_hours × p_nom``.
    Standing losses are not modelled for either layout.

    A plain ``Store`` is deliberately absent: it carries no power rating, so
    there is nothing to bound the hourly discharge with and a greedy dispatch
    would let it behave as unlimited-power energy. Revisit with H2.
    """
    name: str
    p_nom_mw: float          # copt.solved_capacity's rule (spec §1.1)
    e_nom_mwh: float         # max_hours × p_nom_mw (a split storage: its Store's size)
    eff_store: float         # efficiency_store, default 1.0
    eff_dispatch: float      # efficiency_dispatch, default 1.0
    # Phase 12d: power rating in MW per modelled hour, ``(H,)``, when it is
    # not constant at ``p_nom_mw`` (inactive in a period by build year /
    # lifetime, or a vintage built later). The energy bound follows the
    # power fraction block by block. None is the scalar path.
    capacity_series: np.ndarray | None = field(default=None, compare=False,
                                               hash=False, repr=False)
    # MWh per modelled hour, ``(H,)``, where the energy does not follow the
    # power fraction: a split storage whose Store or Links have a size of
    # their own in each period. Comes with a ``capacity_series``.
    energy_series: np.ndarray | None = field(default=None, compare=False,
                                             hash=False, repr=False)
    # Whole-branch review, M6: ONE storage-outage rule across surfaces. The
    # reserve margin derates a store by its resolved outage rate (the
    # carrier default for a battery is 0.02) while the sampler dispatched it
    # with no outages at all. The rate is read here from the same resolver
    # and applied as an EXPECTED-VALUE derate of power and energy in
    # `block_store_arrays` — the netting the engines already use beyond the
    # exact-mixture cap — so the two surfaces agree by construction and the
    # CRN stream is untouched (no new random draws). 0.0 when the store has
    # no outage data (`source == "missing"`), which the margin refuses to
    # price rather than credit at 1.0.
    q: float = 0.0
    basis: str = ""
    source: str = "missing"
    # P7: citation when ``source == "carrier_default"``.
    library_citation: str = ""
    # E4-38: ``(H,)`` bool, the hours in which an open path leads from the
    # store to a load that needs power; None when that is every hour. In the
    # others it gives nothing.
    connected: np.ndarray | None = field(default=None, compare=False,
                                         hash=False, repr=False)
    # E4-38: ``(H,)`` bool, the hours in which some supply has an open path to
    # the store; None when that is every hour. In the others nothing can
    # charge it.
    chargeable: np.ndarray | None = field(default=None, compare=False,
                                          hash=False, repr=False)
    # E4-38: ``((group, (H,) MW), ...)`` of the groups of stores it is in that
    # can give less together than their size (``connected.store_limits``).
    limits: tuple = field(default=(), compare=False, hash=False, repr=False)
    # BATTERY-RELIEF-2: the automatic control the project states, when the
    # statement is complete (``battery_relief``).
    control: ReliefControl | None = None


@dataclass(frozen=True)
class MCInputs:
    """Everything the simulation needs, as plain arrays — no live network
    reference survives the snapshot (spec §§1, 2.1)."""
    units: tuple                    # CoptUnit list from fleet_and_residual
    residual: np.ndarray            # float64 (H,) — load minus must-take
    weights: np.ndarray             # float64 (H,) — same source
    periods: tuple                  # ((label, start, end_exclusive), ...)
    storage: tuple = ()             # (StorageSpec, ...)
    nyears: float = 0.0             # horizon_years(n) — the shared helper
    # ONLY the assets named in snapshot_inputs(..., vre_assets=[...]): the
    # must-take contribution (profile × capacity) that was netted OUT of the
    # residual, so ELCC can un-net it. Empty by default.
    vre_profiles: dict = field(default_factory=dict)
    # AS-11: storages the walk could not count as built (a split storage
    # missing a Link, unequal charge and dispatch power, an untagged
    # Store + Links), one sentence each; `mc_adequacy` reports them.
    storage_notes: tuple = ()
    # Adequacy loops 01 (`link_supply.assemble_fleet`): what the supplying-
    # Link walk decided (a Link not credited, a grid import taken as never
    # failing), and the Links it considered. Empty on `snapshot_inputs`.
    fleet_notes: tuple = ()
    supply_links: tuple = ()
    # E4-14: ``FleetScope.site_assumed`` rows, for the screens that let the
    # user settle which side of a grid Link is the site.
    site_assumed: tuple = ()
    # The loads that are switched off and so not in ``residual``
    # (``demand.loads_off``); every result built on this fleet names them.
    loads_off: tuple = ()
    # Issue 15: common-cause events (``common_cause.mc_inputs``), each a
    # two-state chain with ``name``, ``q``, ``mttr_hours`` and ``members``
    # (indices into ``units``, whose rates already carry (1 − β)). Empty: the
    # fleet's outages are independent, exactly as before.
    common_cause: tuple = ()
    # DC COH 28: must-stay-on pockets behind their own feeders
    # (``critical_feeders``), each a ``PocketSpec``. Empty: the copper plate
    # exactly as before, bit for bit.
    pockets: tuple = ()
    # DC chain 72 PR 2a: planned outages (``ram_inputs.
    # apply_windows_to_fleet``), each ``(unit index, (H,) bool mask)``: the
    # unit is out in the masked hours, its forced chain running on
    # underneath. Empty: the draws exactly as before, bit for bit.
    planned_out: tuple = ()
    # E4-03: how long each step lasts, ``(H,)`` hours. None: every step is
    # one hour. The outage chains and the stores' energy run on it; the
    # weights stay accounting.
    step_h: np.ndarray | None = None
    # ``step_clock``'s disclosure, for ``mc_adequacy``'s ``clock``; None when
    # the steps are one hour and the ``stores`` weights say so too.
    clock: dict | None = field(default=None, compare=False)
    # E4-38: the hours in which adding up supply and demand may hide a
    # shortfall (``surplus.Hidden``), since some supply reaches only some
    # loads; None when there are none.
    hidden: object | None = field(default=None, compare=False)
    # What ``hidden`` was worked out from (``surplus.Spare``), for
    # ``with_pockets``.
    spare: object | None = field(default=None, compare=False)
    # E4-38: the supplies that charge stores behind a shut connection
    # (``aside.Aside``). Empty: none does.
    aside: tuple = field(default=(), compare=False)
    # E4-38: whether the stores differ in the loads they reach, or in when
    # (``connected.stores_differ``): the order they give in then matters.
    stores_differ: bool = field(default=False, compare=False)
    # E4-38: MW per hour of all loads, before wind and PV are netted off. A
    # part without them can be short of all of it.
    demand: np.ndarray | None = field(default=None, compare=False)
    # The part of ``fleet_notes`` on supply that does not count and loads that
    # lie apart, as ``connected.reach_lines`` gives it, for the assumptions.
    reach: tuple = field(default=(), compare=False)
    # E4-10: the same on hours that stand for the whole year:
    # ``((share of the year, planned_out), ...)``, one per different copy of
    # them in the year (``ram_inputs.window_runs``). Each is simulated on the
    # same draws and the draws are mixed by share. Empty: ``planned_out`` alone.
    planned_states: tuple = ()
    # E4-35: each copy's place in ``planned_states``, in the order of the year.
    planned_year: tuple = ()
    # E4-40: the sets that can fail to start (``starts.Starts``), or None.
    starts: object | None = field(default=None, compare=False)
    # E4-35: ``(first, end)`` of the steps that are a run-up, simulated and
    # not counted. Set by ``run_up.extend`` alone.
    run_up: tuple = ()
    # E4-35: the steps inside a period that do not follow the one before them:
    # there another sampled day or week begins (``run_up.stretch_starts``).
    stretches: tuple = ()
    # BATTERY-RELIEF-2: the site's grid connections. ``import_idx``: positions
    # in ``units`` of the sampled ones; ``import_firm``: ``((name, (H,) MW),
    # ...)``, those that never fail and are netted from ``residual``.
    # ``connection_unknown``: ``grid_connection.unknown_causes``, why the app cannot
    # tell which connection limits the site. All empty: off the grid.
    import_idx: tuple = ()
    import_firm: tuple = ()
    connection_unknown: tuple = ()
    # E4-60: the fullest battery covers the planned use first, whatever controls
    # there are (``battery_relief.refuse_worse_order`` compares the two orders).
    order_by_level: bool = False
    # ``grid_connection.BatteryUse`` per battery, for the payload only.
    battery_uses: tuple = field(default=(), compare=False)

    def __post_init__(self):
        _check_step_h(self.step_h, np.asarray(self.residual).size)
        _check_pockets(self)


@dataclass(frozen=True)
class PocketSpec:
    """A must-stay-on pocket the MC separates from the copper plate while
    every one of its ``feeders`` is out (DC COH 28, issue 28).

    ``feeders``: ``((name, q, mttr_hours), ...)``, each the same two-state
    chain a unit runs (``_unit_chain``), on streams of their own so every
    unit's draws are untouched. ``load`` ``(H,)`` MW: the pocket's demand,
    which the residual already counts. ``units`` / ``stores``: names in
    ``MCInputs.units`` / ``MCInputs.storage`` at the pocket's buses. While the
    pocket is cut off its load and its units leave the hub's balance, its
    stores dispatch for it alone, and it is short when its units and stores
    cannot carry its load; connected, everything is one copper plate.

    ``feeder_mw`` (E4-06): MW each feeder delivers per hour, in the order of
    ``feeders``; inf where its size is not known, () for none known. Then the
    pocket is also on its own in an hour the feeders that are in carry less
    than its load less its units: the hub gives it what they carry and it
    lacks the rest. Connected, its stores charge with at most what the feeders
    have left.

    ``back_mw`` (E4-28): MW that leave the pocket for the hub at most through
    each of ``feeders`` and then each of ``outlets`` per hour, and
    ``back_eff`` the share of it that arrives (none given: all of it);
    ``outlets``, in the form of ``feeders``: the Links that only lead out of
    the pocket. With sizes and no ``back_mw`` nothing limits what the pocket
    sends. What the feeders lose on the way in is not counted."""
    name: str
    feeders: tuple
    load: np.ndarray
    units: tuple = ()
    stores: tuple = ()
    feeder_mw: tuple = ()
    outlets: tuple = ()
    back_mw: tuple = ()
    back_eff: tuple = ()
    #: Chains ``(names of feeders and outlets, q, mttr_hours)``: in every draw
    #: these Links are out together at some time, for ``rare_outages``.
    certain: tuple = ()
    #: MW of a firm block at the pocket's buses, for the capacity credits
    #: (``elcc``); it can be more than the load, then the rest leaves.
    firm: float = 0.0

    def __post_init__(self):
        # GK A C5: the units' own chain check for every feeder, and a load
        # the dispatch can use.
        if not self.feeders:
            raise ValueError(f"pocket {self.name}: no feeder")
        for f in (*self.feeders, *self.outlets):
            name, q, mttr = f
            if not (math.isfinite(float(q)) and 0.0 <= float(q) < 1.0):
                raise ValueError(f"feeder {name}: unavailability {q} is "
                                 "not in [0, 1)")
            if not (math.isfinite(float(mttr)) and float(mttr) > 0):
                raise ValueError(f"feeder {name}: MTTR must be finite and > 0")
            if float(q) != 0.0:
                transition_probs(float(q), float(mttr), name=str(name))
        load = np.asarray(self.load, dtype=float)
        if load.ndim != 1 or not np.all(np.isfinite(load)) or np.any(load < 0):
            raise ValueError(f"pocket {self.name}: load must be a finite, "
                             "non-negative (H,) series")
        if self.feeder_mw and len(self.feeder_mw) != len(self.feeders):
            raise ValueError(f"pocket {self.name}: {len(self.feeder_mw)} feeder "
                             f"sizes for {len(self.feeders)} feeders")
        if self.back_mw and not self.feeder_mw:
            raise ValueError(f"pocket {self.name}: back_mw needs feeder_mw")
        if (self.back_mw or self.outlets) and len(self.back_mw) != len(
                self.feeders) + len(self.outlets):
            raise ValueError(f"pocket {self.name}: {len(self.back_mw)} sizes back "
                             "to the hub for its feeders and outlets")
        if self.back_eff and len(self.back_eff) != len(self.back_mw):
            raise ValueError(f"pocket {self.name}: {len(self.back_eff)} "
                             f"efficiencies for {len(self.back_mw)} sizes back")
        if not all(np.all((np.asarray(e) > 0) & (np.asarray(e) <= 1))
                   for e in self.back_eff):
            raise ValueError(f"pocket {self.name}: an efficiency back to the hub "
                             "is above 0 and at most 1")
        for mw in (*self.feeder_mw, *self.back_mw, *self.back_eff):
            if np.shape(mw) != load.shape or not np.all(np.asarray(mw) >= 0):
                raise ValueError(f"pocket {self.name}: a feeder's size must be a "
                                 "non-negative (H,) series")


def _check_step_h(step_h, H: int) -> None:  # noqa: N803
    if step_h is None:
        return
    step = np.asarray(step_h, dtype=float)
    if step.shape != (H,) or not np.all(np.isfinite(step)) or np.any(step <= 0):
        raise ValueError(f"step_h must be {H} finite step lengths above 0 h")


def _check_pockets(inputs) -> None:
    """GK A C5: every pocket's load spans the horizon, its units and stores
    are in the fleet, and no pocket, unit or store appears twice."""
    pockets = tuple(inputs.pockets)
    if not pockets:
        return
    H = np.asarray(inputs.residual).size  # noqa: N806
    unit_names = {u.name for u in inputs.units}
    store_names = {s.name for s in inputs.storage}
    seen_p: set = set()
    seen_u: set = set()
    seen_s: set = set()
    seen_f: set = set()
    for p in pockets:
        if p.name in seen_p:
            raise ValueError(f"pocket {p.name} appears twice")
        seen_p.add(p.name)
        for f in p.feeders:
            # GK A: one feeder cut-off path belongs to one pocket only.
            if f[0] in seen_f:
                raise ValueError(f"feeder {f[0]} is in two pockets")
            seen_f.add(f[0])
        if np.asarray(p.load).size != H:
            raise ValueError(f"pocket {p.name}: load has "
                             f"{np.asarray(p.load).size} hours, expected {H}")
        for x, have, seen, what in (
                *((u, unit_names, seen_u, "unit") for u in p.units),
                *((x, store_names, seen_s, "store") for x in p.stores)):
            if x not in have:
                raise ValueError(f"pocket {p.name}: {what} {x} is not in the fleet")
            if x in seen:
                raise ValueError(f"{what} {x} is in two pockets")
            seen.add(x)


#: The spawn key the pocket feeders' streams sit under. Far past any child
#: index ``spawn`` gives, so no unit or common-cause stream is ever it.
_POCKET_STREAM_KEY = 0x0FEED28
#: E4-35: the same for the stream a chain's run-up is drawn from.
_RUN_UP_KEY = 0x0FEED35


def _pocket_cuts(pockets, H, draws, seed, blocks,  # noqa: N803
                 step_h=None, paths=None, run_up=()) -> list:
    """Per pocket, ``(H, draws)`` bool, hour-major: every feeder down. Each
    feeder runs ``_unit_chain`` on its own stream, under
    ``(_POCKET_STREAM_KEY, crc32(pocket name))`` from ``seed``'s sequence (the
    batch's own child) without advancing it: a pocket's draws do not depend
    on the other pockets or on their order (GK A C1). ``paths`` (E4-06): a
    sink, pocket name -> each feeder's own ``(H, draws)`` up path, then each
    outlet's."""
    import zlib
    from types import SimpleNamespace

    base = seed if isinstance(seed, np.random.SeedSequence) \
        else np.random.SeedSequence(seed)
    up = np.empty((H, draws), dtype=bool)
    cuts = []
    for p in pockets:
        root = np.random.SeedSequence(
            entropy=base.entropy,
            spawn_key=(*base.spawn_key, _POCKET_STREAM_KEY,
                       zlib.crc32(str(p.name).encode())))
        streams = iter(root.spawn(
            len(p.feeders) + len(p.outlets) + len(p.certain)))
        cut = np.ones((H, draws), dtype=bool)
        links = list(zip((*p.feeders, *p.outlets), streams))
        certain = []
        for (together, q, mttr), stream in zip(p.certain, streams):
            chain = with_certain_outage(SimpleNamespace(
                name=" and ".join(together), q=float(q), mttr_hours=float(mttr)))
            event = np.empty((H, draws), dtype=bool)
            _unit_chain(np.random.default_rng(stream), chain, H, draws, blocks,
                        event, step_h, **_with(run_up))
            certain.append((together, event))
        for i, ((name, q, mttr), stream) in enumerate(links):
            stream = np.random.default_rng(stream)
            if float(q) <= 0.0:
                up[:] = True
            else:
                _unit_chain(stream, SimpleNamespace(name=str(name), q=float(q),
                                                    mttr_hours=float(mttr)),
                            H, draws, blocks, up, step_h, **_with(run_up))
            for together, event in certain:
                if name in together:
                    up &= event
            if i < len(p.feeders):
                cut &= ~up
            if paths is not None:
                paths.setdefault(p.name, []).append(up.copy())
        cuts.append(cut)
    return cuts


def _storage_capacity(row) -> float:
    """The CoptUnit capacity rule, applied to a store — literally the same
    function (``copt.solved_capacity``), not a parallel copy of it.

    An extendable battery the LP BUILT must be simulated at its built size,
    and one the LP DECLINED must not be simulated at all: the rule's zero
    clause matters most here, because a phantom store carried full POWER and
    full ENERGY (``max_hours × p_nom``) into the dispatch (spec §1.1, plan
    finding [B2]). Sharing the function is what makes the generator side and
    the storage side unable to drift.
    """
    from services.adequacy.copt import solved_capacity

    return solved_capacity(row)


def _efficiency(row, col: str) -> float:
    """PyPSA's default is 1.0; a missing/NaN/non-positive value is data noise,
    not a physical claim, so it degrades to lossless rather than silently
    zeroing a store's output. One rule with the storage list (AS-11)."""
    from services.solver.storage_inventory import efficiency
    return efficiency(row, col)


# Phase 12d: the block construction lives beside the activity rule; the
# name is kept here for its callers and tests.
from services.adequacy.activity import period_blocks as _period_blocks  # noqa: E402


def _block_pu(n, row: str, start: int, end: int, comp: str = "links", attr: str = "p_max_pu",
              sign: float = 1.0) -> float:
    """The lowest ``sign × attr`` of ``comp`` row ``row`` (a Link's
    ``p_max_pu`` by default) over hours ``[start, end)``, clipped to [0, 1]:
    one availability per block, since a store's power is block-constant in
    the dispatch (``block_capacity``)."""
    pmp = getattr(getattr(n, f"{comp}_t", None), attr, None)
    if pmp is not None and row in getattr(pmp, "columns", ()):
        seg = sign * np.asarray(pmp[row].reindex(n.snapshots).to_numpy(), dtype=np.float64)[start:end]
        v = float(np.nanmin(seg)) if seg.size and not np.isnan(seg).all() else 1.0
    else:
        try:
            v = sign * float(getattr(n, comp).at[row, attr])
        except (KeyError, TypeError, ValueError):
            v = 1.0
    return min(max(v, 0.0), 1.0) if math.isfinite(v) else 1.0


def _inflow_fed(n, name: str) -> bool:
    """A StorageUnit refilled by inflow (reservoir hydro: a positive static
    ``inflow`` or a positive value in its ``storage_units_t.inflow`` column). Its
    ``p_min_pu`` of 0 says it does not charge from the grid, not that it
    cannot refill; the Monte Carlo models no inflow, so it keeps its
    dispatch-side availability only (GK A on AS-11 slice 2)."""
    try:
        if float(n.storage_units.at[name, "inflow"]) > 0:
            return True
    except (KeyError, TypeError, ValueError):
        pass
    ts = getattr(getattr(n, "storage_units_t", None), "inflow", None)
    if ts is not None and name in getattr(ts, "columns", ()):
        return bool((ts[name].fillna(0.0) > 0).any())
    return False


def _su_availability(n, ctx, name: str, row, p_nom: float, series):
    """``(p_nom_mw, capacity_series, p_activity_max)`` of a StorageUnit with
    its availability applied as a split storage's Links are (AS-11
    follow-up to GK A ruling a): per block, the charge side × the lowest
    ``-p_min_pu`` and the dispatch side × the lowest ``p_max_pu``, combined
    by ``ac_power`` (an inflow-fed unit, ``_inflow_fed``: the dispatch side
    only). ``p_activity_max`` is the power before availability,
    the E scale. At full availability (the defaults p_max_pu 1, p_min_pu -1)
    the inputs come back unchanged, so the default path is bit-identical."""
    from services.adequacy.activity import _CONST_TOL
    from services.solver.storage_inventory import ac_power

    fed = _inflow_fed(n, name)
    pus = [(1.0 if fed else _block_pu(n, name, a, b, "storage_units", "p_min_pu", -1.0),
            _block_pu(n, name, a, b, "storage_units", "p_max_pu")) for _l, a, b in ctx.blocks]
    if all(c == 1.0 and d == 1.0 for c, d in pus):
        return p_nom, series, p_nom
    caps = ctx.capacity_by_period(name, row)
    derated = [ac_power(c * p_ch, c * p_dis) for c, (p_ch, p_dis) in zip(caps, pus)]
    p_act = max(caps) if caps else 0.0
    cap_max = max(derated) if derated else 0.0
    if cap_max <= 0.0:
        return 0.0, None, p_act
    if all(abs(c - cap_max) <= _CONST_TOL * cap_max for c in derated):
        return cap_max, None, p_act
    out = np.empty(ctx.H, dtype=np.float64)
    for (_label, start, end), c in zip(ctx.blocks, derated):
        out[start:end] = c
    return cap_max, out, p_act


def _split_capacity(n, ctx, e):
    """``(p_nom_mw, capacity_series, p_activity_max, energy_series)`` of a split storage.
    Per block, P is the charger's size and the discharger's size × its
    efficiency, each × its Link's lowest ``p_max_pu`` in the block (GK A,
    AS-11a), combined by ``ac_power`` (the smaller, unless they agree).
    ``p_activity_max`` is the same without ``p_max_pu``: the E scale. A
    block where availability is below the maximum carries proportionally
    less energy (``block_store_arrays``' rule). ``energy_series`` is None
    unless a row of it has a size per period: then each block has the
    Store's own MWh of that period, times the same availability share."""
    from services.adequacy.activity import _CONST_TOL, ActivityContext, split_power_by_period, vintage_breakdown
    from services.solver.storage_inventory import ac_power

    # GK A (AS-11 slice 2): in service only while all three rows are.
    store_ctx = ActivityContext(n, "stores", ctx.blocks)
    power = split_power_by_period(n, e, ctx, store_ctx)
    act: list[float] = []
    caps: list[float] = []
    for (_label, start, end), (c, d_ac) in zip(ctx.blocks, power):
        act.append(ac_power(c, d_ac))
        caps.append(ac_power(c * _block_pu(n, e.charger, start, end),
                             d_ac * _block_pu(n, e.discharger, start, end)))
    p_act = max(act) if act else 0.0
    cap_max = max(caps) if caps else 0.0
    if cap_max <= 0.0:
        return 0.0, None, p_act, None

    def hourly(values):
        series = np.empty(ctx.H, dtype=np.float64)
        for (_label, start, end), v in zip(ctx.blocks, values):
            series[start:end] = v
        return series

    staged = [vintage_breakdown(n, comp, r, getattr(n, comp).loc[r])
              for comp, r in (("links", e.charger), ("links", e.discharger), ("stores", e.name))]
    if any(staged):
        share = [c / a if a > 0 else 0.0 for c, a in zip(caps, act)]
        top = max(share)
        mwh = [m * s / top for m, s in zip(store_ctx.capacity_by_period(e.name, n.stores.loc[e.name]), share)]
        return cap_max, hourly(caps), p_act, hourly(mwh)
    if all(abs(c - cap_max) <= _CONST_TOL * cap_max for c in caps):
        return cap_max, None, p_act, None
    return cap_max, hourly(caps), p_act, None


def step_clock(snapshots, stores_weights, blocks) -> tuple:
    """``(step_h, clock)``: how long each step lasts in hours, from the time
    index, and what the result says about it (E4-03).

    A step lasts until the next snapshot of its block. A longer gap than the
    block's usual one is a jump between representative periods, and the step
    before it lasts the usual length, unless its ``stores`` weight (the LP's
    storage clock) equals the gap: then the axis is segmented and the step is
    that long. The last step of a block lasts the usual length, or its
    ``stores`` weight when every other weight of the block is its gap. Without a
    readable time index every step is one hour. ``step_h`` is None when every
    step is one hour.

    ``clock``: ``{"step_hours", "stores_weight_hours", "notes"}`` when a step
    is not one hour or the two clocks differ, else None. A representative
    week's ``stores`` weight counts how often it stands, so a difference is
    named, not refused."""
    n_sn = len(snapshots)
    if not n_sn:
        return None, None
    w = np.asarray(stores_weights, dtype=np.float64)
    raw = (snapshots.get_level_values(-1) if isinstance(snapshots, pd.MultiIndex)
           else snapshots)
    step = np.ones(n_sn, dtype=np.float64)
    if isinstance(raw, pd.DatetimeIndex):
        t = raw.to_numpy()
        for _label, start, end in blocks:
            gap = np.diff(t[start:end]) / np.timedelta64(1, "s") / 3600.0
            if not gap.size or not np.all(gap > 0):
                continue
            lengths, counts = np.unique(gap, return_counts=True)
            usual = float(lengths[np.argmax(counts)])
            own = np.isclose(gap, w[start:end - 1], rtol=1e-9)
            step[start:end - 1] = np.where((gap > usual) & ~own, usual, gap)
            segmented = bool(own.all()) and w[end - 1] > 0
            step[end - 1] = w[end - 1] if segmented else usual
    hourly = bool(np.all(step == 1.0))
    differs = not np.allclose(step, w, rtol=1e-9)
    if hourly and not differs:
        return None, None
    notes = []
    steps = sorted({float(x) for x in step})
    if not hourly:
        notes.append(
            f"The time steps are {'' if len(steps) == 1 else 'up to '}"
            f"{steps[-1]:g} h long. Within a step, only the time without "
            "supply counts as lost load.")
    if differs:
        notes.append(
            f"Batteries and repairs run in steps of {_hours_text(steps)} here. "
            f"The solve counted each step as "
            f"{_hours_text(sorted({float(x) for x in w}))} for the batteries, "
            "so the two can differ.")
    return (None if hourly else step), {
        "step_hours": steps,
        "stores_weight_hours": sorted({float(x) for x in w}),
        "notes": notes}


def _hours_text(values) -> str:
    if len(values) == 1:
        return f"{values[0]:g} h"
    return f"{values[0]:g} to {values[-1]:g} h"


def snapshot_inputs(n, *, vre_assets=(), keep_zero_capacity=False, cfg=None,
                    demand_scaled_in_place: bool = False,
                    ports=None, beside=(), firm_aside=None,
                    island=None) -> MCInputs:
    """
    Freeze a network into MCInputs. Call this ONCE under the PyPSAService lock;
    everything downstream is lock-free (spec §1).

    ``keep_zero_capacity`` is threaded straight through to
    ``fleet_and_residual`` and applied to the storage extraction too
    (coupling-loop spec §1.2): with ``True``, generators and storage rows that
    clear every scope test except a positive capacity stay in the snapshot at
    0.0 — the units draw their outage chains and contribute 0 MW, the stores
    are dispatch-inert (``p_nom_mw = e_nom_mwh = 0.0``, so ``_dispatch``
    gives and takes exactly nothing). What that buys is a fleet whose
    MEMBERSHIP is invariant across solves that differ only in what was built,
    which is what keeps ``sample_capacity``'s positional substreams — and
    therefore common random numbers — alive across a coupling loop's iterates.
    Default ``False`` changes nothing: the MC study endpoint and ELCC take it.

    Units/residual/weights come from ``fleet_and_residual`` unchanged — see the
    module docstring on the membership invariant. Storage rows are the new
    part: electrical buses only, with ``slack.py``'s carrier and name tests
    applied to the STORAGE frame. There is no storage slack mask today because
    every slack the solver creates is a Generator (VOLL and DSR alike, already
    excluded upstream), but testing here anyway is the cheap half of defence in
    depth: the day a slack store appears it must not be counted as a resource.
    """
    from services.adequacy.copt import fleet_and_residual
    from services.adequacy.metrics import horizon_years
    from services.carrier_kind import electric_buses
    from services.adequacy.slack import is_slack_carrier, is_slack_name

    # Phase 12c-0: the LP's demand basis, threaded to the one place demand
    # is built (the fifteenth finding).
    # E4-38: which supply reaches a load, and when. ``ports`` is ``connected``'s;
    # ``beside`` names the supplies the caller adds, ``(name, bus, MW)``, and
    # ``firm_aside`` the MW of those of them that never fail and are no unit,
    # in the hours in which they reach no load.
    from services.adequacy.aside import asides
    from services.adequacy.connected import (
        connected, reach_lines, spare_supply, stores_differ)

    seen = connected(n, cfg, demand_scaled_in_place=demand_scaled_in_place, ports=ports)
    netted_mw: dict = {}
    units, residual, weights = fleet_and_residual(
        n, keep_zero_capacity=keep_zero_capacity, cfg=cfg,
        demand_scaled_in_place=demand_scaled_in_place, seen=seen,
        netted_mw=netted_mw, island=island)
    snapshots = n.snapshots

    # np.ascontiguousarray on .to_numpy(copy=True): no view onto a pandas block
    # can survive the lock release (spec §2.1).
    res = np.ascontiguousarray(
        np.asarray(residual.reindex(snapshots).to_numpy(), dtype=np.float64))
    w = np.ascontiguousarray(
        np.asarray(weights.reindex(snapshots).to_numpy(), dtype=np.float64))

    storage: list[StorageSpec] = []
    store_buses: list[str] = []
    from services.solver import bess_roles
    from services.solver.storage_inventory import SPLIT, list_storages, storage_notes
    entries = list_storages(n)
    notes = list(storage_notes(n, entries))
    blocks = _period_blocks(snapshots)
    if entries:
        from services.adequacy.activity import ActivityContext
        from services.adequacy.occurrence import (
            OutageRateError,
            basis_refusal,
            rate_is_usable,
            refuse_bases,
            resolve_outage_params,
        )
        elec_buses = electric_buses(n)
        # AS-11: a split storage (Store + charger/discharger Links) is read
        # like the equal StorageUnit: power is the charger's row, so its
        # activity and vintages come from the links frame; its outage rate
        # from the Store, which carries the storage's carrier.
        ctxs: dict[str, ActivityContext] = {}
        params: dict[str, object] = {}
        bad_rates: list[str] = []
        bad_bases: list[str] = []
        for e in entries:
            frame = getattr(n, e.power_component)
            row = frame.loc[e.power_row]
            if is_slack_name(e.name) or is_slack_carrier(e.carrier):
                continue
            if e.bus not in elec_buses:
                continue
            # DC chain 04 (GK A C5): the LP's role rule. A load-side battery's ride-through is sub-hourly, so the
            # hourly walk credits it no discharge (`bess_roles.hourly_credit`).
            # DC chain 73b: a split Store's role through `store_role` (an unset smoothing_tier Store is load side),
            # the reader the four-stage table and the BESS floor rows use, so one fleet has one role.
            role = bess_roles.store_role(n.stores, e.name) if e.layout == SPLIT else bess_roles.role_of(frame, e.name)
            if not bess_roles.hourly_credit(role):
                notes.append(f"{e.name}: load-side BESS: no hourly discharge credited (ride-through is sub-hourly; issue 07)")
                continue
            if e.power_component not in ctxs:
                ctxs[e.power_component] = ActivityContext(n, e.power_component, blocks)
            # Phase 12d: `solved_capacity`'s rule per period, through the
            # same activity context the generator walk uses; `p_nom_mw` is
            # the maximum over the blocks and the series carries the rest.
            if e.layout == SPLIT:
                p_nom, su_series, p_act, mwh_series = _split_capacity(
                    n, ctxs[e.power_component], e)
                if p_nom <= 0 and p_act > 0:
                    # GK A (AS-11a): built, but a Link's availability is 0
                    # throughout (e.g. a migrated discharge-only unit).
                    blocked = [lk for lk in (e.charger, e.discharger)
                               if all(_block_pu(n, lk, a, b) <= 0.0 for _l, a, b in blocks)]
                    if blocked:
                        notes.append(f"{e.name}: p_max_pu of {' and '.join(blocked)} is 0 in "
                                     "every block; not counted")
                    else:   # no block has both Links available (and its Store active)
                        notes.append(f"{e.name}: no block has both {e.charger} and {e.discharger} "
                                     "available (p_max_pu above 0) with its Store active; not counted")
            else:
                mwh_series = None
                p_nom, su_series = ctxs[e.power_component].capacity_series(e.power_row, row)
                p_nom, su_series, p_act = _su_availability(
                    n, ctxs[e.power_component], e.power_row, row, p_nom, su_series)
                if _inflow_fed(n, e.name):
                    notes.append(f"{e.name}: inflow-fed; counted at its dispatch power, inflow not modelled")
                if p_nom <= 0 and p_act > 0:
                    notes.append(f"{e.name}: p_max_pu or -p_min_pu is 0 in every block; not counted")
            if p_nom <= 0 and not keep_zero_capacity:
                continue
            if e.layout == SPLIT:
                # The SU rule: E follows P's max-over-blocks ratio (activity
                # and vintages; E/P is the Store's solved ratio).
                e_nom = (e.e_nom_mwh * (p_act / e.p_nom_mw)) if e.p_nom_mw > 0 else 0.0
                if mwh_series is not None:
                    e_nom = float(mwh_series.max())
                occ_comp = "stores"
            else:
                try:
                    max_hours = float(row["max_hours"])
                except (KeyError, TypeError, ValueError):
                    max_hours = 0.0
                if not math.isfinite(max_hours) or max_hours < 0:
                    max_hours = 0.0
                e_nom = max_hours * p_act
                occ_comp = "storage_units"
            if occ_comp not in params:
                params[occ_comp] = resolve_outage_params(n, occ_comp)
            occ = params[occ_comp].loc[e.name]
            q_s = 0.0
            cite = ""
            if str(occ["source"]) != "missing":
                if (why := basis_refusal(occ)) is not None:
                    bad_bases.append(f"{e.name} ({why})")
                    continue
                if not rate_is_usable(occ["rate"]):
                    bad_rates.append(f"{e.name} (rate {float(occ['rate']):g})")
                    continue
                q_s = float(occ["rate"])
            if str(occ["source"]) == "carrier_default":
                from services.adequacy.occurrence import library_citation as _lib_cite
                carrier = e.carrier.strip().lower()
                cite = _lib_cite(carrier) or ""
            storage.append(StorageSpec(
                name=e.name,
                p_nom_mw=p_nom,
                e_nom_mwh=e_nom,
                eff_store=e.eff_store,
                eff_dispatch=e.eff_dispatch,
                capacity_series=su_series,
                energy_series=mwh_series,
                q=q_s,
                basis=str(occ["basis"] or ""),
                source=str(occ["source"]),
                library_citation=cite,
                connected=None if seen is None else seen.at(e.bus),
            ))
            store_buses.append(str(e.bus))
        refuse_bases(bad_bases, "storage asset(s)")
        if bad_rates:
            raise OutageRateError(
                "outage rate outside [0, 1) on "
                f"{len(bad_rates)} storage unit(s): {', '.join(bad_rates[:10])}"
                f"{' …' if len(bad_rates) > 10 else ''}. An outage rate is a "
                "probability-like unavailability; fix the value (or clear it "
                "so the per-carrier default applies).", bad=bad_rates)

    for note in notes:
        logger.warning("adequacy storage: %s", note)

    profiles: dict[str, np.ndarray] = {}
    gens = getattr(n, "generators", None)
    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    # Only genuinely MUST-TAKE generators may have a vre profile preserved.
    # Without this test the loop built a profile for whatever names the
    # request asked — a slack, a non-electrical generator — and kind="vre"
    # then priced it: a 9999 MW VoLL slack "un-netted" into the residual as
    # if it were wind. Membership is the same walk fleet_and_residual uses,
    # so the run and the candidates endpoint agree in BOTH directions; a name
    # that fails it is simply absent here, which _resolve turns into the
    # KeyError the route maps to 404.
    if vre_assets:
        from services.adequacy.activity import ActivityContext
        from services.adequacy.copt import must_take_generators
        _must_take = set(must_take_generators(n))
        gen_ctx = ActivityContext(n, "generators", blocks)
    else:
        _must_take = set()
        gen_ctx = None
    for name in vre_assets:
        if gens is None or name not in gens.index:
            # Silently absent rather than raising: the route turns a missing
            # ELCC asset into a 404 (spec §3), and a snapshot must not fail
            # because a caller asked about a name that has since been renamed.
            continue
        if name not in _must_take:
            continue
        # Phase 12d: the SAME per-period capacity the walk netted into the
        # residual (one function, `ActivityContext.capacity_series`), so
        # un-netting the preserved profile is exact.
        cap, cap_series = gen_ctx.capacity_series(name, gens.loc[name])
        cap_h = cap if cap_series is None else cap_series
        if p_max_pu_t is not None and name in getattr(p_max_pu_t, "columns", []):
            avail = p_max_pu_t[name].reindex(snapshots).fillna(0.0).to_numpy()
        else:
            try:
                static = float(gens.at[name, "p_max_pu"])
            except (KeyError, TypeError, ValueError):
                static = 1.0
            avail = np.full(len(snapshots), static, dtype=np.float64)
        mw = np.asarray(avail, dtype=np.float64) * cap_h
        when = None if seen is None else seen.at(gens.at[name, "bus"])
        profiles[str(name)] = np.ascontiguousarray(mw if when is None else mw * when)

    stores_w = n.snapshot_weightings["stores"].reindex(snapshots).to_numpy(
        dtype=np.float64)
    step_h, clock = step_clock(snapshots, stores_w, blocks)
    # Imported here: at module level it would load the solve stack into every
    # reader of `models.schemas`.
    from services.user_timeseries import averaged_load_note

    averaged = averaged_load_note(n)
    if averaged:
        clock = clock or {"step_hours": [1.0], "notes": [],
                          "stores_weight_hours": sorted({float(x) for x in stores_w})}
        clock = {**clock, "notes": [averaged, *clock["notes"]]}
    from services.adequacy.run_up import stretch_starts
    spare, charged, limits = spare_supply(
        n, seen, units, netted_mw, zip(storage, store_buses), beside)
    storage = [s if charged.get(s.name) is None and s.name not in limits
               else replace(s, chargeable=charged.get(s.name),
                            limits=limits.get(s.name, ())) for s in storage]
    hidden = spare and spare.hidden()
    gen_bus, firm_aside = n.generators["bus"], firm_aside or {}
    aside = asides(
        n, seen,
        [*((u.name, gen_bus[u.name]) for u in units),
         *((f"link:{name}", bus) for name, bus, _mw in beside if name not in firm_aside)],
        [*((g, gen_bus[g], mw) for g, mw in netted_mw.items()),
         *((name, bus, firm_aside[name]) for name, bus, _mw in beside if name in firm_aside)],
        [(s.name, bus) for s, bus in zip(storage, store_buses)])
    reach = tuple(reach_lines(n, seen, units, hidden, zip(storage, store_buses)))
    return MCInputs(
        step_h=step_h,
        stretches=stretch_starts(snapshots, w, step_h, blocks),
        clock=clock,
        units=tuple(units),
        residual=res,
        weights=w,
        periods=blocks,
        storage=tuple(storage),
        nyears=float(horizon_years(n)),
        vre_profiles=profiles,
        storage_notes=tuple(notes),
        fleet_notes=tuple(text for _kind, text in reach),
        reach=reach,
        hidden=hidden,
        spare=spare,
        aside=aside,
        stores_differ=stores_differ(n, seen, zip(storage, store_buses), aside),
        demand=None if seen is None or ports else sum(mw for _l, _b, mw in seen.wants),
    )


def _with_losses_back(stores, pockets) -> tuple:
    """``stores`` whose limit in common (``StorageSpec.limits``) also holds what
    is lost on the way back to the hub, which a run with ``pockets`` counts
    (``PocketSpec.back_eff``): only where all of them are in one pocket."""
    more: dict[str, np.ndarray] = {}
    for p in pockets:
        if not p.back_eff:
            continue
        # Of several Links the one that loses least: never hides an hour.
        arrives = np.max([np.where(np.asarray(mw) > 0, e, 0.0)
                          for mw, e in zip(p.back_mw, p.back_eff)], axis=0)
        arrives = np.where(arrives > 0, arrives, 1.0)
        groups: dict[str, tuple] = {}
        for s in stores:
            for group, most in s.limits:
                groups.setdefault(group, (most, []))[1].append(s.name)
        for group, (most, names) in groups.items():
            if group.startswith("reach") and set(names) <= set(p.stores):
                own = np.minimum(np.asarray(p.load, dtype=float), most)
                more[group] = own + (most - own) / arrives
    return tuple(s if not any(group in more for group, _most in s.limits)
                 else replace(s, limits=tuple((group, more.get(group, most))
                                              for group, most in s.limits))
                 for s in stores)


def with_pockets(inputs: MCInputs, pockets: tuple) -> MCInputs:
    """``inputs`` for a run with ``pockets``, which give the hub only what
    their Links take: what they can't send hides no shortfall (E4-38)."""
    if not pockets:
        return inputs
    inputs = replace(inputs, storage=_with_losses_back(inputs.storage, pockets))
    if inputs.hidden is None:
        return replace(inputs, pockets=pockets)
    was, hidden = inputs.hidden.note, inputs.spare.hidden(pockets)
    now = [] if hidden is None else [hidden.note]
    return replace(
        inputs,
        pockets=pockets,
        hidden=hidden,
        reach=(*(x for x in inputs.reach if x[0] != "apart"),
               *(("apart", x) for x in now)),
        fleet_notes=(*(x for x in inputs.fleet_notes if x != was), *now),
    )


# ── §2.2 transition math ──────────────────────────────────────────────────

@dataclass(frozen=True)
class Transition:
    p_fail: float           # per-step hazard of an up→down transition
    p_repair: float         # per-step hazard of a down→up transition
    mttr_hours: float       # AS USED (i.e. after the one-timestep floor)
    mttf_hours: float


def transition_probs(q, mttr_hours, *, name: str = "",
                     step_h: float = 1.0) -> Transition:
    """
    The two-state chain implied by an (unavailability, MTTR) pair:

        MTTF = MTTR·(1−q)/q,   p_fail = 1/MTTF,   p_repair = 1/MTTR

    NO SILENT COERCION (spec §2.2, plan review finding 3). The v1 design
    clamped both probabilities into (0, 1], which quietly broke the stationary
    identity ``q = MTTR/(MTTR+MTTF)`` for sub-hour parameters — the model then
    simulated a different unavailability than the one the user entered, in the
    optimistic direction, with nothing said. Instead:

    * MTTR is FLOORED at one timestep (1 h) with a logged warning naming the
      unit. The floor preserves stationarity exactly: q depends only on the
      RATIO MTTF/MTTR, and flooring MTTR rescales MTTF with it.
    * A pair whose implied MTTF is under one hour is REJECTED — that is an
      inconsistent pair (the occurrence validator flags the same class via
      events/yr), and it surfaces as a 422 at the route rather than as a
      plausible-looking number.

    Sojourns are geometric (PRAS-standard): ``P(run = 1) = 1/MTTR`` per outage.
    Persistence is a statement about the MEAN run, not a floor on run length.
    A minimum-duration/semi-Markov repair model would preserve stationary
    availability by renewal-reward but break the memoryless stationary start
    that hour 0 depends on (it would need equilibrium residual-life
    initialisation) — a recorded non-goal, not an oversight.

    ``step_h`` (E4-03): the step's length in hours. At one hour the numbers
    above. At any other, the hazards are per STEP, exact in q:
    ``p_repair = min(1, step/MTTR, (1−q)/q)`` and
    ``p_fail = p_repair·q/(1−q)``: a repair shorter than the step lasts one
    step, and the last bound keeps ``p_fail ≤ 1``. The MTTR read is the one
    given (not floored at an hour), and what is refused is what an hourly
    step refuses.
    """
    q = float(q)
    if not math.isfinite(q) or q < 0.0:
        raise ValueError(f"unit {name!r}: unavailability {q!r} is not a "
                         "probability")
    # Upstream (`copt.fleet_and_residual`, which every sampler entry point
    # walks through) refuses q outside [0, 1) with `OutageRateError`; assert
    # anyway — a certainly-dead unit has no MTTF and must never reach the
    # sampler as one.
    assert q < 1.0, (f"unit {name!r}: unavailability {q} ≥ 1 must be rejected "
                     "by the occurrence validator before sampling")

    step = float(step_h)
    mttr = float(mttr_hours)
    given = mttr if math.isfinite(mttr) and mttr > 0.0 else 1.0
    if not math.isfinite(mttr) or mttr < 1.0:
        if step == 1.0:
            logger.warning(
                "adequacy MC: MTTR %r h for unit %r is below one timestep — "
                "floored to 1 h (stationary unavailability preserved)",
                mttr_hours, name)
        mttr = 1.0

    if q <= 0.0:
        # Deterministically up. No chain, no RNG (see sample_capacity).
        if step != 1.0:
            p_repair = min(1.0, step / given)
            return Transition(p_fail=0.0, p_repair=p_repair,
                              mttr_hours=step / p_repair,
                              mttf_hours=float("inf"))
        return Transition(p_fail=0.0, p_repair=1.0 / mttr,
                          mttr_hours=mttr, mttf_hours=float("inf"))

    mttf = mttr * (1.0 - q) / q
    if mttf < 1.0:
        raise ValueError(
            f"unit {name!r}: implied MTTF {mttf:.4g} h < 1 h — inconsistent "
            f"(unavailability {q:g}, MTTR {mttr:g} h) pair")
    if step != 1.0:
        p_repair = min(1.0, step / given, (1.0 - q) / q)
        p_fail = p_repair * q / (1.0 - q)
        return Transition(p_fail=p_fail, p_repair=p_repair,
                          mttr_hours=step / p_repair, mttf_hours=step / p_fail)
    # Both are now guaranteed ≤ 1 by construction, so nothing is clamped.
    return Transition(p_fail=1.0 / mttf, p_repair=1.0 / mttr,
                      mttr_hours=mttr, mttf_hours=mttf)


# ── §2.3 sampling: the CRN stream contract ────────────────────────────────

def _with(run_up) -> dict:
    """``run_up`` for a sampler, only where there is one: a stand-in without
    the keyword still runs."""
    return {"run_up": run_up} if any(run_up) else {}


def _run_up_chain(rng, u, first: int, start: int, out, step_h) -> None:
    """E4-35: fill ``out[first:start]`` backwards from ``out[start]``. A
    two-state chain with a stationary start has the same chances in both
    directions, so a step back takes the hazards of the step it crosses."""
    q = float(u.q)
    draws = out.shape[1]
    state = out[start]
    fixed = transition_probs(q, u.mttr_hours, name=u.name) if step_h is None else None
    steps = {} if fixed is not None else {
        float(d): transition_probs(q, u.mttr_hours, name=u.name, step_h=float(d))
        for d in np.unique(step_h[first:start])}
    for h in range(start - 1, first - 1, -1):
        t = fixed or steps[float(step_h[h])]
        col = rng.random(draws)
        state = (state & (col >= t.p_fail)) | (~state & (col < t.p_repair))
        out[h] = state


def _unit_chain(stream, u, H, draws, blocks, out,  # noqa: N803
                step_h=None, run_up=()) -> None:
    """Fill ``out`` (``(H, draws)`` bool, hour-major) with unit ``u``'s
    up/down path from its OWN ``stream``: one ``(H, draws)`` block of uniforms,
    a stationary start at each block boundary and geometric sojourns. The one
    chain both ``sample_capacity`` and ``sample_unit_states`` run, so the RBD
    cross-check simulates exactly the outages the adequacy MC does.
    ``step_h`` ``(H,)``: each step's length; the state an hour in was held
    for the step BEFORE it, so that step's hazards decide the change."""
    if getattr(u, "certain_outage", False):
        return _certain_outage_chain(stream, u, H, draws, blocks, out, step_h)
    q = float(u.q)
    if step_h is None:
        t = transition_probs(q, u.mttr_hours, name=u.name)
        p_fail, p_repair = t.p_fail, t.p_repair
        by_step = None
    else:
        by_step = {float(d): transition_probs(q, u.mttr_hours, name=u.name,
                                              step_h=float(d))
                   for d in np.unique(step_h)}
    # The counted steps keep their uniforms, and the step before each stays the
    # counted one, whatever the run-up.
    counted = np.ones(H, dtype=bool)
    for first, start in run_up:
        counted[first:start] = False
    u01 = stream.random((int(counted.sum()), draws))
    row = 0
    for _label, start, end in blocks:
        steps = (start + np.flatnonzero(counted[start:end])).tolist()
        # Stationary start: up with probability 1−q. No burn-in, and hour 0
        # of every block is a usable hour (spec §2.3, T6).
        state = u01[row] >= q
        out[steps[0]] = state
        for was, h in zip(steps, steps[1:]):
            row += 1
            col = u01[row]
            if by_step is not None:
                t = by_step[float(step_h[was])]
                p_fail, p_repair = t.p_fail, t.p_repair
            # Geometric sojourns: survive up w.p. 1−p_fail, repair w.p.
            # p_repair. One uniform per (draw, hour) — the hazard applied
            # depends on the state, so the draw is reused, not re-drawn.
            state = (state & (col >= p_fail)) | (~state & (col < p_repair))
            out[h] = state
        row += 1
    if run_up:
        rng = _run_up_stream(stream)
        for first, start in run_up:
            _run_up_chain(rng, u, first, start, out, step_h)


def _some_of(n, p: float) -> np.ndarray:
    """The chance that at least one of ``n`` things with the chance ``p`` each happens."""
    if p >= 1.0:
        return (n > 0).astype(np.float64)
    return -np.expm1(n * math.log1p(-p))


def _at_least_one(rng, n, p: float) -> np.ndarray:
    """How many of ``n`` (1 or more) things with the chance ``p`` each happen, given that one does: the place of the
    first of them, then the ones after it."""
    first = np.ones(n.shape)
    if p < 1.0:
        first = np.ceil(np.log1p(-rng.random(n.shape) * _some_of(n, p)) / math.log1p(-p))
    return 1 + rng.binomial(n - np.clip(first, 1, n).astype(np.int64), p)


def _after_a_change(rng, t: Transition, m: int, out) -> np.ndarray:
    """How many of ``m`` machines are out after a step in which something changed, ``out`` before it."""
    up = m - out
    repair, fail = _some_of(out, t.p_repair), _some_of(up, t.p_fail)
    repaired, failed = np.zeros_like(out), np.zeros_like(out)
    a = rng.random(out.shape) * (repair + (1.0 - repair) * fail) < repair
    repaired[a] = _at_least_one(rng, out[a], t.p_repair)
    failed[a] = rng.binomial(up[a], t.p_fail)
    failed[~a] = _at_least_one(rng, up[~a], t.p_fail)
    return out + failed - repaired


def _machines_out(rng, laws, m: int, out, steps) -> np.ndarray:
    """``(steps + 1, draws)``: how many of ``m`` machines are out, ``out`` of them at first; across step ``i`` each has
    the ``Transition`` ``laws[steps[i]]``. In most steps nothing changes, so the time to the next change is drawn,
    then what changed: as exact as step by step."""
    n, draws = len(steps), len(out)
    path = np.zeros((n + 1, draws), dtype=np.min_scalar_type(-m - 1))
    path[0] = out
    # What each machine that is out, or up, adds to -log(nothing changes) in a step.
    repair, fail = (np.array([-max(math.log1p(-p), -700.0) if p < 1.0 else 700.0 for p in ps])
                    for ps in ([t.p_repair for t in laws], [t.p_fail for t in laws]))
    even = len(laws) == 1
    if not even:
        repair_by, fail_by = (np.concatenate([[0.0], np.cumsum(x[steps])]) for x in (repair, fail))
    who, at = np.arange(draws), np.zeros(draws, dtype=np.int64)
    out = np.array(out, dtype=np.int64)
    while who.size:
        wait = rng.standard_exponential(who.size)
        if even:
            hit = at + np.minimum(wait / (out * repair[0] + (m - out) * fail[0]), n).astype(np.int64)
        else:
            hit = np.empty_like(at)
            for d in np.unique(out):
                mine = out == d
                passed = d * repair_by + (m - d) * fail_by
                hit[mine] = np.searchsorted(passed, passed[at[mine]] + wait[mine], side="right") - 1
        left = hit < n
        who, hit, out = who[left], hit[left], out[left]
        after = out.copy()
        for i, t in enumerate(laws):
            mine = slice(None) if even else steps[hit] == i
            after[mine] = _after_a_change(rng, t, m, out[mine])
        path[hit + 1, who] = after - out
        out, at = after, hit + 1
    return np.cumsum(path, axis=0, dtype=path.dtype, out=path)


def _park(stream, u, H, draws, blocks, step_h, totals,  # noqa: N803
          event_up, out_mask, run_up=()) -> None:
    """Add a park's equal machines to every ``(array, MW with all of them up)`` of ``totals``: the first one
    by ``_unit_chain`` from the park's own ``stream``, so a stage with one
    machine is that machine, and of the others how many are out, from a stream
    below it. That number is a Markov chain itself, so this is exact for any
    number of machines. It has the same chances in both directions, so the
    steps of a ``run_up`` are drawn back from the counted ones as in
    ``_unit_chain``. A common cause (``event_up``, ``(H, draws)``: none of them
    happens) and a maintenance window take all of them. A certain outage of the park is the first machine's: by symmetry
    and the sum over the machines that bounds an outage of any of them."""
    first = np.empty((H, draws), dtype=bool)
    _unit_chain(stream, u, H, draws, blocks, first, step_h, **_with(run_up))
    others = stream.spawn(1)[0]
    before = {start: start0 for start0, start in run_up}
    back = _run_up_stream(others) if before else None
    q = float(u.q)
    lengths, kinds = (([None], np.zeros(H, dtype=np.int64)) if step_h is None
                      else np.unique(step_h, return_inverse=True))
    laws = [transition_probs(q, u.mttr_hours, name=u.name,
                             **({} if d is None else {"step_h": float(d)}))
            for d in lengths]
    totals = [(total, np.broadcast_to(np.asarray(mw, dtype=np.float64).reshape(-1), (H,)))
              for total, mw in totals]

    def add(k, down, hours):
        for out, h in zip(down, hours):
            if out_mask is not None and out_mask[h]:
                continue
            up = first[h] + (k - 1 - out)
            if event_up is not None:
                up = np.where(event_up[h], up, 0)
            for total, mw in totals:
                total[h] += mw[h] / k * up

    for _label, start, end in blocks:
        k = machines_in(u, start, end)
        counted = np.ones(end - start, dtype=bool)
        for to, at in before.items():
            counted[max(at - start, 0):max(to - start, 0)] = False
        hours = start + np.flatnonzero(counted)
        down = _machines_out(others, laws, k - 1,
                             others.binomial(k - 1, q, size=draws),
                             kinds[hours[:-1]])
        add(k, down, hours)
        for i in np.flatnonzero([h in before for h in hours.tolist()]):
            earlier = np.arange(hours[i] - 1, before[hours[i]] - 1, -1)
            add(k, _machines_out(back, laws, k - 1, down[i],
                                 kinds[earlier])[1:], earlier)


def _plant_chain(stream, u, H, draws, blocks, step_h=None,  # noqa: N803
                 run_up=(), up=None) -> np.ndarray:
    """``(H, draws)``: the part of a plant's capacity that is up, from a chain
    of each of its units and their joint failures (``plant_chain``, E4-56).
    Every block starts from the stationary state of the units built by then.
    It reads only the row's own ``stream``; the counted hours read it as if
    there were no ``run_up``, whose steps are drawn back from them as in
    ``_unit_chain``. With units that are down in every draw the whole block is
    one chain, as in ``_certain_outage_chain``. ``up``: an ``(H, units, draws)``
    bool to fill with each unit's own state."""
    from services.adequacy import plant_chain

    out = np.empty((H, draws), dtype=np.float64)
    before = {start: first for first, start in run_up}
    back = None
    marks = getattr(u, "certain_outage", None) or (0,) * len(blocks)
    for (_label, start, end), level in zip(blocks, marks):
        shares = plant_chain.shares_at(u, start) or (1.0,)
        part = np.asarray(shares, dtype=np.float64) / math.fsum(shares)
        hours = np.ones(end - start, dtype=bool)
        if not level:
            for at, to in before.items():
                hours[max(to - start, 0):max(at - start, 0)] = False
        hours = (start + np.flatnonzero(hours)).tolist()
        laws = [plant_chain.law_at(u, len(shares), h, step_h) for h in hours]
        first, laws = laws[0], laws[:-1]
        steps = (_plant_steps(stream, first, laws, draws) if not level
                 else _plant_steps_given(stream, first, laws, draws, level))
        for h, down in zip(hours, steps):
            # Exactly the whole when all are up, whatever the parts' rounding.
            out[h] = np.where(down.any(axis=0), part @ ~down, 1.0)
            if up is not None:
                up[h, :len(down)] = ~down
            if level or h not in before:
                continue
            back = back or _run_up_stream(stream)
            earlier = range(h - 1, before[h] - 1, -1)
            laws_back = [plant_chain.law_at(u, len(shares), t, step_h)
                         for t in earlier]
            for t, was in zip(earlier, _plant_steps_back(back, down, laws_back)):
                out[t] = np.where(was.any(axis=0), part @ ~was, 1.0)
                if up is not None:
                    up[t, :len(was)] = ~was
    return out


def _run_up_stream(stream):
    """The run-up's own random numbers beside a chain's ``stream`` (E4-35)."""
    seed = stream.bit_generator.seed_seq
    return np.random.default_rng(np.random.SeedSequence(
        entropy=seed.entropy, spawn_key=(*seed.spawn_key, _RUN_UP_KEY)))


def _some(stream, m: int, count) -> np.ndarray:
    """``(m, len(count))`` True for ``count`` of ``m`` units chosen at random."""
    rank = stream.random((m, len(count))).argsort(axis=0).argsort(axis=0)
    return rank < count


def _pick(stream, chances, size: int) -> np.ndarray:
    cum = np.cumsum(chances)
    at = np.searchsorted(cum, stream.random(size) * cum[-1], side="right")
    return np.minimum(at, np.flatnonzero(chances)[-1])


def _plant_steps(stream, first, laws, draws):
    """Each step's ``(units, draws)`` mask of the units that are down."""
    m = first.m
    down = _some(stream, m, _pick(stream, first.stationary, draws))
    yield down
    for law in laws:
        u01 = stream.random((m, draws))
        fails = u01 < law.p_alone
        if law.events:
            # At most one joint failure a step; the units it takes are any.
            sizes, chances = zip(*law.events)
            which = np.searchsorted(np.cumsum(chances), stream.random(draws),
                                    side="right")
            hit = np.flatnonzero(which < len(sizes))
            if len(hit):
                fails[:, hit] |= _some(stream, m, np.asarray(sizes)[which[hit]])
        down = np.where(down, u01 >= law.p_repair, fails)
        yield down


def _plant_steps_given(stream, first, laws, draws, level):
    """``_plant_steps`` given that ``level`` or more units are down at once in
    every draw, at some step. How many are down is a chain of its own; until
    the level is reached, each of its steps is weighted with the chance to
    reach it from there (``plant_chain.reach_chances``). Which units they are
    is any choice of that number."""
    from services.adequacy import plant_chain

    m = first.m
    g = plant_chain.reach_chances(laws, level, m)
    count = _pick(stream, first.stationary * g[0], draws)
    down = _some(stream, m, count)
    reached = count >= level
    kept: dict = {}
    yield down
    for t, law in enumerate(laws):
        then = np.empty(draws, dtype=np.int64)
        for d in np.unique(count):
            for sure in (False, True):
                who = np.flatnonzero((count == d) & (reached == sure))
                if len(who):
                    row = law.transitions[d]
                    then[who] = _pick(stream, row if sure else row * g[t + 1], len(who))
        stays = _in_both(stream, law, count, then, kept)
        down = _next_units(stream, down, count, then, stays)
        count = then
        reached = reached | (count >= level)
        yield down


def _in_both(stream, law, count, then, kept: dict) -> np.ndarray:
    """Per draw, how many of the ``count`` units that are down still are one
    step later, when ``then`` are. ``kept``: the chances worked out so far."""
    from services.adequacy import plant_chain

    both = np.empty(len(count), dtype=np.int64)
    for d, d2 in set(zip(count.tolist(), then.tolist())):
        who = np.flatnonzero((count == d) & (then == d2))
        key = (id(law), d, d2)
        if key not in kept:
            kept[key] = plant_chain.stays_and_fails(law, d, d2)
        both[who] = _pick(stream, kept[key], len(who))
    return both


def _next_units(stream, down, count, then, both) -> np.ndarray:
    """``then`` units per draw, ``both`` of them among the ``count`` in ``down``:
    any choice is as likely as another."""
    # Ranked at random, the units that are down first: they take 0 .. count-1.
    rank = (stream.random(down.shape) + ~down).argsort(axis=0).argsort(axis=0)
    return np.where(down, rank < both, rank - count < then - both)


def _plant_steps_back(stream, down, laws):
    """The ``(units, draws)`` masks of the steps before ``down``, the nearest
    first (E4-35); ``laws``: that of each step. How many units are down has not
    the same chances in both directions, since joint failures come at once and
    repairs one by one. So each step back takes them from the long run of its
    law (Bayes), and which units they are is any choice of that number."""
    count = down.sum(axis=0)
    kept: dict = {}
    for law in laws:
        was = np.empty(len(count), dtype=np.int64)
        for d in np.unique(count):
            who = np.flatnonzero(count == d)
            was[who] = _pick(
                stream, law.stationary * law.transitions[:, d], len(who))
        both = _in_both(stream, law, was, count, kept)
        down = _next_units(stream, down, count, was, both)
        count = was
        yield down


def with_certain_outage(chain, levels=True):
    """``chain`` (a unit, a common-cause or a common-mode event) marked so that
    every draw holds an outage of it (``_certain_outage_chain``); for a plant,
    ``levels`` or more of its units at once, per period (0: as it comes)."""
    import copy

    marked = copy.copy(chain)
    object.__setattr__(marked, "certain_outage", levels)
    return marked


def without_certain_outages(inputs):
    """``inputs`` with no outage brought about in every draw (``with_certain_outage``)."""
    import copy

    def plain(chain):
        if not getattr(chain, "certain_outage", False):
            return chain
        chain = copy.copy(chain)
        del chain.__dict__["certain_outage"]
        return chain

    return replace(
        inputs, units=tuple(map(plain, inputs.units)),
        common_cause=tuple(map(plain, inputs.common_cause)),
        pockets=tuple(replace(p, certain=()) if p.certain else p for p in inputs.pockets))


def first_outage_chances(q, mttr_hours, steps: int, *, name: str = "",
                         step_h=None) -> np.ndarray:
    """``(steps,)``: the chance that a unit has been out by the end of each
    step, from the chain ``_unit_chain`` runs. The last entry is the chance
    that a draw holds an outage at all."""
    if step_h is None:
        fail = np.full(steps - 1, transition_probs(q, mttr_hours, name=name).p_fail)
    else:
        lengths, which = np.unique(np.asarray(step_h)[:steps - 1],
                                   return_inverse=True)
        fail = np.array([transition_probs(q, mttr_hours, name=name,
                                          step_h=float(d)).p_fail
                         for d in lengths])[which]
    up = (1.0 - float(q)) * np.cumprod(np.concatenate(([1.0], 1.0 - fail)))
    return 1.0 - up


def _certain_outage_chain(stream, u, H, draws, blocks, out,  # noqa: N803
                          step_h=None) -> None:
    """``_unit_chain`` given that every draw holds an outage in every block:
    the step at which the unit first goes down is drawn from its exact
    distribution, it is up before, and runs its normal chain after. It reads
    the unit's own ``stream`` in the same amount, so nothing else changes.
    Weighted by ``first_outage_chances``'s last entry, a figure of these
    draws is the part of the plain figure that comes from outages of ``u``."""
    q = float(u.q)
    lengths = {None} if step_h is None else {float(d) for d in np.unique(step_h)}
    by_step = {d: transition_probs(q, u.mttr_hours, name=u.name,
                                   **({} if d is None else {"step_h": d}))
               for d in lengths}
    u01 = stream.random((H, draws))
    for _label, start, end in blocks:
        by = first_outage_chances(
            q, u.mttr_hours, end - start, name=u.name,
            step_h=None if step_h is None else step_h[start:end])
        # The first step's uniform picks the first outage; the later steps'
        # uniforms are only read after it.
        first = np.searchsorted(by, u01[start] * by[-1], side="right")
        first = start + np.minimum(first, end - start - 1)
        state = first != start
        out[start] = state
        for h in range(start + 1, end):
            t = by_step[None if step_h is None else float(step_h[h - 1])]
            col = u01[h]
            state = (state & (col >= t.p_fail)) | (~state & (col < t.p_repair))
            state = np.where(h < first, True, np.where(h == first, False, state))
            out[h] = state


def _shock_paths(rng, units, common_cause, H, draws, blocks,  # noqa: N803
                 step_h=None, run_up=()):
    """Each common-cause event's up path ``(H, draws)`` and the event indices of
    each member unit (one that several events take out is up only while none of
    them is on). The events' streams are spawned from ``rng`` AFTER the
    units', so every unit keeps its own stream (the CRN contract) and a fleet
    without events draws exactly what it drew before."""
    common_cause = tuple(common_cause)
    if not common_cause:
        return [], {}
    member_of: dict[int, list[int]] = {}
    for j, ev in enumerate(common_cause):
        for i in ev.members:
            if not 0 <= int(i) < len(units):
                raise ValueError(f"common-cause event {ev.name}: member index "
                                 f"{i} is not a unit of the fleet")
            events = member_of.setdefault(int(i), [])
            if j in events:
                raise ValueError(f"common-cause event {ev.name}: unit "
                                 f"{units[int(i)].name} is a member twice")
            events.append(j)
    paths = []
    for stream, ev in zip(rng.spawn(len(common_cause)), common_cause):
        path = np.ones((H, draws), dtype=bool)
        if float(ev.q) > 0.0:
            _unit_chain(stream, ev, H, draws, blocks, path, step_h, **_with(run_up))
        paths.append(path)
    return paths, member_of


def sample_capacity(units, H, draws, seed, *, exclude=frozenset(),  # noqa: N803
                    periods=None, common_cause=(), planned_out=(),
                    step_h=None, run_up=(), states=None, aside=(),
                    stop_event=None) -> np.ndarray:
    """
    Available capacity, ``(draws, H)`` float64, summed over the fleet.
    ``_sample_capacity`` does the work; see it for the stream contract.
    """
    acc, _ = _sample_capacity(units, H, draws, seed, exclude=exclude,
                              periods=periods, common_cause=common_cause,
                              planned_out=planned_out, step_h=step_h,
                              run_up=run_up, states=states, aside=aside,
                              stop_event=stop_event)
    return np.ascontiguousarray(acc.T)


def _unit_capacity(u, H: int):  # noqa: N803
    """What unit ``u`` gives while it is up, in MW: a number, or an ``(H, 1)``
    column when it differs by hour."""
    prof = getattr(u, "profile", None)
    cs = getattr(u, "capacity_series", None)
    if prof is None and cs is None:
        cap = float(u.capacity_mw)
    elif cs is None:
        # Phase 12c-pre: UP is the series' value that hour, DOWN is zero.
        # An (H, 1) column broadcasts over draws in the very same
        # `np.add(..., where=state_path)` below — the chain, its stream
        # and its consumption are untouched, and a unit without a
        # profile takes the scalar path byte-for-byte as before (M2).
        prof = np.asarray(prof, dtype=np.float64)
        if prof.shape != (H,):
            raise ValueError(
                f"unit “{u.name}”: profile has shape {prof.shape}, "
                f"expected ({H},)")
        cap = (prof * float(u.capacity_mw))[:, None]
    else:
        # Phase 12d: UP is the capacity the unit HAS that hour (its
        # series in MW — 0 in a period it is inactive in, a vintage's
        # partial size before the rest is built), times the profile.
        # Same column, same broadcast; an all-zero block is bit-identical
        # to excluding the unit there (E3).
        cs = np.asarray(cs, dtype=np.float64)
        if cs.shape != (H,):
            raise ValueError(
                f"unit “{u.name}”: capacity series has shape {cs.shape}, "
                f"expected ({H},)")
        if prof is not None:
            prof = np.asarray(prof, dtype=np.float64)
            if prof.shape != (H,):
                raise ValueError(
                    f"unit “{u.name}”: profile has shape {prof.shape}, "
                    f"expected ({H},)")
            cs = prof * cs
        cap = cs[:, None]
    return cap


def _no_failure_capacity(units, H, *, exclude=frozenset(),  # noqa: N803
                         planned_out=(), only=None) -> np.ndarray:
    """``(H,)`` MW: the fleet with no unit failed, planned outages as planned
    (BATTERY-RELIEF-2, B1). Summed in ``_sample_capacity``'s order, so a draw
    without a failure has exactly this. ``only``: these positions."""
    planned = {int(i): np.asarray(m, dtype=bool) for i, m in planned_out}
    acc = np.zeros((H, 1), dtype=np.float64)
    for i, u in enumerate(units):
        if i in exclude or (only is not None and i not in only):
            continue
        cap = _unit_capacity(u, H)
        if i in planned:
            cap = np.where(planned[i][:, None], 0.0, cap)
        acc += cap
    return acc[:, 0]


def _sample_capacity(units, H, draws, seed, *, exclude=frozenset(),  # noqa: N803
                     periods=None, common_cause=(), groups=(),
                     planned_out=(), step_h=None, run_up=(), states=None, aside=(),
                     stop_event=None) -> tuple:
    """
    ``(acc, parts)``, both hour-major ``(H, draws)`` float64: the fleet's
    available capacity, and per entry of ``groups`` (a set of unit
    positions) the part of it those units give (DC COH 28's pockets), from
    the same paths, so no extra draw is taken. float64 because rounding must
    stay far below ``SHORTFALL_TOL``: in float32 a fleet that exactly covers
    the load read short (E4-02).

    THE CRN STREAM CONTRACT (spec §2.3 — load-bearing, not an optimisation).
    Every unit owns its own RNG substream keyed by its POSITION in the FULL
    fleet: ``children = rng.spawn(len(units))`` and ``children[i]`` is unit
    *i*'s stream whether or not unit *i* is excluded. An excluded unit's path
    is still GENERATED — and discarded — so every other unit's draws are
    bitwise identical across exclusion sets. If instead a ``(draws × units)``
    matrix were sampled jointly, changing the unit count would shift every
    other unit's draws and common random numbers would silently die exactly
    where ELCC leans on them (plan [e2e] finding on the stream-keying trap).

    A ``q = 0`` unit still occupies its slot and consumes NOTHING: identity is
    positional and consumption is per-stream, so the other units are unaffected
    either way.

    ``planned_out`` (``MCInputs.planned_out``) takes a unit out in its masked
    hours, after any common-cause shock and before both the total and every
    pocket part; its chain still advances underneath, so no stream changes
    and the hours outside the masks are bit-identical (GK A (55) M2).

    ``aside``: ``(unit positions, (H, draws) array)`` of ``aside.Run``; each
    of those units adds its ``CoptUnit.aside`` to the array while it is up.

    ``periods`` (default: one block over the whole horizon) restarts the chain
    from the stationary distribution at each block boundary — required by
    spec §2.4 step 1, and kept here rather than in ``simulate`` so the restart
    consumes the unit's OWN stream and the CRN guarantee survives it.

    Memory: the ``(draws, H, units)`` cube is never materialised (it is ~287 MB
    for RTS-79's 32 units at 256 draws) — each unit's path is reduced into the
    accumulator and dropped. Arrays are hour-major internally because the hour
    loop walks the time axis; strided column access over a draw-major array
    costs a cache line per draw per hour.
    """
    units = tuple(units)
    H = int(H)
    draws = int(draws)
    blocks = tuple(periods) if periods else (("ALL", 0, H),)

    acc = np.zeros((H, draws), dtype=np.float64)
    parts = [np.zeros((H, draws), dtype=np.float64) for _ in groups]
    if not units or draws <= 0 or H <= 0:
        return acc, parts

    rng = np.random.default_rng(seed)
    children = rng.spawn(len(units))
    shock, member_of = _shock_paths(rng, units, common_cause, H, draws, blocks,
                                    step_h, **_with(run_up))
    state_path = np.empty((H, draws), dtype=bool)
    planned = {int(i): np.asarray(m, dtype=bool) for i, m in planned_out}
    for i, m in planned.items():
        if m.shape != (H,):
            raise ValueError(
                f"planned outage of unit {i}: mask has shape {m.shape}, "
                f"expected ({H},)")

    for i, u in enumerate(units):
        _check_stop(stop_event)
        cap = _unit_capacity(u, H)
        q = float(u.q)
        included = i not in exclude
        events = member_of.get(i, ())
        # Read only under ``included`` below: an excluded unit adds nothing.
        mine = [k for k, g in enumerate(groups) if i in g]
        behind = [into for at, into in aside
                  if i in at and getattr(u, "aside", None) is not None]
        out_mask = planned.get(i)
        if q <= 0.0 and not events and out_mask is None:
            # Deterministically up; children[i] is never advanced (see above).
            if states is not None and i in states:
                shares = getattr(u, "shares", ())
                states[i] = np.ones((H, len(shares), draws) if shares else (H, draws),
                                    dtype=bool)
            if included:
                acc += cap
                for k in mine:
                    parts[k] += cap
                for into in behind:
                    into += u.aside[:, None]
            continue

        # One block of uniforms per unit, consumed identically whether or not
        # the unit is included — that identity IS the bit-identity guarantee.
        if q > 0.0 and getattr(u, "machines", 1) > 1:
            up = np.ones((H, draws), dtype=bool)
            for j in events:
                up &= shock[j]
            totals = [(acc, cap), *((parts[k], cap) for k in mine),
                      *((into, u.aside) for into in behind)]
            _park(children[i], u, H, draws, blocks, step_h,
                  totals if included else [],
                  up if events else None, out_mask, run_up)
            continue
        level = own = None
        if states is not None and i in states and getattr(u, "shares", ()):
            own = np.ones((H, len(u.shares), draws), dtype=bool)
        if q > 0.0 and getattr(u, "shares", ()):
            level = _plant_chain(children[i], u, H, draws, blocks, step_h,
                                 up=own, **_with(run_up))
            state_path.fill(True)
        elif q > 0.0:
            _unit_chain(children[i], u, H, draws, blocks, state_path, step_h,
                        **_with(run_up))
        else:
            state_path.fill(True)
        for j in events:
            # Down whenever one of its common-cause events is (issue 15).
            state_path &= shock[j]
        if out_mask is not None:
            # Out for maintenance in its windows (DC chain 72 PR 2a).
            state_path[out_mask] = False
        if states is not None and i in states:
            states[i] = (state_path.copy() if own is None
                         else own & state_path[:, None])
        if included:
            if level is not None:
                cap = level * cap
            into_stores = None if not behind else (
                u.aside[:, None] * (1.0 if level is None else level))
            np.add(acc, cap, out=acc, where=state_path)
            for k in mine:
                np.add(parts[k], cap, out=parts[k], where=state_path)
            for into in behind:
                np.add(into, into_stores, out=into, where=state_path)

    return acc, parts


def sample_unit_states(units, H, draws, seed, *, periods=None,  # noqa: N803
                       common_cause=(), step_h=None) -> np.ndarray:
    """Per-unit up/down paths, ``(units, draws, H)`` bool (True = up).

    The same chains as ``sample_capacity`` under the same CRN stream contract
    (unit *i* owns ``rng.spawn(len(units))[i]``), kept per unit instead of
    summed: a reliability-block diagram needs WHICH units are up, not how many
    MW. For the same ``seed`` and fleet, ``(paths * capacity).sum(0)`` is
    ``sample_capacity``'s total. A ``q = 0`` unit is up throughout and draws
    nothing from its stream.
    """
    units = tuple(units)
    H = int(H)
    draws = int(draws)
    blocks = tuple(periods) if periods else (("ALL", 0, H),)
    out = np.ones((len(units), draws, max(H, 0)), dtype=bool)
    if not units or draws <= 0 or H <= 0:
        return out
    rng = np.random.default_rng(seed)
    children = rng.spawn(len(units))
    shock, member_of = _shock_paths(rng, units, common_cause, H, draws, blocks,
                                    step_h)
    state_path = np.empty((H, draws), dtype=bool)
    for i, u in enumerate(units):
        events = member_of.get(i, ())
        if float(u.q) > 0.0:
            _unit_chain(children[i], u, H, draws, blocks, state_path, step_h)
        elif not events:
            continue
        else:
            state_path.fill(True)
        for j in events:
            state_path &= shock[j]
        out[i] = state_path.T
    return out


def ctmc_stationary(rates) -> np.ndarray:
    """Stationary distribution of a continuous-time Markov chain.

    ``rates[i][j]`` (i ≠ j) is the transition rate i → j per hour; the
    diagonal is ignored. Solves ``πQ = 0, Σπ = 1`` exactly (one balance row
    replaced by the normalisation). An irreducible chain is required: a
    singular system raises ``ValueError`` rather than returning a guess.
    """
    r = np.array(rates, dtype=float)
    if r.ndim != 2 or r.shape[0] != r.shape[1] or r.shape[0] == 0:
        raise ValueError("CTMC rates must be a non-empty square matrix")
    if not np.all(np.isfinite(r)) or np.any(r < 0.0):
        raise ValueError("CTMC rates must be finite and non-negative")
    np.fill_diagonal(r, 0.0)
    q = r - np.diag(r.sum(axis=1))
    a = q.T.copy()
    a[-1, :] = 1.0
    b = np.zeros(len(r))
    b[-1] = 1.0
    try:
        pi = np.linalg.solve(a, b)
    except np.linalg.LinAlgError as exc:
        raise ValueError("CTMC is not irreducible: no unique stationary "
                         "distribution") from exc
    return pi


def sample_ctmc_states(rates, H, draws, rng) -> np.ndarray:  # noqa: N803
    """Hourly state paths of a CTMC, ``(draws, H)`` int, stationary start.

    The chain is UNIFORMISED: with ``m = ceil(max exit rate)`` steps per hour
    the step matrix ``P = I + Q/m`` is a valid stochastic matrix whose
    stationary distribution is the CTMC's EXACTLY (not to first order, as a
    plain one-hour Euler step would be). Each path starts from that
    distribution, so every hour's marginal is stationary and the time-average
    is an unbiased estimate of the closed form, the same property the unit
    chains above have. The state is read at each hour mark.

    ``rng`` is a ``numpy.random.Generator`` (one substream per chain, so a
    chain's draws do not depend on how many other chains are simulated).
    """
    r = np.array(rates, dtype=float)
    pi = ctmc_stationary(r)
    np.fill_diagonal(r, 0.0)
    H = int(H)
    draws = int(draws)
    out = np.zeros((max(draws, 0), max(H, 0)), dtype=np.int8)
    if draws <= 0 or H <= 0:
        return out
    exit_rate = r.sum(axis=1)
    m = max(1, math.ceil(float(exit_rate.max())))
    step = r / m + np.diag(1.0 - exit_rate / m)
    cum = np.cumsum(step, axis=1)
    cum[:, -1] = 1.0  # rounding dust must not leave a gap above the last state
    pi_cum = np.cumsum(np.clip(pi, 0.0, None))
    pi_cum /= pi_cum[-1]
    state = np.searchsorted(pi_cum, rng.random(draws), side="right")
    out[:, 0] = state
    for h in range(1, H):
        for _ in range(m):
            u = rng.random(draws)
            state = (u[:, None] >= cum[state]).sum(axis=1)
        out[:, h] = state
    return out


# ── §2.4 simulation: non-anticipative storage dispatch ────────────────────

def _active_storage(inputs: MCInputs, storage_enabled: bool, exclude_storage):
    """The stores that dispatch in this run. ``exclude_storage`` accepts
    positional indices (mirroring ``exclude`` for units) or names, because
    ELCC removes a store BY NAME while the sampler removes a unit by slot."""
    if not storage_enabled:
        return ()
    excl = set(exclude_storage or ())
    return tuple(s for i, s in enumerate(inputs.storage)
                 if i not in excl and s.name not in excl)


def _dispatch(deficit, soc, p_nom, e_nom, eff_store, eff_dispatch, order,
              charge_room=None, give_room=None):
    """
    One hour of greedy, NON-ANTICIPATIVE dispatch, vectorised across draws.

    No lookahead of any kind: the store answers this hour's deficit with this
    hour's SoC. That is the whole point of the engine — the LP proxy's
    perfect-foresight storage is optimistic in a way no confidence interval
    reveals.

    Order is PINNED POLICY, not an optimum (spec §2.4): discharge in
    DESCENDING remaining energy, charge in ASCENDING. With one store it is
    irrelevant; with several it keeps the fleet's energy balanced, which is the
    behaviour an operator without foresight can actually implement.

    ``soc`` (S, draws) is mutated in place. Returns the post-storage deficit.
    ``p_nom`` is ``(S,)``, or ``(S, draws)`` when a store's power differs by
    draw (DC COH 28: a cut-off pocket's stores serve only the pocket).
    ``charge_room`` (E4-06): ``(row, room)``, the row of ``room`` ``(R, draws)``
    each store shares, MW its feeders leave for charging; ``room`` is used up.
    ``give_room`` (E4-28): the same for what the stores give.
    """
    n_store = len(soc)
    per_draw = np.ndim(p_nom) == 2
    # A draw is either in deficit or in surplus, never both, so the two passes
    # below are mutually exclusive per draw — the masks come out of the
    # arithmetic (need = 0 ⇒ give = 0) rather than out of an if.
    need = np.maximum(deficit, 0.0)
    surplus = np.maximum(-deficit, 0.0)

    # Most draws have nothing to serve and full stores: only the others move.
    cols = np.flatnonzero(need)
    left = need[cols]
    for r in range(n_store - 1 if cols.size else -1, -1, -1):  # descending SoC
        si = order[r][cols]
        cur = soc[si, cols]
        ed = eff_dispatch[si]
        pn = p_nom[si, cols] if per_draw else p_nom[si]
        give = np.minimum(np.minimum(pn, cur * ed), left)
        if give_room is not None:
            row, room = give_room
            give = np.minimum(give, room[row[si], cols])
            room[row[si], cols] -= give
        soc[si, cols] = cur - give / ed
        left -= give
    need[cols] = left

    cols = np.flatnonzero((surplus > 0.0) & (soc < e_nom[:, None]).any(axis=0))
    left = surplus[cols]
    for r in range(n_store if cols.size else 0):          # ascending SoC
        si = order[r][cols]
        cur = soc[si, cols]
        es = eff_store[si]
        headroom = np.maximum(e_nom[si] - cur, 0.0) / es
        pn = p_nom[si, cols] if per_draw else p_nom[si]
        take = np.minimum(np.minimum(pn, headroom), left)
        if charge_room is not None:
            row, room = charge_room
            take = np.minimum(take, room[row[si], cols])
            room[row[si], cols] -= take
        soc[si, cols] = cur + take * es
        left -= take
    surplus[cols] = left

    # Exactly one of the two terms is non-zero per draw.
    return need - surplus


def _dispatch_split(deficit, soc, p_nom, e_nom, eff_store, eff_dispatch, order,
                    split: Split | None, gate=None):
    """``_dispatch`` for the site's own balance. With a ``split`` every store
    serves its first part, then the free ones, with the power they have left,
    the rest (BATTERY-RELIEF-2, B3). ``_PocketRun`` does the same with its limits.
    ``gate``: ``store_gate``'s for this step, asked in each pass."""
    gate = gate or _ungated
    if split is None:
        return _dispatch(deficit, soc, gate(p_nom, deficit, soc), e_nom,
                         eff_store, eff_dispatch, order)
    p_nom = np.broadcast_to(p_nom if np.ndim(p_nom) == 2 else p_nom[:, None],
                            soc.shape)
    before = soc.copy()

    def once(need, able, by_power):
        given = np.maximum((before - soc) * eff_dispatch[:, None], 0.0)
        of = gate(np.where(able, np.maximum(p_nom - given, 0.0), 0.0), need, soc,
                  given=given, by_power=by_power)
        if by_power:
            return _discharge_by_power(need, soc, of, p_nom, eff_dispatch)
        return _dispatch(need, soc, of, e_nom, eff_store, eff_dispatch, order)

    return _served(deficit, split, once)


def _by_power(need, most, power, row=None, room=None) -> tuple:
    """``(left, give)``: ``need`` MW ``(draws,)`` shared by the stores in
    proportion to their ``power``, each up to its ``most`` ``(S, draws)``; what
    one cannot give the others do (E4-60). ``room`` ``(R, draws)``, used up:
    what the stores of one ``row`` may give together."""
    left = np.maximum(need, 0.0)
    give = np.zeros(most.shape)
    open_ = (most > 0.0) & (power > 0.0)
    while True:  # each round uses up a store, a room or the need in every draw
        open_ = open_ & (left > 0.0)
        if not open_.any():
            return left, give
        rate = np.where(open_, power, 0.0)

        def until(what, by):
            return np.divide(what, by, out=np.full(by.shape, np.inf), where=by > 0.0)

        served = until(left, rate.sum(axis=0))
        full = until(most - give, rate)
        span = np.minimum(served, full.min(axis=0))
        if room is not None:
            together = np.zeros(room.shape)
            np.add.at(together, row, rate)
            used = until(room, together)
            span = np.minimum(span, used.min(axis=0))
        span = np.where(np.isfinite(span), span, 0.0)
        end = span * (1.0 + 1e-12)
        ended = open_ & (full <= end)
        give = np.where(ended, most, give + rate * span)
        left = np.where(served <= end, 0.0, left - rate.sum(axis=0) * span)
        open_ = open_ & ~ended
        if room is not None:
            room[:] = np.where(used <= end, 0.0, room - together * span)
            open_ = open_ & (used > end)[row]


def _discharge_by_power(need, soc, p_nom, power, eff_dispatch, give_room=None):
    """``_dispatch``'s discharge with the need shared by ``power``: one hour,
    in which a store gives no more than it holds."""
    eff = eff_dispatch[:, None]
    left, give = _by_power(need, np.minimum(p_nom, soc * eff), power,
                           *(give_room or ()))
    soc[:] = np.maximum(soc - give / eff, 0.0)
    return left


def _ungated(power, need, soc, given=None, by_power=False):
    return power


def _fullest_first(need, soc, p_nom, e_nom, eff_store, eff_dispatch,
                   busy=None) -> tuple:
    """The stores' power at this moment under ``_dispatch``'s policy (E4-03):
    ``(rest, slope)``, the deficit after them ``(draws,)`` and each store's
    change of energy ``(S, draws)`` in MW.

    ``need`` MW is a deficit where positive, a surplus where negative. The
    fullest store serves a deficit first, the emptiest takes a surplus first.
    Stores at one level share what is left for them so that they stay level,
    each up to its own power: the limit of ``_dispatch`` for ever shorter
    steps.

    ``busy``: the draws still inside the step (``_follow_step``); the stores of
    any other stand still. None: all of them."""
    if busy is not None:
        rest, slope = need.copy(), np.zeros(soc.shape)
        rest[busy], slope[:, busy] = _fullest_first(
            need[busy], soc[:, busy],
            p_nom if p_nom.shape[1] == 1 else p_nom[:, busy],
            e_nom, eff_store, eff_dispatch)
        return rest, slope
    eff_s, eff_d = eff_store[:, None], eff_dispatch[:, None]
    tol = _empty_tol(e_nom)
    out = need > 0.0
    # One rule for both: ``rank`` falls while a store works; the highest first.
    rank = np.where(out, soc, -soc)
    open_ = (p_nom > 0.0) & np.where(out, soc > tol, soc < e_nom[:, None] - tol)
    share = np.where(out, eff_d, 1.0 / eff_s)  # MW per MW of change of energy
    left = np.abs(need)
    give = np.zeros(soc.shape)
    if len(soc) > FEW_STORES:
        above = _surely_full(rank, np.where(open_, p_nom, 0.0), left)
        give += np.where(above, p_nom, 0.0)
        left = np.maximum(left - give.sum(axis=0), 0.0)
        open_ = open_ & ~above
    while True:
        open_ = open_ & (left > 0.0)
        if not open_.any():
            break
        ranks = np.where(open_, rank, -np.inf)
        top = ranks.max(axis=0)
        level = open_ & (ranks >= top - LEVEL_TOL * np.maximum(np.abs(top), 1.0))
        open_ = open_ & ~level
        while level.any():  # level by level: who is at full power, who shares
            weight = np.where(level, share, 0.0)
            total = weight.sum(axis=0)
            part = weight * np.divide(left, total, out=np.zeros_like(left),
                                      where=total > 0.0)
            full = level & (part >= p_nom)
            some = full.any(axis=0)
            now = np.where(some, np.where(full, p_nom, 0.0), part)
            give += now
            left = np.where(some, left - now.sum(axis=0),
                            np.where(total > 0.0, 0.0, left))
            level = level & ~full & some
    return (np.where(out, left, -left),
            np.where(out, -give / eff_d, give * eff_s))


def _fullest_first_split(deficit, soc, p_nom, e_nom, eff_store, eff_dispatch,
                         split: Split | None, busy=None, gate=None) -> tuple:
    """``_dispatch_split`` at this moment, as ``_fullest_first``."""
    gate = gate or _ungated
    if split is None:
        return _fullest_first(deficit, soc, gate(p_nom, deficit, soc), e_nom,
                              eff_store, eff_dispatch, busy)
    slope = np.zeros(soc.shape)

    def once(need, able, by_power):
        nonlocal slope
        given = np.maximum(-slope, 0.0) * eff_dispatch[:, None]
        of = gate(np.where(able, np.maximum(p_nom - given, 0.0), 0.0), need, soc,
                  given=given, by_power=by_power)
        if by_power:
            left, more = _now_by_power(need, soc, of, p_nom, e_nom, eff_dispatch)
        else:
            left, more = _fullest_first(need, soc, of, e_nom, eff_store,
                                        eff_dispatch, busy)
        slope = slope + more
        return left

    return _served(deficit, split, once), slope


def _now_by_power(need, soc, p_nom, power, e_nom, eff_dispatch,
                  give_room=None) -> tuple:
    """``_discharge_by_power`` at this moment, as ``_fullest_first``. For draws
    already at the step's end too: ``_follow_step`` gives those no time."""
    left, give = _by_power(need, np.where(soc > _empty_tol(e_nom), p_nom, 0.0),
                           np.broadcast_to(power, soc.shape), *(give_room or ()))
    return left, -give / eff_dispatch[:, None]


def _surely_full(rank, power, left) -> np.ndarray:
    """``(S, draws)``: the stores that ``_fullest_first`` has at full power
    before it reaches the one at which ``left`` MW is used up. Those within the
    tolerance of that one stay for its own reading, level by level."""
    by = np.argsort(-rank, axis=0, kind="stable")
    served = np.cumsum(np.take_along_axis(power, by, axis=0), axis=0) >= left
    last = np.where(served.any(axis=0), served.argmax(axis=0), len(rank) - 1)
    end = np.take_along_axis(np.take_along_axis(rank, by, axis=0),
                             last[None], axis=0)[0]
    apart = 4.0 * LEVEL_TOL * np.maximum(np.maximum(np.abs(rank), np.abs(end)), 1.0)
    return (power > 0.0) & (rank > end + apart)


#: Up to this many stores, comparing every pair is the quickest way.
FEW_STORES = 8

#: Two stores are level within this share of their energy (at least 1 MWh of it).
LEVEL_TOL = 1e-9


def _empty_tol(e_nom) -> np.ndarray:
    """``(S, 1)`` MWh within which each store is empty or full: its own size
    decides, so a huge store beside it does not empty a small one."""
    return 1e-9 * np.maximum(e_nom, 1.0)[:, None]


def _next_change(soc, slope, e_nom, trade=0.0) -> np.ndarray:
    """``(draws,)``: hours until a store runs empty or full or two of them
    reach one level, at which ``_fullest_first``'s answer changes. ``trade``:
    the shortest time after which two stores may trade places, and the longest
    for which two level ones that drain unequally count as level (``_TRADE``)."""
    room = np.where(slope < 0.0, soc, e_nom[:, None] - soc)
    until = np.divide(room, np.abs(slope), out=np.full(soc.shape, np.inf),
                      where=slope != 0.0).min(axis=0, initial=np.inf)
    trade = np.broadcast_to(np.asarray(trade, dtype=np.float64), until.shape)
    if len(soc) <= FEW_STORES:
        return np.minimum(until, _first_meeting(soc, slope, trade))
    # In order of energy only neighbours can meet first: a store passes every
    # one between before it reaches the next. Stores at one level count as one
    # neighbour, with its fastest rise and its fastest fall.
    by = np.argsort(soc, axis=0, kind="stable")
    level = np.take_along_axis(soc, by, axis=0)
    rate = np.take_along_axis(slope, by, axis=0)
    # Half of LEVEL_TOL: a pair passed over here is level for
    # ``_fullest_first``, so none can cross unseen.
    near = 0.5 * LEVEL_TOL * np.maximum(level, 1.0)
    first = np.ones(level.shape, dtype=bool)
    first[1:] = np.diff(level, axis=0) > near[:-1]
    n_store, draws = level.shape
    start = np.flatnonzero(first.T)  # each level's first store, draw by draw
    flat = level.T.ravel()
    low = flat[start]
    high = flat[np.append(start[1:], flat.size) - 1]
    rise = np.maximum.reduceat(rate.T.ravel(), start)
    fall = np.minimum.reduceat(rate.T.ravel(), start)
    draw = start // n_store
    beside = draw[1:] == draw[:-1]
    closing = rise[:-1] - fall[1:]
    meet = np.divide(low[1:] - high[:-1], closing,
                     out=np.full(closing.shape, np.inf),
                     where=beside & (closing > 0.0))
    np.minimum.at(until, draw[1:], np.maximum(trade[draw[1:]], meet))
    # Level now but not for long: only one of them serves both parts.
    parts = (rise != fall) & (trade[draw] > 0.0)
    np.minimum.at(until, draw[parts], trade[draw[parts]])
    # Many small gaps in a row can make a level wider than the tolerance.
    wide = np.zeros(draws, dtype=bool)
    wide[draw[high - low > near.T.ravel()[start]]] = True
    if wide.any():
        until[wide] = np.minimum(until[wide],
                                 _first_meeting(soc[:, wide], slope[:, wide],
                                                trade[wide]))
    return until


def _first_meeting(soc, slope, trade) -> np.ndarray:
    """``_next_change``'s meetings with every pair of stores compared."""
    until = np.full(soc.shape[1], np.inf)
    for i in range(len(soc)):
        for j in range(i):
            gap = soc[i] - soc[j]
            closing = slope[j] - slope[i]
            near = 0.5 * LEVEL_TOL * np.maximum(np.minimum(soc[i], soc[j]), 1.0)
            meet = (np.abs(gap) > near) & (gap * closing > 0.0)
            until = np.minimum(until, np.maximum(trade, np.divide(
                gap, closing, out=np.full(gap.shape, np.inf), where=meet)))
            # Level now but not for long: only one of them serves both parts.
            parts = (np.abs(gap) <= near) & (closing != 0.0) & (trade > 0.0)
            until = np.where(parts, np.minimum(until, trade), until)
    return until


def _store_mw(slope, eff_store, eff_dispatch) -> np.ndarray:
    """``(S, draws)`` MW at the bus of stores whose energy changes by
    ``slope``: positive while they charge."""
    return np.where(slope > 0.0, slope / eff_store[:, None],
                    slope * eff_dispatch[:, None])


def _within_room(rest, slope, need, soc, p_nom, e_nom, eff_store, eff_dispatch,
                 busy, in_pocket, room, give) -> tuple:
    """``_fullest_first``'s ``(rest, slope)`` with the stores of each pocket
    charging at most ``room`` MW together (E4-06) and giving at most ``give``
    (E4-28): a pocket above it uses its own stores for that much, by the same
    rule, and the others share what is left, until no pocket is above."""
    p_nom, need = p_nom.copy(), need.copy()
    held = np.zeros(soc.shape)
    for _ in in_pocket:
        mw = _store_mw(slope, eff_store, eff_dispatch)
        limit = [np.where(need > 0.0, give[k], room[k])
                 for k in range(len(in_pocket))]
        over = [np.abs(mw[inside].sum(axis=0)) > limit[k] + SHORTFALL_TOL
                for k, inside in enumerate(in_pocket)]
        if not np.any(over):
            break
        for k, inside in enumerate(in_pocket):
            own = np.where(over[k], p_nom, 0.0) * inside[:, None]
            _, used = _fullest_first(
                np.where(over[k], np.copysign(limit[k], need), 0.0), soc, own,
                e_nom, eff_store, eff_dispatch, busy)
            held += used
            need += _store_mw(used, eff_store, eff_dispatch).sum(axis=0)
            p_nom = np.where(own > 0.0, 0.0, p_nom)
        rest, slope = _fullest_first(need, soc, p_nom, e_nom, eff_store,
                                     eff_dispatch, busy)
    return rest, slope + held


#: Changes inside one step (``_follow_step``) past which it stops with an error.
#: 20,000 random cases needed at most 15.
MAX_CHANGES = 1000

#: Where only some stores serve the held part (``Split.mixed``), two of them can
#: trade places as fullest without end. They then do so at most once per this
#: share of the step; only their order moves by it, no energy is made or lost.
_TRADE = 0.01


def _follow_step(dt: float, draws: int, fleets, flows, tally=None,
                 trade=0.0) -> tuple:
    """One step of ``dt`` hours followed from change to change (E4-03, GK A2):
    ``(hours, mwh)`` without supply per draw.

    Load and outages are constant in the step, so between two changes every
    power is. ``fleets``: ``(soc, e_nom)`` per group of stores, ``soc`` moved
    in place. ``flows(busy)`` answers for the present energies: the unserved MW,
    whether that is a shortfall, and each fleet's slope; ``busy`` are the draws
    that have not reached the step's end, None for all. ``tally(span)`` sees
    every span ``(draws,)`` after its ``flows``. ``trade``: ``_next_change``'s,
    for the first fleet."""
    left = np.full(draws, float(dt))
    hours = np.zeros(draws)
    mwh = np.zeros(draws)
    busy = None
    for _ in range(MAX_CHANGES):
        unserved, short, slopes = flows(busy)
        span = left.copy()
        at = slice(None) if busy is None else busy
        for k, ((soc, e_nom), slope) in enumerate(zip(fleets, slopes)):
            swap = 0.0 if k else trade if np.ndim(trade) == 0 else trade[at]
            span[at] = np.minimum(span[at], _next_change(
                soc[:, at], slope[:, at], e_nom, swap))
        hours += span * short
        mwh += span * unserved
        for (soc, e_nom), slope in zip(fleets, slopes):
            np.clip(soc + slope * span, 0.0, e_nom[:, None], out=soc)
        if tally is not None:
            tally(span)
        left = np.where(span < left, left - span, 0.0)
        if not left.any():
            return hours, mwh
        busy = None if left.all() else np.flatnonzero(left)
    raise RuntimeError(
        f"The storage dispatch changed more than {MAX_CHANGES} times within one "
        f"{dt:g} h time step and did not reach its end, so the simulation has no "
        "result. This is a fault in the program, not in the project.")


def block_store_arrays(stores, start: int, end: int, *, any_series: bool):
    """The dispatch arrays ``(n, p_nom, e_nom, eff_store, eff_dispatch)`` for
    one period block. Without a store series this is the fleet as built (the
    pre-12d arrays, once); with one, each store enters at its capacity IN
    THIS BLOCK — dropped at 0, its energy bound following the POWER fraction
    — so a store built in 2035 is not dispatched in 2030, and one at a
    part-built vintage carries a proportionally smaller reservoir (Phase 12d;
    module-level so the arrays can be pinned directly — shipped-code review,
    finding 3)."""
    # M6: the store's outage rate as an expected-value derate of BOTH power
    # and energy — a forced outage takes the whole unit out — the rule the
    # reserve margin already credits it by.
    #
    # The `else 1.0` is UNREACHABLE from `snapshot_inputs` and stays anyway
    # (whole-branch review, B2 — reviewed and kept, not overlooked). That
    # path sets `q = 0.0` for a store with no resolvable rate and REFUSES
    # the study outright (`OutageRateError`) for one whose rate is not in
    # [0, 1), so every `q` arriving here is already finite and in range.
    # This function is module-level and hand-built `StorageSpec`s reach it
    # from the tests and from any future caller, where "no usable rate" must
    # mean "no derate" rather than a NaN silently eating the whole fleet's
    # capacity — a wrong number with no error. Credit at 1.0 is the same
    # answer the margin gives an unpriceable asset.
    def _avail(s) -> float:
        q = float(getattr(s, "q", 0.0) or 0.0)
        return 1.0 - q if math.isfinite(q) and 0.0 <= q < 1.0 else 1.0

    if not any_series:
        kept = list(stores)
        p = np.array([s.p_nom_mw * _avail(s) for s in kept], dtype=np.float64)
        e = np.array([s.e_nom_mwh * _avail(s) for s in kept], dtype=np.float64)
    else:
        from services.adequacy.activity import block_capacity
        kept, p_l, e_l = [], [], []
        for s in stores:
            c = block_capacity(s.p_nom_mw, s.capacity_series, start, end)
            if c <= 0.0:  # the rule `_block_store_names` repeats
                continue
            kept.append(s)
            p_l.append(c * _avail(s))
            if s.energy_series is not None:
                e_l.append(block_capacity(s.e_nom_mwh, s.energy_series, start, end) * _avail(s))
                continue
            e_l.append((s.e_nom_mwh * (c / s.p_nom_mw) if s.p_nom_mw > 0 else 0.0)
                       * _avail(s))
        p = np.array(p_l, dtype=np.float64)
        e = np.array(e_l, dtype=np.float64)
    es = np.array([max(s.eff_store, 1e-12) for s in kept], dtype=np.float64)
    ed = np.array([max(s.eff_dispatch, 1e-12) for s in kept], dtype=np.float64)
    return len(kept), p, e, es, ed


def _served(deficit, split: Split | None, once):
    """What is left of the hub's deficit after ``once(need, which stores,
    whether they share it by power)`` for each part of it (BATTERY-RELIEF-2,
    B3): all of them serve the first, in ``Split.turns``' order where that is
    fixed, the free ones the rest."""
    every = np.ones((1, 1), dtype=bool)
    if split is None:
        return once(deficit, every, False)
    if split.turns is None:
        left = once(split.first, every, False)
    else:
        in_turn = split.fixed & (split.first > 0.0)
        left = once(np.where(in_turn, 0.0, split.first), every, False)
        need = np.where(in_turn, split.first, 0.0)
        for turn in range(split.turns.max() + 1):
            need = once(need, (split.turns == turn)[:, None], True)
        left = left + need
    return left + once(split.rest, split.free, False)


class _PocketRun:
    """DC COH 28: the pockets' part of one hour loop, shared by
    ``_simulate_blocks`` and ``mc_zonal.simulate_zonal_blocks``.

    Per hour and draw a pocket is cut off when every feeder is down. Then its
    load and its units leave the hub's balance (``split``), its stores serve
    it alone (``dispatch``: zero power for the hub in those draws, their own
    power for the pocket, same SoC and order rule, no lookahead), and an hour
    it is short counts once in the LOLE with the hub's (``account``: the
    union) and its unserved MWh in the EUE. Connected, it is copper plate.
    With ``PocketSpec.feeder_mw`` it is also on its own while the feeders that
    are in cannot carry what it needs (E4-06), and what it sends to the hub
    stays within ``PocketSpec.back_mw`` (E4-28): a surplus of its units above
    that charges its own stores, and what they cannot take is lost. Where the
    way back has losses its stores help the hub last (``_export``), and a
    surplus they store counts in full as taken from the hub, a little more
    than would have arrived."""

    def __init__(self, pockets, own_t, cuts, paths=None):
        self.pockets = tuple(pockets)
        self.own_t = own_t
        self.cuts = cuts
        self.paths = paths or {}
        self.alone: list = []
        self.room: list = []
        self.give: list = []
        self.carried: list = []
        self.own_def: list = []
        #: MW each pocket lacks after its stores, in the present step or span.
        self.lacks: list = []
        #: Per pocket the MW of ``give`` and of ``export`` that its stores leave
        #: in the present step or span.
        self.give_left: list = []
        self.ways_left: list = []
        self.in_pocket = None
        self.gate = lambda _h, power, *_a, **_k: power  # ``store_gate`` of the block

    @classmethod
    def sample(cls, pockets, units, H, draws, seed, *,  # noqa: N803
               exclude=frozenset(), periods=None, step_h=None, run_up=(),
               imports=(),
               **shared) -> tuple:
        """``(cap_t, run)``: the fleet's hour-major capacity, from the same
        unit paths ``sample_capacity`` draws, and the run with each pocket's
        own-unit part of it and its cut-off path. ``imports``: further groups
        of unit positions, whose parts are the run's ``import_t``."""
        pos = {u.name: i for i, u in enumerate(units)}
        groups = tuple(frozenset(pos[x] for x in p.units if x in pos)
                       for p in pockets)
        cap_t, own_t = _sample_capacity(units, H, draws, seed, exclude=exclude,
                                        periods=periods,
                                        groups=(*groups, *imports),
                                        step_h=step_h, run_up=run_up, **shared)
        blocks = tuple(periods) if periods else (("ALL", 0, H),)
        # Only passed when set, so a stand-in without the keyword still runs.
        paths: dict = {}
        sink = {"paths": paths} if any(p.feeder_mw for p in pockets) else {}
        run = cls(pockets, own_t[:len(groups)],
                  _pocket_cuts(
            pockets, H, draws, seed, blocks,
            **({} if step_h is None else {"step_h": step_h}),
            **_with(run_up), **sink), paths)
        run.import_t = own_t[len(groups):]
        run.own_full = [_no_failure_capacity(
            units, H, exclude=exclude, only=g,
            planned_out=shared.get("planned_out", ())) for g in groups]
        return cap_t, run

    def start_block(self, stores, start: int, end: int, *, any_series: bool,
                    by_time: bool = False):
        names = _block_store_names(stores, start, end, any_series=any_series)
        # (pockets, S): which stores sit in which pocket this block.
        self.in_pocket = np.array(
            [[nm in p.stores for nm in names] for p in self.pockets],
            dtype=bool).reshape(len(self.pockets), len(names))
        self.gate = store_gate(stores, start, end, any_series=any_series,
                               by_time=by_time)
        # Which row of the charging room and of what may be given back each
        # store shares; the last: no limit.
        self.room_of = np.where(self.in_pocket.any(axis=0),
                                self.in_pocket.argmax(axis=0), len(self.pockets))

    def _carried(self, k: int, h: int):
        """MW the pocket's feeders deliver this hour, per draw; without sizes
        no limit while one is in."""
        p = self.pockets[k]
        if not p.feeder_mw:
            return np.where(self.cuts[k][h], 0.0, np.inf)
        return sum(np.where(up[h], float(mw[h]), 0.0)
                   for up, mw in zip(self.paths[p.name], p.feeder_mw))

    def _back(self, k: int, h: int) -> tuple:
        """Per draw, the MW that can leave the pocket for the hub this hour
        and the share of it that arrives, the Links loaded in proportion."""
        p = self.pockets[k]
        if not p.back_mw:
            cut = self.cuts[k][h]
            return np.where(cut, 0.0, np.inf), np.ones(cut.shape)
        paths = self.paths[p.name]
        back = sum(np.where(up[h], float(mw[h]), 0.0)
                   for up, mw in zip(paths, p.back_mw))
        if not p.back_eff:
            return back, np.ones(back.shape)
        arrive = sum(np.where(up[h], float(mw[h]) * float(e[h]), 0.0)
                     for up, mw, e in zip(paths, p.back_mw, p.back_eff))
        return back, np.divide(arrive, back, out=np.ones(back.shape),
                               where=arrive < back)

    def split(self, h: int, deficit):
        self.own_def, self.alone, self.room, self.give = [], [], [], []
        self.lacks = self.own_def
        self.carried = []
        self.export: list = []
        for k, p in enumerate(self.pockets):
            carried = self._carried(k, h)
            gap = float(p.load[h]) - p.firm - self.own_t[k][h].astype(np.float64)
            short = gap > np.where(carried <= 0.0, 0.0, carried + SHORTFALL_TOL)
            back, arrives = self._back(k, h)
            sent = np.minimum(np.maximum(-gap, 0.0), back)
            lost = np.maximum(-gap, 0.0) - sent
            alone = short | (lost > 0.0)
            deficit = deficit + np.where(short, carried - gap,
                                         lost + sent * (1.0 - arrives))
            self.own_def.append(np.where(short, gap - carried, -lost))
            self.alone.append(alone)
            self.carried.append(carried)
            drawn = np.where(short, carried, np.maximum(gap, 0.0))
            self.room.append(np.maximum(carried - drawn, 0.0) + sent)
            whole = arrives >= 1.0
            self.give.append(drawn + np.where(whole, back - sent, 0.0))
            self.export.append((np.where(whole, 0.0, back - sent), arrives))
        self.give_left, self.ways_left = self.give, [way for way, _ in self.export]
        return deficit

    def must_give(self, k: int, h: int):
        """MW the pocket's units have to give at least for its own load."""
        return (float(self.pockets[k].load[h]) - self._carried(k, h)
                - self.own_t[k][h].astype(np.float64))

    def frees(self, k: int, cut):
        """MW the hub gains, per draw, when pocket ``k`` cuts ``cut`` MW of the
        load it still serves: what it then does not draw, and what its Links
        still take back (issue 04)."""
        direct = np.minimum(cut, np.maximum(self.give_left[k], 0.0))
        back = np.minimum(cut - direct, np.maximum(self.ways_left[k], 0.0))
        return direct + back * self.export[k][1]

    def _as_built(self, k: int, h: int) -> float:
        """MW pocket ``k`` takes from the hub with nothing failed; below 0, what
        arrives there of its surplus (E4-28)."""
        p = self.pockets[k]
        gap = float(p.load[h]) - p.firm - float(self.own_full[k][h])
        if gap >= 0.0 or not p.back_mw:
            return gap
        back = [float(mw[h]) for mw in p.back_mw]
        eff = [float(e[h]) for e in p.back_eff] or [1.0] * len(back)
        arrives = sum(mw * e for mw, e in zip(back, eff))
        return -min(-gap, sum(back)) * (arrives / sum(back) if sum(back) > 0.0 else 0.0)

    def planned(self, h: int, whole: float):
        """What would be missing at the hub without a failure (B1): ``whole``
        with what the pockets' ways back hold back or lose (E4-28), each pocket
        that is on its own taking what its feeders carry where that is less.
        Each for itself: one that takes more now hides none that takes less."""
        for k, p in enumerate(self.pockets):
            net = self._as_built(k, h)
            gap = float(p.load[h]) - p.firm - float(self.own_full[k][h])
            whole = whole + (net - gap) + np.where(
                self.alone[k], np.minimum(self.carried[k] - net, 0.0), 0.0)
        return whole

    def _mine(self) -> list:
        """Per pocket, ``(S, draws)`` bool: its stores, where it lacks
        something or loses a surplus and they serve it first."""
        return [self.in_pocket[k][:, None] & self.alone[k][None, :]
                for k in range(len(self.pockets))]

    def dispatch(self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d,
                 order, split=None):
        left = np.repeat(p_nom[:, None], deficit.size, axis=1)
        for k, m in enumerate(self._mine()):
            if not m.any():
                continue
            before = soc.copy()
            self.own_def[k] = _dispatch(self.own_def[k], soc,
                                        self.gate(h, np.where(m, p_nom[:, None], 0.0),
                                                  self.own_def[k], soc),
                                        e_nom, eff_s, eff_d, order)
            left -= np.abs(_store_mw(soc - before, eff_s, eff_d))
        room = give = None
        if self.in_pocket.any():
            free = np.full(deficit.shape, np.inf)
            room = (self.room_of, np.array([*self.room, free]))
            give = (self.room_of, np.array([*self.give, free]))
        left = np.maximum(left, 0.0)
        ways = [way for way, _ in self.export]
        start = soc if split is None else soc.copy()
        power = np.broadcast_to(p_nom[:, None], soc.shape)
        held = left

        def serve(need, able, by_power, *limits):
            nonlocal left, held
            before = soc.copy()
            of = np.where(able, held, 0.0)
            if by_power:
                rest = _discharge_by_power(need, soc, of, power, eff_d, *limits[1:])
            else:
                rest = _dispatch(need, soc, of, e_nom, eff_s, eff_d, order, *limits)
            took = np.abs(_store_mw(soc - before, eff_s, eff_d))
            left, held = np.maximum(left - took, 0.0), np.maximum(held - took, 0.0)
            return rest

        def once(need, able, by_power):
            nonlocal held
            held = self.gate(h, np.where(able, left, 0.0), need, soc,
                             given=np.maximum(-_store_mw(soc - start, eff_s, eff_d), 0.0),
                             by_power=by_power)
            return self._export(serve(need, able, by_power, room, give), able, ways,
                                partial(serve, by_power=by_power))

        out = _served(deficit, split, once)
        self.give_left = self.give if give is None else give[1]
        self.ways_left = ways
        return out

    def _exports(self) -> bool:
        return any(room.any() for room, _ in self.export)

    def _export(self, rest, able, ways, serve):
        """What the hub still lacks (``rest``) after the stores of each pocket
        whose way back has losses gave what may leave it, of those that may
        serve this part (``able``). ``ways``: the MW each way back still has,
        used up here. ``serve(need, which stores)`` has them give and returns
        what they could not."""
        if not self._exports():
            return rest
        for k, ((_room, arrives), inside) in enumerate(zip(self.export, self.in_pocket)):
            need = np.minimum(np.maximum(rest, 0.0) / arrives, ways[k])
            if need.any():
                sent = need - serve(need, inside[:, None] & able)
                ways[k] = np.maximum(ways[k] - sent, 0.0)
                rest = rest - sent * arrives
        return rest

    def flow(self, h: int, deficit, soc, p_nom, e_nom, eff_s, eff_d,
             split=None, busy=None) -> tuple:
        """``dispatch`` for ``_follow_step``: ``(rest, slope, unserved,
        short)``, the hub's deficit after its stores, the stores' slope, and
        the pockets' own unserved MW and whether one of them is short."""
        power = np.repeat(p_nom[:, None], deficit.size, axis=1)
        slope = np.zeros(soc.shape)
        unserved = np.zeros(deficit.shape)
        short = np.zeros(deficit.shape, dtype=bool)
        self.lacks = []
        for own, m in zip(self.own_def, self._mine()):
            own, used = _fullest_first(own, soc,
                                       self.gate(h, np.where(m, p_nom[:, None], 0.0), own, soc),
                                       e_nom, eff_s, eff_d, busy)
            slope += used
            self.lacks.append(own)
            unserved += np.maximum(own, 0.0)
            short |= own > SHORTFALL_TOL
        power = np.maximum(power - np.abs(_store_mw(slope, eff_s, eff_d)), 0.0)
        give, ways = list(self.give), [way for way, _ in self.export]
        mine, held = slope.copy(), power

        def serve(need, able, by_power, limited=False):
            nonlocal power, held, slope
            of = np.where(able, held, 0.0)
            if by_power:
                room = None
                if limited and self.in_pocket.any():
                    room = (self.room_of,
                            np.array([*give, np.full(deficit.shape, np.inf)]))
                rest, used = _now_by_power(need, soc, of, p_nom[:, None], e_nom,
                                           eff_d, room)
                if room is not None:
                    give[:] = list(room[1][:-1])
            else:
                rest, used = _fullest_first(need, soc, of, e_nom, eff_s, eff_d,
                                            busy)
            if limited and not by_power and self.in_pocket.any():
                rest, used = _within_room(rest, used, need, soc, of, e_nom, eff_s,
                                          eff_d, busy, self.in_pocket, self.room,
                                          give)
                gave = np.maximum(-_store_mw(used, eff_s, eff_d), 0.0)
                give[:] = [np.maximum(g - gave[inside].sum(axis=0), 0.0)
                           for g, inside in zip(give, self.in_pocket)]
            took = np.abs(_store_mw(used, eff_s, eff_d))
            power = np.maximum(power - took, 0.0)
            held = np.maximum(held - took, 0.0)
            slope = slope + used
            return rest

        def once(need, able, by_power):
            nonlocal held
            held = self.gate(h, np.where(able, power, 0.0), need, soc,
                             given=np.maximum(-_store_mw(slope - mine, eff_s, eff_d), 0.0),
                             by_power=by_power)
            return self._export(serve(need, able, by_power, True), able, ways,
                                partial(serve, by_power=by_power))

        out = _served(deficit, split, once)
        self.give_left, self.ways_left = give, ways
        return out, slope, unserved, short

    def count_drawn(self, sink, counted=slice(None)) -> None:
        """DC COH 29b: add into ``sink`` (pocket name -> int) the (hour,
        draw) cells this batch drew with the pocket cut off while it has
        load. 0 means no outage was drawn: its own figure is identically 0,
        not a resolved one (``critical_feeders.bound_undrawn``). ``counted``:
        which steps are no run-up (``run_up.counted``)."""
        if sink is None:
            return
        for k, p in enumerate(self.pockets):
            load = np.zeros(np.shape(p.load))
            load[counted] = np.asarray(p.load, dtype=float)[counted]
            on = load > 0.0
            if p.feeder_mw:
                self._count_states(p, sink, load)
                continue
            sink[p.name] = sink.get(p.name, 0) + int(
                np.count_nonzero(self.cuts[k][on]))

    def _count_states(self, p, sink, load=None) -> None:
        """E4-06: the cells per combination of feeders out that leaves less
        than the pocket's load, under ``(name, feeders out)``, and their sum
        under the name."""
        names = [f[0] for f in p.feeders]
        code = np.zeros(self.paths[p.name][0].shape, dtype=np.int32)
        for j, up in enumerate(self.paths[p.name][:len(names)]):
            code |= (~up).astype(np.int32) << j
        n_state = 1 << len(names)
        cells = np.zeros(n_state, dtype=np.int64)
        ever = np.zeros(n_state, dtype=bool)
        load = np.asarray(p.load if load is None else load, dtype=float)
        # A block of hours at a time: all of them at once is 2 GB with 12
        # feeders and three years.
        for start in range(0, len(load), 256):
            sl = slice(start, start + 256)
            carried = np.zeros((n_state, len(load[sl])))
            for j, mw in enumerate(p.feeder_mw):
                carried[np.arange(n_state) >> j & 1 == 0] += np.asarray(mw, float)[sl]
            short = load[sl] - carried > SHORTFALL_TOL
            ever |= short.any(axis=1)
            for i in np.flatnonzero(short.any(axis=0)):
                cells += np.bincount(code[start + i], minlength=n_state) * short[:, i]
        for c in np.flatnonzero(ever):
            key = (p.name, tuple(x for j, x in enumerate(names) if c >> j & 1))
            sink[key] = sink.get(key, 0) + int(cells[c])
        sink[p.name] = sink.get(p.name, 0) + int(cells.sum())

    def account(self, short, eue, w_h):
        """``short`` with every pocket's short draws added (the union); adds
        their unserved MWh to ``eue`` in place."""
        for d in self.own_def:
            short = short | (d > SHORTFALL_TOL)
            eue += w_h * np.maximum(d, 0.0)
        return short


def store_gate(stores, start: int, end: int, *, any_series: bool,
               by_time: bool = False):
    """``gate(h, power, need, soc)``: ``power`` (``(S,)`` or ``(S, draws)``) of
    the stores in step ``h`` as far as they could use it (E4-38). In the draws
    with a shortfall (``need`` above 0) a store that no open path joins to a
    load gives nothing, and stores with a limit in common (``StorageSpec.limits``)
    give together at most that, the fullest first; ``given``: MW they already
    gave in this step. In the other draws a store that no supply has an open
    path to takes nothing. ``power`` itself when none of this is ever so.

    ``by_time``: for ``_follow_step``, where the stores of a group share the
    limit by their power, so that it does not jump from one to the next.
    ``by_power``, of one call: the stores share the need by their power (E4-60),
    so those of a group share its limit so too."""
    gives, takes = (_store_hours(stores, name, start, end, any_series=any_series)
                    for name in ("connected", "chargeable"))
    groups = _limited(stores, start, end, any_series=any_series)
    if gives is None and takes is None and not groups:
        return lambda h, power, need, soc, given=None, by_power=False: power
    _n, p_nom, e_nom, _es, eff_d = block_store_arrays(stores, start, end, any_series=any_series)
    every = np.ones((len(e_nom), end - start))
    gives, takes = (every > 0.0 if x is None else x > 0.0 for x in (gives, takes))

    def gate(h, power, need, soc, given=None, by_power=False):
        out, into = gives[:, h - start], takes[:, h - start]
        if out.all() and into.all() and not groups:
            return power
        # Any of these can have one column for all draws; the answer has one for each.
        wide = power if np.ndim(power) == 2 else power[:, None]
        shape = np.broadcast_shapes(wide.shape, soc.shape, (1, np.size(need)),
                                    (1, 1) if given is None else given.shape)
        wide = np.broadcast_to(wide, shape)
        held = np.where(into[:, None], wide, 0.0)
        # Shortfalls are rare, so what a store may give is worked out in their draws only.
        short = np.flatnonzero(np.broadcast_to(need, shape[1:]) > 0.0)
        if not len(short):
            return held
        power, soc = (np.broadcast_to(x, shape)[:, short] for x in (wide, soc))
        given = None if given is None else np.broadcast_to(given, shape)[:, short]
        may = np.where(out[:, None], power, 0.0)
        for rows, most in groups:
            left = np.full(soc.shape[1], most[h - start])
            if given is not None:
                left = np.maximum(left - given[rows].sum(axis=0), 0.0)
            mine = np.broadcast_to(may[rows], (len(rows), soc.shape[1]))
            if by_power:  # as ``_by_power`` then shares the need
                can = (np.where(soc[rows] > _empty_tol(e_nom)[rows], mine, 0.0) if by_time
                       else np.minimum(mine, soc[rows] * eff_d[rows, None]))
                now = _by_power(left, can, np.broadcast_to(p_nom[rows, None], can.shape))[1]
            elif by_time:
                mine = np.where(soc[rows] > _empty_tol(e_nom)[rows], mine, 0.0)
                total = mine.sum(axis=0)
                now = mine * np.divide(left, total, out=np.ones(total.shape),
                                       where=total > left)
            elif len(rows) == 1:
                now = np.minimum(np.minimum(mine, soc[rows] * eff_d[rows, None]), left)
            else:
                # In ``_dispatch``'s order, so what one cannot give the next may.
                by = np.argsort(soc[rows], axis=0, kind="stable")[::-1]
                can = np.take_along_axis(
                    np.minimum(mine, soc[rows] * eff_d[rows, None]), by, axis=0)
                before = np.cumsum(can, axis=0) - can
                now = np.empty(can.shape)
                np.put_along_axis(now, by, np.clip(left - before, 0.0, can), axis=0)
            may[rows] = now
        held[:, short] = may
        return held

    return gate


def _limited(stores, start: int, end: int, *, any_series: bool) -> list:
    """``[(rows, (steps,) MW)]`` of the stores in ``block_store_arrays``' order
    with a limit in common: those of one bus before those of one reach."""
    found: dict[str, tuple] = {}
    kept = _block_stores(stores, start, end, any_series=any_series)
    for i, s in enumerate(kept):
        for group, most in getattr(s, "limits", ()):
            found.setdefault(group, ([], most[start:end]))[0].append(i)
    return [(np.array(rows), most) for _group, (rows, most) in sorted(found.items())]


def _store_hours(stores, name: str, start: int, end: int, *, any_series: bool):
    """``(S, steps)`` of the stores' ``connected`` or ``chargeable``, as 0 and
    1; None when no store has any."""
    if all(getattr(s, name, None) is None for s in stores):
        return None
    kept = _block_stores(stores, start, end, any_series=any_series)
    return np.array([np.ones(end - start) if getattr(s, name) is None else getattr(s, name)[start:end]
                     for s in kept], dtype=np.float64).reshape(len(kept), end - start)


def _block_store_names(stores, start: int, end: int, *, any_series: bool) -> list:
    """The names of the stores ``block_store_arrays`` keeps in this block, in
    its order (its row order)."""
    return [s.name for s in _block_stores(stores, start, end, any_series=any_series)]


def _block_stores(stores, start: int, end: int, *, any_series: bool) -> list:
    if not any_series:
        return list(stores)
    from services.adequacy.activity import block_capacity
    return [s for s in stores
            if block_capacity(s.p_nom_mw, s.capacity_series, start, end) > 0.0]


class _Connections:
    """Which of the site's grid connections are in service: the sampled ones
    from their own part of the drawn capacity, then the ones that never fail."""

    def __init__(self, sampled, firm, draws: int):
        self.sampled = tuple(sampled)
        self.firm = tuple(np.asarray(mw, dtype=np.float64) for _name, mw in firm)
        self.draws = draws

    def at(self, h: int) -> np.ndarray:
        """``(connections, draws)`` bool; one without capacity this hour is
        not in service."""
        up = [part[h] > 0.0 for part in self.sampled]
        up += [np.full(self.draws, mw[h] > 0.0) for mw in self.firm]
        return np.array(up, dtype=bool).reshape(len(up), self.draws)


def connection_names(inputs: MCInputs) -> tuple:
    """The site's grid connections by Link name, in ``_Connections``' order."""
    return (*(str(inputs.units[int(i)].name).removeprefix("link:")
              for i in inputs.import_idx),
            *(str(name) for name, _mw in inputs.import_firm))


def rule_applies(inputs) -> bool:
    """Whether the battery rule has something to hold: a battery and a grid
    connection, or one that cannot be told."""
    return bool(inputs.storage) and bool(
        inputs.import_idx or inputs.import_firm or inputs.connection_unknown)


def relief_key(inputs) -> bytes:
    """What the battery rule reads beyond the fleet, for the hashes of a run
    (``coupling.snapshot_hash``, ``elcc.baseline_key``); empty where it changes
    nothing, so a site without a battery or off the grid keeps its key."""
    if not rule_applies(inputs):
        return b""
    # By name, not by position: the loops' hash is over the sorted fleet.
    key = "\x1f".join([
        "\x18relief", *sorted(connection_names(inputs)),
        repr(bool(inputs.connection_unknown)),  # repr-ok: hash key material
        *sorted(f"{s.name}\x1e{s.control!r}"  # repr-ok: hash key material
                for s in inputs.storage if s.control is not None)]).encode()
    return key + b"".join(np.asarray(mw, dtype=np.float64).tobytes()
                          for _name, mw in sorted(inputs.import_firm,
                                                  key=lambda x: str(x[0])))


def _relief(inputs: MCInputs, stores, battery_help, *, seed, draws) -> Relief | None:
    """The batteries' treatment in this run, or None where they count as ever:
    all may help, there is none, or the site is off the grid."""
    unknown = bool(inputs.connection_unknown)
    if battery_help or not stores or not (
            unknown or inputs.import_idx or inputs.import_firm):
        return None
    return Relief(stores, connection_names(inputs), seed=seed, draws=draws,
                  unknown=unknown, use_controls=battery_help is None,
                  order_by_level=inputs.order_by_level)


def _trade(split: Split | None, dt: float):
    """``_follow_step``'s ``trade`` for one step."""
    return 0.0 if split is None else np.where(split.mixed, _TRADE * dt, 0.0)


class BatchStopped(Exception):
    """A stop read inside a batch: its draws did not reach the horizon's end,
    so none of them counts."""

    def __init__(self):
        super().__init__("The run was stopped before its first batch of draws "
                         "was finished, so there is no result.")


def _check_stop(stop_event) -> None:
    if stop_event is not None and stop_event.is_set():
        raise BatchStopped


def _behind(inputs, H, draws, grids=()):  # noqa: N803
    """``aside.Run`` for this batch, or None where no supply charges a store
    behind a shut connection. ``grids``: each area's ``GridArea.aside``."""
    if not getattr(inputs, "aside", ()):
        return None
    from services.adequacy.aside import Run

    return Run(inputs, H, draws, grids)


def _simulate_blocks(inputs: MCInputs, *, draws: int, seed,
                     exclude=frozenset(), extra_firm_mw: float = 0.0,
                     storage_enabled: bool = True,
                     exclude_storage=frozenset(),
                     initial_soc_frac: float | None = None,
                     pocket_drawn: dict | None = None,
                     battery_help: bool | None = None,
                     relief_seen: dict | None = None,
                     stop_event=None, starts_seen: dict | None = None,
                     count=None) -> dict:
    """Per-period per-draw (lole_h, eue_mwh). ``simulate`` sums the blocks;
    ``mc_adequacy`` also needs them split, and computing them twice is the one
    place the total and the split could drift. ``pocket_drawn`` (DC COH
    29b): a sink the pockets' drawn cut-off cells are added into
    (``_PocketRun.count_drawn``); None leaves it out. ``stop_event`` is read
    in every step (``BatchStopped``). Where the hours stand for the year,
    each draw has a run-up (``run_up``); ``initial_soc_frac``: the share of
    their size the stores start with, None the level that repeats itself.
    ``count``: an ``outage_frequency.Count``, which changes no figure here.

    ``battery_help`` (BATTERY-RELIEF-2): None is the rule, a battery relieves a
    grid connection in service only through its stated control; True lets every
    battery help, False none, the figures beside the result. ``relief_seen``: a
    sink whose ``matters`` turns True when the treatment changed anything."""
    from services.adequacy import run_up
    from services.adequacy.starts import settled

    inputs = settled(inputs, stop_event=stop_event)
    kw = {"exclude": exclude, "extra_firm_mw": extra_firm_mw,
          "storage_enabled": storage_enabled, "exclude_storage": exclude_storage,
          "battery_help": battery_help}
    plan = run_up_plan(inputs, from_level=initial_soc_frac, stop_event=stop_event,
                       **kw)
    kw |= {"start": None if plan is None else plan.start,
           "initial_soc_frac": 1.0 if initial_soc_frac is None else initial_soc_frac,
           "stop_event": stop_event, "draws": draws, "relief_seen": relief_seen,
           "starts_seen": starts_seen}

    def run(repeats, alone=0.0, **more):
        runs = run_up.copies(inputs, repeats, alone)
        if not inputs.planned_states:
            return _run_blocks(runs[0][1], **kw, **more)
        return _mixed_blocks(runs, **kw, **more)

    stores = bool(_active_storage(inputs, storage_enabled, exclude_storage))
    return _counted_blocks(inputs, run, plan, count, stores=stores, draws=draws,
                           seed=seed, pocket_drawn=pocket_drawn)


def _counted_blocks(inputs, run, plan, count, *, stores: bool, draws: int, seed,
                    pocket_drawn) -> dict:
    """``run(repeats, alone, seed=, pocket_drawn=, count=)``, a simulation of the
    hub ``inputs`` after its run-up ``plan``, once, or for a ``count`` that needs
    other hours before it than the figures have, twice. ``stores``: whether any
    store dispatches."""
    from services.adequacy import run_up

    repeats = 0 if plan is None else plan.repeats
    if count is None:
        return run(repeats, seed=seed, pocket_drawn=pocket_drawn)
    # Issue 04: whether the first counted step begins an interruption takes the
    # step before it, also without a store and before a period on its own.
    again = _same_streams(seed)
    # E4-40: a set that failed to start is still under repair, like a store that is not full.
    alone = run_up.before_alone(
        inputs, stores=stores or getattr(inputs, "starts", None) is not None)
    before = max(repeats, 1)
    # With other hours before them the figures come from a run of their own: full
    # stores at the start, a rare outage somewhere in every draw and the shares of
    # the copies of a week all depend on those hours.
    apart = (before, alone) != (repeats, 0.0)
    count.new_batch(inputs.periods, draws, run_up.behind(inputs, before, alone),
                    hours=not apart)
    try:
        out = run(before, alone, seed=seed, count=count,
                  pocket_drawn=None if apart else pocket_drawn)
        if not apart:
            return out
        count.hours_only(run_up.behind(inputs, repeats))
        return run(repeats, seed=again, pocket_drawn=pocket_drawn, count=count)
    except BatchStopped:
        count.drop_batch()
        raise


def missing_with_nothing_out(inputs: MCInputs, simulate_blocks=None, areas=()):
    """``battery_relief.refuse_worse_order``'s ``missing``. ``simulate_blocks``:
    of the hub it is given, for a simulation with grid ``areas``."""
    from services.adequacy.run_up import _quiet, kept

    def missing(by_level: bool) -> tuple:
        quiet = replace(_quiet(inputs), order_by_level=by_level)
        blocks = (simulate_blocks or _simulate_blocks)(quiet, draws=1, seed=0)
        # The areas are kept with it, so their ids stay theirs.
        return sum(float(eue[0]) for _lole, eue in blocks.values()), areas

    return lambda by_level: kept(
        inputs, ("nothing out", by_level, *map(id, areas)),
        partial(missing, by_level))[0]


def run_up_plan(inputs: MCInputs, *, from_level=None, storage_enabled: bool = True,
                exclude_storage=frozenset(), battery_help=None, stop_event=None,
                **kw):
    """``run_up.make_plan`` on this module's simulation. ``stop_event``: as
    ``_simulate_blocks``'s."""
    from services.adequacy.run_up import kept, make_plan
    from services.adequacy.starts import settled

    inputs = settled(inputs, stop_event=stop_event)

    def run(x, _areas, start, end, sizes, draws):
        return _run_blocks(x, draws=draws, seed=0, start=start, end=end, sizes=sizes,
                           storage_enabled=storage_enabled,
                           exclude_storage=exclude_storage,
                           battery_help=battery_help, stop_event=stop_event, **kw)

    if inputs.starts is None and not _active_storage(
            inputs, storage_enabled, exclude_storage):
        return None
    # Held batteries are emptied less: each treatment has a run-up of its own.
    key = (from_level, storage_enabled, battery_help, frozenset(exclude_storage),
           frozenset(kw.get("exclude", ())), float(kw.get("extra_firm_mw", 0.0)))
    return kept(inputs, key, lambda: make_plan(inputs, run, from_level=from_level))


def _run_blocks(inputs: MCInputs, *, draws: int, seed, exclude=frozenset(),
                extra_firm_mw: float = 0.0, storage_enabled: bool = True,
                exclude_storage=frozenset(), initial_soc_frac: float = 1.0,
                pocket_drawn: dict | None = None, battery_help: bool | None = None,
                relief_seen: dict | None = None, stop_event=None,
                start: dict | None = None, end: dict | None = None,
                sizes: dict | None = None, starts_seen: dict | None = None,
                count=None) -> dict:
    """``_simulate_blocks`` on the steps as they are, a run-up among them
    included. ``start``: per stretch the MWh in the stores to begin with, else
    ``initial_soc_frac`` of their size; ``end`` and ``sizes``: sinks for what
    is in them at the end and for their size; ``starts_seen``:
    ``starts.Run.count``'s."""
    from services.adequacy import starts as _starts
    from services.adequacy.run_up import counted, stretches_in

    is_counted = counted(inputs)
    residual = inputs.residual
    weights = inputs.weights
    H = residual.size
    draws = int(draws)

    # Only passed when set, so a sampler stand-in without the keyword (the
    # tests' i.i.d. sampler) still runs a fleet without groups.
    shared = ({"common_cause": inputs.common_cause} if inputs.common_cause
              else {})
    if getattr(inputs, "planned_out", ()):
        shared["planned_out"] = inputs.planned_out
    if inputs.step_h is not None:
        shared["step_h"] = inputs.step_h
    if inputs.run_up:
        shared["run_up"] = inputs.run_up
    sets = getattr(inputs, "starts", None)
    states = None if sets is None else {i: None for i, _p in sets.sets}
    if states:
        shared |= {"states": states, "stop_event": stop_event}
    behind = _behind(inputs, H, draws)
    if behind is not None:
        shared["aside"] = behind.sinks
    pockets = tuple(getattr(inputs, "pockets", ()) or ())
    all_stores = _active_storage(inputs, storage_enabled, exclude_storage)
    relief = _relief(inputs, all_stores, battery_help, seed=seed, draws=draws)
    imports = (tuple(frozenset({int(i)}) for i in inputs.import_idx)
               if relief is not None else ())
    import_t: list = []
    if imports and not pockets:
        cap_t, import_t = _sample_capacity(
            inputs.units, H, draws, seed, exclude=exclude,
            periods=inputs.periods, groups=imports, **shared)
        run = None
    elif not pockets:
        capacity = sample_capacity(inputs.units, H, draws, seed,
                                   exclude=exclude, periods=inputs.periods,
                                   **shared)
        # Back to hour-major for the dispatch loop (see sample_capacity's note).
        cap_t = np.ascontiguousarray(capacity.T)
        run = None
    else:
        cap_t, run = _PocketRun.sample(pockets, inputs.units, H, draws, seed,
                                       exclude=exclude, periods=inputs.periods,
                                       imports=imports, **shared)
        run.count_drawn(pocket_drawn, is_counted)
        import_t = run.import_t
    if relief is not None:
        full = _no_failure_capacity(inputs.units, H, exclude=exclude,
                                    planned_out=inputs.planned_out)
        in_service = _Connections(import_t, inputs.import_firm, draws)

    calls = _starts.Run(inputs, states, draws, seed, exclude=exclude,
                        pockets=run) if states else None
    if states:
        states.clear()  # ``calls`` has them now
    if calls is not None and behind is not None:
        behind.without_failed_starts(inputs, calls)
    firm = float(extra_firm_mw)
    any_series = any(getattr(s, "capacity_series", None) is not None
                     for s in all_stores)

    # E4-03: with steps of one hour a short step counts whole; otherwise only
    # its time without supply does (GK A2).
    by_time = inputs.step_h is not None

    def _store_arrays(start: int, end: int):
        return block_store_arrays(all_stores, start, end, any_series=any_series)

    out: dict = {}
    for label, first, last in inputs.periods:
        n_store, p_nom, e_nom, eff_s, eff_d = _store_arrays(first, last)
        gate = store_gate(all_stores, first, last, any_series=any_series,
                          by_time=by_time)
        if behind is not None:
            behind.start_block(_block_store_names(all_stores, first, last, any_series=any_series),
                               p_nom, e_nom, eff_s, eff_d)
        single_order = np.zeros((1, draws), dtype=np.intp) if n_store == 1 else None
        # float64 accumulators: EUE sums 8760 terms of very different
        # magnitudes and float32 would lose the small ones (global constraint).
        lole = np.zeros(draws, dtype=np.float64)
        eue = np.zeros(draws, dtype=np.float64)
        # Per-period re-initialisation (spec §2.4 step 1): hour N of period P
        # is NOT followed by hour 0 of period P+1 — a battery must not carry
        # charge across a ten-year investment-period gap, and the outage states
        # restart from stationary too (inside sample_capacity). NOTHING carries
        # across a boundary.
        # Nor from one sampled day or week to the next (E4-35).
        places = stretches_in(inputs, label, first, last)
        place = soc = None
        if run is not None:
            run.start_block(all_stores, first, last, any_series=any_series,
                            by_time=by_time)
        names = _block_store_names(all_stores, first, last, any_series=any_series)

        for h in range(first, last):
            _check_stop(stop_event)
            if h in places:
                if place is not None and end is not None:
                    end[place] = [soc[:, 0].copy() if draws == 1 else soc.copy()]
                place = places[h]
                if calls is not None:
                    calls.start_block(h)
                level = (e_nom * float(initial_soc_frac) if start is None
                         else start[place][0])
                soc = np.repeat(level[:, None], draws,
                                axis=1) if n_store else np.zeros((0, draws))
                if count is not None:
                    count.begin(draws)
                if relief is not None:
                    relief.start_block(names)
            deficit = residual[h] - cap_t[h] - firm
            if calls is not None:
                deficit = calls.step(h, deficit)
                if starts_seen is not None and is_counted[h]:
                    calls.count(h, starts_seen, float(weights[h]))
            if run is not None:
                deficit = run.split(h, deficit)
            split = None
            if relief is not None:
                planned = residual[h] - full[h] - firm
                if run is not None:
                    planned = run.planned(h, planned)
                split = relief.step(deficit, planned, in_service.at(h), soc,
                                    p_nom, counted=is_counted[h])
            w_h = weights[h]
            was = None if behind is None else behind.before(h, soc)
            if by_time:
                now = None

                def flows(busy):
                    nonlocal now
                    if run is None:
                        rest, slope = _fullest_first_split(
                            deficit, soc, p_nom[:, None], e_nom, eff_s, eff_d,
                            split, busy, partial(gate, h))
                        own, short = 0.0, rest > SHORTFALL_TOL
                    else:
                        rest, slope, own, short = run.flow(
                            h, deficit, soc, p_nom, e_nom, eff_s, eff_d, split,
                            busy)
                        short = short | (rest > SHORTFALL_TOL)
                    if count is not None:
                        now = count.short(h, short, rest, run)
                    return own + np.maximum(rest, 0.0), short, (slope,)

                dt = float(inputs.step_h[h])
                tally = None if count is None else (
                    lambda span: count.see(label, now, w_h, dt, span))
                hours, mwh = _follow_step(dt, draws, ((soc, e_nom),), flows, tally,
                                          trade=_trade(split, dt))
                if behind is not None:
                    behind.charge(h, dt, was, soc)
                lole += w_h / dt * hours
                eue += w_h / dt * mwh
                continue
            if n_store:
                if n_store == 1:
                    order = single_order
                else:
                    # Ascending remaining energy; the discharge pass walks it
                    # backwards. Stable so ties resolve by fleet order.
                    order = np.argsort(soc, axis=0, kind="stable")
                if run is None:
                    deficit = _dispatch_split(deficit, soc, p_nom, e_nom,
                                              eff_s, eff_d, order, split,
                                              partial(gate, h))
                else:
                    deficit = run.dispatch(h, deficit, soc, p_nom, e_nom,
                                           eff_s, eff_d, order, split)
            if behind is not None:
                behind.charge(h, 1.0, was, soc)
            # Weights scale ACCOUNTING only (module docstring): the chronology
            # above ran in modelled hours.
            short = deficit > SHORTFALL_TOL
            if run is not None:
                short = run.account(short, eue, w_h)
            if count is not None:
                count.see(label, count.short(h, short, deficit, run), w_h)
            lole += w_h * short
            eue += w_h * np.maximum(deficit, 0.0)
        out[label] = (lole, eue)
        if end is not None:
            end[place] = [soc[:, 0].copy() if draws == 1 else soc.copy()]
        if sizes is not None:
            sizes.update({x: [e_nom.copy()] for x in places.values()})
    if relief is not None and relief_seen is not None and relief.matters:
        relief_seen["matters"] = True
    return out


def _same_streams(seed):
    """``seed`` as it is now: a SeedSequence counts the streams it gave out, so
    a second run on the same draws starts from a fresh copy."""
    return (np.random.SeedSequence(
        seed.entropy, spawn_key=seed.spawn_key, pool_size=seed.pool_size)
        if isinstance(seed, np.random.SeedSequence) else seed)


def _mixed_blocks(runs, *, seed, pocket_drawn=None, count=None, once=None, starts_seen=None, **kw) -> dict:
    """``_run_blocks`` (or ``once``, for a site of two areas) for ``planned_states`` (E4-10): one of ``runs``, ``(share
    of the year, inputs)``, per copy of the modelled hours the maintenance
    windows make, on the same outages, mixed draw by draw by share. The
    feeders' outages are the same in every run, so ``pocket_drawn`` counts them
    once."""
    out: dict = {}
    for k, (share, inputs) in enumerate(runs):
        if count is not None:
            count.share = share
            kw["count"] = count
        part: dict = {}
        if starts_seen is not None:
            kw["starts_seen"] = part
        run = (once or _run_blocks)(
            inputs, seed=_same_streams(seed),
            pocket_drawn=pocket_drawn if k == 0 else None, **kw)
        for name, x in part.items():
            starts_seen[name] = starts_seen.get(name, 0.0) + share * x
        for label, (lole, eue) in run.items():
            a, b = out.get(label, (0.0, 0.0))
            out[label] = (a + share * lole, b + share * eue)
    return out


def simulate(inputs: MCInputs, *, draws: int, seed, exclude=frozenset(),
             extra_firm_mw: float = 0.0, storage_enabled: bool = True,
             exclude_storage=frozenset(),
             initial_soc_frac: float | None = None,
             battery_help: bool | None = None, stop_event=None) -> tuple:
    """
    Per-draw ``(lole_h, eue_mwh)``, both float64 ``(draws,)`` (spec §2.4).

    ``extra_firm_mw`` is the ELCC bisection's firm block; ``exclude`` /
    ``exclude_storage`` are its removal semantics. All three leave the sampled
    outage paths untouched, which is what keeps every ELCC evaluation on common
    random numbers. ``battery_help``, ``stop_event``: ``_simulate_blocks``'s.
    """
    blocks = _simulate_blocks(
        inputs, draws=draws, seed=seed, exclude=exclude,
        extra_firm_mw=extra_firm_mw, storage_enabled=storage_enabled,
        exclude_storage=exclude_storage, initial_soc_frac=initial_soc_frac,
        battery_help=battery_help, stop_event=stop_event)
    lole = np.zeros(int(draws), dtype=np.float64)
    eue = np.zeros(int(draws), dtype=np.float64)
    for b_lole, b_eue in blocks.values():
        lole += b_lole
        eue += b_eue
    return lole, eue


# ── §2.5 aggregation & convergence ────────────────────────────────────────

def _mean_ci(values: np.ndarray) -> tuple:
    """(mean, (lo, hi), sem) — the 95% normal interval, LOWER BOUND CLAMPED AT
    ZERO. A negative LOLE bound is not a small number, it is a nonsense one;
    the panel renders these as ranges rather than ``±`` for the same reason
    (an interval near zero is asymmetric)."""
    n = values.size
    m = float(values.mean()) if n else 0.0
    sd = float(values.std(ddof=1)) if n > 1 else 0.0
    sem = sd / math.sqrt(n) if n else 0.0
    return m, (max(0.0, m - 1.96 * sem), m + 1.96 * sem), sem


def _cov(mean: float, sem: float) -> float:
    """CoV of the MEAN. A mean of exactly zero with zero spread is not
    "unconverged": every draw agreed, and the honest statement about it is the
    resolution floor, not another thousand draws."""
    if mean > 0.0:
        return sem / mean
    return 0.0 if sem == 0.0 else float("inf")


def fleet_disclosures(inputs: MCInputs) -> dict:
    """What a result sampled on ``inputs`` says about its fleet; empty when
    there is nothing to say."""
    from services.adequacy.one_unit import one_unit

    out: dict = {}
    if inputs.fleet_notes:
        out["fleet_notes"] = list(inputs.fleet_notes)
    if inputs.site_assumed:
        out["site_assumed"] = [dict(row) for row in inputs.site_assumed]
    if inputs.loads_off:
        out["loads_off"] = list(inputs.loads_off)
    return out | one_unit(inputs.units)


def _states_drawn(drawn: dict) -> dict:
    out: dict = {}
    for k, v in drawn.items():
        if isinstance(k, tuple):
            out.setdefault(k[0], []).append({"out": list(k[1]), "cells": v})
    return out


def clock_field(inputs: MCInputs, extra=()) -> dict:
    """``{"clock": …}`` for a result on ``inputs``, or ``{}`` without a
    disclosure (``step_clock``); names what repairs faster than a step: the
    units, common-cause events and pocket feeders, and ``extra`` (the zonal
    engine's grid units and events, anything with a name, q and MTTR)."""
    if inputs.clock is None:
        return {}
    clock, step_h = inputs.clock, inputs.step_h
    notes = list(clock["notes"])
    if step_h is not None:
        longest = float(np.max(step_h))
        chains = [(u.name, u.q, u.mttr_hours)
                  for u in (*inputs.units, *inputs.common_cause, *extra)]
        chains += [f for p in inputs.pockets for f in p.feeders]
        short = list(dict.fromkeys(
            str(name) for name, q, mttr in chains
            if float(q) > 0.0 and float(mttr) < longest))
        if short:
            shown = [f"“{name}”" for name in short[:5]]
            if len(short) > 5:
                shown.append(f"{len(short) - 5} more")
            names = " and ".join(
                x for x in (", ".join(shown[:-1]), shown[-1]) if x)
            one = len(short) == 1
            notes.append(
                f"{'The repair' if one else 'Repairs'} of {names} "
                f"{'is' if one else 'are'} shorter than the {longest:g} h step. "
                f"Each of {'its' if one else 'their'} outages lasts at least one "
                f"step here, and {'its' if one else 'their'} total outage time "
                "is unchanged.")
    return {"clock": {**clock, "notes": notes}}


def _run_up_kw(kw: dict) -> dict:
    """The simulation's keywords that change what its stores go through, and so
    its run-up."""
    return {k: v for k, v in kw.items() if k in (
        "exclude", "extra_firm_mw", "storage_enabled", "exclude_storage",
        "grid_storage_enabled", "battery_help")}


def _figures(inputs: MCInputs, lole, eue, parts: dict) -> dict:
    """The headline figures of per-draw ``(n,)`` totals and of the periods'
    ``parts`` (``{label: (lole arrays, eue arrays)}``)."""
    from services.adequacy.lole_verdict import event_hours
    from services.adequacy.metrics import HOURS_PER_YEAR

    n_total = len(lole)
    span = {lab: (int(a), int(b)) for lab, a, b in inputs.periods}
    lole_mean, lole_ci, _ = _mean_ci(lole)
    eue_mean, eue_ci, _ = _mean_ci(eue)
    by_period = {}
    for lab, (loles, eues) in parts.items():
        p_lole = np.concatenate(loles)
        p_eue = np.concatenate(eues)
        w_lab = inputs.weights[slice(*span[lab])]
        w_lab = w_lab[w_lab > 0]
        # Phase 12c: the period's own interval, from the same per-draw
        # arrays — a per-period ELCC row must not carry the horizon's CI
        # beside a period LOLE that lies outside it (shipped-code review,
        # finding 4).
        by_period[lab] = {"lole_hours": float(p_lole.mean()),
                          "eue_mwh": float(p_eue.mean()),
                          "lole_ci": _mean_ci(p_lole)[1],
                          "eue_ci": _mean_ci(p_eue)[1],
                          # E4-11: what a verdict on this stage alone needs:
                          # its years, one more draw as heavy as its own
                          # heaviest, and what its draws can resolve.
                          "years": float(w_lab.sum()) / HOURS_PER_YEAR,
                          "event_h": event_hours(w_lab, n_total, p_lole),
                          "resolution_floor_h": (
                              float(w_lab.min()) / n_total
                              if w_lab.size and n_total else None)}
    return {"lole_hours": lole_mean, "lole_ci": lole_ci, "eue_mwh": eue_mean,
            "eue_ci": eue_ci, "by_period": by_period}


def _replay(inputs: MCInputs, batches, simulate_blocks, stop_event,
            sim_kwargs) -> dict | None:
    """``_figures`` of the same ``batches`` ``((draws, seed), ...)`` under
    ``sim_kwargs`` (B9); None when stopped before the last one."""
    parts: dict = {b[0]: ([], []) for b in inputs.periods}
    for size, seed in batches:
        if stop_event is not None and stop_event.is_set():
            return None
        try:
            blocks = simulate_blocks(inputs, draws=size, seed=seed, **sim_kwargs)
        except BatchStopped:
            return None
        for lab, (lole, eue) in blocks.items():
            parts[lab][0].append(lole)
            parts[lab][1].append(eue)
    return {"id": "battery_help" if sim_kwargs["battery_help"]
            else "without_control",
            **_figures(inputs, sum(np.concatenate(p[0]) for p in parts.values()),
                       sum(np.concatenate(p[1]) for p in parts.values()),
                       parts)}


def mc_adequacy(inputs: MCInputs, *, draws: int = 500, seed=0,
                cov_target: float = 0.05, max_draws: int = MAX_DRAWS,
                batch: int = 250, stop_event=None, blocks_fn=None,
                until=None, beside: bool = False, **sim_kwargs) -> dict:
    """
    Batch until ``CoV(mean LOLE) ≤ cov_target`` or ``max_draws`` (spec §2.5).

    Batch k's seed is derived from ``seed`` alone, so the k-th batch is
    reproducible independently of how many batches a given call ends up
    running — the property ELCC's common random numbers need across
    evaluations. ``**sim_kwargs`` forwards ELCC's removal/firm-block arguments
    to ``simulate`` unchanged.

    Every payload carries ``resolution_floor_h``: the smallest NONZERO LOLE this
    many draws can resolve, **in the same units as ``lole_hours``** — one
    shortfall hour in one draw contributes that hour's weight to the mean, so
    the floor is ``min(positive snapshot weight) / n``. On steps that are not
    one hour it is the worth of one WHOLE short step in one draw; a store that
    empties inside a step can leave less, so every gate that refuses below it
    refuses rather too much than too little. The spec's original
    ``1/(n·nyears)`` was a per-YEAR quantity compared against a per-HORIZON
    metric; on a sub-year horizon it was inflated by 8760/H and made ELCC's
    "unidentifiable" refusal fire far too eagerly (found by the ELCC worker,
    spec v1.2). Reported ALWAYS, not only when the answer is zero — a converged
    0.0 h and "below the floor" are different claims, and only the second one
    is true. None when no positive weight exists (degenerate horizon).

    ``blocks_fn`` (default ``None`` → ``_simulate_blocks``) swaps the
    per-batch block simulation while keeping the batching, convergence and
    aggregation above in ONE place. Only the EH zonal path
    (``mc_zonal.zonal_mc_adequacy``) passes it; it must return the
    ``_simulate_blocks`` shape for ``inputs.periods``. Every existing call
    site omits it and is unchanged bit for bit.

    ``until`` (``enough_draws.PlanDraws``) replaces the ``cov_target`` rule:
    it looks at the draws in ``until.counts``, ``until.room(n)`` says how many
    are left to the next look, and ``until(hours)``, with every draw's hours per period, whether it is the
    last. ``until.looked``: the draws of its last look, 0 before the first.

    ``beside`` (BATTERY-RELIEF-2): where the batteries' treatment changed
    anything, run exactly the same batches once more the other way
    (``batteries.beside``): with every battery's help, or without the control
    when each battery has one. The figures, the draws and the convergence stay
    this run's. Never from a loop, a curve or ELCC, which read one figure.

    ``stop_event`` is read after each batch and in every step of one. A batch
    stopped on the way is dropped; ``BatchStopped`` if it was the first.
    """
    from services.adequacy.run_up import (disclosure, draws_at_once,
                                          over_both_starts, raised)

    refuse_worse_order(inputs, getattr(blocks_fn, "missing", None)
                       or missing_with_nothing_out(inputs))
    simulate_blocks = _simulate_blocks if blocks_fn is None else blocks_fn
    # A ``blocks_fn`` has a run-up of its own (``mc_zonal``) and says which.
    plan_of = (partial(run_up_plan, inputs) if blocks_fn is None
               else getattr(blocks_fn, "run_up_plan", lambda **_kw: None))
    # Without what ELCC takes out, so that its runs have the same batches.
    at_once = draws_at_once(inputs, plan_of(stop_event=stop_event, **{
        k: v for k, v in _run_up_kw(sim_kwargs).items()
        if k not in ("exclude", "extra_firm_mw", "exclude_storage")}))
    seq = seed if isinstance(seed, np.random.SeedSequence) \
        else np.random.SeedSequence(seed)
    labels = [b[0] for b in inputs.periods]
    parts: dict = {lab: ([], []) for lab in labels}
    lole_parts: list = []
    eue_parts: list = []

    cap = int(max_draws) if max_draws and max_draws > 0 else int(draws)
    first = min(max(int(draws), 1), cap)
    size = min(first, at_once)
    n_total = 0
    converged = False

    # DC COH 29b: the pockets' drawn cut-off cells, summed over batches;
    # passed only with pockets, so every other block function is unchanged.
    # A ``blocks_fn`` takes the sink only when it says so (``counts_pockets``).
    takes = blocks_fn is None or getattr(blocks_fn, "counts_pockets", False)
    drawn: dict | None = ({} if takes and getattr(inputs, "pockets", ())
                          else None)
    batteries = battery_field(inputs).get("batteries")
    if stop_event is not None:
        sim_kwargs = {**sim_kwargs, "stop_event": stop_event}
    first_kwargs, seen, starts_seen, batches = dict(sim_kwargs), {}, {}, []
    while True:
        child = seq.spawn(1)[0]
        # A copy: the run spawns from its seed, which a replay must find new.
        again = (size, np.random.SeedSequence(entropy=child.entropy,
                                              spawn_key=child.spawn_key))
        batch_drawn: dict = {}
        batch_seen: dict = {}
        batch_starts: dict = {}
        if takes and inputs.starts is not None:
            first_kwargs["starts_seen"] = batch_starts
        if drawn is not None:
            first_kwargs["pocket_drawn"] = batch_drawn
        if batteries is not None and takes:
            first_kwargs["relief_seen"] = batch_seen
        try:
            blocks = simulate_blocks(inputs, draws=size, seed=child,
                                     **first_kwargs)
        except BatchStopped:
            # The stopped batch is dropped: the figures are those of the
            # batches before it, and without one there are none.
            if not lole_parts:
                raise
            break
        batches.append(again)
        for name, cells in batch_drawn.items():
            drawn[name] = drawn.get(name, 0) + cells
        for name, x in batch_starts.items():
            starts_seen[name] = starts_seen.get(name, 0.0) + x
        if batch_seen.get("matters"):
            seen["matters"] = True
        batch_lole = np.zeros(size, dtype=np.float64)
        batch_eue = np.zeros(size, dtype=np.float64)
        for lab in labels:
            b_lole, b_eue = blocks[lab]
            parts[lab][0].append(b_lole)
            parts[lab][1].append(b_eue)
            batch_lole += b_lole
            batch_eue += b_eue
        lole_parts.append(batch_lole)
        eue_parts.append(batch_eue)
        n_total += size
        if until is not None:
            until.drew(n_total)

        if until is None:
            mean_l, _ci_l, sem_l = _mean_ci(np.concatenate(lole_parts))
            # Only once the draws asked for are there, however many batches they took:
            # a loop compares the same draws of two plans.
            done = n_total >= first and _cov(mean_l, sem_l) <= cov_target
        else:
            done = n_total in until.counts and until(
                [np.concatenate(parts[lab][0]) for lab in labels])
        if done:
            converged = True
            break
        if n_total >= cap:
            break
        # Phase 12e: checked at the BOTTOM of the loop: a stop that comes
        # while the last batch ends keeps it. Everything the payload
        # reports (`n_samples`, `converged`, `resolution_floor_h`) is computed
        # from the batches that actually ran, so a stopped run describes
        # itself honestly.
        #
        # THE FLAG MUST NEVER REACH THIS FUNCTION FROM AN ELCC CALL SITE.
        # `elcc.metrics_at` and `elcc_of_portfolio` call `mc_adequacy` to
        # REPLAY a baseline's batch sequence bit for bit — that replay is what
        # common random numbers rest on. A truncated candidate compared
        # against a full-budget baseline breaks CRN and returns a wrong
        # `elcc_mw` with `status="ok"`, which `baseline_key` cannot catch
        # because it hashes the arguments and never the result. Those callers
        # pass `stop_event=None`. The sizing loops pass the flag, but never use
        # a stopped result: `enough_draws.draw_plan` raises instead.
        if stop_event is not None and stop_event.is_set():
            break
        size = min(first - n_total if n_total < first else int(batch),
                   cap - n_total, at_once)
        if until is not None:
            size = min(size, until.room(n_total))
        if size <= 0:
            break

    if until is not None and not converged and until.looked:
        # A run stopped between two looks counts up to the last one, so that its
        # figures belong to the range that look gave.
        n_total = min(n_total, until.looked)
        lole_parts, eue_parts = ([np.concatenate(x)[:n_total]] for x in (lole_parts, eue_parts))
        parts = {lab: tuple([np.concatenate(x)[:n_total]] for x in both)
                 for lab, both in parts.items()}

    lole_all = np.concatenate(lole_parts)
    eue_all = np.concatenate(eue_parts)

    def with_run_up(res, kw):
        """``res`` of the ``batches`` under ``kw``, with what their run-up leaves open."""
        plan = plan_of(**_run_up_kw(kw))
        if plan is None or not plan.shortened:
            return raised(res, plan)
        full = {"battery_help": None, **kw, "initial_soc_frac": 1.0}
        return over_both_starts(res, _replay(inputs, batches, simulate_blocks,
                                             stop_event, full), plan.open_because, inputs)

    plan = plan_of(**_run_up_kw(sim_kwargs))
    figures = _figures(inputs, lole_all, eue_all, parts)
    if until is None:
        figures = with_run_up(figures, sim_kwargs)
    elif plan is not None and plan.shortened:
        # ``enough_draws.draw_plan`` then draws from full stores too, until those decide the goal.
        figures["from_full"] = {"lole_hours": None, "why": plan.open_because, "to_come": True}
    else:
        figures = raised(figures, plan)
    if batteries is not None:
        if takes:
            batteries["matters"] = bool(seen.get("matters"))
        if beside and seen.get("matters") and not (
                stop_event is not None and stop_event.is_set()):
            kw = {**sim_kwargs, "battery_help": beside_helps(batteries)}
            other = _replay(inputs, batches, simulate_blocks, stop_event, kw)
            if other is not None:  # None: stopped
                other = with_run_up(other, kw)
                if all(np.array_equal(other[k], figures[k]) for k in
                       ("lole_hours", "eue_mwh", "lole_ci", "eue_ci")):
                    batteries["matters"] = False
                else:
                    batteries["beside"] = other
            batteries = with_range_note(batteries)
    from services.adequacy.lole_verdict import event_hours

    from services.adequacy.metrics import resolve_time_basis

    nyears = float(inputs.nyears)
    from services.adequacy.demand import with_loads_off
    from services.adequacy.rare_outages import FADED
    from services.adequacy.starts import made as starts_made

    counts = [int(np.count_nonzero(np.concatenate(parts[lab][0]))) for lab in labels]

    # A horizon of unknown length cannot state a floor; None says so instead of
    # dividing by zero or printing an infinity into the payload.
    w_pos = inputs.weights[inputs.weights > 0]
    floor = (float(w_pos.min()) / n_total) if (w_pos.size and n_total) else None

    return {
        **figures,
        "n_samples": int(n_total),
        "converged": bool(converged),
        "time_basis": resolve_time_basis(nyears),
        "horizon_years": nyears,
        "resolution_floor_h": floor,
        # Adequacy loops 04 (D1, E1): one more sampled draw as heavy as the
        # heaviest seen, never less than one shortfall hour at the heaviest
        # snapshot — on the weights LOLE was accumulated with and the very
        # per-draw array `lole_mean` is the mean of. What `lole_verdict` reads.
        "event_h": event_hours(inputs.weights, n_total, lole_all),
        "warning": with_loads_off(mc_warning(inputs), inputs.loads_off),
        # DC COH 29b: per pocket, the (hour, draw) cells drawn cut off with
        # load; 0 is "no outage was drawn" (``critical_feeders``).
        **({"pocket_cut_cells_drawn": {k: v for k, v in drawn.items()
                                       if isinstance(k, str)}}
           if drawn is not None else {}),
        # E4-39: per period the draws with a shortfall, where they are few, and
        # after how many batches the run stopped.
        **({"short_draws": {"per_period": counts, "looks": len(lole_parts)}}
           if min(counts, default=FADED) < FADED else {}),
        # E4-06: the same per combination of feeders out, where sizes are known.
        **({"pocket_states_drawn": _states_drawn(drawn)}
           if any(isinstance(k, tuple) for k in drawn or ()) else {}),
        # E4-03: the steps' length, only when a reader needs it.
        **disclosure(plan, clock_field(inputs), figures),
        **({"batteries": batteries} if batteries is not None else {}),
        **({"storage_notes": list(inputs.storage_notes)} if inputs.storage_notes else {}),
        # E4-40: how often each generator starts, for the log of the site.
        **({"starts_made": said} if (said := starts_made(inputs, starts_seen)) else {}),
        **fleet_disclosures(inputs),
    }
