"""
Pre-run consistency checks for the three simulation modes.

Single source of truth: validate_for_run(n, solver_config) -> list[Issue].
Data-quality checks on uploaded profiles live next door in
`services/timeseries_qa.py` and are folded in by `validate_for_run`; this
module asks whether PyPSA will fail, that one asks whether the series is what
the user thinks it is.
Used in two places:
  1. /api/simulation/preflight — manual "Validate" button before Run.
  2. solver_service.run_simulation — refuses to start if any error-severity
     issues are present, streams the messages into the live log so the user
     sees why their click did nothing.

Severity policy: error = PyPSA will fail on this; warning = solve will run but
the result is probably nonsense (e.g. all-zero costs, zero s_nom). Errors
abort the run; warnings only inform.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Any, Literal, NamedTuple

import numpy as np
import pandas as pd

from services import period_utils
from services.snapshot_index import has_miscounted_step, has_unweighed_coarse_step
from services.user_timeseries import averages_a_series
from services.carrier_catalog import CARRIER_CATALOG
from services.issue_titles import issue_title
from services.solver import inactive_parts, minimum_times
from services.solver.split_storage import size_conflicts, staged_members, tied_unpriced_members
from services.solver.typed_topology import bus_controls

inactive_parts.install()

# Severity literal kept narrow on purpose — anything beyond error/warning
# pushes UX complexity onto every callsite for marginal value.
Severity = Literal["error", "warning"]


@dataclass
class Issue:
    severity: Severity
    code: str               # short stable identifier; the UI may filter on this
    component_class: str    # "Bus" / "Line" / ... or "" for network-level
    name: str               # component name; "" for network-level
    message: str            # human-readable, complete sentence

    def to_dict(self) -> dict[str, Any]:
        # The title is server copy (``issue_titles``): the Issues list and the
        # Run's blocker read the same words.
        return {**asdict(self), "title": issue_title(self.code)}


# ── tiny helpers ─────────────────────────────────────────────────────────────

def _is_finite_pos(x: Any) -> bool:
    try:
        v = float(x)
        return math.isfinite(v) and v > 0
    except Exception:
        return False


def _is_finite_nonneg(x: Any) -> bool:
    try:
        v = float(x)
        return math.isfinite(v) and v >= 0
    except Exception:
        return False


def _is_finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except Exception:
        return False


def _pretty(x: Any) -> str:
    """
    Numpy scalars repr as 'np.float64(0.0)'; coerce to plain Python so user
    messages aren't littered with the type wrapper. Falls back to repr() for
    anything we can't coerce.
    """
    if x is None:
        return "None"
    try:
        # numpy / pandas scalars expose .item(); plain types pass through
        v = x.item() if hasattr(x, "item") and not isinstance(x, (str, bytes)) else x
    except Exception:
        v = x
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if math.isinf(v):
            return "+inf" if v > 0 else "-inf"
        return f"{v:g}"
    return repr(v)


def _err(code: str, comp: str, name: str, msg: str) -> Issue:
    return Issue("error", code, comp, name, msg)


def _warn(code: str, comp: str, name: str, msg: str) -> Issue:
    return Issue("warning", code, comp, name, msg)


# Carrier names that imply combustion of fossil carbon. Word-boundary matched
# (see `_contains_word` below), lower-cased, because carrier naming is
# free-form.
#
# The exclusions below are NOT "carriers that happen to look clean" — they are
# carriers whose carbon is biogenic (never fossil to begin with) or already
# accounted for upstream of combustion, so a co2_emissions=0 on the carrier
# itself is correct, not a gap:
#   - `biogas` / `biomethane`: biogenic CO2, conventionally counted as zero.
#   - `methanol`: in this repo's PyPSA-Eur sector-coupled networks, methanol
#     is SYNTHETIC (`methanolisation` — built from H2 + captured CO2), so its
#     carbon is accounted for at capture, not at the burn. `CCGT methanol` /
#     `OCGT methanol` / `allam methanol` would otherwise trip on the `ccgt`/
#     `ocgt` substrings despite not being fossil gas plants.
# A warning that cries wolf is one users learn to dismiss — that's the same
# cost whether the false positive comes from `gas` matching `biogas` or from
# `ccgt` matching `CCGT methanol`.
#
# 2026-07-31 review (Finding 2): bare substring matching (`x in c`) ALSO
# produced false positives that have nothing to do with biogas/methanol —
# `oil` inside `boiler`, `gas` inside `gasification`, `coal` inside
# `charcoal`, `methanol` itself was matched as a bare substring in the
# exclusion list. Demonstrated false positives (all must be False now):
# 'biomass boiler', 'electric boiler', 'hydrogen boiler', 'residential rural
# biomass boiler', 'biomass gasification', 'syngas', 'charcoal', 'waste
# heat'. Fixed by requiring every keyword/exclusion to match a whole word —
# see `_contains_word`. Three of the eight needed a deliberate call beyond
# "just add boundaries":
#   - `charcoal`: no special-case needed. Word-boundary matching alone stops
#     `coal` from matching inside it (the `c` before `coal` in `charcoal` has
#     no boundary), which is also the physically correct answer — charcoal is
#     biogenic, not fossil.
#   - `syngas`: NOT added as a keyword, deliberately left unmatched when
#     bare. Syngas from coal gasification is fossil; syngas from biomass
#     gasification is not — the bare name alone doesn't say which, and this
#     module doesn't invent an emission factor (C1). A carrier that DOES
#     qualify its origin, e.g. `coal syngas` / `lignite syngas`, is still
#     caught via that qualifying keyword's own word-boundary match. This is
#     the same reasoning as the biogas/methanol exclusions: an unqualified
#     guess would either false-negative on real fossil syngas or
#     false-positive on biomass syngas, and the latter is exactly the
#     "cry wolf" cost this module exists to avoid.
#   - `waste heat`: added to `_FOSSIL_PHRASE_EXCLUDE`. Word-boundary matching
#     does NOT fix this one — `waste` genuinely is its own word here, it's
#     just describing a byproduct heat stream (e.g. CHP heat recovery /
#     district-heating offtake), not a fuel. `waste` alone (municipal solid
#     waste as a combusted fuel) must keep matching.
_FOSSIL_KEYWORDS = ("gas", "coal", "lignite", "oil", "diesel", "peat", "waste",
                    "ccgt", "ocgt", "methane")
_FOSSIL_EXCLUDE = ("biogas", "biomethane", "methanol")
_FOSSIL_PHRASE_EXCLUDE = ("waste heat",)

_FOSSIL_KEYWORD_RE = [re.compile(rf"\b{re.escape(k)}\b") for k in _FOSSIL_KEYWORDS]
_FOSSIL_EXCLUDE_RE = [re.compile(rf"\b{re.escape(k)}\b") for k in _FOSSIL_EXCLUDE]


def _contains_word(carrier_lower: str, patterns: list[re.Pattern[str]]) -> bool:
    """Whole-word match against any of `patterns` — see the module comment above."""
    return any(p.search(carrier_lower) for p in patterns)


def _looks_fossil(carrier: str) -> bool:
    c = (carrier or "").lower()
    if any(phrase in c for phrase in _FOSSIL_PHRASE_EXCLUDE):
        return False
    if _contains_word(c, _FOSSIL_EXCLUDE_RE):
        return False
    return _contains_word(c, _FOSSIL_KEYWORD_RE)


# ── network-level checks (run for every mode) ────────────────────────────────

def _check_network_level(n) -> list[Issue]:
    out: list[Issue] = []
    if len(n.snapshots) == 0:
        out.append(_err("snapshots_empty", "", "",
            "Network has no snapshots — set Model Horizon before running."))
    if len(n.buses) == 0:
        out.append(_err("buses_empty", "", "",
            "Network has no buses — add at least one bus before running."))
    # snapshot_weightings: PyPSA defaults to 1; we only flag NaN/inf, which the
    # solver chokes on but the UI lets users introduce via spreadsheet import.
    try:
        sw = n.snapshot_weightings
        if not sw.empty:
            for col in sw.columns:
                bad = sw[col][~sw[col].apply(_is_finite)]
                if len(bad) > 0:
                    out.append(_err("snapshot_weighting_nan", "", col,
                        f"snapshot_weightings['{col}'] has {len(bad)} NaN/inf value(s)."))
    except Exception:
        pass  # weights are optional — not having them is fine
    if len(n.snapshots) and has_unweighed_coarse_step(n):
        out.append(_err("calendar_step_unweighed", "", "",
            "A weekly or monthly time step weighs 1 hour, so energy, cost and "
            "emissions would come out far too small. Apply the time steps again "
            "in Model Horizon › Snapshot window. You can keep the same dates and "
            "resolution."))
    if len(n.snapshots) and has_miscounted_step(n):
        out.append(_warn("time_step_weights_miscounted", "", "",
            "A time step weighs other hours than it covers, as an upload or an "
            "import could leave it, so energy and cost come out wrong. Unless you "
            "set these weights yourself, apply the time steps again in Model "
            "Horizon \u203a Snapshot window. You can keep the same dates and "
            "resolution."))
    if len(n.snapshots) and averages_a_series(n):
        out.append(_warn("series_averaged_to_steps", "", "",
            "Uploaded series are finer than the time steps, so each step uses "
            "their average. Short peaks and dips are not in this run, so it does "
            "not show that the system copes with them. To include them, choose "
            "shorter steps in Model Horizon \u203a Snapshot window."))
    return out


def _check_carrier_emissions(n) -> list[Issue]:
    """
    A fossil-looking carrier with no CO2 intensity makes every emissions figure
    zero, silently. Ungated on purpose: the two pre-existing guards fire only
    when co2_price > 0 or a global constraint exists, and a real project had
    neither — which is exactly how a 300 MW gas plant reported 0 tCO2.
    """
    out: list[Issue] = []
    if n.generators.empty:
        return out
    # NOTE: do NOT also short-circuit on `n.carriers.empty`. A network
    # imported via n.import_from_netcdf / import_from_csv_folder
    # (routers/io.py) gets no ensure_carrier pass over its generators, so an
    # imported fossil-carrier generator with zero Carrier rows is exactly
    # the least-known-data case this warning exists for. The per-carrier
    # fallback below (`c in n.carriers.index else 0.0`) already degrades
    # correctly when a row is missing OR the whole table is empty — an
    # empty n.carriers has an empty .index, so `c in n.carriers.index` is
    # simply always False and every used carrier falls back to 0.0.
    if n.carriers.empty or "co2_emissions" not in n.carriers.columns:
        used = sorted({str(c) for c in n.generators["carrier"].unique() if _looks_fossil(str(c))})
        intensities = {c: 0.0 for c in used}
    else:
        used = sorted({str(c) for c in n.generators["carrier"].unique() if _looks_fossil(str(c))})
        intensities = {
            c: float(n.carriers.at[c, "co2_emissions"]) if c in n.carriers.index else 0.0
            for c in used
        }
    for carrier, value in intensities.items():
        if value > 0:
            continue
        suggested = CARRIER_CATALOG.get(carrier, {}).get("co2_emissions", 0.0)
        hint = (f" The catalog value for '{carrier}' is {suggested} tCO2/MWh."
                if suggested else "")
        out.append(_warn("carrier_zero_co2", "Carrier", carrier,
            f"Carrier '{carrier}' looks like a fossil fuel but has co2_emissions = 0, "
            f"so every emissions figure for it is zero.{hint}"))
    return out


def _check_fuel_efficiency(n) -> list[Issue]:
    """A fuel unit without an efficiency reports too little CO2 (E5-34)."""
    from services.fuel_efficiency import efficiency_note, fuel_units_without_efficiency

    return [_warn("generator_fuel_no_efficiency", "Generator", name, efficiency_note([name]))
            for name in fuel_units_without_efficiency(n)]


def _check_bus_v_nom(n) -> list[Issue]:
    out: list[Issue] = []
    for name in n.buses.index:
        v = n.buses.at[name, "v_nom"] if "v_nom" in n.buses.columns else None
        if not _is_finite_pos(v):
            out.append(_err("bus_v_nom_invalid", "Bus", str(name),
                f"v_nom must be > 0 (got {_pretty(v)})."))
    return out


def _check_bus_carriers(n) -> list[Issue]:
    """A bus carrier the app doesn't know (`carrier_kind`), by name."""
    from services.adequacy.rare_outages import quoted
    from services.carrier_kind import blank_buses_not_electric, unknown_bus_carriers

    out = [_warn("bus_carrier_missing", "Bus", bus,
        f"Bus “{bus}” has no carrier, and all its loads name another energy, such as {kind}. So nothing there counts "
        f"as electric, neither the loads nor the generators. If the bus carries electricity, set its carrier to AC. "
        f"If not, set it to what the bus carries, for example {kind}.")
        for bus, kind in blank_buses_not_electric(n).items()]
    for carrier, buses in unknown_bus_carriers(n).items():
        one = len(buses) == 1
        out.append(_warn("bus_carrier_unknown", "Bus", buses[0],
            f"The app doesn't know the carrier “{carrier}” of {'bus' if one else 'buses'} {quoted(buses, 20)}. To be safe, "
            "it counts a load there as electric unless the load's own carrier names another energy, and nothing there "
            "as electric supply. A generator there that isn't renewable counts against a renewable target where its "
            f"power can reach an electric load. If {'the bus carries' if one else 'they carry'} electricity, set the carrier to AC. "
            f"If not, set it to what {'the bus carries' if one else 'they carry'}, for example H2, heat or gas."))
    return out


def _check_bus_references(n) -> list[Issue]:
    """Every component bus reference must point at an existing bus."""
    out: list[Issue] = []
    bus_set = set(n.buses.index.astype(str))

    def _check(df: pd.DataFrame, comp: str, cols: list[str]) -> None:
        for col in cols:
            if col not in df.columns:
                continue
            for name in df.index:
                ref = str(df.at[name, col])
                if ref == "" or ref == "nan":
                    out.append(_err("bus_ref_missing", comp, str(name),
                        f"{col} is empty."))
                elif ref not in bus_set:
                    out.append(_err("bus_ref_unknown", comp, str(name),
                        f"{col}='{ref}' does not match any bus."))

    _check(n.generators,    "Generator",    ["bus"])
    _check(n.loads,         "Load",         ["bus"])
    _check(n.storage_units, "StorageUnit",  ["bus"])
    _check(n.stores,        "Store",        ["bus"])
    _check(n.lines,         "Line",         ["bus0", "bus1"])
    _check(n.transformers,  "Transformer",  ["bus0", "bus1"])
    # Links may be multi-bus (bus2, bus3, …) — only flag the ones where the
    # corresponding efficiency is non-zero, otherwise a blank bus2 is normal.
    if not n.links.empty:
        for name in n.links.index:
            for col in ("bus0", "bus1"):
                ref = str(n.links.at[name, col])
                if ref == "" or ref == "nan":
                    out.append(_err("bus_ref_missing", "Link", str(name),
                        f"{col} is empty."))
                elif ref not in bus_set:
                    out.append(_err("bus_ref_unknown", "Link", str(name),
                        f"{col}='{ref}' does not match any bus."))
            # Optional secondary buses (bus2 / bus3 / …). When the slot is
            # empty PyPSA simply ignores the corresponding efficiency_n —
            # so we don't flag the default efficiency_n=1.0 on an empty
            # bus_n as a misconfiguration (it isn't). Only flag a
            # populated bus_n that doesn't match any known bus.
            for col in ("bus2", "bus3", "bus4"):
                if col not in n.links.columns:
                    continue
                ref = str(n.links.at[name, col])
                if ref and ref != "nan" and ref not in bus_set:
                    out.append(_err("bus_ref_unknown", "Link", str(name),
                        f"{col}='{ref}' does not match any bus."))
    return out


def _line_x_check(df: pd.DataFrame, comp: str) -> list[Issue]:
    out: list[Issue] = []
    if df.empty or "x" not in df.columns:
        return out
    for name in df.index:
        x = df.at[name, "x"]
        if not _is_finite_pos(x):
            out.append(_err(f"{comp.lower()}_x_invalid", comp, str(name),
                f"reactance x must be > 0 (got {_pretty(x)}). Required for power-flow solves."))
    return out


# ── load p_set coverage (pf / lopf all need finite values) ──────────────────

def _check_loads_p_set(n) -> list[Issue]:
    """
    A load contributes p_set either statically (n.loads.p_set) or via a
    time-varying column in n.loads_t.p_set. Check both: the value must exist
    and be finite. PyPSA defaults p_set to 0 so the common failure mode is
    NaN introduced by spreadsheet import.
    """
    out: list[Issue] = []
    if n.loads.empty:
        return out
    static = n.loads["p_set"] if "p_set" in n.loads.columns else None
    ts = n.loads_t.p_set if hasattr(n.loads_t, "p_set") else pd.DataFrame()
    snaps = getattr(n, "snapshots", None)
    for name in n.loads.index:
        vals = None
        if name in ts.columns:
            # Judged AS PyPSA READS IT over the horizon, not over the frame's
            # own rows (Phase 12g shipped-code review, finding 1): a 2-of-3-row
            # `loads_t.p_set` holds no NaN cell, so the old check was silent,
            # the generic walk deferred to it as the owner, and the reindex
            # then dropped the demand for the uncovered hour — measured
            # `load p = [100, 100, 0]`, status `optimal`.
            try:
                vals = _dynamic_column_as_read(ts, name, snaps)
            except (TypeError, ValueError):
                vals = ts[name].to_numpy(dtype=float)
        if vals is not None:
            n_bad = int((~np.isfinite(vals)).sum())
            n_total = int(len(vals))
            if n_bad and n_total > 1 and n_bad < n_total:
                out.append(_err("load_p_set_nan", "Load", str(name),
                    f"time-varying p_set covers {n_total - n_bad} of {n_total} "
                    f"snapshots — {n_bad} hour(s) have no value. PyPSA does not "
                    "fall back to the static value for those hours: the demand "
                    "is dropped from the nodal balance and the load is served as "
                    "zero. Extend the series to the full horizon, or shorten the "
                    "horizon to match it."))
            elif n_bad:
                out.append(_err("load_p_set_nan", "Load", str(name),
                    f"time-varying p_set has {n_bad} NaN/inf value(s)."))
        else:
            v = static.loc[name] if static is not None else None
            if v is None or not _is_finite(v):
                out.append(_err("load_p_set_invalid", "Load", str(name),
                    f"static p_set must be finite (got {_pretty(v)})."))
    return out


# ── PF mode ──────────────────────────────────────────────────────────────────

#: Why the AC power flow gives nothing for a project with investment periods (E3-11).
AC_PF_NO_STAGES = (
    "The AC power flow isn't available for a project with investment periods: it would "
    "count lines, transformers and generators in years when they are not in service. "
    "Switch it off under What the Run computes › Load flow, or use a project without "
    "investment periods.")


def _check_no_stages(n) -> list[Issue]:
    """The AC power flow's refusal of a staged network, read from the network, not from the settings."""
    from services.period_utils import has_stages

    return [_err("stage2_multi_period", "", "", AC_PF_NO_STAGES)] if has_stages(n) else []


