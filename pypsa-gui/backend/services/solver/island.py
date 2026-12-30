"""
Island ride-through, fuel and bridge reserve (I2a), the instant of
islanding (I2b), and linearised UC and the variants (I2c) in the hub LP
(campus island plan 2026-10-07), as an ``extra_functionality`` wrapper
composed like ``services/solver/adequacy.py``.

The study requirements come from the project's island sidecar
(``island_config.json``, schema ``gridspine/schema/island.py``). The rows are
**opt-in** (owner Q5): ``SolverConfig.island_constraints``. Off, the wrapper
hands back the callback it was given, so the LP is untouched.

Per investment period P, over that period's snapshots (T of them, each Δ
hours long; Δ comes from the snapshot index, never from
``snapshot_weightings``, which is 52.14 on the hub templates):

**(a) Sustained ride-through.** RT is ``ride_through_storage``, L_c the
critical load, k ``genset_redundancy_n``, U_max the largest genset rating
(a fixed unit's p_nom, an extendable one's ``unit_mw``):

    G(τ)  = Σ_g avail_g(τ)·p_nom_g − k·U_max
    d(τ) ≥ L_c(τ) − G(τ),   d(τ) ≥ 0,   d(τ) ≤ Σ_{s∈RT} p_nom_s
    Σ_{s∈RT} η_dis,s·e_s(t−1) ≥ Σ_{τ=t}^{t+D−1} d(τ)·Δ + B(t)   for every t

e(t−1) is the state of charge at the end of the hour before the start, so
the reserve is what the site holds when the outage begins. Windows follow
the storage's own setting: cyclic wraps to the period's first snapshot;
non-cyclic stops at the period end, which is flagged. e(t−1) follows PyPSA's
own SoC linkage, unit by unit: within the period when
``cyclic_state_of_charge_per_period`` / ``state_of_charge_initial_per_period``
say so, otherwise carried across periods (PyPSA's default), and
``state_of_charge_initial`` only where PyPSA starts from it. Each period
counts only the gensets, storage and UPSs active in it (build year and
lifetime), as the reserve margin does.

**(b) Bridge reserve (Q1).** For every UPS u and every t:
η_dis,u·e_u(t−1) ≥ P_it,u(t)·bridge_s/3600. Under ``seamless`` the
grid-forming storage also holds B(t) = ΔP⁺(t)·(start_s + sync_s)/3600, the
energy until the slowest genset has joined. B enters (a)'s row for storage
in both RT and the GFM set, so one MWh is not counted twice; otherwise it is
its own row. Each fixed grid-forming battery also holds its own share of
B(t) above its floor (``Island-gfm-bridge-<s>``, SH 40): its droop split
K_s/ΣK_fixed over the fixed ones; an extendable one has the aggregate rows
only (``_gfm_shares``; the facts' ``gfm_bridge_share`` names each). ΔP⁺ is I2b's step below, as a linear expression, unless a
caller passes ``delta_p_plus``. B carries max(ΔP⁺, 0) through a variable
b ≥ ΔP⁺, b ≥ 0 in the same row. The UPS bridge applies when islanding is
unplanned (``seamless`` or ``ups_bridged``), not to a ``planned`` transfer.

**(c) Fuel (Q1).** Where a genset is a Link fed from a bus with Stores:
Σ e_nom ≥ L_c,peak·fuel_autonomy_h/η_genset (the draw at the critical peak,
conservative). Gensets that are Generators have no fuel bus: "not checked".

**The instant of islanding (I2b).** The PCC import, site side, is
p_imp = η·p0 over the Links tagged ``eh_role=grid_import`` less p0 over
those tagged ``grid_export``; ``seamless`` without a tagged import Link is
refused. "Late" UPSs transfer and walk in no earlier than the slowest genset
joins (``walk_in_s`` ≥ ``start_s + sync_s``):

    ΔP⁺(t) = p_imp − Σ_late X_u,   0 ≤ X_u ≤ L_it,u,  X_u ≤ p_nom_u
    ΔP⁻(t) = −p_imp + Σ_transferring L_it,u     (at 0⁺; owner, 2026-10-13)
    ΔP⁻_j(t) = −p_imp + Σ_late L_it,u           (once the gensets have joined)

X_u enters only rows a larger X loosens, so it settles at min(L_it, p_nom_u).
By scenario (the plan's matrix): every scenario gets the steady-island GFM
MVA row (GFM s_nom plus every genset's) and the spinning minimum load
p_g ≥ p_min_pu·p_nom_g. ``seamless`` adds upward headroom (GFM storage plus
spinning gensets, each at min(its headroom, its load step) ≥ ΔP⁺),
downward power (GFM p_s + p_nom ≥ ΔP⁻), SoC room
(GFM max_hours·p_nom − e(t−1) ≥ ΔP⁻·t_curt/3600, t_curt from the ``gfl_fw``
units; none, and the exporting hours are reported by
``not_islandable_hours`` instead), the GFM MVA at 0⁺ (GFM plus spinning
gensets), RoCoF 2M ≥ f0·ΔP/RoCoF_max on both steps, and the quasi-steady
state ΣK·Δf_qss ≥ ΔP⁺, ΔP⁻_j. ``ups_bridged`` adds the pickup row
Σ ls·p_nom − k·max(ls·U) ≥ max block, RoCoF on the largest block from the
gensets' inertia at N+k, and ΣK on that block. M sums H·s_nom over spinning
gensets, H_v·s_nom over VSMs and τ_f·p_nom/(2R) over droop GFMs; ΣK sums
p_nom/(R·f0) over GFMs and droop gensets, less the k largest genset units'.
RoCoF reads the ``transition`` limits and the qss band the
``steady_island`` ones; f0 is the campus's nominal frequency (``f_hz``,
50 Hz when the project states none). A row with no variable that fails is a
refusal naming it, not an infeasible LP.

**The seamless island's own events (Guided smoke 2026-10-16).** I6 judges
more than the islanding step (E1): E2, the largest load step; E3, a unit
trip; E5, the PV lost (gridspine ``frequency.campus_frequency_study``). A
plan sized for E1 alone then fails the check whenever one of them is larger
(the staged microgrid: a charging battery's trip with the other one already
at its charge limit). ``seamless`` therefore adds, on (b↑)/(b↓)'s own
headroom (``_event_rows``):

    up ≥ max(pickup_blocks), else the hour's largest draw      Island-e2-up(-<s>)
         (a load, or a GFM battery charging)
    up without u ≥ p_u, for each source u                       Island-n1-up-<u>
    down without s ≥ −p_s, for each GFM storage s               Island-n1-down-<s>
    up ≥ Σ p_pv                                                 Island-e5-up

A trip that leaves no grid-forming unit gets no row (no dispatch survives
it; facts ``n1_no_former``); a PV unit's own trip is implied by E5's row, and
a unit that cannot run (p_nom 0, not extendable) cannot trip. In these rows a
genset is credited at min(its (b↑) share, its load step,
load_step_max_pct·P_n: gridspine frequency.py:632, ``step_mw``), what it
gives inside I6's window; its ramp after the step is not credited
(conservative). E1's own up row (Island-headroom-up) credits a genset the
same way, so a spinning genset counts the same at the islanding step as in
the event rows.

**Ledgered:** PV is left out (conservative); the site is a copperplate (the
hub's one-way site transformer is not seen here; I4 catches it at the island
hours); U_max over-subtracts when an extendable genset is not built
(conservative); the occurrence derating is not applied, since N+k covers
outages. I2b: only ``spinning`` gensets are online at 0⁺, whatever they
dispatch (linearised UC is I2c); isochronous gensets add no droop gain
(conservative); the instantaneous RoCoF at 0⁺ is stricter than I6's window.

**Linearised UC (I2c, Q7).** With the sidecar's ``linearised_uc`` on, the
fixed-size gensets are committed for the solve (``linearised_uc``: PyPSA's
``linearized_unit_commitment``, u_g(t) continuous in [0, 1], and the
sidecar's ``p_min_pu``), and u_g·p_nom_g replaces the ``spinning`` flag in
the 0⁺ rows: headroom u·p_max_pu·η·p_nom − η·p, the GFM MVA and the RoCoF
inertia. PyPSA's own p ≥ u·p_min_pu·p_nom is their minimum load. An
extendable genset is not committed (big-M, so u·p_nom is bilinear) and
keeps ``spinning``; the facts say so. u may be fractional: "linearised".

**The variants (I2c, Q3).** ``island_study`` solves copies of the network
without the rows and once per scenario, and reports the cost of island
capability, the cost of seamless islanding and the binding rows' duals.

**Fixed sizes hold the rows where they can** (owner, 2026-12-29,
FIXED-RESERVES-1; it replaces the choice of 2026-10-12 for the project's own
solve). When nothing the rows can size (a genset, a ride-through or GFM
storage, a UPS, a fuel store) is extendable, or sizing is off,
``held_reserves`` holds the solve to them all the same (``HELD_ATTR``). Sizes
that can't hold them are solved once more without, and ``n.meta`` says so to
everyone who reads the dispatch.

**An operational re-solve skips the rows** (``_ic_operational``, set by the
FMEA sweep's ``freeze_capacities``; the sidecar is not even read then): there
they could only make an as-built dispatch infeasible. A skip is logged and
recorded as ``skipped`` in the facts.

**Where it runs.** The plain LOPF only, judged as the solve will actually
run: a power flow builds no LP and passes through; rolling horizon, SCOPF
(with branches selected) and myopic foresight are refused with a reason,
because their windows cut the cyclic period the reserve rows wrap around.
Every refusal, a sidecar that fails validation included, is an
``IslandRefusal``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import numbers
import pathlib
import re
import uuid
from functools import partial

import numpy as np
import pandas as pd

from services.solver import island_fuel as IF
from services.solver.process_uc import (
    LinearisedModularRefusal,
    refuse_linearised_modular,
)
from services.solver.runtime import _safe_log


class IslandRefusal(ValueError):
    """The island rows cannot be built as asked; the message says why."""


class CannotHold(IslandRefusal):
    """The settings are fine, but the sizes of this solve can't hold a row, and it can't change them. ``rows``: the one
    that was found first; there can be more."""

    rows: tuple[str, ...] = ()


def stage_years(snapshots) -> list[int]:
    """The investment periods of a multi-period network's snapshots; ``[]`` for a single-period one."""
    if not isinstance(snapshots, pd.MultiIndex):
        return []
    return [int(p) for p in snapshots.get_level_values(0).unique()]


def multi_period_reason(years) -> str:
    """Why the cost-of-islanding study cannot run on a project staged over ``years``: the one sentence
    the 422, the scorecard and the Expert run button all show."""
    years = [str(y) for y in years]
    stages = (
        f"has stages {', '.join(years[:-1])} and {years[-1]}"
        if len(years) > 1
        else f"is set up in stages ({''.join(years)})"
    )
    return f"the cost-of-islanding study runs on projects with one planning period, and this one {stages}."


class IslandMultiPeriodRefusal(IslandRefusal):
    """The cost-of-islanding study on a network with investment periods."""

    error_kind = "island_study_multi_period_unsupported"

    def __init__(self, years):
        self.years = list(years)
        super().__init__(f"Not checked: {multi_period_reason(self.years)}")


class IslandLinearisedModularRefusal(IslandRefusal, LinearisedModularRefusal):
    """The island's linearised UC with a modular committable unit (GK A G1 on #2310): an
    ``IslandRefusal`` for the island callers, a ``LinearisedModularRefusal`` for the plan's."""


def strategy_refusal(*, solve_strategy: str, sclopf: bool) -> str | None:
    """Why the island rows cannot run on this solve path, or None."""
    if sclopf:
        return (
            "island constraints run on the plain solve only; SCOPF re-solves "
            "per contingency and is refused"
        )
    if solve_strategy == "rolling":
        return (
            "island constraints run on the plain solve only; a rolling-horizon "
            "window cuts the cyclic period the ride-through rows wrap around"
        )
    if solve_strategy == "myopic":
        return (
            "island constraints run on the plain solve only; myopic foresight "
            "mixes representative future snapshots into the period"
        )
    return None


def load_project_island() -> dict | None:
    """The solving project's validated island sidecar, or None when the
    project has none (or is unsaved)."""
    from services.adequacy.island_config import SIDECAR_NAME, load_island_config
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.solve_target_context()
    storage = getattr(ctx, "storage_dir", None) if ctx is not None else None
    if not storage:
        return None
    from services.adequacy.island_config import ContractError

    try:
        island = load_island_config(pathlib.Path(storage) / SIDECAR_NAME)
    except ContractError as exc:
        raise IslandRefusal(
            f"{SIDECAR_NAME} is not a valid island config: {exc}"
        ) from exc
    if island is not None:
        data = read_cuts_file(storage)
        island["cuts"] = (
            [] if set_aside(storage, data) else list(data.get("cuts") or [])
        )
        island["cuts_found_for"] = data.get("found_for")
        island["f_hz"] = campus_f_hz(storage)
    return island


def _settings_of(network) -> dict | None:
    """The settings the solve of ``network`` keeps: those it is held to, else the project's."""
    held = getattr(network, HELD_ATTR, None)
    return load_project_island() if held is None else held


def campus_f_hz(project_dir) -> float:
    """The nominal frequency of the project's campus (``campus.f_hz`` in its
    campus file, gridspine's rule: 50 or 60), 50 Hz when it has no campus
    file or the file states none. A file that is not YAML, or states another
    frequency, is refused by name."""
    import yaml

    from services.campus_electrical_service import CAMPUS_FILE, SUBDIR

    path = pathlib.Path(project_dir) / SUBDIR / CAMPUS_FILE
    if not path.is_file():
        return F0_HZ
    try:
        from gridspine.ingest.campus import campus_f_hz as rule
        from gridspine.schema.contracts import ContractError
        from gridspine.schema.refusal import clip, load_yaml
    except ImportError as exc:
        # The guarded seam (tests/test_packaging_requirements.py): a build
        # without gridspine refuses by name rather than assume 50 Hz.
        raise IslandRefusal(
            f"{CAMPUS_FILE} states the campus, but gridspine is not available in "
            f"this build, so its f_hz cannot be read"
        ) from exc
    try:
        spec = load_yaml(path.read_bytes())
    except yaml.YAMLError as exc:
        raise IslandRefusal(
            f"{CAMPUS_FILE} is not valid YAML, so its f_hz cannot be read: {clip(exc)}"
        ) from exc
    campus = spec.get("campus") if isinstance(spec, dict) else None
    if not isinstance(campus, dict):
        raise IslandRefusal(f"{CAMPUS_FILE} has no 'campus' mapping to read f_hz from")
    try:
        return float(rule(campus))
    except ContractError as exc:
        raise IslandRefusal(f"{CAMPUS_FILE}: {exc}") from exc


#: The frequency cuts the user applied (I7, owner QB), beside the sidecar.
CUTS_FILE = "island_cuts.json"


#: Where a sizing solve leaves what it did with the applied cuts, for `cut_origin.record`.
CUTS_USED_ATTR = "_island_cuts_used"
#: This process: a search that set the cuts aside and died with its process has them in force again.
_PROCESS = uuid.uuid4().hex


def read_cuts_file(storage_dir) -> dict:
    """The project's ``island_cuts.json`` (``{}`` without one), each cut with the five values of a cut; a file that
    cannot be read or holds anything else than an object with a list of cuts is refused by name."""
    path = pathlib.Path(storage_dir) / CUTS_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cuts = data.get("cuts") or []
    except (
        ValueError,
        AttributeError,
        RecursionError,
        OSError,
    ):  # not UTF-8, too deep, a whole number too long
        cuts = None
    if not isinstance(cuts, list) or not all(map(_is_cut, cuts)):
        raise IslandRefusal(CUTS_UNREADABLE)
    return {**data, "cuts": [{key: cut[key] for key in _CUT_KEYS} for cut in cuts]}


CUTS_UNREADABLE = (
    "The applied frequency cuts of this project cannot be read, so a run with the island requirements cannot start. "
    "Clear all cuts, then propose them again."
)


_CUT_KEYS = ("period", "hour", "scenario", "kind", "required")


def _is_cut(cut) -> bool:
    """Whether a stored cut has the five values that every reader takes from it."""
    try:
        return (
            all(0 <= int(cut[key]) < 1_000_000 for key in ("period", "hour"))
            and all(
                cut[key].isprintable() and len(cut[key]) <= 40
                for key in ("scenario", "kind")
            )
            and math.isfinite(cut["required"])
        )
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        return False


def aside_mark(storage_dir) -> str:
    """What a new search writes under ``set_aside`` while it solves without the old cuts: this process and this
    folder, so a copy of the folder, or a restart, reads the cuts as in force. A hash: the file travels in bundles."""
    return hashlib.sha256(
        f"{_PROCESS}:{pathlib.Path(storage_dir).resolve()}".encode()
    ).hexdigest()


def set_aside(storage_dir, data: dict) -> bool:
    return data.get("set_aside") == aside_mark(storage_dir)


def load_applied_cuts(storage_dir, snapshots) -> list[dict]:
    """The cuts of the project at ``storage_dir`` that a solve over ``snapshots`` reads: none without
    ``island_cuts.json``, while a new search sets them aside, or when they were found for other time steps."""
    data = read_cuts_file(storage_dir)
    if set_aside(storage_dir, data) or _other_axis(data.get("found_for"), snapshots):
        return []
    return list(data.get("cuts") or [])


def fingerprint_part(cfg, storage_dir, snapshots) -> str | None:
    """What the input fingerprint appends for the island rows: None while they
    are off (every digest stays byte-identical); else what they read outside
    the network and the config, as JSON: the sidecar as written, the applied
    cuts a solve over ``snapshots`` uses, and the campus frequency. A file a
    solve would refuse, or that cannot be read, hashes as its refusal."""
    if (
        not getattr(cfg, "island_constraints", False)
        or getattr(cfg, "mode", "lopf") != "lopf"
    ):
        return None
    if not storage_dir:
        return json.dumps(None)  # an unsaved project has no sidecar
    from services.adequacy.island_config import SIDECAR_NAME

    sidecar = pathlib.Path(storage_dir) / SIDECAR_NAME
    try:
        inputs = {
            "island": json.loads(sidecar.read_text()) if sidecar.is_file() else None,
            "cuts": load_applied_cuts(storage_dir, snapshots),
            "f_hz": campus_f_hz(storage_dir),
        }
    except (ValueError, OSError, RecursionError, IslandRefusal) as exc:
        return json.dumps({"invalid": str(exc)})
    return json.dumps(inputs, sort_keys=True)


_UNSET = object()


def _effective_path(network, cfg) -> dict:
    """The strategy and SCOPF flag the solve will actually run with: SCOPF
    falls back to the plain LP with no branch selected, rolling falls back to
    full with SCOPF or investment periods, and myopic needs investment
    periods (``run_simulation``'s own dispatch)."""
    from services.commercial.lp_bindings import effective_strategy
    from services.solver.assumptions import resolve_branch_outages

    multi = bool(getattr(cfg, "multi_investment_periods", False))
    sclopf = bool(getattr(cfg, "sclopf", False)) and bool(
        resolve_branch_outages(network, cfg)
    )
    strategy = effective_strategy(
        getattr(cfg, "solve_strategy", "full"), sclopf=sclopf, multi_period=multi
    )
    if strategy == "myopic" and not multi:
        strategy = "full"
    return {"solve_strategy": strategy, "sclopf": sclopf}


#: What a short row's hint tells the user to do.
SHORTFALL_ADVICE = (
    "Raise a grid-forming battery's p_nom_max, or commit or add a genset."
)


def island_shortfalls(facts, idle=False) -> list[dict]:
    """The event rows the site cannot hold, from ``n._island_facts["events"]``: the largest load
    step is more than the grid formers can pick up at the instant (the GFM storage from its full
    charging to its full output, plus the online gensets' step credit). Pure: one definition for the
    infeasibility log line and for the study's failure reason (UX review N8). Only rows that are
    actually short appear. ``idle``, for a solve known to be infeasible: also the rows the storage
    holds only while it charges, marked ``idle``, with what an idle one misses; a feasible plan may
    well charge then, so these prove nothing on their own."""
    out = []
    for ev in (facts or {}).get("events") or []:
        for gfm_mw, extra in (
            (ev["gfm_mw"], {}),
            *([(ev.get("gfm_idle_mw", ev["gfm_mw"]), {"idle": True})] if idle else []),
        ):
            reach = gfm_mw + ev["genset_mw"]
            if ev["step_mw"] > reach + 1e-6:
                out.append(
                    {
                        "row": ev["row"],
                        "step_mw": ev["step_mw"],
                        "reach_mw": reach,
                        "missing_mw": ev["step_mw"] - reach,
                        "gfm_mw": gfm_mw,
                        "genset_mw": ev["genset_mw"],
                        **extra,
                    }
                )
                break
    return out


def shortfall_line(sh: dict) -> str:
    """A short row, its sentence and what to do: the text of the log line and of the study's reason."""
    return f"{sh['row']}: {shortfall_sentence(sh)} {SHORTFALL_ADVICE}"


def _mw_words(mw: float) -> str:
    """Two decimals, or three significant digits below 0.1 MW, so a site of 100 kW does not read 0.00."""
    return f"{mw:,.2f} MW" if mw >= 0.1 or mw <= 1e-9 else f"{mw:.3g} MW"


def shortfall_sentence(sh: dict) -> str:
    """One short row in words, exactly as the infeasibility diagnostics print it after the row name."""
    step = f"the largest load step is {_mw_words(sh['step_mw'])}, but the units that can form the island "
    batteries = f"grid-forming batteries {_mw_words(sh['gfm_mw'])}"
    gensets = f"running gensets {_mw_words(sh['genset_mw'])}"
    if sh.get("idle"):
        return (
            f"{step}pick up only {_mw_words(sh['reach_mw'])} at once while the batteries are idle: {batteries}, "
            f"{gensets}. The plan works only in hours when the batteries charge at {_mw_words(sh['missing_mw'])} "
            "or more in total."
        )
    return (
        f"{step}can pick up at most {_mw_words(sh['reach_mw'])} at once: {batteries} (from full charging to full "
        f"output), {gensets}. {_mw_words(sh['missing_mw'])} is missing."
    )


def _wrap_with_island(
    network, user_fn, cfg, island=_UNSET, log_queue=None, delta_p_plus=None
):
    """Compose ``user_fn`` with the island rows when the config opts in.
    ``island`` defaults to the solving project's sidecar."""
    if getattr(cfg, "mode", "lopf") != "lopf":
        return user_fn  # a power flow builds no LP
    if getattr(network, OPERATIONAL_ATTR, False):
        return user_fn  # skipped anyway; no sidecar read per re-solve
    if not getattr(cfg, "island_constraints", False):
        from services.solver import held_reserves

        network.meta.pop(RESERVE_META, None)  # the plan of this solve holds none
        held_reserves.switched_off(network)
        return user_fn
    why = strategy_refusal(**_effective_path(network, cfg))
    if why:
        if island is _UNSET:
            try:
                island = load_project_island()
            except IslandRefusal:
                island = None
        if island and island["requirements"].get("linearised_uc"):
            why += "; linearised unit commitment (I2c) is refused with them"
        raise IslandRefusal(why)
    if island is _UNSET:
        island = _settings_of(network)
    if island is None:
        raise IslandRefusal(
            "island constraints are on, but the project has no island_config.json "
            "to read the ride-through requirements from"
        )
    return island_extra_functionality(
        island,
        user_fn=user_fn,
        delta_p_plus=delta_p_plus,
        emit=lambda msg: _safe_log(log_queue, f"[ISLAND] {msg}"),
    )


def island_extra_functionality(
    island, *, user_fn=None, delta_p_plus=None, emit=None, event_rows=True, check=False
):
    """The ``extra_functionality`` callback that adds the island rows.

    ``delta_p_plus`` overrides the ``seamless`` step ΔP⁺ in MW (a number, a
    Series on the snapshots, or ``callable(n, sns)`` returning either); None,
    the default, builds it from the PCC Links and the late UPSs (I2b).
    ``event_rows`` is a test seam: False keeps the islanding step (E1) rows
    alone; production never passes it. ``check`` adds the rows to a solve
    that sizes nothing (``add_island_rows``)."""

    def fn(n, snapshots):
        if user_fn is not None:
            user_fn(n, snapshots)
        add_island_rows(
            n,
            snapshots,
            island,
            delta_p_plus=delta_p_plus,
            emit=emit,
            event_rows=event_rows,
            check=check,
        )

    return fn


