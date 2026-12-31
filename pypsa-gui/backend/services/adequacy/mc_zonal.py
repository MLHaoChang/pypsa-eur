"""
Two-area sequential MC for the Energy Hub certification: the hub, and the
grid behind its import Link(s).

Plan docs/superpowers/plans/2026-09-27-eh-zonal-mc-import-outages.md, WP2.
The single-area engine (``mc.py``) certifies the hub side with the import
Link as one more sampled unit (v1). That still assumes the grid always has
the power to send. Here the grid side is a second area with its own sampled
fleet and its own demand, and each hour the hub receives

    import_h = min(Σ link_up × cap_h  (+ firm-block Links),
                   max(grid_available_h − grid_residual_h, 0) × delivery_h)

— the grid serves its own load first and only its surplus crosses the Link.

WHY A SEPARATE MODULE. ``_simulate_blocks`` is the load-bearing single-area
kernel behind the MC endpoint, ELCC and both coupling loops; nothing here
edits it. ``mc.mc_adequacy`` gained one keyword (``blocks_fn``) so the
batching, convergence and aggregation stay in one place, and this module
supplies the two-area block function.

THE CRN CONTRACT, KEPT. The hub half is the v1 ``MCInputs`` with the import
Link unit(s) at their v1 positions, sampled with the SAME seed through
``sample_capacity``: generators come from one call (Links excluded, their
paths generated and discarded as the contract requires), the Links from a
second call in which every other unit is a zero-rate placeholder (which
consumes no stream), so each Link draws from its own positional substream.
When no grid binds, the hub sees the v1 capacity: each area's import is
added to the hub's sum in Link-position order, so with at most one
sampled Link per area (and no firm-block Link) the per-draw LOLE / EUE are
bit-identical to v1 (pinned by tests, one area and two). Several sampled
Links into ONE area are summed within the area first, which can differ
from v1's unit-by-unit order by rounding only. Each grid area
samples from its own tagged substream (``GRID_STREAM_KEY − k``), so adding
an area moves no hub draw and no other area's draw.

Grid storage (plan 2026-09-28, WP1) follows a pinned non-anticipative
policy (see ``simulate_zonal_blocks``); several disconnected grid
components are several areas (WP2); an area with no sampled unit leaves
its Links on v1. WHAT IT DOES NOT MODEL (disclosed on the payload): grid
outages are independent of hub outages like every other unit
(MC_WARNING_V1), and offered-but-unused power is not stored in grid stores.
"""
from __future__ import annotations

import dataclasses
import itertools
from dataclasses import dataclass, replace
from functools import partial
from types import SimpleNamespace

import numpy as np

from services.adequacy.grid_connection import GRID_AREA_NOTE
from services.adequacy.mc import (
    SHORTFALL_TOL,
    MCInputs,
    _active_storage,
    _behind,
    _block_store_names,
    _check_stop,
    _counted_blocks,
    _dispatch_split,
    _follow_step,
    _fullest_first,
    _fullest_first_split,
    _no_failure_capacity,
    _PocketRun,
    _relief,
    _run_up_kw,
    _sample_capacity,
    _trade,
    block_store_arrays,
    clock_field,
    mc_adequacy,
    missing_with_nothing_out,
    sample_capacity,
    store_gate,
)

#: The grid area's substream key, appended to the batch seed's spawn key.
#: Unit substreams are ``spawn_key + (i,)`` for positions ``i < len(units)``,
#: so a key this large cannot collide with any fleet position.
GRID_STREAM_KEY = 2**32 - 1
#: Common-mode chains (WP4): ``CM_STREAM_KEY − j``. 2²⁰ below the grid keys,
#: so neither range can reach the other for any realistic area / event count.
CM_STREAM_KEY = 2**32 - 2**20


@dataclass(frozen=True)
class GridArea:
    """
    One grid-side area behind one or more import Links (plan 2026-09-28).

    ``grid`` is the area's own snapshot — units, residual (its demand net of
    its must-take) and storage. ``None`` means the area has no sampled unit:
    its Links then see an unbounded surplus (v1 for those Links), which is
    how an unsampled grid coexists with a sampled one (WP2) and how a
    common-mode event reaches a v1 hub (WP4).
    """

    grid: MCInputs | None
    import_idx: tuple             # positions of this area's Link units in hub.units
    firm_import_mw: np.ndarray    # (H,) this area's firm-block Links, already
    #                               netted out of hub.residual in the v1 snapshot
    delivery_ratio: np.ndarray    # (H,) MW delivered at the hub per MW
    #                               withdrawn from the grid (Link efficiency)
    stream: int = 0               # the area's index k → substream GRID_STREAM_KEY − k
    # WP4: common-mode events that take this area's Links AND its grid down
    # together — (CommonMode, ...), one two-state chain each.
    common_mode: tuple = ()
    # E4-38: ((Link, MW delivered per MW withdrawn (H,)), ...), the Links that
    # charge a store behind a shut connection: with what this area has left.
    aside: tuple = ()
    # ((Link, MW at most), ...) of its firm-block Links: which connections
    # those are (BATTERY-RELIEF-2), and in which part of the hub each of them
    # ends (E4-41).
    firm_links: tuple = ()


@dataclass(frozen=True)
class CommonMode:
    """One common-mode event from an import Link's opt-in data (WP4)."""

    link: str
    q: float
    mttr_hours: float
    stream: int                   # global index j → substream CM_STREAM_KEY − j


@dataclass(frozen=True)
class ZonalInputs:
    """The hub and its grid area(s), frozen as plain arrays (the ``MCInputs`` rule)."""

    hub: MCInputs                 # v1 inputs: hub units + import Link unit(s)
    areas: tuple                  # (GridArea, ...)


def single_area(z: ZonalInputs) -> GridArea:
    """The one area of a single-grid hub (tests and the scope builder)."""
    if len(z.areas) != 1:
        raise ValueError(f"expected one grid area, got {len(z.areas)}")
    return z.areas[0]


def _seed_sequence(seed) -> np.random.SeedSequence:
    if isinstance(seed, np.random.SeedSequence):
        return seed
    return np.random.SeedSequence(seed)


def _fresh(ss: np.random.SeedSequence, extra_key: tuple = ()) -> np.random.SeedSequence:
    """
    A NEW SeedSequence equal to ``ss`` (plus an optional key). Needed
    because ``sample_capacity`` spawns from the sequence it is given, and
    spawning advances the sequence's child counter — reusing one object for
    two calls would hand the second call different children.
    """
    return np.random.SeedSequence(ss.entropy,
                                  spawn_key=(*ss.spawn_key, *extra_key),
                                  pool_size=ss.pool_size)