def _check_pf(n) -> list[Issue]:
    out: list[Issue] = _check_no_stages(n)
    out += _line_x_check(n.lines, "Line")
    out += _line_x_check(n.transformers, "Transformer")
    out += _check_loads_p_set(n)
    # Slack: every connected sub-network needs at least one slack-controlled
    # bus. Without running n.determine_network_topology() we approximate with
    # the cheapest signal: at least one bus marked Slack overall. If users
    # have multiple disconnected components it'll surface as a PyPSA error,
    # but the most common bug is "zero slacks anywhere" which we catch.
    if "control" in n.buses.columns:
        slacks = n.buses[bus_controls(n).str.lower() == "slack"]
        if len(slacks) == 0 and len(n.buses) > 0:
            out.append(_err("pf_no_slack", "Bus", "",
                "Non-linear PF needs at least one bus with control='Slack'."))
    # Generators feeding PF: must have control set (PQ/PV/Slack).
    if not n.generators.empty and "control" in n.generators.columns:
        for name in n.generators.index:
            ctrl = str(n.generators.at[name, "control"]).strip()
            if ctrl not in ("PQ", "PV", "Slack"):
                out.append(_err("gen_control_invalid", "Generator", str(name),
                    f"control must be PQ, PV, or Slack (got '{ctrl}') for non-linear PF."))
    return out


# ── LOPF mode ────────────────────────────────────────────────────────────────

def _check_extendable_bounds(
    df: pd.DataFrame, comp: str, prefix: str, capital_cost_required: bool,
) -> list[Issue]:
    """
    *_extendable assets need finite *_nom_min / *_nom_max with min < max, or
    min == max > 0: an explicit forced size (built exactly at p_nom_min =
    p_nom_max; it still carries capex, which the investment case counts — IPP
    ticket 03), and a positive capital_cost (otherwise the solver picks max_nom
    for free). Equal bounds of 0 can never build and are refused.
    `prefix` is 'p_nom' / 's_nom' / 'e_nom'.
    """
    out: list[Issue] = []
    ext_col = f"{prefix}_extendable"
    if df.empty or ext_col not in df.columns:
        return out
    min_col, max_col = f"{prefix}_min", f"{prefix}_max"
    for name in df.index:
        if not bool(df.at[name, ext_col]):
            v = df.at[name, prefix] if prefix in df.columns else None
            if not _is_finite_pos(v):
                out.append(_err(f"{comp.lower()}_{prefix}_invalid", comp, str(name),
                    f"{prefix} must be > 0 when {ext_col}=False (got {_pretty(v)})."))
            continue
        # Extendable: bounds must be finite and ordered
        lo = df.at[name, min_col] if min_col in df.columns else 0
        hi = df.at[name, max_col] if max_col in df.columns else float("inf")
        if not (_is_finite_nonneg(lo) and _is_finite(hi) and float(hi) > 0
                and float(hi) >= float(lo)):
            out.append(_err(f"{comp.lower()}_{prefix}_bounds", comp, str(name),
                f"extendable: need finite {min_col} < {max_col}, or {min_col} = {max_col} > 0 "
                f"(an explicit forced size, built exactly at that size) "
                f"(got {_pretty(lo)} / {_pretty(hi)})."))
        if capital_cost_required and "capital_cost" in df.columns:
            cc = df.at[name, "capital_cost"]
            # Accept overnight_cost > 0 as a substitute: solver_service's
            # _apply_modelling_assumptions recomputes capital_cost from
            # overnight_cost × annuity(discount_rate, lifetime) at solve time,
            # so either field carries the economic input the LP needs.
            oc = df.at[name, "overnight_cost"] if "overnight_cost" in df.columns else None
            if not _is_finite_pos(cc) and not _is_finite_pos(oc):
                out.append(_err(f"{comp.lower()}_no_capital_cost", comp, str(name),
                    f"extendable assets need capital_cost > 0 OR overnight_cost > 0 "
                    f"(got capital_cost={_pretty(cc)}, overnight_cost={_pretty(oc)}); "
                    "otherwise the solver builds free up to the max."))
    return out


def _check_efficiency(
    df: pd.DataFrame, comp: str, col: str,
    *, lower: float | None = 0.0, upper: float | None = 1.0,
) -> list[Issue]:
    """
    Validate an efficiency column.

    Three independently-overridable bounds:
      * `lower`  — exclusive lower bound (default 0). Pass None to allow
                   negative values. Used for Link.efficiency2/3/4 on
                   multi-output Links where eff_n < 0 is the canonical
                   PyPSA idiom for "this link EXTRACTS from bus_n" —
                   heat pumps with a low-grade heat source, CHPs with a
                   cooling sink, regen drives reclaiming braking energy.
      * `upper`  — inclusive upper bound (default 1). Pass None to allow
                   COP > 1 on heat-pump Links.
      * The value must always be finite (NaN / inf rejected).

    For Generators and StorageUnits the physical interpretation is
    fuel→electricity (or store↔dispatch round-trip), bounded by
    thermodynamics at ≤ 1. For Links the "efficiency" is a generic
    conversion coefficient — primary efficiency stays > 0 (don't reverse
    the LP's natural direction), but multi-output efficiency2/3/4 can be
    any non-zero finite value.
    """
    out: list[Issue] = []
    if df.empty or col not in df.columns:
        return out
    for name in df.index:
        v = df.at[name, col]
        if not _is_finite(v):
            out.append(_err(f"{comp.lower()}_efficiency_invalid", comp, str(name),
                f"{col} must be finite (got {_pretty(v)})."))
            continue
        fv = float(v)
        if lower is not None and fv <= lower:
            bound_msg = f"{col} must be > {lower:g}"
            out.append(_err(f"{comp.lower()}_efficiency_invalid", comp, str(name),
                f"{bound_msg} (got {_pretty(v)})."))
            continue
        if upper is not None and fv > upper:
            range_lower = "0" if lower is None else f"{lower:g}"
            out.append(_err(f"{comp.lower()}_efficiency_invalid", comp, str(name),
                f"{col} must satisfy {range_lower} < {col} ≤ {upper:g} (got {_pretty(v)})."))
    return out


def _check_link_same_carrier_efficiency(n) -> list[Issue]:
    """Reject links that create more of a carrier than they consume.

    Link efficiencies are conversion coefficients, so values above one are
    valid for heat pumps and other cross-carrier conversions.  When an output
    has the same carrier as bus0, however, all positive same-carrier outputs
    share the input and their efficiencies must sum to at most one.  Read the
    time-varying columns when present so a valid static default cannot hide a
    gain at one snapshot.
    """
    if n.links.empty or n.buses.empty:
        return []
    out: list[Issue] = []
    snapshots = n.snapshots
    links_t = getattr(n, "links_t", None)
    for name, row in n.links.iterrows():
        bus0 = str(row.get("bus0", "")).strip()
        if not bus0 or bus0 == "nan" or bus0 not in n.buses.index:
            continue
        carrier0 = str(n.buses.at[bus0, "carrier"]).strip() if "carrier" in n.buses.columns else ""
        if not carrier0 or carrier0 == "nan":
            continue
        total = pd.Series(0.0, index=snapshots, dtype=float)
        matched = False
        pmin_series = getattr(links_t, "p_min_pu", None) if links_t is not None else None
        if pmin_series is not None and name in getattr(pmin_series, "columns", ()):
            reversible = bool((pd.to_numeric(pmin_series[name], errors="coerce") < 0).any())
        else:
            reversible = _is_finite(row.get("p_min_pu", 0.0)) and float(row.get("p_min_pu", 0.0)) < 0
        ports = sorted(
            (int(match.group(1)), column)
            for column in n.links.columns
            if (match := re.fullmatch(r"bus(\d+)", str(column))) and int(match.group(1)) >= 1
        )
        for port, bus_col in ports:
            eff_col = "efficiency" if port == 1 else f"efficiency{port}"
            bus = str(row.get(bus_col, "")).strip()
            if not bus or bus == "nan" or bus not in n.buses.index:
                continue
            carrier = str(n.buses.at[bus, "carrier"]).strip() if "carrier" in n.buses.columns else ""
            if carrier != carrier0:
                continue
            matched = True
            series = getattr(links_t, eff_col, None) if links_t is not None else None
            if series is not None and name in getattr(series, "columns", ()):
                values = pd.to_numeric(series[name], errors="coerce").reindex(snapshots)
            else:
                values = pd.Series(row.get(eff_col, 0.0), index=snapshots, dtype=float)
            # Negative multi-port efficiencies are extraction legs, not output
            # gains. Non-finite values belong to the existing finite-value
            # checks; they must not turn this aggregate into a false refusal.
            total = total.add(values.where(values > 0, 0.0).fillna(0.0), fill_value=0.0)
        if not matched:
            continue
        invalid = total[(total > 1.0 + 1e-9) | (reversible & (total < 1.0 - 1e-9))]
        if not invalid.empty:
            peak = float(invalid.iloc[0]) if reversible and invalid.iloc[0] < 1 else float(invalid.max())
            snapshot = invalid.index[0]
            out.append(_err(
                "link_efficiency_invalid", "Link", str(name),
                f"Link {name!r} delivers {peak:g} times its input on the "
                f"same carrier ({carrier0!r}) at snapshot {snapshot!s}; "
                + ("a reversible same-carrier link must be lossless (total "
                   "efficiency must equal 1)." if reversible else
                   "same-carrier link outputs must total at most 1.")
            ))
    return out


def _check_transformer_types(n) -> list[Issue]:
    """
    Transformer.type is a foreign key into n.transformer_types. Any value
    that isn't registered there crashes the solver with
    `The type(s) X do(es) not exist in n.transformer_types`.

    solver_service auto-strips unrecognised types at solve time (so the run
    succeeds), but we still surface a warning here so the user knows the
    transformer's r/x/s_nom will be taken from the explicit columns rather
    than from any type-template they thought they'd selected.
    """
    out: list[Issue] = []
    if n.transformers.empty or "type" not in n.transformers.columns:
        return out
    try:
        valid = set(n.transformer_types.index)
    except Exception:
        valid = set()
    types = n.transformers["type"].fillna("")
    for name in types.index:
        t = str(types.loc[name])
        if t and t not in valid:
            out.append(_warn("transformer_type_unregistered", "Transformer", str(name),
                f"type='{t}' is not in n.transformer_types — it will be stripped "
                f"at solve time and the explicit s_nom/x values used instead."))
    return out


def _check_pmin_pmax(n) -> list[Issue]:
    """
    p_min_pu > p_max_pu makes the dispatch interval empty → infeasible.
    Checks the STATIC columns only; time-varying profiles where this swap
    happens at one snapshot are caught by PyPSA itself at solve time.
    """
    out: list[Issue] = []
    for comp, df, lo, hi in (
        ("Generator", n.generators, "p_min_pu", "p_max_pu"),
        ("Link",      n.links,      "p_min_pu", "p_max_pu"),
        ("Store",     n.stores,     "e_min_pu", "e_max_pu"),
    ):
        if df.empty or lo not in df.columns or hi not in df.columns:
            continue
        for name in df.index:
            l, h = df.at[name, lo], df.at[name, hi]
            if _is_finite(l) and _is_finite(h) and float(l) > float(h):
                out.append(_err(f"{comp.lower()}_min_gt_max", comp, str(name),
                    f"{lo}={_pretty(l)} > {hi}={_pretty(h)} — empty dispatch interval, LP infeasible."))
    return out


def _check_unbounded_costs(n) -> list[Issue]:
    """
    Negative cost + extendable + unbounded *_nom_max = LP unbounded.
    Solver returns infeasible/unbounded; user sees a cryptic exception. Catch
    here. The negative-cost case usually shows up via the curtailment-cost
    discount trick we apply at solve time, but a raw user-entered negative
    marginal_cost on an extendable generator hits the same trap.
    """
    out: list[Issue] = []
    for comp, df, prefix in (
        ("Generator",   n.generators,    "p_nom"),
        ("Link",        n.links,         "p_nom"),
        ("StorageUnit", n.storage_units, "p_nom"),
        ("Store",       n.stores,        "e_nom"),
    ):
        if df.empty:
            continue
        ext_col, max_col = f"{prefix}_extendable", f"{prefix}_max"
        if ext_col not in df.columns:
            continue
        for name in df.index:
            if not bool(df.at[name, ext_col]):
                continue
            hi = df.at[name, max_col] if max_col in df.columns else float("inf")
            if _is_finite(hi):
                continue  # bounded — safe even if cost is negative
            # Capacity is unbounded; check both cost knobs for negative values.
            for col in ("capital_cost", "marginal_cost"):
                if col in df.columns:
                    v = df.at[name, col]
                    if _is_finite(v) and float(v) < 0:
                        out.append(_err(f"{comp.lower()}_unbounded_neg_cost", comp, str(name),
                            f"{col}={_pretty(v)} (negative) AND extendable AND {max_col} is +inf → "
                            "LP is unbounded. Set a finite {max_col} or non-negative {col}."))
    return out


def _check_modelling_assumptions(n, solver_config) -> list[Issue]:
    """
    Sanity-checks for the five solve-time modelling knobs we added:
    discount_rate, default_lifetime, co2_price, voll, investment_periods.

    Each issue here is a warning — the LP solves fine, but the knob the user
    twiddled has no effect on the current network. Helps avoid the "I set
    discount rate to 10 % and nothing changed" debug spiral.
    """
    out: list[Issue] = []
    cfg = solver_config

    # CO2 price > 0 but no carrier has co2_emissions > 0 → no fossil to charge.
    from services.co2_override import prices_anything, unpaid_removal
    if getattr(cfg, "co2_price", 0.0) > 0.0:
        co2 = n.carriers.get("co2_emissions", pd.Series(dtype=float)) if not n.carriers.empty else pd.Series(dtype=float)
        if (co2.empty or not (co2.fillna(0.0) > 0).any()) and not prices_anything(n, cfg):
            out.append(_warn("co2_price_no_fossil", "", "",
                f"co2_price={cfg.co2_price} €/tCO2 set, but no carrier has co2_emissions > 0. "
                "Surcharge applies to nothing."))

    # A price, and a plant that removes CO2 but is not paid for it (CO2-REMOVAL-1).
    if names := unpaid_removal(n, cfg):
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        one = len(names) == 1
        out.append(_warn("co2_removal_not_paid", "", "",
            f"{', '.join(f'“{g}”' for g in names[:5])}{more} {'removes' if one else 'remove'} CO₂ and {'earns' if one else 'earn'} "
            "nothing for it: the CO₂ price is charged on emissions only. If somebody pays for the removal, turn on "
            "“Pay for removed CO₂ at this price” under Solver settings, Economic assumptions."))

    # VOLL > 0 but no loads → slack generators are pointless overhead.
    if getattr(cfg, "voll", 0.0) > 0.0:
        if n.loads.empty:
            out.append(_warn("voll_no_loads", "", "",
                f"voll={cfg.voll} €/MWh set, but the network has no loads. "
                "Slack generators will be added but never dispatched."))

    # Load growth (homer-parity 04a): the stored multipliers must be what the
    # rate gives for the periods this solve uses. Every period writer
    # re-derives them; this refuses a solve on any that did not.
    from services.solver.load_growth import stale_problem
    stale = stale_problem(cfg, n)
    if stale:
        out.append(_err("load_growth_stale", "", "", stale))

    # investment_periods configured but no extendable asset → multi-period LP
    # has no decision variables differentiating across periods.
    if getattr(cfg, "multi_investment_periods", False) and getattr(cfg, "investment_periods", None):
        any_ext = False
        for df, col in (
            (n.generators,    "p_nom_extendable"),
            (n.links,         "p_nom_extendable"),
            (n.storage_units, "p_nom_extendable"),
            (n.stores,        "e_nom_extendable"),
            (n.lines,         "s_nom_extendable"),
            (n.transformers,  "s_nom_extendable"),
        ):
            if not df.empty and col in df.columns and bool(df[col].any()):
                any_ext = True
                break
        if not any_ext:
            out.append(_warn("multi_period_no_extendable", "", "",
                "investment_periods configured but no asset is extendable. "
                "Multi-period LP has no investment decision to make."))

    # An asset's own rate that the inflation leaves without a usable real rate: refused here, by asset, not from
    # inside the solve's cost fill.
    from services.asset_schema.derive import number
    from services.solver.periodized_costs import rates_in_force
    rates = rates_in_force(cfg)
    if rates.inflation:
        for cls, df in (("Generator", n.generators), ("Link", n.links), ("StorageUnit", n.storage_units),
                        ("Store", n.stores), ("Line", n.lines), ("Transformer", n.transformers)):
            for name in df.index if "discount_rate" in df.columns else ():
                try:
                    rates.real(number(df.at[name, "discount_rate"]))
                except ValueError as exc:
                    out.append(_err("real_rate_unusable", cls, str(name), f"{exc}."))
        try:
            rates.real()
        except ValueError as exc:
            out.append(_err("real_rate_unusable", "", "", f"{exc}."))

    # Discount-rate recompute relies on overnight_cost being set on assets.
    # If no asset has it, the annuity calc touches nothing (the user-typed
    # capital_cost values stay).
    if abs(getattr(cfg, "discount_rate", 0.07) - 0.07) > 1e-6:
        has_overnight = False
        for df in (n.generators, n.links, n.storage_units, n.stores, n.lines, n.transformers):
            if not df.empty and "overnight_cost" in df.columns:
                if df["overnight_cost"].fillna(0).abs().sum() > 0:
                    has_overnight = True
                    break
        if not has_overnight:
            out.append(_warn("discount_rate_no_effect", "", "",
                f"discount_rate={cfg.discount_rate} set, but no asset has overnight_cost. "
                "The annuity recompute has no effect — capital_cost values stay as typed."))
    return out


def _check_sclopf(n, cfg) -> list[Issue]:
    """
    SCLOPF-specific checks. Fires only when the user enabled sclopf.

    - Hard error if no branch was selected (the resolver returned an empty
      set) — would just be a plain LOPF, so the user almost certainly
      mis-configured the panel.
    - Warn when the contingency set is very large (PyPSA's LODF + LP
      grows linearly with it). 200 is a soft threshold based on the LP
      cost of (K branches × N snapshots) extra rows.
    - Warn if every passive branch is in the set on a network that looks
      radial — at least one bridge will trigger islanding and the LP will
      be infeasible at that contingency.
    """
    out: list[Issue] = []
    if not getattr(cfg, "sclopf", False):
        return out
    # PyPSA's `optimize_security_constrained` doesn't accept the
    # `transmission_losses` kwarg — the secant loss formulation lives on
    # the plain optimize path. Combining the two would silently drop the
    # loss model. Block at preflight so the user picks one or the other.
    if getattr(cfg, "transmission_losses", False):
        out.append(_err("sclopf_with_transmission_losses", "", "",
            "N-1 security can't run with transmission losses: the "
            "loss model isn't wired into the contingency LP. Switch off "
            "What the Run computes › N-1 security, or switch off transmission "
            "losses in Solver settings."))
    # Lazy import to avoid a circular dependency at validation-service load.
    from services.solver_service import resolve_branch_outages
    outages = resolve_branch_outages(n, cfg)
    if not outages:
        out.append(_err("sclopf_no_branches", "", "",
            "N-1 security needs at least one branch to check. Choose lines or "
            "transformers to check (all of them, a voltage threshold or a "
            "list), or switch N-1 security off under What the Run computes."))
        return out
    from services.solver.open_branches import hourly_opening_text, shut_by_the_hour

    from services.solver import built_rings

    if refused := built_rings.refusal(n, cfg):
        out.append(_err("sclopf_sizes_in_a_ring", "", "", refused))
    if by_the_hour := shut_by_the_hour(n, n.snapshots):
        out.append(_err("sclopf_shut_by_the_hour", "", "", hourly_opening_text(by_the_hour)))
    # PyPSA works out where the power of a lost branch goes once per solve, from the grid of the last period in it.
    from services.period_utils import branches_change
    if getattr(cfg, "multi_investment_periods", False) and branches_change(n):
        if getattr(cfg, "solve_strategy", "full") != "myopic":
            out.append(_err("sclopf_grid_changes", "", "",
                "N-1 security can't cover all investment periods in one solve when a line or transformer is in "
                "service in some periods only: it would check every period with the grid of the last one. Choose "
                "“Myopic foresight” in Solver settings, which solves period by period, or switch N-1 security off "
                "under What the Run computes."))
        elif getattr(cfg, "sclopf_scope", "horizon") != "current_period" and getattr(cfg, "lf_aggregate_future", False):
            out.append(_err("sclopf_grid_changes", "", "",
                "N-1 security can't look ahead to later investment periods when a line or transformer is in "
                "service in some periods only: it would check this period with the grid of a later one. Set "
                "“Contingency scope” to “Current period”, or switch off “Limited foresight”."))
    if len(outages) > 200:
        out.append(_warn("sclopf_large_contingency_set", "", "",
            f"N-1 security will check {len(outages)} contingencies. Each adds "
            "constraints per snapshot — solve time grows roughly linearly. "
            "Consider raising the voltage threshold or unchecking 'include all' "
            "and listing critical branches explicitly."))
    # Heuristic radial check: a radial subnetwork has #branches == #buses − 1.
    # If the user picked ALL passive branches, any radial subnet will have at
    # least one bridge whose outage islands part of the system → infeasible.
    try:
        from services.adequacy.sweep import preserve_bus_topology
        with preserve_bus_topology(n):  # E2-22: a check leaves the region labels and controls as typed
            n.determine_network_topology()
            for sn in n.sub_networks.obj:
                n_buses = len(sn.buses())
                n_branches = len(sn.branches())
                if n_branches > 0 and n_branches <= n_buses - 1:
                    out.append(_warn("sclopf_radial_subnet", "", "",
                        f"Sub-network with {n_buses} bus(es) and {n_branches} branch(es) "
                        "looks radial — N-1 will island the network at some contingency "
                        "and the LP will be infeasible there. Consider excluding radial "
                        "branches from the outage set or adding redundancy."))
                    break
    except Exception:
        pass  # topology computation isn't critical; just skip the hint
    return out