# ── helpers ────────────────────────────────────────────────────────────────


def _periods(sns):
    if isinstance(sns, pd.MultiIndex):
        return [(p, sns[sns.get_level_values(0) == p]) for p in sns.unique(level=0)]
    return [(None, sns)]


def _step_hours(sns_p) -> float:
    """The snapshot duration Δ in hours, from the index. A non-uniform step
    is refused: the window length D = sustained_h/Δ needs one Δ."""
    ts = sns_p.get_level_values(-1) if isinstance(sns_p, pd.MultiIndex) else sns_p
    ts = pd.DatetimeIndex(ts)
    if len(ts) < 2:
        raise IslandRefusal("island constraints need at least two snapshots per period")
    steps = np.unique(np.diff(ts.asi8)) / 3.6e12
    if len(steps) != 1:
        raise IslandRefusal(
            "island constraints need evenly spaced snapshots; "
            f"found steps of {sorted(steps.tolist())} h"
        )
    return float(steps[0])


def _dense(n, component, attr, sns, names):
    if not names:
        return pd.DataFrame(index=sns)
    return n.get_switchable_as_dense(component, attr, sns).reindex(columns=names)


_LIST_NAMES = {
    "Generator": "generators",
    "Link": "links",
    "StorageUnit": "storage_units",
    "Store": "stores",
}


def _nominal(n, component, name, attr="p_nom"):
    """(variable or None, fixed value) for one asset's nominal size."""
    static = getattr(n, _LIST_NAMES[component])
    if bool(static.at[name, f"{attr}_extendable"]):
        var = n.model.variables[f"{component}-{attr}"]
        return var.sel(name=name), 0.0
    return None, float(static.at[name, attr])


def _soc_before(n, sns, sns_p, name):
    """e(t−1) for one StorageUnit over the period, linked as PyPSA links its
    SoC: (expression with a missing first term where the SoC starts from
    ``state_of_charge_initial``, that initial value or 0)."""
    su = n.storage_units
    cyclic = bool(su.at[name, "cyclic_state_of_charge"])
    within = isinstance(sns, pd.MultiIndex) and bool(
        su.at[name, "cyclic_state_of_charge_per_period"]
        if cyclic
        else su.at[name, "state_of_charge_initial_per_period"]
    )
    var = n.model.variables["StorageUnit-state_of_charge"]
    init = 0.0 if cyclic else float(su.at[name, "state_of_charge_initial"])
    if within or not isinstance(sns, pd.MultiIndex):
        soc = var.sel(snapshot=sns_p, name=name)
        return (soc.roll(snapshot=1) if cyclic else soc.shift(snapshot=1)), init
    # Carried across periods: shift over the whole horizon, then take the
    # period. Only the horizon's first snapshot starts from the initial SoC.
    soc = var.sel(snapshot=sns, name=name)
    soc = (soc.roll(snapshot=1) if cyclic else soc.shift(snapshot=1)).sel(
        snapshot=sns_p
    )
    starts_here = sns[0] == sns_p[0]
    return soc, (init if starts_here else 0.0)


def _window_sum(d, steps, cyclic):
    """Σ_{j<D} d(t+j) for every t, built in one merge (not D chained sums)."""
    from linopy import merge

    terms = [
        (d.roll(snapshot=-j) if cyclic else d.shift(snapshot=-j)).to_linexpr()
        for j in range(steps)
    ]
    return terms[0] if steps == 1 else merge(terms, dim="_term")


def _outage_sum(d, hours, dt, n_steps, cyclic):
    """MWh of ``d`` in an outage of ``hours`` from every step on: its last step counts with the hours of it that belong
    to the outage. One longer than the period sees all of it again (``n_steps`` of ``dt`` h)."""
    whole = int(math.floor(hours / dt + 1e-9))
    part = max(0.0, hours - whole * dt)
    turns, rest = divmod(whole, n_steps)
    cyclic = cyclic or bool(turns)
    terms = [turns * dt * _window_sum(d, n_steps, True)] if turns else []
    if rest:
        terms.append(dt * _window_sum(d, rest, cyclic))
    if part > 1e-9:
        terms.append(
            part
            * (
                d.roll(snapshot=-rest) if cyclic else d.shift(snapshot=-rest)
            ).to_linexpr()
        )
    return _total(terms)


def _as_series(value, n, sns_p) -> pd.Series:
    if callable(value):
        value = value(n, sns_p)
    if isinstance(value, pd.Series):
        if isinstance(sns_p, pd.MultiIndex) and not isinstance(
            value.index, pd.MultiIndex
        ):
            # A Series on plain timestamps applies to every period.
            out = value.reindex(sns_p.get_level_values(-1)).to_numpy(dtype=float)
            return pd.Series(out, index=sns_p).fillna(0.0)
        return value.reindex(sns_p).astype(float).fillna(0.0)
    return pd.Series(float(value), index=sns_p)


# The flag `services.adequacy.sweep.freeze_capacities` sets on an operational
# re-solve (= services.commercial.connection.OPERATIONAL_ATTR; not imported).
OPERATIONAL_ATTR = "_ic_operational"
# A fixed-size run (F1; = sweep.FIXED_DESIGN_ATTR): nothing is sized, but the
# linearised UC still runs (it is a real dispatch).
FIXED_DESIGN_ATTR = "_fixed_design"
# The gensets the project's own solve sized, on the island survival check's
# fixed copy (``services.adequacy.island_survival``): never committed there
# either, so the check has the own solve's rows.
AS_SIZED_ATTR = "_island_as_sized"
# The settings a dispatch is held to although it sizes nothing (the integrated
# design's, whose sets have fixed sizes): the rows are added as they are, and
# the project's own file is not read.
HELD_ATTR = "_island_held"


def _sizable(n, island) -> list[tuple[str, str]]:
    """(frame, name) of every asset the rows can size: the gensets, the
    ride-through, GFM and UPS storage, and the Stores on a genset's fuel bus."""
    units, req = island["units"], island["requirements"]
    out = []
    for u, s in units.items():
        if s["kind"] == "genset":
            out += [(f, u) for f in ("generators", "links") if u in getattr(n, f).index]
        elif s["kind"] in ("bess", "ups") and u in n.storage_units.index:
            out.append(("storage_units", u))
    out += [
        ("storage_units", s)
        for s in req["ride_through_storage"]
        if s in n.storage_units.index
    ]
    fuel_buses = {n.links.at[u, "bus0"] for f, u in out if f == "links"}
    out += [("stores", s) for s in n.stores.index[n.stores.bus.isin(fuel_buses)]]
    return out


NOTHING_EXTENDABLE = "dispatch-only: nothing the rows can size is extendable"


def dispatch_only(n, island) -> str | None:
    """Why this solve cannot buy the reserve, or None for a sizing solve."""
    if getattr(n, OPERATIONAL_ATTR, False):
        return "dispatch-only: operational re-solve"
    if getattr(n, HELD_ATTR, None) is not None:
        return None
    if getattr(n, FIXED_DESIGN_ATTR, None):
        return "dispatch-only: sizing off (fixed sizes)"
    for frame, name in _sizable(n, island):
        col = "e_nom_extendable" if frame == "stores" else "p_nom_extendable"
        if bool(getattr(n, frame).at[name, col]):
            return None
    return NOTHING_EXTENDABLE


# ── linearised unit commitment (I2c) ───────────────────────────────────────


#: Set while ``held_reserves`` holds the rows in a solve that switches no unit on and off.
UNCOMMITTED_ATTR = "_island_uncommitted"


def uc_gensets(n, island, gensets=None) -> tuple[list[str], dict[str, str]]:
    """(committed, {not committed: why}) under the sidecar's ``linearised_uc``.

    Only fixed-size gensets are committed: PyPSA models a committable
    *extendable* unit with big-M, so u·p_nom is bilinear and a fractional u
    relaxes its minimum load almost completely. An extendable genset keeps
    the ``spinning`` flag (I2b)."""
    if not island["requirements"].get("linearised_uc"):
        return [], {}
    if gensets is None:
        gensets = [
            u
            for u, s in island["units"].items()
            if s["kind"] == "genset" and (u in n.generators.index or u in n.links.index)
        ]
    if getattr(n, UNCOMMITTED_ATTR, False):
        return [], dict.fromkeys(
            gensets, "not committed: this solve switches no unit on and off"
        )
    committed, skipped = [], {}
    as_sized = getattr(n, AS_SIZED_ATTR, None) or ()
    for g in gensets:
        frame = n.generators if g in n.generators.index else n.links
        if g in as_sized:
            # The island survival check's copy: the own solve sized this
            # genset, so it never committed it; the check keeps its rows.
            skipped[g] = "not committed: extendable in the project's own solve"
        elif bool(frame.at[g, "p_nom_extendable"]):
            # Owner, 2026-10-13 (option A): never committed, not refused; it
            # keeps I2b's spinning rule.
            skipped[g] = "not committed: extendable (big-M bilinear)"
        else:
            committed.append(g)
    return committed, skipped


@contextlib.contextmanager
def linearised_uc(n, island):
    """Commit the sidecar's fixed-size gensets for one solve, and yield the
    ``optimize`` keywords (``linearized_unit_commitment``). ``committable``
    and the sidecar's ``p_min_pu`` are written for the solve and restored
    after it, so the project is unchanged. A dispatch-only solve, which
    skips the rows, commits nothing."""
    # A fixed-size run (F1) is dispatch-only for the rows but still commits:
    # its fixed gensets get real UC (#448 §3.1).
    if (
        island is None
        or not island["requirements"].get("linearised_uc")
        or (dispatch_only(n, island) and not getattr(n, FIXED_DESIGN_ATTR, None))
    ):
        yield {}
        return
    committed, _ = uc_gensets(n, island)
    saved = []
    try:
        for g in committed:
            frame = n.generators if g in n.generators.index else n.links
            p_min = island["units"][g]["values"].get("p_min_pu")
            if p_min is None:
                p_min = float(frame.at[g, "p_min_pu"])
            if not p_min > 0:
                raise IslandRefusal(
                    f"genset {g!r} is committed under linearised_uc and needs p_min_pu above "
                    "0 in the island sidecar, or its online headroom costs no fuel"
                )
            saved.append(
                (frame, g, frame.at[g, "committable"], frame.at[g, "p_min_pu"])
            )
            frame.at[g, "committable"] = True
            frame.at[g, "p_min_pu"] = float(p_min)
        if committed:
            # Every island caller (the plan, the campus island study, the survival check) passes
            # this keyword to PyPSA, which rejects it with a modular committable unit (the DC CCGT).
            refuse_linearised_modular(
                n,
                {"linearized_unit_commitment": True},
                error=IslandLinearisedModularRefusal,
            )
        yield {"linearized_unit_commitment": True} if committed else {}
    finally:
        for frame, g, was_committable, was_p_min in saved:
            frame.at[g, "committable"] = was_committable
            frame.at[g, "p_min_pu"] = was_p_min


@contextlib.contextmanager
def solve_uc(network, cfg, island=_UNSET):
    """``linearised_uc`` for ``run_simulation``'s plain solve: active only
    when the island rows are, read from the same sidecar."""
    if (
        not getattr(cfg, "island_constraints", False)
        or getattr(cfg, "mode", "lopf") != "lopf"
        or getattr(network, OPERATIONAL_ATTR, False)
    ):
        yield {}
        return
    if island is _UNSET:
        island = _settings_of(network)
    with linearised_uc(network, island) as kw:
        yield kw


# ── the variants and the cost of island capability (I2c) ──────────────────


def _default_solve(n, extra_functionality, **kw):
    from services.solver.committable_ramp import wrap_lp
    from services.solver.link_ports import ensure_link_port_frames

    ensure_link_port_frames(n)  # the disposable copy; study harness #42
    return n.optimize(
        solver_name="highs", extra_functionality=wrap_lp(n, extra_functionality), **kw
    )


def binding_rows(n, tol=1e-6) -> list[dict]:
    """The island rows whose dual is non-zero, after a solve: ``hours`` (None
    for a static row) and ``duals`` at them, in objective units per unit of
    the row."""
    out = []
    for name in n.model.constraints:
        if not name.startswith("Island-"):
            continue
        dual = n.model.constraints[name].dual
        if "snapshot" in dual.dims:
            other = [d for d in dual.dims if d != "snapshot"]
            series = (dual.sum(other) if other else dual).to_pandas()
            hit = series[series.abs() > tol]
            if len(hit):
                out.append(
                    {
                        "row": name,
                        "hours": [str(h) for h in hit.index],
                        "duals": [float(x) for x in hit],
                    }
                )
        else:
            value = float(dual.sum())
            if abs(value) > tol:
                out.append({"row": name, "hours": None, "duals": [value]})
    return out


BINDING_NOT_AVAILABLE = (
    "not available: a unit-commitment (mixed-integer) solve has no duals, so the "
    "binding island rows cannot be read"
)


def _integer_solve(n) -> bool:
    """The solved model has integer or binary variables (committable or modular units)."""
    m = getattr(n, "model", None)
    return m is not None and (len(m.binaries) > 0 or len(m.integers) > 0)


#: A variant the study solved without checking the site against its island limits.
NOT_CHECKED = "not_checked"
#: The solver conditions that say the rows cannot be held.
INFEASIBLE = ("infeasible", "infeasible_or_unbounded")
#: The sidecar's unit kinds in a reason (``facts["missing"]``'s keys).
_MISSING_WORDS = {
    "load": "critical load",
    "genset": "generator",
    "bess": "grid-forming battery",
    "ups": "UPS",
    "ride_through_storage": "ride-through battery",
    "gfl_fw": "unit that curtails on frequency",
}


def _display(name) -> str:
    """An asset id as the app reads it."""
    from services.run_actions import _display_name

    return _display_name(name)


def _named(names) -> str:
    """Asset ids as the app reads them, each in curly quotes."""
    return _first_five([f"\u201c{_display(x)}\u201d" for x in names])


def _first_five(items: list[str]) -> str:
    """A list in a sentence: the first five, then how many more there are."""
    return ", ".join(items[:5]) + (
        f" and {len(items) - 5} more" if len(items) > 5 else ""
    )


def capital(text: str) -> str:
    return text[:1].upper() + text[1:]


#: How a solve that proved nothing ended: the words of the Results pages' REFERENCE_CONDITION_WORDS.
_ENDED = {
    "unbounded": "has no bounded answer",
    "time_limit": "hit the time limit",
    "iteration_limit": "hit the iteration limit",
    "suboptimal": "did not converge",
    "numeric": "did not converge",
}


def _unfinished(variant) -> str | None:
    """Why a solve that is not optimal proves nothing, or None."""
    condition = variant.get("condition")
    if str(variant.get("status")) == "ok" and str(condition) == "optimal":
        return None
    if condition is None and variant.get("status") == "ok":
        return "the study did not record how its solve ended, so the result says nothing about the island limits."
    return (
        f"the study's solve {_ENDED.get(str(condition), 'did not finish')}, so the result says nothing about the "
        "island limits."
    )


def _infeasible(variant) -> bool:
    """The solver proved no plan holds the limits. ``ok`` beside an infeasible condition is no such proof."""
    status = str(variant.get("status"))
    return status in INFEASIBLE or (
        status != "ok" and str(variant.get("condition")) in INFEASIBLE
    )


def no_reason_words(variant) -> str:
    """What a variant that recorded no reason says about the fuel: an infeasible one never records any."""
    if _infeasible(variant):
        return (
            "the island study found no plan that meets the island limits, so there is no fuel use to check. "
            "The fuel on site can itself be the reason."
        )
    return "the study recorded no reason. Run the study again."


def not_checked_reason(variant) -> str | None:
    """THE rule for whether a solved island variant checked the site (owner finding "False passes", GK A M1):
    None when it did, else why not, in words that name the units. Checked needs all of: status ``ok``,
    condition ``optimal``, facts, rows not skipped, a critical load that asks for power, and no unit of the sidecar missing from
    the network (one the mix removed is ``not_built``, not missing).

    ``variant`` is ``{status, condition, facts}``. A refused or infeasible variant has its own verdict and
    gives None here. Read by ``settled_study`` (the producer and every reader of a stored study) and by
    ``services.adequacy.island_survival``."""
    status = str(variant.get("status"))
    if status == NOT_CHECKED:
        return (
            variant.get("reason")
            or "the study recorded no reason. Run the study again."
        )
    if status == "refused" or _infeasible(variant):
        return None
    facts = variant.get("facts")
    facts = facts if isinstance(facts, dict) else {}
    reasons = [_unfinished(variant)]
    if facts.get("skipped"):
        reasons.append(_skipped_reason(facts))
    elif not facts:
        reasons.append(
            "the study recorded no island limits, so what it checked is not known. "
            "Run the study again."
        )
    else:
        kinds: dict[str, str] = {}
        for kind, names in (facts.get("missing") or {}).items():
            for name in names:
                kinds.setdefault(name, _MISSING_WORDS.get(kind, kind))
        if kinds:
            which = _first_five(
                [f"{_named([name])} ({kind})" for name, kind in kinds.items()]
            )
            reasons.append(
                f"the island requirements name {which}, which the network does not have, so the "
                "study left out of its limits what they ask for."
            )
        if not facts.get("critical_loads"):
            reasons.append(
                "the network has no critical load for the island to carry, so the study had no "
                "load to hold."
            )
        elif _no_demand(facts):
            reasons.append(
                "the critical loads ask for 0 MW in every hour, so the study had no load to hold."
            )
    reasons = [r for r in reasons if r]
    return " ".join([reasons[0], *map(capital, reasons[1:])]) if reasons else None


def _no_demand(facts) -> bool:
    """Whether the critical load's peak is 0 in every period the study recorded."""
    peaks = [p.get("critical_peak_mw") for p in (facts.get("periods") or {}).values()]
    return bool(peaks) and all(peak is not None and peak <= 0 for peak in peaks)


def _skipped_reason(facts) -> str:
    fixed = facts.get("fixed")
    if facts["skipped"] != NOTHING_EXTENDABLE:
        return "this solve could not size any battery or generator, so it applied no island limit."
    if fixed == []:
        return (
            "the network has none of the batteries and generators the island requirements name, so the "
            "study applied no island limit."
        )
    return (
        "every battery and generator the island limits could size has a fixed size, so the study applied "
        "no island limit. Let one of them be sized, then run the study again."
        + (f" Fixed: {_named(fixed)}." if fixed else "")
    )


#: A limit's engine name, as the start of a refusal ("Island-n1-up-bess: short by 2 with nothing ...").
_REFUSED_ROW = re.compile(
    r"^(Island-[^:]+): short by (\S+) with nothing this solve can size$"
)
_LIMIT_WORDS = (
    (
        re.compile(r"^Island-n1-(up|down)-(.+)$"),
        lambda m: f"Island N-1: loss of {_display(m[2])}, {_RESERVE[m[1]]} reserve",
    ),
    (
        re.compile(r"^Island-e2-up(?:-(.+))?$"),
        lambda m: (
            "Island: largest load step, upward reserve"
            + (f" ({_display(m[1])})" if m[1] else "")
        ),
    ),
    (
        re.compile(r"^Island-e5-up$"),
        lambda m: "Island: loss of the PV output, upward reserve",
    ),
    (
        re.compile(r"^Island-ups-bridge-(.+)$"),
        lambda m: f"Island: UPS bridging, {_display(m[1])}",
    ),
)
#: The unit a limit's shortfall is in; a limit not listed states its number alone.
_LIMIT_UNITS = (
    (re.compile(r"^Island-(n1|e2|e5|headroom)-(up|down)\b"), " MW"),
    (re.compile(r"^Island-min-load-"), " MW"),
    (re.compile(r"^Island-(ups-bridge-|gfm-bridge|energy|soc-room)"), " MWh"),
)
_RESERVE = {"up": "upward", "down": "downward"}


def refusal_words(reason: str) -> str:
    """A refused variant's reason with the limit named in words (the Island & ride-through table's words for
    it, ``limitWords``) in place of its engine name; any other reason as it is."""
    m = _REFUSED_ROW.match(reason)
    if not m:
        return reason
    words = next(
        (say(hit) for rule, say in _LIMIT_WORDS if (hit := rule.match(m[1]))),
        m[1].replace("-", " ").replace("_", " "),
    )
    unit = next((u for rule, u in _LIMIT_UNITS if rule.match(m[1])), "")
    return f"the limit \u201c{words}\u201d is short by {m[2]}{unit}, and this study can size nothing that would close it."


def other_frequency(island: dict, f_hz: float) -> str | None:
    """Why nothing can be judged against the frequency limits in ``island``: they do not lie around the frequency of the
    site. None where they do."""
    for limits in island["requirements"]["frequency_limits"].values():
        low, high = limits["values"]["f_min_hz"], limits["values"]["f_max_hz"]
        if not low < f_hz < high:
            return (
                f"the frequency limits for running without the grid, {low:g} to {high:g} Hz, are for another frequency than "
                f"the {f_hz:g} Hz of the site. Enter limits for {f_hz:g} Hz"
            )
    return None


#: The fuel buses that no project draws (``_fuel``): what a Generator genset burns comes from one of them.
SITE_PIPELINE, SITE_TANK = "gas pipeline (not drawn)", "fuel tank on site (not drawn)"
TANK_FIELD = "Fuel tank on site (MWh)"


def fuel_name(bus) -> str:
    return {SITE_PIPELINE: "the gas pipeline", SITE_TANK: "the site's fuel tank"}.get(
        bus
    ) or f"the fuel bus {_named([bus])}"


def fuel_shortfall(facts) -> str | None:
    """Each fuel bus whose tank is too small, or that has none, in words (``facts["fuel"]``); None when the
    study found no shortfall."""
    fuel = (facts or {}).get("fuel") or {}
    if fuel.get("status") != "fail":
        return None
    out = []
    for bus, b in (fuel.get("buses") or {}).items():
        if b.get("status") == "no store":
            out.append(
                f"the fuel bus {_named([bus])} needs {_mwh(b['need_mwh'])[0]} MWh and has no tank"
            )
        elif b.get("status") == "fail":
            need, have = _mwh(b["need_mwh"], b["have_mwh"])
            size = (
                f"; a tank of {_mwh(b['size_mwh'])[0]} MWh is large enough"
                if b.get("size_mwh")
                else ""
            )
            what = (
                f"{fuel_name(bus)} holds {have} MWh and {need} MWh are needed"
                if bus == SITE_TANK
                else (
                    f"{fuel_name(bus)} needs {need} MWh and holds {have} MWh it can use"
                )
            )
            out.append(what + ("" if bus == SITE_TANK else size))
    if fuel.get("gensets_short"):
        out.append(
            "the gensets on the fuel buses, less the spare ones, are too small to carry the critical load "
            "from their tanks"
        )
    if out and _number(fuel.get("lasts_h")) and _number(fuel.get("hours")):
        out[0] = (
            "the fuel on site lasts {} h of the {} h asked for: ".format(
                *_mwh(fuel["lasts_h"], fuel["hours"])
            )
            + out[0]
        )
    if out and fuel.get("eta_assumed"):
        out.append(
            f"this rests on an assumed efficiency for {_named(fuel['eta_assumed'])}"
        )
    return (
        ". ".join([out[0], *map(capital, out[1:])])
        if out
        else "the fuel on site is too small"
    )


#: A site whose fuel comes by pipeline (GK A2 on E4-19): neither held nor short.
PIPELINE_WORDS = (
    "power and frequency hold; the fuel for the hours asked for is not checked, because it comes by "
    "pipeline. If the pipeline holds during a grid outage, tick “The fuel pipeline holds during a grid "
    "outage” in the backup requirements"
)


#: The same for Generators on gas: the pipeline is assumed from their carrier (owner, DC-GAS-SOURCE-1).
PIPELINE_GENSETS_WORDS = (
    "the generators run on gas, which is assumed to come by pipeline. If the pipeline holds during a "
    "grid outage, tick “The fuel pipeline holds during a grid outage” in the backup requirements."
)


