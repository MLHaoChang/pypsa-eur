"""The asset-sizing loop runner (AS-06, `.scratch/asset-sizing-loop/issues/06-sizing-loop-runner.md`).

Wires `services.adequacy.sizing_loop.run_sizing_loop` to real solves and the forward checks:

* **solve**: one LP on a private copy of the network, through the project solve's own extra_functionality chain
  (`solver_service.build_lp_chain`: user code, curtailment cost, capex budget, ENS cap, import-energy cap, reserve
  margin, island, the AS rows, commercial bindings, objective scale), after the commercial layer (AS-20:
  `apply_commercial_for_solve`, undone after the round, never committed), the energization schedule and the
  modelling assumptions are applied to the copy, and `n.optimize`. Not `run_simulation`: that publishes a sizing
  record, a DSR commit, commercial terms and solve state for the open project, and the loop must leave the
  project as it found it. The runner writes nothing of the caller's network or config; applying a result is
  AS-10's job. Settings whose pre-solve step the copy does not reproduce are refused by name (`refusals`):
  commercial terms other than a per-hour energy tariff, Capacity > sizing off. What the loop
  does not follow is named in `basis_note`:
  a rolling, myopic or SCLOPF solve (the loop sizes one full-horizon LP), unit commitment and the project's
  solver options, and a missing tsam (the inner rounds then solve, and are labelled, full year). The transforms'
  restores run once that round's forward checks are done (the last round's after the sheet), so one solved copy is
  alive at a time and the open project's transient rows are left as found; the loop marks and clears them on a private `solving_context`, never the project's. A stop request lands between rounds and
  inside a solve: `runtime._AbortWatcher` interrupts a running LP, and the loop ends `aborted`. Inner rounds solve a tsam-reduced year (`services.time_aggregation_service`, the limited-foresight
  clustering, with `SolverConfig.lf_*`); the final solve is the full year, and its forward pass gives the verdict.
* **forward**: the checks on the solved, fixed capacities. Each is a scalar check with gridspine or the AS
  helpers:

  - transformer: peak flow / pf rounded up to the library sizes the link's limits allow (`_allowed_sizes`); a
    frozen size that the flow outgrows, or a flow past the largest allowed size, cuts the import flow. A frozen
    size is held by equal bounds, so its cost stays in the objective and in the capex budget (E8-01, E8-02). A
    link the user fixed is an existing transformer: never resized, held to its own rating (`_built_rating`);
  - pq: the exact PQ circle of each PCS (`gridspine.static.campus_reactive.pcs_s_mva`) plus the STATCOM,
    against the worst hour's need; a shortfall raises the PQ margin;
  - escr: (S_sc + credit x GFM MVA) / P_n; a shortfall raises the GFM floor, or is unresolved without a GFM store;
  - smoothing: sum P_sm and E_sm against the AS-03 floors of the envelope (`floors_from_envelope`);
  - torsional (DC study-chain 08, only when the campus gives torsional bands): `_torsional`;
  - pst: gridspine's analytic Pst on the AS-04 voltage-form step with the Q_dyn the steady need leaves
    (`campus_reactive.statcom_split`), S_sc,min = S_k'' / c; a breach tightens the Pst row
    (`sizing_cuts.tightened_pst_rhs`);
  - harmonics: an optional filter-cost callable, never a cut;
  - campus_flow, campus_reactive, grid_readiness, gfm_tuning: optional adapters that need a campus model;
    one not given is named as not run.

After a converged run the AS-07 control-settings sheet is built from the final solve, while its model is still
attached, and written next to `dyr_path` when one is given.

Assumed values, marked as such (SAGC-1): tan phi_swing 0.1 (the GPU load's reactive swing per MW needs vendor
data), X/R 4 (`flicker_inputs.DEFAULT_XR`) unless the project enters its PoC X/R (`project_inputs`, AS-17b), the
GFM fault-current credit 1.2 pu, ESCR >= 3.
"""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import logging
import math
import threading
from typing import Callable

import numpy as np
import pandas as pd

from services import load_reactive
from services.adequacy import bess_four_stage as bfs
from services.adequacy import sizing_loop as sl
from services.adequacy.demand import loads_in_service, loads_off, loads_off_note
from services.adequacy.flicker_inputs import DEFAULT_XR, XR_ASSUMED
from services.solver import sizing_cuts as sc
from services.solver.envelope_floors import (BUILD_ONE_EARLIER, BY_PERIOD, _flagged, floors_from_envelope, has_smoothing_battery,
                                             least_smoothing, marked_out_of_service, smoothing_held, periods_without_smoothing,
                                             phases_by_period, smoothing_reaches, swing_note)
from services.solver import built_rings, inactive_parts, open_branches
from services.solver.load_smoothing_store import floors_with_smoothing
from services.solver.pcs_statcom import (
    hours_in,
    pcs_statcom_tags,
    periods_of,
    solution,
    standing,
    stands,
    store_stands,
)
from services.solver.run_deadline import one_run
from services.solver.runtime import _AbortWatcher
from services.solver.torsional_bands import ASSUMED_INPUTS
from services.solver.vintage_store import _frozen_vintage_store

inactive_parts.install()
open_branches.install()

logger = logging.getLogger(__name__)

#: The checks that need a campus model; each runs only through an adapter the caller supplies.
CAMPUS_CHECKS = ("campus_flow", "campus_reactive", "grid_readiness", "gfm_tuning")
# The note on a campus check skipped because the project has no campus model (not applicable, not unjudged).
NO_CAMPUS_MODEL = "needs a campus model"
#: The load's reactive swing per MW of active swing when the envelope gives none. Assumed: needs vendor data.
TAN_PHI_SWING_ASSUMED = 0.1
#: Fault-current credit per MVA of grid-forming converter, pu (assumed).
GFM_CREDIT = 1.2
ESCR_MIN = 3.0
#: Where `SizingInputs.xr` came from (AS-17b): the request's own, the project's `poc_xr`, or `DEFAULT_XR`.
XR_SOURCE_REQUEST, XR_SOURCE_PROJECT, XR_SOURCE_ASSUMED = "request", "project", "assumed"
XR_SOURCES = (XR_SOURCE_REQUEST, XR_SOURCE_PROJECT, XR_SOURCE_ASSUMED)
#: DC chain 25: how the inner rounds commit units. "project": as the project solve does (`solver_service.plan_uc`
#: and `full_solve_uc`: process and island UC keywords, MIP gap and time limit). "relaxed": the speed path, the
#: inner rounds solve linearised UC and the full-year solve commits as the project does.
UC_INNER = ("project", "relaxed")
#: A row's `info["uc"]`: how its solve committed units.
UC_NONE, UC_BINARY, UC_LINEARISED, UC_RELAXED = "none", "binary", "linearised", "relaxed"
#: What every result's sizes rest on, before the per-setting lines of `basis_lines`.
BASIS_NOTE = ("the loop's LP matches the project solve's: the same extra_functionality chain "
              "(solver_service.build_lp_chain), energization and modelling assumptions, on a private copy")


#: The only `commercial` keys with no effect on a solve's LP: the PoC link and timezone are read by the
#: connection agreement and the price adders, the site party by contract checks, and the value flows,
#: the CO2 price path and the purchases a product is compared with only after the solve (participants, results,
#: finance case); `test_sizing_loop_commercial` holds the last two against the project's solve. An allowlist: any other truthy key
#: (a contract, connection, price ref, a key added later) refuses (GK A, #1711).
COMMERCIAL_NO_LP_KEYS = frozenset({"co2_price", "poc_link", "reference_purchases", "site_party", "timezone",
                                   "value_flows"})
#: The `commercial` keys the loop applies itself, per solve, as the project solve does (AS-20): the import tariff,
#: admitted while its LP terms are per-hour energy adders (`_tariff_refusals`).
COMMERCIAL_APPLIED_KEYS = frozenset({"import_tariff", "import_tariff_id", "import_tariff_ref"})
_COMMERCIAL_LINE = ("sizing loop: commercial bindings are set on this project and are not applied to the loop "
                    "(the PoC price writer and connection agreement run only in a project solve)")


def _tariff_refusals(commercial: dict) -> list[str]:
    """The tariff items the loop cannot carry: its inner rounds solve a reduced year, so a month's peak or volume
    and a year's capacity peak are not the project's. Per-hour energy adders land on the kept hours as they are."""
    from pydantic import ValidationError

    from models.commercial import CommercialConfig
    from services.commercial import lp_bindings as lp

    try:
        cfg = CommercialConfig.model_validate(commercial)
    except ValidationError as exc:
        first = exc.errors()[0]
        return [f"sizing loop: commercial bindings are set on this project and cannot be read "
                f"({'.'.join(str(x) for x in first['loc'])}: {first['msg']})"]
    out = []
    for what, items in (("demand charges", lp.demand_lp_items(cfg)), ("tiered energy rates", lp._energy_tiered(cfg)),
                        ("capacity charges", lp.capacity_lp_items(cfg))):
        if items:
            out.append(f"sizing loop: the import tariff's {what} ({', '.join(i.id for i in items)}) are not "
                       "applied to the loop: its inner rounds solve a reduced year, so a month's peak or volume and "
                       "a year's capacity peak are not the project's")
    return out


def refusals(config) -> list[str]:
    """One line per project setting whose pre-solve step the loop does not reproduce on its copy."""
    out = []
    commercial = getattr(config, "commercial", None)
    if commercial:
        if not isinstance(commercial, dict) or any(
                v for k, v in commercial.items() if k not in COMMERCIAL_NO_LP_KEYS | COMMERCIAL_APPLIED_KEYS):
            out.append(_COMMERCIAL_LINE)
        elif any(commercial.get(k) for k in COMMERCIAL_APPLIED_KEYS):
            out.extend(_tariff_refusals(commercial))
    if getattr(config, "fixed_sizes", "off") != "off":
        out.append("sizing loop: Capacity > sizing is off for this project; the loop sizes, so turn sizing on")
    if _linked_days(config):
        # The linked days chain storage within one full-horizon LP (DC-CHAIN-D5); a rolling, myopic or SCLOPF
        # project would read them as a time base its own solve never uses.
        mode = getattr(config, "solve_strategy", "full")
        if mode in ("rolling", "myopic"):
            out.append(f"sizing loop: the linked representative days (lf_time_base monthly_linked) are for a "
                       f"full-horizon solve; this project solves {mode}")
        if getattr(config, "sclopf", False):
            out.append("sizing loop: the linked representative days (lf_time_base monthly_linked) are not combined "
                       "with security-constrained (SCLOPF) solves")
    from services.solver.cfe_constraint import LABEL as _CFE_LABEL
    from services.solver.cfe_constraint import CfeShareRefusal
    from services.solver.cfe_constraint import target_of as _cfe_target

    try:
        cfe = _cfe_target(config)
    except CfeShareRefusal as exc:
        out.append(f"sizing loop: {exc}")
        cfe = None
    if cfe is not None:
        out.append(f"sizing loop: the {_CFE_LABEL.lower()} ({cfe * 100:g} % hourly matched) is set for this "
                   "project; the loop's inner rounds solve a reduced year, where an hourly-matched share is "
                   "not the project's, so unset the target to run the loop")
    return out