def _check_curtailment_cost(n) -> list[Issue]:
    """
    The custom `curtailment_cost` attribute we surface on Generator should
    only be set on renewables (where curtailment is a meaningful concept).
    Setting it on a thermal generator just adds a dispatch incentive that
    distorts merit order without representing any physical effect.

    Also surfaces a one-shot warning when ANY generator has curtailment_cost
    set: the LP solves with `-cost × p` added to the objective, which
    flips the bus marginal price negative whenever that renewable is the
    marginal unit. Users see this on the Load Flow tab as negative
    hourly prices. The Load Flow chart has a "Merit order" toggle that
    reverses the subsidy at report time — this validator just points
    users at it before they spend time confused.
    """
    out: list[Issue] = []
    if n.generators.empty or "curtailment_cost" not in n.generators.columns:
        return out
    # Mirror frontend's renewable detection (utils/carriers.ts::isRenewableCarrier).
    # `hydro` is checked separately with a word boundary, not folded into the
    # bare-substring `rkw` scan below — `"hydro" in "hydrogen"` is also True,
    # which would exempt hydrogen (H2 storage/generation, not hydropower) from
    # this warning. Same "hydro ⊂ hydrogen" defect folded in from the
    # 2026-07-31 review (Finding 2), fixed the same way in isRenewableCarrier.
    rkw = ("wind", "solar", "pv", "ror", "geothermal",
           "offwind", "onwind", "wave", "tidal", "rooftop")
    active_count = 0
    for name in n.generators.index:
        cost = n.generators.at[name, "curtailment_cost"] or 0
        if not _is_finite(cost) or float(cost) <= 0:
            continue
        active_count += 1
        carrier = str(n.generators.at[name, "carrier"]).lower()
        is_renewable = re.search(r"\bhydro\b", carrier) is not None or any(k in carrier for k in rkw)
        if not is_renewable:
            out.append(_warn("curtailment_cost_on_thermal", "Generator", str(name),
                f"curtailment_cost={cost} but carrier='{carrier}' is not a renewable. "
                "The incentive will still apply, but it's not physically meaningful."))
    if active_count > 0:
        out.append(_warn("curtailment_cost_negative_prices", "", "",
            f"{active_count} generator(s) carry curtailment_cost > 0. By LP "
            "duality this can produce NEGATIVE marginal prices at hours when a "
            "subsidised renewable is the marginal dispatch unit — the LP "
            "interprets `-cost × p` as a payment to dispatch, which flips the "
            "bus price by that amount. Use the 'Merit order' toggle on the "
            "Load Flow → Hourly marginal price chart to see prices with the "
            "subsidy reversed."))
    return out


def _check_snapshot_weights_nyears(n) -> list[Issue]:
    """
    Warn when the effective modelled horizon (``n.nyears``) is far from a
    plausible full year. PyPSA computes ``nyears = Σ snapshot_w.objective /
    8760`` (per period in multi-period mode), then ``periodized_cost`` uses
    this to scale annuitised overnight costs. A nyears value of e.g. 0.019
    (= 168 hours × default weight 1.0) under-prices CAPEX by ~50×, which
    makes the LP over-build extendable assets (especially renewables).

    Common trigger: representative-week setups whose ``snapshot_weightings``
    got silently reset to 1.0 by an earlier ``set_snapshots(MultiIndex)``
    call. Should not fire on the canonical 8760-hourly path with weight=1
    (nyears == 1.0).

    Thresholds: warn if any period's nyears < 0.5 OR > 1.5 (i.e. the
    represented horizon differs from 1 year by more than 50 %). This
    tolerates 168-week × 52.14 scaling (1.0), full hourly year (1.0),
    half-hour data (1.0 with weight 0.5), and a few legitimate edge cases —
    but catches the silent-reset regression.
    """
    out: list[Issue] = []
    try:
        nyears = n.nyears
    except Exception:
        return out
    # `n.nyears` is a Series per period in multi-period mode, a float otherwise.
    if hasattr(nyears, "items"):
        items = list(nyears.items())
    else:
        items = [(None, float(nyears))]
    suspect: list[tuple[object, float]] = []
    for p, val in items:
        try:
            v = float(val)
        except (TypeError, ValueError):
            continue
        if not _is_finite(v):
            continue
        if v < 0.5 or v > 1.5:
            suspect.append((p, v))
    if not suspect:
        return out
    # Multi-period: list a couple of periods; single-period: just the value.
    if suspect[0][0] is None:
        msg = (
            f"Modelled horizon nyears={suspect[0][1]:.3f} is far from 1.0 — "
            f"this scales CAPEX in the LP via periodized_cost. If the snapshots "
            f"are meant to represent one full year, set snapshot_weightings so "
            f"Σ weight × hours ≈ 8760 (e.g. weight 52.14 per snapshot for a "
            f"168-hour representative week)."
        )
    else:
        details = ", ".join(f"period {p}: {v:.3f}" for p, v in suspect[:3])
        msg = (
            f"Some periods have nyears far from 1.0 ({details}). PyPSA's LP "
            f"scales CAPEX by nyears (see periodized_cost), so a nyears of "
            f"0.019 under-prices CAPEX by ~50× and over-builds renewables. "
            f"Likely cause: snapshot_weightings was reset to 1.0 by a "
            f"previous set_snapshots(MultiIndex) — re-apply your weights "
            f"(e.g. 52.14 per snapshot for representative weeks)."
        )
    out.append(_warn("snapshot_weights_nyears_off", "", "", msg))
    return out


def _check_loss_magnitude(n, cfg) -> list[Issue]:
    """
    When transmission_losses is on, warn for any passive branch whose loss
    at rated flow would exceed 5 % of s_nom.

    PyPSA models losses as `loss(p) = r_pu_eff · p²` and ties them into the LP
    via `|dispatch| ≤ s_nom − loss`. A line whose loss-at-s_nom is comparable
    to s_nom is essentially useless to the optimiser — the LP routes flow
    elsewhere and the user sees "transmission losses crushed my flows".

    Fraction at s_nom:
      Line:        (r / v_nom²) · s_nom²   /   s_nom  =  r · s_nom / v_nom²
      Transformer: (r · tap_ratio / s_nom) · s_nom²   /   s_nom  =  r · tap_ratio
        (PyPSA stores transformer r as per-unit on its own s_nom base.)

    Also a hard error if Line.r > 0 but the bus v_nom looks unset (≤ 1 kV) —
    division by ~0 makes losses explode and the LP behaves nonsensically.
    """
    out: list[Issue] = []
    if not bool(getattr(cfg, "transmission_losses", False)):
        return out
    if bool(getattr(cfg, "sclopf", False)):
        return out  # SCLOPF ignores transmission_losses anyway

    threshold = 0.05  # 5 % of s_nom

    # Lines
    if not n.lines.empty:
        bus_vnom = n.buses["v_nom"] if "v_nom" in n.buses.columns else None
        for name in n.lines.index:
            r = n.lines.at[name, "r"] if "r" in n.lines.columns else 0.0
            s_nom = n.lines.at[name, "s_nom"] if "s_nom" in n.lines.columns else 0.0
            bus0 = str(n.lines.at[name, "bus0"]) if "bus0" in n.lines.columns else ""
            if not _is_finite_pos(r) or not _is_finite_pos(s_nom):
                continue
            v_nom = bus_vnom.get(bus0) if bus_vnom is not None else None
            if not _is_finite(v_nom):
                continue  # already flagged by _check_bus_v_nom
            v = float(v_nom)
            if v < 1.0:  # < 1 kV is almost certainly wrong for AC transmission
                out.append(_err("line_loss_vnom_too_small", "Line", str(name),
                    f"transmission_losses is on and r={float(r):g} Ω but bus0='{bus0}' "
                    f"has v_nom={_pretty(v_nom)} kV. PyPSA computes r_pu = r / v_nom², "
                    "so a tiny v_nom inflates losses and the LP will route around the line. "
                    "Set the bus v_nom to a realistic AC voltage (e.g. 220 or 380 kV)."))
                continue
            frac = float(r) * float(s_nom) / (v * v)
            if frac > threshold:
                out.append(_warn("line_loss_high", "Line", str(name),
                    f"At s_nom={float(s_nom):g} MVA, loss ≈ {frac*100:.1f} % of capacity "
                    f"(r={float(r):g} Ω, bus0 v_nom={v:g} kV). The LP will reduce "
                    "flow on this line to free up capacity, possibly to ~0. "
                    "Check the resistance value — expected ~0.03 Ω/km on 380 kV overhead lines."))

    # Transformers — r is per-unit on the transformer's own s_nom base.
    if not n.transformers.empty:
        for name in n.transformers.index:
            r_pu = n.transformers.at[name, "r"] if "r" in n.transformers.columns else 0.0
            tap = n.transformers.at[name, "tap_ratio"] \
                if "tap_ratio" in n.transformers.columns else 1.0
            if not _is_finite_pos(r_pu):
                continue
            if not _is_finite(tap) or float(tap) == 0:
                tap = 1.0
            frac = float(r_pu) * float(tap)
            if frac > threshold:
                out.append(_warn("transformer_loss_high", "Transformer", str(name),
                    f"At s_nom, loss ≈ {frac*100:.1f} % of capacity (r={float(r_pu):g} pu, "
                    f"tap_ratio={float(tap):g}). Typical transformer r is 0.001–0.01 pu. "
                    "The LP will reduce flow through this transformer when transmission_losses "
                    "is on."))
    return out


def rolling_window_problems(horizon: int, overlap: int, strategy: str) -> list[tuple[str, str]]:
    """
    `(kind, message)` for each way a rolling window is unusable: horizon <= 0,
    overlap < 0, overlap >= horizon (PyPSA rejects it). Empty when usable, and
    always empty when `strategy` is not "rolling" (the window is not used, so
    turning rolling off is never refused). The one rule for every writer: the
    pre-flight check below, `PUT /api/simulation/solver_config`, and through
    that route the chat tool and the EditCard preview.
    """
    out: list[tuple[str, str]] = []
    if strategy != "rolling":
        return out
    if horizon <= 0:
        out.append(("rolling_horizon_invalid",
            f"The rolling-horizon window must be at least 1 snapshot (it is {horizon}). "
            "Set Horizon to 1 or more."))
    if overlap < 0:
        out.append(("rolling_overlap_invalid",
            f"The rolling-horizon overlap can't be negative (it is {overlap}). "
            "Set Overlap to 0 or more."))
    if horizon > 0 and overlap >= horizon:
        out.append(("rolling_overlap_exceeds_horizon",
            f"The rolling-horizon overlap ({overlap} snapshots) must be shorter than the "
            f"window ({horizon} snapshots per window). Lower Overlap or raise Horizon."))
    return out


def _check_rolling_horizon(n, cfg) -> list[Issue]:
    """
    Pre-flight checks for the rolling-horizon LOPF strategy.

    Issues raised:
      • Hard error if SCLOPF is also on — LODF contingency constraints are
        defined against the full snapshot index; the per-window LP can't
        express N-1 coverage that spans windows.
      • Hard error if run_ac_pf_after_lopf is on — the AC PF dispatch fix
        would need a per-window story which the current code doesn't have.
      • Hard error if horizon <= 0 or overlap < 0 (config sanitisation).
      • Hard error if overlap >= horizon (PyPSA rejects this internally).
      • Warning if horizon > total snapshots — the rolling solve degenerates
        to a single window (no harm, but the user probably meant "full").
      • Warning if multi_investment_periods is on — investment-period LPs
        need a defined snapshot index per period; per-window solves do not
        compose cleanly.
    """
    out: list[Issue] = []
    H = int(getattr(cfg, "rolling_horizon", 168) or 0)
    O = int(getattr(cfg, "rolling_overlap", 24) or 0)
    out += [_err(kind, "", "", msg) for kind, msg in rolling_window_problems(H, O, "rolling")]
    if getattr(cfg, "sclopf", False):
        out.append(_err("rolling_with_sclopf", "", "",
            "N-1 security can't run with the rolling-horizon "
            "strategy: its contingency constraints are defined against the "
            "full snapshot index. Switch off What the Run computes › N-1 "
            "security, or use the full solve."))
    if getattr(cfg, "run_ac_pf_after_lopf", False):
        out.append(_err("rolling_with_ac_pf", "", "",
            "Load flow (AC power flow after the solve) can't run with the "
            "rolling-horizon strategy yet: the dispatch fix needs a per-window "
            "slack story. Switch off What the Run computes › Load flow, or use "
            "the full solve."))
    from services.solver import built_rings

    if not getattr(cfg, "sclopf", False) and (refused := built_rings.refusal(n, cfg)):
        out.append(_err("rolling_sizes_in_a_ring", "", "", refused))
    total = len(n.snapshots) if hasattr(n, "snapshots") else 0
    if H > total and total > 0:
        out.append(_warn("rolling_horizon_exceeds_snapshots", "", "",
            f"rolling_horizon ({H}) > total snapshots ({total}). The solve "
            f"will run as a single window — same result as solve_strategy=full."))
    if getattr(cfg, "multi_investment_periods", False):
        # Hard error, not a warning: PyPSA's optimize_with_rolling_horizon
        # doesn't accept multi_investment_periods, doesn't apply
        # investment_period_weightings.years across windows, and each window
        # builds its own independent set of capacity decisions. In practice
        # the later-period windows end up under-built and the solver sheds
        # load instead of expanding — a result that diverges drastically
        # from a single-shot multi-period LP. Force the user to pick one
        # mode. Solver-side auto-fallback (to full-horizon) is a safety net
        # for any flow that bypasses preflight.
        out.append(_err("rolling_with_multi_period", "", "",
            "Rolling-horizon is incompatible with multi-investment periods. "
            "PyPSA solves each window independently without period weightings, "
            "so capacity decisions don't coordinate across periods — later "
            "periods shed load instead of expanding. Switch solve_strategy "
            "back to 'full' for multi-period capacity expansion, or disable "
            "multi_investment_periods if you really need the rolling solver."))
    return out


def _check_myopic_foresight(n, cfg) -> list[Issue]:
    """
    Pre-flight checks for the myopic-foresight solve strategy (Phase 1 of
    the limited-foresight rolling planner).

    Issues raised:
      • Hard error if multi_investment_periods is off — the whole point of
        myopic is per-period sequencing; a flat-snapshot network has nothing
        to roll over.
      • Hard error if the user configured zero investment periods — same
        reason as above but caught explicitly so the message is clearer.
      • Hard error if SCLOPF is also on — N-1 contingency dispatch would
        need its own per-period LODF treatment which the driver doesn't
        have.
      • Hard error if auto-chained AC PF is on — Stage 2 inherits the
        LP-stage dispatch, but myopic produces results PER PERIOD, so
        there's no single dispatch state to fix for the PF step.
    """
    import pandas as pd
    out: list[Issue] = []
    if not getattr(cfg, "multi_investment_periods", False):
        out.append(_err("myopic_requires_multi_period", "", "",
            "Myopic foresight is only meaningful with multi-investment-period "
            "planning. Enable multi_investment_periods or switch "
            "solve_strategy back to 'full'."))
    # The myopic driver reads periods from `n.investment_periods` (set via
    # Snapshots → multi-period promotion), NOT from `cfg.investment_periods`.
    # The latter is an optional override applied inside
    # _apply_modelling_assumptions step 4 and is typically empty. Fall back
    # to cfg.investment_periods only when the network's list is empty, so
    # the message is helpful regardless of which surface the user used.
    network_periods = []
    if hasattr(n, "investment_periods"):
        try:
            network_periods = list(n.investment_periods)
        except Exception:
            network_periods = []
    cfg_periods = list(getattr(cfg, "investment_periods", None) or [])
    if not network_periods and not cfg_periods:
        out.append(_err("myopic_no_periods", "", "",
            "Myopic foresight needs at least one investment period. The "
            "network's snapshot MultiIndex is empty at level 0 — set "
            "Model Horizon → Mode to Multi-period first, "
            "or switch solve_strategy back to 'full'."))
    # Flat snapshots on a multi-period config are auto-promoted by
    # _apply_modelling_assumptions step 4 when cfg.investment_periods is
    # non-empty (it calls n.set_investment_periods(periods=...) which
    # reshapes the index). Only error here when cfg won't perform that
    # promotion — i.e. the network is flat AND cfg.investment_periods is
    # empty. Without this carve-out, every user who configures periods
    # purely via the solver config gets a false-positive validation block.
    if (
        hasattr(n, "snapshots")
        and not isinstance(n.snapshots, pd.MultiIndex)
        and not cfg_periods
    ):
        out.append(_err("myopic_flat_snapshots", "", "",
            "Myopic foresight needs the snapshots index to be a (period, "
            "timestep) MultiIndex. The network currently has a flat index "
            "and cfg.investment_periods is empty — either promote snapshots "
            "via Snapshots → multi-period, set cfg.investment_periods so "
            "the solver auto-promotes, or switch solve_strategy back to "
            "'full'."))
    # SCLOPF + myopic is supported. The contingency set is resolved once at
    # the start of `_run_myopic_foresight` and filtered per iteration so
    # future-dated outage candidates (build_year > current_period) don't
    # appear before they're built. Just warn about the cost so the user
    # knows large contingency sets multiply per iteration.
    if getattr(cfg, "sclopf", False):
        scope = getattr(cfg, "sclopf_scope", "horizon")
        if scope not in ("horizon", "current_period"):
            out.append(_err("sclopf_scope_invalid", "", "",
                f"`sclopf_scope` must be 'horizon' or 'current_period', got '{scope}'."))
        else:
            out.append(_warn("myopic_sclopf_cost", "", "",
                f"N-1 security with myopic foresight (scope={scope}). The LP grows roughly "
                f"as snapshots × contingencies × affected branches per "
                f"iteration — keep contingency lists small for solve-time "
                f"tractability."))
            # current_period scope drops future-period representative
            # snapshots from each iteration's LP — so limited foresight,
            # which exists specifically to inject those representatives,
            # becomes a no-op for SCLOPF iterations. Flag the combination
            # so the user doesn't silently lose forward visibility.
            if scope == "current_period" and bool(getattr(cfg, "lf_aggregate_future", False)):
                out.append(_warn("sclopf_scope_current_with_lf", "", "",
                    "N-1 security's 'current period' scope drops future-period "
                    "representative snapshots from each iteration's contingency "
                    "LP, so limited foresight has no effect during those "
                    "iterations. Use the 'horizon' scope to keep the "
                    "lookahead, or accept that they are pure single-period."))
    if getattr(cfg, "run_ac_pf_after_lopf", False):
        out.append(_err("myopic_with_ac_pf", "", "",
            "Load flow (AC power flow after the solve) can't run with the "
            "myopic-foresight strategy yet: the dispatch fix needs a "
            "per-period story. Switch off What the Run computes › Load flow, "
            "or use the full solve."))
    out.extend(_check_myopic_capacity_lock(n, network_periods or cfg_periods))
    return out


