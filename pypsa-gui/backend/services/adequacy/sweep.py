"""
The fixed-capacity contingency sweep driver (Phase 4).

Design: spec §§4.1, 5.4, 7.2; plan 2026-08-28-fmea-phase4-taxonomy.md. One
driver powers class B (Link outages) and class C (stress scenarios):

* **Fixed-capacity operational re-solves.** Every ``*_nom_extendable`` is
  transiently forced off with ``p_nom = p_nom_opt`` where a solved size
  exists, so severity is a DISPATCH question, not an investment one — an
  unfrozen LP would simply build its way around the contingency and report
  zero severity.
* **In-process, private sink.** Each re-solve runs ``run_simulation`` with a
  throwaway ``state_update`` sink: the foreground solver state (``_state``)
  is never touched, and nothing goes over HTTP (which would pay an
  undo-snapshot netCDF export and a results wipe per mutation — spec §7.2).
* **The sweep ends in the base state.** A closing UNFROZEN base re-solve
  (this one may write to a caller-supplied sink) leaves the network's
  dispatch tables exactly where the user's own solve left them, not at the
  last contingency.
* **The user's ENS target and reserve margin are stripped inside the sweep.**
  A binding standard would make every severity read as "the standard" (or go
  infeasible); the contingency question is what the OUTAGE costs,
  unconstrained.
* **Budget guard**: at most ``MAX_CONTINGENCIES`` per run — the sweep is
  tens of solves at most, never a Monte Carlo (spec §3.2).

Severity semantics (documented once, used by both classes): the mutation is
held for the WHOLE horizon, so ``run_contingency_sweep``'s ``delta_eue_mwh``
is the horizon's damage of full unavailability. A class-B row scales it to a
year (``full_outage_eue_mwh``: "if out the whole year") and its own
``delta_eue_mwh`` is the EXPECTED unserved energy per year,
``unavailability × full_outage_eue_mwh`` (C#14; ``delta_eue_basis``
``"expected_per_year"``). Annual criticality is then that × VoLL (LC-30:
per year, like the occurrence) — no outage-window placement problem,
because the horizon covers every hour (spec §5.4's timing-expectation
requirement, satisfied by integrating rather than sampling).
"""
from __future__ import annotations

import contextlib
import dataclasses
import logging
import math
import queue
import threading
from typing import Callable

from services.adequacy.worksheet import zero_reason

logger = logging.getLogger(__name__)

MAX_CONTINGENCIES = 20


class SweepBudgetError(ValueError):
    pass


_CAPACITY_ATTRS = (
    ("generators", "p_nom"),
    ("storage_units", "p_nom"),
    ("stores", "e_nom"),
    ("links", "p_nom"),
    ("lines", "s_nom"),
    ("transformers", "s_nom"),
)


# Every column PyPSA's topology pass writes, on whichever component carries
# it (PyPSA 1.1.2, checked against an optimize): `control` (Bus via
# `find_bus_controls`, Generator via `find_slack_bus`; StorageUnit carries the
# column too), `sub_network` (Bus and every passive branch — Line,
# Transformer) and `generator` (Bus).
_TOPOLOGY_COLS = ("control", "sub_network", "generator")


def _topology_tables(n) -> dict:
    """``{class: (static table, [topology columns it carries])}`` for every
    component except ``SubNetwork`` itself — found through PyPSA's own
    component registry, not a hard-coded list."""
    out = {}
    for c in n.components:
        if c.name == "SubNetwork":
            continue
        df = c.static
        cols = [col for col in _TOPOLOGY_COLS if col in df.columns]
        if cols:
            out[c.name] = (df, cols)
    return out


def _restore_topology(n, saved: dict, saved_index: list) -> bool:
    """The write-back half of ``preserve_bus_topology``; True when every
    saved table reads back equal."""
    before = set(saved_index)
    added = [s for s in n.sub_networks.index if s not in before]
    if added:
        n.remove("SubNetwork", added)
    tables = _topology_tables(n)
    same = True
    for cls, old in saved.items():
        df = tables.get(cls, (None, None))[0]
        if df is None:
            same = False
            continue
        cols = list(old.columns)
        # Rows cannot change inside a study (mutations are undone), but align
        # on the saved index so a surprise never becomes a crash.
        idx = old.index.intersection(df.index)
        df.loc[idx, cols] = old.loc[idx, cols]
        same = same and df[cols].equals(old)
    return same


