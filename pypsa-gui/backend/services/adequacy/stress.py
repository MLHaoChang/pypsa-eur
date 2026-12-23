"""
Class-C stress scenarios: correlated weather+demand extremes as
whole-scenario re-solves (Phase 4 Task 3).

Design: spec §4.1 class C; plan 2026-08-28-fmea-phase4-taxonomy.md. Class C
exists because coincident extremes — Dunkelflaute, cold snaps — dominate
real adequacy tails and CANNOT be composed from independent outage draws:
availability and demand must move together, which is exactly what one
whole-scenario re-solve does.

DATA HONESTY. The design decision was to bundle reference climate years;
that data cannot be procured from this environment and is a RECORDED
procurement follow-up, not silently dropped. This module ships the
machinery: ``kind="parametric"`` scenarios (load/availability multipliers,
loudly labelled parametric in their occurrence basis) run today;
``kind="profiles"`` scenarios swap absolute load / renewable availability
series (inline or via a synthetic ``profile_pack``). Real climate-year
bundles remain optional behind data availability — a climate year later
becomes just another profiles scenario entry.

Incomplete profiles (no series / pack / mismatched lengths) are
fail-closed as ``profiles_incomplete``, never solved as parametric.

Registry: a per-project JSON sidecar (``adequacy_stress_scenarios.json``)
on the worksheet-service pattern — atomic, schema-versioned, capped,
reject-don't-truncate. Its optional ``bundle`` block holds the stress-bundle
settings (``stress_bundle.py``, DC chain issue 11); a scenario save keeps it.

Scope rules reuse the adequacy classifiers: the load multiplier hits
ELECTRICAL loads only; the availability multiplier hits generators whose
availability is PROFILE-BORNE (no resolvable occurrence data — the same
must-take rule the COPT applies — or a wind or solar carrier, whose weather
is separate from its failures), never the thermal fleet, whose outages are
classes A/B's business.

Phase 12h note: a generator whose availability is declared to already
include its outages (``p_max_pu_includes_outages``) still resolves outage
data — its rate is zeroed, not removed — so it stays on the occurrence side
of that rule and the availability multiplier does NOT reach it. That is the
conservative reading: the multiplier is a climate lever, and this unit's
availability is a fleet statistic, not a weather year.
"""
from __future__ import annotations

import json
import logging
import math
import pathlib
import re

from services.adequacy.worksheet import zero_reason
from services.atomic_io import atomic_write_text

SIDECAR_NAME = "adequacy_stress_scenarios.json"
SCHEMA = 1
MAX_SCENARIOS = 10
_ID_RE = re.compile(r"^[a-z0-9_\-]{1,64}$")
VALID_KINDS = ("parametric", "profiles")

# Bundled synthetic profile packs (P8a). Real climate years are NOT here —
# they are a procurement follow-up. P15: the packs ship in ``backend/data``
# (never the tests tree, which a frozen build does not bundle); the spec
# writes the directory to the same relative place under _MEIPASS.
logger = logging.getLogger("pypsa_gui.adequacy.stress")

PROFILE_PACK_DIR: pathlib.Path = (
    pathlib.Path(__file__).resolve().parents[2] / "data" / "eh_class_c")


class StressValidationError(ValueError):
    """A refusal authored by this module. Its message is always one of this
    module's own sentences — never an OS or parser exception's text — so the
    routes may show it to the caller (CodeQL py/stack-trace-exposure, PR #60).
    """


def _read_failure(what: str, exc: Exception) -> str:
    """A caller-safe reason a JSON file could not be read, with the real
    exception logged server-side.

    ``OSError`` text carries the server file path, so it becomes a fixed
    phrase; a ``JSONDecodeError`` keeps only its line and column, which is
    what someone fixing the file needs. The "unreadable" wording is load-
    bearing: the P15 editor and the sweep refusal key on it.
    """
    logger.warning("%s unreadable", what, exc_info=exc)
    if isinstance(exc, json.JSONDecodeError):
        return (f"{what} unreadable: not valid JSON "
                f"(line {exc.lineno}, column {exc.colno})")
    return f"{what} unreadable: could not be read"