def fuel_if_assumed(facts) -> str | None:
    """What an assumed tank size gives, in sentences, or None where the answer rests on none (GK A2): never a plain
    pass, and too small is not decided, never missed."""
    fuel = (facts or {}).get("fuel") or {}
    tank = fuel.get("tank")
    if not tank:
        return None
    also = (
        f" It also rests on an assumed efficiency for {_named(fuel['eta_assumed'])}."
        if fuel.get("eta_assumed")
        else ""
    )
    more = f" {capital(fuel['why'])}" if fuel.get("why") else ""
    size = _mwh(tank["mwh"])[0]
    if tank["holds"]:
        return (
            f"Reached, if the tank holds {size} MWh (assumed). A template works its size out for the load it comes "
            "with: enough for the hardest 72 hours while all other supply works. That says nothing about your own "
            "tank. Enter your tank's size to check it." + also + more
        )
    need = (fuel.get("buses") or {}).get(SITE_TANK, {}).get("need_mwh")
    lasts = (
        " lasts {} h of the {} h asked for".format(
            *_mwh(fuel["lasts_h"], fuel["hours"])
        )
        if _number(fuel.get("lasts_h")) and _number(fuel.get("hours"))
        else " is too small"
    )
    return (
        f"Not decided: a tank of {size} MWh (assumed){lasts}"
        + (f"; {_mwh(need)[0]} MWh are needed" if _number(need) else "")
        + ". Enter your tank's size to check it."
        + also
        + more
    )


def fuel_level_words(facts) -> str | None:
    """Where a plan has no solution and no row names the cause: the fuel its tanks must hold in every hour."""
    fuel = (facts or {}).get("fuel") or {}
    kept = [
        b for b in fuel.get("kept_every_hour") or () if b in (fuel.get("buses") or {})
    ]
    if not kept:
        return None
    what = "; ".join(
        f"{_named([b])} {_mwh(fuel['buses'][b]['need_mwh'])[0]} MWh" for b in kept
    )
    return (
        f"A possible cause: the tanks have to hold the fuel for the outage in every hour ({what}), and the plan "
        "may need some of it in normal operation. A larger tank leaves room for both."
    )


def fuel_notes(facts) -> str:
    """What the fuel check assumed or left out, in sentences; empty where it checked none."""
    fuel = (facts or {}).get("fuel") or {}
    if fuel.get("rule") is None:
        return ""
    held = [
        fuel_name(bus)
        for bus, b in (fuel.get("buses") or {}).items()
        if b.get("status") == "pipeline held"
    ]
    hours = f"{fuel['hours']:g} hours" if _number(fuel.get("hours")) else "hours"
    basis = (
        f"the {hours} of the year that are hardest on the tanks and gensets"
        if fuel.get("basis") == "window"
        else f"the peak of the critical load for all {hours}"
    )
    said = [
        f"Counted: {basis}, and the site's own losses, at the one efficiency entered for each genset. "
        "Gensets burn more at part load, which is not counted, so the fuel can last less long. Sun, wind and "
        "batteries are left out, which can make it last longer."
    ]
    states = {b.get("status") for b in (fuel.get("buses") or {}).values()}
    if states and states <= {"pipeline", "pipeline held"}:
        said = [
            f"No tank limits the fuel here. The gensets and the batteries together have to carry the critical load "
            f"for {hours}."
        ]
    if held:
        drawn = [f"to {name}" for name in held if name != fuel_name(SITE_PIPELINE)]
        said.append(
            f"The pipeline{' ' if drawn else ''}{' and '.join(drawn)} is taken to hold during the outage, as stated in the island "
            "requirements."
        )
    return " ".join([*said, *(fuel.get("notes") or [])])


def _small_tanks(facts) -> list[tuple]:
    """``(bus, entry)`` of each fuel bus whose need the study met by sizing the tank, where the project's own
    tank (``have_mwh``) does not cover it."""
    return [
        (bus, b)
        for bus, b in (((facts or {}).get("fuel") or {}).get("buses") or {}).items()
        if b.get("status") == "row"
        and b.get("have_mwh") is not None
        and b["have_mwh"] < b["need_mwh"] * (1 - 1e-6)
    ]


def fuel_enlarged(facts) -> str | None:
    """Each tank of a solved project that is too small by itself, so that the study had to enlarge it, in
    words; None when there is none. A shortfall of the project's plan (GK A on #3078)."""
    out = []
    for bus, b in _small_tanks(facts):
        if b.get("solved"):
            need, have = _mwh(b["need_mwh"], b["have_mwh"])
            out.append(
                f"the fuel bus {_named([bus])} needs {need} MWh and the project's own tank is sized for {have} MWh, "
                "so the study had to enlarge it"
            )
    return ". ".join([out[0], *map(capital, out[1:])]) if out else None


def fuel_not_held(facts) -> str | None:
    """Why the fuel a study found no shortfall in is still no pass, in words, or None: a generator with no
    tank, a study stored before those or the project's own tank size were recorded, or a tank whose size the
    project has not solved for yet."""
    fuel = (facts or {}).get("fuel") or {}
    if fuel.get("status") == "pipeline":
        return PIPELINE_WORDS
    if fuel.get("status") == "not checked":
        return fuel.get("why")
    if fuel.get("status") != "row":
        return None
    unfed = fuel.get("unchecked")
    if unfed is None:
        return (
            "this study was stored before it recorded which generators have a fuel tank. "
            "Run the study again"
        )
    if unfed and fuel.get("unfed_why"):
        return fuel["unfed_why"]
    if unfed:
        return (
            f"{_named(unfed)} {'has' if len(unfed) == 1 else 'have'} no fuel tank in the model, so the study "
            "checked the other generators' fuel only"
        )
    if any(
        b.get("status") == "row"
        and (b.get("have_mwh") is None or b.get("solved") is None)
        for b in (fuel.get("buses") or {}).values()
    ):
        return (
            "this study was stored before it recorded the size of the project's own fuel tank. "
            "Run the study again"
        )
    unsized = [bus for bus, b in _small_tanks(facts) if not b["solved"]]
    if unsized:
        which = (
            f"the size of its own tank on the fuel bus {_named(unsized)} is"
            if len(unsized) == 1
            else f"the sizes of its own tanks on the fuel buses {_named(unsized)} are"
        )
        return (
            f"the project has no current solve, so {which} not known. Solve the project, then run the study "
            "again"
        )
    if fuel.get("rule") != IF.FUEL_RULE:
        return (
            "this study was stored before the fuel check counted only the fuel an outage can use. "
            "Run the study again"
        )
    return None


def _mwh(*values) -> list[str]:
    """Energies or hours as text, with the decimals that keep different values apart."""
    for digits in range(1, 7):
        text = [f"{float(v):,.{digits}f}".rstrip("0").rstrip(".") for v in values]
        if len(set(text)) == len(set(values)):
            break
    return text


#: A variant whose stored record does not have the study's shape (a project file can hold anything).
UNREADABLE = "the study's record cannot be read. Run the study again."


def _number(value) -> bool:
    try:
        return (
            isinstance(value, numbers.Real)
            and not isinstance(value, bool)
            and math.isfinite(value)
        )
    except OverflowError:  # a whole number no float holds
        return False


def _shallow(value, levels: int = 40) -> bool:
    """Whether ``value`` nests at most ``levels`` deep (a real study: under ten). The file loads at any depth,
    but what walks it in Python then raises RecursionError."""
    if not isinstance(value, (dict, list, tuple)):
        return True
    return levels > 0 and all(
        _shallow(x, levels - 1)
        for x in (value.values() if isinstance(value, dict) else value)
    )


def _writable(record) -> bool:
    """Whether an answer can carry the record: not nested too deep, and no half of a surrogate pair in any
    field or name."""
    if not _shallow(record):
        return False
    try:
        json.dumps(record, ensure_ascii=False, default=str).encode("utf-8")
    except (ValueError, TypeError):  # UnicodeEncodeError is a ValueError
        return False
    return True


def _finite(value):
    """``value`` with None for every infinite or NaN number, which JSON does not have. A real study holds one:
    the rating of a battery with no size limit (``facts["events"]``)."""
    if isinstance(value, dict):
        return {key: _finite(x) for key, x in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(map(_finite, value))
    return None if isinstance(value, float) and not math.isfinite(value) else value


def _texts(value) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(x, str) for x in value)


def _optional(record, key, fits) -> bool:
    return record.get(key) is None or fits(record[key])


def _is_text(value) -> bool:
    return isinstance(value, str)


def _fuel_readable(fuel) -> bool:
    if not (
        isinstance(fuel, dict)
        and _optional(fuel, "status", _is_text)
        and _optional(fuel, "reason", _is_text)
        and _optional(fuel, "unchecked", _texts)
        and _optional(fuel, "notes", _texts)
        and _optional(fuel, "kept_every_hour", _texts)
        and _optional(fuel, "eta_assumed", _texts)
        and _optional(fuel, "why", _is_text)
        and _optional(fuel, "unfed_why", _is_text)
        and _optional(
            fuel,
            "tank",
            lambda t: (
                isinstance(t, dict)
                and _number(t.get("mwh"))
                and isinstance(t.get("holds"), bool)
            ),
        )
        and _optional(fuel, "lasts_h", _number)
        and _optional(fuel, "hours", _number)
    ):
        return False
    buses = fuel.get("buses") or {}
    needs = {
        "no store": ("need_mwh",),
        "fail": ("need_mwh", "have_mwh"),
        "row": ("need_mwh",),
    }
    return isinstance(buses, dict) and all(
        isinstance(b, dict)
        and _optional(b, "status", _is_text)
        and _optional(b, "have_mwh", _number)
        and _optional(b, "size_mwh", _number)
        and _optional(b, "solved", lambda x: isinstance(x, bool))
        and all(_number(b.get(key)) for key in needs.get(b.get("status"), ()))
        for b in buses.values()
    )


def _facts_readable(facts) -> bool:
    return (
        isinstance(facts, dict)
        and _optional(facts, "skipped", _is_text)
        and _optional(facts, "fixed", _texts)
        and _optional(
            facts,
            "missing",
            lambda m: isinstance(m, dict) and all(map(_texts, m.values())),
        )
        and _optional(
            facts,
            "periods",
            lambda ps: (
                isinstance(ps, dict)
                and all(
                    isinstance(p, dict) and _optional(p, "critical_peak_mw", _number)
                    for p in ps.values()
                )
            ),
        )
        and _optional(facts, "fuel", _fuel_readable)
        and _optional(
            facts,
            "uc",
            lambda u: isinstance(u, dict) and _optional(u, "committed", _texts),
        )
        and _optional(facts, "surplus", lambda x: isinstance(x, dict))
    )


def _binding_readable(rows) -> bool:
    return isinstance(rows, (list, tuple)) and all(
        isinstance(b, dict)
        and isinstance(b.get("row"), str)
        and "hours" in b
        and (b["hours"] is None or isinstance(b["hours"], (list, tuple)))
        and isinstance(b.get("duals"), (list, tuple))
        and all(map(_number, b["duals"]))
        for b in rows
    )


def _variant_readable(variant) -> bool:
    """Whether a variant has the shape every reader of the study relies on (the scorecard, the report, the page)."""
    return (
        isinstance(variant, dict)
        and _writable(variant)
        and all(
            _optional(variant, key, _is_text)
            for key in ("status", "condition", "reason", "binding_note")
        )
        and _optional(variant, "objective", _number)
        and _optional(variant, "binding", _binding_readable)
        and _optional(variant, "facts", _facts_readable)
    )


def settled_study(study, *, refused: str | None = None):
    """The island study with ``not_checked_reason`` applied to each variant: one that checked nothing reads
    ``not_checked`` with its reason, no objective and no binding rows, and a cost needs a checked variant on
    each side of it (and a baseline whose solve finished). The producer and every reader of a stored study
    pass through here, so a study stored before the rule reads the same as one run today. A variant whose
    record has another shape (``_variant_readable``: the file travels in project bundles) reads ``not_checked``
    too, so no reader needs a check of its own. Returns a copy; the file is never rewritten, and applying it
    twice changes nothing.

    ``refused``: why the study does not run on the project as it is now (it was staged since), which leaves
    none of the stored study's results standing."""
    if not isinstance(study, dict):
        return None
    stored = study.get("variants")
    variants = {}
    for name, variant in (stored if isinstance(stored, dict) else {}).items():
        if not _writable(name):
            continue
        if not _variant_readable(variant):
            variant = {"status": NOT_CHECKED, "reason": UNREADABLE, "facts": None}
        # The baseline has no island rows to check; its solve must still finish for a cost to mean something.
        why = (
            not_checked_reason(variant)
            if name != "baseline" or variant.get("status") == NOT_CHECKED
            else None
            if _infeasible(variant)
            else _unfinished(variant)
        )
        why = refused or why
        variants[name] = (
            variant
            if why is None
            else {
                **variant,
                "status": NOT_CHECKED,
                "reason": why,
                "objective": None,
                **({"binding": None} if "binding" in variant else {}),
                **({"facts": None} if refused else {}),
            }
        )

    def checked(name):
        return (variants.get(name) or {}).get("status") == "ok"

    costs = study.get("cost_of_island_capability")
    capability = {
        sc: cost
        for sc, cost in (costs if isinstance(costs, dict) else {}).items()
        if checked(sc) and checked("baseline") and _optional(costs, sc, _number)
    }
    seamless = (
        study.get("cost_of_seamless")
        if checked("seamless") and checked("ups_bridged")
        else None
    )
    out = {
        **study,
        "variants": variants,
        "cost_of_island_capability": capability,
        "cost_of_seamless": seamless if _number(seamless) else None,
    }
    if not _optional(study, "scenarios", _texts):
        del out["scenarios"]  # the readers then name the variants themselves
    if not _optional(study, "model", _is_text):
        del out["model"]
    return _finite(
        {key: value for key, value in out.items() if _writable({key: value})}
    )


def island_study(n, island, *, scenarios=None, solve=None, tol=1e-6) -> dict:
    """The islanding variants as separate solves of copies of ``n`` (Q3):
    a baseline with no island rows, and one solve per scenario (the
    sidecar's, or ``scenarios``). Reports each objective (the annualised
    cost), the **cost of island capability** (scenario − baseline), the
    **cost of seamless islanding** (seamless − ups_bridged), and the binding
    rows with their hours and duals (None, with ``binding_note``, after a
    mixed-integer solve, which has no duals). A refused or failed variant is recorded
    with its reason and has no cost, and so is one that checked nothing (``not_checked``,
    ``settled_study``). ``solve(n, extra_functionality, **kw)``
    returns (status, condition); HiGHS by default."""
    import copy

    from services.adequacy.energization import apply_energization, wrap_lp

    if isinstance(n.snapshots, pd.MultiIndex):
        # The variants are plain single-period LOPFs of copies (no
        # multi_investment_periods; PyPSA's copy() also drops the MultiIndex
        # name), so a multi-period network would crash mid-study.
        raise IslandMultiPeriodRefusal(stage_years(n.snapshots))
    solve = solve or _default_solve
    scenarios = list(scenarios or island["requirements"]["scenarios"])
    variants = {}

    # Every variant solves a disposable copy outside run_simulation, so each
    # copy gets a connection's energization schedule the way run_simulation
    # applies it (E2E slice 8); the copies are dropped, nothing to undo.
    base = n.copy()
    apply_energization(base)
    status, cond = solve(base, wrap_lp(base, None))
    variants["baseline"] = {
        "status": status,
        "condition": cond,
        "objective": float(base.objective) if status == "ok" else None,
    }

    for sc in scenarios:
        one = copy.deepcopy(island)
        one["requirements"]["scenarios"] = [sc]
        if sc == "ups_bridged" and "pickup_blocks" not in one["requirements"]["values"]:
            variants[sc] = {
                "status": "refused",
                "objective": None,
                "reason": "the UPS-bridged scenario needs the pickup blocks, and the island "
                "requirements give none",
            }
            continue
        c = n.copy()
        apply_energization(c)
        try:
            with linearised_uc(c, one) as kw:
                status, cond = solve(
                    c, wrap_lp(c, island_extra_functionality(one)), **kw
                )
        except IslandRefusal as exc:
            variants[sc] = {"status": "refused", "objective": None, "reason": str(exc)}
            continue
        if status != "ok":
            variants[sc] = {"status": status, "condition": cond, "objective": None}
            continue
        variants[sc] = {
            "status": "ok",
            "condition": cond,
            "objective": float(c.objective),
            "binding": binding_rows(c, tol),
            "facts": getattr(c, "_island_facts", None),
        }
        if _integer_solve(c):
            # A unit-commitment (mixed-integer) solve has no duals: "none binding" would be a check that
            # compared nothing (DC study chain 02, GK A on #2310), so the rows are not available.
            variants[sc]["binding"] = None
            variants[sc]["binding_note"] = BINDING_NOT_AVAILABLE
        # Ticket 08: the tiers set the order only where the sidecar gives no explicit blocks.
        if "pickup_blocks" not in one["requirements"]["values"]:
            variants[sc]["pickup_sequence"] = pickup_sequence(c)

    def obj(name):
        v = variants.get(name)
        return v["objective"] if v else None

    base_obj = obj("baseline")
    capability = {
        sc: obj(sc) - base_obj
        for sc in scenarios
        if obj(sc) is not None and base_obj is not None
    }
    seamless = (
        obj("seamless") - obj("ups_bridged")
        if obj("seamless") is not None and obj("ups_bridged") is not None
        else None
    )
    return settled_study(
        {
            "variants": variants,
            "cost_of_island_capability": capability,
            "cost_of_seamless": seamless,
        }
    )


# ── the rows ───────────────────────────────────────────────────────────────