@contextlib.contextmanager
def preserve_bus_topology(n, lock=None):
    """
    Put back what a solve's topology pass writes on the LIVE network (P22.9,
    bug 3). PyPSA's optimize post-processing runs
    ``determine_network_topology()`` when the network has no ``SubNetwork``,
    and that writes ``buses.control`` (one Slack per sub-network),
    ``buses.sub_network``, ``buses.generator``, ``generators.control`` (the
    sub-network's slack generator becomes Slack, extra ones PV) and
    ``sub_network`` on every passive branch (Line, Transformer), and adds
    ``SubNetwork`` rows. A study that solves the user's own network in place
    restored dispatch and capacities afterwards, never these — so after an
    FMEA sweep every bus in the Buses table had changed.

    On exit — every path, exceptions and the stop event included — every
    ``_TOPOLOGY_COLS`` column on every component that carries one is written
    back and every ``SubNetwork`` row that was not there before is removed. It
    must enclose the study's CLOSING re-solve too: that solve is itself an
    optimize and would re-apply the columns. A mismatch after the restore is
    logged, never raised; the study's own answer stands.

    ``lock`` (P27a, A1) is the runner's own lock, captured at request time —
    never ``PyPSAService.get_lock()`` fetched here, on the worker. When given,
    the whole write-back (every table and the ``SubNetwork`` removal) runs
    inside ``with lock:`` so a foreground request that holds the lock cannot
    interleave with it. ``None`` keeps the unlocked behaviour, for a caller
    that works on a private copy (``dtc``).
    """
    try:
        saved = {cls: df[cols].copy()
                 for cls, (df, cols) in _topology_tables(n).items()}
        saved_index = sorted(n.sub_networks.index)
    except (AttributeError, TypeError):
        # Not a PyPSA network (a test double with no component registry):
        # there is no topology to protect, and the guard must never stop the
        # study.
        yield
        return
    try:
        yield
    finally:
        try:
            with (lock if lock is not None else contextlib.nullcontext()):
                same = _restore_topology(n, saved, saved_index)
            if not (same and sorted(n.sub_networks.index) == saved_index):
                logger.warning(
                    "preserve_bus_topology: the topology columns or the "
                    "SubNetwork rows still differ after the restore")
        except Exception:                                     # noqa: BLE001
            logger.exception(
                "preserve_bus_topology: restoring the topology columns "
                "FAILED — the component tables may show solver-written "
                "values")


# Set instead of `_ic_operational` by a fixed-size run (F1, `transient=False`):
# the design is fixed but the run is a real one. The connection is pinned and
# the island rows buy nothing (as on an operational solve), but the commercial
# records commit and both UC checks run (gatekeeper, 2026-10-21, option A).
# Its value is ``{"source", "sizes"}``: what was pinned, keyed "<table>/<name>".
FIXED_DESIGN_ATTR = "_fixed_design"


def freeze_capacities(n, lock=None, *, source: str = "opt", sizes: dict | None = None,
                      transient: bool = True) -> Callable[[], None]:
    """Pin every extendable capacity to its solved size by clamping
    ``*_nom_min = *_nom_max = size`` (``*_nom_opt`` where finite, else the
    current ``*_nom``), KEEPING extendability on. NOTE: PyPSA holds
    ``*_nom_opt = 0`` (finite) before any solve, so on an unsolved network
    this pins at 0 — callers that may see one must set ``*_nom_opt`` first
    (see ``dtc._plan_is_nameplate``).

    Why bounds rather than flipping ``*_nom_extendable`` off: preflight
    rightly rejects a fixed asset with zero capacity
    (``generator_p_nom_invalid`` / ``link_p_nom_invalid``), and a
    never-built option freezes at exactly 0, which preflight also rejects as
    extendable bounds of min == max == 0 (generator_p_nom_bounds). Equal
    positive bounds now pass (an explicit forced size, IPP ticket 03), but the
    ε pin is kept deliberately, with no churn: the pin
    is ``min = size, max = size + ε`` (ε = 1e-6 MW): the LP may "build" at
    most a micro-MW above the solved size — orders of magnitude below every
    tolerance in the sweep — and the (near-)constant capital term is the
    same in the base and in every contingency, cancelling out of every
    ΔEUE. Returns an undo closure restoring both bound columns exactly.

    ``lock`` (P27a, A1): the runner's captured lock; when given, the undo
    runs inside ``with lock:``. ``None`` (a private copy) stays unlocked.

    The fixed-size run (F1) passes ``transient=False``: it sets
    ``FIXED_DESIGN_ATTR`` instead of ``_ic_operational``. Its size is
    ``sizes["<table>/<name>"]`` where given (the sizing record's vector, so
    repeated runs never drift by the +1e-6), else ``*_nom`` for
    ``source="nom"`` (the nameplate). ``*_nom_opt`` is never written here, so a
    failed solve keeps the previous sizes."""
    undo_ops: list[Callable[[], None]] = []
    pinned: dict[str, float] = {}
    try:
        for attr, nom in _CAPACITY_ATTRS:
            df = getattr(n, attr, None)
            ext_col = f"{nom}_extendable"
            min_col, max_col = f"{nom}_min", f"{nom}_max"
            if df is None or df.empty or ext_col not in df.columns:
                continue
            if min_col not in df.columns or max_col not in df.columns:
                continue
            mask = df[ext_col].astype(bool)
            if not mask.any():
                continue
            idx = df.index[mask]
            orig_min = df.loc[idx, min_col].copy()
            orig_max = df.loc[idx, max_col].copy()

            # Re-fetch the frame at undo time: run_simulation's transient
            # add/remove (VOLL slacks, vintages) can REPLACE the component
            # DataFrame, so a captured reference goes stale and the restore
            # would write into a dead object.
            def _undo(n=n, attr=attr, min_col=min_col, max_col=max_col,
                      orig_min=orig_min, orig_max=orig_max):
                live = getattr(n, attr)
                keep = [i for i in orig_min.index if i in live.index]
                live.loc[keep, min_col] = orig_min.loc[keep]
                live.loc[keep, max_col] = orig_max.loc[keep]

            undo_ops.append(_undo)
            size = df.loc[idx, nom].astype(float)
            opt_col = f"{nom}_opt"
            if source == "opt" and opt_col in df.columns:
                opt = df.loc[idx, opt_col].astype(float)
                good = opt.notna() & opt.map(math.isfinite)
                size[good] = opt[good]
            if sizes is not None:
                for name in idx:
                    key = f"{attr}/{name}"
                    if sizes.get(key) is not None:
                        size[name] = float(sizes[key])
            size = size.fillna(0.0).clip(lower=0.0)
            pinned.update({f"{attr}/{name}": float(v) for name, v in size.items()})
            df.loc[idx, min_col] = size
            df.loc[idx, max_col] = size + 1e-6
    except BaseException:
        # A raise part-way leaves no clamp behind on the (possibly live) network.
        for op in reversed(undo_ops):
            op()
        raise

    # Edge Investment Case: tell the commercial layer this is an OPERATIONAL
    # solve, so a connection agreement pins the designed connection instead of
    # re-sizing it per contingency (WP1.4 review round 2 #1). Set LAST, once
    # the pins are in place, so a raise above can never leave it behind.
    flag = "_ic_operational" if transient else FIXED_DESIGN_ATTR
    setattr(n, flag, True if transient else {"source": source, "sizes": pinned})

    def _clear_operational(n=n):
        if hasattr(n, flag):
            delattr(n, flag)

    undo_ops.append(_clear_operational)

    def undo_all() -> None:
        with (lock if lock is not None else contextlib.nullcontext()):
            for op in reversed(undo_ops):
                op()

    return undo_all