def load_synthetic_profile_pack(pack_id: str) -> dict:
    """Load a bundled synthetic profiles scenario by id (no ``.json``)."""
    sid = str(pack_id).strip()
    if not sid or not _ID_RE.fullmatch(sid):
        raise StressValidationError(
            f"profile_pack id '{pack_id}' must match [a-z0-9_-]{{1,64}}")
    path = PROFILE_PACK_DIR / f"{sid}.json"
    if path.is_file():
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise StressValidationError(
                _read_failure(f"profile_pack '{sid}'", exc)) from exc
        if not isinstance(raw, dict):
            raise StressValidationError(
                f"profile_pack '{sid}' must be a JSON object")
        out = dict(raw)
        out["kind"] = "profiles"
        out.setdefault("id", sid)
        return out
    raise StressValidationError(
        f"unknown synthetic profile_pack '{sid}' "
        f"(available: {[p['id'] for p in list_profile_packs()] or 'none'})")


def list_profile_packs() -> list[dict]:
    """Summaries of every shipped pack, sorted by id, for the editor's picker.

    A pack that does not parse is LISTED with its ``error`` (and a scenario
    naming it still fails at save) rather than silently vanishing.
    """
    out: list[dict] = []
    root = PROFILE_PACK_DIR
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.json")):
        sid = path.stem
        # is_file: a DIRECTORY named x.json would raise "unknown pack", whose
        # message lists the packs — i.e. calls this again, forever.
        if not path.is_file() or not _ID_RE.fullmatch(sid):
            continue
        try:
            raw = load_synthetic_profile_pack(sid)
        except StressValidationError as exc:
            # Only our own typed refusal is shown: an OS/parser failure was
            # already reduced to a fixed phrase by ``_read_failure``.
            out.append({"id": sid, "error": str(exc)})
            continue
        loads = _series_map(raw.get("loads_p_set")) or {}
        gens = _series_map(raw.get("generators_p_max_pu")) or {}
        lengths = {len(v) for v in [*loads.values(), *gens.values()]}
        out.append({
            "id": sid,
            "name": str(raw.get("name") or sid),
            "frequency_per_year": raw.get("frequency_per_year"),
            "snapshots": lengths.pop() if len(lengths) == 1 else None,
            "loads": sorted(loads),
            "generators": sorted(gens),
            "provenance": raw.get("provenance"),
        })
    return out


def _series_map(raw) -> dict[str, list[float]] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not raw:
        return None
    out: dict[str, list[float]] = {}
    for key, vals in raw.items():
        if not isinstance(vals, (list, tuple)) or not vals:
            return None
        try:
            series = [float(v) for v in vals]
        except (TypeError, ValueError):
            return None
        if not all(math.isfinite(v) for v in series):
            return None
        out[str(key)] = series
    return out or None


_PROFILE_SLOTS = ("loads_p_set", "generators_p_max_pu", "links_p_max_pu")


def _profiles_payload(scenario: dict) -> tuple[
        dict[str, list[float]] | None, dict[str, list[float]] | None,
        dict[str, list[float]] | None]:
    """Resolve inline series or ``profile_pack`` into (loads, gens, links) maps.

    ``links_p_max_pu`` (Edge Investment Case WP1.4b) carries a Link's
    availability — an FCA connection's curtailment hours on the PoC Link."""
    sc = scenario
    pack = load_synthetic_profile_pack(str(sc["profile_pack"])) if sc.get("profile_pack") else {}
    # Inline keys on the scenario override pack fields.
    return tuple(_series_map(sc.get(slot)) or _series_map(pack.get(slot))
                 for slot in _PROFILE_SLOTS)


def _profiles_ready(scenario: dict) -> bool:
    maps = _profiles_payload(scenario)
    if all(m is None for m in maps):
        return False
    lengths = [len(v) for m in maps for v in (m or {}).values()]
    if not lengths:
        return False
    return len(set(lengths)) == 1 and lengths[0] > 0