# Component class → (static attribute, nominal-capacity field). Mirrors
# `solver_service._NOM_TRIPLES` / `vintage_service.SUPPORTED_COMPONENTS`; kept
# local so validation has no import edge into the solver.
_MYOPIC_NOM_PAIRS = (
    ("Generator",   "generators",    "p_nom"),
    ("StorageUnit", "storage_units", "p_nom"),
    ("Store",       "stores",        "e_nom"),
    ("Link",        "links",         "p_nom"),
    ("Line",        "lines",         "s_nom"),
    ("Transformer", "transformers",  "s_nom"),
)


def _check_myopic_capacity_lock(n, periods) -> list[Issue]:
    """
    Warn when a myopic run cannot expand capacity after its FIRST period.

    After each iteration, `_freeze_period_capacities` pins every extendable
    asset ACTIVE in that period to `p_nom = p_nom_opt, extendable = False` so
    later periods treat it as existing plant. An asset left at the default
    `build_year = 0` is active in every period, so the very first iteration
    freezes it and no later period can ever add to it. The run still reports
    `optimal`; the capacity is simply pinned at the first period's optimum
    while demand keeps growing, and the gap is absorbed by unserved energy.

    Measured on a 3-period system with +44% demand growth: gas froze at 977 MW
    and unserved energy ran 47 → 1 756 → 5 183 MWh. With per-period vintage
    bounds on the same asset it built 977 / +195 / +234 MW and unserved energy
    stayed at 47 → 56 → 68 MWh.

    Per-period vintage bounds (Assets → per-period bounds, stored in
    `n.meta["vintage_bounds"]`) are the supported way to let an asset expand in
    more than one period: `vintage_service` expands it into one extendable row
    per period with `build_year = period`, and the myopic driver defers each
    vintage to its own iteration. This is a WARNING, not an error — freezing is
    legitimate when the user really does mean "decide the fleet once, then
    operate it".
    """
    out: list[Issue] = []
    try:
        period_list = sorted({int(p) for p in (periods or [])})
    except (TypeError, ValueError):
        return out
    # One period cannot lock anything — there is no "later period" to starve.
    if len(period_list) < 2:
        return out

    try:
        bounds = (n.meta or {}).get("vintage_bounds") or {}
    except Exception:
        bounds = {}
    first_period = period_list[0]
    locked: list[str] = []
    covered = 0
    for comp_class, attr, pnom in _MYOPIC_NOM_PAIRS:
        df = getattr(n, attr, None)
        if df is None or getattr(df, "empty", True):
            continue
        ext_col = f"{pnom}_extendable"
        if ext_col not in df.columns:
            continue
        ext = df[df[ext_col].astype(bool)]
        if ext.empty:
            continue
        class_bounds = bounds.get(comp_class) or {}
        # build_year defaults to 0 → active from the first period onward, so the
        # first iteration freezes it. An asset dated INTO a later period is
        # decided by that period's iteration and is not locked out.
        by = ext["build_year"] if "build_year" in ext.columns else None
        for name in ext.index:
            if class_bounds.get(str(name)):
                covered += 1
                continue
            build_year = 0
            if by is not None:
                try:
                    build_year = int(by.at[name])
                except (TypeError, ValueError):
                    build_year = 0
            if build_year <= first_period:
                locked.append(f"{comp_class}:{name}")

    if not locked:
        return out
    shown = ", ".join(locked[:5]) + (f" (+{len(locked) - 5} more)" if len(locked) > 5 else "")
    covered_note = (
        f" {covered} asset(s) DO have per-period bounds and will expand normally."
        if covered else ""
    )
    out.append(_warn("myopic_capacity_locked_after_first_period", "", "",
        f"Myopic foresight will freeze {len(locked)} extendable asset(s) after "
        f"period {first_period}, so they cannot grow in the remaining "
        f"{len(period_list) - 1} period(s): {shown}. If demand rises later, the "
        f"shortfall becomes unserved energy and the solve still reports optimal. "
        f"Set per-period vintage bounds on the assets that should be able to "
        f"expand in more than one period.{covered_note}"))
    return out


# Every code `validate_for_run` raises only because Load flow is on
# (`run_ac_pf_after_lopf`): the load flow's own refusals, which the project
# flow files under the load flow's verdict (W4b). A new Stage-2 check adds its
# code here.
STAGE2_CODES = frozenset({
    "stage2_multi_period", "stage2_zero_impedance", "stage2_no_explicit_slack",
    "stage2_slack_bus_no_generator", "stage2_slack_bus_gone",
    "stage2_multi_slack", "rolling_with_ac_pf", "myopic_with_ac_pf"})


def _check_stage2_ac_pf(n, cfg) -> list[Issue]:
    """
    Pre-flight checks for the Stage 2 (post-LOPF AC Power Flow) workflow.

    Runs only when `run_ac_pf_after_lopf=True` on the LOPF path. Catches the
    common failure modes BEFORE the LP completes — saves the user a 5-minute
    optimisation only for `n.pf()` to error on the back end.

    Issues raised here:
      • Hard error if the network has investment periods (`_check_no_stages`).
      • Hard error if any Line has both `r=0` AND `x=0` — produces a
        singular admittance matrix; Newton-Raphson cannot start.
      • Hard error if `ac_pf_slack_bus` names a bus without a generator in
        service: the flow's slack is a generator.
      • Warn if no generator has `control='Slack'` AND the user didn't set
        an explicit `ac_pf_slack_bus` — PyPSA will pick
        one, but flag it so users understand the auto-pick is happening.
      • Warn if more than one Slack-controlled generator exists in the same
        sub-network — PyPSA needs exactly one slack per island.
    """
    out: list[Issue] = []

    out += _check_no_stages(n)

    # Zero-impedance lines: singular Y-bus
    if not n.lines.empty:
        if "r" in n.lines.columns and "x" in n.lines.columns:
            for name in n.lines.index:
                r = n.lines.at[name, "r"]
                x = n.lines.at[name, "x"]
                if _is_finite(r) and _is_finite(x) and float(r) == 0 and float(x) == 0:
                    out.append(_err("stage2_zero_impedance", "Line", str(name),
                        "Line has both r=0 and x=0 — singular admittance. "
                        "Newton-Raphson cannot start. Set a non-zero reactance."))

    # Slack-controlled generator OR explicit slack-bus override OR auto-pick
    # is acceptable. Only warn when none of those are in place AND the user
    # might be expecting their network to "just work".
    user_bus = (getattr(cfg, "ac_pf_slack_bus", "") or "").strip()
    if user_bus in n.buses.index:
        from services.ac_pf_service import no_slack_generator, slack_candidates

        if slack_candidates(n, user_bus).empty:
            out.append(_err("stage2_slack_bus_no_generator", "Bus", user_bus,
                no_slack_generator(user_bus)))
    elif user_bus:
        from services.ac_pf_service import slack_bus_gone

        out.append(_warn("stage2_slack_bus_gone", "", "", slack_bus_gone(user_bus)))
    if not user_bus:
        gen_slack_count = 0
        bus_slack_count = 0
        if not n.generators.empty and "control" in n.generators.columns:
            gen_slack_count = int((n.generators["control"].astype(str).str.lower() == "slack").sum())
        if "control" in n.buses.columns:
            bus_slack_count = int((bus_controls(n).str.lower() == "slack").sum())
        if gen_slack_count == 0 and bus_slack_count == 0:
            out.append(_warn("stage2_no_explicit_slack", "", "",
                "No generator or bus has control='Slack' and ac_pf_slack_bus is "
                "blank. Stage 2 will use the first generator in service of each "
                "electrical island. Set a Slack generator (right panel → Control) "
                "to take control of the choice."))

        # Multi-slack within one sub-network — only a warning since PyPSA's
        # pf() will demote duplicates, but the choice is non-deterministic.
        if gen_slack_count > 1:
            out.append(_warn("stage2_multi_slack", "", "",
                f"{gen_slack_count} generators are Slack-controlled. PyPSA "
                "expects at most one Slack per electrical island; multiple "
                "Slacks may produce non-deterministic dispatch. Pick one "
                "Slack generator or set ac_pf_slack_bus explicitly."))

    return out


def _check_inventory_cadence(n) -> list[Issue]:
    """A representative-period network refuses a Store whose `delivery_interval_h` (hours between shipments out of
    it, absent or 0 = continuous) exceeds the hours its period holds in a row (grid-to-process 09, design §2.4).

    Representative: some period's snapshots stand for more hours than they hold (Σ objective weighting > Σ stores
    weighting; the staged week templates: 8,760 vs 168). Its store cycles within that span and repeats, so it cannot
    carry product to a shipment further away; the chronological year (`stage_network(time_base="year")`, every
    weighting 1) can.
    Inferred from the weightings, so it needs no marker on the network."""
    if n.stores.empty or "delivery_interval_h" not in n.stores.columns:
        return []
    w = n.snapshot_weightings
    period = w.index.get_level_values(0) if isinstance(w.index, pd.MultiIndex) else np.zeros(len(w))
    hours = w[["objective", "stores"]].groupby(period).sum()
    representative = hours[hours["objective"] > hours["stores"] * (1 + 1e-9)]
    if representative.empty:
        return []
    span = float(representative["stores"].min())
    interval = pd.to_numeric(n.stores["delivery_interval_h"], errors="coerce")
    return [_err("inventory_cadence_needs_year", "Store", str(name),
                 f"Inventory {name} is delivered every {float(h):g} h, but each period holds {span:g} hours in a "
                 f"row (a representative period, repeated), so it cannot carry product to its next shipment. "
                 f"Build the plan on the chronological year time base, or make the delivery continuous or at "
                 f"most every {span:g} h.")
            for name, h in interval.items() if _is_finite(h) and float(h) > span + 1e-9]


def _positive_somewhere(n, list_name: str, attr: str, name: str) -> bool:
    """Whether a component's `attr` is > 0 at any snapshot: its series where it has one, else its static value."""
    series = getattr(n, f"{list_name}_t", {}).get(attr) if hasattr(n, f"{list_name}_t") else None
    if series is not None and name in getattr(series, "columns", ()):
        v = pd.to_numeric(series[name], errors="coerce")
        return bool((v > 0).any())
    static = getattr(n, list_name)
    return attr in static.columns and _is_finite(static.at[name, attr]) and float(static.at[name, attr]) > 0


def _link_outputs(n, name: str) -> list[str]:
    """The buses a Link delivers to: bus1, and every further port (bus2 up to bus9) where efficiencyN is > 0 at
    any snapshot (a heat pump's low-grade source has a negative efficiency2 and is an input). Not
    `defaults_pack.pricing._link_outputs`: that one reads static efficiencies only and returns carriers."""
    links = n.links
    out = [str(links.at[name, "bus1"])]
    for i in range(2, 10):
        bus = str(links.at[name, f"bus{i}"]).strip() if f"bus{i}" in links.columns else ""
        if bus and bus != "nan" and _positive_somewhere(n, "links", f"efficiency{i}", name):
            out.append(bus)
    return out


def _can_deliver(n, list_name: str, name: str) -> bool:
    """A Generator or Link with capacity (p_nom > 0 or extendable) and p_max_pu > 0 at some snapshot."""
    df = getattr(n, list_name)
    sized = (_is_finite(df.at[name, "p_nom"]) and float(df.at[name, "p_nom"]) > 0) or bool(
        df.at[name, "p_nom_extendable"])
    return sized and _positive_somewhere(n, list_name, "p_max_pu", name)


class _LevelRule(NamedTuple):
    level_col: str        # the Bus column stating the level
    reach_col: str        # the Link column stating the device's reach
    code: str
    bus_label: str        # the card labels, in running text
    reach_label: str
    unit: str


_LEVEL_RULES = (_LevelRule("temperature_c", "max_supply_temp_c", "heat_level_above_reach", "supply temperature",
                           "max supply temperature", "°C"),
                _LevelRule("pressure_bar", "max_pressure_bar", "steam_level_above_reach", "header pressure",
                           "max steam pressure", "barg"))


def _check_heat_levels(n) -> list[Issue]:
    """Heat and steam levels (grid-to-process issue 15, design §2.6): a device may not feed a level above its
    reach, and every level with demand has a supplier. The bus states its level (`temperature_c`, `pressure_bar`),
    the Link its reach (`max_supply_temp_c`, `max_pressure_bar`); a level or reach left empty skips the rule, so a
    network without levels is checked as before. Errors: the LP would deliver heat the device cannot make."""
    from services.process_heat import LEVEL_COLUMNS, level_label

    buses = n.buses
    if not any(c in buses.columns for c in LEVEL_COLUMNS):
        return []
    out: list[Issue] = []
    links = n.links
    for level_col, reach_col, code, bus_label, reach_label, unit in _LEVEL_RULES:
        if level_col not in buses.columns or reach_col not in links.columns:
            continue
        for name in links.index:
            reach = links.at[name, reach_col]
            if not _is_finite(reach):
                continue
            for bus in _link_outputs(n, name):
                level = buses.at[bus, level_col] if bus in buses.index else None
                if _is_finite(level) and float(level) > float(reach):
                    out.append(_err(code, "Link", str(name),
                                    f"Link \u201c{name}\u201d feeds bus \u201c{bus}\u201d, {level_label(n, bus)}, but its "
                                    f"{reach_label} is {float(reach):g}\u00a0{unit}, below the {bus_label} of the "
                                    f"bus: raise the {reach_label} if the device reaches {float(level):g}\u00a0{unit}, "
                                    "or connect the link to a level it can reach."))

    level_buses = [b for b in buses.index
                   if any(c in buses.columns and _is_finite(buses.at[b, c]) for c in LEVEL_COLUMNS)]
    if not level_buses:
        return out
    loads = n.loads
    demand = {str(b) for b in level_buses
              if any(_positive_somewhere(n, "loads", "p_set", ld) for ld in loads.index[loads["bus"] == b])}
    supplied: set[str] = set()
    for g in n.generators.index:
        if _can_deliver(n, "generators", g):
            supplied.add(str(n.generators.at[g, "bus"]))
    for name in links.index:
        if not _can_deliver(n, "links", name):
            continue
        outs = _link_outputs(n, name)
        if not _positive_somewhere(n, "links", "efficiency", name):
            outs = outs[1:]  # bus1 receives nothing at efficiency 0
        supplied.update(outs)
    for bus in sorted(demand - supplied):
        out.append(_err("level_without_supplier", "Bus", bus,
                        f"Bus \u201c{bus}\u201d, {level_label(n, bus)}, has demand but nothing that can supply it: add a "
                        "generator or a link that delivers to it, with capacity above 0."))
    return out


def _check_storage_cyclic_initial(n) -> list[Issue]:
    """
    When cyclic_state_of_charge=True, PyPSA ignores state_of_charge_initial
    and instead enforces SoC(0) = SoC(end). A non-zero initial SoC then has
    no effect — common silent gotcha after toggling cyclic on/off.
    """
    out: list[Issue] = []
    if n.storage_units.empty:
        return out
    if "cyclic_state_of_charge" not in n.storage_units.columns or \
            "state_of_charge_initial" not in n.storage_units.columns:
        return out
    for name in n.storage_units.index:
        if not bool(n.storage_units.at[name, "cyclic_state_of_charge"]):
            continue
        soc = n.storage_units.at[name, "state_of_charge_initial"]
        if _is_finite(soc) and float(soc) > 0:
            out.append(_warn("storage_initial_ignored", "StorageUnit", str(name),
                f"cyclic_state_of_charge=True so state_of_charge_initial={soc} is ignored. "
                "PyPSA enforces SoC(start)=SoC(end) instead."))
    return out


def _check_battery_own_running_cost(n, solver_config) -> list[Issue]:
    """A battery whose cell wear the sizing charges, with a running cost of its own that may stand for the same wear
    (projects made from older examples, owner decision WEAR-OLD-1). Named with a button, never changed unasked."""
    from services.solver.battery_wear import batteries, out_of_range, unreadable

    out = [_warn("battery_wear_not_counted", "StorageUnit", name,
                 f"Sizing can't count the wear of the cells of “{name}”: {found['rule']}.")
           for name, found in out_of_range(n, solver_config).items()]
    if unreadable(n):
        out.append(_warn("battery_wear_unreadable", "", "",
                         "The saved record of battery wear can't be read, so the results leave the wear out. "
                         "Solve again to count it."))
    return out + [_warn("battery_wear_counted_twice", "StorageUnit", name,
                  f"“{name}” has a running cost of {b['own_cost']:g} EUR/MWh. Sizing already counts the wear of its "
                  "cells. If this cost stands for wear, wear is counted twice: set it to 0. If it stands for "
                  "something else, keep it.")
            for name, b in batteries(n, solver_config).items() if b["own_cost"] > 0]


def _check_p_max_pu_bounds(n) -> list[Issue]:
    """
    p_max_pu values should lie in [0, 1] — values above 1 mean "dispatch
    above nameplate" which is physically impossible (and possibly a unit
    confusion: user thinking p_max_pu is in MW).
    """
    out: list[Issue] = []
    if not hasattr(n.generators_t, "p_max_pu") or n.generators_t.p_max_pu.empty:
        return out
    df = n.generators_t.p_max_pu
    for col in df.columns:
        v = df[col]
        if _is_finite(v.max()) and float(v.max()) > 1.0 + 1e-9:
            out.append(_warn("p_max_pu_above_one", "Generator", col,
                f"time-varying p_max_pu max={v.max():.3f} > 1. "
                "Values are fractions of p_nom; >1 means dispatching above nameplate."))
    return out