def _electrical_eue_mwh(capture: dict | None, n) -> float:
    """Weighted electrical unserved energy from a solve's capture — the
    class-scope quantity severity is measured in (spec §4.3)."""
    if not capture:
        return 0.0
    bp = capture.get("lost_load_bus_period_mwh")
    if bp is None or getattr(bp, "empty", True):
        return 0.0
    from services.adequacy.metrics import electrical_columns
    cols = electrical_columns(n, list(bp.columns))
    return float(bp[cols].to_numpy().sum()) if cols else 0.0


# Positive conversion identity (aligned with redundancy._CONVERSION_*). Bare
# AC/electricity is never conversion — those are transport / import Links.
_CONVERSION_ROLES = frozenset({
    "eh_conversion", "conversion", "electrolyser", "fuel_cell",
})
_CONVERSION_CARRIERS = frozenset({"H2", "heat", "methanol", "ammonia"})


def link_in_electricity_metric_scope(n, name: str) -> bool:
    """True iff this Link is electricity *transport* for Class-B severity.

    Spec §4.3: the FMEA metric is electricity-only. Outaging a conversion /
    P2X Link (electrical ↔ non-electrical, or a known conversion role /
    carrier) can *reduce* electrical demand — those rows must be flagged
    ``in_metric_scope=False`` with zeroed severity, never ranked as
    beneficial criticality.
    """
    from services.solver_service import _canonical_load_carrier_key

    links = getattr(n, "links", None)
    if links is None or name not in links.index:
        return False
    if "eh_role" in links.columns:
        role = str(links.at[name, "eh_role"] or "").strip().lower()
        if role in _CONVERSION_ROLES:
            return False
    if "carrier" in links.columns:
        carrier = str(links.at[name, "carrier"] or "").strip()
        if carrier in _CONVERSION_CARRIERS:
            return False

    buses = getattr(n, "buses", None)
    if buses is None or buses.empty or "carrier" not in buses.columns:
        return True
    keys: list[str] = []
    for col in ("bus0", "bus1"):
        if col not in links.columns:
            continue
        bus = links.at[name, col]
        if bus is None or (isinstance(bus, float) and math.isnan(bus)):
            continue
        bus = str(bus)
        if bus not in buses.index:
            continue
        keys.append(_canonical_load_carrier_key(buses.at[bus, "carrier"]))
    if len(keys) >= 2:
        electrical = [k == "electrical" for k in keys]
        # Mixed electrical / non-electrical endpoints ⇒ conversion / P2X.
        if any(electrical) and not all(electrical):
            return False
    return True


def _solve_once(cfg, n, lock, log_queue, sink: dict) -> None:
    from services.solver_service import run_simulation

    status, condition = run_simulation(
        cfg, n, lock, threading.Event(),
        log_queue if log_queue is not None else queue.SimpleQueue(),
        state_update=lambda **kw: sink.update(kw),
    )
    sink["_status"] = status
    sink["_condition"] = condition