def _placeholder(u):
    """
    A slot-keeping stand-in for a unit another ``sample_capacity`` call
    owns: ``q = 0`` consumes no stream, and without a profile / series it
    skips the per-unit array work — so a unit's path is generated once per
    batch, by the one call that keeps it.
    """
    return dataclasses.replace(u, q=0.0, profile=None, capacity_series=None)


def _discharge_only(need, soc, p_rem, e_nom, eff_s, eff_d):
    """
    Discharge ``need`` (≥ 0, grid-side MW) from the grid stores this hour.

    ``mc._dispatch``'s discharge pass, with ONE difference: the power bound
    is ``p_rem`` (S, draws), the power each store still has this hour —
    grid stores may discharge twice in an hour (their own deficit, then
    remote support) and must not exceed their rating across the two. Same
    pinned order: descending remaining energy. Returns ``(unmet, given)``;
    ``soc`` and ``p_rem`` are updated in place.
    """
    n_store, n_draw = soc.shape
    cols = np.arange(n_draw)
    order = np.argsort(soc, axis=0, kind="stable")
    left = need.copy()
    for r in range(n_store - 1, -1, -1):
        si = order[r]
        cur = soc[si, cols]
        ed = eff_d[si]
        give = np.minimum(np.minimum(p_rem[si, cols], cur * ed), left)
        soc[si, cols] = cur - give / ed
        p_rem[si, cols] -= give
        left -= give
    return left, need - left


def _charge_only(surplus, soc, p_rem, e_nom, eff_s, eff_d):
    """
    Charge from ``surplus`` (≥ 0, grid-side MW), ascending remaining
    energy — ``mc._dispatch``'s charge pass with the ``p_rem`` bound.
    """
    n_store, n_draw = soc.shape
    cols = np.arange(n_draw)
    order = np.argsort(soc, axis=0, kind="stable")
    left = surplus.copy()
    for r in range(n_store):
        si = order[r]
        cur = soc[si, cols]
        es = eff_s[si]
        headroom = np.maximum(e_nom[si] - cur, 0.0) / es
        take = np.minimum(np.minimum(p_rem[si, cols], headroom), left)
        soc[si, cols] = cur + take * es
        p_rem[si, cols] -= take
        left -= take


def _step_kw(inputs) -> dict:
    """``step_h`` for a sampler call, only when the steps are not one hour, and
    ``run_up``, only where there is one (as ``mc._run_blocks`` passes them)."""
    return {
        **({} if inputs.step_h is None else {"step_h": inputs.step_h}),
        **({"run_up": inputs.run_up} if inputs.run_up else {}),
    }


def _sinks(behind) -> dict:
    """``aside`` for a sampler call, only where there is one."""
    return {} if behind is None else {"aside": behind.sinks}


def _same_steps(a, b) -> bool:
    if a is None or b is None:
        return a is b
    return np.array_equal(a, b)


def _ends_there(imp, share, firm, firm_share, links):
    """MW of an import ``imp`` that end in one part of the site beyond the firm
    ones: ``share`` of it, or in proportion to ``links``, the MW of the Links
    that end there and of all of them."""
    there = firm * firm_share
    if links is None:
        return imp * share - there
    whole = links[1] + firm
    return imp * np.divide(links[0] + there, whole, out=np.zeros(np.shape(whole)),
                           where=whole > 0.0) - there