def _linked_days(config) -> bool:
    return str(getattr(config, "lf_time_base", "clustered")) == "monthly_linked"


def linked_days_line(config, info: dict) -> str:
    """The `basis_note` line of reduced rounds on the linked representative days, from the reduction `info` of a
    round (`reduce_year`): the day count and hours are the network's, not a calendar year's."""
    pick = "peak-load day" if getattr(config, "lf_day_selection", "medoid") == "peak_load" else "medoid day"
    link = ("storage SOC chained day to day" if getattr(config, "lf_linkage", True)
            else "linkage off: each day's storage cycles on its own")
    days, hours = int(info["typical_periods"]), float(info["hours"])
    return (f"inner rounds solve {days} linked representative day{'s' if days != 1 else ''} (one {pick} per "
            f"month, {hours:g} h, weighted by the month's days; {link}); unit commitment, ramp limits, the island "
            "rows and the envelope SOC terms run on from one representative day's last step into the next day's "
            "first, and a day's repeats within its month are not joined to each other; the final round solves "
            "the full year")


def basis_lines(config, network=None) -> list[str]:
    """One line per project solve option the loop's single full-horizon LP does not follow."""
    out = []
    mode = getattr(config, "solve_strategy", "full")
    if mode in ("rolling", "myopic"):
        out.append(f"the project solves {mode}; the loop sizes one full-horizon LP")
    if getattr(config, "sclopf", False):
        out.append("the project solves security-constrained (SCLOPF); the loop sizes the plain LOPF")
    if (getattr(config, "extra_functionality_code", "") or "").strip():
        out.append("the project's extra_functionality code is applied in the loop")
    if network is not None:
        from services.solver import process_uc

        gens, links = process_uc.committable_counts(network)
        if gens or links:
            k = gens + links
            out.append(f"The {_plural(k, 'committable unit')} {'is' if k == 1 else 'are'} committed as the project "
                       f"solve commits {'it' if k == 1 else 'them'}, with its unit-commitment settings, MIP gap and "
                       "time limit. On the reduced year, start-ups and minimum up and down times across "
                       "representative-period joins are approximate.")
    from services.solver import scuc

    if scuc.enabled(config):
        out.append("Every solve includes the generator-contingency rows (SCUC), as the project solve does.")
    if getattr(config, "solver_options", None) or not getattr(config, "presolve_enabled", True):
        out.append("the project's solver and presolve options are not merged; the loop uses its own solver_options")
    return out


#: A failed row's `kind` when its MIP hit the time limit with no incumbent (GK A U5).
KIND_MIP_NO_INCUMBENT = "mip_time_limit_no_incumbent"


def _plural(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "s")


def _who(row: dict) -> str:
    return {"full_year": "Full year", "library_sizes": "Library sizes"}.get(
        row.get("basis"), f"Round {row.get('round')}")


def _label_uc(out: dict, inp: SizingInputs, config=None) -> None:
    """DC chain 25: `uc_inner`, the verdict row's `committed` units and its `committed_basis` (`UC_*`), and
    `uc_lines` for the basis note. GK A U5: each MIP stop is a basis sentence per solve, and the verdict says the
    MIP stopped early; a time limit with no incumbent is the failed verdict's own sentence. U4: a verdict whose
    units were committed only relaxed says so in the verdict itself. Wording: UX (48) on #2691."""
    out["uc_inner"] = inp.uc_inner
    rows = list(out.get("rounds", []))
    if out.get("final") and all(out["final"] is not r for r in rows):   # `final` is the verdict row: a round or
        rows.append(out["final"])                                        # the full-year solve's
    solved = [r for r in rows if "uc" in (r.get("info") or {})]
    basis = (out.get("final") or {}).get("info") or {}           # the verdict row's own solve, never an earlier one
    out["committed_basis"] = basis.get("uc")
    out["committed"] = basis.get("committed")
    lines = []
    stops = [r for r in rows if (r.get("info") or {}).get("mip")]
    for r in stops:
        lines.append(f"{_who(r)}: {r['info']['mip']}.")
    if stops:
        out["verdict"] = (f"{out['verdict']}. The MIP stopped before proving optimality in "
                          f"{_plural(len(stops), 'solve')}. The basis note names each.")
    last = out.get("final") or {}
    if out.get("status") == "failed" and last.get("kind") == KIND_MIP_NO_INCUMBENT:
        limit = float(getattr(config, "mip_time_limit_s", 0) or 0)
        who = {"full_year": "the full-year solve", "library_sizes": "the solve at the library sizes"}.get(
            last.get("basis"), f"round {last.get('round')}")
        out["verdict"] = f"Failed: {who} found no feasible solution before the {limit:g} s MIP time limit."
    if out["committed_basis"] == UC_RELAXED and out.get("status") != "failed":
        out["verdict"] = (f"{out['verdict']}. Unit commitment was relaxed for speed, so committed-unit results are "
                          "linearised, not binary.")
    if inp.uc_inner == "relaxed" and any(r["info"].get("uc") == UC_RELAXED for r in solved):
        lines.append("The inner rounds use relaxed unit commitment for speed. The full-year solve commits the units "
                     "as the project solve does.")
    out["uc_lines"] = lines


def _join_basis(lines: list[str]) -> str:
    """The basis note: lines joined by "; ", or by a space after a line that ends a sentence (GK A nit on #2691)."""
    out = ""
    for line in lines:
        out = line if not out else f"{out}{' ' if out.endswith('.') else '; '}{line}"
    return out


def _tsam_available() -> bool:
    try:
        import tsam  # noqa: F401
    except ImportError:
        return False
    return True


class SizingLoopRefusal(ValueError):
    """The network or inputs cannot carry the sizing loop."""


class TransformerSizesRefusal(SizingLoopRefusal):
    """No entered transformer size fits the link. Its text is a whole sentence for the user: the comparison route
    shows it as it is, and the form's link to the field reads its opening words."""


@dataclasses.dataclass
class SizingInputs:
    """What the loop needs beyond the network. `envelope` is a `dynamic_envelope` result (its `phases` and `max`).
    `xr` is the PoC X/R; with none, `DEFAULT_XR` (assumed). `xr_source` says where it came from: "request" (the
    caller's own), "project" (the project's `poc_xr`, set only by `project_inputs`) or "assumed".
    `harmonics(n, sizes)` and each `campus` adapter `(n, result)` read the solved round: n.* results are in EUR
    (objective scale reversed); n.model duals and n.model.objective.value stay in solver scale."""

    link: str
    envelope: dict
    ramp_mw_per_min: float
    sk_mva: float
    pst_limit: float
    transformer_library_mva: tuple
    xr: float | None = None
    xr_source: str | None = None
    tan_phi_swing: float | None = None
    escr_min: float = ESCR_MIN
    gfm_credit: float = GFM_CREDIT
    p_n_mw: float | None = None
    reduce: bool = True
    #: DC chain 25: `UC_INNER`; "relaxed" needs `reduce` (its full-year solve is what commits binary).
    uc_inner: str = "project"
    harmonics: Callable | None = None
    campus: dict = dataclasses.field(default_factory=dict)
    dyr_path: str | None = None
    #: DC chain 07: `{power_floor_mw, energy_floor_mwh}` a current smoothing run simulated
    #: (`load_smoothing_store.smoothing_floors`); each raises its closed-form floor (`sizing_floor`). None: the
    #: closed form alone.
    simulated_floors: dict | None = None
    #: DC chain 19, read only by the BESS requirement table (`bess_four_stage`), never by a solve: the
    #: `dc_backup.size_bess` result, the issue 17 availability target (a fraction) and one string's reliability.
    backup_sizing: dict | None = None
    availability_target: float | None = None
    string_reliability: bfs.StringReliability | None = None
    #: DC chain 19 PR 2: why a stage-4 input could not be read from the project (`bess_stage4_inputs`); the
    #: table's `notes` carry them.
    bess_input_notes: list = dataclasses.field(default_factory=list)
    #: The study-basis criterion `availability_target` was converted from (`bess_stage4_inputs`).
    availability_basis: dict | None = None
    #: DC 20 follow-up (c): the RAM stage's `constraints_out` rows; the caller reads them from a fresh record only
    #: (`frontier.ram_for_study`, issue 17 R3; the comparison route refuses them in a request). Issue 17's exchange, as
    #: `run_frontier_sweep(ram_rows=)` takes them). The firm-floor row's `k` raises `firm_power_k` for every
    #: solve (`coupling.with_ram_k`), never lowers it. Empty: the config's own k alone.
    ram_rows: tuple = ()
    #: DC study-chain 08: the campus's torsional bands against the current smoothing run
    #: (`load_smoothing_store.project_smoothing`); None: the campus gives no bands, and no ``torsional`` check runs.
    torsional: dict | None = None
    #: Whether the link's `pq_s_n_mva` is an assumed value and not typed or saved: set by the comparison route from
    #: `intent_inputs.resolve`'s sources, never by a request (`project_inputs`). An existing transformer's check says so.
    rating_assumed: bool = False

    def __post_init__(self):
        if self.xr is None:
            self.xr, self.xr_source = DEFAULT_XR, XR_SOURCE_ASSUMED
        elif self.xr_source is None:
            self.xr_source = XR_SOURCE_REQUEST
        if self.xr_source not in XR_SOURCES:
            raise SizingLoopRefusal(f"xr_source must be one of {', '.join(XR_SOURCES)}, got {self.xr_source!r}")
        if self.uc_inner not in UC_INNER:
            raise SizingLoopRefusal(f"uc_inner must be one of {', '.join(UC_INNER)}, got {self.uc_inner}")
        if self.uc_inner == "relaxed" and not self.reduce:
            # GK A U4: a relaxed verdict is never certified; only the full-year solve after reduced rounds commits.
            raise SizingLoopRefusal("uc_inner relaxed needs reduce on: the full-year solve after the reduced rounds "
                                    "is what commits the units as the project does")
        if isinstance(self.string_reliability, dict):           # a request body's JSON
            try:
                self.string_reliability = bfs.StringReliability(**self.string_reliability)
            except TypeError as exc:
                raise SizingLoopRefusal(f"string_reliability needs q, mttr_hours and source ({exc})") from None


# ── inputs ──────────────────────────────────────────────────────────────────


def _request_xr(v) -> float:
    """A request's `xr` as a float: a number, or a string that reads as one ("2" → 2.0). A bool, a string that is
    not a number or anything else is refused with the reason, so a typed-wrong value never reaches the Pst check."""
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise SizingLoopRefusal(f"xr must be a number, got {type(v).__name__}")
    try:
        return float(v)
    except ValueError:
        raise SizingLoopRefusal("xr must be a number, got a text that is not one") from None