# Phase 12f. The five LP bounds whose PyPSA class default is FINITE, and in
# which a non-finite value therefore has no meaning.
#
# linopy does not clamp a bound it cannot read — it MASKS THAT CONSTRAINT ROW
# OUT OF THE PROBLEM, so the asset is unconstrained there. Measured on PyPSA
# 1.3.0 / HiGHS: `p_max_pu = [0.5, NaN, 1.0]` on a 100 MW unit against a 500 MW
# load dispatches `[50, 500, 100]` — five times nameplate; `p_min_pu` with a
# NaN hour runs a generator as a −900 MW load; a NaN STATIC `p_max_pu` gives
# five times nameplate in every hour.
#
# The set is exactly these five because the defect is "NaN where NaN has no
# meaning". `ramp_limit_up`/`down` are NOT here and must never be added: their
# class default IS NaN, and `pypsa/optimization/constraints.py:1046` masks the
# row on purpose — `no_up_limit = limit_up.isnull() & limit_start.isnull()` —
# so a null ramp limit is the documented way to say "this unit has no ramp
# limit". Including them would block every network in this repository: the
# golden fixture alone carries eight non-finite `ramp_limit_*` cells and zero
# on the five.
#
# Three more finite-default attributes mask a storage ENERGY-BALANCE row and
# are deliberately out of scope, recorded rather than forgotten (plan v6,
# amendment 2): `StorageUnit.inflow`, `StorageUnit.state_of_charge_initial`,
# `Store.e_initial` — measured objective 40 000 → 10 000, a 200 MWh battery
# becoming a free 300 MWh source. They are constraint constants, not bounds.
#
# Not duplicated here because each is already a blocking ERROR of its own:
# `p_nom_min`/`s_nom_min`/`e_nom_min` (`_check_extendable_bounds`), `max_hours`
# (`storage_max_hours_invalid`), `Load.p_set` (`load_p_set_nan`).
FINITE_DEFAULT_BOUNDS = ("p_max_pu", "p_min_pu", "s_max_pu",
                         "e_max_pu", "e_min_pu")

# ── Phase 12g: the rule, widened to every finite-default LP input ──────────
#
# 12f refused NaN in five BOUNDS. Measuring the premise of the next backlog
# item ("three storage constants mask an energy-balance row") widened it: on
# two fixtures a NaN in twenty-three distinct finite-default attributes changes
# the plan silently and one crashes the build, through five mechanisms — a
# cost term dropped (the unit is free), a conversion term dropped, the SoC
# carry-over dropped (the store forgets its charge), a balance right-hand side
# dropped (the store is a free source; a CO2 cap vanishes), an asset dropped
# from the nodal balance (`sign`). What they share: PyPSA's own `n.add(attr=None)`
# and `n.add(attr=NaN)` both write the class default for every one of them, so
# for an attribute whose default is FINITE, NaN is never PyPSA's spelling of
# "unset" — its spelling of unset IS the default. A NaN cell there can only be
# manufactured by a write that bypasses `n.add`.
#
# The set is read from PyPSA's component metadata, never enumerated by hand:
# `status` starts with "Input", numeric type, finite default. Every attribute
# whose default is NaN or ±inf is out by construction — `ramp_limit_*`,
# `Generator.p_set`, `state_of_charge_set`, `*_nom_max`, `lifetime` — and so
# is every custom GUI column (`outage_rate_value`, `discount_rate`, …), which
# the table does not describe. Censused before it was trusted: 392 of 392
# networks reaching `optimize()` in the full suite carry no such cell, and
# neither does the golden fixture.
#
# The component set is PINNED, not "everything": the review of plan v1 found
# the walk would otherwise reach `Bus.v_nom` (checked elsewhere), Carrier
# (checked elsewhere), Shunt and LineType (PF-only) — and found that
# `GlobalConstraint.constant`, finite default 0.0, silently DELETES a CO2 cap
# when NaN (measured gas 100 → 300 MWh), so it is in.
NONFINITE_INPUT_COMPONENTS = ("Generator", "Link", "Line", "Transformer",
                              "StorageUnit", "Store", "Load", "GlobalConstraint")

# `(component, attribute)` pairs a SPECIFIC check already refuses when NaN
# (`*_efficiency_invalid`, `storage_max_hours_invalid`, `line_x_invalid`,
# `load_p_set_nan`). The generic walk skips them so the user reads one
# sentence. The review of plan v1 rejected the alternative — dropping the
# generic issue when an existing message "names the attribute" — because
# Line's attributes are single letters and `line_x_invalid`'s message contains
# `b` (in "be"), `r` ("reactance") and `g` ("got"). `*_nom` is owned
# row-conditionally: `_check_extendable_bounds` refuses a non-finite nominal
# only on a NON-extendable row, so an extendable row's NaN `p_nom` is the
# generic walk's (with the neutral sentence — the LP does not read it there).
_OWNED_BY_SPECIFIC_CHECK = frozenset({
    ("Generator", "efficiency"), ("Link", "efficiency"),
    # `link_efficiency_invalid` also refuses NaN in `efficiency{i}` on rows whose
    # `bus{i}` is populated (12g shipped-code review, finding 2: without these
    # a three-port link's NaN `efficiency2` was reported twice).
    ("Link", "efficiency2"), ("Link", "efficiency3"), ("Link", "efficiency4"),
    ("StorageUnit", "efficiency_store"), ("StorageUnit", "efficiency_dispatch"),
    ("StorageUnit", "max_hours"),
    ("Line", "x"), ("Transformer", "x"),
    ("Load", "p_set"),
})
_NOM_ATTR = {"Generator": "p_nom", "Link": "p_nom", "StorageUnit": "p_nom",
             "Store": "e_nom", "Line": "s_nom", "Transformer": "s_nom"}

_COST_ATTRS = frozenset({"marginal_cost", "marginal_cost_quadratic",
                         "marginal_cost_storage", "spill_cost", "stand_by_cost",
                         "start_up_cost", "shut_down_cost", "capital_cost",
                         "fom_cost"})
_STORAGE_CONSTANTS = frozenset({"inflow", "state_of_charge_initial", "e_initial"})
_MULTIPORT_RE = re.compile(r"^(efficiency|delay)(\d+)$")


def _nonfinite_category(component: str, attr: str, default) -> tuple[str, str]:
    """``(code, consequence)`` for a non-finite cell in ``attr``.

    One code per consequence CATEGORY, because "a 100 MW unit can dispatch
    500 MW" is the wrong sentence for a missing cost; and one consequence
    sentence per attribute within it, because the review of plan v1 measured
    three of the category sentences false (`standing_loss` NaN does not make a
    store lossless — it drops the carry-over, so the store forgets its charge
    every hour; `up_time_before` NaN ADDS a ramp constraint; `delay` NaN drops
    the receiving end). Attributes the LP never reads get a neutral sentence
    rather than a consequence that is not true.
    """
    dflt = f"{default:g}" if isinstance(default, (int, float)) else str(default)
    if attr in FINITE_DEFAULT_BOUNDS:
        return ("nonfinite_bound",
                "PyPSA drops the constraint rather than defaulting it, so the "
                "asset would be unconstrained (a 100 MW unit can dispatch 500 MW)")
    if attr in _COST_ATTRS:
        return ("nonfinite_cost",
                "the cost term is dropped from the objective, so the asset is "
                "dispatched or built as if it were free")
    if attr == "standing_loss":
        return ("nonfinite_efficiency",
                "the carry-over of stored energy between hours is dropped, so "
                "the store forgets its charge every hour and cannot shift energy")
    if attr in ("efficiency", "efficiency_store", "efficiency_dispatch") \
            or _MULTIPORT_RE.match(attr) and attr.startswith("efficiency"):
        return ("nonfinite_efficiency",
                "the conversion term is dropped from the energy balance")
    if attr in _STORAGE_CONSTANTS:
        return ("nonfinite_storage_constant",
                "the energy balance's right-hand side is dropped for that row, "
                "so the store becomes a free source of energy")
    if component == "GlobalConstraint" and attr == "constant":
        return ("nonfinite_storage_constant",
                "the constraint row is dropped, so the cap or floor it "
                "expresses vanishes from the problem")
    if attr in ("up_time_before", "down_time_before"):
        return ("nonfinite_input",
                "PyPSA reads it as 'the unit was off', which adds a start-up "
                "ramp constraint the plan did not ask for")
    if _MULTIPORT_RE.match(attr) or attr == "delay":
        return ("nonfinite_input",
                "the receiving end is dropped from the nodal balance, so the "
                "link consumes and delivers nothing")
    if attr == "sign":
        return ("nonfinite_input",
                "the asset is dropped from the nodal balance entirely")
    return ("nonfinite_input",
            f"PyPSA gives this attribute a finite default ({dflt}) and cannot "
            "represent 'unset' here")


_NUMERIC_TYPES = ("float", "int", "static or series", "series",
                  "static or piecewise or series")


def finite_default_inputs(comp_or_defaults) -> dict[str, tuple[float, bool, str]]:
    """``{attribute: (default, varying, type)}`` for every numeric INPUT
    attribute of a component whose class default is finite — read from the
    component's own metadata (``defaults``, or the older ``attrs``) so the set
    follows the installed PyPSA and a multi-port link's ``efficiency2``/``delay2``
    appear when the network has one.

    Falls back to 12f's five bounds when the table is unreadable: a check
    that quietly covered nothing on a PyPSA that reshaped its metadata would
    be a check removed without a trace.
    """
    d = getattr(comp_or_defaults, "defaults", None)
    if d is None:
        d = getattr(comp_or_defaults, "attrs", None)
    if d is None:
        d = comp_or_defaults
    out: dict[str, tuple[float, bool, str]] = {}
    try:
        for attr, row in d.iterrows():
            status = str(row.get("status", "")).strip()
            if not status.startswith("Input"):
                continue
            typ = str(row.get("type", "")).strip()
            if typ not in _NUMERIC_TYPES:
                continue
            try:
                dv = float(row.get("default"))
            except (TypeError, ValueError):
                continue
            if not np.isfinite(dv):
                continue
            out[str(attr)] = (dv, bool(row.get("varying", False)), typ)
    except Exception:                                         # noqa: BLE001
        return {b: (1.0 if b.endswith("max_pu") else 0.0, True, "static or series")
                for b in FINITE_DEFAULT_BOUNDS}
    return out


def _dynamic_frame_as_read(frame, snaps):
    """The frame PyPSA would READ over ``snaps``, aligned ONCE for every
    column, or ``None`` when the frame is not in force for this network.

    A dynamic frame is judged against the horizon, not against itself: the
    LP reads `_t` reindexed onto `n.snapshots` (measured — a 2-row frame on a
    3-snapshot network dispatches `[50, 60, 500]`, and a zero-row frame with
    a column is NaN in every hour), so a column that merely holds finite
    cells has not been checked. The alignment mirrors
    `routers.network._reapply_user_ts_to_network`, which is what the
    foreground solve applies before the LP:

      * index equals the snapshots → as is;
      * flat frame, MultiIndex snapshots → broadcast by the timestep level
        (positional lookup, since the level carries duplicate labels);
      * MultiIndex frame, flat snapshots → the reapply DROPS the frame, so
        it is not in force and the static cell governs → ``None``;
      * anything else → ``reindex`` (a duplicate-label index cannot be
        reindexed and is judged as it stands).

    Aligned per frame rather than per column (plan-v1 review, finding 11):
    on an 8 760 h network with 900 assets the per-column form cost 117 ms
    per call against 21 ms.
    """
    if snaps is None or not len(snaps) or frame.index.equals(snaps):
        return frame
    frame_multi = isinstance(frame.index, pd.MultiIndex)
    snaps_multi = isinstance(snaps, pd.MultiIndex)
    if frame_multi and not snaps_multi:
        return None
    if snaps_multi and not frame_multi:
        pos = frame.index.get_indexer(snaps.get_level_values(-1))
        out = frame.iloc[np.where(pos >= 0, pos, 0)].to_numpy(dtype=float, copy=True)
        out[pos < 0, :] = np.nan
        return pd.DataFrame(out, index=snaps, columns=frame.columns)
    try:
        return frame.reindex(snaps)
    except Exception:                                         # noqa: BLE001
        return frame


def _dynamic_column_as_read(frame, name, snaps):
    """Single-column form of `_dynamic_frame_as_read`, kept for callers that
    judge one series."""
    aligned = _dynamic_frame_as_read(frame[[name]], snaps)
    return None if aligned is None else aligned[name].to_numpy(dtype=float)


def _nonfinite_input_hits(n) -> list[tuple[str, str, str, int, int]]:
    """``(component, attribute, name, n_bad, n_total)`` per offending cell or
    column, over every finite-default numeric input of the pinned components.

    ``n_total`` is 1 for a static cell and the snapshot count for a dynamic
    column, so the caller can say "3 of 5 hours" without re-deriving it.
    """
    hits: list[tuple[str, str, str, int, int]] = []
    # `n.components.values()` first: `iterate_components` is deprecated in
    # PyPSA 1.0 and removed in 2.0. The old call stays as the fallback for an
    # older PyPSA. (The first version iterated `n.components` itself, which
    # yields the unhashable `Components` objects, raised every time and ran
    # the fallback with its DeprecatedWarning.) When neither path works this
    # RAISES rather than returning an empty list.
    try:
        comps = list(n.components.values())
    except Exception:                                         # noqa: BLE001
        comps = list(n.iterate_components())
    # `or ()` would raise here: a pandas Index has no truth value, and a
    # multi-period network's snapshots are a MultiIndex.
    _snaps = getattr(n, "snapshots", None)
    n_snap = 0 if _snaps is None else int(len(_snaps))
    for comp in comps:
        cname = str(getattr(comp, "name", None) or getattr(comp, "list_name", ""))
        if cname not in NONFINITE_INPUT_COMPONENTS:
            continue
        static = getattr(comp, "static", None)
        if static is None:
            static = getattr(comp, "df", None)
        dynamic = getattr(comp, "dynamic", None)
        if dynamic is None:
            dynamic = getattr(comp, "pnl", None)
        inputs = finite_default_inputs(comp)
        static_names: set[str] = set()
        if static is not None:
            try:
                static_names = {str(x) for x in static.index}
            except Exception:                                 # noqa: BLE001
                static_names = set()
        nom = _NOM_ATTR.get(cname)
        ext_col = f"{nom}_extendable" if nom else None

        def _owned(attr: str, name, dynamic: bool = False) -> bool:
            """Whether a specific check already refuses NaN in this cell.

            The efficiency checks read the STATIC column only — the anti-gap
            test found a dynamic NaN `efficiency` refused by nobody on its
            first run — so ownership of a dynamic cell is narrower: only
            `Load.p_set`, whose `load_p_set_nan` reads the series.
            """
            if (cname, attr) in _OWNED_BY_SPECIFIC_CHECK:
                if not dynamic:
                    return True
                return (cname, attr) == ("Load", "p_set")
            if nom and attr == nom and static is not None \
                    and ext_col in getattr(static, "columns", []):
                try:
                    return not bool(static.at[name, ext_col])
                except Exception:                             # noqa: BLE001
                    return False
            return False

        def _port_absent(attr: str, name) -> bool:
            """`efficiency{i}`/`delay{i}` on a row whose `bus{i}` is empty is
            inert (the port does not exist) — the same gate
            `link_efficiency_invalid` applies."""
            m = _MULTIPORT_RE.match(attr)
            if not m or static is None:
                return False
            bus_col = f"bus{m.group(2)}"
            if bus_col not in getattr(static, "columns", []):
                return True
            try:
                v = static.at[name, bus_col]
            except Exception:                                 # noqa: BLE001
                return True
            return v is None or (isinstance(v, float) and np.isnan(v)) or str(v) == ""

        for attr in inputs:
            # The dynamic frame is resolved FIRST because the static branch
            # needs to know which names it shadows.
            frame = None
            if dynamic is not None:
                try:
                    frame = dynamic.get(attr)
                except AttributeError:
                    frame = getattr(dynamic, attr, None)
            if frame is not None and not len(getattr(frame, "columns", [])):
                frame = None
            aligned = None
            if frame is not None:
                try:
                    aligned = _dynamic_frame_as_read(frame, _snaps)
                except Exception:                             # noqa: BLE001
                    aligned = None
            dyn_names: set[str] = set()
            if aligned is not None:
                try:
                    dyn_names = {str(x) for x in aligned.columns}
                except Exception:                             # noqa: BLE001
                    dyn_names = set()
            # static — SKIPPING any asset that carries a dynamic column in
            # force for the same attribute: PyPSA reads `_t` first, so the
            # static cell is inert beneath it and the dynamic branch judges
            # the column against the horizon instead.
            if static is not None and attr in getattr(static, "columns", []):
                try:
                    col = static[attr].to_numpy(dtype=float)
                except (TypeError, ValueError):
                    col = None
                if col is not None:
                    bad = ~np.isfinite(col)
                    for name in static.index[bad]:
                        if str(name) in dyn_names or _owned(attr, name) \
                                or _port_absent(attr, name):
                            continue
                        hits.append((cname, attr, str(name), 1, 1))
            # dynamic — vectorised over the aligned block; SKIPPING a column
            # whose name is not an asset of the component (a ghost column
            # PyPSA warns about and ignores).
            if aligned is None:
                continue
            try:
                block = aligned.to_numpy(dtype=float)
            except (TypeError, ValueError):
                continue
            if block.ndim != 2 or not block.size:
                if block.ndim == 2 and block.shape[0] == 0:
                    # zero-row frame: every column is NaN over the horizon
                    for name in aligned.columns:
                        if static is not None and str(name) not in static_names:
                            continue
                        if _owned(attr, name, dynamic=True) or _port_absent(attr, name):
                            continue
                        hits.append((cname, attr, str(name), n_snap, n_snap))
                continue
            n_bad_per_col = (~np.isfinite(block)).sum(axis=0)
            n_total = int(block.shape[0]) or n_snap
            for k, name in enumerate(aligned.columns):
                n_bad = int(n_bad_per_col[k])
                if not n_bad:
                    continue
                if static is not None and str(name) not in static_names:
                    continue
                if _owned(attr, name, dynamic=True) or _port_absent(attr, name):
                    continue
                hits.append((cname, attr, str(name), n_bad, n_total))
    return hits


def _check_nonfinite_inputs(n) -> list[Issue]:
    """★ Phase 12f/12g. A non-finite value in a finite-default LP input is an
    ERROR, not a warning: the LP will otherwise build a plan the network
    cannot deliver (five times nameplate, a free store, a vanished cap), and
    this codebase reserves ERROR for exactly that.

    Two shapes, because they read differently to the user. A column that
    covers only part of the horizon is a COVERAGE problem — the user uploaded
    a representative week and then extended the snapshots, which is a routine
    workflow and not corrupt data — and its message says how much is covered.
    Anything else is a value that has no meaning where it sits.
    """
    issues: list[Issue] = []
    meta_cache: dict[str, dict] = {}
    for comp, attr, name, n_bad, n_total in _nonfinite_input_hits(n):
        if comp not in meta_cache:
            try:
                meta_cache[comp] = finite_default_inputs(n.components[comp])
            except Exception:                                 # noqa: BLE001
                meta_cache[comp] = {}
        default = meta_cache[comp].get(attr, (None, None, None))[0]
        code, consequence = _nonfinite_category(comp, attr, default)
        where = f"{comp} '{name}'"
        restore = (f"clear the field to restore its default ({default:g})"
                   if isinstance(default, (int, float)) else
                   "clear the field to restore its default")
        if n_total > 1 and n_bad < n_total:
            covered = n_total - n_bad
            issues.append(_err(
                f"{code}_partial_coverage", comp, name,
                f"{where}: the '{attr}' series covers {covered} of {n_total} "
                f"snapshots — {n_bad} hour(s) have no value. PyPSA does not "
                f"fall back to a default for those hours: {consequence}. "
                "Extend the series to the full horizon, or shorten the "
                "horizon to match it.",
            ))
        else:
            issues.append(_err(
                code, comp, name,
                f"{where}: '{attr}' is not a finite number"
                + (f" in {n_bad} of {n_total} snapshots" if n_total > 1 else "")
                + f". PyPSA does not default it at solve time: {consequence}. "
                f"Enter a value, or {restore}.",
            ))
    return issues