class _AreaState:
    """Per-area arrays for one simulation call."""

    def __init__(self, area: GridArea, hub, units, ss, H, draws,
                 grid_storage_enabled, initial_soc_frac, track=False, behind=None,
                 relief=False):
        self.area = area
        # The trace sums cost a pass over (S, draws) per hour — only when
        # a caller asked for them.
        self.track = bool(track)
        imp = frozenset(int(i) for i in area.import_idx)
        link_only = tuple(u if i in imp else _placeholder(u)
                          for i, u in enumerate(units))
        shared = {"exclude": frozenset(range(len(units))) - imp,
                  "periods": hub.periods, **_step_kw(hub), **_sinks(behind)}
        self.link_parts: dict = {}
        if relief:
            idx = sorted(imp)
            self.link_t, parts = _sample_capacity(
                link_only, H, draws, _fresh(ss),
                groups=tuple(frozenset({i}) for i in idx), **shared)
            self.link_parts = dict(zip(idx, parts))
        else:
            self.link_t = np.ascontiguousarray(sample_capacity(
                link_only, H, draws, _fresh(ss), **shared).T)
        self.firm = np.asarray(area.firm_import_mw, dtype=np.float64)
        #: Per part of the site what the Links that end in it can carry, where
        #: others end elsewhere: the same draws again.
        from services.adequacy.lossy_run import links_into

        self.links_of = {
            j: mine for j, p in enumerate(getattr(hub, "parts", ()) or ())
            if (mine := links_into(p, area, units)) is not None}
        self.into = {
            j: np.ascontiguousarray(sample_capacity(
                link_only, H, draws, _fresh(ss),
                exclude=frozenset(range(len(units))) - mine,
                periods=hub.periods, **_step_kw(hub)).T)
            for j, mine in self.links_of.items()}
        self.ratio = np.asarray(area.delivery_ratio, dtype=np.float64)
        g = area.grid
        self.own_mwh = self.support_mwh = self.charge_mwh = 0.0
        self.behind = None
        if g is None:
            self.grid_t = None
            self.stores = ()
        else:
            if g.residual.size != H or tuple(g.periods) != tuple(hub.periods):
                raise ValueError(
                    "grid area and hub disagree on the horizon (residual "
                    f"{g.residual.size} vs {H} hours, periods "
                    f"{len(g.periods)} vs {len(hub.periods)}) — both must come "
                    "from the same network snapshot")
            if not _same_steps(g.step_h, hub.step_h):
                raise ValueError(
                    "grid area and hub disagree on the length of the time "
                    "steps — both must come from the same network snapshot")
            key = GRID_STREAM_KEY - int(area.stream)
            self.behind = _behind(g, H, draws)
            self.grid_t = np.ascontiguousarray(sample_capacity(
                g.units, H, draws, _fresh(ss, (key,)), periods=g.periods,
                **_step_kw(g), **_sinks(self.behind)).T)
            self.stores = (_active_storage(g, True, ())
                           if grid_storage_enabled else ())
        self.any_series = any(getattr(s, "capacity_series", None) is not None
                              for s in self.stores)
        # WP4: the area is UP only while every common-mode chain is up. A
        # q = 0 chain consumes nothing and is skipped (bit-identity).
        self.cm_up = None
        for cm in getattr(area, "common_mode", ()) or ():
            if float(cm.q) <= 0.0:
                continue
            from services.adequacy.copt import CoptUnit
            from services.adequacy.mc import with_certain_outage

            chain = CoptUnit(name=f"cm:{cm.link}", capacity_mw=1.0,
                             q=float(cm.q), mttr_hours=float(cm.mttr_hours))
            if getattr(cm, "certain_outage", False):
                chain = with_certain_outage(chain)
            up = np.ascontiguousarray(sample_capacity(
                (chain,), H, draws, _fresh(ss, (CM_STREAM_KEY - int(cm.stream),)),
                periods=hub.periods, **_step_kw(hub)).T)
            self.cm_up = up if self.cm_up is None else self.cm_up * up
        self.soc_frac = float(initial_soc_frac)
        self.draws = draws
        self.step_h = hub.step_h

    def start_block(self, start, end, level=None):
        (self.n_s, self.p_nom, self.e_nom, self.eff_s,
         self.eff_d) = block_store_arrays(self.stores, start, end,
                                          any_series=self.any_series)
        self.gate = store_gate(self.stores, start, end, any_series=self.any_series,
                               by_time=self.step_h is not None)
        if self.behind is not None:
            self.behind.start_block(
                _block_store_names(self.stores, start, end, any_series=self.any_series),
                self.p_nom, self.e_nom, self.eff_s, self.eff_d)
        level = self.e_nom * self.soc_frac if level is None else level
        self.soc = (np.repeat(level[:, None], self.draws, axis=1)
                    if self.n_s else np.zeros((0, self.draws)))

    def offer(self, h):
        """
        Grid-first → ``(offered, imp)`` in hub-side MW for hour ``h``;
        also leaves the hour's grid state for ``support`` / ``charge``.
        """
        offered = self.link_t[h] + self.firm[h]
        if self.cm_up is not None:
            # A common-mode event takes the Links AND the grid down together.
            offered = offered * self.cm_up[h]
        if self.grid_t is None:
            self.p_rem = None
            self.surplus_g = None
            return offered, offered
        g_def = self.area.grid.residual[h] - self.grid_t[h]
        self.own = np.maximum(g_def, 0.0)
        if self.n_s and self.step_h is None:
            self.p_rem = np.repeat(self.p_nom[:, None], self.draws, axis=1)
            if self.own.any():
                unmet, given = self._give(h, self.own)
                if self.track:
                    self.own_mwh += float(given.sum())
                g_def = np.where(g_def > 0.0, unmet, g_def)
        self.surplus_g = np.maximum(-g_def, 0.0)
        if self.cm_up is not None:
            self.surplus_g = self.surplus_g * self.cm_up[h]
        return offered, np.minimum(offered, self.surplus_g * self.ratio[h])

    def arrives(self, h, j, imp, share, firm_share):
        """MW of the import ``imp`` that end in part ``j`` beyond the firm ones."""
        links = (self.into[j][h], self.link_t[h]) if j in self.into else None
        return _ends_there(imp, share, self.firm[h], firm_share, links)

    def arrives_built(self, j, units, H, share, firm_share):  # noqa: N803
        """``arrives`` of every step with nothing failed (``no_failure``)."""
        links = tuple(
            _no_failure_capacity(units, H, only=x)
            for x in (self.links_of[j], self.area.import_idx)
        ) if j in self.into else None
        return _ends_there(self.no_failure(units, H), share, self.firm, firm_share, links)

    def _give(self, h, need):
        """``_discharge_only`` of the stores that reach a load in step ``h``."""
        held = self.gate(h, self.p_rem, np.ones(self.draws), self.soc,
                         given=self.p_nom[:, None] - self.p_rem)
        kept = None if held is self.p_rem else self.p_rem - held
        out = _discharge_only(need, self.soc, held, self.e_nom, self.eff_s,
                              self.eff_d)
        if kept is not None:
            self.p_rem = held + kept
        return out

    def no_failure(self, units, H) -> np.ndarray:  # noqa: N803
        """``(H,)`` MW the area sends to the hub with nothing failed in it or on
        its Links (BATTERY-RELIEF-2, B4)."""
        links = _no_failure_capacity(units, H, only=self.area.import_idx) + self.firm
        g = self.area.grid
        if g is None:
            return links
        surplus = np.maximum(-(g.residual - _no_failure_capacity(g.units, H)), 0.0)
        return np.minimum(links, surplus * self.ratio)

    def can_send(self, h, imp) -> np.ndarray:
        """``(draws,)`` bool: whether anything can come through the area's Links
        this hour, from its surplus or from its stores."""
        sends = imp > 0.0
        if self.grid_t is not None and self.n_s and self.ratio[h] > 0.0:
            able = self.gate(h, self.p_nom[:, None], np.ones(self.draws), self.soc)
            sends = sends | ((self.soc > 0.0) & (able > 0.0)).any(axis=0)
        if self.cm_up is not None:
            sends = sends & (self.cm_up[h] > 0.0)
        return sends

    def support(self, h, deficit, offered, imp):
        """
        Remote support: grid storage covers what the hub still lacks,
        bounded by the Link headroom ``offered − imp``.
        """
        if not self.n_s or self.grid_t is None:
            return deficit
        r = self.ratio[h]
        if r <= 0.0:
            return deficit
        need_h = np.minimum(np.maximum(deficit, 0.0),
                            np.maximum(offered - imp, 0.0))
        if not need_h.any():
            return deficit
        _, given = self._give(h, need_h / r)
        if self.track:
            self.support_mwh += float(given.sum())
        return deficit - given * r

    def charge(self, h, imp):
        """Charge only from the surplus NOT offered to the hub."""
        if not self.n_s or self.grid_t is None:
            return
        r = self.ratio[h]
        reserved = imp / r if r > 0.0 else 0.0
        left = np.maximum(self.surplus_g - reserved, 0.0)
        if left.any():
            before = self.soc.sum() if self.track else 0.0
            _charge_only(left, self.soc, self.gate(h, self.p_rem, -left, self.soc), self.e_nom, self.eff_s,
                         self.eff_d)
            if self.track:
                self.charge_mwh += float(self.soc.sum() - before)

    def left(self, h, imp, dt, was):
        """MWh this grid still has after step ``h``: its surplus without what
        the hub is offered and what its own stores took since ``was``. None:
        a grid that is not simulated always has enough."""
        if self.grid_t is None:
            return None if self.cm_up is None else np.where(self.cm_up[h] > 0.0, np.inf, 0.0)
        r = self.ratio[h]
        spare = np.maximum(self.surplus_g - (imp / r if r > 0.0 else 0.0), 0.0) * dt
        if self.n_s:
            took = np.maximum(self.soc - was, 0.0) / self.eff_s[:, None]
            spare = np.maximum(spare - took.sum(axis=0), 0.0)
        return spare

    def flow(self, h, deficit, offered, imp, busy=None):
        """``support`` and ``charge`` for ``mc._follow_step``, after an
        ``offer`` that left the grid's own deficit to the stores here:
        ``(deficit, slope)`` at their present energy. The own deficit comes
        first; a draw with a deficit on either side has no surplus left to
        charge from, since the hub is offered all of it first."""
        if not self.n_s or self.grid_t is None:
            return deficit, np.zeros_like(self.soc)
        r = self.ratio[h]
        ask = (np.minimum(np.maximum(deficit, 0.0), np.maximum(offered - imp, 0.0))
               / r if r > 0.0 else np.zeros_like(deficit))
        need = self.own + ask
        left = np.maximum(self.surplus_g - (imp / r if r > 0.0 else 0.0), 0.0)
        rest, slope = _fullest_first(
            np.where(need > 0.0, need, -left), self.soc,
            self.gate(h, self.p_nom[:, None], need, self.soc), self.e_nom, self.eff_s, self.eff_d, busy)
        given = np.where(need > 0.0, need - rest, 0.0)
        support = np.maximum(given - self.own, 0.0)
        self.now = (given - support, support, np.maximum(slope, 0.0).sum(axis=0))
        return deficit - support * r, slope

    def tally(self, span):
        """``trace``'s sums over one span of ``mc._follow_step``."""
        if self.track and self.n_s and self.grid_t is not None:
            own, support, charge = (float((x * span).sum()) for x in self.now)
            self.own_mwh += own
            self.support_mwh += support
            self.charge_mwh += charge