# The solver words that mean the foreground really is the user's plan again.
#
# It is the CONDITION that has to be read, never the status. `run_simulation`
# returns linopy's `(SolverStatus, TerminationCondition)`, and `SolverStatus.ok`
# covers `time_limit`, `iteration_limit`, `terminated_by_limit`, `suboptimal`
# and `imprecise` as well as `optimal` — a re-solve that hit a MIP time limit
# reports `ok` and leaves a dispatch that is NOT the user's plan. In the other
# direction a genuinely infeasible re-solve reports status `warning` with the
# word `infeasible` in the condition, so a caller reading the status alone
# cannot even name what went wrong. The frontier's own point loop has always
# read `_condition or _status` for exactly this reason.
#
# `ok` is here because a `mode="pf"` run legitimately reports `("ok", "ok")`,
# and `lopf+ac_pf_ok` because a successful stage-2 AC power flow rewrites the
# condition. A compound like `optimal; ac_pf_failed: …` starts with a clean
# word and counts as restored: the LP dispatch — which is what the foreground
# results are — did come back; the AC PF that failed afterwards is a separate
# condition already reported on its own surface.
#
# This lives in ONE place because the two studies and two panels each used to
# decide it for themselves, which is how the `ok`-means-optimal reading got
# into three of them at once (shipped-code review of 12e, finding S1).
_RESTORE_CLEAN_PREFIXES = ("optimal", "ok", "lopf+ac_pf_ok")


def restore_is_clean(word) -> bool:
    """Whether a closing re-solve's reported word means the plan is back."""
    if word is None:
        return False
    return str(word).startswith(_RESTORE_CLEAN_PREFIXES)


def _restore_base_guarded(network, lock, cfg, log_queue, final_state_update):
    """The closing base re-solve: ``(restored, word)``.

    ``restored`` means THE PLAN IS BACK — the re-solve ran AND its condition
    is one the fleet can be read against (`restore_is_clean`). It does not
    mean "it did not raise": a re-solve that comes back `infeasible`, or one
    that stopped at a MIP time limit, raises nothing and restores nothing, and
    the one thing the caller must not be told is that the foreground is the
    user's plan when it demonstrably is not.

    A restore that raises is REPORTED, not propagated — the sweep's rows are
    still a valid answer.
    """
    from services.solver_service import run_simulation

    final_sink: dict = {}
    try:
        status, condition = run_simulation(
            cfg, network, lock, threading.Event(),
            log_queue if log_queue is not None else queue.SimpleQueue(),
            state_update=final_state_update or (lambda **kw: final_sink.update(kw)),
        )
    except Exception as exc:                                  # noqa: BLE001
        logger.exception(
            "contingency sweep: the closing base re-solve FAILED — the network "
            "is left on the last contingency and the foreground results do not "
            "describe the user's own config")
        return False, f"raised: {exc}"
    word = str(condition or status)
    if not restore_is_clean(word):
        logger.warning(
            "contingency sweep: the closing base re-solve returned %r — it ran "
            "but did not restore the user's plan", word)
    return restore_is_clean(word), word