def project_inputs(inputs: dict, project_dir) -> dict:
    """`inputs` (the `SizingInputs` fields) for a run on the project at `project_dir`, with the PoC X/R resolved:
    the request's own `xr`, else the project's (AS-17 `poc_xr`), else `DEFAULT_XR` (assumed). Each path still
    goes through `_check_inputs`. `xr_source` is the server's to set, so a request carrying one is refused.
    `inputs` is not changed."""
    from services.project_settings import poc_xr

    if "xr_source" in inputs:
        raise SizingLoopRefusal("xr_source is not an input: it is set from where the X/R comes from")
    if "rating_assumed" in inputs:
        raise SizingLoopRefusal("rating_assumed is not an input: it is set from where the transformer rating comes from")
    if inputs.get("xr") is not None:
        return {**inputs, "xr": _request_xr(inputs["xr"]), "xr_source": XR_SOURCE_REQUEST}
    xr = poc_xr(project_dir)
    if xr is None:
        return {**inputs, "xr": None, "xr_source": XR_SOURCE_ASSUMED}
    return {**inputs, "xr": xr, "xr_source": XR_SOURCE_PROJECT}


def xr_note(inp: SizingInputs) -> str:
    """The X/R the Pst check used, and where it came from."""
    words = {XR_SOURCE_REQUEST: "given for this run", XR_SOURCE_PROJECT: "entered for the project",
             XR_SOURCE_ASSUMED: XR_ASSUMED}[inp.xr_source]
    return f"X/R {inp.xr:g} ({words})"


def _envelope_max(env: dict) -> dict:
    mx = env.get("max") or {}
    for key in ("swing_mw", "oscillation_amplitude_mw", "oscillation_period_s"):
        if mx.get(key) is None:
            raise SizingLoopRefusal(f"the envelope's max has no {key}")
    return mx


def _check_inputs(n, inp: SizingInputs) -> None:
    if inp.link not in n.links.index:
        raise SizingLoopRefusal(f"link {inp.link} is not in the network")
    _, links = pcs_statcom_tags(n)
    if links is None or inp.link not in links.index:
        raise SizingLoopRefusal(f"link {inp.link} carries no AS-05 PQ tags; the PQ and Pst checks need them")
    sized = _built_rating(n, inp) is None                     # an existing transformer reads no size typed
    if sized and not inp.transformer_library_mva:
        raise SizingLoopRefusal("the transformer library is empty")
    if sized and not _allowed_sizes(n, inp):
        lo, hi = _size_limits(n, inp.link)
        limits = f"{lo:g} to {hi:g} MW" if math.isfinite(hi) else f"{lo:g} MW or more"
        raise TransformerSizesRefusal(
            f"None of the transformer sizes ({', '.join(f'{s:g}' for s in sorted(inp.transformer_library_mva))} MVA) "
            f"fits the capacity limits of the link “{inp.link}” ({limits}). Enter a size within the limits, or change "
            "the link's limits.")
    for name, v in (("sk_mva", inp.sk_mva), ("pst_limit", inp.pst_limit), ("ramp_mw_per_min", inp.ramp_mw_per_min),
                    ("xr", inp.xr)):
        if not (math.isfinite(float(v)) and float(v) > 0):
            raise SizingLoopRefusal(f"{name} must be > 0, got {v}")
    if float(_envelope_max(inp.envelope)["oscillation_period_s"]) <= 0:
        raise SizingLoopRefusal("the envelope's oscillation period must be > 0")
    if inp.uc_inner == "relaxed":
        from services.solver import process_uc

        process_uc.refuse_linearised_modular(n, {"linearized_unit_commitment": True}, error=SizingLoopRefusal)


# ── the reduced year ────────────────────────────────────────────────────────


class _PeriodView:
    """The single-period MultiIndex view `aggregate_period_snapshots` reads (snapshots, load and availability
    profiles, objective weights), over a network without investment periods. Snapshots that are not timestamps
    (a RangeIndex) are read as hourly, so tsam's step length is an hour, not a nanosecond."""

    def __init__(self, n):
        sns = n.snapshots
        self.timesteps = sns if isinstance(sns, pd.DatetimeIndex) else pd.date_range("2001-01-01", periods=len(sns),
                                                                                     freq="h")
        idx = pd.MultiIndex.from_product([[0], self.timesteps], names=["period", "timestep"])
        self.snapshots = idx
        self.snapshot_weightings = pd.DataFrame(n.snapshot_weightings.to_numpy(), index=idx,
                                                columns=n.snapshot_weightings.columns)
        self.loads_t = _Frames(p_set=_reindex(n.loads_t.p_set, idx))
        self.generators_t = _Frames(p_max_pu=_reindex(n.generators_t.p_max_pu, idx))


class _Frames:
    def __init__(self, **frames):
        self.__dict__.update(frames)


def _reindex(frame: pd.DataFrame, idx: pd.MultiIndex) -> pd.DataFrame:
    out = frame.copy()
    out.index = idx[: len(out)] if len(out) == len(idx) else idx[:0]
    return out


def _forget(view) -> None:
    """Drop the clustering cache's entries for `view`: they are keyed by id(view), which a later object may reuse
    once this one is freed."""
    from services import time_aggregation_service as tas

    with tas._cache_lock:
        for key in [k for k in tas._cache if k[0] == id(view)]:
            del tas._cache[key]


def reduce_year(n, config) -> tuple[object, dict]:
    """A copy of `n` on tsam's representative snapshots, weighted to the full year, and `{"snapshots",
    "of", "typical_periods"}`. Falls back to the full year where the limited-foresight clustering does."""
    from services.time_aggregation_service import aggregate_period_snapshots

    if isinstance(n.snapshots, pd.MultiIndex):
        raise SizingLoopRefusal("the sizing loop solves one investment period; run the periods myopically")
    view = _PeriodView(n)
    try:
        agg = aggregate_period_snapshots(view, 0, config)
    finally:
        _forget(view)
    keep = n.snapshots[view.timesteps.get_indexer(agg.snapshots.get_level_values(1))]
    out = n.copy()
    if agg.mode == "monthly_linked":
        # Twelve linked days (DC-CHAIN-D5): the month weights and the SOC chain the LP reads (linked_periods).
        from services.solver.linked_periods import apply_linked_days

        apply_linked_days(out, agg, keep)
        return out, {"snapshots": len(out.snapshots), "of": len(n.snapshots), "typical_periods": agg.typical_periods,
                     "reduced": True, "time_base": "monthly_linked", "linkage": agg.linkage,
                     "hours": float(out.snapshot_weightings.stores.sum())}
    reduced = len(keep) < len(n.snapshots)
    if reduced:
        # tsam's weight is cluster size x the objective weight; each column takes the cluster size x its own.
        orig = n.snapshot_weightings.loc[keep]
        count = pd.Series(agg.weights.to_numpy(), index=keep) / orig["objective"]
        out.set_snapshots(keep)
        for col in out.snapshot_weightings.columns:
            out.snapshot_weightings[col] = orig[col] * count
    return out, {"snapshots": len(out.snapshots), "of": len(n.snapshots), "typical_periods": agg.typical_periods,
                 "reduced": reduced}


# ── one solve ───────────────────────────────────────────────────────────────


#: The smoothing floors and the cuts that raise them.
_FLOOR_CUTS = {"power_floor_mw": "p_floor_mw", "energy_floor_mwh": "e_floor_mwh"}


def _config_with_floors(config, cuts: dict, needs: dict | None = None):
    """``config`` with the floors of ``cuts``. ``needs`` (`_phase_needs`): a period whose load phases need less holds only that,
    but never less than what the user typed for the whole plan. A cut above every phase's need is of unknown origin
    and holds in every period."""
    cfg = copy.deepcopy(config)
    typed = dict(getattr(cfg, "envelope_floors", None) or {})
    floors, single = dict(typed), {}
    for key, cut in _FLOOR_CUTS.items():
        if cut in cuts:
            floors[key] = max(float(typed.get(key) or 0.0), cuts[cut])
            if needs and cuts[cut] <= _largest(needs, key) * (1 + 1e-9):
                for period, need in needs.items():
                    single.setdefault(period, {})[key] = max(float(typed.get(key) or 0.0), need[key])
    if single:
        floors[BY_PERIOD] = single
    cfg.envelope_floors = floors or None
    return cfg


def _largest(needs: dict, key: str) -> float:
    return max(need[key] for need in needs.values())


def _phase_needs(n, inp) -> dict:
    """GK A2: ``{period: {power_floor_mw, energy_floor_mwh, swing_mw, simulated}}``, each investment period with the load
    phases that run in it (`phases_by_period`); {} where the largest phase alone sets every period. A simulated requirement counts
    where the phase it was simulated for, the largest, runs (``simulated``)."""
    phases, periods = inp.envelope.get("phases") or [], periods_of(n.snapshots)
    if len(phases) < 2 or len(periods) < 2:
        return {}
    swing = {id(ph): float(ph["swing_mw"]) + float((ph.get("oscillation") or {}).get("amplitude_mw") or 0.0)
             for ph in phases}
    out = {}
    for period, running in phases_by_period(phases, periods).items():
        largest = max(swing[id(ph)] for ph in running)
        simulated = largest >= max(swing.values()) * (1 - 1e-9)
        closed = floors_from_envelope({"phases": running}, inp.ramp_mw_per_min)
        out[period] = {**floors_with_smoothing(closed, inp.simulated_floors if simulated else None),
                       "swing_mw": largest, "simulated": simulated}
    return {} if all(need["simulated"] for need in out.values()) and len({*map(str, out.values())}) == 1 else out


def _size_limits(n, link: str) -> tuple[float, float]:
    """The smallest and largest capacity the link may have: never below what is already there."""
    row = n.links.loc[link]
    return max(float(row["p_nom"]), float(row["p_nom_min"])), float(row["p_nom_max"])


def _allowed_sizes(n, inp: SizingInputs) -> list[float]:
    """The sizes the loop may choose for the link, ascending: the library's within the link's own limits, and the
    capacity already there."""
    lo, hi = _size_limits(n, inp.link)
    there = float(n.links.at[inp.link, "p_nom"])
    sizes = {float(s) for s in inp.transformer_library_mva} | ({there} if there > 0 else set())
    return sorted(s for s in sizes if lo - 1e-9 <= s <= hi + 1e-9)


def _set_size(n, link: str) -> float:
    """The capacity the user set for the link (`p_nom_set`), NaN when there is none."""
    return float(n.links.at[link, "p_nom_set"]) if "p_nom_set" in n.links.columns else math.nan


def _built_rating(n, inp: SizingInputs) -> float | None:
    """The MVA rating of a transformer whose size the user fixed (not extendable, or `p_nom_set` given), its
    `pq_s_n_mva`; None for a link the loop sizes. An assumed rating follows the link's largest capacity, so with
    `p_nom_set` the set capacity is the rating."""
    row = n.links.loc[inp.link]
    fixed = _set_size(n, inp.link)
    if bool(row["p_nom_extendable"]) and not math.isfinite(fixed):
        return None
    if inp.rating_assumed and bool(row["p_nom_extendable"]):
        return fixed
    return float(row["pq_s_n_mva"])