def _in_service(hub, areas, offers, h) -> np.ndarray:
    """``mc._Connections.at`` for a hub with grid areas: each connection of
    ``mc.connection_names``, ``(connections, draws)`` bool."""
    sampled: dict = {}
    firm: dict = {}
    for a, (_offered, imp) in zip(areas, offers):
        sends = a.can_send(h, imp)
        for i, part in a.link_parts.items():
            sampled[i] = sends & (part[h] > 0.0)
        for name, _mw in a.area.firm_links:
            firm[str(name)] = sends
    up = [sampled[int(i)] for i in hub.import_idx]
    up += [firm[str(name)] & bool(mw[h] > 0.0) for name, mw in hub.import_firm]
    return np.array(up, dtype=bool).reshape(len(up), areas[0].draws)


def simulate_zonal_blocks(z: ZonalInputs, *, draws: int, seed,
                          storage_enabled: bool = True,
                          grid_storage_enabled: bool = True,
                          initial_soc_frac: float | None = None,
                          trace: dict | None = None,
                          pocket_drawn: dict | None = None,
                          battery_help: bool | None = None,
                          relief_seen: dict | None = None,
                          stop_event=None, count=None) -> dict:
    """
    Per-period per-draw ``(lole_h, eue_mwh)`` — ``_simulate_blocks``'s shape,
    for the hub, with each area's import bounded by that area's surplus.

    Grid storage follows the pinned non-anticipative policy (plan
    2026-09-28, WP1), per hour and per draw: (1) grid stores discharge
    against the grid's OWN deficit first; (2) the remaining grid surplus is
    offered through the Link, ``min(link_avail, surplus × delivery)``; (3)
    the hub's own stores dispatch against what is left; (4) grid stores
    then discharge to the hub, bounded by the Link headroom
    ``link_avail − offered``; (5) grid stores charge only from surplus that
    was NOT offered to the hub. With no grid storage (or
    ``grid_storage_enabled=False``) steps 1, 4 and 5 are no-ops and the
    arithmetic is exactly the 2026-09-27 kernel's (pinned by
    ``tests/zonal_oracle.py``).

    ``trace`` (tests / diagnostics): when a dict is passed, it receives one
    entry per area, ``{"own_mwh", "support_mwh", "charge_mwh"}`` — grid-side
    MWh summed over draws and MODELLED hours (unweighted) for step 1, step 4
    and step 5 (charge = SoC gained). It never changes the result.
    ``pocket_drawn`` (DC COH 29b), ``stop_event`` and ``count``: as
    ``mc._simulate_blocks``'s, and so are the run-up and ``initial_soc_frac``.
    ``battery_help`` and ``relief_seen``: too. They concern the hub's stores
    only; the grid's own work as described above. A connection is in service
    while its Link is and something can come through it, and a shortage inside
    the grid area counts like a full connection.
    """
    from services.adequacy import run_up

    z = settled(z, stop_event=stop_event)
    kw = {"storage_enabled": storage_enabled,
          "grid_storage_enabled": grid_storage_enabled,
          "battery_help": battery_help}
    plan = run_up_plan(z, from_level=initial_soc_frac, stop_event=stop_event, **kw)

    def run(repeats, alone=0.0, **more):
        x = z if not repeats else ZonalInputs(
            hub=run_up.extend(z.hub, repeats, alone=alone),
            areas=tuple(run_up.extend_area(a, z.hub, repeats, alone) for a in z.areas))
        return _run_zonal(
            x, draws=draws, trace=trace, stop_event=stop_event,
            relief_seen=relief_seen,
            start=None if plan is None else plan.start,
            initial_soc_frac=1.0 if initial_soc_frac is None else initial_soc_frac,
            **kw, **more)

    return _counted_blocks(z.hub, run, plan, count, stores=_any_store(
                               z, storage_enabled=storage_enabled,
                               grid_storage_enabled=grid_storage_enabled),
                           draws=draws, seed=seed, pocket_drawn=pocket_drawn)


def _any_store(z: ZonalInputs, *, storage_enabled: bool,
               grid_storage_enabled: bool) -> bool:
    return bool(_active_storage(z.hub, storage_enabled, ()) or (
        grid_storage_enabled
        and any(a.grid is not None and a.grid.storage for a in z.areas)))


def _as_measured(area: GridArea) -> tuple:
    """``(area without an outage brought about in every draw, its content as a
    key)``: another area may get the address of one that is gone."""
    import hashlib
    import pickle

    from services.adequacy.mc import without_certain_outages
    from services.adequacy.run_up import kept

    def work_out():
        plain = replace(
            area, common_mode=tuple(replace(c) for c in area.common_mode),
            grid=None if area.grid is None else without_certain_outages(area.grid))
        return plain, hashlib.sha256(pickle.dumps(plain)).hexdigest()

    return kept(area, "as measured", work_out)