def run_contingency_sweep(network, lock, cfg, contingencies: list[dict], *,
                          log_queue=None,
                          final_state_update=None, stop_event=None,
                          restore_base: bool = True) -> dict:
    """
    ``contingencies``: ``[{id, mutate(n) -> undo(), meta}, ...]``. Returns
    ``{"base": {eue_mwh, status}, "contingencies": {id: {delta_eue_mwh,
    eue_mwh, status, meta}}}``. Contingencies whose re-solve does not come
    back optimal are reported with ``status`` — an infeasible contingency is
    a DISTINCT outcome (a starved transit bus has no slack, spec §6.3),
    never silently a zero.

    ``restore_base=False`` skips the closing re-solve — ONLY for a caller
    that passes a disposable private copy (Energy Hub study, plan P12 / Q4).
    Every HTTP route keeps the default (pinned by a test).
    """
    if len(contingencies) > MAX_CONTINGENCIES:
        raise SweepBudgetError(
            f"{len(contingencies)} contingencies exceed the sweep budget of "
            f"{MAX_CONTINGENCIES} — group assets or run in batches"
        )
    if float(getattr(cfg, "voll", 0.0) or 0.0) <= 0:
        raise ValueError(
            "the contingency sweep requires VOLL > 0 — without slack "
            "generators, severity is an infeasibility, not a number"
        )
    # Strip the reliability target AND the firm-capacity standard inside the
    # sweep; keep everything else. Same rationale for both: a binding standard
    # would make every severity read as the standard rather than as the
    # outage's own damage. The margin is the sharper case — `freeze_capacities`
    # pins bounds while KEEPING `p_nom_extendable=True`, so the nominal
    # variable still exists and stays pinned: any contingency that removes
    # derated capacity violates a surviving margin, the re-solve goes
    # infeasible, and the WHOLE sweep fails on the base solve.
    sweep_cfg = dataclasses.replace(
        cfg, ens_cap_permyriad=None, ens_zone_cap_multiple=None,
        reserve_margin=None)

    # P22.9 bug 3: OUTERMOST, around the closing re-solve as well — that
    # solve is an optimize too, so a restore inside the `unfreeze` finally
    # would run before it and the columns would come straight back.
    with preserve_bus_topology(network, lock):
        unfreeze = freeze_capacities(network, lock)
        results: dict = {"base": {}, "contingencies": {}, "aborted": False,
                         "base_restored": False}
        try:
            base_sink: dict = {}
            _solve_once(sweep_cfg, network, lock, log_queue, base_sink)
            if base_sink.get("_status") not in ("ok", "optimal"):
                raise RuntimeError(
                    f"base operational solve failed: {base_sink.get('_condition')}")
            base_eue = _electrical_eue_mwh(base_sink.get("last_lost_load"), network)
            results["base"] = {"eue_mwh": base_eue,
                               "status": base_sink.get("_status")}
            # Edge Investment Case: the operational pin disclosed a design that was
            # not solved with the current connection agreement — surface it
            # (WP1.4 round 4 condition 2).
            _conn_facts = ((base_sink.get("last_commercial_terms") or {})
                           .get("connection") or {})
            if _conn_facts.get("operational_design_mismatch"):
                results["base"]["commercial_flags"] = ["operational_design_mismatch"]
            for c in contingencies:
                # Phase 12e: checked BETWEEN contingencies and acted on with a
                # `break`, never an exception — the closing re-solve below sits
                # outside the `finally`, so an exception here would skip the
                # restore and leave the network on the last contingency.
                if stop_event is not None and stop_event.is_set():
                    results["aborted"] = True
                    break
                undo = c["mutate"](network)
                sink: dict = {}
                # Tell the solver not to re-broadcast `_user_ts` over this
                # mutation. Every contingency here works by rewriting the same
                # `_t` tables that reapply restores, and the solve runs on the
                # FOREGROUND network, so without this marker the uploaded
                # profiles were reinstated before the LP was built: the
                # contingency solved an unmutated network and reported a ΔEUE of
                # zero. Set per-contingency and cleared in the same `finally` as
                # the undo, so a mutation and its suppression can never outlive
                # each other — and so the base and closing solves, which must see
                # the real uploaded profiles, still get the reapply.
                network._adequacy_transient_profiles = True
                try:
                    _solve_once(sweep_cfg, network, lock, log_queue, sink)
                finally:
                    try:
                        del network._adequacy_transient_profiles
                    except AttributeError:
                        pass
                    undo()
                status = sink.get("_status")
                eue = _electrical_eue_mwh(sink.get("last_lost_load"), network)
                results["contingencies"][c["id"]] = {
                    "status": status,
                    "eue_mwh": eue if status in ("ok", "optimal") else None,
                    "delta_eue_mwh": (max(eue - base_eue, 0.0)
                                      if status in ("ok", "optimal") else None),
                    "meta": c.get("meta", {}),
                }
        finally:
            unfreeze()
        # Closing UNFROZEN base re-solve with the user's ORIGINAL config: leaves
        # dispatch (and, if the caller wires the real state sink, the foreground
        # results) exactly as the user's own solve would.
        #
        # Phase 12e: GUARDED, like the frontier's `_restore_base` — which since
        # the shipped-code review's finding 13 also returns `(ok, status)`, so the
        # two studies now report their closing re-solve in the same shape.
        # Unguarded, a
        # restore that raises destroyed `results` entirely — including the partial
        # rows an abort exists to keep — and surfaced as an opaque `failed`.
        # `base_restored` records whether the re-solve RAN, and carries its solver
        # status: `True` never meant "the plan is back", only "it did not raise".
        if restore_base:
            results["base_restored"], results["base_restore_status"] = (
                _restore_base_guarded(network, lock, cfg, log_queue,
                                      final_state_update))
        else:
            results["base_restored"] = None
            results["base_restore_status"] = "skipped_private_copy"
    return results


# ── class B: link forced outages ──────────────────────────────────────────

MAX_CLASS_B_LINKS = 20

#: A link of at most this size (MW) is not built: solver rounding, or the
#: 1e-6 MW ``freeze_capacities`` leaves above a size of 0.
UNBUILT_LINK_MW = 1e-5

LEFT_OUT_INACTIVE = "not active in any period"
LEFT_OUT_NOT_BUILT = "no capacity in this plan (none built, or not solved yet)"
LEFT_OUT_NO_CAPACITY = "no capacity entered"

#: Stamped on every record that holds class-B rows (``CLASS_B_RULE_KEY``). A
#: record without it was swept on ``p_nom`` (before coherence issue 15); one
#: with ``CLASS_B_RULE_SIZE`` took the Links of one connection out one at a
#: time (before OUTAGE-DATA-4).
CLASS_B_RULE_KEY = "class_b_rule"
CLASS_B_RULE_SIZE = "solved_size"
CLASS_B_RULE = "one_connection"


def class_b_contingencies(n) -> list[dict]:
    """The class-B contingencies of ``n`` (see ``class_b_scan``); a Link
    whose outage-rate basis is refused builds none."""
    return class_b_scan(n)[0]


def basis_refused_entry(name, row) -> dict:
    """LG-13c: a Link the class-B sweep does not evaluate because
    ``occurrence.basis_refusal`` refuses its resolved ``row``'s basis, named
    with the occurrence module's reason — never as "no outage data"."""
    from services.adequacy.occurrence import refused_basis_reason

    return {"name": str(name), "basis": str(row["basis"]),
            "reason": refused_basis_reason(name, row["basis"])}