def _is_existing(n, link: str) -> bool:
    """Whether the link's transformer stands already and is bought by nobody: not extendable. A set capacity
    (`p_nom_set`) on an extendable link is a size the user fixed, which the cost buys."""
    return not bool(n.links.at[link, "p_nom_extendable"])


def _size_notes(n, inp: SizingInputs, final: dict) -> list[str]:
    """What the row says of a transformer the loop did not resize, and of the capacity its cost leaves out."""
    row, link = n.links.loc[inp.link], inp.link
    there, existing = float(row["p_nom"]), _is_existing(n, link)
    priced = any(math.isfinite(v) and v != 0.0
                 for v in (float(row.get(c, 0.0)) for c in ("capital_cost", "overnight_cost", "fom_cost")))
    size = float((final.get("sizes") or {}).get(link, 0.0))
    above = f"The cost counts only the capacity of “{link}” above the {there:g} MW already there. Replacing the old " \
            "transformer completely costs more."
    partly = not existing and priced and there > 0 and size > there + 1e-6
    rating = _built_rating(n, inp)
    if rating is None:
        return [above] if partly else []
    unused = " The transformer sizes you entered were not used." if inp.transformer_library_mva else ""
    if existing:
        return [f"The transformer “{link}” is an existing one ({rating:g} MVA{', assumed rating' if inp.rating_assumed else ''}), "
                f"so it was not resized.{unused}"]
    fixed = _set_size(n, link)
    text = f"You set the size of the transformer “{link}” to {fixed:g} MW, so it was not resized."
    if priced and there <= 0:
        text += " That size is in the cost."
    if abs(rating - fixed) > 1e-6:
        text += f" Its rating is {rating:g} MVA."
    return [text + unused] + ([above] if partly else [])


def _has_capex_budget(config) -> bool:
    """Whether the project sets a capex budget, read as the solve reads it, also when the sizes are fixed."""
    from services.solver import capex_budget

    return bool(capex_budget.budgets(config)) or capex_budget.not_applied(config)


def _freeze(n, link: str, size_mva: float) -> None:
    """Hold the link at `size_mva` by equal bounds. It stays extendable with its `p_nom` as entered, so the
    objective and the capex budget keep its cost, above what is already there only (E8-01, E8-02). A module size is
    dropped: a library size need not be a multiple of it."""
    n.links.at[link, "p_nom_extendable"] = True
    n.links.loc[link, ["p_nom_min", "p_nom_max"]] = float(size_mva)
    n.links.at[link, "p_nom_mod"] = 0.0
    pu = max(n.get_switchable_as_dense("Link", "p_max_pu")[link].abs().max(),
             n.get_switchable_as_dense("Link", "p_min_pu")[link].abs().max())
    n.links.at[link, "pq_s_n_mva"] = size_mva           # AS-05: resize the loss chord with the transformer
    n.links.at[link, "pq_p_cap_mw"] = size_mva * pu


def _prepare(n, cfg, undo: list) -> dict:
    """The project solve's pre-LP transforms on the private copy `n`, and the `n.optimize` keywords it would pass.
    Each transform's restore goes on `undo`: the modelling assumptions register their VOLL and DSR slacks in the
    open project's transient rows, and only their restore clears them."""
    from services import fuel_curve
    from services import solver_service as ss
    from services.adequacy.energization import apply_energization
    from services.commercial import connection

    # homer-parity 02a (GK B ruling 1, option A): stage the fuel curve costs on the copy, then build the chain
    # before the transforms, as `run_simulation` does: the chain reads the network as the solve starts, and a CO2
    # price's cost series is not a user's. Every other wrap reads the network inside its callback.
    fuel_curve.apply(n, stamp=False)
    kw = {
        "extra_functionality": ss.build_lp_chain(n, cfg, None),
        "multi_investment_periods": cfg.multi_investment_periods,
    }
    # AS-20: the commercial layer for this solve, as `run_simulation` applies it (before energization and the
    # assumptions, so its undo runs after theirs); never committed. One full-horizon LP: strategy "full".
    undo.append(connection.apply_commercial_for_solve(
        n, getattr(cfg, "commercial", None), solve_strategy="full",
        multi_period=bool(getattr(cfg, "multi_investment_periods", False)),
        inflation=ss.rates_in_force(cfg).inflation).undo)
    undo.append(apply_energization(n))
    # Task 83: planned stops of process units, as `run_simulation` places them; their rows are in the chain.
    from services.adequacy import planned_stops

    undo.append(planned_stops.apply(n))
    undo.append(ss._apply_modelling_assumptions(n, cfg, lambda _msg: None)[0])
    if getattr(cfg, "transmission_losses", False):
        kw["transmission_losses"] = True
    return kw


def _nominal(frame, attr, name) -> float:
    return float(frame.at[name, f"{attr}_opt" if bool(frame.at[name, f"{attr}_extendable"]) else attr])


def _smoothed(n, var) -> float:
    """What the smoothing batteries hold back together, in the period with the least (E6-25)."""
    return least_smoothing(n, _slices(n, var))


def _slices(n, var) -> dict:
    """Each smoothing battery's own slice."""
    m = n.model
    return m.variables[var].solution.to_series().to_dict() if var in m.variables else {}


def _sizes(n, link: str) -> dict:
    pq = solution(n)
    sizes = {link: _nominal(n.links, "p_nom", link), "q_ss": pq["q_ss"], "q_dyn": pq["q_dyn"],
             "p_sm": _smoothed(n, "EnvelopeFloor-p_smooth"), "e_sm": _smoothed(n, "EnvelopeFloor-e_smooth")}
    for s in n.stores.index:
        sizes[f"store:{s}"] = _nominal(n.stores, "e_nom", s)
        ch = n.stores.at[s, "charger"] if "charger" in n.stores.columns else None
        if isinstance(ch, str) and ch in n.links.index:
            sizes[f"charger:{s}"] = _nominal(n.links, "p_nom", ch)
    for s, v in pq["s_x"].items():
        sizes[f"s_x:{s}"] = float(v)
    return sizes


@contextlib.contextmanager
def inner_uc(n, cfg, solver_options: dict | None, undo: list, *, solver_name: str, relaxed: bool):
    """DC chain 25: `(optimize_kwargs, label)` for one inner solve of the copy `n`, built as run_simulation builds
    them (GK A U1): `solver_service.plan_uc` (MIP knobs, process UC, the linearised-modular refusal), the plain
    mode's relax (`process_uc.relax_for_plan`, its restore on `undo`, which the caller runs in a finally: U2) and
    `solver_service.full_solve_uc` (the island's keywords) around the solve. `solver_options` are the loop's own
    `optimize` keywords; their `solver_options` entry gains the MIP knobs. `relaxed` is the speed path."""
    from services import solver_service as ss
    from services.solver import process_uc

    extra = dict(solver_options or {})
    opts, proc = ss.plan_uc(n, cfg, dict(extra.pop("solver_options", None) or {}), solver_name=solver_name)
    undo.append(process_uc.relax_for_plan(n, cfg))
    with ss.full_solve_uc(n, cfg, proc) as uc_kwargs:
        uc_kwargs, label = _inner_uc(n, uc_kwargs, relaxed)
        yield {**uc_kwargs, **({"solver_options": opts} if opts else {}), **extra}, label


def _inner_uc(n, uc_kwargs: dict, relaxed: bool) -> tuple[dict, str]:
    """`(uc_kwargs, label)` of one solve after the plain relax: the speed path (`relaxed`) linearises every
    committable unit; the label (`UC_*`) is what the solve committed with."""
    from services.solver import process_uc

    if not sum(process_uc.committable_counts(n)):
        return uc_kwargs, UC_NONE
    if relaxed:
        return {**uc_kwargs, "linearized_unit_commitment": True}, UC_RELAXED
    return uc_kwargs, UC_LINEARISED if uc_kwargs.get("linearized_unit_commitment") else UC_BINARY


def _solve_real_starts(n, cfg, solver_options, kw: dict, solver_name: str, info: dict, planned: dict,
                       relaxed_why: str | None = None) -> tuple[str, str]:
    """A round with process units: planned with real starts and stops, as the project's own solve is
    (`real_starts.solve_plan_of`; E1-30, part 2). How it was made goes on `info`. With ``relaxed_why`` the relaxed
    plan alone: a search in a ring found no plan with real starts, for that reason."""
    from services import solver_service as ss
    from services.solver import process_uc, real_starts

    extra = dict(solver_options or {})
    extra.pop("solver_options", None)
    # ``planned``: the round's solver options (`solver_service.plan_uc`). Each solve gets what the run has left now.
    opts = process_uc.options_for_next_trial(n, cfg, planned, solver_name)

    def solve(process_kwargs, options):
        with ss.full_solve_uc(n, cfg, process_kwargs) as uc_kwargs:
            return (*n.optimize(solver_name=solver_name, solver_options=options, **kw, **uc_kwargs, **extra), uc_kwargs)

    if relaxed_why is not None:
        plan = real_starts.relaxed_plan_of(n, cfg, solve, options=opts, why=relaxed_why, solver_name=solver_name)
    else:
        plan = real_starts.solve_plan_of(n, cfg, solve, options=opts, phase=logger.info, solver_name=solver_name)
    info["uc"] = UC_LINEARISED if plan.uc_kwargs.get("linearized_unit_commitment") else (
        UC_NONE if plan.mode == "plain" else UC_BINARY)
    gap = plan.gap.relative if plan.gap else None
    info["plan"] = {"method": plan.method, "why": plan.why, "gap": gap}
    if gap is not None and gap > _GAP_BINDS:
        info["mip"] = f"the MIP stopped at gap {gap:.3g}" + (f" ({plan.why})" if plan.why else "")
    return plan.status, plan.condition


def _achieved_gap(n) -> float | None:
    """The MIP's relative gap at its stop, where the solver reports one (HiGHS); else None."""
    try:
        gap = float(n.model.solver_model.getInfo().mip_gap)
    except Exception:                                         # noqa: BLE001 - another solver, or no model kept
        return None
    return gap if math.isfinite(gap) else None


#: An achieved gap at or below this is a proven optimum: the gap setting did not bind.
_GAP_BINDS = 1e-6


def _mip_note(n, cfg, *, time_limit: bool) -> str | None:
    """GK A U5: the MIP's stop, named only where it binds: the time limit, or a gap above `_GAP_BINDS`."""
    gap = _achieved_gap(n)
    if time_limit:
        at = f", at gap {gap:.3g}" if gap is not None else ""
        return f"the MIP stopped at its {float(getattr(cfg, 'mip_time_limit_s', 0) or 0):g} s time limit{at}"
    if gap is not None and gap > _GAP_BINDS:
        return f"the MIP stopped at gap {gap:.3g}, within its {float(getattr(cfg, 'mip_gap', 0.01)):.3g} limit"
    return None