def settled(z: ZonalInputs, *, stop_event=None) -> ZonalInputs:
    """``starts.settled`` on the zonal simulation: the grid's surplus bounds the
    import, and so says how often the hub's sets are called."""
    from services.adequacy import run_up, starts

    if z.hub.starts is None:
        return z

    plain = [_as_measured(a) for a in z.areas]

    def run(hub, draws, seed, seen):
        repeats = max((d - c) // (b - a) for (_, a, b), (_, c, d)
                      in zip(z.hub.periods, hub.periods)) - 1
        areas = tuple(run_up.extend_area(a, z.hub, repeats) if repeats else a
                      for a, _key in plain)
        _run_zonal(ZonalInputs(hub=hub, areas=areas), draws=draws, seed=seed,
                   storage_enabled=False, grid_storage_enabled=False,
                   starts_seen=seen, stop_event=stop_event)

    hub = starts.settled(z.hub, run, key=("areas", *(key for _a, key in plain)))
    return z if hub is z.hub else ZonalInputs(hub=hub, areas=z.areas)


def run_up_plan(z: ZonalInputs, *, from_level=None, storage_enabled: bool = True,
                grid_storage_enabled: bool = True, battery_help=None,
                stop_event=None):
    """``run_up.make_plan`` on the zonal simulation."""
    from services.adequacy.run_up import kept, make_plan

    z = settled(z, stop_event=stop_event)

    def run(hub, areas, start, end, sizes, draws):
        return _run_zonal(ZonalInputs(hub=hub, areas=areas), draws=draws, seed=0,
                          start=start, end=end, sizes=sizes,
                          storage_enabled=storage_enabled,
                          grid_storage_enabled=grid_storage_enabled,
                          battery_help=battery_help, stop_event=stop_event)

    if z.hub.starts is None and not _any_store(z, storage_enabled=storage_enabled,
                      grid_storage_enabled=grid_storage_enabled):
        return None
    # On the hub: each caller wraps the same hub and areas in a ``ZonalInputs``
    # of its own. The areas are kept with the plan, so their ids stay theirs.
    key = (from_level, storage_enabled, grid_storage_enabled, battery_help,
           *map(id, z.areas))
    return kept(z.hub, key, lambda: (make_plan(
        z.hub, run, areas=z.areas, from_level=from_level), z.areas))[0]