def add_island_rows(
    n, snapshots, island, *, delta_p_plus=None, emit=None, event_rows=True, check=False
) -> dict:
    """Add (a), (b) and (c) to ``n.model`` and record what was built on
    ``n._island_facts``. ``event_rows`` is a test seam: False keeps the
    islanding step (E1) rows alone; production never passes it.

    ``check`` (study harness 12, ``island_survival``): the rows are added to
    a dispatch-only solve too, where they size nothing and test the plan as
    built; a row the fixed sizes cannot hold is then an ``IslandRefusal`` or
    an infeasible LP, never a skipped row. Every other caller leaves it off."""
    # gridspine through the guarded seam (a build without it then says so).
    from services.adequacy.activity import active_mask
    from services.adequacy.island_config import GFM_CONTROLS

    emit = emit or (lambda msg: None)
    setattr(n, CUTS_USED_ATTR, None)
    skipped = None if check else dispatch_only(n, island)
    if skipped:
        n._island_facts = {
            "skipped": skipped,
            "fixed": list(dict.fromkeys(name for _, name in _sizable(n, island))),
        }
        n.meta.pop(RESERVE_META, None)  # this dispatch holds none
        emit(
            f"island rows skipped ({skipped}); they size the site, and this solve cannot"
        )
        return n._island_facts
    m = n.model
    units, req = island["units"], island["requirements"]
    vals = req["values"]
    sns = pd.Index(snapshots) if not isinstance(snapshots, pd.Index) else snapshots

    # Names the sidecar gives that the network lacks are left out, warned and
    # recorded: a genset the network does not have would otherwise drop G
    # silently and size the storage for the whole critical load.
    missing: dict[str, list[str]] = {}
    # Names the fork's mix removed are not built, not missing (GK A R2).
    from services.study_chain.mix import NOT_BUILT, removed_names

    removed = removed_names(n)
    not_built: dict[str, list[str]] = {}

    def present(kind, names, frames):
        have = [x for x in names if any(x in getattr(n, f).index for f in frames)]
        unbuilt = [x for x in names if x not in have and x in removed]
        gone = [x for x in names if x not in have and x not in removed]
        if unbuilt:
            not_built[kind] = unbuilt
        if gone:
            missing[kind] = gone
        return have

    critical = present(
        "load",
        [u for u, s in units.items() if s["kind"] == "load" and s["critical"]],
        ("loads",),
    )
    gensets = present(
        "genset",
        [u for u, s in units.items() if s["kind"] == "genset"],
        ("generators", "links"),
    )
    rt = present(
        "ride_through_storage", list(req["ride_through_storage"]), ("storage_units",)
    )
    gfm = present(
        "bess",
        [
            u
            for u, s in units.items()
            if s["kind"] == "bess" and s.get("control") in GFM_CONTROLS
        ],
        ("storage_units",),
    )
    upss = present(
        "ups", [u for u, s in units.items() if s["kind"] == "ups"], ("storage_units",)
    )
    if missing:
        emit(
            f"island_config.json names {missing}, which this network does not have; "
            "they are left out of the rows"
        )
    if not_built:
        emit(f"island_config.json names {not_built}: {NOT_BUILT}")
    k = int(vals["genset_redundancy_n"])
    scenarios = set(req["scenarios"])
    committed, not_committed = uc_gensets(n, island, gensets)
    for g in committed:
        comp, _ = _genset_out(n, g)
        if (
            not bool(getattr(n, _LIST_NAMES[comp]).at[g, "committable"])
            or f"{comp}-status" not in m.variables
        ):
            raise IslandRefusal(
                f"linearised_uc is on, but genset {g!r} was not committed for this solve; "
                "solve inside services.solver.island.linearised_uc(n, island)"
            )
    fw = present(
        "gfl_fw",
        [u for u, s in units.items() if s.get("control") == "gfl_fw"],
        ("generators", "storage_units", "links"),
    )
    pcc = _pcc_links(n)
    if "seamless" in scenarios and delta_p_plus is None and not pcc["import"]:
        raise IslandRefusal(
            "the seamless scenario reads the import at the PCC from the Link tagged "
            "eh_role=grid_import, and this network tags none; tag the import Link"
        )

    facts = {
        "n_plus_k": k,
        "ride_through_storage": rt,
        "critical_loads": critical,
        "truncated": False,
        "periods": {},
        "fuel": {"status": "not checked"},
        "seamless_bridge": None,
        "missing": missing,
        "surplus": None,
        "gfm_bridge_share": {},
        "uc": (
            {
                "status": "linearised (u may be fractional)",
                "committed": committed,
                "not_committed": not_committed,
            }
            if req.get("linearised_uc")
            else {"status": "off"}
        ),
        "instant": {
            "scenarios": sorted(scenarios),
            "f0_hz": _f0(island),
            "rows": [],
            "late_ups": [],
            "pcc": pcc,
        },
    }
    if not_built:
        facts["not_built"] = not_built

    # The unit the N+k test takes out of each genset: its sidecar unit_mw
    # (a fleet modelled as one asset), else a fixed unit's own rating. An
    # extendable genset has no rating of its own, so it needs unit_mw.
    unit_rating = {}
    for g in gensets:
        comp = "Generator" if g in n.generators.index else "Link"
        frame = n.generators if comp == "Generator" else n.links
        unit_mw = units[g]["values"].get("unit_mw")
        if unit_mw is not None:
            unit_rating[g] = float(unit_mw)
        elif bool(frame.at[g, "p_nom_extendable"]):
            raise IslandRefusal(
                f"extendable genset {g!r} needs unit_mw in the island "
                "sidecar, so the N+k test knows the unit it takes out"
            )
        else:
            eff = float(n.links.at[g, "efficiency"]) if comp == "Link" else 1.0
            unit_rating[g] = float(frame.at[g, "p_nom"]) * eff

    labels = {_period_label(p, s_p): (p, s_p) for p, s_p in _periods(sns)}
    given, found_for = island.get("cuts") or (), island.get("cuts_found_for")
    if given and _other_axis(found_for, sns):
        cuts_by, not_applied = {}, [{**cut, "reason": OTHER_AXIS} for cut in given]
    else:
        cuts_by, not_applied = _sort_cuts(given, labels, "seamless" in scenarios)
    facts["cuts"] = {"applied": [], "not_applied": not_applied}
    setattr(
        n,
        CUTS_USED_ATTR,
        {"given": len(given), "not_applied": len(not_applied), "found_for": found_for},
    )

    def active(names, comp_of, period):
        label = "ALL" if period is None else period
        out = []
        for x in names:
            comp = comp_of(x)
            mask = active_mask(n, comp, label)
            if bool(mask.get(x, True)):
                out.append(x)
        return out

    def genset_comp(g):
        return "Generator" if g in n.generators.index else "Link"

    carried = {}  # per period the energy row for another outage
    for period, sns_p in _periods(sns):
        g_p = active(gensets, genset_comp, period)
        rt_p = active(rt, lambda _: "StorageUnit", period)
        gfm_p = active(gfm, lambda _: "StorageUnit", period)
        ups_p = active(upss, lambda _: "StorageUnit", period)
        u_max = max((unit_rating[g] for g in g_p), default=0.0)
        tag = "" if period is None else f"-{period}"
        dt = _step_hours(sns_p)
        span_h = dt * len(sns_p)
        if vals["sustained_h"] > span_h + 1e-9:
            raise IslandRefusal(
                f"sustained_h ({vals['sustained_h']:g} h) is longer than the "
                f"period ({span_h:g} h) the ride-through is checked over"
            )
        steps_f = vals["sustained_h"] / dt
        steps = int(round(steps_f))
        if not math.isclose(steps_f, steps, abs_tol=1e-9):
            raise IslandRefusal(
                f"sustained_h ({vals['sustained_h']:g} h) is not a whole number "
                f"of {dt:g} h snapshots"
            )

        l_c = (
            _dense(n, "Load", "p_set", sns_p, critical).sum(axis=1)
            if critical
            else pd.Series(0.0, index=sns_p)
        )

        # (a) the deficit d(τ) ≥ L_c(τ) − G(τ), as d + Σ avail·P_var ≥ L_c + kU − Σ avail·P_fixed,
        # the island's losses in L_c.
        coord = _snapshot_coord(m, sns_p)
        d = m.add_variables(lower=0.0, coords=[coord], name=f"Island-deficit{tag}")
        lhs = d.to_linexpr()
        rhs = l_c + _ride_loss_mw(n, sns_p, req) + k * u_max
        for g in g_p:
            comp = genset_comp(g)
            avail = _dense(n, comp, "p_max_pu", sns_p, [g])[g]
            if comp == "Link":
                avail = avail * float(n.links.at[g, "efficiency"])
            var, fixed = _nominal(n, comp, g)
            rhs = rhs - avail * fixed
            if var is not None:
                lhs = lhs + var * xr_series(avail, coord)
        m.add_constraints(
            lhs >= xr_series(rhs, coord), name=f"Island-deficit-lower{tag}"
        )

        # (a) power: d(τ) ≤ Σ_{s∈RT} p_nom_s.
        p_lhs, p_fixed = d.to_linexpr(), 0.0
        for s in rt_p:
            var, fixed = _nominal(n, "StorageUnit", s)
            p_fixed += fixed
            if var is not None:
                p_lhs = p_lhs - var
        m.add_constraints(p_lhs <= p_fixed, name=f"Island-power{tag}")

        # The instant of islanding (I2b): ΔP⁺ and ΔP⁻, and the rows the
        # scenarios ask for. B(t) comes back as a linear quantity.
        joins_p = max(
            (units[g]["values"]["start_s"] + units[g]["values"]["sync_s"] for g in g_p),
            default=0.0,
        )
        cuts_p = cuts_by.get(_period_label(period, sns_p), [])
        for cut in cuts_p:
            if cut["hour"] >= len(sns_p):
                raise IslandRefusal(
                    f"island cut {cut['kind']} at period {cut['period']} hour "
                    f"{cut['hour']}: the period has {len(sns_p)} hours"
                )
        bridge = _instant_rows(
            n,
            m,
            sns,
            sns_p,
            coord,
            tag,
            period,
            island=island,
            gensets=g_p,
            gfm=gfm_p,
            upss=ups_p,
            l_c=l_c,
            unit_rating=unit_rating,
            joins_s=joins_p,
            k=k,
            links=pcc,
            fw_units=fw,
            delta_p_plus=delta_p_plus,
            facts=facts,
            active=active,
            committed=committed,
            cuts=cuts_p,
            event_rows=event_rows,
        )

        # (a) energy: Σ η·e(t−1) − Σ_window d·Δ ≥ B(t) for storage in RT ∩ GFM.
        cyclic_all = (
            all(bool(n.storage_units.at[s, "cyclic_state_of_charge"]) for s in rt_p)
            if rt_p
            else True
        )
        if not cyclic_all and steps > 1:
            facts["truncated"] = True
        e_lhs = _Lin(sns_p).var(-dt * _window_sum(d, steps, cyclic_all))
        for s in rt_p:
            eta = float(n.storage_units.at[s, "efficiency_dispatch"])
            _add_soc_before(e_lhs, n, sns, sns_p, s, eta)
            # the lowest level stays in the battery (issue 50), also where the size is the solve's
            if floor := _e_min_pu(n, s):
                _add_nominal(
                    e_lhs,
                    n,
                    "StorageUnit",
                    s,
                    -eta * floor * float(n.storage_units.at[s, "max_hours"]),
                )
        in_row = [s for s in gfm_p if s in rt_p]
        e_rhs = bridge if in_row else _Lin(sns_p)
        _row(m, e_lhs, e_rhs, f"Island-energy{tag}", coord)
        carried[period] = partial(
            _longer_outage_row,
            n,
            m,
            sns,
            sns_p,
            coord,
            tag,
            d,
            rt_p,
            e_rhs,
            dt,
            cyclic_all,
            vals["sustained_h"],
        )

        # B(t) for GFM storage outside RT: its own row.
        own = [s for s in gfm_p if s not in rt_p]
        if own and not bridge.is_zero():
            _reserve_row(
                n, m, sns, sns_p, coord, own, bridge, f"Island-gfm-bridge{tag}"
            )
        # SH 40 (SH40-BRIDGE): each grid-forming battery also holds its own
        # share of B(t), as gridspine's screen judges each battery on its own.
        if gfm_p and not bridge.is_zero():
            facts["gfm_bridge_share"][str(period)] = _gfm_share_rows(
                n, m, sns, sns_p, coord, tag, units, gfm_p, bridge, _f0(island)
            )

        # (b) every UPS holds its IT load for bridge_s, when islanding is
        # unplanned (the matrix: a planned transfer needs no bridge).
        for u in ups_p if scenarios & {"seamless", "ups_bridged"} else ():
            need = _it_load(n, units, u, sns_p) * vals["bridge_s"] / 3600.0
            _reserve_row(
                n,
                m,
                sns,
                sns_p,
                coord,
                [u],
                _Lin(sns_p).plus(need),
                f"Island-ups-bridge-{u}{tag}",
            )

        facts["periods"][str(period)] = {
            "delta_h": dt,
            "window_snapshots": steps,
            "critical_peak_mw": float(l_c.max()) if len(l_c) else 0.0,
            "u_max_mw": u_max,
        }

    facts["cuts"]["applied"].sort()
    facts["fuel"] = _fuel(
        n,
        m,
        sns,
        units,
        gensets,
        vals,
        critical,
        carried=carried,
        **_fuel_args(req, unit_rating, k),
    )
    n._island_facts = facts
    # saved with the network: the campus run compares it with what its check finds
    n.meta.pop(RESERVE_META, None)
    if facts.get("reserve"):
        held = facts["reserve"]
        n.meta[RESERVE_META] = held
        if held["seconds"] is not None and held["seconds"] < held["needed_s"]:
            emit(
                f"the grid-forming batteries hold energy for {held['seconds']:g} s; the frequency check needs "
                f"{held['needed_s']:g} s, until {held['for']}, so it will not pass on this plan: "
                f"{_frequency().reserve_fix('battery_reserve_s', held['needed_s'])}, or leave that field empty"
            )
    emit(
        f"N+{k} ride-through over {vals['sustained_h']:g} h from every hour; "
        f"storage {rt or 'none'}; fuel {facts['fuel']['status']}; islanding "
        f"{'/'.join(sorted(scenarios))}: {len(facts['instant']['rows'])} instant rows"
        + (f"; surplus {facts['surplus']['status']}" if facts["surplus"] else "")
        + "."
    )
    return facts


def _snapshot_coord(m, sns_p):
    """The model's own ``snapshot`` coordinate for the period, so new
    variables and constants align with PyPSA's (a MultiIndex with investment
    periods)."""
    for name in m.variables:
        var = m.variables[name]
        if "snapshot" in var.dims:
            return var.sel(snapshot=sns_p).indexes["snapshot"]
    raise IslandRefusal("island constraints need a model with snapshot variables")


def xr_series(s: pd.Series, coord, dim="snapshot"):
    """A Series on the period's snapshots as a DataArray on ``coord``; steps of anything else name their ``dim``."""
    import xarray as xr

    return xr.DataArray(s.to_numpy(dtype=float), coords=[coord], dims=[dim])


class _Lin:
    """A linear quantity Σ coef·variable + const, over one period's
    snapshots (``idx``) or static (``idx`` None). Rows are built from these
    so a side with no variable at all is seen, and checked, before linopy
    gets it."""

    def __init__(self, idx=None):
        self.idx = idx
        self.terms: list = []
        self.const = pd.Series(0.0, index=idx) if idx is not None else 0.0

    def var(self, v, coef=1.0, coord=None):
        """Add ``coef``·``v`` (a linopy Variable or expression); a Series
        ``coef`` needs the period's ``coord``."""
        if isinstance(coef, pd.Series):
            coef = xr_series(coef, coord)
        elif coef == 0:
            return self
        self.terms.append(v * coef)
        return self

    def plus(self, c):
        self.const = self.const + c
        return self

    def add(self, other, sign=1.0):
        """Add ``sign``·``other``. At sign 1 both hold the same term objects,
        so a term is never changed once it is built."""
        self.terms += other.terms if sign == 1.0 else [t * sign for t in other.terms]
        self.const = self.const + sign * other.const
        return self

    def scaled(self, c):
        out = _Lin(self.idx)
        out.terms = [t * c for t in self.terms]
        out.const = self.const * c
        return out

    def is_zero(self) -> bool:
        return not self.terms and not np.any(np.asarray(self.const) != 0)


def _total(terms):
    """Σ terms in one merge: a chain of ``+`` merges everything so far again
    at each term. The terms keep their order, so the row is the same."""
    from linopy import LinearExpression, merge

    exprs = [t if isinstance(t, LinearExpression) else t.to_linexpr() for t in terms]
    return exprs[0] if len(exprs) == 1 else merge(exprs, dim="_term")


def _losses_missing(short, margin, loss_mw, assumed) -> str:
    """How an MVA row that falls ``short`` (MVA) goes on after the number: the
    unit, and what the site's losses are of it."""
    if loss_mw <= 0.0:
        return " MVA."
    losses = f"{loss_mw:.3g} MW{', assumed' if assumed else ''}"
    if short / margin <= loss_mw + 1e-9:
        return f" MVA. Without the site's losses ({losses}) it would hold."
    return f" MVA. This includes the site's losses ({losses})."


def _row(
    m, lhs: _Lin, rhs: _Lin, name, coord, refuse=None, facts=None, says=None
) -> bool:
    """Add lhs ≥ rhs. A row with no variable on either side is a fixed
    check: when it holds it is dropped, and when it fails nothing this solve
    can size changes it, so it is an ``IslandRefusal`` (``refuse`` names the
    row) rather than an infeasible LP. ``says(short)`` adds what is missing."""
    terms = lhs.terms + [t * -1 for t in rhs.terms]
    const = rhs.const - lhs.const  # Σ terms ≥ const
    if not terms:
        short = float(np.max(np.asarray(const, dtype=float))) if np.size(const) else 0.0
        if short > 1e-6:
            missing = says(short) if says else ""
            exc = CannotHold(
                f"{refuse or name}: short by {short:.4g}{missing}"
                + (
                    " Nothing this solve can size adds to it"
                    if missing
                    else " with nothing this solve can size"
                )
            )
            exc.row, exc.short, exc.missing = (
                refuse or name,
                short,
                missing,
            )  # a fixed check that failed, not a bad input
            raise exc
        return False
    expr = _total(terms)
    rhs_c = xr_series(const, coord) if isinstance(const, pd.Series) else float(const)
    m.add_constraints(expr >= rhs_c, name=name)
    if facts is not None:
        facts["instant"]["rows"].append(name)
    return True


#: The I7 cut kinds (gridspine ``frequency.cuts``): the 0⁺ quantity each
#: bounds, in the unit of the I2b row it tightens.
CUT_KINDS = ("inertia", "headroom_up", "headroom_down", "droop_gain")
#: Their names for the user, as the panel's (``CampusIslandCutsSection`` ``KIND_WORDS``).
CUT_WORDS = {
    "inertia": "inertia",
    "headroom_up": "up headroom",
    "headroom_down": "down headroom",
    "droop_gain": "droop gain",
}


def _cut_name(cut) -> str:
    return f"Island-cut-{cut['kind']}-{cut['period']}-{cut['hour']}"


def _cut_row(m, lhs: _Lin, cut, coord, facts):
    """``lhs`` ≥ ``required`` at the cut's hour only (I7): the snapshot terms
    of ``lhs`` are taken at that hour, the nominal terms as they are."""
    hour = cut["hour"]
    terms = [t.isel(snapshot=[hour]) if "snapshot" in t.dims else t for t in lhs.terms]
    const = (
        float(lhs.const.iloc[hour])
        if isinstance(lhs.const, pd.Series)
        else float(lhs.const)
    )
    name = _cut_name(cut)
    if not terms:
        if cut["required"] - const > 1e-6:
            raise CannotHold(
                f"{name}: short by {cut['required'] - const:.4g} with nothing "
                "this solve can size"
            )
        return
    expr = _total(terms)
    m.add_constraints(expr >= cut["required"] - const, name=name)
    facts["cuts"]["applied"].append(name)


#: Why cuts found on another time axis have no row: a cut names its hour by position.
OTHER_AXIS = "it was found for other time steps, so its hour is another one here"


def _other_axis(found_for, snapshots) -> bool:
    from services.solver.cut_origin import time_digest

    was = found_for.get("time") if isinstance(found_for, dict) else None
    return was is not None and was != time_digest(snapshots)


def _sort_cuts(cuts, labels, seamless) -> tuple[dict, list]:
    """The cuts by period label, the tightest per (kind, period, hour), and
    those with no row here, each with its reason."""
    by_label: dict = {}
    not_applied = []
    for cut in cuts:
        if cut["kind"] not in CUT_KINDS:
            raise IslandRefusal(
                f"island cut kind {cut['kind']!r} is not one of {', '.join(CUT_KINDS)}"
            )
        if cut["scenario"] != "seamless":
            not_applied.append(
                {
                    **cut,
                    "reason": f"{cut['scenario']}: only seamless cuts have rows "
                    "(the 0⁺ rows I2b builds)",
                }
            )
        elif not seamless:
            not_applied.append(
                {**cut, "reason": "the sidecar's scenarios have no seamless rows"}
            )
        elif int(cut["period"]) not in labels:
            not_applied.append(
                {**cut, "reason": f"no period {cut['period']} in this solve"}
            )
        else:
            key = (cut["kind"], int(cut["hour"]))
            same = by_label.setdefault(int(cut["period"]), {})
            if key not in same or cut["required"] > same[key]["required"]:
                same[key] = {
                    **cut,
                    "period": int(cut["period"]),
                    "hour": int(cut["hour"]),
                    "required": float(cut["required"]),
                }
    return {label: list(v.values()) for label, v in by_label.items()}, not_applied


ESTIMATE_LABEL = (
    "estimate (primal): the cheapest extendable candidate that meets the cut, "
    "times its yearly cost (investment and fixed O&M); not a solve"
)


def _cut_coefficients(n, island) -> dict:
    """``{kind: [(candidate, component, coef per MW of p_nom)]}``: the
    extendable units and what one MW of each adds to the quantity a cut
    bounds, as the I2b rows count it (M: a droop GFM's τ_f/(2R), a VSM's
    H_v/pf, a spinning genset's H/cos φ·η; ΣK: 1/(R·f0), ·η for a genset;
    headroom: 1 for GFM storage; upward, a spinning genset's credit per MW,
    η·min(max p_max_pu − p_min_pu, load_step_max_pct/100), as the rows
    credit it).

    A non-spinning genset has no inertia or headroom_up coefficient (not
    online at 0⁺, I2b); it keeps its droop_gain (ΣK counts gensets once
    joined)."""
    from services.adequacy.island_config import GFM_CONTROLS

    units, f0 = island["units"], _f0(island)
    out = {kind: [] for kind in CUT_KINDS}
    for name, u in units.items():
        v = u["values"]
        if (
            u["kind"] == "bess"
            and u.get("control") in GFM_CONTROLS
            and name in n.storage_units.index
        ):
            if not bool(n.storage_units.at[name, "p_nom_extendable"]):
                continue
            m_coef = (
                v["H_v_s"] / v["pf_rated"]
                if u["control"] == "gfm_vsm"
                else v["tau_f_s"] / (2.0 * v["droop_pct"] / 100.0)
            )
            for kind, coef in (
                ("inertia", m_coef),
                ("droop_gain", 1.0 / (v["droop_pct"] / 100.0 * f0)),
                ("headroom_up", 1.0),
                ("headroom_down", 1.0),
            ):
                out[kind].append((name, "StorageUnit", coef))
        elif u["kind"] == "genset" and (
            name in n.generators.index or name in n.links.index
        ):
            comp, eta = _genset_out(n, name)
            frame = n.generators if comp == "Generator" else n.links
            if not bool(frame.at[name, "p_nom_extendable"]):
                continue
            if u.get("governor") == "droop":
                out["droop_gain"].append(
                    (name, comp, eta / (v["droop_pct"] / 100.0 * f0))
                )
            if u.get("spinning"):  # online at 0⁺
                out["inertia"].append((name, comp, v["H_s"] / v["cos_phi_r"] * eta))
                out["headroom_up"].append(
                    (name, comp, _genset_credit_per_mw(n, name, v))
                )
    return out


def _yearly_cost(n, costs, comp, name) -> float | None:
    """What one MW of a unit costs per year as the solve pays it: its
    investment (typed per year, or its purchase cost annuitised) and its
    fixed O&M. None when it cannot be worked out: ``periodized_capital_costs``
    then falls back to the raw ``capital_cost`` column, which is 0 for a unit
    priced by its purchase cost."""
    from services.solver.periodized_costs import fom_horizon_factor

    entry = costs.get(_LIST_NAMES[comp], {}).get(str(name))
    frame = getattr(n, _LIST_NAMES[comp])
    bought = (
        float(frame.at[name, "overnight_cost"])
        if "overnight_cost" in frame.columns
        else math.nan
    )
    if (
        entry is None
        or not math.isfinite(entry["fixed_cost"])
        or (bought > 0 and entry["capital_cost"] == 0)
    ):
        return None
    return entry["fixed_cost"] / fom_horizon_factor(
        n
    )  # typed per year, charged per modelled horizon


def _no_cost_entered(n, comp, name) -> bool:
    """Whether a cost of 0 is an empty input: a purchase cost of 0 was typed,
    an empty one is NaN, and ``capital_cost`` is 0 by default."""
    frame = getattr(n, _LIST_NAMES[comp])
    return "overnight_cost" not in frame.columns or math.isnan(
        float(frame.at[name, "overnight_cost"])
    )


def _beyond_its_limit(n, comp, name, mw) -> str | None:
    frame = getattr(n, _LIST_NAMES[comp])
    left = float(frame.at[name, "p_nom_max"]) - float(frame.at[name, "p_nom_opt"])
    if mw <= left + 1e-6:
        return None
    return f"{_named([name])} can only grow by {max(left, 0.0):.3g} MW more, so it can't meet this cut alone."


def cut_estimates(n, island, cuts, cfg) -> list[dict]:
    """The primal estimate of each cut (I7, owner Q6): the shortfall
    ``required − current`` met by the cheapest extendable candidate,
    ``added_mw`` of it at the yearly cost the solve pays (``cfg`` is the
    project's solver config, for a unit without its own rate or life). A cut
    already met costs 0; one no candidate can meet has no estimate. A unit that
    is not active in the cut's period is no candidate. A unit
    without a cost, which the solve counts as free, is the candidate only when
    no other has a cost, and then without an estimate.
    ``estimate_note`` says what the figure alone does not."""
    from services.adequacy.activity import active_mask
    from services.solver.periodized_costs import periodized_capital_costs

    periods = isinstance(n.snapshots, pd.MultiIndex)
    coefs = _cut_coefficients(n, island)
    costs = periodized_capital_costs(n, cfg)
    rows = []
    for cut in cuts:
        short = max(float(cut["required"]) - float(cut.get("current") or 0.0), 0.0)
        row = {
            **cut,
            "shortfall": short,
            "candidate": None,
            "added_mw": None,
            "estimate": None,
            "label": ESTIMATE_LABEL,
            "estimate_note": "",
        }
        rows.append(row)
        if short == 0.0:
            row.update(added_mw=0.0, estimate=0.0)
            continue
        known = coefs.get(cut["kind"], ())
        label = int(cut["period"]) if periods else "ALL"
        units = [u for u in known if bool(active_mask(n, u[1], label).get(u[0], True))]
        idle = [name for name, _, coef in units if coef <= 0]
        price = {
            name: _yearly_cost(n, costs, comp, name)
            for name, comp, coef in units
            if coef > 0
        }
        unknown = [name for name, value in price.items() if value is None]
        priced = [
            (short / coef * price[name], name, comp, short / coef)
            for name, comp, coef in units
            if price.get(name) is not None
        ]
        notes = []
        if unknown:
            one = len(unknown) == 1
            notes.append(
                f"The cost of {_named(unknown)} can't be worked out, so {'it is' if one else 'they are'} left "
                f"out. Check {'its' if one else 'their'} cost inputs."
            )
        if not priced:
            if idle:
                notes.append(
                    f"No estimate: {_named(idle)} add{'s' if len(idle) == 1 else ''} nothing to this cut."
                )
            if not notes:
                notes.append(
                    f"No estimate: no unit that the solve can enlarge adds {CUT_WORDS[cut['kind']]}"
                    + (f" in {cut['period']}." if known else ".")
                )
            row["estimate_note"] = " ".join(notes)
            row["label"] = row["estimate_note"]
            continue
        free = [c for c in priced if c[0] == 0.0 and _no_cost_entered(n, c[2], c[1])]
        cost, name, comp, mw = min(
            [c for c in priced if c not in free] or free, key=lambda c: c[0]
        )
        row.update(
            candidate=name,
            added_mw=mw,
            estimate=None if len(free) == len(priced) else cost,
        )
        limit = _beyond_its_limit(n, comp, name, mw)
        if limit:
            notes.insert(0, limit)
        if free:
            notes.append(
                f"No cost is entered for {_named([c[1] for c in free])}, so the solve counts "
                f"{'it' if len(free) == 1 else 'them'} as free."
            )
        row["estimate_note"] = " ".join(notes)
    return rows


def _longer_outage_row(
    n, m, sns, sns_p, coord, tag, d, rt, held: _Lin, dt, cyclic, sustained_h, hours
) -> None:
    """``Island-energy`` for the ``hours`` the fuel has to last, where they are more than the ride-through's
    ``sustained_h``: with fuel that has no limit the batteries carry what the gensets do not (GK A2)."""
    if hours <= sustained_h + 1e-9:
        return
    lhs = _Lin(sns_p).var(-1.0 * _outage_sum(d, hours, dt, len(sns_p), cyclic))
    for s in rt:
        _add_soc_before(
            lhs, n, sns, sns_p, s, float(n.storage_units.at[s, "efficiency_dispatch"])
        )
    _row(m, lhs, held, f"Island-fuel-ride{tag}", coord)


def _add_soc_before(lin: _Lin, n, sns, sns_p, name, coef):
    """lin += coef·e(t−1) for one StorageUnit (its initial SoC as a constant
    where PyPSA starts from it)."""
    soc, init = _soc_before(n, sns, sns_p, name)
    lin.var(soc, coef)
    lin.const.iloc[0] += coef * init
    return lin


def _reserve_row(n, m, sns, sns_p, coord, names, need: _Lin, cname):
    """Σ η·e(t−1) ≥ need(t) for the named StorageUnits."""
    lhs = _Lin(sns_p)
    for s in names:
        _add_soc_before(
            lhs, n, sns, sns_p, s, float(n.storage_units.at[s, "efficiency_dispatch"])
        )
    _row(m, lhs, need, cname, coord)


#: The per-battery bridge share rule (SH 40, GK A R1), as the facts name it,
#: and what an extendable battery's entry says.
GFM_SHARE_RULE = "droop split K_s/ΣK_fixed over the fixed grid-forming batteries"
GFM_AGGREGATE_ONLY = "aggregate row only"