# 12f's names, kept: the three solver checkpoints and both loop guards import
# them, and through the alias they now cover the whole input set.
_nonfinite_bound_hits = _nonfinite_input_hits


def _check_nonfinite_bounds(n) -> list[Issue]:
    """What stops a solve that is under way: the refusals alone, without the parts that are switched off."""
    return [i for i in _notes_for_parts_that_are_off(n, _check_nonfinite_inputs(n)) if i.severity == "error"]


def _zero_cost_generators(n) -> list[str]:
    """Generators the `gen_zero_costs` warning counts.

    All three static costs are 0 (`overnight_cost > 0` also feeds
    `capital_cost` at solve time via the annuity recompute, so a unit with
    it set is not cost-less). Exempt (P30, B5): a unit whose marginal cost
    is a TIME SERIES (`generators_t.marginal_cost` column — the static 0 is
    a placeholder) and a unit with a `generators_t.p_max_pu` PROFILE (a
    variable renewable, whose output the weather fixes). A fixed
    dispatchable unit at zero cost still counts: its dispatch is
    indeterminate.

    Also exempt (decision study S4, review v2 N2-v2): a site's grid supply
    is a zero-cost Generator BY DESIGN — since U2 WP6 the tariff lives in the
    solver config's commercial block, and the engine prices it on the meter
    Links for each solve only (`lp_bindings.materialise_poc_prices`; nothing
    is stored on the Links) — so a Generator tagged `eh_role=grid_supply` is
    not an indeterminate cost-less unit.
    """
    g = n.generators
    if g.empty or "capital_cost" not in g.columns or "marginal_cost" not in g.columns:
        return []
    oc = g["overnight_cost"].fillna(0) if "overnight_cost" in g.columns \
        else pd.Series(0.0, index=g.index)
    grid_supply = (g["eh_role"].astype(str) == "grid_supply") if "eh_role" in g.columns \
        else pd.Series(False, index=g.index)
    mask = ((g["capital_cost"].fillna(0) == 0) & (g["marginal_cost"].fillna(0) == 0)
            & (oc == 0) & ~grid_supply)
    series = set(n.generators_t.marginal_cost.columns) | set(n.generators_t.p_max_pu.columns)
    return [str(name) for name in g.index[mask] if name not in series]


def _check_unweighted_start_costs(n) -> list[Issue]:
    """PyPSA 1.1.2 leaves start-up and shut-down costs unweighted (``services.solver.process_uc``).
    On a weighted user network that is existing behaviour, so a warning, not a refusal; the
    template rules (``services.process_template_rules``) refuse the same case. A cost the solve's
    weighting term covers (``process_uc.add_start_cost_weighting``) is weighted and not listed."""
    from services.solver.process_uc import unweighted_start_cost_units

    return [_warn("uc_start_cost_unweighted", comp, name,
                  f"{attr} = {value:g} on a weighted network: PyPSA does not multiply it by the "
                  "snapshot or period weighting, so the objective undercounts it. Model a restart "
                  "as min_down_time with the shortfall slack, or put the cost in stand_by_cost.")
            for comp, name, attr, value in unweighted_start_cost_units(n)]


def _check_safety_tier_off_critical_bus(n) -> list[Issue]:
    """A `safety`-tier process unit draws from a bus the design keeps on the critical supply (the `eh_critical`
    bus, grid-to-process ticket 08): the tier prices its stop at VoLL, the bus is what the island keeps fed. The
    two stay separate fields, so a unit off that bus is a warning, not a refusal."""
    links = n.links
    if links.empty or "criticality_tier" not in links.columns:
        return []
    from services.adequacy.eh_columns import _as_bool

    crit = {b for b in n.buses.index if _as_bool(n.buses.at[b, "eh_critical"])} \
        if "eh_critical" in n.buses.columns else set()
    safety = links.index[links["criticality_tier"].astype(str).str.strip() == "safety"]
    return [_warn("safety_tier_off_critical_bus", "Link", str(name),
                  f"Criticality tier 'safety' but its supply bus {links.at[name, 'bus0']!r} is not a critical "
                  "bus (eh_critical): its stop is priced at VoLL, yet the island would not keep it fed. Put "
                  "it on the critical bus, or choose another tier.")
            for name in safety if str(links.at[name, "bus0"]) not in crit]


def _check_lost_production_value(n) -> list[Issue]:
    """A bus's `lost_production_value` at or below its buy-in's highest dense marginal cost (a grey purchase carries
    its CO2 in a series): the solve-time shortfall slack would let the LP buy by shedding (ticket 08)."""
    from services.solver.lost_production import refusals

    return [_err("lost_production_value_below_buy_in", "Bus", bus, why) for bus, why in refusals(n)]


def _check_lopf(n, solver_config) -> list[Issue]:
    out: list[Issue] = []

    # Lines / Transformers: x must be > 0 (the LP power-flow constraint uses
    # 1/x as the susceptance), s_nom rules per extendable.
    out += _line_x_check(n.lines, "Line")
    out += _line_x_check(n.transformers, "Transformer")
    out += _check_extendable_bounds(n.lines,        "Line",        "s_nom", True)
    out += _check_extendable_bounds(n.transformers, "Transformer", "s_nom", True)
    out += _check_transformer_types(n)
    out += _check_pmin_pmax(n)
    # Phase 12f: LOPF-only, like the reserve-margin check below it — a PF run
    # reads none of these bounds, so blocking one on them would be a refusal
    # with no standard behind it.
    out += _check_nonfinite_inputs(n)
    out += _check_unbounded_costs(n)
    out += _check_modelling_assumptions(n, solver_config)
    out += _check_sclopf(n, solver_config)
    out += _check_curtailment_cost(n)
    out += _check_snapshot_weights_nyears(n)
    out += _check_loss_magnitude(n, solver_config)
    out += _check_storage_cyclic_initial(n)
    out += _check_battery_own_running_cost(n, solver_config)
    out += _check_inventory_cadence(n)
    out += _check_heat_levels(n)
    out += _check_p_max_pu_bounds(n)
    out += _check_unweighted_start_costs(n)
    out += _check_safety_tier_off_critical_bus(n)
    out += _check_lost_production_value(n)
    out += [_err("gen_uc_param_invalid", comp, unit, sentence)
            for comp in ("Generator", "Link") for unit, sentence in minimum_times.too_long(n.c[comp])]

    # Generators
    out += _check_extendable_bounds(n.generators, "Generator", "p_nom", True)
    out += _check_efficiency(n.generators, "Generator", "efficiency")
    if not n.generators.empty:
        from services import fuel_curve

        cmt = n.generators["committable"] if "committable" in n.generators.columns else None
        ext = n.generators["p_nom_extendable"] if "p_nom_extendable" in n.generators.columns else None
        for name in n.generators.index:
            committable = bool(cmt.loc[name]) if cmt is not None else False
            extendable = bool(ext.loc[name]) if ext is not None else False
            # A modular unit (p_nom_mod > 0) is exact in PyPSA 1.1.2: the build is an integer number of
            # modules and the status counts the modules on (DC study chain 02). Without a module size the
            # build would be continuous and u·p_nom bilinear (PyPSA's big-M), so that stays refused.
            modular = fuel_curve.module_size(n.generators.loc[name]) is not None
            if committable and extendable and not modular:
                out.append(_err("gen_committable_extendable", "Generator", str(name),
                    "PyPSA cannot solve unit-commitment AND continuous capacity-expansion "
                    "in the same generator. Disable one, or set a module size (p_nom_mod) "
                    "so the build is whole units."))
            if committable:
                # UC requires these to be defined; PyPSA defaults are sane (≥0)
                # so we mainly check for NaN / negative values.
                for col in ("min_up_time", "min_down_time",
                            "start_up_cost", "shut_down_cost"):
                    if col in n.generators.columns:
                        v = n.generators.at[name, col]
                        if not _is_finite_nonneg(v):
                            out.append(_err("gen_uc_param_invalid", "Generator", str(name),
                                f"committable=True but {col}={_pretty(v)} (must be finite ≥ 0)."))
        # Cost sanity: zero capital + zero marginal cost in LOPF means the
        # solver has no preference between gens — solvable but probably not
        # what the user meant. Warning only.
        zero_cost = _zero_cost_generators(n)
        if len(zero_cost) > 0:
            # One unit is named so Guided can open it; several are a count, not
            # an element (the flow files them to the section).
            out.append(_warn("gen_zero_costs", "Generator",
                str(zero_cost[0]) if len(zero_cost) == 1 else f"{len(zero_cost)} item(s)",
                f"{len(zero_cost)} generator(s) have capital_cost, "
                "overnight_cost, and marginal_cost all == 0. Result will be indeterminate."))

    # Loads
    out += _check_loads_p_set(n)

    # StorageUnits
    out += _check_extendable_bounds(n.storage_units, "StorageUnit", "p_nom", True)
    out += _check_efficiency(n.storage_units, "StorageUnit", "efficiency_store")
    out += _check_efficiency(n.storage_units, "StorageUnit", "efficiency_dispatch")
    if not n.storage_units.empty:
        for name in n.storage_units.index:
            mh = n.storage_units.at[name, "max_hours"] if "max_hours" in n.storage_units.columns else None
            if not _is_finite_pos(mh):
                out.append(_err("storage_max_hours_invalid", "StorageUnit", str(name),
                    f"max_hours must be > 0 (got {_pretty(mh)})."))
            # state_of_charge_initial within [0, p_nom * max_hours]
            soc = n.storage_units.at[name, "state_of_charge_initial"] \
                if "state_of_charge_initial" in n.storage_units.columns else 0
            p_nom = n.storage_units.at[name, "p_nom"] if "p_nom" in n.storage_units.columns else 0
            if _is_finite(soc) and _is_finite(p_nom) and _is_finite(mh) and float(p_nom) > 0:
                cap = float(p_nom) * float(mh)
                if float(soc) < 0 or float(soc) > cap:
                    out.append(_err("storage_soc_oob", "StorageUnit", str(name),
                        f"state_of_charge_initial={soc} outside [0, {cap}] (=p_nom·max_hours)."))

    # Stores. A split storage's Store and Links are sized together (AS-02:
    # the power tie and the E/P-hour rows), so one priced member prices all
    # three: an unpriced one is not "built free up to the max".
    tied = tied_unpriced_members(n)
    out += [i for i in _check_extendable_bounds(n.stores, "Store", "e_nom", True)
            if not (i.code == "store_no_capital_cost" and ("Store", i.name) in tied)]
    out += [_err("split_storage_sizes", "Store", name,
                 f"Split storage {name}: {why}; change its sizes, bounds or hours.")
            for name, why in size_conflicts(n)]
    out += [_err("split_storage_stages", "Store", name,
                 f"Split storage “{name}” has size limits per period, and the solve cannot yet keep its power and "
                 "its energy together in each period. Remove the limits per period from its charger, discharger "
                 "and cells, or use one battery per stage, each with its build year.")
            for name in staged_members(n)]

    # Links — Link.efficiency is a generic conversion coefficient (not
    # bounded by thermodynamics like Generator.efficiency). Heat pumps
    # routinely sit at COP 3-5; electric trains, regenerative drives, and
    # H2-from-electrolysis-then-back-to-power chains can also push beyond
    # 1 on some legs. Allow any positive value on the primary efficiency.
    link_issues = _check_extendable_bounds(n.links, "Link", "p_nom", True)
    priced_poc = _capacity_priced_poc(solver_config)
    if priced_poc is not None:
        # A tariff capacity item prices the PoC's size in the LP (IC P2
        # WP2.1c-iii): it is not "built free up to the max".
        link_issues = [i for i in link_issues
                       if not (i.code == "link_no_capital_cost" and i.name == priced_poc)]
    link_issues = [i for i in link_issues
                   if not (i.code == "link_no_capital_cost" and ("Link", i.name) in tied)]
    out += link_issues
    out += _check_efficiency(n.links, "Link", "efficiency", upper=None)
    out += _check_link_same_carrier_efficiency(n)
    # Multi-link efficiency2 / efficiency3 / efficiency4 are validated only
    # on rows where the target bus_n is populated — PyPSA ignores eff_n
    # otherwise (see _check_buses). For multi-output Links, a NEGATIVE
    # eff_n is the PyPSA idiom for "this link extracts from bus_n":
    # heat pumps drawing low-grade heat (eff2 = -(COP-1)), CHPs with a
    # cooling sink, regen drives. So we relax BOTH the lower bound (allow
    # negative) AND the upper bound (allow COP > 1). The only thing
    # rejected is NaN / inf and exact zero on a populated bus (which
    # would mean "this output is connected but contributes nothing" — a
    # misconfiguration the user almost certainly didn't intend).
    for eff_col in ("efficiency2", "efficiency3", "efficiency4"):
        if eff_col not in n.links.columns:
            continue
        bus_col = "bus" + eff_col.removeprefix("efficiency")
        if bus_col not in n.links.columns:
            continue
        connected_mask = n.links[bus_col].astype(str).map(
            lambda s: s != "" and s != "nan"
        )
        if not connected_mask.any():
            continue
        sub = n.links.loc[connected_mask]
        # Reject exact zero on a populated bus (likely a configuration
        # mistake), then validate the magnitude is finite — no upper or
        # lower bound otherwise.
        for name in sub.index:
            v = sub.at[name, eff_col]
            if not _is_finite(v):
                out.append(_err("link_efficiency_invalid", "Link", str(name),
                    f"{eff_col} must be finite (got {_pretty(v)})."))
                continue
            if float(v) == 0.0:
                out.append(_err("link_efficiency_invalid", "Link", str(name),
                    f"{eff_col}=0 but {bus_col} is connected. Either set "
                    f"{eff_col} to a non-zero value (positive = produces at "
                    f"{bus_col}, negative = extracts from {bus_col}) or "
                    f"clear {bus_col}."))

    # Carriers — only meaningful when a CO2 global constraint references them.
    # We flag NaN co2_emissions whenever any global constraint exists, since
    # PyPSA's default is 0.0 (finite) and only spreadsheet imports usually
    # produce NaN here.
    if not n.global_constraints.empty and not n.carriers.empty \
            and "co2_emissions" in n.carriers.columns:
        for name in n.carriers.index:
            v = n.carriers.at[name, "co2_emissions"]
            if not _is_finite(v):
                out.append(_err("carrier_co2_nan", "Carrier", str(name),
                    f"co2_emissions={_pretty(v)}; with a global CO2 constraint set, "
                    "every carrier must have a finite emission factor."))

    # Multi-investment-period horizon
    if getattr(solver_config, "multi_investment_periods", False):
        if n.investment_periods.empty:
            out.append(_err("multi_period_no_periods", "", "",
                "multi_investment_periods=True but n.investment_periods is empty. "
                "Configure periods in Model Horizon."))
        else:
            out += _build_year_issues(n, solver_config)

    # Solver availability — only matters for lopf.
    try:
        from linopy.solvers import available_solvers as _avail
        avail = list(_avail)
    except Exception:
        avail = []
    if solver_config.solver_name not in avail:
        out.append(_err("solver_unavailable", "", "",
            f"Solver '{solver_config.solver_name}' is not available. "
            f"Installed: {', '.join(avail) or '(none)'}."))

    return out


# ── public entry point ───────────────────────────────────────────────────────

def _build_year_issues(n, cfg) -> list[Issue]:
    """The assets of a staged project whose build year or lifetime says something the modeller may not expect: in
    service in no investment period, without a build year (E1-47), or ended early only because no lifetime is entered
    (E1-49)."""
    years = period_utils.assumed_life(n, cfg)
    ended = period_utils.ended_by_assumption(n, years=years)
    no_life = {(a["frame"], a["name"]) for a in ended}
    first, last = min(n.investment_periods), max(n.investment_periods)
    out = []
    for asset in period_utils.left_out(n, years=years):
        year, until = asset["build_year"], asset["until"]
        assumed = (asset["frame"], asset["name"]) in no_life
        because = (f"No lifetime is entered, so {years:g} years are assumed (the project's default lifetime), and it "
                   f"ends in {until:.0f}") if assumed else ""
        if asset["why"] == "later":
            code = "asset_unbuildable_period"
            text = (f"Built in {year}, after the last investment period ({last}), so it takes no part in the plan. "
                    "Enter an earlier build year, or add an investment period.")
        elif asset["why"] == "retired":
            code = "asset_retired_before_periods"
            text = (f"Built in {year}. {because}, before the first investment period ({first}): it takes no part in "
                    "the plan. If it still runs, enter its real lifetime.") if assumed else (
                    f"Built in {year} and retired in {until:.0f}, before the first investment period ({first}), so it "
                    "takes no part in the plan. If it still runs, enter a longer lifetime.")
        else:
            code = "asset_between_periods"
            text = (f"Built in {year}. {because}. No investment period lies in between, so it takes no part in "
                    "the plan. Enter its real lifetime, or change its build year.") if assumed else (
                    f"In service from {year} until {until:.0f}, in none of the investment periods, so it takes no part "
                    "in the plan. Change its build year or lifetime, or add an investment period.")
        out.append(_warn(code, _CLASS_OF_FRAME[asset["frame"]], asset["name"], text))
    named_above = {(_CLASS_OF_FRAME[a["frame"]], a["name"])
                   for a in period_utils.left_out(n, years=years)}
    leaving = [a for a in ended if (_CLASS_OF_FRAME[a["frame"]], a["name"]) not in named_above]
    out += [_warn("asset_lifetime_assumed", "", "", note) for note in period_utils.assumed_life_notes(n, leaving)]
    assumed = period_utils.assumed_years(n)
    if assumed:
        named = ", ".join(f"“{a['name']}” until {a['until']:.0f}" for a in assumed[:5])
        more = f" and {len(assumed) - 5} more" if len(assumed) > 5 else ""
        out.append(_warn("asset_build_year_assumed", "", "",
            f"No build year is entered, so these are taken as in service from the first investment period ({first}) "
            f"for their lifetime: {named}{more}. Enter a build year where that is wrong."))
    return out


_CLASS_OF_FRAME = {
    "generators": "Generator", "storage_units": "StorageUnit", "stores": "Store",
    "links": "Link", "lines": "Line", "transformers": "Transformer",
}


def _check_dsr_coherence(n, solver_config) -> list[Issue]:
    """
    Demand-response tier coherence (spec §4.4). Warnings only.
    """
    issues: list[Issue] = []
    price = float(getattr(solver_config, "dsr_price_eur_per_mwh", 0.0) or 0.0)
    if price <= 0:
        return issues
    share = float(getattr(solver_config, "dsr_share_of_load", 0.0) or 0.0)
    buses = [str(b) for b in (getattr(solver_config, "dsr_buses", None) or [])]
    if not buses:
        issues.append(_warn(
            "dsr_enabled_without_buses", "", "",
            "A demand-response price is set but no buses are opted in — the "
            "tier is OFF. DSR is deliberately never applied globally: on a "
            "network that already models flexibility as a real asset it "
            "would count the same response twice. Pick the buses under "
            "Reliability settings.",
        ))
        return issues
    if share <= 0:
        issues.append(_warn(
            "dsr_zero_volume", "", "",
            "Demand response is enabled but its volume share is 0 — the "
            "tier can never dispatch. Set 'dsr_share_of_load' > 0.",
        ))
    su_buses: set[str] = set()
    if not n.storage_units.empty and "bus" in n.storage_units.columns:
        su_buses = set(n.storage_units["bus"].astype(str))
    link_buses: set[str] = set()
    if not n.links.empty:
        for col in ("bus0", "bus1"):
            if col in n.links.columns:
                link_buses |= set(n.links[col].astype(str))
    for bus in buses:
        if bus not in n.buses.index:
            issues.append(_warn(
                "dsr_unknown_bus", "Bus", bus,
                f"DSR opt-in bus '{bus}' does not exist on the network.",
            ))
            continue
        if bus in su_buses or bus in link_buses:
            issues.append(_warn(
                "dsr_double_count_risk", "Bus", bus,
                f"Bus '{bus}' is opted into demand response but already "
                "hosts modelled flexibility (a storage unit or link). The "
                "DSR slack would count the same flexibility twice — either "
                "remove the opt-in or accept the deliberate double count.",
            ))
    return issues