def _run_zonal(z: ZonalInputs, *, draws: int, seed, storage_enabled: bool = True,
               grid_storage_enabled: bool = True, initial_soc_frac: float = 1.0,
               trace: dict | None = None, pocket_drawn: dict | None = None,
               battery_help: bool | None = None, relief_seen: dict | None = None,
               stop_event=None, start: dict | None = None, end: dict | None = None,
               sizes: dict | None = None, starts_seen: dict | None = None,
               count=None) -> dict:
    """``simulate_zonal_blocks`` on the steps as they are; ``start``, ``end``
    and ``sizes``: as ``mc._run_blocks``'s, the hub first, then each area."""
    from services.adequacy import starts as _starts
    from services.adequacy.run_up import counted, stretches_in

    is_counted = counted(z.hub)
    hub = z.hub
    if hub.common_cause or any(
            getattr(getattr(a, "grid", None), "common_cause", ())
            for a in z.areas):
        # Issue 15: the zonal samplers do not run shared events yet; a
        # silently independent fleet would be optimistic.
        raise ValueError("zonal adequacy does not model common-cause groups "
                         "yet; run the single-area MC for a fleet with groups")
    residual = hub.residual
    weights = hub.weights
    H = residual.size
    draws = int(draws)
    ss = _seed_sequence(seed)
    from services.adequacy.lossy_run import landing
    units = tuple(hub.units)
    all_imp = frozenset(int(i) for a in z.areas for i in a.import_idx)

    # The Links are excluded here and sampled by their area's own call; as
    # placeholders they keep their slots without generating their paths twice.
    hub_units = tuple(_placeholder(u) if i in all_imp else u
                      for i, u in enumerate(units))
    sets = getattr(hub, "starts", None)
    states = None if sets is None else {i: None for i, _p in sets.sets}
    seen = {"states": states} if states else {}
    pockets = tuple(getattr(hub, "pockets", ()) or ())
    behind = _behind(hub, H, draws, tuple(a.aside for a in z.areas))
    parts = tuple(getattr(hub, "parts", ()) or ())
    if parts:
        seen["parts"] = parts
    if not pockets and not parts:
        hub_t = np.ascontiguousarray(sample_capacity(
            hub_units, H, draws, _fresh(ss), exclude=all_imp,
            periods=hub.periods, **_step_kw(hub), **seen, **_sinks(behind)).T)
        run = None
    else:
        # DC COH 28: the same hub paths, plus each must-stay-on pocket's own
        # units and its feeders' cut-off path (``mc._PocketRun``).
        hub_t, run = _PocketRun.sample(pockets, hub_units, H, draws,
                                       _fresh(ss), exclude=all_imp,
                                       periods=hub.periods,
                                       **_step_kw(hub), **seen, **_sinks(behind))
        run.count_drawn(pocket_drawn, is_counted)  # DC COH 29b, as ``_simulate_blocks``
    all_stores = _active_storage(hub, storage_enabled, ())
    relief = _relief(hub, all_stores, battery_help, seed=ss, draws=draws)
    areas = [_AreaState(a, hub, units, ss, H, draws, grid_storage_enabled,
                        initial_soc_frac, track=trace is not None, behind=behind,
                        relief=relief is not None)
             for a in z.areas]
    add_order = sorted(range(len(z.areas)), key=lambda k: (
        min(z.areas[k].import_idx) if z.areas[k].import_idx else len(units), k))

    # The v1 residual has the firm-block Links netted out; here they are
    # import capacity bounded by the grid like any other, so add them back.
    firm_total = np.zeros(H, dtype=np.float64)
    for a in areas:
        firm_total = firm_total + a.firm
    residual_raw = residual + firm_total
    lands = landing(parts, z.areas, units) if parts else ()

    calls = _starts.Run(hub, states, draws, seed, pockets=run) if states else None
    if calls is not None and behind is not None:
        behind.without_failed_starts(hub, calls)

    if relief is not None:
        full = _no_failure_capacity(units, H, exclude=all_imp,
                                    planned_out=hub.planned_out)
        for k in add_order:
            full = full + areas[k].no_failure(units, H)
        if parts:
            run.arrives_built = {
                j: sum(areas[k].arrives_built(j, units, H, *at[j])
                       for k, at in enumerate(lands) if j in at)
                for j in set().union(*lands)}

    any_series = any(getattr(s, "capacity_series", None) is not None
                     for s in all_stores)

    by_time = hub.step_h is not None  # as ``mc._simulate_blocks``
    out: dict = {}
    for label, first, last in hub.periods:
        n_store, p_nom, e_nom, eff_s, eff_d = block_store_arrays(
            all_stores, first, last, any_series=any_series)
        gate = store_gate(all_stores, first, last, any_series=any_series,
                          by_time=by_time)
        if behind is not None:
            behind.start_block(
                _block_store_names(all_stores, first, last, any_series=any_series),
                p_nom, e_nom, eff_s, eff_d)
        single_order = np.zeros((1, draws), dtype=np.intp) if n_store == 1 else None
        lole = np.zeros(draws, dtype=np.float64)
        eue = np.zeros(draws, dtype=np.float64)
        places = stretches_in(hub, label, first, last)
        place = soc = None

        def levels():
            return [x[:, 0].copy() if draws == 1 else x.copy()
                    for x in (soc, *(a.soc for a in areas))]

        if run is not None:
            run.start_block(all_stores, first, last, any_series=any_series,
                            by_time=by_time)
        names = _block_store_names(all_stores, first, last, any_series=any_series)
        for h in range(first, last):
            _check_stop(stop_event)
            if h in places:
                if place is not None and end is not None:
                    end[place] = levels()
                place = places[h]
                if calls is not None:
                    calls.start_block(h)
                level = (e_nom * float(initial_soc_frac) if start is None
                         else start[place][0])
                soc = (np.repeat(level[:, None], draws, axis=1) if n_store
                       else np.zeros((0, draws)))
                for k, a in enumerate(areas):
                    a.start_block(first, last,
                                  None if start is None else start[place][k + 1])
                if count is not None:
                    count.begin(draws)
                if relief is not None:
                    relief.start_block(names)
            for a in areas:
                a.track = trace is not None and bool(is_counted[h])
            offers = [a.offer(h) for a in areas]
            # Summed in Link-position order, like sample_capacity's: the
            # hub's units, then each area's import — so unbound areas replay
            # v1 (see the module docstring). float64 as there (E4-02).
            cap = hub_t[h]
            for k in add_order:
                cap = cap + offers[k][1]
            deficit = residual_raw[h] - cap
            if parts:
                run.arrives = {j: sum(areas[k].arrives(h, j, offers[k][1], *at[j])
                                      for k, at in enumerate(lands) if j in at)
                               for j in set().union(*lands)}
            if calls is not None:
                deficit = calls.step(h, deficit)
                if starts_seen is not None and is_counted[h]:
                    calls.count(starts_seen, float(weights[h]))
            if run is not None:
                deficit = run.split(h, deficit)
            split = None
            if relief is not None:
                planned = residual_raw[h] - full[h]
                if run is not None:
                    planned = run.planned(h, planned)
                split = relief.step(deficit, planned,
                                    _in_service(hub, areas, offers, h), soc,
                                    p_nom, counted=is_counted[h])
            w_h = weights[h]
            charging = [(x, s, x.before(h, s))
                        for x, s in ((behind, soc), *((a.behind, a.soc) for a in areas))
                        if x is not None]
            held = ([a.soc.copy() for a in areas]
                    if behind is not None and behind.takes_from_grids(h) else None)

            def charge(dt):
                left = () if held is None else [
                    a.left(h, i, dt, s) for a, (_o, i), s in zip(areas, offers, held)]
                for x, s, was in charging:
                    x.charge(h, dt, was, s, left if x is behind else ())

            if by_time:
                now = None

                def flows(busy):
                    nonlocal now
                    if run is None:
                        rest, slope = _fullest_first_split(
                            deficit, soc, p_nom[:, None], e_nom, eff_s, eff_d,
                            split, busy, partial(gate, h))
                        own, short = 0.0, False
                    else:
                        rest, slope, own, short = run.flow(
                            h, deficit, soc, p_nom, e_nom, eff_s, eff_d, split,
                            busy)
                    slopes = [slope]
                    for a, (o, i) in zip(areas, offers):
                        rest, slope = a.flow(h, rest, o, i, busy)
                        slopes.append(slope)
                    short = short | (rest > SHORTFALL_TOL)
                    if count is not None:
                        now = count.short(h, short, rest, run)
                    return own + np.maximum(rest, 0.0), short, slopes

                def tally(span):
                    if count is not None:
                        count.see(label, now, w_h, dt, span)
                    for a in areas:
                        a.tally(span)

                dt = float(hub.step_h[h])
                hours, mwh = _follow_step(
                    dt, draws, [(soc, e_nom), *((a.soc, a.e_nom) for a in areas)],
                    flows, tally, trade=_trade(split, dt))
                charge(dt)
                lole += w_h / dt * hours
                eue += w_h / dt * mwh
                continue
            if n_store:
                order = (single_order if n_store == 1
                         else np.argsort(soc, axis=0, kind="stable"))
                if run is None:
                    deficit = _dispatch_split(deficit, soc, p_nom, e_nom,
                                              eff_s, eff_d, order, split,
                                              partial(gate, h))
                else:
                    deficit = run.dispatch(h, deficit, soc, p_nom, e_nom,
                                           eff_s, eff_d, order, split)
            for a, (o, i) in zip(areas, offers):
                deficit = a.support(h, deficit, o, i)
            for a, (_o, i) in zip(areas, offers):
                a.charge(h, i)
            charge(1.0)
            short = deficit > SHORTFALL_TOL
            if run is not None:
                short = run.account(short, eue, w_h)
            if count is not None:
                count.see(label, count.short(h, short, deficit, run), w_h)
            lole += w_h * short
            eue += w_h * np.maximum(deficit, 0.0)
        out[label] = (lole, eue)
        if end is not None:
            end[place] = levels()
        if sizes is not None:
            sizes.update({
                x: [y.copy() for y in (e_nom, *(a.e_nom for a in areas))]
                for x in places.values()})
    if relief is not None and relief_seen is not None and relief.matters:
        relief_seen["matters"] = True
    if trace is not None:
        trace["areas"] = [{"own_mwh": a.own_mwh, "support_mwh": a.support_mwh,
                           "charge_mwh": a.charge_mwh} for a in areas]
    return out