def _gfm_shares(n, units, gfm, f0) -> dict:
    """``{battery: share of B(t)}`` (GK A R1). A fixed grid-forming battery:
    its droop gain over the fixed ones', K_s/ΣK_fixed with K = p_nom/(R·f0),
    as gridspine's frequency model splits a step between them
    (``frequency.Unit.k``, a VSM on its droop as well). Exact when none is
    extendable; with an extendable one built, ΣK_fixed is smaller than the
    island's ΣK, so the share is larger (conservative) and stays linear. ΣK
    leaves gensets out: a genset online at 0⁺ takes part too, but its
    governor lags (T_g) and is held to its load step, so leaving it out keeps
    each share at or above what the battery gives. A fixed battery at 0 MW:
    share 0. An extendable battery: ``GFM_AGGREGATE_ONLY`` (a share of 1
    would force it built; K_s/ΣK is bilinear), held by the aggregate rows
    only; the screen still judges it. ΣK_fixed 0: every fixed share 0, no
    division."""
    su = n.storage_units
    fixed = [s for s in gfm if not bool(su.at[s, "p_nom_extendable"])]
    k = {
        s: float(su.at[s, "p_nom"]) / (units[s]["values"]["droop_pct"] / 100.0 * f0)
        for s in fixed
    }
    total = sum(k.values())
    return {
        s: (k[s] / total if total > 0.0 else 0.0) if s in k else GFM_AGGREGATE_ONLY
        for s in gfm
    }


def _e_min_pu(n, s) -> float:
    """The battery's floor as a share of its energy capacity: PyPSA's
    StorageUnit has no minimum state of charge, so 0, unless the network
    carries an ``e_min_pu`` column on its storage units (a reserve floor the
    project states), which the bridge never draws below."""
    series = (
        n.storage_units_t.get("e_min_pu") if hasattr(n.storage_units_t, "get") else None
    )
    if series is not None and s in getattr(series, "columns", ()):
        raise IslandRefusal(
            f"storage unit {s} has a time-varying e_min_pu, which the grid-forming "
            "bridge row does not read per hour; state one value"
        )
    if "e_min_pu" not in n.storage_units.columns:
        return 0.0
    v = n.storage_units.at[s, "e_min_pu"]
    if v is None or v != v:
        return 0.0
    v = float(v)
    if v < 0.0:
        raise IslandRefusal(
            f"storage unit {s}: e_min_pu {v:g} is below 0, which would count "
            "energy below empty toward the grid-forming bridge"
        )
    if v >= 1.0:
        raise IslandRefusal(
            f"storage unit {s}: e_min_pu {v:g} is 1 or more, which leaves no "
            "energy above the floor for the grid-forming bridge"
        )
    return v


def _gfm_share_rows(n, m, sns, sns_p, coord, tag, units, gfm, bridge: _Lin, f0) -> dict:
    """One row per fixed grid-forming battery s with a share above 0 (SH 40,
    GK A R1):

        η_s·(e_s(t−1) − e_min_pu,s·max_hours_s·p_nom_s) ≥ share_s·B(t)

    named ``Island-gfm-bridge-<s>{tag}``. η is ``efficiency_dispatch``,
    e(t−1) and its first-snapshot term are ``_add_soc_before``'s, and B(t) is
    the aggregate rows' own MWh (ΔP⁺·(start_s + sync_s)/3600), as in
    ``Island-energy`` / ``Island-gfm-bridge``; those rows stay. Unlike them,
    this row reads the energy above the battery's floor (``_e_min_pu``).
    Grid-forming storage is a StorageUnit here (the GFM set is read from
    ``storage_units``), so there is no Store split's discharge Link to read
    η from. Returns the facts: the rule and each share."""
    shares = _gfm_shares(n, units, gfm, f0)
    su = n.storage_units
    for s in gfm:
        if shares[s] == GFM_AGGREGATE_ONLY or not shares[s] > 0.0:
            continue
        eta = float(su.at[s, "efficiency_dispatch"])
        lhs = _add_soc_before(_Lin(sns_p), n, sns, sns_p, s, eta)
        floor = _e_min_pu(n, s)
        if floor:
            _add_nominal(
                lhs, n, "StorageUnit", s, -eta * floor * float(su.at[s, "max_hours"])
            )
        _row(m, lhs, bridge.scaled(shares[s]), f"Island-gfm-bridge-{s}{tag}", coord)
    return {"rule": GFM_SHARE_RULE, "shares": shares}


#: Where the plan's reserve stands on ``n.meta``: ``{seconds, needed_s, for, loss_mw: {period: MW}, loss_assumed}``;
#: both times None for a plan without a grid-forming battery.
RESERVE_META = "island_reserve"
#: Up to this many seconds a grid-forming battery holds energy for its full rating; a longer time is held for
#: each event's own need, which a small event leaves well below the rating (GK A2 on E3-10).
FULL_RATING_S = 60.0
#: The site's losses held in the rows without ``island_loss_mw``: a share of the period's peak load (assumed).
LOSS_SHARE = 0.01


def _loss_mw(n, sns_p, req) -> float:
    """The power the island's losses take, MW: the solve itself has none.
    Only a site that opens the tie without warning holds it."""
    return (
        _site_loss_mw(n, sns_p, req["values"])
        if "seamless" in req["scenarios"]
        else 0.0
    )


def _ride_loss_mw(n, sns_p, req) -> float:
    """The losses the ride-through row and the outage check hold, MW: they are there however the live tie opens,
    with warning or without. The dead-bus start is E4's."""
    live = {"seamless", "planned"} & set(req["scenarios"])
    return _site_loss_mw(n, sns_p, req["values"]) if live else 0.0


def _site_loss_mw(n, sns_p, vals) -> float:
    """``island_loss_mw``, or without one ``LOSS_SHARE`` of the period's peak load."""
    if vals.get("island_loss_mw") is not None:
        return float(vals["island_loss_mw"])
    loads = _dense(n, "Load", "p_set", sns_p, list(n.loads.index)).sum(axis=1)
    return LOSS_SHARE * max(float(loads.max()), 0.0) if len(loads) else 0.0


def _frequency():
    """gridspine's frequency check. A build without gridspine refuses by name
    (tests/test_packaging_requirements.py)."""
    try:
        from gridspine.static import frequency
    except ImportError as exc:
        raise IslandRefusal(
            "the battery reserve is sized by the frequency check's rule, but gridspine is not "
            "available in this build"
        ) from exc
    return frequency


def _reserve_time(units, gensets, vals) -> dict:
    """How long each grid-forming battery holds its rating (RESERVE-TIME-1):
    ``needed_s`` is the frequency check's own time (gridspine
    ``battery_must_last``), ``seconds`` the project's ``battery_reserve_s``
    or, without one, that time."""
    needed, what = _frequency().battery_must_last(
        {
            g: (units[g]["values"].get("start_s"), units[g]["values"].get("sync_s"))
            for g in gensets
        }
    )
    if needed != needed:
        raise IslandRefusal(
            f"the battery reserve has no time to cover: {what}. Enter the start and synchronising "
            "time of that genset"
        )
    return {
        "seconds": float(vals.get("battery_reserve_s") or needed),
        "needed_s": float(needed),
        "for": what,
    }


def _battery_reserve_rows(n, m, sns, sns_p, coord, tag, gfm, seconds):
    """Each grid-forming battery can give its rating for ``seconds`` above its
    own floor, and take it for as long, at the end of every hour and at the
    start of the first:

        η_out·(e − e_min) ≥ p_nom·T/3600,   e_nom − e ≥ η_in·p_nom·T/3600

    An outage can start at any moment of an hour, and an hour starts where the
    one before ended. The rating is the most an event can ask of it, so the
    rows also hold where no genset takes over."""
    su = n.storage_units
    hours = seconds / 3600.0
    soc = m.variables["StorageUnit-state_of_charge"]
    for s in gfm:
        size, eta_out = (
            float(su.at[s, "max_hours"]),
            float(su.at[s, "efficiency_dispatch"]),
        )
        # per MW of rating, in stored MWh
        if not eta_out > 0.0:
            raise IslandRefusal(
                f"battery {s} cannot deliver (efficiency_dispatch {eta_out:g})"
            )
        floor, give, take = (
            _e_min_pu(n, s),
            hours / eta_out,
            hours * float(su.at[s, "efficiency_store"]),
        )
        least, most = floor * size + give, size - take
        if least > most:
            # the floor grows with the size, so the hours it needs do too
            raise CannotHold(
                f"battery {s} stores {size:g} h of its rating, too little to hold it for "
                f"{seconds:g} s both ways above its floor; it needs "
                f"{_frequency()._enter((give + take) / (1.0 - floor)):g} h"
            )
        for sign, per_mw, name in ((1.0, least, "energy"), (-1.0, most, "room")):
            lhs = _Lin(sns_p).var(soc.sel(snapshot=sns_p, name=s), sign)
            _add_nominal(lhs, n, "StorageUnit", s, -sign * per_mw)
            _row(m, lhs, _Lin(sns_p), f"Island-reserve-{name}-{s}{tag}", coord)
            if sns_p[0] == sns[0] and not bool(su.at[s, "cyclic_state_of_charge"]):
                start = _Lin().plus(sign * float(su.at[s, "state_of_charge_initial"]))
                _add_nominal(start, n, "StorageUnit", s, -sign * per_mw)
                _row(
                    m,
                    start,
                    _Lin(),
                    f"Island-reserve-{name}-start-{s}{tag}",
                    coord,
                    refuse=f"battery {s}: its stored energy at the start of the plan leaves no "
                    f"{'energy' if sign > 0 else 'room'} for the reserve of {seconds:g} s (MWh)",
                )


def _event_reserve_rows(n, m, sns, sns_p, coord, tag, s, p_store, seconds, steps):
    """The one grid-forming battery ``s`` carries each event for ``seconds``
    from the start and from the end of every hour: its planned output p plus
    the whole step (what a running genset takes of it is not credited).
    ``steps``: ``(row, up or down, ΔP)``, the site's losses included. An hour
    without an event has no row: E2 always asks for more output, and a battery
    that charges from the tie stops when the tie opens (E1).

        up:   η_out·(e − e_min) ≥ (p + ΔP)·T/3600
        down: e_nom − e ≥ η_in·(ΔP − p)·T/3600"""
    su, hours = n.storage_units, seconds / 3600.0
    size, eta_out = float(su.at[s, "max_hours"]), float(su.at[s, "efficiency_dispatch"])
    if not eta_out > 0.0:
        raise IslandRefusal(
            f"battery {s} cannot deliver (efficiency_dispatch {eta_out:g})"
        )
    soc = m.variables["StorageUnit-state_of_charge"]
    for row, side, dp in steps:
        up = side == "up"
        sign, eta = (
            (1.0, 1.0 / eta_out) if up else (-1.0, float(su.at[s, "efficiency_store"]))
        )
        need = p_store(dp.scaled(eta * hours), s, sign * eta * hours)
        for when in ("start", "end"):
            lhs = _Lin(sns_p)
            if when == "end":
                lhs.var(soc.sel(snapshot=sns_p, name=s), sign)
            else:
                _add_soc_before(lhs, n, sns, sns_p, s, sign)
            _add_nominal(
                lhs, n, "StorageUnit", s, -_e_min_pu(n, s) * size if up else size
            )
            _row(m, lhs, need, f"Island-reserve-{row}-{when}-{s}{tag}", coord)


def _it_load(n, units, u, sns_p) -> pd.Series:
    """L_it,u(t): the IT load a UPS protects."""
    it = [x for x in units[u]["it_load"] if x in n.loads.index]
    return (
        _dense(n, "Load", "p_set", sns_p, it).sum(axis=1)
        if it
        else pd.Series(0.0, index=sns_p)
    )


# ── the instant of islanding (I2b) ─────────────────────────────────────────

#: The nominal frequency the RoCoF and droop rows use when the island states
#: none (``f_hz``, from the project's campus file: ``campus_f_hz``).
F0_HZ = 50.0


def _f0(island) -> float:
    """The island's nominal frequency in Hz."""
    return float(island.get("f_hz", F0_HZ))


#: ``eh_role`` tags of the PCC Links (``results.physical_quantities.POC_ROLES``
#: for the import side; the export side is ``commercial.binding``'s tag).
_IMPORT_ROLES = frozenset({"grid_import", "eh_import", "import"})
_EXPORT_ROLES = frozenset({"grid_export"})


def _pcc_links(n) -> dict:
    """The Links at the PCC, by their ``eh_role`` tag."""
    if "eh_role" not in n.links.columns:
        return {"import": [], "export": []}
    role = n.links["eh_role"].map(
        lambda r: "" if r is None or r != r else str(r).strip()
    )
    return {
        "import": [str(x) for x in n.links.index[role.isin(_IMPORT_ROLES)]],
        "export": [str(x) for x in n.links.index[role.isin(_EXPORT_ROLES)]],
    }


#: The pickup order by criticality tier (grid-to-process ticket 08): untiered Loads come last; an untiered process
#: unit is picked up as ``process_critical`` (as ``process_loss`` costs it), flagged ``tier_unset``.
_TIER_ORDER = {
    "safety": 0,
    "process_critical": 1,
    "process_flexible": 2,
    "deferrable": 3,
}


def _island_process_units(n) -> list[str]:
    """The process units the island picks up: Links with ``eh_process`` whose supply bus is site-side (not a PCC
    import Link's grid bus), the island's own scope (it drafts every Load of the network)."""
    from services.solver.process_uc import process_mask

    grid = {str(n.links.at[lk, "bus0"]) for lk in _pcc_links(n)["import"]}
    return [
        str(u)
        for u in n.links.index[process_mask(n.links)]
        if str(n.links.at[u, "bus0"]) not in grid
    ]


def pickup_sequence(n, period=None) -> list[dict]:
    """The island's pickup sequence when the sidecar has no ``pickup_blocks`` (ticket 08): every Load and every
    island process unit, a block each, ordered by criticality tier (safety, process_critical, process_flexible,
    deferrable, then the untiered Loads), within a tier largest first, then by name. A process unit with no (or an
    unknown) tier sits with ``process_critical``, flagged ``tier_unset``. A Load's block is its largest
    ``p_set`` in the period; a process unit's its largest SOLVED draw ``p0`` (None before a solve), never its p_nom.
    E2 steps on the largest block, so the order is reported, not optimised."""
    from models.process_unit import CRITICALITY_TIERS
    from services.adequacy.process_loss import TIER_UNSET

    sns = (
        n.snapshots
        if period is None
        else n.snapshots[n.snapshots.get_level_values(0) == period]
    )
    out = []
    for ld in n.loads.index:
        out.append(
            {
                "name": str(ld),
                "kind": "load",
                "tier": None,
                "basis": "p_set_max",
                "block_mw": float(_dense(n, "Load", "p_set", sns, [ld])[ld].max())
                if len(sns)
                else 0.0,
            }
        )
    tiers = (
        n.links["criticality_tier"] if "criticality_tier" in n.links.columns else None
    )
    p0 = n.links_t.p0
    for u in _island_process_units(n):
        tier = str(tiers.get(u, "") or "").strip() if tiers is not None else ""
        solved = u in p0.columns and len(sns) and p0[u].reindex(sns).notna().all()
        block = {
            "name": u,
            "kind": "process_unit",
            "tier": tier or None,
            "basis": "solved_p0_max" if solved else "not_solved",
            "block_mw": float(p0[u].reindex(sns).max()) if solved else None,
        }
        if tier not in CRITICALITY_TIERS:
            block["flag"] = TIER_UNSET
        out.append(block)
    order = {"load": 4, "process_unit": _TIER_ORDER["process_critical"]}
    return sorted(
        out,
        key=lambda b: (
            _TIER_ORDER.get(b["tier"] or "", order[b["kind"]]),
            -(b["block_mw"] if b["block_mw"] is not None else -math.inf),
            b["name"],
        ),
    )


def _genset_out(n, g):
    """(component, output-per-p_nom factor): a Link genset's p_nom is on its
    fuel side, so its electrical output is efficiency·p."""
    if g in n.generators.index:
        return "Generator", 1.0
    return "Link", float(n.links.at[g, "efficiency"])


def _add_nominal(lin: _Lin, n, comp, name, coef):
    """lin += coef·p_nom (a variable when extendable)."""
    var, fixed = _nominal(n, comp, name)
    if var is not None:
        lin.var(var, coef)
    return lin.plus(coef * fixed)


def _instant_rows(
    n,
    m,
    sns,
    sns_p,
    coord,
    tag,
    period,
    *,
    island,
    gensets,
    gfm,
    upss,
    l_c,
    unit_rating,
    joins_s,
    k,
    links,
    fw_units,
    delta_p_plus,
    facts,
    active,
    committed=(),
    cuts=(),
    event_rows=True,
):
    """The rows of the islanding instant for one period (I2b), by the
    scenario matrix; returns B(t), the seamless GFM bridge energy in MWh."""
    units, req, f0 = island["units"], island["requirements"], _f0(island)
    vals, scenarios = req["values"], set(req["scenarios"])
    limits = req["frequency_limits"]
    rocof_max = limits["transition"]["values"]["rocof_hz_per_s"]
    df_qss = limits["steady_island"]["values"]["qss_band_hz"]
    margin = 1.0 + vals["gfm_margin"]
    seamless, bridged = "seamless" in scenarios, "ups_bridged" in scenarios
    sv = lambda name: m.variables[name]  # noqa: E731

    def spec(x):
        return units[x]["values"]

    # Linearised UC (I2c) replaces the spinning flag for the committed
    # gensets: online at 0⁺ is u_g(t), and PyPSA's own p ≥ u·p_min_pu·p_nom
    # is their minimum load.
    online = [g for g in gensets if g in committed]
    spinning = [g for g in gensets if units[g]["spinning"] and g not in committed]
    droop_gensets = [g for g in gensets if units[g]["governor"] == "droop"]

    def p_out(lin, g, coef):
        comp, eta = _genset_out(n, g)
        lin.var(sv(f"{comp}-p").sel(snapshot=sns_p, name=g), coef * eta)
        return lin

    def nom_out(lin, g, coef):
        comp, eta = _genset_out(n, g)
        return _add_nominal(lin, n, comp, g, coef * eta)

    def p_store(lin, s, coef):
        """lin += coef·(p_dispatch − p_store)."""
        lin.var(sv("StorageUnit-p_dispatch").sel(snapshot=sns_p, name=s), coef)
        lin.var(sv("StorageUnit-p_store").sel(snapshot=sns_p, name=s), -coef)
        return lin

    def on_out(lin, g, coef):
        """lin += coef·(online output capacity at 0⁺): u_g·η·p_nom_g for a
        committed genset (p_nom fixed, so linear), η·p_nom_g when spinning."""
        if g not in online:
            return nom_out(lin, g, coef)
        comp, eta = _genset_out(n, g)
        _, p_nom = _nominal(n, comp, g)
        return lin.var(
            sv(f"{comp}-status").sel(snapshot=sns_p, name=g), coef * eta * p_nom
        )

    # The spinning minimum load (every scenario): p_g ≥ p_min_pu·p_nom_g,
    # so spinning headroom is never free.
    for g in spinning:
        lhs = p_out(_Lin(sns_p), g, 1.0)
        rhs = nom_out(_Lin(sns_p), g, spec(g)["p_min_pu"])
        _row(m, lhs, rhs, f"Island-min-load-{g}{tag}", coord, facts=facts)

    # (c) GFM MVA in the steady island, every scenario: the GFMs and every
    # genset once joined.
    mva_steady = _Lin(sns_p)
    for s in gfm:
        _add_nominal(mva_steady, n, "StorageUnit", s, 1.0 / spec(s)["pf_rated"])
    for g in gensets:
        nom_out(mva_steady, g, 1.0 / spec(g)["cos_phi_r"])
    loss_mw = _loss_mw(n, sns_p, req)

    def mva_short(short):
        return _losses_missing(
            short, margin, loss_mw, vals.get("island_loss_mw") is None
        )

    _row(
        m,
        mva_steady,
        _Lin(sns_p).plus(margin * (l_c + loss_mw)),
        f"Island-mva-steady{tag}",
        coord,
        refuse="grid-forming MVA in the steady island (GFM storage and gensets) below "
        "(1 + gfm_margin) × the critical load and the site's losses",
        facts=facts,
        says=mva_short,
    )

    # ΣK: the droop gains once the gensets have joined, less the k largest
    # genset units' (K = P_n/(R·f0), R on P_n).
    k_sum = _Lin()
    for s in gfm:
        _add_nominal(
            k_sum, n, "StorageUnit", s, 1.0 / (spec(s)["droop_pct"] / 100.0 * f0)
        )
    for g in droop_gensets:
        nom_out(k_sum, g, 1.0 / (spec(g)["droop_pct"] / 100.0 * f0))
    k_max = max(
        (unit_rating[g] / (spec(g)["droop_pct"] / 100.0 * f0) for g in droop_gensets),
        default=0.0,
    )
    k_sum.plus(-k * k_max)

    bridge = _Lin(sns_p)
    cut_lhs: dict = {}
    if seamless:
        reserve = _reserve_time(units, gensets, vals)
        # the losses that each period's rows hold, and the longest time of the periods with a grid-forming battery
        before = facts.get("reserve") or {
            "seconds": None,
            "needed_s": None,
            "for": "",
            "loss_mw": {},
        }
        longer = gfm and (
            before["seconds"] is None or reserve["seconds"] > before["seconds"]
        )
        facts["reserve"] = {
            **(reserve if longer else before),
            "loss_mw": {**before["loss_mw"], str(period): loss_mw},
            "loss_assumed": vals.get("island_loss_mw") is None,
        }
        bridge = _seamless_rows(
            n,
            m,
            sns,
            sns_p,
            coord,
            tag,
            units=units,
            gensets=gensets,
            spinning=spinning,
            gfm=gfm,
            upss=upss,
            l_c=l_c,
            joins_s=joins_s,
            links=links,
            fw_units=fw_units,
            delta_p_plus=delta_p_plus,
            facts=facts,
            active=active,
            period=period,
            p_out=p_out,
            nom_out=nom_out,
            on_out=on_out,
            online=online,
            p_store=p_store,
            k_sum=k_sum,
            margin=margin,
            f0=f0,
            rocof_max=rocof_max,
            df_qss=df_qss,
            cut_lhs=cut_lhs,
            blocks=vals.get("pickup_blocks"),
            event_rows=event_rows,
            loss_mw=loss_mw,
            reserve_s=reserve["seconds"],
        )
        cut_lhs["droop_gain"] = k_sum
        for cut in cuts:
            _cut_row(m, cut_lhs[cut["kind"]], cut, coord, facts)

    if bridged:
        block = max(vals["pickup_blocks"])
        # (b■) the started gensets pick up the largest block, at N+k.
        ls = {g: spec(g)["load_step_max_pct"] / 100.0 for g in gensets}
        pick = _Lin()
        for g in gensets:
            nom_out(pick, g, ls[g])
        pick.plus(-k * max((ls[g] * unit_rating[g] for g in gensets), default=0.0))
        _row(
            m,
            pick,
            _Lin().plus(block),
            f"Island-pickup{tag}",
            coord,
            refuse="genset pickup blocks: the gensets' load step at N+k is below the "
            "largest pickup block",
            facts=facts,
        )
        # (d) RoCoF on the largest block: the started gensets' inertia, N+k.
        inertia = _Lin()
        for g in gensets:
            nom_out(inertia, g, 2.0 * spec(g)["H_s"] / spec(g)["cos_phi_r"])
        inertia.plus(
            -2.0
            * k
            * max(
                (
                    spec(g)["H_s"] * unit_rating[g] / spec(g)["cos_phi_r"]
                    for g in gensets
                ),
                default=0.0,
            )
        )
        _row(
            m,
            inertia,
            _Lin().plus(f0 * block / rocof_max),
            f"Island-rocof-block{tag}",
            coord,
            refuse="RoCoF on the largest pickup block: the gensets' inertia at N+k "
            "is too small",
            facts=facts,
        )
        # (e) quasi-steady state on the largest block.
        _row(
            m,
            k_sum.scaled(df_qss),
            _Lin().plus(block),
            f"Island-qss-block{tag}",
            coord,
            refuse="quasi-steady-state frequency on the largest pickup block: the droop "
            "gain at N+k is too small",
            facts=facts,
        )
    return bridge