def _close_links(nn, names):
    """Force every Link of ``names`` out, static bounds and series alike;
    returns the undo. An error part-way undoes what was done, then raises."""
    static = {x: (float(nn.links.at[x, "p_max_pu"]), float(nn.links.at[x, "p_min_pu"]))
              for x in names}
    # Both time-series bounds — parity with DtC islanding / off_grid
    # apply (P2 residual). Closing only p_max_pu leaves reverse flow
    # on a bidirectional links_t.p_min_pu series.
    series: dict[tuple[str, str], object] = {}
    for x in names:
        for attr in ("p_max_pu", "p_min_pu"):
            t = getattr(getattr(nn, "links_t", None), attr, None)
            if t is not None and x in getattr(t, "columns", []):
                series[attr, x] = t[x].copy()

    def undo():
        live = nn.links
        for x, (orig_max, orig_min) in static.items():
            if x in live.index:
                live.at[x, "p_max_pu"] = orig_max
                live.at[x, "p_min_pu"] = orig_min
        for (attr, x), values in series.items():
            lt = getattr(getattr(nn, "links_t", None), attr, None)
            if lt is not None and x in getattr(lt, "columns", []):
                lt[x] = values

    try:
        for x in names:
            nn.links.at[x, "p_max_pu"] = 0.0
            nn.links.at[x, "p_min_pu"] = 0.0
        for attr, x in series:
            getattr(nn.links_t, attr)[x] = 0.0
    except BaseException:
        undo()
        raise
    return undo


def _links_with_outage_data(n):
    """``(name, outage row, reason)`` per Link with resolvable occurrence data
    (asset value or carrier default): ``reason`` is why class B leaves it out,
    None for a link in service. Activity is read before the size, the solved
    one (``copt.solved_capacity``), in any investment period."""
    from services.adequacy.activity import ActivityContext, period_blocks
    from services.adequacy.copt import _is_extendable, solved_capacity
    from services.adequacy.occurrence import resolve_outage_params

    links = getattr(n, "links", None)
    if links is None or links.empty:
        return
    params = resolve_outage_params(n, "links")
    activity = ActivityContext(n, "links", period_blocks(n.snapshots))
    for name in links.index:
        if params.at[name, "source"] == "missing":
            continue
        row = links.loc[name]
        reason = None
        if not any(activity.is_active(name, P) for P in activity.labels):
            reason = LEFT_OUT_INACTIVE
        elif solved_capacity(row) <= UNBUILT_LINK_MW:
            reason = (LEFT_OUT_NOT_BUILT if _is_extendable(row)
                      else LEFT_OUT_NO_CAPACITY)
        yield name, params.loc[name], reason


def class_b_left_out(n) -> list[dict]:
    """The Links with outage data that ``class_b_scan`` leaves out because
    they are not in service, ``{name, reason}`` each (coherence issue 15)."""
    return [{"name": str(name), "reason": reason}
            for name, _row, reason in _links_with_outage_data(n)
            if reason is not None]


def class_b_unsized(n) -> int:
    """How many links ``class_b_scan`` would add if a solve built them: not
    built in this plan, on an outage basis the sweep takes."""
    from services.adequacy.occurrence import basis_refusal

    return sum(reason == LEFT_OUT_NOT_BUILT and basis_refusal(row) is None
               for _name, row, reason in _links_with_outage_data(n))


def left_out_text(entries) -> str:
    """The sentence naming the first five ``class_b_left_out`` entries."""
    items = [f"“{e['name']}”, {e['reason']}" for e in entries[:5]]
    if len(entries) > 5:
        items.append(f"and {len(entries) - 5} more")
    return f"Left out: {' · '.join(items)}."


NO_LINK_RANKED = "No link outage was ranked."


def not_swept_text(refused, left_out) -> str:
    """One sentence per kind of Link the sweep did not evaluate; empty when
    there is none."""
    from services.adequacy.occurrence import refused_list_text

    return " ".join(([f"{refused_list_text(refused)}."] if refused else [])
                    + ([left_out_text(left_out)] if left_out else []))


def class_b_rule_moved(n, rule=None) -> bool:
    """Whether a sweep made under ``rule`` (None: before the stamp) could rank
    other links on ``n`` than ``CLASS_B_RULE``: one with outage data belongs to
    a connection of several Links; or, before ``CLASS_B_RULE_SIZE``, is sized
    by a solve, or was swept although it is active in no period."""
    from services.adequacy.connection import connections
    from services.adequacy.copt import _is_extendable

    joined, _notes = connections(n)
    if any(str(name) in joined for name, _row, reason in _links_with_outage_data(n)
           if reason is None):
        return True
    if rule == CLASS_B_RULE_SIZE:
        return False
    return any(reason == LEFT_OUT_INACTIVE or _is_extendable(n.links.loc[name])
               for name, _row, reason in _links_with_outage_data(n))