def zonal_mc_adequacy(z: ZonalInputs, *, draws: int = 500, seed=0,
                      cov_target: float = 0.05, max_draws: int | None = None,
                      batch: int = 250, stop_event=None, **sim_kwargs) -> dict:
    """
    ``mc.mc_adequacy`` on the two-area block function — the same
    batching, convergence rule, CI and payload keys as the single-area MC.
    """
    from services.adequacy.run_up import _quiet_areas, disclosure

    kw = {} if max_draws is None else {"max_draws": max_draws}

    def _blocks(_inputs, *, draws, seed, **kwargs):
        return simulate_zonal_blocks(z, draws=draws, seed=seed, **kwargs)

    _blocks.counts_pockets = True  # DC COH 29b: it takes ``pocket_drawn``
    _blocks.run_up_plan = partial(run_up_plan, z)
    _blocks.missing = missing_with_nothing_out(
        z.hub, lambda hub, **kwargs: simulate_zonal_blocks(
            ZonalInputs(hub=hub, areas=_quiet_areas(z.areas)), **kwargs), z.areas)

    res = mc_adequacy(z.hub, draws=draws, seed=seed, cov_target=cov_target,
                      batch=batch, stop_event=stop_event, blocks_fn=_blocks,
                      **kw, **sim_kwargs)
    # E4-03: the step note names the grid side's fast repairs too.
    clock = clock_field(z.hub, [
        x for a in z.areas for x in (
            *(a.grid.units if a.grid is not None else ()),
            *(SimpleNamespace(name=f"common-mode event of {cm.link}", q=cm.q,
                              mttr_hours=cm.mttr_hours) for cm in a.common_mode))])
    res.update(disclosure(_blocks.run_up_plan(**_run_up_kw(sim_kwargs)), clock, res))
    if (z.hub.import_idx or z.hub.import_firm) and _a_battery_counts(res) and any(
            a.grid is not None for a in z.areas):
        res["batteries"]["notes"].append(GRID_AREA_NOTE)
    return res


def _a_battery_counts(res: dict) -> bool:
    """Whether the result has a battery that can carry the load for hours at all (not a UPS)."""
    from services.adequacy.grid_connection import NOT_COUNTED

    return any(u["use"] != NOT_COUNTED for u in (res.get("batteries") or {}).get("uses") or [])


# ── WP3: the grid surplus as the COPT screening sees it ──────────────────

def _grid_surfaces(units, xs, periods) -> list[tuple[np.ndarray, np.ndarray]]:
    """
    Per hour ``(P[C_h < x_h], E[max(x_h − C_h, 0)])`` for the fleet
    ``units``, once per threshold array in ``xs`` — the COPT surface's own
    recipe (``copt._screen_block``): split the fleet, net the rate-zero
    profiled units at full availability, convolve the two-state units, mix
    the profiled ones per hour. Units with a per-period capacity series are evaluated block by
    block at their constant block capacity, as ``screening_analysis`` does.
    The split and the table depend on the fleet only, so they are built
    ONCE per block and every threshold is read off them.
    """
    from services.adequacy.copt import (
        block_fleet,
        build_copt,
        deterministic_output,
        mixture_surfaces,
        split_fleet,
    )

    xs = [np.asarray(x, dtype=np.float64) for x in xs]
    if not xs:
        return []
    H = xs[0].shape[0]
    has_series = any(getattr(u, "capacity_series", None) is not None
                     for u in units)
    blocks = tuple(periods) if has_series else (("ALL", 0, H),)
    out = [(np.zeros(H, dtype=np.float64), np.zeros(H, dtype=np.float64))
           for _ in xs]
    for _label, start, end in blocks:
        hb = end - start
        split = split_fleet(block_fleet(units, start, end))
        shift = deterministic_output(split.deterministic, hb)
        dist = build_copt(list(split.table))
        read = mixture_surfaces(
            dist, [x[start:end] - shift for x in xs], split.mixed)
        for (chance, short), (lolp, es) in zip(read, out):
            lolp[start:end], es[start:end] = chance, short
    return out


def _grid_surface(units, x, periods) -> tuple[np.ndarray, np.ndarray]:
    """``_grid_surfaces`` for one threshold array."""
    return _grid_surfaces(units, [x], periods)[0]


def _grid_expected_shortfall(units, x, periods) -> np.ndarray:
    """``E[max(x_h − C_h, 0)]`` per hour (``_grid_surface``'s second half)."""
    return _grid_surface(units, x, periods)[1]


#: ``f`` within this of 1 is 1: an ample grid with q > 0 gives f = 1 − 5e-15,
#: which would otherwise profile the Link (and cost it a K_EXACT slot) for
#: nothing (review of WP3).
SURPLUS_SNAP_TOL = 1e-9


def expected_surplus_fraction(grid_units, grid_residual, *, cap, ratio,
                              periods) -> np.ndarray:
    """
    ``f_h = E[min(cap_h, S_h)] / cap_h`` with ``S_h = max(C_h − r_h, 0) ×
    ratio_h`` — the share of a Link's hub-side cap the grid area can back,
    in expectation over the area's own outages (plan 2026-09-28, WP3).

    With ``c' = cap / ratio`` (the cap in grid-side MW) and ``ES`` the grid
    fleet's expected shortfall, ``E[min(c', (C − r)⁺)] = c' + ES(r) −
    ES(r + c')`` — exact on the COPT grid — so ``f = ratio × (c' + ES(r) −
    ES(r + c')) / cap``, clipped to ``[0, 1]``. Hours with no cap return 1
    (nothing to derate). Storage is not in the COPT (it never is).
    """
    cap = np.asarray(cap, dtype=np.float64)
    ratio = np.asarray(ratio, dtype=np.float64)
    r = np.asarray(grid_residual, dtype=np.float64)
    live = (cap > 0.0) & (ratio > 0.0)
    c_grid = np.where(live, cap / np.where(ratio > 0.0, ratio, 1.0), 0.0)
    (_, es_r), (_, es_rc) = _grid_surfaces(grid_units, [r, r + c_grid],
                                           periods)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.where(live, ratio * (c_grid + es_r - es_rc) / np.where(
            live, cap, 1.0), 1.0)
    f = np.where(cap > 0.0, np.where(ratio > 0.0, f, 0.0), 1.0)
    f = np.clip(f, 0.0, 1.0)
    return np.where(f >= 1.0 - SURPLUS_SNAP_TOL, 1.0, f)


# ── review of WP3: the exact import metric ───────────────────────────────

#: At most this many levels for the hub-side import distribution; the level
#: width is ``max(1 MW, total import cap / MAX_IMPORT_LEVELS)``.
MAX_IMPORT_LEVELS = 128


def _area_common_mode_q(area) -> float:
    """
    Probability that the area's common-mode event is DOWN in an hour
    (independent chains: 1 − Π(1 − q_j)); 0 without common-mode data.
    """
    up = 1.0
    for c in getattr(area, "common_mode", ()) or ():
        up *= 1.0 - float(c.q)
    return 1.0 - up