def _classify_mip(n, cfg, condition: str, info: dict, status: str = "ok") -> tuple[str, str]:
    """`(status, condition)` of a binary-UC solve PyPSA returned "ok" (GK A U5). A MIP stopped by its time limit
    passes only on an incumbent ("ok" with a finite objective, `stopped_solves`), as "optimal" with the stop in `info["mip"]`; with none it
    is a failed round. A gap that binds is named in `info["mip"]` too. Other solves pass through."""
    if info.get("uc") != UC_BINARY:
        return "ok", condition
    if condition == "time_limit":
        limit = float(getattr(cfg, "mip_time_limit_s", 0) or 0)
        if status != "ok" or not math.isfinite(float(n.objective)):
            return "warning", f"no feasible solution before the {limit:g} s MIP time limit"
        info["mip"] = _mip_note(n, cfg, time_limit=True)
        return "ok", "optimal"
    note = _mip_note(n, cfg, time_limit=False)
    if note:
        info["mip"] = note
    return "ok", condition


def committed_units(n, base=None) -> list[dict]:
    """DC chain 25: each committable unit's committed hours and start-ups over the year the solve represents (GK A
    U6). Hours weigh `status` by the `generators` snapshot weighting (the hours a reduced or linked-day snapshot
    stands for). Start-ups are a count: `start_up` times how many of the full year's snapshots each solved one
    represents, its `generators` weighting over the same snapshot's in `base` (the unreduced network; 1 on the
    full year or without `base`). Neither is discounted. On a linearised solve both are fractional."""
    from services.solver import process_uc

    w_h = n.snapshot_weightings["generators"].astype(float)
    own = (base.snapshot_weightings["generators"].reindex(n.snapshots).astype(float) if base is not None
           else w_h)
    own = own.where(own > 0, w_h).fillna(w_h)                    # a snapshot the base lacks represents itself
    w_s = w_h / own.where(own > 0, 1.0)
    out = []
    for comp, df, dyn in (("Generator", n.generators, n.generators_t), ("Link", n.links, n.links_t)):
        for name in df.index[process_uc.committable_mask(df)]:
            row = {"component": comp, "name": str(name)}
            for key, attr, w in (("committed_h", "status", w_h), ("starts", "start_up", w_s)):
                frame = dyn[attr] if attr in dyn else None
                if frame is not None and name in frame.columns:
                    row[key] = float((frame[name].astype(float) * w).sum())
            out.append(row)
    return out


def solve_once(base, config, inp: SizingInputs, state: dict, *, reduce: bool, solver_name: str = "highs",
               solver_options: dict | None = None, stop_event=None, undo: list | None = None) -> dict:
    """One LP under `state` (cuts, frozen) on a copy of `base`; the result `run_sizing_loop` reads, plus the
    solved `network` for the forward pass. A stop request during the solve interrupts it (status "aborted").
    The copy's transform restores go on `undo` for the caller to run once it has read the network; without
    `undo` they run before returning."""
    n, info = reduce_year(base, config) if reduce else (base.copy(), {"snapshots": len(base.snapshots),
                                                                      "of": len(base.snapshots)})
    info["basis"] = "reduced_year" if reduce and info.get("reduced") else "full_year"
    from services.solver import process_uc
    from services.solver.link_ports import ensure_link_port_frames

    ensure_link_port_frames(n)  # the private copy; study harness #42
    if isinstance(n.snapshots, pd.MultiIndex):
        n.snapshots.name = "snapshot"  # PyPSA's copy drops the MultiIndex name.
    cuts, frozen = state["cuts"], state["frozen"]
    mx = _envelope_max(inp.envelope)
    lp = {k: v for k, v in cuts.items() if k in sc.CUT_COLUMNS}
    sc.tag_cuts(n, inp.link, lp, swing_mw=float(mx["swing_mw"]) + float(mx["oscillation_amplitude_mw"]),
                tan_phi_swing=_tan_phi(inp), xr=inp.xr,
                swing_by_period={period: need["swing_mw"] for period, need in _phase_needs(n, inp).items()})
    if inp.link in frozen:
        _freeze(n, inp.link, frozen[inp.link])
    cfg = _config_with_floors(config, cuts, _phase_needs(n, inp))
    watcher = _AbortWatcher(stop_event, threading.get_ident())
    watcher.start()
    own = undo is None
    undo = [] if own else undo
    vintages = dict(_frozen_vintage_store())
    from services.solver.objective import _rescale_results_for_objective

    try:
        watcher.arm()
        kw = _prepare(n, cfg, undo)
        undo.append(built_rings.give(n, built_rings.held_sizes(n)))
        speed = inp.uc_inner == "relaxed" and reduce

        def size(solve):
            def once():
                ensure_link_port_frames(n)
                got = solve()
                # Reverse the objective scale (user or auto) on n.objective and the duals, as run_simulation does:
                # every round's `cost_eur` is in EUR (GK A A2-1 on #1466; the missing reversal predates it).
                _rescale_results_for_objective(n)
                return got

            return built_rings.size(
                n, n.snapshots, once, lambda text: logger.info("sizing loop: %s", text),
                rounding=built_rings.rounding(n, cfg, solver_options or {}))

        if process_uc.planning_uc_mode(n, cfg) == "binary" and not speed:
            from services.solver import real_starts

            # As in `run_simulation`: the search compares its solves by cost, so none of them falls back by itself.
            from services import solver_service as ss

            in_ring = bool(built_rings.candidates(n, n.snapshots))
            # Once for the round, which is one of the study's solves however often a search solves.
            planned, _proc = ss.plan_uc(
                n, cfg, dict((solver_options or {}).get("solver_options") or {}), solver_name=solver_name)
            real_only = real_starts.searches_for_real_starts_only(n, cfg) if in_ring else None
            def real():
                return _solve_real_starts(n, real_only or cfg, solver_options, kw, solver_name, info, planned)

            if real_only is None:
                status, condition = size(real)
            else:
                status, condition, why = real_starts.first_search(
                    size, real, lambda: (info.get("plan") or {}).get("why"))
                if why is not None:
                    logger.info("sizing loop: no size of the lines in the ring has a plan with real starts (%s); "
                                "searching once more without them", why)
                    status, condition = size(
                        lambda: _solve_real_starts(
                            n, cfg, solver_options, kw, solver_name, info, planned, relaxed_why=why))
        else:
            with inner_uc(n, cfg, solver_options, undo, solver_name=solver_name,
                          relaxed=speed) as (uc_kw, info["uc"]):
                status, condition = size(lambda: n.optimize(solver_name=solver_name, **kw, **uc_kw))
        watcher.disarm()
        if status != "ok" and not (condition == "time_limit" and info["uc"] == UC_BINARY):
            return {"status": status, "condition": condition, "info": info}
        status, condition = _classify_mip(n, cfg, condition, info, status)
        if status != "ok":
            return {"status": status, "condition": condition, "info": info, "kind": KIND_MIP_NO_INCUMBENT}
        if info["uc"] != UC_NONE:
            info["committed"] = committed_units(n, base)
        return {"status": status, "condition": condition, "cost_eur": float(n.objective),
                "sizes": _sizes(n, inp.link), "info": info, "network": n}
    except KeyboardInterrupt:                                 # the watcher's interrupt: a stop request
        return {"status": "aborted", "condition": "stopped during the solve", "info": info}
    except Exception as exc:                                  # noqa: BLE001 - the controller reads a status
        logger.exception("sizing loop: the solve raised")
        # A fuel curve refusal (homer-parity 02a) reads as its user-facing words; anything else names its type.
        from services.fuel_curve import FuelCurveError

        if type(exc) is FuelCurveError:
            return {"status": "error", "condition": str(exc), "kind": "fuel_curve_invalid", "info": info}
        from services.commercial.lp_bindings import CommercialBindingError

        if isinstance(exc, CommercialBindingError):                # AS-20: the project solve's condition key
            return {"status": "error", "condition": str(exc), "kind": "commercial_binding_failed", "info": info}
        return {"status": "error", "condition": f"{type(exc).__name__}: {exc}", "info": info}
    finally:
        watcher.disarm()
        watcher.shutdown()
        if own:
            _restore(undo, vintages)


def _restore(undo: list, vintages: dict | None = None) -> None:
    """Run a copy's transform restores, last first, as run_simulation does, and empty `undo`; with `vintages`, put
    the thread's frozen-vintage store back. The modelling assumptions mark VOLL and DSR slacks as transient rows,
    and only their restore clears them."""
    while undo:
        try:
            undo.pop()()
        except Exception:                                     # noqa: BLE001 - one failed restore must not skip the rest
            logger.exception("sizing loop: a restore raised")
    if vintages is None:
        return
    store = _frozen_vintage_store()
    store.clear()
    store.update(vintages)


# ── the forward pass ────────────────────────────────────────────────────────


def _tan_phi(inp: SizingInputs) -> float:
    if inp.tan_phi_swing is not None:
        return float(inp.tan_phi_swing)
    v = (inp.envelope.get("max") or {}).get("tan_phi_swing")
    return TAN_PHI_SWING_ASSUMED if v is None else float(v)


def _check(name, ok, *, lever="cut", cut=None, value=None, limit=None, note="", **kw) -> dict:
    return {"name": name, "ok": bool(ok), "lever": lever, "cut": cut or {}, "value": value, "limit": limit,
            "note": note, **kw}


def _bus1_load(n, link, col) -> pd.Series:
    frame = n.get_switchable_as_dense("Load", col)
    on = n.loads.loc[loads_in_service(n)]
    return frame[on.index[on["bus"] == n.links.at[link, "bus1"]]].sum(axis=1)


def _assumed(inp: SizingInputs) -> str:
    return " (assumed rating)" if inp.rating_assumed else ""


def _needs(need: float, limit: float, what: str) -> str:
    """A failed transformer check's sentence for the user, `what` with the limit in place of ``{}``."""
    a, b = sl.two_figures(need, limit, 1)
    return f"The flow needs {a} MVA, more than {what.format(f'{b} MVA')}."


def _transformer(n, inp, state, flow) -> tuple[dict, float]:
    pf = float(n.links.at[inp.link, "pq_pf"])
    s_need = float(np.abs(flow).max()) / pf
    frozen = state["frozen"].get(inp.link)
    if frozen is not None:                                    # the plan holds, and pays for, this size
        if s_need > frozen + 1e-6:
            return _check("transformer", False, cut={"import_cap_mw": frozen * pf}, value=s_need, limit=frozen,
                          note=_needs(s_need, frozen, "the {} chosen for this transformer")), frozen
        return _check("transformer", True, value=s_need, limit=frozen, library={inp.link: frozen}), frozen
    built = _built_rating(n, inp)
    if built is not None:                                     # no `library` key, so the controller freezes nothing
        existing = "existing " if _is_existing(n, inp.link) else ""
        if s_need > built + 1e-6:
            return _check("transformer", False, cut={"import_cap_mw": built * pf}, value=s_need, limit=built,
                          note=_needs(s_need, built, f"the {existing}transformer's assumed rating of {{}}")
                          + " If its real rating is higher, enter it under “Transformer rating (MVA)”."
                          if inp.rating_assumed
                          else _needs(s_need, built, f"the {existing}transformer's rating of {{}}")), built
        return _check("transformer", True, value=s_need, limit=built,
                      note=("existing transformer" if existing else "size set by the user") + ", not resized"
                      + _assumed(inp)), built
    sizes = _allowed_sizes(n, inp)
    up = next((s for s in sizes if s >= s_need - 1e-6), None)
    if up is None:
        return _check("transformer", False, cut={"import_cap_mw": sizes[-1] * pf}, value=s_need, limit=sizes[-1],
                      note=_needs(s_need, sizes[-1], "the largest transformer size allowed, {}")), sizes[-1]
    return _check("transformer", True, value=s_need, limit=up, library={inp.link: up}), up