def _seamless_rows(
    n,
    m,
    sns,
    sns_p,
    coord,
    tag,
    *,
    units,
    gensets,
    spinning,
    gfm,
    upss,
    l_c,
    joins_s,
    links,
    fw_units,
    delta_p_plus,
    facts,
    active,
    period,
    p_out,
    nom_out,
    on_out,
    online,
    p_store,
    k_sum,
    margin,
    f0,
    rocof_max,
    df_qss,
    cut_lhs=None,
    blocks=None,
    event_rows=True,
    loss_mw=0.0,
    mva_short=None,
    reserve_s=None,
):
    """The ``seamless`` rows: the steps ΔP⁺ and ΔP⁻, headroom both ways, the
    MVA and inertia online at 0⁺, the droop gain, and B(t). ``cut_lhs``
    receives the 0⁺ quantities the I7 cuts bound (M, headroom both ways)."""

    def spec(x):
        return units[x]["values"]

    # p_imp(t) = η·p0_imp − p0_exp, site side, positive when importing.
    p_imp = _Lin(sns_p)
    for name in active(links["import"], lambda _: "Link", period):
        p_imp.var(
            m.variables["Link-p"].sel(snapshot=sns_p, name=name),
            float(n.links.at[name, "efficiency"]),
        )
    for name in active(links["export"], lambda _: "Link", period):
        p_imp.var(m.variables["Link-p"].sel(snapshot=sns_p, name=name), -1.0)

    # The UPSs that transfer and walk in only after the gensets have joined.
    late = [
        u
        for u in upss
        if units[u]["transfers_on_islanding"]
        and gensets
        and spec(u)["walk_in_s"] >= joins_s
    ]
    facts["instant"]["late_ups"] = sorted(set(facts["instant"]["late_ups"]) | set(late))

    # ΔP⁺ = p_imp − Σ_late X_u, with X_u ≤ L_it,u, X_u ≤ p_nom_u, X_u ≥ 0. X
    # appears only where a larger X loosens the row, so it settles at
    # min(L_it, p_nom_u) wherever that matters.
    if delta_p_plus is None:
        dp_up = _Lin(sns_p).add(p_imp)
        for u in late:
            x = m.add_variables(
                lower=0.0,
                upper=xr_series(_it_load(n, units, u, sns_p), coord),
                coords=[coord],
                name=f"Island-ups-relief-{u}{tag}",
            )
            cap = _add_nominal(_Lin(), n, "StorageUnit", u, 1.0)
            _row(m, cap, _Lin(sns_p).var(x), f"Island-ups-relief-cap-{u}{tag}", coord)
            dp_up.var(x, -1.0)
    else:
        dp_up = _Lin(sns_p).plus(_as_series(delta_p_plus, n, sns_p))
    # ΔP⁻ = −p_imp + Σ L_it,u: a transfer adds surplus, so the constant upper
    # bound L_it ≥ min(L_it, p_nom_u) is taken (conservative). At 0⁺ every
    # transferring UPS has dropped its load, early walk-in or late (owner,
    # 2026-10-13); once the gensets have joined, only the late ones still have.
    transferring = [u for u in upss if units[u]["transfers_on_islanding"]]
    dp_down = _Lin(sns_p).add(p_imp, -1.0)
    for u in transferring:
        dp_down.plus(_it_load(n, units, u, sns_p))
    dp_down_joined = _Lin(sns_p).add(p_imp, -1.0)
    for u in late:
        dp_down_joined.plus(_it_load(n, units, u, sns_p))

    # The site's losses, which the solve does not have, on the unfavourable
    # side of each step: the tie carries them before it opens, or it does not.
    # A surplus gets them only where a battery has to take it: they are load,
    # so a site on gensets alone is not asked to take what they use.
    for step in (dp_up, *((dp_down, dp_down_joined) if gfm else ())):
        step.plus(loss_mw)

    # (b↑) upward headroom at 0⁺: the GFM storage, and the gensets online
    # (spinning, or committed: u·p_max_pu·η·p_nom − η·p). ``without``: the
    # same less one unit's own share (the N-1 rows below).
    def genset_room(g):
        """One online genset's share of (b↑)."""
        room = _Lin(sns_p)
        comp, eta = _genset_out(n, g)
        avail = _dense(n, comp, "p_max_pu", sns_p, [g])[g]
        if g in online:
            _, p_nom = _nominal(n, comp, g)
            room.var(
                m.variables[f"{comp}-status"].sel(snapshot=sns_p, name=g),
                avail * p_nom * eta,
                coord,
            )
        else:
            var, fixed = _nominal(n, comp, g)
            if var is not None:
                room.var(var, avail * eta, coord)
            room.plus(avail * fixed * eta)
        return p_out(room, g, -1.0)

    # Each GFM battery's share of (b↑) and (b↓), built once: every headroom
    # row below sums them.
    share_up, share_down = (
        {
            s: p_store(_add_nominal(_Lin(sns_p), n, "StorageUnit", s, 1.0), s, sign)
            for s in gfm
        }
        for sign in (-1.0, 1.0)
    )

    def headroom_up(without=None, credit=None):
        """(b↑) less ``without``'s own share; ``credit``: a genset's share
        replaced by its step credit (E1's up row and the event rows)."""
        up = _Lin(sns_p)
        for s in gfm:
            if s == without:
                continue
            up.add(share_up[s])
        for g in online + spinning:
            if g == without:
                continue
            up.add(credit[g] if credit is not None else genset_room(g))
        return up

    # Every up row (E1's and the event rows) credits a genset at min(its (b↑)
    # share, its load step): inside I6's window a joined genset gives at most
    # its step, load_step_max_pct·P_n (gridspine frequency.py:632,
    # ``step_mw``), before its ramp (not credited). x_g ≤ both and enters only
    # rows a larger x_g loosens, so it settles at the min (as
    # Island-ups-relief does).
    credit = {}
    for g in online + spinning:
        x = m.add_variables(
            lower=0.0, coords=[coord], name=f"Island-genset-credit-{g}{tag}"
        )
        _row(
            m, genset_room(g), _Lin(sns_p).var(x), f"Island-genset-room-{g}{tag}", coord
        )
        _row(
            m,
            on_out(_Lin(sns_p), g, spec(g)["load_step_max_pct"] / 100.0),
            _Lin(sns_p).var(x),
            f"Island-genset-step-{g}{tag}",
            coord,
        )
        credit[g] = _Lin(sns_p).var(x)

    # (b↓) downward power: the GFM storage absorbs the surplus.
    def headroom_down(without=None):
        down = _Lin(sns_p)
        for s in gfm:
            if s == without:
                continue
            down.add(share_down[s])
        return down

    up, down = headroom_up(credit=credit), headroom_down()
    _row(m, up, dp_up, f"Island-headroom-up{tag}", coord, facts=facts)
    _row(m, down, dp_down, f"Island-headroom-down{tag}", coord, facts=facts)
    steps = [("e1-up", "up", dp_up), ("e1-down", "down", dp_down)]
    if event_rows:
        steps += _event_rows(
            n,
            m,
            sns_p,
            coord,
            tag,
            units=units,
            gfm=gfm,
            gensets=gensets,
            active=active,
            period=period,
            p_out=p_out,
            p_store=p_store,
            headroom_up=lambda without=None: headroom_up(without, credit),
            headroom_down=headroom_down,
            blocks=blocks,
            facts=facts,
            loss_mw=loss_mw,
            genset_credit_max=sum(
                _genset_credit_max(n, g, spec(g)) for g in online + spinning
            ),
        )

    # (b↓) SoC room until frequency-watt has curtailed the surplus.
    t_curt = max(
        (
            spec(f)["fw_delay_s"]
            + spec(f)["fw_p_limit_mw"] / spec(f)["fw_ramp_mw_per_s"]
            for f in fw_units
        ),
        default=None,
    )
    transfer_loads = sorted(
        {x for u in transferring for x in units[u]["it_load"] if x in n.loads.index}
    )
    if t_curt is None:
        facts["surplus"] = {
            "status": "not curtailable: no gfl_fw unit",
            "t_curt_s": None,
            "transfer_loads": transfer_loads,
        }
    else:
        facts["surplus"] = {
            "status": "row",
            "t_curt_s": t_curt,
            "transfer_loads": transfer_loads,
        }
        room = _Lin(sns_p)
        for s in gfm:
            _add_nominal(
                room, n, "StorageUnit", s, float(n.storage_units.at[s, "max_hours"])
            )
            _add_soc_before(room, n, sns, sns_p, s, -1.0)
        _row(
            m,
            room,
            dp_down.scaled(t_curt / 3600.0),
            f"Island-soc-room{tag}",
            coord,
            facts=facts,
        )

    if reserve_s is not None and reserve_s > FULL_RATING_S and len(gfm) == 1:
        _event_reserve_rows(
            n, m, sns, sns_p, coord, tag, gfm[0], p_store, reserve_s, steps
        )
    elif reserve_s is not None and gfm:
        _battery_reserve_rows(n, m, sns, sns_p, coord, tag, gfm, reserve_s)

    # (c) GFM MVA at 0⁺: the GFM storage and the gensets online.
    mva = _Lin(sns_p)
    for s in gfm:
        _add_nominal(mva, n, "StorageUnit", s, 1.0 / spec(s)["pf_rated"])
    for g in spinning + online:
        on_out(mva, g, 1.0 / spec(g)["cos_phi_r"])
    _row(
        m,
        mva,
        _Lin(sns_p).plus(margin * (l_c + loss_mw)),
        f"Island-mva-instant{tag}",
        coord,
        refuse="seamless islanding needs grid-forming MVA online at the instant (GFM "
        "storage and spinning gensets) of (1 + gfm_margin) × the critical load and the "
        "site's losses",
        facts=facts,
        says=mva_short,
    )

    # (d) RoCoF at 0⁺, both steps: 2M ≥ f0·ΔP/RoCoF_max, with
    # M = Σ_spin H·s_nom + Σ_VSM H_v·s_nom + Σ_droop GFM τ_f·p_nom/(2R).
    two_m = _Lin()
    for g in spinning + online:
        on_out(two_m, g, 2.0 * spec(g)["H_s"] / spec(g)["cos_phi_r"])
    for s in gfm:
        if units[s]["control"] == "gfm_vsm":
            coef = spec(s)["H_v_s"] / spec(s)["pf_rated"]
        else:
            coef = spec(s)["tau_f_s"] / (2.0 * spec(s)["droop_pct"] / 100.0)
        _add_nominal(two_m, n, "StorageUnit", s, 2.0 * coef)
    for side, dp in (("up", dp_up), ("down", dp_down)):
        _row(
            m,
            _Lin(sns_p).add(two_m),
            dp.scaled(f0 / rocof_max),
            f"Island-rocof-{side}{tag}",
            coord,
            facts=facts,
        )
    if cut_lhs is not None:
        cut_lhs.update(inertia=two_m.scaled(0.5), headroom_up=up, headroom_down=down)
    # (e) quasi-steady state, both steps, once the gensets have joined.
    for side, dp in (("up", dp_up), ("down", dp_down_joined)):
        _row(
            m,
            _Lin(sns_p).add(k_sum.scaled(df_qss)),
            dp,
            f"Island-qss-{side}{tag}",
            coord,
            facts=facts,
        )

    # B(t) = max(ΔP⁺, 0)·(start_s + sync_s)/3600: b ≥ ΔP⁺, b ≥ 0, and b
    # only tightens the energy row it enters, so it settles at the max.
    if not gfm:
        return _Lin(sns_p)
    if delta_p_plus is not None:
        b = dp_up.const.clip(lower=0.0)
        bridge = _Lin(sns_p).plus(b * joins_s / 3600.0)
        held = bool(b.gt(0).any()) and joins_s > 0
    else:
        b = m.add_variables(lower=0.0, coords=[coord], name=f"Island-step-up{tag}")
        _row(m, _Lin(sns_p).var(b), dp_up, f"Island-step-up{tag}", coord)
        bridge = _Lin(sns_p).var(b, joins_s / 3600.0)
        held = joins_s > 0
    if held:
        facts["seamless_bridge"] = "held"
    elif facts["seamless_bridge"] is None:
        facts["seamless_bridge"] = "zero step"
    return bridge


def _rating_max(n, comp, name) -> float:
    """The most an asset can be built to: its p_nom, or its p_nom_max when extendable."""
    static = getattr(n, _LIST_NAMES[comp])
    if bool(static.at[name, "p_nom_extendable"]):
        return float(static.at[name, "p_nom_max"])
    return float(static.at[name, "p_nom"])


def _genset_credit_per_mw(n, g, values) -> float:
    """The most one MW of a genset's rating adds to its up credit (E1 and the
    event rows), on the delivered side: η·min(its room at full commitment
    and its minimum load, max p_max_pu − p_min_pu; its load step,
    load_step_max_pct/100), at its largest availability."""
    comp, eta = _genset_out(n, g)
    avail = float(_dense(n, comp, "p_max_pu", n.snapshots, [g])[g].max())
    room = avail - float(values.get("p_min_pu", 0.0) or 0.0)
    return max(0.0, eta * min(room, values["load_step_max_pct"] / 100.0))


def _genset_credit_max(n, g, values) -> float:
    """The most a genset's up credit can be (the infeasibility hint's bound):
    its credit per MW at its largest rating."""
    comp, _ = _genset_out(n, g)
    return _rating_max(n, comp, g) * _genset_credit_per_mw(n, g, values)


def _event_rows(
    n,
    m,
    sns_p,
    coord,
    tag,
    *,
    units,
    gfm,
    gensets,
    active,
    period,
    p_out,
    p_store,
    headroom_up,
    headroom_down,
    blocks,
    facts,
    genset_credit_max=0.0,
    loss_mw=0.0,
):
    """The seamless island's own events at 0⁺, as I6 judges them (gridspine
    ``frequency.campus_frequency_study``), on the same headroom as (b↑)/(b↓),
    a genset credited at min(its share, its load step):

    * E2, the largest load step: ``max(pickup_blocks)`` when given, else the
      hour's largest draw of any unit (frequency.py:1277): the largest load,
      a constant ``p_set`` per hour, or a GFM battery's charging or an island
      process unit's draw ``p0`` (ticket 08), a variable (a row each); up
      headroom ≥ it. ``pickup_sequence`` reports the order by criticality tier;
    * E3, a unit trips: I6 trips the source that loses the most power (every
      model but ups/none, ``frequency.largest_trip``), of a genset of known
      unit size one unit. Here a row per source loses the whole genset, the
      harder case, so a plan that holds it holds the loss of one unit: the headroom without it ≥ p_u up, and for storage
      ≥ −p_u down (a charging battery's trip is surplus). A trip that leaves
      no grid-forming unit gets no row: no dispatch survives it (facts
      ``n1_no_former``);
    * E5, the island's PV output is lost (``kind`` pv only,
      frequency.py:1290): up headroom ≥ Σ p_pv.

    ``headroom_up(without)`` / ``headroom_down(without)``: (b↑)/(b↓) less
    one unit's own share. Every row holds ``loss_mw`` on top: the site's
    losses, which the solve does not have. Returns the steps, as
    ``_event_reserve_rows`` takes them."""
    steps: list = []
    if not gfm:
        return steps  # no former at all: the MVA row refuses (c)

    def event(lhs, taken, name):
        taken = taken.scaled(1.0).plus(loss_mw)
        steps.append((name.removeprefix("Island-").removesuffix(tag), "up", taken))
        _row(m, lhs, taken, name, coord, facts=facts)

    loads = list(n.loads.index)  # the campus is drafted from every load of the network
    pv = active(
        [u for u, s in units.items() if s["kind"] == "pv" and u in n.generators.index],
        lambda _: "Generator",
        period,
    )
    gfl = active(
        [
            u
            for u, s in units.items()
            if s["kind"] in ("pv", "wind", "fuel_cell") and u in n.generators.index
        ],
        lambda _: "Generator",
        period,
    )
    n1 = facts.setdefault("n1_no_former", [])

    # E2
    if blocks:
        step = pd.Series(float(max(blocks)), index=sns_p)
    elif loads:
        step = _dense(n, "Load", "p_set", sns_p, loads).max(axis=1)
    else:
        step = None
    if step is not None:
        event(headroom_up(), _Lin(sns_p).plus(step), f"Island-e2-up{tag}")
        # what the row can reach at most, for the infeasibility hint: the GFM
        # storage from full charging (its lowest p_min_pu in the period) to its
        # rating, from 0 to it when idle, and the gensets' step credit
        rating = {s: _rating_max(n, "StorageUnit", s) for s in gfm}
        lowest = _dense(n, "StorageUnit", "p_min_pu", sns_p, gfm).min()
        facts.setdefault("events", []).append(
            {
                "row": f"Island-e2-up{tag}",
                "step_mw": float(step.max()),
                "gfm_mw": float(
                    sum(
                        mw * (1.0 - min(float(lowest[s]), 0.0))
                        for s, mw in rating.items()
                    )
                ),
                "gfm_idle_mw": float(sum(rating.values())),
                "genset_mw": float(genset_credit_max),
            }
        )
    if not blocks:
        # I6's "largest load" is the most negative p_mw of any campus unit in
        # the hour (frequency.py:1277 over ``_hour_rows``): a charging battery's
        # draw counts as a load step too.
        for s in gfm:
            event(
                headroom_up(), p_store(_Lin(sns_p), s, -1.0), f"Island-e2-up-{s}{tag}"
            )
        # ... and so does a process unit's draw (ticket 08): its p0 is a decision here, a row each.
        for u in active(_island_process_units(n), lambda _: "Link", period):
            event(
                headroom_up(),
                _Lin(sns_p).var(m.variables["Link-p"].sel(snapshot=sns_p, name=u), 1.0),
                f"Island-e2-up-{u}{tag}",
            )
    # E3. Left out, as they cannot bind: a PV unit's own trip when E5's row
    # (every PV unit lost, none below 0) is built, and a unit that cannot run
    # (p_nom 0, not extendable).
    implied = (
        set(pv)
        if pv
        and (n.generators.loc[pv, "p_min_pu"] >= 0).all()
        and not any(u in n.generators_t.p_min_pu for u in pv)
        else set()
    )

    def can_run(u, comp):
        comp = comp or _genset_out(n, u)[0]
        var, fixed = _nominal(n, comp, u)
        return var is not None or fixed > 0

    sources = (
        [(s, "StorageUnit") for s in gfm]
        + [(g, None) for g in gensets]
        + [(u, "Generator") for u in gfl if u not in implied]
    )
    for u, comp in sources:
        if u in gfm and len(gfm) == 1:
            n1.append(f"E3 of {u} leaves no grid former{tag}: not sized")
            continue
        if not can_run(u, comp):
            continue
        p_u = _Lin(sns_p)
        if comp == "StorageUnit":
            p_store(p_u, u, 1.0)
        elif comp == "Generator":
            p_u.var(m.variables["Generator-p"].sel(snapshot=sns_p, name=u), 1.0)
        else:
            p_out(p_u, u, 1.0)
        event(headroom_up(u), p_u, f"Island-n1-up-{u}{tag}")
        if comp == "StorageUnit":
            # no step to hold energy for: with one battery there is no row, with several each holds its rating
            _row(
                m,
                headroom_down(u),
                p_u.scaled(-1.0).plus(loss_mw),
                f"Island-n1-down-{u}{tag}",
                coord,
                facts=facts,
            )
    # E5
    if pv:
        lost = _Lin(sns_p)
        for u in pv:
            lost.var(m.variables["Generator-p"].sel(snapshot=sns_p, name=u), 1.0)
        event(headroom_up(), lost, f"Island-e5-up{tag}")
    return steps


def not_islandable_hours(n) -> pd.Index:
    """After the solve: the hours whose export step ΔP⁻ > 0 has no
    frequency-watt unit to curtail it (I2b (b↓); no row was added for them).
    Empty when the solve had a curtailment row or no seamless scenario."""
    facts = getattr(n, "_island_facts", None) or {}
    surplus = facts.get("surplus") or {}
    if not str(surplus.get("status", "")).startswith("not curtailable"):
        return pd.Index([])
    pcc = facts["instant"]["pcc"]
    p0 = n.links_t.p0
    p_imp = pd.Series(0.0, index=n.snapshots)
    for name in pcc["import"]:
        p_imp += float(n.links.at[name, "efficiency"]) * p0[name]
    for name in pcc["export"]:
        p_imp -= p0[name]
    loads = surplus["transfer_loads"]
    extra = (
        n.get_switchable_as_dense("Load", "p_set")[loads].sum(axis=1) if loads else 0.0
    )
    dp_down = -p_imp + extra
    return n.snapshots[(dp_down > 1e-6).to_numpy()]


NO_GENSETS = "no gensets"


def _holds_a_solve(n) -> bool:
    """Whether ``n`` holds the result of a solve, also after a save and reload: a saved network keeps the
    objective but drops every size and series that is 0, so an empty tank leaves no trace of its own (M7).
    An edit that adds or removes a part empties the dispatch and leaves the objective, hence both."""
    from services.dispatch_status import dispatch_status

    return bool(n.is_solved) and dispatch_status(n, transient={}) != "none"


def _fuel_args(req, unit_rating, k) -> dict:
    """What ``_fuel`` reads of the requirements, for the plan's rows and for the check after the plan alike.
    ``carried``, which adds a row to the solve, is the plan's alone."""
    vals, sources = req["values"], req.get("sources") or {}
    return {
        "unit_rating": unit_rating,
        "k": k,
        "pipeline_holds": bool(req.get("fuel_pipeline_holds")),
        "delivery": (vals["fuel_delivery_h"], sources.get("fuel_delivery_h", "assumed"))
        if vals.get("fuel_delivery_h")
        else None,
        "tank": (
            vals["fuel_tank_mwh"],
            sources.get("fuel_tank_mwh", "assumed") == "assumed",
        )
        if vals.get("fuel_tank_mwh")
        else None,
    }