def exact_import_metrics(z: ZonalInputs, *,
                         max_levels: int = MAX_IMPORT_LEVELS) -> dict:
    """
    LOLE / EUE with the import's per-hour DISTRIBUTION mixed in exactly —
    the analytic twin of the zonal MC without storage.

    The class-A screening holds the grid at its expected surplus
    (``expected_surplus_fraction``), which the WP3 review measured off by
    −39 % … +39 % in LOLE. Hours are independent in the COPT, so the exact
    per-hour answer is a mixture over the import's levels:

        LOLP_h = Σ_j P[D_h = j·δ] · P[C_hub,h < r_h − j·δ]

    where ``D_h = Σ_areas up_cm · min(Σ s_i·cap_i,h + firm_h,
    ratio_h·(C_grid,h − r_grid,h)⁺)``. Per area: every Link state
    combination (2^m, m sampled Links in the area; more where a Link stands for
    several units, E4-56), the grid survival
    ``P[D ≥ j·δ] = P[C_grid ≥ r + j·δ/ratio]`` from the area's own COPT, the
    common-mode event (WP4) as a point mass at 0; areas are independent and
    convolved per hour. ``D`` is rounded DOWN to the level grid (≤ δ MW
    conservative; exact when every quantity is a multiple of δ, e.g. δ = 1
    MW on integer data). With no hub or grid storage this equals the MC's
    expected LOLE / EUE (pinned against a 4000-draw MC).
    """
    from services.adequacy.copt import _availability_mw, unit_levels
    from services.adequacy.plant_chain import same_units, states_at

    hub = z.hub
    H = hub.residual.size
    imp_all = {int(i) for a in z.areas for i in a.import_idx}
    base = [u for i, u in enumerate(hub.units) if i not in imp_all]
    firm_total = np.zeros(H, dtype=np.float64)
    specs = []
    total_max = 0.0
    for a in z.areas:
        firm = np.asarray(a.firm_import_mw, dtype=np.float64)
        firm_total = firm_total + firm
        links = [(hub.units[i], _availability_mw(hub.units[i], H))
                 for i in a.import_idx]
        omax = float(firm.max(initial=0.0)) + sum(float(v.max(initial=0.0))
                                                  for _u, v in links)
        total_max += omax
        specs.append((a, firm, links, omax))
    delta = max(1.0, total_max / float(max_levels)) if total_max > 0 else 1.0
    res = hub.residual + firm_total

    def off_step(v) -> bool:
        steps = np.asarray(v, dtype=np.float64) / delta
        return bool((np.abs(steps - np.round(steps)) > 1e-6).any())

    # The import is rounded down only where it can take a value between two steps.
    rounded = any(
        off_step(firm) or any(off_step(v[start:end] * part) for u, v in links
                              for start, end in same_units([u], hub.periods)
                              for part, _p in states_at(u, start))
        or (a.grid is not None and (
            off_step(a.grid.residual)
            or any(off_step(_availability_mw(u, H) * part)
                   for u in a.grid.units for part, _p in unit_levels(u))
            or not np.isin(a.delivery_ratio, (0.0, 1.0)).all()))
        for a, firm, links, _omax in specs)

    pmf = np.ones((H, 1), dtype=np.float64)
    for a, firm, links, omax in specs:
        L = int(np.floor(omax / delta + 1e-9))
        js = np.arange(L + 2)
        # S[:, j] = P[D_grid ≥ j·δ] before the Link cap; S[:, 0] = 1.
        S = np.zeros((H, L + 2), dtype=np.float64)
        S[:, 0] = 1.0
        if a.grid is None:
            S[:, 1:] = 1.0
        else:
            ratio = np.asarray(a.delivery_ratio, dtype=np.float64)
            r = a.grid.residual
            finite = ratio > 0.0
            if finite.any():
                inv = 1.0 / np.where(finite, ratio, 1.0)
                surfaces = _grid_surfaces(
                    a.grid.units,
                    [np.where(finite, r + j * delta * inv, 0.0)
                     for j in range(1, L + 2)],
                    a.grid.periods)
                for j, (lp, _) in enumerate(surfaces, start=1):
                    # A dead Link (ratio 0) passes nothing: survival 0.
                    S[:, j] = np.where(finite, 1.0 - lp, 0.0)
        pk = np.zeros((H, L + 1), dtype=np.float64)
        for start, end in same_units([u for u, _ in links], hub.periods):
            for found in itertools.product(
                    *(states_at(u, start)[::-1] for u, _ in links)):
                p = 1.0
                o = firm[start:end].copy()
                for (_u, avail), (part, chance) in zip(links, found):
                    p *= chance
                    if part:
                        o = o + part * avail[start:end]
                if p <= 0.0:
                    continue
                J = np.floor(o / delta + 1e-9).astype(np.int64)      # (h,)
                capped = np.where(js[None, :] <= J[:, None], S[start:end], 0.0)
                pk[start:end] += p * (capped[:, :-1] - capped[:, 1:])
        q_cm = _area_common_mode_q(a)
        if q_cm > 0.0:
            pk *= (1.0 - q_cm)
            pk[:, 0] += q_cm
        new = np.zeros((H, pmf.shape[1] + L), dtype=np.float64)
        for j in range(pmf.shape[1]):
            new[:, j:j + L + 1] += pmf[:, j:j + 1] * pk
        pmf = new

    lolp = np.zeros(H, dtype=np.float64)
    eue = np.zeros(H, dtype=np.float64)
    levels = [j for j in range(pmf.shape[1]) if (pmf[:, j] > 0.0).any()]
    surfaces = _grid_surfaces(base, [res - j * delta for j in levels],
                              hub.periods)
    for j, (lp, es) in zip(levels, surfaces):
        w = pmf[:, j]
        lolp += w * lp
        eue += w * es
    weights = np.asarray(hub.weights, dtype=np.float64)
    return {
        "lole_hours": float((weights * lolp).sum()),
        "eue_mwh": float((weights * eue).sum()),
        "lolp_max": float(lolp.max(initial=0.0)),
        "by_period": {
            str(label): {"lole_hours": float((weights[a:b] * lolp[a:b]).sum()),
                         "eue_mwh": float((weights[a:b] * eue[a:b]).sum())}
            for label, a, b in hub.periods},
        "delta_mw": float(delta),
        "rounded_mw": float(delta) if rounded else None,
        "levels": int(pmf.shape[1]),
        "storage_included": False,
        "note": ("analytic LOLE / EUE with the import's per-hour distribution "
                 "(Link states × grid-area COPT × common mode) mixed in "
                 "exactly; hours independent, no storage — the MC's "
                 "expectation when neither the hub nor the grid has storage; "
                 f"import rounded down to {delta:g} MW levels"),
    }