def _profiles_unmatched(scenario: dict, network) -> dict[str, list[str]]:
    """Series keys with no matching Load / Generator on ``network``."""
    loads, gens, _links = _profiles_payload(scenario)
    out: dict[str, list[str]] = {}
    loads_df = getattr(network, "loads", None)
    gens_df = getattr(network, "generators", None)
    if loads_df is None or gens_df is None:
        return {}                 # not a network (test doubles): no check
    have_loads = set(map(str, loads_df.index))
    have_gens = set(map(str, gens_df.index))
    bad_l = sorted(k for k in (loads or {}) if k not in have_loads)
    bad_g = sorted(k for k in (gens or {}) if k not in have_gens)
    if bad_l:
        out["loads"] = bad_l
    if bad_g:
        out["generators"] = bad_g
    return out


def _profiles_match_horizon(scenario: dict, n_snapshots: int) -> bool:
    """True when every series length equals the live network horizon."""
    for series_map in _profiles_payload(scenario):
        if series_map is None:
            continue
        if any(len(v) != n_snapshots for v in series_map.values()):
            return False
    return True


def _multipliers(scenario: dict) -> tuple[float, float]:
    """(load, availability) multipliers; absent/None means 1.0.

    An explicit 0 is a VALUE (availability 0 = a full renewables drought),
    never "unset" — ``x or 1.0`` used to run such a scenario unstressed.
    """
    sid = scenario.get("id", "")
    out = []
    for key in ("electrical_load_multiplier",
                "renewable_availability_multiplier"):
        raw = scenario.get(key)
        if raw is None:
            out.append(1.0)
            continue
        if isinstance(raw, bool):
            raise StressValidationError(
                f"scenario '{sid}': {key} must be a number, got {raw!r}")
        try:
            out.append(float(raw))
        except (TypeError, ValueError):
            raise StressValidationError(
                f"scenario '{sid}': {key} must be a number, got {raw!r}"
            ) from None
    return out[0], out[1]


def _validate(scenarios: list[dict]) -> None:
    if len(scenarios) > MAX_SCENARIOS:
        raise StressValidationError(
            f"too many scenarios ({len(scenarios)} > {MAX_SCENARIOS})")
    seen: set[str] = set()
    for i, sc in enumerate(scenarios):
        if not isinstance(sc, dict):
            raise StressValidationError(
                f"scenario #{i + 1} must be an object, got {type(sc).__name__}")
        raw_id = sc.get("id", "")
        sid = str(raw_id)
        # fullmatch: `$` also matches before a trailing newline ("abc\n").
        if not isinstance(raw_id, str) or not _ID_RE.fullmatch(sid):
            raise StressValidationError(
                f"scenario id '{sid}' must match [a-z0-9_-]{{1,64}}")
        if sid in seen:
            raise StressValidationError(f"duplicate scenario id '{sid}'")
        seen.add(sid)
        if sc.get("kind") not in VALID_KINDS:
            raise StressValidationError(
                f"scenario '{sid}': kind must be one of {VALID_KINDS}")
        raw_freq = sc.get("frequency_per_year")
        try:
            freq = (float("nan") if isinstance(raw_freq, bool)
                    else float(raw_freq))
        except (TypeError, ValueError):
            freq = float("nan")
        if not (math.isfinite(freq) and 0 < freq <= 365):
            raise StressValidationError(
                f"scenario '{sid}': frequency_per_year must be in (0, 365] — "
                "it is the empirical events-per-year of the stress condition")
        if sc.get("kind") == "parametric":
            lm, rm = _multipliers(sc)
            if not (0 < lm <= 10):
                raise StressValidationError(
                    f"scenario '{sid}': load multiplier {lm:g} outside (0, 10]")
            if not (0 <= rm <= 1.5):
                raise StressValidationError(
                    f"scenario '{sid}': availability multiplier {rm:g} "
                    "outside [0, 1.5]")
        elif sc.get("kind") == "profiles":
            # Incomplete is allowed in the registry (forward-compat climate
            # stub) but series that ARE present must be finite + equal length.
            lengths: list[int] = []
            for slot in _PROFILE_SLOTS:
                parsed = _series_map(sc.get(slot))
                if sc.get(slot) is not None and parsed is None:
                    raise StressValidationError(
                        f"scenario '{sid}': {slot} must be "
                        "{{name: [finite floats, ...]}}")
                lengths += [len(v) for v in (parsed or {}).values()]
            if lengths and len(set(lengths)) != 1:
                raise StressValidationError(
                    f"scenario '{sid}': profile series length mismatch "
                    f"(got lengths {sorted(set(lengths))})")
            if sc.get("profile_pack"):
                # Resolve now so a typo fails at save, not mid-sweep.
                load_synthetic_profile_pack(str(sc["profile_pack"]))