def _fuel(
    n,
    m,
    sns,
    units,
    gensets,
    vals,
    critical,
    *,
    unit_rating=None,
    k=0,
    pipeline_holds=False,
    delivery=None,
    tank=None,
    carried=None,
) -> dict:
    """(c): the fuel on site carries the critical load, and the site's losses, for ``fuel_autonomy_h`` with
    ``k`` gensets out (``island_fuel``), in each period by the gensets and the Stores in service there
    (``active_mask``). A tank counts from its highest allowed level to its lowest; where its stored energy is
    the model's (cyclic, or a stated start), the solve keeps the need in it at every hour. Sun, wind and
    batteries are left out. A fuel bus with a supply and no tank is a pipeline: neither held nor short,
    unless the user states that it holds. ``delivery`` (hours, source) is recorded for the reader and changes
    nothing: a delivery that has not come yet is no fuel on site.

    A genset drawn as a Generator has no fuel bus: its carrier says where its fuel comes from
    (``fuel_source``), and ``tank`` (MWh of usable fuel, assumed) is the site's one tank for those on oil. An
    answer that rests on a pipeline nobody drew, or on an assumed tank, is no answer: ``not checked``, with
    ``why`` in words.

    Where no fuel has a limit (a pipeline, said to hold or not, or an assumed tank that is too small, which the plan
    then does not count) this asks nothing of the gensets alone: whether the power is there is the ride-through rows'
    question, which count the batteries. ``carried`` asks it for the fuel's hours where those are more.

    ``have_mwh`` is what the project's own tank gives, also beside a Store this solve sizes (``status: row``);
    ``solved`` there says whether the project's solve chose it, and without one only the fixed Stores count."""
    from services.adequacy import fuel_source as FS
    from services.adequacy.activity import active_mask

    hours = vals.get("fuel_autonomy_h")
    solved = _holds_a_solve(n)

    def on(comp, names, period):
        mask = active_mask(n, comp, "ALL" if period is None else period)
        return [x for x in names if bool(mask.get(x, True))]

    in_service = {
        period: on("Generator", [g for g in gensets if g in n.generators.index], period)
        + on("Link", [g for g in gensets if g in n.links.index], period)
        for period, _ in _periods(sns)
    }
    running = [g for g in gensets if any(g in names for names in in_service.values())]
    source = {
        g: FS.source_of(n.generators.at[g, "carrier"])
        for g in running
        if g in n.generators.index
    }
    # The fuel buses nobody drew: the pipeline of the Generators on gas, and the site's tank.
    of_site = {
        g: SITE_PIPELINE if kind == FS.PIPELINE else SITE_TANK
        for g, kind in source.items()
        if kind == FS.PIPELINE or kind == FS.TANK and tank
    }
    fed = [g for g in running if g in n.links.index or g in of_site]
    unfed_why = _unfed_words(n, [g for g in running if g not in fed], source)
    tank_words = FS.tank_words(n, running) if tank and running else None
    unused = tank_words if FS.TANK not in source.values() else None
    if not fed:
        return {
            "status": "not checked",
            "unchecked": running,
            "reason": "the gensets have no fuel bus" if running else NO_GENSETS,
            **(
                {"why": why}
                if (why := " ".join(filter(None, (unfed_why, unused))))
                else {}
            ),
        }

    comp = lambda g: "Link" if g in n.links.index else "Generator"  # noqa: E731
    bus_of = lambda g: of_site.get(g) or str(n.links.at[g, "bus0"])  # noqa: E731
    efficiency = {
        g: (float(n.links.at[g, "efficiency"]), False)
        if g in n.links.index
        else FS.efficiency_of(n, g)
        for g in fed
    }
    if hours is None:
        return {"status": "not requested", "unchecked": []}
    # ``unchecked``: the gensets whose fuel is in no tank of the model. Always written: a stored study
    # without it does not say.
    out = {
        "status": "row",
        "rule": IF.FUEL_RULE,
        "hours": float(hours),
        "buses": {},
        "unchecked": [g for g in running if g not in fed],
        "notes": [],
        **({"unfed_why": unfed_why} if unfed_why else {}),
    }
    if delivery:
        source = "assumed" if delivery[1] == "assumed" else "stated"
        out["notes"].append(
            f"A fuel delivery takes {delivery[0]:g} h ({source}); "
            "it is shown for comparison and not counted."
        )
    states, lasts, kept = set(), [], set()
    try:
        steps_of = [sns_p for _, sns_p in _periods(sns)]
        fuel = {bus_of(g) for g in fed}
        IF.check_work(
            len(fuel),
            k,
            max(map(len, steps_of)),
            _step_hours(steps_of[0]),
            float(hours),
            len(steps_of),
            len(fuel & set(n.stores.bus[list(_levels_modelled(n))])),
        )
    except ValueError as exc:
        raise IslandRefusal(str(exc)) from None

    def keep(bus, entry):
        """One entry a bus: its worst period (a shortfall, then the greater need)."""
        rank = lambda e: (
            e["status"] in ("fail", "no store"),
            e["status"] == "row",
            e["need_mwh"],
        )  # noqa: E731
        if bus not in out["buses"] or rank(entry) > rank(out["buses"][bus]):
            out["buses"][bus] = entry

    def note(text):
        if text not in out["notes"]:
            out["notes"].append(text)

    for period, sns_p in _periods(sns):
        tag = "" if period is None else f"-{period}"
        fed_p = [g for g in fed if g in in_service[period]]
        if not fed_p:
            continue
        gens_of: dict[str, list[str]] = {}
        for g in fed_p:
            gens_of.setdefault(bus_of(g), []).append(g)
        buses = sorted(gens_of)
        # The period's own load: a tank that is there in 2030 need not hold the load of 2035.
        on_fuel = {
            c: b for c in critical if (b := str(n.loads.at[c, "bus"])) in gens_of
        }
        need = _dense(
            n, "Load", "p_set", sns_p, [c for c in critical if c not in on_fuel]
        ).sum(axis=1)
        step_h = _step_hours(sns_p)
        on_site = need + _site_loss_mw(n, sns_p, vals)
        load, h, basis = IF.outage_window(on_site, step_h, float(hours))
        burnt = dict.fromkeys(
            buses, 0.0
        )  # what the critical loads on the fuel bus itself draw, MWh
        for c, b in on_fuel.items():
            mw, hh, _ = IF.outage_window(
                _dense(n, "Load", "p_set", sns_p, [c])[c], step_h, float(hours)
            )
            burnt[b] += float(mw @ hh)
        out["basis"] = basis
        eta = {b: min(efficiency[g][0] for g in gens_of[b]) for b in buses}
        for b in buses:
            if len({round(efficiency[g][0], 9) for g in gens_of[b]}) > 1:
                note(
                    f"The gensets on {fuel_name(b)} differ in efficiency: the lowest counts."
                )
            others = _other_users(n, b, fed_p, on_fuel)
            if others:
                note(
                    f"{_named(others)} also draw fuel from {_named([b])}, which is not counted."
                )

        # What the gensets of a bus give at once. Beside gensets whose fuel is in no tank of the model the
        # tanks are asked for the whole load, as before those are counted.
        free = [g for g in in_service[period] if g not in fed]
        out_mw = {
            g: _dense(n, comp(g), "p_max_pu", sns_p, [g])[g].min()
            * (efficiency[g][0] if comp(g) == "Link" else 1.0)
            for g in fed_p
        }
        sizable_mw = {g: _nominal(n, comp(g), g)[0] for g in fed_p}
        power, unit_mw = {}, {}
        for b in buses:
            unit_mw[b] = (
                []
                if free
                else [
                    u
                    for g in gens_of[b]
                    for u in _unit_sizes(n, g, out_mw[g], (unit_rating or {}).get(g), k)
                ]
            )
            power[b] = (
                math.inf
                if free or any(sizable_mw[g] is not None for g in gens_of[b])
                else sum(out_mw[g] * _nominal(n, comp(g), g)[1] for g in gens_of[b])
            )
        losses = IF.lost_units(unit_mw, k)
        cases = [
            {b: max(0.0, power[b] - lost.get(b, 0.0)) for b in buses} for lost in losses
        ]

        tanks, own, var_of, energy, usable = {}, {}, {}, {}, {}
        full: list[str] = []
        for b in buses:
            stores = on("Store", n.stores.index[n.stores.bus == b].tolist(), period)
            tanks[b] = {
                s: (
                    _dense(n, "Store", "e_min_pu", sns_p, [s])[s],
                    _dense(n, "Store", "e_max_pu", sns_p, [s])[s],
                )
                for s in stores
            }
            share = {s: IF.usable_share(*levels) for s, levels in tanks[b].items()}
            var_of[b] = {s: _nominal(n, "Store", s, attr="e_nom")[0] for s in stores}
            # A level the solve found, above nothing in every hour, is known (GK A2): it counts, not the size.
            lowest = {
                s: _lowest_solved_level(n, s, sns_p, tanks[b][s][0])
                for s in stores
                if solved and s not in _levels_modelled(n)
            }
            for s in stores:
                usable[s] = (
                    lowest[s]
                    if lowest.get(s) is not None
                    else share[s] * _nominal(n, "Store", s, attr="e_nom")[1]
                )
            full += [
                s
                for s in stores
                if s not in _levels_modelled(n) and lowest.get(s) is None
            ]
            fixed = sum(usable[s] for s in stores)
            own[b] = (
                sum(
                    lowest[s]
                    if lowest.get(s) is not None
                    else share[s] * _solved_nom(n, "Store", s, attr="e_nom")
                    for s in stores
                )
                if solved
                else fixed,
                fixed,
                share,
            )
            energy[b] = (
                math.inf
                if any(v is not None for v in var_of[b].values())
                else max(0.0, fixed - burnt[b]) * eta[b]
            )
        if SITE_TANK in buses:
            own[SITE_TANK] = (float(tank[0]), float(tank[0]), {})
            energy[SITE_TANK] = float(tank[0]) * eta[SITE_TANK]
        if full:
            note(
                f"{_named(full)} {'is' if len(full) == 1 else 'are'} counted as full (assumed): the model states no "
                f"level for {'this tank' if len(full) == 1 else 'these tanks'}."
            )
        supplied = [b for b in buses if b == SITE_PIPELINE or _has_supply(n, b, period)]
        piped = [b for b in supplied if not tanks[b]]
        held = supplied if pipeline_holds else []
        for b in {*piped, *held}:
            energy[b] = math.inf

        # Fuel nobody stated: a pipeline that may not hold, a tank size that is only assumed. Where the site can do
        # without it, with every tank and genset that this solve sizes at its largest, nothing below counts on it:
        # the plan builds what is missing.
        assumed_tank = SITE_TANK in buses and tank[1]
        doubtful = {
            *(() if pipeline_holds else piped),
            *([SITE_TANK] if assumed_tank else []),
        }
        found: set[str] = set()  # what this period leaves open
        if doubtful:
            largest = {
                b: power[b]
                if free
                else sum(
                    out_mw[g]
                    * float(
                        getattr(n, _LIST_NAMES[comp(g)]).at[
                            g, "p_nom" if sizable_mw[g] is None else "p_nom_max"
                        ]
                    )
                    for g in gens_of[b]
                    if out_mw[g] > 0
                )
                for b in buses
            }
            most = [
                {b: max(0.0, largest[b] - lost.get(b, 0.0)) for b in buses}
                for lost in losses
            ]
            counted = {
                b: energy[b]
                if b == SITE_TANK or b in {*piped, *held}
                else max(
                    0.0,
                    sum(
                        usable[s]
                        if var is None
                        else own[b][2][s] * float(n.stores.at[s, "e_nom_max"])
                        for s, var in var_of[b].items()
                        if var is None or own[b][2][s] > 0
                    )
                    - burnt[b],
                )
                * eta[b]
                for b in buses
            }
            lasts_without = lambda gone: all(  # noqa: E731
                IF.holds(load, h, c, {**counted, **dict.fromkeys(gone, 0.0)})
                for c in most
            )
            if not any(burnt[b] for b in doubtful) and lasts_without(doubtful):
                energy.update(dict.fromkeys(doubtful, 0.0))
            else:
                # What it rests on; both where either one would do.
                pipes = doubtful - {SITE_TANK}
                on_pipe, on_tank = (
                    bool(gone)
                    and (any(burnt[b] for b in gone) or not lasts_without(gone))
                    for gone in (pipes, doubtful - pipes)
                )
                either = not (on_pipe or on_tank)
                found |= {
                    w
                    for w, on, here in (
                        ("pipeline", on_pipe, pipes),
                        ("assumed", on_tank, assumed_tank),
                    )
                    if here and (on or either)
                }
                doubtful = set()  # the rows hold what they can; the answer stays open

        def needs(b, **given):
            """MWh of fuel ``b`` has to hold beside the others."""
            return (
                burnt[b]
                + max(IF.need_of(b, load, h, c, {**energy, **given}) for c in cases)
                / eta[b]
            )

        fails = False
        for b in buses:
            have, fixed, share = own[b]
            need_b = needs(b)
            if b in held:
                keep(b, {"need_mwh": need_b, "status": "pipeline held"})
            elif b in piped:
                keep(b, {"need_mwh": need_b, "status": "pipeline"})
            elif b == SITE_TANK:
                ok = have >= need_b * (1 - IF.TOL) - 1e-9
                fails |= not ok
                keep(
                    b,
                    {
                        "need_mwh": need_b,
                        "have_mwh": have,
                        "status": "pass" if ok else "fail",
                        **({} if ok else {"size_mwh": need_b}),
                    },
                )
            elif not tanks[b]:
                short = need_b > IF.TOL
                fails |= short
                keep(
                    b,
                    {
                        "need_mwh": need_b,
                        "status": "no store" if short else "pass",
                        **({} if short else {"have_mwh": 0.0}),
                    },
                )
            elif any(v is not None for v in var_of[b].values()):
                keep(
                    b,
                    {
                        "need_mwh": need_b,
                        "have_mwh": have,
                        "status": "row",
                        "solved": solved,
                    },
                )
            else:
                ok = have >= need_b * (1 - IF.TOL) - 1e-9
                fails |= not ok
                entry = {
                    "need_mwh": need_b,
                    "have_mwh": have,
                    "status": "pass" if ok else "fail",
                }
                if not ok and max(share.values()) > 0:
                    entry["size_mwh"] = need_b / max(share.values())
                keep(b, entry)
        unlimited = {*piped, *held}
        if (
            not fails
            and not unlimited.issuperset(buses)
            and not all(IF.holds(load, h, c, energy) for c in cases)
        ):
            fails, out["gensets_short"] = (
                True,
                True,
            )  # full tanks, and too little power to burn them
        if fails:
            # An assumed tank that is too small decides nothing, unless the site fails with any tank there.
            any_tank = {**energy, SITE_TANK: math.inf}
            found = (
                {"undecided"}
                if assumed_tank
                and all(own[b][1] >= burnt[b] - 1e-9 for b in buses if tanks[b])
                and all(IF.holds(load, h, c, any_tank) for c in cases)
                else {"fail"}
            )
            lasts.append(IF.lasts_h(on_site, step_h, float(hours), cases, energy))
        elif "assumed" in found and not lasts_without(()):
            # Too small beside the largest tanks the plan may build.
            found = {"undecided"}
            lasts.append(IF.lasts_h(on_site, step_h, float(hours), most, counted))
            out["buses"][SITE_TANK]["need_mwh"] = max(
                out["buses"][SITE_TANK]["need_mwh"],
                *(
                    IF.need_of(SITE_TANK, load, h, c, counted) / eta[SITE_TANK]
                    for c in most
                ),
            )
        states |= found
        if "fail" in found:
            continue  # a row on it would only make the solve infeasible
        if doubtful:
            note(
                f"Not counted, because it is only assumed: {', '.join(sorted(map(fuel_name, doubtful)))}."
            )
        if "undecided" in found:  # such a tank says nothing of the plan
            unlimited.add(SITE_TANK)
        in_rows = [b for b in buses if b not in doubtful]
        if unlimited.issuperset(in_rows):
            if carried and in_rows and not free:
                carried[period](float(hours))
            continue
        if m is None:
            continue  # the check of a solved plan adds no row (``fuel_check``)
        _fuel_rows(
            n,
            m,
            sns_p,
            tag,
            load,
            h,
            losses if not free else [{}],
            buses=in_rows,
            gens_of=gens_of,
            out_mw=out_mw,
            eta=eta,
            burnt=burnt,
            tanks=tanks,
            usable=usable,
            unlimited=unlimited,
            capped=not free,
            needs=needs,
            comp=comp,
            site_mwh=float(tank[0]) if tank else 0.0,
        )
        kept.update(
            b
            for b in buses
            if b not in {*piped, *held} and not _levels_modelled(n).isdisjoint(tanks[b])
        )
    if kept:
        out["kept_every_hour"] = sorted(kept)
    if lasts:
        out["lasts_h"] = min(lasts)
    guessed = sorted(g for g in fed if efficiency[g][1])
    if guessed:
        out["eta_assumed"] = guessed
        note(
            f"No efficiency is entered for {_named(guessed)}: {100 * FS.default_efficiency():.0f} % is assumed "
            "(a usual diesel engine, on the lower heating value)."
        )
    if tank_words:
        note(f"Fuel tank on site: {tank_words}")
    if "fail" in states:
        out["status"] = "fail"
    elif "pipeline" in states and any(
        b["status"] == "pipeline"
        for name, b in out["buses"].items()
        if name != SITE_PIPELINE
    ):
        out["status"] = "pipeline"
    elif states:
        out["status"] = "not checked"
        if "undecided" in states or "assumed" in states:
            out["tank"] = {"mwh": float(tank[0]), "holds": "undecided" not in states}
        out["why"] = " ".join(
            filter(
                None,
                (
                    PIPELINE_GENSETS_WORDS if "pipeline" in states else None,
                    unfed_why and capital(unfed_why),
                    unused,
                ),
            )
        )
    return out


def _unfed_words(n, gensets, source) -> str | None:
    """Why the fuel of ``gensets`` is in no tank and no pipeline, in words; None where the carrier gives no reason to
    name (a site without any)."""
    from services.adequacy import fuel_source as FS

    on_tank = [g for g in gensets if source.get(g) == FS.TANK]
    unknown = [g for g in gensets if g in source and source[g] is None]
    said = []
    if on_tank:
        said.append(
            f"the size of the fuel tank for {_named(on_tank)} is not entered. Enter it as “{TANK_FIELD}” in the "
            "backup requirements."
        )
    if unknown:
        said.append(
            f"where the fuel of {_named(unknown)} comes from is not known from the carrier."
        )
    return " ".join([said[0], *map(capital, said[1:])]) if said else None


def _levels_modelled(n) -> set[str]:
    """The Stores whose level the solve knows: cyclic, or with a stated start. Any other starts at PyPSA's
    default of nothing, which states no level: it is taken as full when the outage starts."""
    return {
        s
        for s in n.stores.index
        if bool(n.stores.at[s, "e_cyclic"]) or float(n.stores.at[s, "e_initial"]) > 0
    }


def _lowest_solved_level(n, s, sns_p, floor) -> float | None:
    """The least a Store the model gives no start level held above its floor in the solved plan, MWh; None
    where the plan leaves it empty in some hour, which says nothing about its level."""
    if s not in n.stores_t.e.columns:
        return None
    level = n.stores_t.e[s].reindex(sns_p)
    if level.isna().any() or level.min() <= 1e-6:
        return None
    return max(
        0.0, float((level - floor * _solved_nom(n, "Store", s, attr="e_nom")).min())
    )