def _gridspine():
    """(campus_reactive, flicker, island_sc_seq, strength), or a refusal naming what the build lacks."""
    try:
        from gridspine.static import campus_reactive, flicker, island_sc_seq, strength
    except ImportError as exc:  # pragma: no cover - build-shape branch
        raise SizingLoopRefusal(f"the sizing loop's forward checks need the grid study engine ({exc})") from exc
    return campus_reactive, flicker, island_sc_seq, strength


def _link_periods(n, link: str) -> list:
    """The investment periods the grid Link stands in ([None] on flat snapshots): the grid checks judge each on its
    own hours, with what stands then. Every period when the Link stands in none."""
    periods = periods_of(n.snapshots)
    return [p for p in periods if stands(n, "Link", link, p)] or periods


def _worst(rows: list[dict], key) -> tuple[dict, dict]:
    """The row that decides, and the `periods` a check over several of them shows."""
    shown = {} if len(rows) == 1 else {
        "periods": [{k: r[k] for k in ("period", "ok", "value", "limit")} for r in rows]}
    return max(rows, key=key), shown


def _pq(n, inp, state, flow, s_n) -> tuple[dict, dict]:
    """The reactive need at the connection against the converters' and the STATCOM's Mvar, in every period; the
    period with the largest shortfall decides. Also the dynamic Mvar left free in each period."""
    rows = [_pq_in(n, inp, flow, s_n, p) for p in _link_periods(n, inp.link)]
    r, shown = _worst(rows, lambda r: (r["short"], r["limit"] - r["value"]))
    # An existing transformer's own rating sets its losses; a sized one's are those of its library size.
    note = _assumed(inp).strip() if state["frozen"].get(inp.link) is None and _built_rating(n, inp) is not None else ""
    cut = {} if r["ok"] else {"pq_margin_mvar": state["cuts"].get("pq_margin_mvar", 0.0) + r["short"]}
    return _check("pq", r["ok"], cut=cut, value=r["value"], limit=r["limit"], note=note, **shown), {
        r["period"]: r["q_dyn_free"] for r in rows}


def _pq_in(n, inp, flow, s_n, period) -> dict:
    cr = _gridspine()[0]
    pcs_s_mva, statcom_split = cr.pcs_s_mva, cr.statcom_split
    t = n.links.loc[inp.link]
    flow = flow.iloc[hours_in(flow.index, period)]
    q_load, loads, _ = load_reactive.behind(n, inp.link)
    q_load = (q_load + load_reactive.links_drew(n, inp.link, loads)).reindex(flow.index).to_numpy()   # as the pq row
    p = flow.to_numpy()
    q_need = float((q_load + float(t["pq_x_pu"]) * (p / float(t["pq_pf"])) ** 2 / s_n
                    - math.tan(math.acos(float(t["pq_pf_req"]))) * p).max())   # signed, as AS-05's pq row
    pq = standing(n, period)
    q_pcs = 0.0
    for s, s_x in pq["s_x"].items():
        p_mw = _nominal(n.links, "p_nom", n.stores.at[s, "charger"])
        q_pcs += math.sqrt(max(pcs_s_mva(p_mw, float(s_x)) ** 2 - p_mw ** 2, 0.0))
    statcom = pq["q_ss"] + pq["q_dyn"]
    steady_need = max(0.0, q_need - q_pcs)
    _, q_dyn_free = statcom_split(statcom, steady_need)
    short = steady_need - statcom
    return {"period": period, "ok": not short > 1e-3, "value": q_pcs + statcom, "limit": q_need, "short": short,
            "q_dyn_free": q_dyn_free}


def _escr(n, inp, sizes) -> dict:
    """The effective short-circuit ratio with the grid-forming converters that stand, in every period with a load;
    the lowest decides."""
    gfm = sc._gfm_stores(n)
    load = _bus1_load(n, inp.link, "p_set")
    strength = _gridspine()[3]
    rows = []
    for period in _link_periods(n, inp.link):
        p_n = inp.p_n_mw if inp.p_n_mw is not None else float(load.iloc[hours_in(load.index, period)].max())
        if not p_n > 0:
            continue
        here = [s for s in gfm if store_stands(n, s, period)]
        gfm_mva = sum(sizes.get(f"charger:{s}", 0.0) + sizes.get(f"s_x:{s}", 0.0) for s in here)
        escr = strength.escr(inp.sk_mva + inp.gfm_credit * gfm_mva, 0.0, p_n)   # no shunt Mvar here
        rows.append({"period": period, "ok": escr >= inp.escr_min - 1e-9, "value": escr, "limit": inp.escr_min,
                     "p_n": p_n, "gfm": here})
    if not rows:
        raise SizingLoopRefusal(f"P_n must be > 0 for the ESCR check, got {p_n}")
    r, shown = _worst(rows, lambda r: -r["value"])
    if r["ok"]:
        return _check("escr", True, value=r["value"], limit=inp.escr_min, **shown)
    if not r["gfm"]:        # no purchase can cure it: none is offered, or none stands in the period that fails
        when = f" in {r['period']}" if gfm else ""
        return _check("escr", False, lever="none", value=r["value"], limit=inp.escr_min,
                      note=f"no grid-forming store is offered{when}; the grid alone sets the ESCR", **shown)
    return _check("escr", False,
                  cut={"gfm_mva_min": sc.gfm_mva_min(inp.escr_min, r["p_n"], inp.sk_mva, inp.gfm_credit)},
                  value=r["value"], limit=inp.escr_min, **shown)


def _smoothing_floors(inp) -> tuple[dict, dict]:
    """The closed-form smoothing floors and the floors the LP takes (raised by a current smoothing run)."""
    closed = floors_from_envelope(inp.envelope, inp.ramp_mw_per_min)
    return closed, floors_with_smoothing(closed, inp.simulated_floors)


def _no_smoothing_battery(n) -> str:
    """Why no battery counts as smoothing: the marked ones out of service, else the load-side ones in service that are
    not marked (never guessed)."""
    from services.solver import bess_roles

    off = [f"“{b}”" for b in marked_out_of_service(n)]
    if off:
        return (f"The smoothing battery {off[0]} is out of service. Put it back in service." if len(off) == 1
                else f"The smoothing batteries {', '.join(off)} are out of service. Put them back in service.")
    unmarked = [f"“{u}”" for u in n.storage_units.index[n.components["StorageUnit"].get_active_assets()]
                if bess_roles.role_of(n.storage_units, u) == "load_side"]
    beside = "" if not unmarked else (f" {unmarked[0]} is on the load side but not marked." if len(unmarked) == 1
                                      else f" {', '.join(unmarked)} are on the load side but not marked.")
    return (f"No battery is marked as a smoothing battery.{beside} The app has no setting for this mark yet; the data "
            "centre templates come with a marked battery.")


def _apart(a: float, b: float) -> tuple[str, str]:
    """Two different figures, with as many digits as it takes to tell them apart."""
    for digits in range(4, 12):
        if f"{a:.{digits}g}" != f"{b:.{digits}g}":
            break
    return f"{a:.{digits}g}", f"{b:.{digits}g}"


def _none_in_service(n) -> str | None:
    """Which periods have no smoothing battery although another one has, and what helps; None where all have one."""
    bare = periods_without_smoothing(n) if has_smoothing_battery(n) else []
    if not bare:
        return None
    return (f"No smoothing battery is in service in {', '.join(map(str, bare))}. "
            + f"{BUILD_ONE_EARLIER.format(period=bare[0])} {swing_note(n)}".rstrip())


def _out_of_reach(n, need_mw: float, need_mwh: float = 0.0, needs: dict | None = None) -> str | None:
    """Why no size of the marked smoothing batteries meets the need, or None: a cut for it would only leave the
    next round without a plan (E6-18). ``needs`` (`_phase_needs`): what single periods need instead."""
    if not has_smoothing_battery(n):
        return _no_smoothing_battery(n)
    if max(need_mw, need_mwh) > 1e-6 and (none := _none_in_service(n)):
        return none
    short = []
    for k, (need, key, unit) in enumerate(((need_mw, "power_floor_mw", "MW"), (need_mwh, "energy_floor_mwh", "MWh"))):
        each = {period: ((needs or {}).get(period, {}).get(key, need), reach[k])
                for period, reach in smoothing_reaches(n).items()}
        period = max(each, key=lambda p: each[p][0] - each[p][1])
        asked, have = each[period]
        if asked > have * (1 + 1e-9) + 1e-6:
            asked, most = _apart(asked, have)
            when = f" in {period}" if len(set(each.values())) > 1 else ""
            short.append(f"{asked} {unit} is needed, but the smoothing batteries reach {most} {unit} at most{when}.")
    return " ".join([*short, "Raise their largest size, or lower the load swing.", swing_note(n)]).strip() if short else None


def _smoothing(n, inp, sizes) -> dict:
    closed, floors = _smoothing_floors(inp)
    p_floor, e_floor = floors["power_floor_mw"], floors["energy_floor_mwh"]
    # DC07-FLOORS-1: the floor is the larger of the two, and both are shown. Without a run nothing is added.
    shown = {} if inp.simulated_floors is None else {
        "floors": {"closed_form": {k: closed[k] for k in floors}, "simulated": dict(inp.simulated_floors)}}
    needs = _phase_needs(n, inp)
    if not needs:
        value, limit, note = sizes["p_sm"], p_floor, ""
        ok = sizes["p_sm"] >= p_floor - 1e-6 and sizes["e_sm"] >= e_floor - 1e-6
    else:
        mw = smoothing_held(n, _slices(n, "EnvelopeFloor-p_smooth"))
        mwh = smoothing_held(n, _slices(n, "EnvelopeFloor-e_smooth"))
        needs = {period: needs[period] for period in mw}           # those in which the load swings
        ok = all(mw[p] >= need["power_floor_mw"] - 1e-6 and mwh[p] >= need["energy_floor_mwh"] - 1e-6
                 for p, need in needs.items())
        worst = max(needs, key=lambda p: needs[p]["power_floor_mw"] - mw[p])
        value, limit, note = mw[worst], needs[worst]["power_floor_mw"], _needs_note(needs, inp)
        # the largest phase may run in none of these periods: ask for what they need, no more (GK A2)
        p_floor, e_floor = _largest(needs, "power_floor_mw"), _largest(needs, "energy_floor_mwh")
    if ok:
        return _check("smoothing", True, value=value, limit=limit, note=note, **shown)
    why = _out_of_reach(n, p_floor, e_floor, needs)
    if why is not None:
        return _check("smoothing", False, lever="none", value=value, limit=limit,
                      note=" ".join(filter(None, (why, note))), **shown)
    return _check("smoothing", False, cut={"p_floor_mw": p_floor, "e_floor_mwh": e_floor}, value=value, limit=limit,
                  note=note, **shown)