def _check_ens_cap_coherence(solver_config) -> list[Issue]:
    """
    Reliability-target coherence (adequacy spec §5.1 / plan Phase 1 Task 1).
    Pure config checks — no network needed.
    """
    issues: list[Issue] = []
    cap = getattr(solver_config, "ens_cap_permyriad", None)
    try:
        cap = float(cap) if cap is not None else None
    except (TypeError, ValueError):
        cap = None
    zone_mult = getattr(solver_config, "ens_zone_cap_multiple", None)
    if cap is None or cap <= 0:
        if zone_mult is not None:
            issues.append(_warn(
                "ens_zone_multiple_without_cap", "", "",
                "A per-zone ENS ceiling multiple is set but no system ENS "
                "target is — zone ceilings are defined relative to the "
                "target, so nothing is enforced. Set 'ens_cap_permyriad'.",
            ))
        return issues
    voll = float(getattr(solver_config, "voll", 0.0) or 0.0)
    if voll <= 0:
        issues.append(_warn(
            "ens_cap_without_voll", "", "",
            f"An ENS target ({cap:g}‱) is set but VOLL is 0, so no load-"
            "shedding slack generators exist: the LP either serves all "
            "demand or is infeasible, and the cap constrains nothing. Set a "
            "VOLL (typical 3 000–10 000 €/MWh) to make the target meaningful.",
        ))
    if cap > 100.0:
        issues.append(_warn(
            "ens_cap_generous", "", "",
            f"The ENS target is {cap:g}‱ = {cap / 100.0:g}% of demand — "
            "planning NOT to serve that share. Real reliability standards "
            "are 2–3 orders of magnitude tighter (adequate systems run "
            "around 0.1–1‱ of energy; GB's standard is 3 loss-of-load "
            "hours/yr). A generous cap yields a cheap-looking, badly "
            "under-built plan.",
        ))
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy in ("rolling", "myopic"):
        issues.append(_err(
            "ens_cap_unsupported_strategy", "", "",
            f"The ENS target is not supported with the '{strategy}' solve "
            "strategy yet: each LP window would need its own demand "
            "denominator, and a per-window cap is not the per-period "
            "standard the target promises. Use the full strategy, or unset "
            "the target.",
        ))
    return issues


def _check_import_energy_cap(n, solver_config) -> list[Issue]:
    """EH P17 energy import cap: refuse what the per-period constraint cannot
    honestly express (spec §6 amendment)."""
    issues: list[Issue] = []
    cap = getattr(solver_config, "import_energy_cap_mwh_per_year", None)
    links = [str(x) for x in
             (getattr(solver_config, "import_energy_links", None) or [])]
    if cap is None or not links:
        return issues
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy in ("rolling", "myopic"):
        issues.append(_err(
            "import_energy_cap_unsupported_strategy", "", "",
            f"The energy import cap is not supported with the '{strategy}' "
            "solve strategy: each LP window would need its own share of the "
            "annual budget. Use the full strategy.",
        ))
    from services.adequacy.archetypes import min_p_min_pu

    links_df = getattr(n, "links", None)
    for lid in links:
        if links_df is None or lid not in links_df.index:
            continue
        lo = min_p_min_pu(n, lid)
        if lo < 0:
            issues.append(_err(
                "import_energy_link_bidirectional", "Link", lid,
                f"Link '{lid}' is metered by the energy import cap but can run "
                f"backwards (p_min_pu {lo:g} < 0); capping only its import "
                "direction is not supported in v1.",
            ))
    return issues


def _check_min_renewable_fraction(solver_config) -> list[Issue]:
    """homer-parity 01a: the minimum renewable fraction is one row per
    investment period; rolling and myopic would build one per LP window."""
    from services.solver.renewable_fraction import target_of

    if target_of(solver_config) is None:
        return []
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy not in ("rolling", "myopic"):
        return []
    return [_err(
        "min_renewable_fraction_unsupported_strategy", "", "",
        f"The minimum renewable fraction is not supported with the '{strategy}' "
        "solve strategy: each LP window would get its own target instead of one "
        "per investment period. Use the full strategy, or unset the target.",
    )]


def _check_firm_power(solver_config) -> list[Issue]:
    """DC study chain 20: the firm-power rule is one row per investment
    period on the period's peak; rolling and myopic would build one per LP
    window, each against its own window's peak."""
    from services.solver.firm_power import enabled

    if not enabled(solver_config):
        return []
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy not in ("rolling", "myopic"):
        return []
    return [_err(
        "firm_power_unsupported_strategy", "", "",
        f"The firm-power rule is not supported with the '{strategy}' solve "
        "strategy: each LP window would get its own peak and trip instead of "
        "one per investment period. Use the full strategy, or unset firm_power_k "
        "and the availability target.",
    )]


def _check_min_cfe_share(solver_config) -> list[Issue]:
    """DC study chain 24: the carbon-free energy target is one row per
    investment period (rolling and myopic would build one per LP window) and
    is measured at the commercial meter (none: no site load to match)."""
    from services.solver.cfe_constraint import CfeShareRefusal, target_of

    try:
        f = target_of(solver_config)
    except CfeShareRefusal as exc:
        # Only a hand-made config carries one (the schema refuses it).
        return [_err("min_cfe_share_invalid", "", "", str(exc))]
    if f is None:
        return []
    out: list[Issue] = []
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy in ("rolling", "myopic"):
        out.append(_err(
            "min_cfe_share_unsupported_strategy", "", "",
            f"The carbon-free energy target is not supported with the '{strategy}' "
            "solve strategy: each LP window would get its own target instead of one "
            "per investment period. Use the full strategy, or unset the target.",
        ))
    if not getattr(solver_config, "commercial", None):
        out.append(_err(
            "min_cfe_share_needs_meter", "", "",
            "The carbon-free energy target needs the site's commercial meter (the PoC "
            "link): without it there is no site load to match. Set up the meter, or "
            "unset the target.",
        ))
    return out


_MARGIN_CHECK_SECONDS = 10.0


def _check_sizes_in_rings(n, solver_config) -> list[Issue]:
    """Lines sized in a ring make the run solve the plan many times (E1-42)."""
    from services.solver import built_rings

    text = built_rings.many_solves(n, solver_config)
    return [_warn("sizes_in_a_ring_take_many_solves", "", "", text)] if text else []


def _check_line_losses(n, solver_config) -> list[Issue]:
    """The segments of a line's loss need an end (E1-50)."""
    from services.solver import line_losses

    if not getattr(solver_config, "transmission_losses", False) or n.has_scenarios:
        return []
    if getattr(solver_config, "fixed_sizes", "off") != "off":
        return []
    names = line_losses.without_a_largest_size(n)
    return [_err("line_losses_need_a_largest_size", "Line", names[0], line_losses.largest_size_message(names))] if names else []


def _check_capex_budget(n, solver_config) -> list[Issue]:
    """The investment budget covers what the solve can build, or says what it leaves out (E1-10)."""
    from services.solver import capex_budget

    issues: list[Issue] = []
    if capex_budget.unreadable(solver_config):
        issues.append(_warn("capex_budget_unreadable", "", "", capex_budget.UNREADABLE))
    if capex_budget.not_applied(solver_config):
        issues.append(_warn("capex_budget_not_applied", "", "",
                            f"{capex_budget.NOT_APPLIED} Nothing is built in this run. The budget applies again "
                            "when the run sizes the assets."))
    if names := capex_budget.unclear(n, solver_config):
        issues.append(_err("capex_budget_unclear", "", "", capex_budget.unclear_message(names, solver_config)))
    if names := capex_budget.outside_the_periods(n, solver_config):
        issues.append(_warn("capex_budget_asset_not_covered", "", "",
                            capex_budget.outside_the_periods_message(names)))
    if names := capex_budget.without_an_upfront_cost(n, solver_config):
        issues.append(_warn("capex_budget_asset_not_covered", "", "",
                            capex_budget.without_an_upfront_cost_message(names)))
    return issues


def _check_reserve_margin(n, solver_config) -> list[Issue]:
    """
    Firm-capacity (reserve-margin) coherence — Phase 8 spec §3.

    Three findings, all of which have to be made BEFORE the solve because
    after it they are either unsayable or too late:

    * **unpriceable assets (ERROR).** A generator with no outage data AND no
      availability profile is EXCLUDED from the standard's left-hand side
      (§2.2 — crediting it would mean defaulting its derate to 1.0, giving a
      unit the tool knows nothing about MORE firm credit than a gas unit on a
      class average). The wrapper logs the exclusion, but a log line is not a
      decision point: the user would be committing to a plan built against a
      fleet the tool silently shrank.
    * **an unreachable margin (ERROR).** This is the answer that REPLACES
      "let the LP go infeasible", which is not implementable: linopy raises
      ``TypeError`` on a constant constraint and ``Generator-p_nom`` does not
      exist when nothing extendable is active. Every term of
      ``max_achievable < required`` is a constant before the solve, so the
      question is fully decidable here — and the answer here is the more
      useful one ("no plan built from your candidate set can reach this
      margin", with both numbers) than an infeasible LP.
    * **carrier-default derating (WARNING).** Publishing ``source`` in the
      post-solve table is necessary but not sufficient: a class average the
      user never entered changes what gets BUILT, and by the time the table
      exists the plan is already built around it.

    Every number comes from ``solver_service.reserve_margin_facts`` — the
    SAME function the wrapper builds its constraint from. A second
    implementation of the derating chain here would be a second standard: the
    one this blocks on and the one the LP enforces.
    """
    from services.solver.adequacy import _margin_in
    from services.solver_service import _prm_margin, reserve_margin_facts

    margin = _prm_margin(solver_config)
    if margin is None:
        return []
    issues: list[Issue] = []

    # ── the rolling/myopic question, adjudicated (spec §3, last bullet).
    #
    # `_check_ens_cap_coherence` refuses BOTH strategies for the energy cap.
    # The margin mirrors that for ROLLING and diverges for MYOPIC, and the
    # reason is the denominator. `optimize_with_rolling_horizon` calls
    # `extra_functionality` once per WINDOW with that window's snapshots, so
    # §2.5's `peak_P` silently becomes the window's peak: a weaker standard
    # than the one asked for, enforced under its name, and re-stashed by every
    # window so the report describes only the last one. A myopic iteration's
    # snapshots, by contrast, ARE one investment period — exactly the
    # denominator the standard is defined against — so the constraint it
    # installs is the right one. What breaks under myopic is only the REPORT:
    # each iteration overwrites `_reserve_margin_targets`, so the published
    # block covers the final period alone. A correct standard with an
    # incomplete report is a warning; a silently different standard is not.
    strategy = str(getattr(solver_config, "solve_strategy", "full") or "full")
    if strategy == "rolling":
        issues.append(_err(
            "reserve_margin_unsupported_strategy", "", "",
            "The reserve margin is not supported with the 'rolling' solve "
            "strategy: PyPSA solves each window independently and the "
            "constraint would be built against that WINDOW's peak demand, "
            "not the period's — a weaker standard than the one you set, "
            "enforced under its name. Use the full strategy, or unset the "
            "margin.",
        ))
    elif strategy == "myopic":
        issues.append(_warn(
            "reserve_margin_myopic_report_is_partial", "", "",
            "With myopic foresight the reserve margin IS enforced in every "
            "investment period (each iteration's snapshots are exactly one "
            "period, which is the peak the standard is defined against), but "
            "each iteration overwrites the solve-time record: the adequacy "
            "report and /results/reserve_margin will describe only the LAST "
            "period solved. Read the [PRM] log lines for the earlier ones.",
        ))

    from services.solver.adequacy import ReserveMarginError

    try:
        facts = reserve_margin_facts(n, solver_config, seconds=_MARGIN_CHECK_SECONDS)
    except ReserveMarginError as exc:
        # Not a crashed diagnosis: the margin cannot read the network, and the
        # solve would refuse the same way. Say so here, by name (DC 20 b).
        issues.append(_err("reserve_margin_unreadable", "", "", str(exc)))
        return issues
    except Exception:
        # A diagnosis that crashed must never block a run it cannot judge.
        return issues
    if facts is None:
        return issues

    unpriceable = list(facts.get("unpriceable") or [])
    if unpriceable:
        from services.solver.adequacy import unpriceable_names, unpriceable_reason
        refused = facts.get("refused_basis") or {}
        issues.append(_err(
            "reserve_margin_unpriceable_assets", "", "",
            f"The reserve margin cannot price {len(unpriceable)} asset(s) "
            f"({unpriceable_reason(unpriceable, refused)}): "
            f"{unpriceable_names(unpriceable, refused)}. They "
            "are excluded from the firm-capacity total — never credited at "
            "1.0 — so the margin would be enforced against a fleet smaller "
            "than the one you built. Enter an outage rate and basis, or an "
            "availability profile, or unset the margin.",
        ))

    from services.solver.adequacy import left_out_messages, unreachable_text
    from services.solver.margin_batteries import not_counted_text
    issues.extend(_warn("reserve_margin_supply_not_counted", "", "", text)
                  for text in left_out_messages(facts))

    if facts.get("too_slow"):
        issues.append(_warn(
            "reserve_margin_left_to_the_solve", "", "",
            f"This check stopped after {_MARGIN_CHECK_SECONDS:.0f} s: with this many connections and "
            "different hours, what reaches every load takes longer to work out. The solve works it out "
            "in full. If the reserve margin can't be reached, the solve fails or the results show the "
            "margin as not met.",
        ))

    if facts.get("longer_solve"):
        issues.append(_warn("reserve_margin_longer_solve", "", "", facts["longer_solve"]))

    no_rate = list(facts.get("imports_without_data") or [])
    if no_rate:
        from services.solver.margin_flow import quoted

        issues.append(_warn(
            "reserve_margin_import_without_outage_data", "", "",
            f"The reserve margin takes these grid imports as always available, because they have no "
            f"outage data: {quoted(no_rate)}. Enter an outage rate if they "
            "can fail.",
        ))

    # Option (y): extendable capacity behind a grid_import Link. The margin
    # cannot credit it, so the run is refused by name rather than enforced
    # against a fleet that silently left the candidate out.
    behind = list(facts.get("import_group_extendable") or [])
    if behind:
        from services.solver.adequacy import import_group_extendable_message
        issues.append(_err(
            "reserve_margin_import_group_extendable", "", "",
            import_group_extendable_message(behind),
        ))

    # GK A on #1998 (4): an extendable grid_import Link with supply behind it.
    # Its static p_nom is not what the solve builds, so it is refused by name.
    ext_links = list(facts.get("import_link_extendable") or [])
    if ext_links:
        from services.solver.adequacy import import_link_extendable_message
        issues.append(_err(
            "reserve_margin_import_link_extendable", "", "",
            import_link_extendable_message(ext_links),
        ))

    for P, per in (facts["stash"].get("periods") or {}).items():
        required = float(per.get("required_mw", 0.0))
        reachable = float(per.get("max_achievable_mw", 0.0))
        if required <= 0 or not math.isfinite(required):
            continue
        if reachable < required:
            where = "" if P == "ALL" else f" in period {P}"
            issues.append(_err(
                "reserve_margin_unreachable", "", "",
                " ".join(filter(None, (unreachable_text(n, _margin_in(solver_config, P), where, per), not_counted_text(facts["stash"], P, unreached=True)))),
            ))

    defaults = list(facts.get("carrier_default") or [])
    if defaults:
        names = ", ".join(sorted(defaults)[:20])
        more = " …" if len(defaults) > 20 else ""
        issues.append(_warn(
            "reserve_margin_carrier_default_derating", "", "",
            f"The reserve margin derates {len(defaults)} asset(s) using "
            f"carrier class averages you did not enter: {names}{more}. Those "
            "numbers change what gets built — a unit credited at 0.95 buys "
            "5 % less firm capacity than one credited at 1.0. Enter "
            "asset-level outage rates for anything the plan turns on.",
        ))

    return issues