def _unit_sizes(n, g, per_mw, rating, k) -> list[float]:
    """The units of a genset the N+k case can take out, MW: ``rating`` each, at most the genset itself."""
    if rating is None or not k:
        return []
    frame = n.links if g in n.links.index else n.generators
    if bool(frame.at[g, "p_nom_extendable"]):
        return [rating] * k
    mw = per_mw * float(frame.at[g, "p_nom"])
    return [rating] * min(k, int(mw // rating)) + (
        [mw % rating] if mw % rating > 1e-9 else []
    )


def _has_supply(n, bus, period) -> bool:
    """Fuel comes to ``bus`` from outside: a Generator on it, or a Link into it."""
    from services.adequacy.activity import active_mask

    label = "ALL" if period is None else period
    for comp, names in (
        ("Generator", n.generators.index[n.generators.bus == bus]),
        ("Link", n.links.index[n.links.bus1 == bus]),
    ):
        mask, frame = active_mask(n, comp, label), getattr(n, _LIST_NAMES[comp])
        if any(
            bool(mask.get(x, True))
            and (
                bool(frame.at[x, "p_nom_extendable"]) or float(frame.at[x, "p_nom"]) > 0
            )
            for x in names
        ):
            return True
    return False


def _other_users(n, bus, gensets, critical_here) -> list[str]:
    """What else draws from a fuel bus and is not counted: Links that are no genset, Loads that are not critical."""
    return [
        str(x)
        for x in (
            *n.links.index[(n.links.bus0 == bus) & ~n.links.index.isin(gensets)],
            *n.loads.index[
                (n.loads.bus == bus) & ~n.loads.index.isin(list(critical_here))
            ],
        )
    ]


def _fuel_rows(
    n,
    m,
    sns_p,
    tag,
    load,
    h,
    losses,
    *,
    buses,
    gens_of,
    out_mw,
    eta,
    burnt,
    tanks,
    usable,
    unlimited,
    capped,
    needs,
    comp,
    site_mwh,
) -> None:
    """The fuel in the solve. Each bus holds a reserve: the need itself where one bus of known gensets carries
    the load, else what a dispatch of the outage draws from it, one per way to lose the spare gensets."""
    sized_g = {g: _nominal(n, comp(g), g) for b in buses for g in gens_of[b]}
    alone = len(buses) == 1 and all(var is None for var, _ in sized_g.values())
    reserve = {}
    for b in buses:
        if b in unlimited:
            continue
        reserve[b] = (
            needs(b)
            if alone or not capped and len(buses) == 1
            else m.add_variables(lower=0.0, name=f"Island-fuel-reserve-{b}{tag}")
        )
    if any(not isinstance(r, float) for r in reserve.values()):
        # One dispatch per way, all in the same rows: a loop over the ways takes minutes (Security).
        steps = pd.RangeIndex(len(load), name="outage_step")
        ways = pd.RangeIndex(len(losses), name="outage_way")
        use = {
            b: m.add_variables(
                lower=0.0, coords=[ways, steps], name=f"Island-fuel-use-{b}{tag}"
            )
            for b in buses
        }
        m.add_constraints(
            sum(use.values()) >= xr_series(pd.Series(load, steps), steps, steps.name),
            name=f"Island-fuel-load{tag}",
        )
        hours = xr_series(pd.Series(h, steps), steps, steps.name)
        for b in buses:
            if capped:
                lhs, fixed = use[b].to_linexpr(), 0.0
                for g in gens_of[b]:
                    var, mw = sized_g[g]
                    fixed += out_mw[g] * mw
                    if var is not None:
                        lhs = lhs - out_mw[g] * var
                left = pd.Series([fixed - lost.get(b, 0.0) for lost in losses], ways)
                m.add_constraints(
                    lhs <= xr_series(left, ways, ways.name),
                    name=f"Island-fuel-gensets-{b}{tag}",
                )
            if b in reserve:
                drawn = (use[b] * hours).sum(steps.name) / eta[b]
                m.add_constraints(
                    reserve[b] - drawn >= burnt[b], name=f"Island-fuel-energy-{b}{tag}"
                )
    of_model = _levels_modelled(n)
    for b, held in reserve.items():
        known = isinstance(held, float)
        sizes = any(
            _nominal(n, "Store", s, attr="e_nom")[0] is not None for s in tanks[b]
        )
        modelled = not of_model.isdisjoint(tanks[b])
        if known and not sizes and not modelled:
            continue  # a fixed tank, taken as full: ``_fuel`` compared it
        size, level = None, None
        fixed_size, fixed_level = (
            site_mwh if b == SITE_TANK else 0.0,
            pd.Series(0.0, index=sns_p),
        )
        coord = _snapshot_coord(m, sns_p)
        for s, (low, high) in tanks[b].items():
            var, val = _nominal(n, "Store", s, attr="e_nom")
            share = IF.usable_share(low, high)
            fixed_size += usable[s] if var is None else share * val
            if var is not None:
                size = share * var if size is None else size + share * var
            if s in of_model:
                stored = m.variables["Store-e"].sel(snapshot=sns_p, name=s).to_linexpr()
                fixed_level = fixed_level - low * val
                if var is not None:
                    stored = stored - var * xr_series(low, coord)
            else:  # no stated start: taken as full
                stored = None if var is None else share * var
                fixed_level = fixed_level + (usable[s] if var is None else share * val)
            if stored is not None:
                level = stored if level is None else level + stored
        if not sizes and known:
            held = held * (1 - IF.TOL)  # sized to its need by a solve before this one
        if size is not None:
            m.add_constraints(
                (size >= held - fixed_size) if known else (size - held >= -fixed_size),
                name=f"Island-fuel-{b}{tag}",
            )
        elif not known:
            m.add_constraints(
                held <= fixed_size * (1 + IF.TOL), name=f"Island-fuel-{b}{tag}"
            )
        if modelled:
            rhs = xr_series(-fixed_level, coord)
            m.add_constraints(
                (level >= held + rhs) if known else (level - held >= rhs),
                name=f"Island-fuel-level-{b}{tag}",
            )


# ── the hourly island tables (I3a; owner option A, 2026-10-13) ─────────────
#
# gridspine owns the two contracts (``gridspine/schema/island.py``); the
# values come from here, evaluated on a solved network with the same
# definitions as the rows above. The campus study reads the *saved* project,
# where the LP is gone, so everything is computed from the stored results
# (dispatch, p_nom_opt, Generator/Link status, state of charge), never from
# the model. X_u, the late UPS relief, is free in the LP wherever its row
# does not bind, so it is taken at its physical value min(L_it, p_nom_u).


def _solved_nom(n, comp, name, attr="p_nom") -> float:
    frame = getattr(n, _LIST_NAMES[comp])
    if bool(frame.at[name, f"{attr}_extendable"]) and f"{attr}_opt" in frame.columns:
        v = float(frame.at[name, f"{attr}_opt"])
        if np.isfinite(v):
            return v
    return float(frame.at[name, attr])


def _series(frame, name, index, default):
    if name in frame.columns:
        return frame[name].reindex(index).astype(float).fillna(default)
    return pd.Series(float(default), index=index)


def _storage_p(n, name, sns) -> pd.Series:
    """p_s = p_dispatch − p_store, positive when discharging."""
    st = n.storage_units_t
    p = getattr(st, "p", pd.DataFrame())
    if name in p.columns:
        return p[name].reindex(sns).astype(float).fillna(0.0)
    return _series(getattr(st, "p_dispatch", pd.DataFrame()), name, sns, 0.0) - _series(
        getattr(st, "p_store", pd.DataFrame()), name, sns, 0.0
    )


def _solved_soc_before(n, sns, sns_p, name) -> pd.Series:
    """e(t−1) over one period, linked as ``_soc_before`` links it in the LP;
    NaN where the results hold no stored energy (PyPSA's own default for it:
    a battery the solve left empty keeps its zeros)."""
    su = n.storage_units
    cyclic = bool(su.at[name, "cyclic_state_of_charge"])
    multi = isinstance(sns, pd.MultiIndex)
    within = multi and bool(
        su.at[name, "cyclic_state_of_charge_per_period"]
        if cyclic
        else su.at[name, "state_of_charge_initial_per_period"]
    )
    init = float(su.at[name, "state_of_charge_initial"])
    soc = _series(n.storage_units_t.state_of_charge, name, sns, math.nan)
    if soc.isna().all():
        return soc.loc[sns_p]
    if within or not multi:
        s = soc.loc[sns_p]
        prev = s.shift(1)
        prev.iloc[0] = s.iloc[-1] if cyclic else init
        return prev
    prev = soc.shift(1)
    prev.iloc[0] = soc.iloc[-1] if cyclic else init
    return prev.loc[sns_p]


def _period_label(period, sns_p) -> int:
    """The campus tables' period key (``producers/campus.py``): the
    investment period, or the first snapshot's year."""
    if period is not None:
        return int(period)
    first = sns_p[0]
    return int(first.year) if hasattr(first, "year") else 0


#: How a split unit (DC 14b) takes each value column of the unit table from
#: its element: ``additive`` (MW, MWh) scaled by its ``pypsa_share``, so the
#: units sum back to the element; ``state`` copied to every unit. Every
#: column must be listed, so a new one is classified before it is split.
UNIT_COLUMN_SPLIT = {
    "soc_start_mwh": "additive",
    "online": "state",
    "headroom_up_mw": "additive",
    "headroom_down_mw": "additive",
    "p_ups_it_mw": "additive",
    "energy_out_mwh": "additive",
    "energy_in_mwh": "additive",
    "outage_mwh": "additive",
    "outage_mw": "additive",
    "outage_bridge_share": "additive",
}


def _battery_room(n, s, nom, soc, end) -> dict:
    """What battery ``s`` can deliver to its bus above its floor and take from
    it until full, MWh, at its own efficiencies (the terms of the
    grid-forming bridge rows): the less of e(t−1) ``soc`` and e(t) ``end``
    either way, as an outage can start at any moment of the hour. A floor those rows refuse leaves both
    empty: gridspine then assumes them and says so."""
    su, size = n.storage_units.loc[s], nom * float(n.storage_units.at[s, "max_hours"])
    try:
        floor = _e_min_pu(n, s)
    except IslandRefusal:
        return dict.fromkeys(
            ("energy_out_mwh", "energy_in_mwh"), np.full(len(soc), np.nan)
        )
    store = float(su["efficiency_store"])
    return {
        "energy_out_mwh": np.clip(np.minimum(soc, end) - floor * size, 0.0, None)
        * float(su["efficiency_dispatch"]),
        "energy_in_mwh": np.clip(size - np.maximum(soc, end), 0.0, None) / store
        if store > 0.0
        else np.zeros(len(soc)),
    }


def _ride_through_row(n, sns, sns_p, req, l_c, gen, out_mw, storage, in_row) -> dict:
    """The two sides of the ride-through row (a), solved, per hour: what the
    critical load asks beyond the gensets with ``out_mw`` of them out, in the
    hour and over ``sustained_h`` from it, and what the grid-forming ``storage`` can
    deliver at e(t−1) above its floor. The window wraps or stops at the
    period's end as the row's does, by all the stores ``in_row``. Both empty where the row does not apply
    (an uneven step, or a window that is no whole number of steps)."""
    try:
        dt = _step_hours(sns_p)
        steps = req["values"]["sustained_h"] / dt
        if abs(steps - round(steps)) > 1e-9 or round(steps) > len(sns_p):
            raise IslandRefusal("the ride-through window")
    except IslandRefusal:
        return dict.fromkeys(
            ("shortfall_mw", "shortfall_mwh", "ride_through_mwh"), math.nan
        )
    held = np.zeros(len(sns_p))
    for s in storage:
        soc = _solved_soc_before(n, sns, sns_p, s).to_numpy(dtype=float)
        held = (
            held
            + _battery_room(n, s, _solved_nom(n, "StorageUnit", s), soc, soc)[
                "energy_out_mwh"
            ]
        )
    left = (
        sum((g["avail"] * g["nom"] for g in gen.values()), pd.Series(0.0, index=sns_p))
        - out_mw
    )
    lacks = np.clip(l_c.to_numpy(dtype=float) - left.to_numpy(dtype=float), 0.0, None)
    ahead = np.concatenate(
        [
            lacks,
            lacks
            if all(
                bool(n.storage_units.at[s, "cyclic_state_of_charge"]) for s in in_row
            )
            else np.zeros(len(lacks)),
        ]
    )
    window = (
        np.array([ahead[i : i + round(steps)].sum() for i in range(len(lacks))]) * dt
    )
    return {"shortfall_mw": lacks, "shortfall_mwh": window, "ride_through_mwh": held}


def _outage_hours(n, sns_p, req, l_c, gen, out_mw, storage) -> dict:
    """What the outage check reads of one period (``gridspine.static.outage_check``): per hour, the critical load
    and the island's losses beyond the gensets with ``out_mw`` of them out, never more than load and losses
    themselves; the snapshot's length; and whether a window wraps, as the row's does (every ride-through battery
    cyclic)."""
    try:
        dt = _step_hours(sns_p)
    except IslandRefusal:
        dt = math.nan
    load = l_c.to_numpy(dtype=float) + _ride_loss_mw(n, sns_p, req)
    left = sum(
        (g["avail"] * g["nom"] for g in gen.values()), pd.Series(0.0, index=sns_p)
    ).to_numpy(dtype=float)
    wraps = all(bool(n.storage_units.at[s, "cyclic_state_of_charge"]) for s in storage)
    n_p = len(sns_p)
    return {
        "outage_lacks_mw": np.clip(load - (left - out_mw), 0.0, load),
        "outage_step_h": np.full(n_p, dt),
        "outage_wraps": np.full(n_p, 1.0 if wraps else 0.0),
    }


def _start_shares(n, units, gfm, in_row, f0) -> dict:
    """``{battery: share}`` of the start bridge B(t) among the grid-forming ride-through batteries, by the droop
    gain the ``Island-gfm-bridge`` rows split it by, on the solved sizes: the row asks the ride-through
    batteries for the whole of it."""
    k = {
        s: _solved_nom(n, "StorageUnit", s)
        / (units[s]["values"]["droop_pct"] / 100.0 * f0)
        for s in in_row
    }
    total = sum(k.values())
    return {s: (v / total if total > 0.0 else 1.0 / len(k)) for s, v in k.items()}


#: What would let the fuel be judged, where no genset has a fuel bus.
def fuel_check(n, island) -> dict:
    """What a solved plan says of the fuel for ``fuel_autonomy_h``, for the check after the plan:
    ``{"verdict": "pass" | "fail" | "not judged" | "does not apply" | "not asked", "why": words or None}``. The need and the tanks
    are the study's (``_fuel``, without rows); beside them the stored dispatch may not have run a tank down
    below the need in any hour, since an outage starts in any of them."""
    units, req = island["units"], island["requirements"]
    vals = req["values"]
    if vals.get("fuel_autonomy_h") is None:
        return {"verdict": "not asked", "why": None}
    critical = [
        u
        for u, s in units.items()
        if s["kind"] == "load" and s["critical"] and u in n.loads.index
    ]
    gensets = [
        u
        for u, s in units.items()
        if s["kind"] == "genset" and (u in n.generators.index or u in n.links.index)
    ]
    rating = {}
    for g in gensets:
        frame = n.generators if g in n.generators.index else n.links
        unit_mw = units[g]["values"].get("unit_mw")
        if unit_mw is None:
            eff = float(n.links.at[g, "efficiency"]) if frame is n.links else 1.0
            unit_mw = (
                _solved_nom(n, "Generator" if frame is n.generators else "Link", g)
                * eff
            )
        rating[g] = float(unit_mw)
    said: dict[str, list[str]] = {"fail": [], "not judged": []}
    none_runs, assumed = [], []
    for period, sns_p in _periods(n.snapshots):
        try:
            fuel = _fuel(
                n,
                None,
                sns_p,
                units,
                gensets,
                vals,
                critical,
                **_fuel_args(req, rating, int(vals["genset_redundancy_n"])),
            )
        except IslandRefusal as exc:
            said["not judged"].append(str(exc))
            continue
        facts = {"fuel": fuel}
        short = fuel_shortfall(facts) or fuel_enlarged(facts)
        if short:
            said["fail"].append(short)
            continue
        if fuel.get("reason") == NO_GENSETS:
            none_runs.append(
                NO_GENSETS
            )  # no genset, so no fuel to check: the time asked is the whole answer
            continue
        if run_down := _tanks_run_down(n, sns_p, fuel):
            said["fail"].append(run_down)
        elif words := fuel_if_assumed(facts):
            assumed.append(words)  # neither a pass nor a failure (FUEL-TANK-3)
        elif fuel.get("status") in ("not checked", "not requested"):
            said["not judged"].append(fuel.get("why") or fuel.get("reason"))
        elif why := fuel_not_held(facts):
            said["not judged"].append(why)
    for verdict, words in said.items():
        if words:
            return {
                "verdict": verdict,
                "why": ". ".join(map(capital, dict.fromkeys(words))),
            }
    if assumed:
        return {
            "verdict": "not judged",
            "why": " ".join(dict.fromkeys(assumed)),
            "assumed": True,
        }
    if len(none_runs) == len(_periods(n.snapshots)):
        return {
            "verdict": "does not apply",
            "why": "No genset is in service, so there is no fuel to check",
        }
    return {"verdict": "pass", "why": None}


def _tanks_run_down(n, sns_p, fuel) -> str | None:
    """Each fuel bus whose tanks the stored dispatch leaves with less than the need in some hour, in words.
    Only where every tank's level is the model's (``_levels_modelled``): another one is counted as full."""
    from services.adequacy.activity import active_mask

    out = []
    modelled = _levels_modelled(n)
    period = _periods(sns_p)[0][0]
    there = active_mask(n, "Store", "ALL" if period is None else period)
    for bus, b in (fuel.get("buses") or {}).items():
        stores = [
            s for s in n.stores.index[n.stores.bus == bus] if bool(there.get(s, True))
        ]
        if (
            b.get("status") not in ("pass", "row")
            or not stores
            or any(s not in modelled for s in stores)
            or any(s not in n.stores_t.e.columns for s in stores)
        ):
            continue
        level = sum(
            n.stores_t.e[s].reindex(sns_p)
            - _dense(n, "Store", "e_min_pu", sns_p, [s])[s]
            * _solved_nom(n, "Store", s, attr="e_nom")
            for s in stores
        )
        low = float(level.min())
        if not low >= b["need_mwh"] * (1 - IF.TOL) - 1e-9:
            need, have = _mwh(b["need_mwh"], low)
            out.append(
                f"the fuel bus {_named([bus])} needs {need} MWh, and the plan runs its tanks down to "
                f"{have} MWh it can use"
            )
    return ". ".join([out[0], *map(capital, out[1:])]) if out else None


def island_hourly(n, island, unit_ids=None):
    """``(island_unit_hourly, island_hourly)`` for a solved hub network and
    its validated sidecar, as gridspine's contracts (I3a). ``unit_ids`` maps
    a PyPSA name to the campus unit id (default: the PyPSA name), or to
    ``[(unit id, share), ...]`` for an element a DC 14 layout splits over
    several units (``units_by_pypsa_name``): each unit gets its share of the
    element's rows (e(t−1), headroom and a UPS's IT load scaled by it; the
    online state copied), so the units' rows sum back to the element's.

    Per period, hour and scenario, with the I2b/I2c definitions:
    ΔP⁺ = p_imp − Σ_late min(L_it, p_nom), ΔP⁻ = −p_imp + Σ_transferring L_it
    (at 0⁺); M = Σ_online H·u·η·p_nom/cos φ + Σ_VSM H_v·p_nom/pf
    + Σ_droop GFM τ_f·p_nom/(2R) (``seamless`` and ``planned``: the units
    online at 0⁺), and under ``ups_bridged`` the started gensets at N+k;
    ΣK over the GFMs and droop gensets less the k largest genset unit's.
    Per unit: e(t−1), online (u under linearised UC, else the spinning flag),
    headroom both ways, a UPS's IT load, and what a battery can still give
    and take (``_battery_room``)."""
    from services.adequacy.activity import active_mask
    from services.adequacy.demand import solved_demand

    # gridspine's contracts, through the guarded seam (a build without it says so).
    from services.adequacy.island_config import (
        GFM_CONTROLS,
        ISLAND_UNIT_HOURLY_COLUMNS,
        validate_island_hourly,
        validate_island_unit_hourly,
    )

    units, req, f0 = island["units"], island["requirements"], _f0(island)
    vals = req["values"]
    unit_ids = dict(unit_ids or {})

    def shares(x) -> list:
        ids = unit_ids.get(x, x)
        return [(ids, 1.0)] if isinstance(ids, str) else list(ids)

    def unit_frames(key, hours, x, cols) -> list:
        unknown = set(cols) - set(UNIT_COLUMN_SPLIT)
        if unknown:
            raise IslandRefusal(
                f"island_hourly: the unit column(s) {sorted(unknown)} are neither "
                "additive nor a state; classify them in UNIT_COLUMN_SPLIT"
            )
        return [
            pd.DataFrame(
                {
                    "period": key,
                    "hour": hours,
                    "unit_id": uid,
                    **{
                        c: v * share if UNIT_COLUMN_SPLIT[c] == "additive" else v
                        for c, v in cols.items()
                    },
                }
            )
            for uid, share in shares(x)
        ]

    solved = any(
        len(getattr(getattr(n, ts), attr, pd.DataFrame()).columns)
        for ts, attr in (
            ("generators_t", "p"),
            ("storage_units_t", "p"),
            ("storage_units_t", "state_of_charge"),
            ("links_t", "p0"),
        )
    )
    if not solved:
        raise IslandRefusal(
            "the island hourly tables need a solved network; solve the project "
            "and save it first"
        )

    def named(kind, frames, pred=lambda s: True):
        return [
            u
            for u, s in units.items()
            if s["kind"] == kind
            and pred(s)
            and any(u in getattr(n, f).index for f in frames)
        ]

    critical = named("load", ("loads",), lambda s: s["critical"])
    gensets = named("genset", ("generators", "links"))
    bess = named("bess", ("storage_units",))
    gfm = [s for s in bess if units[s].get("control") in GFM_CONTROLS]
    upss = named("ups", ("storage_units",))
    committed, _ = uc_gensets(n, island, gensets)
    k = int(vals["genset_redundancy_n"])
    pcc = _pcc_links(n)
    sns = n.snapshots
    unit_rows, hour_rows = [], []

    def spec(x):
        return units[x]["values"]

    for period, sns_p in _periods(sns):
        label = "ALL" if period is None else period
        on = lambda comp, x: bool(active_mask(n, comp, label).get(x, True))  # noqa: E731
        g_p = [g for g in gensets if on(_genset_out(n, g)[0], g)]
        gfm_p = [s for s in gfm if on("StorageUnit", s)]
        ups_p = [u for u in upss if on("StorageUnit", u)]
        hours = np.arange(len(sns_p))
        key = _period_label(period, sns_p)
        loads = solved_demand(n).loc[sns_p]  # as the import below, with its growth
        l_c = loads[critical].sum(axis=1) if critical else pd.Series(0.0, index=sns_p)

        def it_load(u):
            it = [x for x in units[u]["it_load"] if x in loads.columns]
            return loads[it].sum(axis=1) if it else pd.Series(0.0, index=sns_p)

        # The gensets: output, online share and nominal output, per hour.
        gen = {}
        for g in g_p:
            comp, eta = _genset_out(n, g)
            ts = n.generators_t if comp == "Generator" else n.links_t
            p = _series(ts.p if comp == "Generator" else ts.p0, g, sns_p, 0.0) * eta
            status = getattr(ts, "status", pd.DataFrame())
            if (
                g in committed and g in status.columns
            ):  # none stored: the solve committed nothing
                u = _series(status, g, sns_p, 1.0)
            else:
                u = pd.Series(1.0 if units[g]["spinning"] else 0.0, index=sns_p)
            avail = n.get_switchable_as_dense(comp, "p_max_pu", sns_p)[g]
            gen[g] = {
                "p": p,
                "u": u,
                "nom": _solved_nom(n, comp, g) * eta,
                "avail": avail,
            }

        # (I2b) the steps, numerically.
        p_imp = pd.Series(0.0, index=sns_p)
        for name in pcc["import"]:
            if on("Link", name):
                p_imp += float(n.links.at[name, "efficiency"]) * _series(
                    n.links_t.p0, name, sns_p, 0.0
                )
        for name in pcc["export"]:
            if on("Link", name):
                p_imp -= _series(n.links_t.p0, name, sns_p, 0.0)
        joins = max((spec(g)["start_s"] + spec(g)["sync_s"] for g in g_p), default=0.0)
        late = [
            u
            for u in ups_p
            if units[u]["transfers_on_islanding"]
            and g_p
            and spec(u)["walk_in_s"] >= joins
        ]
        transferring = [u for u in ups_p if units[u]["transfers_on_islanding"]]
        dp_up = p_imp - sum(
            (np.minimum(it_load(u), _solved_nom(n, "StorageUnit", u)) for u in late),
            pd.Series(0.0, index=sns_p),
        )
        dp_down = -p_imp + sum(
            (it_load(u) for u in transferring), pd.Series(0.0, index=sns_p)
        )

        # (d) M at 0⁺, and under ups_bridged; (e) ΣK.
        m_gfm = 0.0
        for s in gfm_p:
            nom = _solved_nom(n, "StorageUnit", s)
            m_gfm += (
                spec(s)["H_v_s"] / spec(s)["pf_rated"] * nom
                if units[s]["control"] == "gfm_vsm"
                else spec(s)["tau_f_s"] * nom / (2.0 * spec(s)["droop_pct"] / 100.0)
            )
        m_instant = pd.Series(m_gfm, index=sns_p)
        for g in g_p:
            m_instant += (
                spec(g)["H_s"] / spec(g)["cos_phi_r"] * gen[g]["u"] * gen[g]["nom"]
            )
        unit_mw = {
            g: (
                float(spec(g)["unit_mw"])
                if spec(g).get("unit_mw") is not None
                else gen[g]["nom"]
            )
            for g in g_p
        }
        m_bridged = sum(
            spec(g)["H_s"] / spec(g)["cos_phi_r"] * gen[g]["nom"] for g in g_p
        ) - k * max(
            (spec(g)["H_s"] * unit_mw[g] / spec(g)["cos_phi_r"] for g in g_p),
            default=0.0,
        )
        droop_g = [g for g in g_p if units[g]["governor"] == "droop"]
        k_sum = (
            sum(
                _solved_nom(n, "StorageUnit", s) / (spec(s)["droop_pct"] / 100.0 * f0)
                for s in gfm_p
            )
            + sum(gen[g]["nom"] / (spec(g)["droop_pct"] / 100.0 * f0) for g in droop_g)
            - k
            * max(
                (unit_mw[g] / (spec(g)["droop_pct"] / 100.0 * f0) for g in droop_g),
                default=0.0,
            )
        )

        outage = _outage_hours(
            n,
            sns_p,
            req,
            l_c,
            gen,
            k * max(unit_mw.values(), default=0.0),
            [s for s in req["ride_through_storage"] if on("StorageUnit", s)],
        )
        in_row = [s for s in gfm_p if s in req["ride_through_storage"]]
        # B(t), as ``_instant_rows`` gives it to the energy row: only "seamless" holds one.
        start_mwh = (
            (dp_up.clip(lower=0.0) * joins / 3600.0).to_numpy(dtype=float)
            if in_row
            else np.zeros(len(sns_p))
        )
        start_share = _start_shares(n, units, gfm_p, in_row, f0)

        def outage_cells(s):
            if s not in req["ride_through_storage"]:
                return dict.fromkeys(
                    ("outage_mwh", "outage_mw", "outage_bridge_share"), nan
                )
            nom = _solved_nom(n, "StorageUnit", s)
            soc = _solved_soc_before(n, sns, sns_p, s).to_numpy(dtype=float)
            rating = nom * n.get_switchable_as_dense("StorageUnit", "p_max_pu", sns_p)[
                s
            ].to_numpy(dtype=float)
            return {
                "outage_mwh": _battery_room(n, s, nom, soc, soc)["energy_out_mwh"],
                "outage_mw": rating,
                "outage_bridge_share": np.full(len(sns_p), start_share.get(s, 0.0)),
            }

        ride = _ride_through_row(
            n,
            sns,
            sns_p,
            req,
            l_c,
            gen,
            k * max(unit_mw.values(), default=0.0),
            [s for s in gfm_p if s in req["ride_through_storage"]],
            [s for s in req["ride_through_storage"] if on("StorageUnit", s)],
        )
        for sc in req["scenarios"]:
            m = m_bridged if sc == "ups_bridged" else m_instant
            hour_rows.append(
                pd.DataFrame(
                    {
                        "period": key,
                        "hour": hours,
                        "scenario": sc,
                        "dp_up_mw": dp_up.to_numpy(dtype=float),
                        "dp_down_mw": dp_down.to_numpy(dtype=float),
                        "inertia_mws": np.broadcast_to(
                            np.asarray(m, dtype=float), len(sns_p)
                        ).copy(),
                        "k_mw_per_hz": float(k_sum),
                        "critical_load_mw": l_c.to_numpy(dtype=float),
                        **ride,
                        **outage,
                        "outage_bridge_mwh": start_mwh
                        if sc == "seamless"
                        else np.zeros(len(sns_p)),
                    }
                )
            )

        nan = np.full(len(sns_p), np.nan)
        for g in g_p:
            d = gen[g]
            p_min = spec(g).get("p_min_pu")
            if p_min is None:
                comp = _genset_out(n, g)[0]
                p_min = float(getattr(n, _LIST_NAMES[comp]).at[g, "p_min_pu"])
            up = (d["u"] * d["avail"] * d["nom"] - d["p"]).clip(lower=0.0)
            down = (d["p"] - d["u"] * p_min * d["nom"]).clip(lower=0.0) * (d["u"] > 0)
            unit_rows += unit_frames(
                key,
                hours,
                g,
                {
                    "soc_start_mwh": nan,
                    "online": d["u"].to_numpy(dtype=float),
                    "headroom_up_mw": up.to_numpy(dtype=float),
                    "headroom_down_mw": down.to_numpy(dtype=float),
                    "p_ups_it_mw": nan,
                    "energy_out_mwh": nan,
                    "energy_in_mwh": nan,
                    **outage_cells(g),
                },
            )
        for s in [x for x in bess if on("StorageUnit", x)] + ups_p:
            soc = _solved_soc_before(n, sns, sns_p, s).to_numpy(dtype=float)
            if s in ups_p:
                row = {
                    "online": nan,
                    "headroom_up_mw": nan,
                    "headroom_down_mw": nan,
                    "p_ups_it_mw": it_load(s).to_numpy(dtype=float),
                    "energy_out_mwh": soc
                    * float(n.storage_units.at[s, "efficiency_dispatch"]),
                    "energy_in_mwh": nan,
                }
            else:
                nom = _solved_nom(n, "StorageUnit", s)
                p_s = _storage_p(n, s, sns_p)
                row = {
                    "online": np.ones(len(sns_p)),
                    "headroom_up_mw": (nom - p_s).to_numpy(dtype=float),
                    "headroom_down_mw": (p_s + nom).to_numpy(dtype=float),
                    "p_ups_it_mw": nan,
                    **_battery_room(
                        n,
                        s,
                        nom,
                        soc,
                        _series(n.storage_units_t.state_of_charge, s, sns, math.nan)
                        .loc[sns_p]
                        .to_numpy(dtype=float),
                    ),
                }
            unit_rows += unit_frames(
                key, hours, s, {"soc_start_mwh": soc, **row, **outage_cells(s)}
            )
    unit_df = (
        pd.concat(unit_rows, ignore_index=True)
        if unit_rows
        else pd.DataFrame(columns=list(ISLAND_UNIT_HOURLY_COLUMNS))
    )
    return (
        validate_island_unit_hourly(unit_df),
        validate_island_hourly(pd.concat(hour_rows, ignore_index=True)),
    )