def _listed(periods: list) -> str:
    return ", ".join(map(str, periods[:5])) + (f" and {len(periods) - 5} more" if len(periods) > 5 else "")


def _needs_note(needs: dict, inp) -> str:
    said = [f"{need['power_floor_mw']:.4g} MW in {period}" for period, need in needs.items()]
    more = f" and {len(said) - 5} more" if len(said) > 5 else ""
    counts = [str(period) for period, need in needs.items() if need["simulated"]]
    note = f"Each period needs the smoothing power of its own load phases: {', '.join(said[:5])}{more}."
    if inp.simulated_floors is None or len(counts) == len(needs):
        return note
    return f"{note} The simulated requirement is for the largest phase, " + (
        f"so it counts only in {_listed(counts)}. The other periods use the calculated one." if counts else
        "which runs in no period of the plan, so every period uses the calculated one.")


def _pst_pairs(n, inp, sizes, q_dyn_free: dict) -> list[tuple]:
    """``(period, smoothing MW, free dynamic Mvar, dynamic Mvar, load swing MW)`` of each period with a flicker limit, as
    the row pairs them: what one period lacks is never added to what another lacks."""
    mx, needs = _envelope_max(inp.envelope), _phase_needs(n, inp)
    swing = float(mx["swing_mw"]) + float(mx["oscillation_amplitude_mw"])
    periods = sc.pst_periods(n, inp.link)
    if len(periods) == 1 and len(periods_of(n.snapshots)) == 1:
        return [(None, sizes["p_sm"], q_dyn_free[periods[0]], sizes["q_dyn"], swing)]
    held = smoothing_held(n, _slices(n, "EnvelopeFloor-p_smooth"))
    return [(p, held.get(p, 0.0), q_dyn_free.get(p, 0.0), standing(n, p)["q_dyn"], needs.get(p, {}).get("swing_mw", swing))
            for p in periods]


def _pst(n, inp, state, sizes, q_dyn_free) -> dict:
    _, fl, sc_seq, _ = _gridspine()
    c_factor = sc_seq.c_factor
    mx = _envelope_max(inp.envelope)
    tan_phi = _tan_phi(inp)
    r = fl.changes_per_min(60.0 / float(mx["oscillation_period_s"]))
    sk_min = inp.sk_mva / c_factor(None, "max")
    # the period with the largest step decides
    pairs = _pst_pairs(n, inp, sizes, q_dyn_free)
    step, _, p_sm, q_dyn, swing = max(((sc.pst_step_mva(mw, p_sm, free, tan_phi, inp.xr), -i, p_sm, q_dyn, mw)
                                       for i, (_, p_sm, free, q_dyn, mw) in enumerate(pairs)), key=lambda x: x[:2])
    d_pct = step / sk_min * 100.0
    pst = fl.pst(d_pct, r)
    if pst <= inp.pst_limit * (1 + 1e-6):
        return _check("pst", True, value=pst, limit=inp.pst_limit, note=xr_note(inp))
    rhs0 = sc.pst_rhs_mva(inp.pst_limit, r, inp.sk_mva)
    d_lim_pct = rhs0 / sk_min * 100.0
    # The least step any plan can reach: every marked battery at its largest size, and dynamic reactive power, which
    # the plan may buy without limit, for the whole reactive swing. Above the limit no cut can help (E6-18). The row
    # holds Q_res >= 0, so a STATCOM swinging against the active power is not counted; the note says so.
    reaches = {p: mw for p, (mw, _) in smoothing_reaches(n).items()} if has_smoothing_battery(n) else {}
    lowest = min(reaches.values(), default=0.0)
    left_over = {p: (sc.pst_step_mva(mw, reaches.get(p, lowest), math.inf, tan_phi, inp.xr), mw, reaches.get(p, lowest))
                 for p, _, _, _, mw in pairs}
    where = max(left_over, key=lambda p: left_over[p][0])
    least, most, reach = left_over[where]
    if least > rhs0 * (1 + 1e-6):
        left, allowed = _apart(least, rhs0)
        when = f" in {where}" if len(set(left_over.values())) > 1 else ""
        batteries = _none_in_service(n) or (
            f"The smoothing batteries reach {reach:.4g} MW at most{when}. Raise their largest size, lower the load "
            "swing, or plan a stronger grid connection." if has_smoothing_battery(n) else _no_smoothing_battery(n))
        return _check("pst", False, lever="none", value=pst, limit=inp.pst_limit,
                      note=f"The load's swing of {most:.4g} MW leaves a step of at least {left} MVA, and the limit "
                           f"allows {allowed} MVA. {batteries} Not counted: reactive power that swings against the "
                           "load and cancels the voltage step.")
    step_lp = sc.pst_step_mva(swing, p_sm, q_dyn, tan_phi, inp.xr)      # as that period's row reads it
    rhs = sc.tightened_pst_rhs(state["cuts"].get("pst_rhs_mva", rhs0), step_lp_mva=step_lp, d_pct=d_pct,
                               d_lim_pct=d_lim_pct, sk_min_mva=sk_min)
    return _check("pst", False, cut={"pst_rhs_mva": max(rhs, least)}, value=pst, limit=inp.pst_limit,
                  note=xr_note(inp))


TORSIONAL_SOURCE = "SSTI UIF screen and sub-synchronous scan"
EMT_STUDY = "EMT study needed"


def _band_name(r: dict) -> str:
    return f"{r['machine']} {r['mode_hz']:g} Hz ({r['f_lo_hz']:g}-{r['f_hi_hz']:g} Hz)"


def _torsional(n, inp, sizes) -> dict | None:
    """DC study-chain 08: the torsional bands against the current smoothing run (`load_smoothing.torsional_rows`).

    * no current run, or bands that cannot be read: not evaluated (``skipped``, named in the verdict), never a
      pass and never a cut;
    * a band within a sub-synchronous resonance's clearance: "EMT study needed", lever none;
    * a band whose PoC still exceeds its limit (shaping off, or the ramp limiter putting it back): lever none;
    * a band the shaping brings within its limit: the shaped run's power requirement against the solved P_sm. It
      is the whole smoothing slice b = L - PoC with the band-stop in, the value the ``smoothing`` check already
      takes as its simulated floor, so the cut is the same key ``p_floor_mw`` merged by max, never added to it;
      reserve and dispatch headroom compose with P_sm as before (`envelope_floors`, the headroom row);
    * a band not resolved by the windows: not evaluated.
    A result resting on an assumed input says so ("pass (assumed eps)", "pass (assumed eps, clearance)"), and so
    does the cut's ``source``: the assumed inputs of the bands whose limit was judged (a band with no limit, UIF 0,
    rests on neither).
    """
    t = inp.torsional
    if t is None:
        return None
    if t.get("state") != "current":
        return _check("torsional", True, skipped=True, verdict="not_evaluated",
                      note=f"not evaluated: {t.get('reason') or 'no current smoothing run'}")
    # the run is that of the largest load phase, so it judges only the periods in which this phase runs
    needs = _phase_needs(n, inp)
    power = smoothing_held(n, _slices(n, "EnvelopeFloor-p_smooth")) if needs else {}
    judged_in = [p for p in power if needs[p]["simulated"]]
    others = [p for p in power if not needs[p]["simulated"]]
    rows = t["rows"]
    by = {s: [r for r in rows if r["state"] == s] for s in ("emt", "fail", "pass_shaped", "not_evaluated")}
    if needs and not judged_in:
        near = f". {EMT_STUDY}: " + ", ".join(_band_name(r) for r in by["emt"]) if by["emt"] else ""
        return _check("torsional", True, skipped=True, verdict="not_evaluated", bands=rows,
                      note="not evaluated: the smoothing simulation is for the largest load phase, which runs in no "
                           f"period of the plan{near}")
    shown = {"bands": rows}
    if by["emt"]:
        return _check("torsional", False, lever="none", verdict=EMT_STUDY, **shown,
                      note=f"{EMT_STUDY}: " + ", ".join(_band_name(r) for r in by["emt"]))
    if by["fail"]:
        return _check("torsional", False, lever="none", verdict="fail", **shown,
                      note="; ".join(f"{_band_name(r)}: {r['reason']}" for r in by["fail"]))
    judged = [r for r in rows if r["state"] in ("pass", "pass_shaped") and r.get("limit_mw") is not None]
    names = sorted({a for r in judged for a in (r.get("assumed") or [])}, key=ASSUMED_INPUTS.index)
    assumed = f"assumed {', '.join(names)}" if names else ""
    shaped = by["pass_shaped"]
    need = float(t["power_floor_mw"]) if shaped else 0.0
    needs = {p: {"power_floor_mw": need if row["simulated"] else 0.0} for p, row in needs.items()}
    held = min(power[p] for p in judged_in) if judged_in else sizes["p_sm"]
    if shaped and held < need - 1e-6:
        why = _out_of_reach(n, need, needs=needs)
        if why is not None:
            return _check("torsional", False, lever="none", verdict="fail", value=held, limit=need, note=why,
                          **shown)
        source = (f"{TORSIONAL_SOURCE}, band(s) " + ", ".join(_band_name(r) for r in shaped)
                  + (f"; {assumed}" if assumed else ""))
        return _check("torsional", False, cut={"p_floor_mw": need}, value=held, limit=need,
                      verdict="fail", source=source, **shown)
    if by["not_evaluated"]:
        return _check("torsional", True, skipped=True, verdict="not_evaluated", **shown,
                      note="not evaluated: " + "; ".join(f"{_band_name(r)}: {r['reason']}"
                                                         for r in by["not_evaluated"]))
    verdict = f"pass ({assumed})" if assumed else "pass"
    if others:
        return _check("torsional", True, skipped=True, value=held, limit=need, **shown, verdict="not_evaluated",
                      note=f"{verdict} in {_listed(judged_in)}; not evaluated in {_listed(others)}: the smoothing "
                           "simulation is for the largest load phase, which does not run then")
    return _check("torsional", True, value=held, limit=need, **shown, verdict=verdict)