def _check_profiled_occurrence_units(n) -> list[Issue]:
    """Phase 12c-pre / 12h: how a unit that carries BOTH a ``p_max_pu`` and
    outage data is modelled — the disclosure that replaced 12a's shadowed-
    profile warning once the engines modelled the series.

    Walks the SAME membership the engines use (``copt.occurrence_units``), so
    it fires on carrier-default-only networks too — a PyPSA-Eur import has
    no outage columns at all, and the column-gated ``_check_outage_params``
    below could never reach it (plan 12c-pre v2 review, finding 3).

    * ``profile_and_outage_modelled`` — the unit's availability SERIES is
      informative (constant *or* varying) and the engines honour it:
      outages are sampled on the series and the COPT mixes the unit exactly
      per hour. Emitted only when the outage data was typed by the user
      (``source == "asset"``): they entered it and deserve to be told how it
      is used. For a library (carrier-default) rate — a hydro carrier with
      an inflow series — the ``/copt`` and ``/mc`` payloads carry the
      disclosure and preflight is silent, because a warning on every hydro
      project is one nobody reads.
    * ``availability_may_include_outages`` (Phase 12h) — a STATIC
      ``p_max_pu < 1`` with NO ``p_max_pu`` column, on a unit with a live
      outage rate. That is exactly the population the engines now fold the
      static factor for, so both the CF and the rate are applied. Which is
      right for a typed capacity factor and wrong for a historical one that
      already contains forced outages, so the message names the flag.
    * ``outages_folded_into_availability`` (Phase 12h) — the flag is set and
      the unit has a sub-1 availability: no outages are sampled for it.
      Variant ``…_ignored`` when the flag is set but there is nothing for it
      to act on — an availability of 1, or no outage data at all. The second
      case is walked from ``_membership_walk`` directly, because
      ``occurrence_units`` drops a ``source == "missing"`` row.

    12c-pre's ``static_p_max_pu_not_applied`` is RETIRED: its sentence ("the
    engines do NOT apply it") became false when 12h shipped the fold.
    """
    try:
        from services.adequacy.copt import (
            _membership_walk, occurrence_units, series_is_informative)
        from services.carrier_kind import electric_buses
        from services.adequacy.occurrence import (
            FLAG_COL, RANGE_SOURCE, flag_is_set)
        rows = occurrence_units(n)
    except Exception:                                         # noqa: BLE001
        return []
    gens = getattr(n, "generators", None)
    p_max_pu_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
    static = getattr(gens, "get", lambda *_a, **_k: None)("p_max_pu") \
        if gens is not None else None
    flags = getattr(gens, "get", lambda *_a, **_k: None)(FLAG_COL) \
        if gens is not None else None

    def _flagged(name) -> bool:
        if flags is None:
            return False
        try:
            return flag_is_set(flags.get(name))
        except Exception:                                     # noqa: BLE001
            return False

    def _static_of(name) -> float:
        if static is None:
            return 1.0
        try:
            sv = float(static.get(name, 1.0))
        except (TypeError, ValueError):
            return 1.0
        return sv if math.isfinite(sv) else 1.0

    modelled: list[str] = []
    may_include: list[str] = []
    folded: list[str] = []
    ignored: list[str] = []
    seen: set[str] = set()
    for name, _cap, row in rows:
        seen.add(str(name))
        has_column = (p_max_pu_t is not None
                      and name in getattr(p_max_pu_t, "columns", []))
        has_series = has_column and series_is_informative(p_max_pu_t[name])
        try:
            q = float(row["rate"])
        except (KeyError, TypeError, ValueError):
            q = float("nan")
        # The SAME rule as `occurrence._availability_is_sub_one`, and it has
        # to be: preflight's sentence must describe what the resolver did.
        # A `p_max_pu` COLUMN supersedes the static cell everywhere, so when
        # one exists it alone decides — falling back to the superseded cell
        # made preflight report a fold on a unit whose rate was never zeroed
        # (shipped-code review, finding 1, second site).
        sub_one = has_series if has_column else _static_of(name) < 1.0 - 1e-9
        if _flagged(name):
            # H2 already zeroed this unit's rate iff its availability is
            # sub-1, so the two branches never both fire for one unit.
            (folded if sub_one else ignored).append(name)
            continue
        # A typed q of 0 has no outages to sample; the series is honoured
        # exactly as a must-take unit's would be, and a sentence about
        # sampled outages would be false (shipped-code review, finding 4).
        if has_series and str(row["source"]) in ("asset", RANGE_SOURCE) \
                and q > 0.0:
            modelled.append(name)
        # The fold's own population: a static below 1 with NO column. A
        # static beside ANY column is inert everywhere — PyPSA reads the
        # column, so does the margin, and so does the fold (shipped-code
        # review, finding 3; plan v6 §H3).
        # IEEE 39-bus review, F7: M2's other half. A NEGATIVE static is not a
        # capacity factor that might already contain outages — it is a value
        # every surface now reads as 0 MW (the fold clamps it, the margin
        # clamps it, the LP can dispatch nothing from it), so the sentence
        # below — "credited at nameplate x p_max_pu x (1 - q)" — is false of
        # it, and the remedy it offers (set the flag) is not the fix. The
        # nonfinite-bound preflight already names that value for what it is.
        _static = _static_of(name)
        if (not has_column and q > 0.0
                and 0.0 <= _static < 1.0 - 1e-9):
            may_include.append(name)

    # A flagged unit with NO outage data at all never reaches `rows`, so its
    # "the flag does nothing here" sentence has to come from the membership
    # walk itself.
    #
    # Gated on a flag being SET, not on the column existing: the normaliser
    # creates that column on essentially every network, so gating on its
    # presence ran a second full membership walk — which re-resolves the
    # outage params and rebuilds an activity context — on every preflight and
    # every solve. Measured on 300 generators x 8760 snapshots, with no flag
    # set anywhere: 423 ms without the second walk against 963 ms with it
    # (shipped-code review, finding 6). The `any` is one pass over a bool
    # column.
    if flags is not None and any(flag_is_set(v) for v in flags):
        try:
            buses = getattr(n, "buses", None)
            elec = electric_buses(n) if buses is not None else set()
            for g, _cap, _series, mrow in _membership_walk(n, elec):
                if str(g) in seen or not _flagged(g):
                    continue
                if str(mrow["source"]) == "missing":
                    ignored.append(str(g))
        except Exception:                                     # noqa: BLE001
            pass

    def _names(hits: list[str]) -> tuple[str, str]:
        return ", ".join(sorted(hits)[:20]), (" …" if len(hits) > 20 else "")

    issues: list[Issue] = []
    if modelled:
        from services.adequacy.rare_outages import quoted

        one = len(modelled) == 1
        issues.append(_warn(
            "profile_and_outage_modelled", "Generator", str(sorted(modelled)[0]),
            f"{quoted(sorted(modelled))} {'has' if one else 'have'} an availability over time and failure data, "
            "and the reliability runs apply both. That is right if the availability comes from weather data. If "
            "it comes from measured output, which already contains outages, tick “Availability includes outages” "
            f"on the {'asset' if one else 'assets'}, so that they are not counted twice."
        ))
    if may_include:
        names, more = _names(may_include)
        issues.append(_warn(
            "availability_may_include_outages", "Generator", "",
            f"{len(may_include)} generator(s) with outage data carry a STATIC "
            f"p_max_pu below 1: {names}{more}. Every surface now applies both "
            "— the engines and the reserve margin credit the unit at "
            "nameplate x p_max_pu x (1 - q). That is right for a typed "
            "capacity factor. If the value is a historical capacity factor "
            "that ALREADY contains forced outages (PyPSA-Eur's nuclear table "
            "is one), the outage rate is applied twice: set "
            "p_max_pu_includes_outages on the asset and the rate is dropped "
            "instead.",
        ))
    if folded:
        names, more = _names(folded)
        issues.append(_warn(
            "outages_folded_into_availability", "Generator", "",
            f"{len(folded)} generator(s) are modelled WITHOUT sampled outages "
            f"because their availability is declared to already include them: "
            f"{names}{more} (p_max_pu_includes_outages is set). The COPT and "
            "the sequential MC credit them at their availability alone, and "
            "the reserve margin derates them by the same availability with no "
            "outage term. Clear the flag if the rate should be applied on top "
            "of the availability.",
        ))
    if ignored:
        names, more = _names(ignored)
        issues.append(_warn(
            "outages_folded_into_availability_ignored", "Generator", "",
            f"{len(ignored)} generator(s) have p_max_pu_includes_outages set "
            f"but nothing for it to act on: {names}{more}. The flag drops an "
            "outage rate into an availability below 1, and these assets have "
            "an availability of 1, no outage data, or both — so they are "
            "modelled exactly as they would be with the flag clear.",
        ))
    return issues


def _check_fuel_curves(n) -> list[Issue]:
    """A generator fuel curve the solve cannot price (`services.fuel_curve.check`, homer-parity 02a), or whose
    slope implies more than 100 % efficiency (`services.fuel_curve.slope_warning`, a warning, 02d).

    The asset form refuses these; a network built or imported another way reaches the run with them, and the
    staging step would otherwise derive a cost from half a curve."""
    from services import fuel_curve

    gens = n.generators
    if gens.empty or not any(c in gens.columns for c in fuel_curve.INPUT_COLUMNS):
        return []
    issues = []
    for name in gens.index:
        if msg := fuel_curve.guard(gens.loc[name], cost_series=fuel_curve.cost_series(n, name)):
            issues.append(Issue("error", "fuel_curve_invalid", "Generator", str(name), f"{msg}."))
        elif msg := fuel_curve.co2_cap_refusal(n, name):
            # GK B H2: the cap counts p / efficiency; refused rather than disagree with the reports.
            issues.append(Issue("error", "fuel_curve_co2_cap", "Generator", str(name), f"{msg}."))
        elif msg := fuel_curve.slope_warning(gens.loc[name]):
            # homer-parity 02d: a warning, not a refusal; the run prices what was entered.
            issues.append(Issue("warning", "fuel_curve_slope_low", "Generator", str(name), msg))
    return issues


def _check_assumed_ranges(df, cls: str) -> list[Issue]:
    """A range that cannot be read, on a unit without a rate of its own: the reliability studies refuse the unit."""
    from services.adequacy import assumed_ranges as ranges

    if df is None or df.empty or ranges.CLASS_COL not in df.columns:
        return []
    out = []
    typed = df["outage_rate_value"] if "outage_rate_value" in df.columns else None
    for name in df.index:
        if typed is not None and typed.notna()[name]:
            continue
        try:
            ranges.range_of(df.loc[name])
        except ranges.AssumedRangeError as exc:
            out.append(_warn("assumed_range_unreadable", cls, str(name),
                             f"The good and bad case of its failures cannot be used: {exc}"))
    return out


def _check_outage_params(n) -> list[Issue]:
    """
    Adequacy occurrence attributes (design spec §5.4): warn on implausible
    (rate, MTTR) pairs and malformed values. Warnings only, never blocking —
    a solve without outage data is still a valid solve; the data only feeds
    the adequacy/FMEA analysis. Asset names are embedded in the message
    (the shared validator speaks in whole sentences); component_class is set
    so the UI can group them.
    """
    from services.adequacy.occurrence import (
        NOT_A_REPAIR_TIME,
        STORAGES,
        is_entered,
        resolve_outage_params,
        validate_outage_params,
    )

    issues: list[Issue] = []
    for component, cls in (
        ("generators", "Generator"), ("storage_units", "StorageUnit"),
        ("stores", "Store"), ("links", "Link"), ("lines", "Line"),
    ):
        df = getattr(n, component, None)
        issues += _check_assumed_ranges(df, cls)
        if df is None or df.empty or not (
                {"outage_rate_value", "mttr_hours"} & set(df.columns)):
            # Only networks where someone actually entered outage data get
            # validated — carrier defaults alone are library values and
            # already plausible by construction.
            continue
        try:
            all_params = resolve_outage_params(n, component)
            own_time = component not in STORAGES and "mttr_hours" in df.columns
            params = all_params[(all_params["source"] == "asset")
                                | (own_time & (all_params["mttr_source"] == "asset"))]
            messages = validate_outage_params(params)
            if own_time:
                messages += [
                    f"“{name}”: the repair time is not used, because {NOT_A_REPAIR_TIME}; the library's "
                    f"{all_params.at[name, 'mttr_hours']:g} h is used instead."
                    for name in df.index[all_params["mttr_source"] == "carrier_default"]
                    if is_entered(df.at[name, "mttr_hours"])]
            for msg in messages:
                issues.append(_warn("outage_params_implausible", cls, "", msg))
        except Exception:
            continue
    return issues


#: Faults that stop the run although the part is switched off: PyPSA checks every part's buses before it builds the
#: model.
STOPS_WHEN_OFF = frozenset({"bus_ref_missing", "bus_ref_unknown"})
#: The same with transmission losses, whose approximation reads the largest size of every branch.
STOPS_LOSSES_WHEN_OFF = frozenset(
    {"line_s_nom_invalid", "line_s_nom_bounds", "transformer_s_nom_invalid", "transformer_s_nom_bounds"})


def _notes_for_parts_that_are_off(n, issues: list[Issue], losses: bool = False) -> list[Issue]:
    """A switched-off part takes no part in the run, so its refusals do not stop it and become notes (E1-48)."""
    stops = STOPS_WHEN_OFF | (STOPS_LOSSES_WHEN_OFF if losses else frozenset())
    off = {}

    def is_off(cls: str, name: str) -> bool:
        if cls not in off:
            c = n.c[cls] if cls in n.all_components else None
            off[cls] = frozenset() if c is None or "active" not in c.static.columns else frozenset(
                c.static.index[~c.static["active"].astype(bool)].astype(str))
        return name in off[cls]

    return [
        Issue("warning", i.code, i.component_class, i.name,
              f"It is switched off, so this does not stop the run. Correct it before you switch it on: {i.message}")
        if i.severity == "error" and i.code not in stops and is_off(i.component_class, i.name) else i
        for i in issues
    ]


def validate_for_run(n, solver_config) -> list[Issue]:
    """Return all issues. Empty list = ready to run."""
    issues: list[Issue] = []
    issues += _check_network_level(n)
    # Stop early if the network is degenerate — the rest assumes buses exist.
    if any(i.code in ("snapshots_empty", "buses_empty") for i in issues):
        return issues
    issues += _check_bus_v_nom(n)
    issues += _check_bus_carriers(n)
    issues += _check_bus_references(n)
    # Ungated on purpose — see _check_carrier_emissions docstring. Not
    # conditioned on co2_price or a global constraint, unlike the
    # carrier_co2_nan check further down in _check_lopf.
    issues += _check_carrier_emissions(n)
    issues += _check_fuel_efficiency(n)
    # Adequacy occurrence data — warnings only, any mode.
    issues += _check_outage_params(n)
    issues += _check_fuel_curves(n)
    # Uploaded-profile data quality — warnings only, any mode. Everything this
    # finds passes the LP cleanly and produces a confident, wrong answer, so it
    # belongs at preflight where the user still has a chance to look. Imported
    # inside the function: `timeseries_qa` imports `Issue` from this module.
    from services.timeseries_qa import check_timeseries_quality
    issues += check_timeseries_quality(n)
    # Graph shape — islands and what each can serve. Value checks above cannot
    # see it: a network passes every one of them and is still two halves, one
    # with the demand and one with the plant. Warnings only; see
    # `topology_issues` for why an unservable island is not an error here.
    from services.topology_analyzer import topology_issues
    issues += topology_issues(n)
    # Phase 12c-pre: how a unit with BOTH a profile and outage data is
    # modelled — from the membership walk, NOT gated on an outage column.
    issues += _check_profiled_occurrence_units(n)
    # Reliability-target coherence — pure config checks.
    issues += _check_ens_cap_coherence(solver_config)
    issues += _check_import_energy_cap(n, solver_config)
    issues += _check_min_renewable_fraction(solver_config)
    issues += _check_firm_power(solver_config)
    issues += _check_min_cfe_share(solver_config)
    # Demand-response tier coherence (spec §4.4).
    issues += _check_dsr_coherence(n, solver_config)

    # Capacity › sizing off (F1): the source and the modes and strategies it
    # excludes. Any mode, so a power-flow run with the option set is refused.
    from services.solver import fixed_sizes as _fixed_sizes

    issues += [Issue(severity=sev, code=code, component_class="", name=name, message=msg)
               for sev, code, name, msg in _fixed_sizes.issues(n, solver_config)]
    # Operational run (DC 07): rolling on fixed sizes refuses the
    # horizon-coupled rows no other guard refuses under rolling.
    from services.solver import operational as _operational

    issues += [Issue(severity=sev, code=code, component_class="", name=name, message=msg)
               for sev, code, name, msg in _operational.issues(n, solver_config)]
    # Generator-contingency SCUC (DC 22): an unknown contingency name or a
    # response time that is not a positive number is refused before the run.
    from services.solver import scuc as _scuc

    issues += [Issue(severity=sev, code=code, component_class="", name=name, message=msg)
               for sev, code, name, msg in _scuc.issues(n, solver_config)]
    from services.solver import operating_reserve as _reserve

    issues += [Issue(severity=sev, code=code, component_class="", name=name, message=msg)
               for sev, code, name, msg in _reserve.issues(n, solver_config)]

    mode = solver_config.mode
    if mode == "pf":
        issues = _notes_for_parts_that_are_off(n, issues + _check_pf(n))
    elif mode == "lopf":
        issues += _check_lopf(n, solver_config)
        # When Stage 2 auto-chains, the AC PF inherits the LP's dispatch and
        # then needs a slack + finite line/trafo impedances. Surface the same
        # checks that `_check_pf` runs so users see them at preflight time.
        if getattr(solver_config, "run_ac_pf_after_lopf", False):
            issues += _check_stage2_ac_pf(n, solver_config)
        # Rolling-horizon: validate the window/overlap make sense, and reject
        # combinations the dispatch path can't handle (SCLOPF, auto-chained
        # AC PF). Surfaced as errors so the run is blocked before wasting
        # solver time, not as warnings.
        if getattr(solver_config, "solve_strategy", "full") == "rolling":
            issues += _check_rolling_horizon(n, solver_config)
        # Myopic foresight: Phase 1 of limited-foresight rolling. Requires
        # multi_investment_periods (the whole point is solving one period at
        # a time), incompatible with SCLOPF (each period would need its own
        # LODF/contingency story) and with auto-chained AC PF (per-period
        # dispatch fix doesn't compose). Surfaced as errors so users can't
        # accidentally request the strategy when it doesn't apply.
        if getattr(solver_config, "solve_strategy", "full") == "myopic":
            issues += _check_myopic_foresight(n, solver_config)
        # Firm-capacity standard (Phase 8 §3). LOPF-only on purpose: the
        # margin is an LP constraint, and a `pf` run enforces nothing — so a
        # margin left in the config cannot make an AC power flow wrong, and
        # blocking one on it would be a refusal with no standard behind it.
        issues += _check_reserve_margin(n, solver_config)
        issues += _check_capex_budget(n, solver_config)
        issues = _notes_for_parts_that_are_off(n, issues, bool(solver_config.transmission_losses))
        # The next ones look only at parts in service, or say what is wrong with a setting.
        issues += _check_sizes_in_rings(n, solver_config)
        issues += _check_line_losses(n, solver_config)
        # Edge Investment Case commercial layer (P1 WP1.8): the solve's own
        # binding refusals, stated at preflight, plus the warnings that bind
        # but mislead (arbitrage loop, demand resolution / partial months,
        # tariff validity).
        issues += _check_commercial(n, solver_config)
        # A decision-study network written before the study moved onto the
        # Investment Case engine (U2 WP10, gate WP6 W4): its tariff sits in
        # the meter Links' prices and its demand charge in a setting that no
        # longer exists, so a solve would drop the charge. Refused.
        from services.study.pre_u2 import preflight_findings as _pre_u2_findings

        issues += [Issue(severity=sev, code=code, component_class=cls, name=name, message=msg)
                   for sev, code, cls, name, msg in _pre_u2_findings(n)]
    else:
        issues.append(_err("unknown_mode", "", "",
            f"Solver mode '{mode}' not recognised (expected lopf/pf)."))

    return issues


def _capacity_priced_poc(solver_config) -> str | None:
    """The PoC Link a contracted tariff capacity item prices (rate > 0), or None."""
    commercial = getattr(solver_config, "commercial", None)
    if not commercial:
        return None
    try:
        from services.commercial.lp_bindings import _parse, capacity_lp_items

        cfg = _parse(commercial)
    except Exception:  # noqa: BLE001 — the commercial check reports a bad config
        return None
    priced = [i for i in capacity_lp_items(cfg)
              if i.measured_on != "peak_import" and i.periods[0].rate > 0]
    return cfg.poc_link if priced else None


def _check_commercial(n, solver_config) -> list[Issue]:
    from services.commercial.preflight import commercial_findings

    from services.commercial.binding import project_currency
    from services.commercial.lp_bindings import effective_strategy

    if not getattr(solver_config, "commercial", None):
        # No commercial config (IC U1 f, owner decision 10): the import-to-export
        # cycling check on the Links' own marginal costs.
        from services.commercial.preflight import network_findings

        return [Issue(severity=sev, code=code, component_class=cls, name=name, message=msg)
                for sev, code, cls, name, msg in network_findings(n)]
    multi = bool(getattr(solver_config, "multi_investment_periods", False))
    strategy = effective_strategy(getattr(solver_config, "solve_strategy", "full"),
                                  sclopf=bool(getattr(solver_config, "sclopf", False)),
                                  multi_period=multi)
    return [Issue(severity=sev, code=code, component_class=cls, name=name, message=msg)
            for sev, code, cls, name, msg in commercial_findings(
                n, getattr(solver_config, "commercial", None), solve_strategy=strategy,
                multi_period=multi,
                currency=project_currency(getattr(solver_config, "finance", None)),
                dsr={"buses": list(getattr(solver_config, "dsr_buses", None) or []),
                     "price": float(getattr(solver_config, "dsr_price_eur_per_mwh", 0.0) or 0.0),
                     "share": float(getattr(solver_config, "dsr_share_of_load", 0.0) or 0.0)})]


def has_errors(issues: list[Issue]) -> bool:
    return any(i.severity == "error" for i in issues)