def load_scenarios_checked(project_dir: pathlib.Path) -> tuple[list[dict], str | None]:
    """(scenarios, error). ``error`` names why an EXISTING sidecar reads as
    empty (corrupt JSON, wrong shape, another schema) so an editor can refuse
    a whole-list save that would silently replace it (P15 gate)."""
    path = project_dir / SIDECAR_NAME
    if not path.exists():
        return [], None
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        return [], _read_failure("stress-scenario registry", exc)
    if not isinstance(raw, dict):
        return [], "stress-scenario registry unreadable: not a JSON object"
    if raw.get("__schema__") != SCHEMA:
        return [], (f"stress-scenario registry has schema "
                    f"{raw.get('__schema__')!r}; this version reads {SCHEMA}")
    return list(raw.get("scenarios") or []), None


def load_scenarios(project_dir: pathlib.Path) -> list[dict]:
    return load_scenarios_checked(project_dir)[0]


def registry_is_empty(project_dir: pathlib.Path) -> bool:
    """True when the sidecar is absent or a VALID registry with no scenarios;
    False when it exists but cannot be read (so a caller never mistakes a
    corrupt file for an empty one and overwrites it)."""
    path = project_dir / SIDECAR_NAME
    if not path.exists():
        return True
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return False
    return (isinstance(raw, dict) and raw.get("__schema__") == SCHEMA
            and not raw.get("scenarios"))


def _read_bundle_block(project_dir: pathlib.Path):
    """The raw ``bundle`` block of the sidecar (None when absent), or the
    reason the sidecar cannot be read."""
    path = project_dir / SIDECAR_NAME
    if not path.exists():
        return None, None
    _, error = load_scenarios_checked(project_dir)
    if error:
        return None, error
    return json.loads(path.read_text()).get("bundle"), None


def load_bundle_config(project_dir: pathlib.Path) -> dict:
    """The stress-bundle settings (DC chain issue 11) with defaults filled.
    Raises StressValidationError when the sidecar or its block is invalid."""
    from services.adequacy.stress_bundle import validate_bundle_config

    raw, error = _read_bundle_block(project_dir)
    if error:
        raise StressValidationError(error)
    return validate_bundle_config(raw)