def class_b_scan(n) -> tuple[list[dict], list[dict]]:
    """
    One contingency per Link with resolvable occurrence data (asset value or
    carrier default) that is active and has a solved size
    (``class_b_left_out`` names the others). Lines/Transformers stay with the
    already-shipped SCLOPF machinery (spec §6.2) — this driver covers the
    gap SCLOPF leaves: HVDC / power-to-X links.

    Outage representation: p_max_pu AND p_min_pu forced to 0, static and
    time-varying alike, capacity intact — preflight rightly rejects a fixed
    link with p_nom = 0, and a bidirectional link needs its negative bound
    zeroed too. The mutation's undo re-fetches frames (see freeze note).

    LG-13c (GK A (63) C1): a Link whose resolved basis is refused
    (``occurrence.basis_refusal``) builds no contingency, is not counted
    toward ``MAX_CLASS_B_LINKS`` and is never solved; it is returned on the
    second list, ``basis_refused_entry`` each.

    The Links of one connection (``connection.connections``) go out together,
    as one contingency under the first of them with usable data, the import
    Link before the others. When their data differ there is one per data set,
    and each says that it is the same connection.
    """
    from services.adequacy.connection import connections, row_fields
    from services.adequacy.occurrence import basis_refusal

    out: list[dict] = []
    refused: list[dict] = []
    joined, notes = connections(n)
    listed = [(name, row, left_out) for name, row, left_out in _links_with_outage_data(n)]
    usable = {str(name): row for name, row, left_out in listed
              if left_out is None and basis_refusal(row) is None}

    def same_data(a, b) -> bool:
        # Two missing repair times are the same; NaN != NaN would say otherwise.
        return all(a[c] == b[c] or (a[c] != a[c] and b[c] != b[c])
                   for c in ("rate", "basis", "mttr_hours"))

    for name, row, left_out in listed:
        if left_out is not None:
            continue
        if basis_refusal(row) is not None:
            refused.append(basis_refused_entry(name, row))
            continue
        connection = joined.get(str(name))
        rows = [x for x in connection.links if x in usable] if connection else []
        first = next((x for x in rows if same_data(usable[x], row)), str(name))
        if first != str(name):
            continue  # that Link's row covers this one
        differ = any(not same_data(usable[x], row) for x in rows)

        def mutate(nn, names=connection.links if connection else (name,)):
            return _close_links(nn, names)

        out.append({
            "id": f"link:{name}:forced_outage",
            "mutate": mutate,
            "meta": {
                "name": str(name),
                "q": float(row["rate"]),
                "basis": str(row["basis"]),
                "mttr_hours": float(row["mttr_hours"]),
                "in_metric_scope": link_in_electricity_metric_scope(n, name),
                **row_fields(str(name), connection, notes.get(str(name)), data_differ=differ),
            },
        })
    # A connection with a row per outage data set counts once.
    failures = len({tuple(c["meta"].get("connection", {}).get("links") or [c["id"]]) for c in out})
    if failures > MAX_CLASS_B_LINKS:
        raise SweepBudgetError(
            f"{failures} occurrence-bearing links exceed the class-B budget "
            f"of {MAX_CLASS_B_LINKS} — clear outage data on minor links or "
            "run per region"
        )
    return out, refused


def _process_loss_rows(network, rows, *, restored) -> None:
    """Grid-to-process ticket 08b: each solved row's lost production per year (`process_loss.expected_outage_loss`,
    a feed-forward on the base dispatch: the units the outage cuts off, priced at the lost-production value), only on
    a network with process units. Without the base dispatch (not restored) it is not established, never 0."""
    from services.adequacy.process_loss import expected_outage_loss
    from services.solver.process_uc import process_mask

    links = getattr(network, "links", None)
    if links is None or links.empty or not process_mask(links).any():
        return
    for row in rows:
        if row["failure_mode"] is None:
            continue
        if restored is False:
            row["process_loss"] = {"status": "not_established", "reason": "base_not_restored"}
            continue
        meta = row["meta"]
        row["process_loss"] = {"status": "ok", **expected_outage_loss(
            network, meta.get("connection", {}).get("links") or meta["name"],
            meta["mttr_hours"], meta["q"])}