def forward_checks(result: dict, state: dict, inp: SizingInputs) -> list[dict]:
    """The forward pass on the solved, fixed capacities of `result["network"]`."""
    n, sizes = result["network"], result["sizes"]
    flow = n.links_t.p0[inp.link]
    tr, s_n = _transformer(n, inp, state, flow)
    pq, q_dyn_free = _pq(n, inp, state, flow, s_n)
    checks = [tr, pq, _escr(n, inp, sizes), _smoothing(n, inp, sizes), _pst(n, inp, state, sizes, q_dyn_free)]
    if inp.harmonics is not None:
        cost = float(inp.harmonics(n, sizes) or 0.0)
        checks.append(_check("harmonics", cost <= 0, lever="filter_cost", filter_cost_eur=cost))
    for name in CAMPUS_CHECKS:
        fn = inp.campus.get(name)
        checks.append(_check(name, True, skipped=True, note=NO_CAMPUS_MODEL) if fn is None
                      else {**fn(n, result), "name": name})
    bess = _bess_check(n, inp, state, sizes)
    if bess is not None:
        checks.append(bess)
    torsional = _torsional(n, inp, sizes)
    if torsional is not None:
        checks.append(torsional)
    return checks


BESS_CHECK = "bess_requirement"


def _bess_present(n, sizes) -> bool:
    """Whether a solved split store is a battery the table sizes: a set role or a smoothing_tier flag."""
    tier = set(_flagged(n.stores, "smoothing_tier"))
    for s in n.stores.index:
        if f"charger:{s}" not in sizes:
            continue
        role = n.stores.at[s, bfs.bess_roles.COLUMN] if bfs.bess_roles.COLUMN in n.stores.columns else None
        if str(s) in tier or (isinstance(role, str) and role.strip()):
            return True
    return False


def _bess_check(n, inp, state, sizes) -> dict | None:
    """DC chain 73: the four-stage table on this round's sizes as a forward check. A shortfall the LP can close
    proposes its floors (`bess_four_stage.floor_cuts`); once a floor is held the check stays, passing when met.
    None (no check, the run as before) when nothing is short and no floor is held, or no battery is in the
    network. A refused table on a network with batteries is named, never dropped (GK A D7)."""
    held = any(k in bfs.FLOOR_KEYS.values() for k in state["cuts"])
    try:
        table = _bess_table(n, sizes, inp, state["cuts"].get("bess_load_strings"))
    except bfs.BessFourStageError as exc:
        if not _bess_present(n, sizes):
            return None
        return _check(BESS_CHECK, True, skipped=True, note=f"could not be checked: {exc}")
    proposed = bfs.floor_cuts(table)
    if not proposed:
        return _check(BESS_CHECK, True, note="the solved plant holds the BESS requirement") if held else None
    return _check(BESS_CHECK, False, cut=proposed,
                  note="the BESS requirement is above the solved plant: " + ", ".join(sorted(proposed)))


# ── the loop ────────────────────────────────────────────────────────────────


@one_run()
def run_sizing(network, config, inp: SizingInputs, *, max_rounds: int = sl.MAX_ROUNDS,
               freeze_after: int = sl.FREEZE_AFTER, stop_event=None, on_iteration=None, solver_name: str = "highs",
               solver_options: dict | None = None, solve=None, storage_dir=None, initial_cuts=None) -> dict:
    """Run the sizing loop on a copy of `network`; `network` and `config` are left untouched. `solve` (tests)
    replaces `solve_once` with the same signature. `storage_dir` is where the solves read the project's solve
    sidecars (the island config, its cuts and campus file, the template marker, the grid limits): a private copy,
    `front_runner._snapshot_sidecars`, as the front reads since DC coherence C#02 (C#18). The result is `run_sizing_loop`'s, plus `sheet` (the AS-07
    control-settings sheet of a converged run, or None) and `sheet_paths`. `initial_cuts` seed the loop's cuts
    (`run_sizing_loop`; DC 32's chain feedback driver carries its cuts in through it)."""
    from services.adequacy.coupling import with_ram_k

    config, ram_k = with_ram_k(config, inp.ram_rows)    # a new object when it raises k; `config` is never changed
    refused = refusals(config)
    if refused:
        raise SizingLoopRefusal("; ".join(refused))
    base = network.copy()
    _check_inputs(base, inp)
    solve = solve or solve_once
    last: dict = {}
    undo: list = []
    vintages = dict(_frozen_vintage_store())
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService

    # The transient marks, and the restore's clear of every mark, land on a private context, never the open
    # project's (a project solve may hold marks there). Its sidecars are the caller's private copy.
    with PyPSAService.solving_context(ProjectContext(network=base, storage_dir=storage_dir)):
        try:
            out = _run(base, config, inp, solve, last, undo, max_rounds=max_rounds, freeze_after=freeze_after,
                       stop_event=stop_event, on_iteration=on_iteration, solver_name=solver_name,
                       solver_options=solver_options, initial_cuts=initial_cuts)
            out["firm_power"] = firm_power_facts(last.get("network"), ram_k)
            return out
        finally:
            _restore(undo, vintages)                          # the last round's, after its checks and the sheet


def _run(base, config, inp, solve, last, undo, *, max_rounds, freeze_after, stop_event, on_iteration, solver_name,
         solver_options, initial_cuts=None) -> dict:
    def run(state, reduce):
        # The previous round's forward checks are done: restore its copy now, so one solved copy is alive at a time.
        _restore(undo)
        last.pop("network", None)
        try:
            res = solve(base, config, inp, state, reduce=reduce, solver_name=solver_name,
                        solver_options=solver_options, stop_event=stop_event, undo=undo)
        except KeyboardInterrupt:
            if stop_event is None or not stop_event.is_set():
                raise
            # The watcher's interrupt landed just outside solve_once's handler.
            return {"status": "aborted", "condition": "stopped during the solve"}
        if res.get("network") is not None:
            last["network"] = res["network"]
        return res

    out = sl.run_sizing_loop(lambda s: run(s, inp.reduce), lambda r, s: forward_checks(r, s, inp),
                             max_rounds=max_rounds, freeze_after=freeze_after,
                             final_solve=(lambda s: run(s, False)) if inp.reduce else None,
                             # Without a full-year solve, a budget the unrounded size met is checked at the library's.
                             closing_solve=(lambda s: run(s, False)) if _has_capex_budget(config) else None,
                             stop_event=stop_event, on_iteration=on_iteration, initial_cuts=initial_cuts)
    built = _built_rating(base, inp)
    if built is not None:
        out["fixed_transformer_mva"] = built
    out["notes"] = _size_notes(base, inp, out["final"] or {})   # facts, not warnings: the table shows them apart
    if off := loads_off(base):
        out["notes"].append(f"{(note := loads_off_note(off))[0].upper()}{note[1:]}.")
    lines = basis_lines(config, base)
    linked = [r["info"] for r in out["rounds"] if r.get("info", {}).get("time_base") == "monthly_linked"]
    if inp.reduce and linked:
        lines.append(linked_days_line(config, linked[0]))
    if inp.reduce and any(r.get("info", {}).get("basis") == "full_year" for r in out["rounds"]
                          if r.get("basis") == "rounds"):
        lines.append("tsam not available: inner rounds solve the full year" if not _tsam_available()
                     else "the year reduction fell back to the full year for some inner rounds")
    _, loads, unread = load_reactive.behind(base, inp.link)
    if said := load_reactive.sizing_note(base, inp.link, loads, unread):
        lines.append(said)
    _label_uc(out, inp, config)
    lines.extend(out.pop("uc_lines"))
    out["basis_note"] = _join_basis([BASIS_NOTE, *lines])
    out["xr"], out["xr_source"] = inp.xr, inp.xr_source           # AS-17b: the X/R the Pst check used
    out["sheet"], out["sheet_paths"] = None, []
    # GK A U4: a relaxed verdict is never handed off; only a converged run committed as the project does has a sheet.
    if out["status"] == "converged" and out.get("committed_basis") != UC_RELAXED and last.get("network") is not None:
        from services import control_settings

        try:
            out["sheet"] = control_settings.sheet_from_solved(last["network"], inp.envelope, inp.ramp_mw_per_min)
        except control_settings.ControlSettingsError as exc:
            out["warnings"].append(f"Control-settings sheet not built: {exc}")
        if out["sheet"] is not None and inp.dyr_path:
            out["sheet_paths"] = [str(p) for p in control_settings.write_sheet(out["sheet"], inp.dyr_path)]
    out["bess_requirement"] = bess_requirement(base, out, inp)
    return out


#: What the result carries of each period's firm-power facts (`firm_power.finish`): k per period (GK A (60) F4)
#: and the assumed against the built fleet's loss (F5).
FIRM_POWER_PERIOD_KEYS = ("k", "loss_assumed_mw", "loss_built_mw", "forced_by_unbuilt_mw", "solved_firm_mw",
                          "margin_after_trip_mw")


def firm_power_facts(n, ram: dict | None) -> dict | None:
    """DC 20 follow-up (c): `{"ram", "periods"}`, the firm-power k the RAM record applied (`with_ram_k`'s
    `applied`) and, from the verdict round's solved copy `n`, each period's k and loss. None when neither a RAM
    row nor the rule was in play; `periods` is None when no round solved or the rule was off, and then
    `periods_reason` names which (GK A (61) nit on #2904); the key is absent whenever `periods` is read."""
    from services.solver import firm_power as _fp

    # A solve that hands back no network, or one without `meta` (a stub solve), recorded no facts.
    rec = _fp.finish(n) if isinstance(getattr(n, "meta", None), dict) else None
    if rec is None and ram is None:
        return None
    if rec is None:
        if n is None:
            why = "no round solved"
        elif not isinstance(getattr(n, "meta", None), dict):
            why = "the verdict round's solve kept no solver meta"
        else:
            why = "the firm-power rule was off in the verdict round"
        return {"ram": ram, "periods": None, "periods_reason": f"{why}, so no firm-power facts were read"}
    periods = {
        str(P): {key: per[key] for key in FIRM_POWER_PERIOD_KEYS} for P, per in rec["periods"].items()}
    return {"ram": ram, "periods": periods}


def bess_requirement(n, out: dict, inp: SizingInputs) -> dict | None:
    """DC chain 19: the four-stage BESS requirement table on the verdict row's solved sizes; None when no round
    solved. Its shortfalls are cut each round by the `bess_requirement` check (DC chain 73); the verdict table
    reads the held strings floor. A refused input is `{"refused": reason}`."""
    sizes = (out.get("final") or {}).get("sizes")
    if not sizes:
        return None
    try:
        return _bess_table(n, sizes, inp, (out.get("cuts") or {}).get("bess_load_strings"))
    except bfs.BessFourStageError as exc:
        return {"refused": str(exc)}


def _bess_table(n, sizes, inp: SizingInputs, strings_floor) -> dict:
    """The four-stage table on `sizes`, the held `bess_load_strings` floor (or None) applied."""
    _, floors = _smoothing_floors(inp)
    drivers = bfs.Drivers(smoothing_power_mw=floors["power_floor_mw"],
                          smoothing_energy_mwh=floors["energy_floor_mwh"], backup=inp.backup_sizing,
                          availability_target=inp.availability_target,
                          string_reliability=inp.string_reliability,
                          availability_basis=inp.availability_basis,
                          strings_floor=None if strings_floor is None else int(strings_floor))
    table = bfs.size(bfs.units_from_network(n, sizes), drivers)
    table["notes"] = list(table["notes"]) + list(inp.bess_input_notes)
    return table