def save_scenarios(project_dir: pathlib.Path, scenarios: list[dict]) -> list[dict]:
    _validate(scenarios)
    payload: dict = {"__schema__": SCHEMA, "scenarios": scenarios}
    # Keep the bundle settings: a scenario edit must not drop them.
    bundle, _ = _read_bundle_block(project_dir)
    if bundle is not None:
        payload["bundle"] = bundle
    atomic_write_text(
        project_dir / SIDECAR_NAME,
        json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return scenarios


# ── the re-solve ──────────────────────────────────────────────────────────

def profile_borne_generators(n, elec: set) -> list[str]:
    """The generators the availability multiplier scales: profile-borne
    (must-take, no resolvable occurrence data, the COPT's rule; or wind and
    solar with failure data of their own, except where the profile already
    includes the outages) and on an electrical bus (``elec``). The stress
    bundle's renewable series uses the same set."""
    from services.adequacy.occurrence import resolve_outage_params
    from services.profile_gen.families import is_weather_carrier

    gens = n.generators
    if gens is None or gens.empty:
        return []
    params = resolve_outage_params(n, "generators")
    return [g for g in gens.index
            if str(gens.at[g, "bus"]) in elec
            and (params.at[g, "source"] == "missing"
                 or (is_weather_carrier(gens.at[g, "carrier"])
                     and not params.at[g, "outages_in_availability"]))]


def _parametric_mutate(scenario: dict):
    lm, rm = _multipliers(scenario)

    def mutate(n):
        from services.adequacy.metrics import electrical_columns

        undo_ops = []
        elec = set(electrical_columns(n, list(n.buses.index)))

        # Electrical loads × lm — static p_set and time-varying columns.
        loads = n.loads
        if loads is not None and not loads.empty and "bus" in loads.columns:
            elec_loads = [l for l in loads.index
                          if str(loads.at[l, "bus"]) in elec]
            if lm != 1.0 and elec_loads:
                orig_static = loads.loc[elec_loads, "p_set"].copy()
                loads.loc[elec_loads, "p_set"] = orig_static * lm

                def _undo_static(n=n, names=list(elec_loads), orig=orig_static):
                    live = n.loads
                    keep = [x for x in names if x in live.index]
                    live.loc[keep, "p_set"] = orig.loc[keep]

                undo_ops.append(_undo_static)
                p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
                if p_set_t is not None:
                    t_cols = [l for l in elec_loads
                              if l in getattr(p_set_t, "columns", [])]
                    if t_cols:
                        orig_t = p_set_t[t_cols].copy()
                        p_set_t[t_cols] = orig_t * lm

                        def _undo_t(n=n, cols=list(t_cols), orig=orig_t):
                            live = getattr(getattr(n, "loads_t", None), "p_set", None)
                            if live is not None:
                                keep = [c for c in cols if c in live.columns]
                                live[keep] = orig[keep]

                        undo_ops.append(_undo_t)

        # Profile-borne electrical generators × rm (``profile_borne_generators``).
        gens = n.generators
        if rm != 1.0 and gens is not None and not gens.empty:
            targets = profile_borne_generators(n, elec)
            if targets:
                if "p_max_pu" in gens.columns:
                    orig_static = gens.loc[targets, "p_max_pu"].copy()
                    gens.loc[targets, "p_max_pu"] = orig_static * rm

                    def _undo_gs(n=n, names=list(targets), orig=orig_static):
                        live = n.generators
                        keep = [x for x in names if x in live.index]
                        live.loc[keep, "p_max_pu"] = orig.loc[keep]

                    undo_ops.append(_undo_gs)
                pmp_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
                if pmp_t is not None:
                    t_cols = [g for g in targets
                              if g in getattr(pmp_t, "columns", [])]
                    if t_cols:
                        orig_t = pmp_t[t_cols].copy()
                        pmp_t[t_cols] = orig_t * rm

                        def _undo_gt(n=n, cols=list(t_cols), orig=orig_t):
                            live = getattr(getattr(n, "generators_t", None),
                                           "p_max_pu", None)
                            if live is not None:
                                keep = [c for c in cols if c in live.columns]
                                live[keep] = orig[keep]

                        undo_ops.append(_undo_gt)

        def undo():
            for op in reversed(undo_ops):
                op()

        return undo

    return mutate


def _profiles_mutate(scenario: dict):
    """Swap absolute load / renewable p_max_pu series for one climate-like year.

    Only electrical loads and profile-borne (must-take) generators are
    touched — same membership rule as the parametric renewable multiplier.
    Series length must equal ``len(n.snapshots)`` at mutate time; otherwise
    the contingency fails closed (no partial apply).
    """
    loads_map, gens_map, links_map = _profiles_payload(scenario)

    def mutate(n):
        import pandas as pd

        from services.adequacy.metrics import electrical_columns

        h = len(n.snapshots)
        for series_map, label in ((loads_map, "loads_p_set"),
                                  (gens_map, "generators_p_max_pu"),
                                  (links_map, "links_p_max_pu")):
            if series_map is None:
                continue
            bad = [k for k, v in series_map.items() if len(v) != h]
            if bad:
                raise StressValidationError(
                    f"scenario '{scenario.get('id')}': {label} length "
                    f"must equal snapshots ({h}); bad: {bad}")

        undo_ops = []
        elec = set(electrical_columns(n, list(n.buses.index)))
        idx = n.snapshots

        if loads_map:
            loads = n.loads
            if loads is not None and not loads.empty and "bus" in loads.columns:
                for name, series in loads_map.items():
                    if name not in loads.index:
                        continue
                    if str(loads.at[name, "bus"]) not in elec:
                        continue
                    p_set_t = getattr(getattr(n, "loads_t", None), "p_set", None)
                    had_col = (
                        p_set_t is not None
                        and name in getattr(p_set_t, "columns", [])
                    )
                    if had_col:
                        orig_t = p_set_t[name].copy()
                        p_set_t[name] = pd.Series(series, index=idx)

                        def _undo_lt(n=n, col=name, orig=orig_t):
                            live = getattr(getattr(n, "loads_t", None),
                                           "p_set", None)
                            if live is not None and col in live.columns:
                                live[col] = orig

                        undo_ops.append(_undo_lt)
                    else:
                        orig_static = float(loads.at[name, "p_set"])
                        loads.at[name, "p_set"] = float(series[0])
                        if p_set_t is None:
                            n.loads_t.p_set = pd.DataFrame(
                                {name: series}, index=idx)
                        else:
                            n.loads_t.p_set[name] = pd.Series(
                                series, index=idx)

                        def _undo_ls(n=n, col=name, orig_s=orig_static):
                            live = n.loads
                            if col in live.index:
                                live.at[col, "p_set"] = orig_s
                            live_t = getattr(getattr(n, "loads_t", None),
                                             "p_set", None)
                            if live_t is not None and col in live_t.columns:
                                live_t.drop(columns=[col], inplace=True)

                        undo_ops.append(_undo_ls)

        if gens_map:
            gens = n.generators
            if gens is not None and not gens.empty:
                must_take = set(profile_borne_generators(n, elec))
                pmp_t = getattr(getattr(n, "generators_t", None), "p_max_pu", None)
                for name, series in gens_map.items():
                    if name not in must_take:
                        continue
                    had_col = (
                        pmp_t is not None
                        and name in getattr(pmp_t, "columns", [])
                    )
                    if had_col:
                        orig_t = pmp_t[name].copy()
                        pmp_t[name] = pd.Series(series, index=idx)

                        def _undo_gt(n=n, col=name, orig=orig_t):
                            live = getattr(getattr(n, "generators_t", None),
                                           "p_max_pu", None)
                            if live is not None and col in live.columns:
                                live[col] = orig

                        undo_ops.append(_undo_gt)
                    elif "p_max_pu" in gens.columns:
                        orig_static = float(gens.at[name, "p_max_pu"])
                        gens.at[name, "p_max_pu"] = float(series[0])
                        if pmp_t is None:
                            n.generators_t.p_max_pu = pd.DataFrame(
                                {name: series}, index=idx)
                        else:
                            n.generators_t.p_max_pu[name] = pd.Series(
                                series, index=idx)

                        def _undo_gs(n=n, col=name, orig_s=orig_static):
                            live = n.generators
                            if col in live.index:
                                live.at[col, "p_max_pu"] = orig_s
                            live_t = getattr(getattr(n, "generators_t", None),
                                             "p_max_pu", None)
                            if live_t is not None and col in live_t.columns:
                                live_t.drop(columns=[col], inplace=True)

                        undo_ops.append(_undo_gs)

        if links_map:
            # Link availability (WP1.4b): any named Link, time-varying p_max_pu.
            pmp_l = n.links_t.p_max_pu
            missing = [k for k in links_map if k not in n.links.index]
            if missing:
                # Fail closed: a renamed PoC Link must not solve an unmutated
                # network and report ΔEUE 0 (WP1.4 review round 2 #6).
                for op in reversed(undo_ops):
                    op()
                raise StressValidationError(
                    f"scenario '{scenario.get('id')}': links_p_max_pu link_missing: {missing}")
            for name, series in links_map.items():
                if name in pmp_l.columns:
                    orig_t = pmp_l[name].copy()

                    def _undo_lt_link(n=n, col=name, orig=orig_t):
                        live = n.links_t.p_max_pu
                        if col in live.columns:
                            live[col] = orig

                    undo_ops.append(_undo_lt_link)
                else:
                    def _undo_ls_link(n=n, col=name):
                        live = n.links_t.p_max_pu
                        if col in live.columns:
                            live.drop(columns=[col], inplace=True)

                    undo_ops.append(_undo_ls_link)
                pmp_l[name] = pd.Series(series, index=idx)

        def undo():
            for op in reversed(undo_ops):
                op()

        return undo

    return mutate


def run_class_c_sweep(network, lock, cfg, scenarios: list[dict], *,
                      log_queue=None, final_state_update=None,
                      stop_event=None,
                      restore_base: bool = True) -> tuple[list[dict], dict]:
    """
    Class-C rows via the shared driver. occurrence = the scenario's
    empirical ``frequency_per_year``; severity = ΔEUE × VoLL per event;
    criticality = the product (f×S by construction), already €/yr.

    LC-30: classes A and B annualise their horizon's ΔEUE; class C does
    NOT. A scenario mutates the whole modelled horizon and has no duration of
    its own, so the event is ASSUMED to last the horizon and its ΔEUE is one
    event's damage (``criticality_basis="per_event"``). When
    frequency × horizon hours exceeds a year, the events would overlap the
    year: the row says so in a ``note`` and keeps the number.

    Provenance is loud:
    * parametric → ``occurrence_basis="scenario:parametric"``
    * profiles (complete) → ``occurrence_basis="scenario:profiles"``
    * profiles incomplete → status ``profiles_incomplete`` (not solved)

    ``restore_base=False`` is `run_contingency_sweep`'s: ONLY for a caller
    that passes a private copy (the FMEA sweep runner, template-e2e 59).
    """
    from services.adequacy.sweep import run_contingency_sweep

    _validate(scenarios)
    voll = float(getattr(cfg, "voll", 0.0) or 0.0)
    from services.adequacy.metrics import HOURS_PER_YEAR, horizon_years
    nyears = horizon_years(network)
    horizon_hours = nyears * HOURS_PER_YEAR
    # Horizon for fail-closed length checks. Missing on stub networks used by
    # unit tests that monkeypatch the sweep — those skip the length gate.
    try:
        n_snapshots = len(network.snapshots)
    except Exception:                                         # noqa: BLE001
        n_snapshots = None
    rows: list[dict] = []
    contingencies: list[dict] = []
    for sc in scenarios:
        sid = f"scenario:{sc['id']}"
        meta = {"name": sc.get("name", sc["id"]),
                "frequency_per_year": float(sc["frequency_per_year"]),
                "kind": sc["kind"]}
        if sc["kind"] == "parametric":
            contingencies.append({
                "id": sid, "mutate": _parametric_mutate(sc), "meta": meta,
                "occurrence_basis": "scenario:parametric",
            })
        elif sc["kind"] == "profiles":
            if not _profiles_ready(sc):
                rows.append({
                    "id": sid, "status": "profiles_incomplete",
                    "delta_eue_mwh": None, "failure_mode": None,
                    "meta": meta,
                })
                continue
            # Binding condition: length ≠ snapshots is a per-scenario
            # incomplete row — never an uncaught mutate raise that aborts
            # the rest of the Class-C sweep.
            if (n_snapshots is not None
                    and not _profiles_match_horizon(sc, n_snapshots)):
                rows.append({
                    "id": sid, "status": "profiles_incomplete",
                    "delta_eue_mwh": None, "failure_mode": None,
                    "meta": {**meta, "note": "series_length_ne_snapshots"},
                })
                continue
            # Same binding condition for a Link the entry names that the
            # network no longer has (a renamed PoC Link): an incomplete row,
            # never a mutate raise that aborts the sweep (WP1.4 round 3 #2).
            links_map = _profiles_payload(sc)[2]
            gone = [k for k in (links_map or {})
                    if getattr(network, "links", None) is None or k not in network.links.index]
            if gone:
                rows.append({
                    "id": sid, "status": "profiles_incomplete",
                    "delta_eue_mwh": None, "failure_mode": None,
                    "meta": {**meta, "note": "link_missing", "links": gone},
                })
                continue
            # E2E review M1: a series keyed on a Load / Generator the
            # network lacks used to be skipped silently, so the scenario ran
            # UNSTRESSED and reported severity 0 as if evaluated.
            missing = _profiles_unmatched(sc, network)
            if missing:
                rows.append({
                    "id": sid, "status": "profiles_incomplete",
                    "delta_eue_mwh": None, "failure_mode": None,
                    "meta": {**meta, "note": (
                        "profile series name components not on the network: "
                        + "; ".join(f"{k} {v}" for k, v in missing.items()))},
                })
                continue
            contingencies.append({
                "id": sid, "mutate": _profiles_mutate(sc), "meta": meta,
                "occurrence_basis": "scenario:profiles",
            })
        else:
            rows.append({
                "id": sid, "status": "profiles_incomplete",
                "delta_eue_mwh": None, "failure_mode": None, "meta": meta,
            })

    if not contingencies:
        return rows, {"base_restored": None, "base_restore_status": None,
                      "aborted": False}

    swept = run_contingency_sweep(
        network, lock, cfg, contingencies, stop_event=stop_event,
        log_queue=log_queue, final_state_update=final_state_update,
        restore_base=restore_base)
    for c in contingencies:
        # Phase 12e: aborted sweep carries only what it reached.
        res = swept["contingencies"].get(c["id"])
        if res is None:
            continue
        meta = c["meta"]
        if res["status"] not in ("ok", "optimal"):
            rows.append({"id": c["id"], "status": res["status"],
                         "delta_eue_mwh": None, "failure_mode": None,
                         "meta": meta})
            continue
        delta = float(res["delta_eue_mwh"] or 0.0)
        freq = meta["frequency_per_year"]
        severity = delta * voll
        rows.append({
            "id": c["id"],
            "status": res["status"],
            "delta_eue_mwh": delta,
            "failure_mode": {
                "mode_id": c["id"],
                "component_class": "Network",
                "name": meta["name"],
                "failure_class": "C",
                "occurrence_per_year": freq,
                "occurrence_basis": c["occurrence_basis"],
                "severity_eur": severity,
                "criticality_eur_per_year": freq * severity,
                "criticality_basis": "per_event",
                "horizon_years": nyears,
                "in_metric_scope": True,
                "engine": "lp_proxy",
                "fidelity": "deterministic_scenario",
                # P29 (B3): why a €0 row is €0 — additive.
                "zero_reason": zero_reason(
                    severity_eur=severity, delta_eue_mwh=delta,
                    occurrence_per_year=freq, in_metric_scope=True,
                    voll=voll),
            },
            "meta": meta,
        })
        if freq * horizon_hours > HOURS_PER_YEAR:
            rows[-1]["note"] = (
                f"each event is assumed to last the modelled horizon "
                f"({horizon_hours:g} h); at {freq:g} /yr the events add up to "
                f"{freq * horizon_hours:g} h, more than a year, so they overlap "
                "within the year")
    rows.sort(key=lambda r: (r["delta_eue_mwh"] or 0.0), reverse=True)
    return rows, {"base_restored": swept.get("base_restored"),
                  "base_restore_status": swept.get("base_restore_status"),
                  "aborted": bool(swept.get("aborted"))}