def run_class_b_sweep(network, lock, cfg, *, log_queue=None,
                      final_state_update=None,
                      stop_event=None,
                      restore_base: bool = True) -> tuple[list[dict], dict]:
    """
    Class-B rows: sweep every eligible link outage and price it first-order
    (see the module docstring's severity semantics):

        full_outage_eue_mwh = ΔEUE_full-horizon / horizon_years
        delta_eue_mwh    = q × full_outage_eue_mwh   (expected, per year)
        criticality €/yr = delta_eue_mwh × VoLL
        occurrence /yr   = 8760·q / MTTR   (cycle frequency, occurrence.py)
        severity €       = criticality / occurrence   (f×S by construction)

    A contingency whose re-solve is not optimal is returned with its status
    and NO failure_mode — a distinct outcome, not a zero.
    """
    contingencies, refused = class_b_scan(network)
    # LG-13c: the Links refused by basis ride out on the second return, the
    # key only when there is one (GK A (38): master's bytes otherwise).
    named = {"basis_refused": refused} if refused else {}
    # Read before the sweep's own solves, like the scan.
    if left_out := class_b_left_out(network):
        named["left_out"] = left_out
    if not contingencies:
        # The 2-tuple on EVERY path. This early return kept the bare list when
        # the rest of the function moved to `(rows, restore)`, and the caller
        # unpacks — so a network with no eligible link (a network with no
        # Links at all, the common case) raised "not enough values to unpack"
        # inside the worker, which reported `failed` with no rows and skipped
        # class C entirely. Nothing ran here, so nothing was restored: the
        # network is untouched and the flags say so rather than claiming a
        # re-solve that never happened.
        return [], {"base_restored": None, "base_restore_status": None,
                    "aborted": False, **named}
    voll = float(getattr(cfg, "voll", 0.0) or 0.0)
    from services.adequacy.metrics import (
        criticality_scale,
        delta_eue_basis,
        horizon_years,
    )
    nyears = horizon_years(network)
    scale, basis = criticality_scale(nyears)
    eue_basis = delta_eue_basis(nyears, annualised=basis == "annualised")
    swept = run_contingency_sweep(
        network, lock, cfg, contingencies, stop_event=stop_event,
        log_queue=log_queue, final_state_update=final_state_update,
        restore_base=restore_base)
    rows: list[dict] = []
    for c in contingencies:
        # Phase 12e: an ABORTED sweep carries only the contingencies it got
        # to. Skipping the rest keeps the partial rows the abort exists to
        # preserve; indexing them raised `KeyError`, surfaced as an opaque
        # `failed`, and lost everything.
        res = swept["contingencies"].get(c["id"])
        if res is None:
            continue
        meta = c["meta"]
        if res["status"] not in ("ok", "optimal"):
            rows.append({"id": c["id"], "status": res["status"],
                         "delta_eue_mwh": None, "failure_mode": None,
                         "meta": meta})
            continue
        # C#14: the hold covers the whole horizon, so the raw figure is
        # "out for the whole horizon". The row's ΔEUE is the EXPECTED energy
        # per year, q × held ÷ horizon_years (frequency × MTTR × lost MW);
        # the held figure stays, scaled to a year, as `full_outage_eue_mwh`.
        held = float(res["delta_eue_mwh"] or 0.0)
        full = held * scale
        q = meta["q"]
        delta = q * full
        in_scope = bool(meta.get("in_metric_scope", True))
        # Spec §4.3: out-of-scope conversion / P2X rows keep a non-negative
        # zero criticality — never a "break the electrolyser" ranking.
        if in_scope:
            # Master's expression, factor for factor (GK A (50), F14-1): the
            # same number as delta × VoLL, without a last-bit drift that
            # could flip a criticality tie.
            crit = q * held * voll * scale
            occ = (8760.0 * q / meta["mttr_hours"]
                   if meta["mttr_hours"] and math.isfinite(meta["mttr_hours"])
                   and meta["mttr_hours"] > 0 else 0.0)
            severity = (crit / occ) if occ > 0 else 0.0
        else:
            crit = 0.0
            occ = (8760.0 * q / meta["mttr_hours"]
                   if meta["mttr_hours"] and math.isfinite(meta["mttr_hours"])
                   and meta["mttr_hours"] > 0 else 0.0)
            severity = 0.0
        rows.append({
            "id": c["id"],
            "status": res["status"],
            "delta_eue_mwh": delta,
            "full_outage_eue_mwh": full,
            "failure_mode": {
                "mode_id": c["id"],
                "component_class": "Link",
                "name": meta["name"],
                "failure_class": "B",
                "occurrence_per_year": occ,
                "occurrence_basis": meta["basis"],
                "severity_eur": severity,
                "criticality_eur_per_year": crit,
                "criticality_basis": basis,
                "delta_eue_basis": eue_basis,
                "full_outage_eue_mwh": full,
                "horizon_years": nyears,
                "in_metric_scope": in_scope,
                "engine": "lp_proxy",
                "fidelity": "deterministic_scenario",
                # P29 (B3): why a €0 row is €0 — additive.
                "zero_reason": zero_reason(
                    severity_eur=severity, delta_eue_mwh=delta,
                    occurrence_per_year=occ, in_metric_scope=in_scope,
                    voll=voll),
                # OUTAGE-DATA-4: only on a connection metered by two Links.
                **{k: meta[k] for k in ("connection", "connection_notes") if k in meta},
            },
            "meta": meta,
        })
    _process_loss_rows(network, rows, restored=swept.get("base_restored"))
    rows.sort(key=lambda r: (r["delta_eue_mwh"] or 0.0), reverse=True)
    # Phase 12e (shipped-code review, finding 1): the restore's outcome rides
    # OUT of the engine. It was computed and dropped here, so a sweep whose
    # closing re-solve failed reported `done` with rows and no error, while
    # the network sat on the last contingency — strictly less visible than
    # before the guard existed, when the exception at least reached the
    # record as `failed`. The caller puts it on the wire.
    return rows, {"base_restored": swept.get("base_restored"),
                  "base_restore_status": swept.get("base_restore_status"),
                  "aborted": bool(swept.get("aborted")), **named}
