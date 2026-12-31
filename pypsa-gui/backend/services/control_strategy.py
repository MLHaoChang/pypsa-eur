"""
The grid-connected control strategy of a hub project (DC 12 slice 12b; owner
decision DC12-CONTROL-1).

gridspine's ``control_strategy.propose`` (slice 12a) proposes, per converter,
GFM or GFL, the Q mode and droop, a GFM droop/H range and a current headroom
from the worst-case ESCR of its bus. Here it is:

- read (``proposal``) from the last campus run: the campus file's units and
  their island blocks, the DC 11 strength table (``campus_strength.csv``) and
  the grid-code profile the run was held to. The run's fingerprint is the
  campus study's (``campus_electrical_service._stale``: the campus file, the
  network, the library, the background harmonics and the contingency list)
  plus the profile's (``_grid_code_changed``); either moving makes the
  proposal ``stale``. A converter bus with no finite, positive worst-case
  S_k'' makes it ``incomplete``: never banded by default. A bus that every
  outage cuts off takes its intact S_k'', and the ledger names the outage;
- applied (``apply``): the proposed modes written into the island sidecar and
  the campus file, every value a preset fills tagged ``assumed``, with the
  same writes and record as the GFM settings' apply
  (``campus_island_tuning.write_island_files`` and ``record_applied``). The
  record keeps the proposal's ledger, including the remote-GFM-credit line
  and each unit whose k_gfm_min is assumed.

No short-circuit rerun yet (slice 12b-2): only a same-bus GFM unit is
credited, and every row says so (12a's A12-6 note). A static screen: every
row says "screening; confirm in EMT/RMS".
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading

import yaml
from fastapi import HTTPException

from services import campus_electrical_service as ce
from services import campus_island_tuning as cit
from services import control_strategy_loss as csl

logger = logging.getLogger(__name__)

# Guarded like campus_electrical_service: a build without gridspine answers 503 from
# ce.require_capacity_expansion before anything here touches the engine.
try:
    from gridspine.drivers import campus_study as gcd
    from gridspine.schema import island as island_schema
    from gridspine.schema.sources import is_assumed
    from gridspine.producers import campus as campus_draft
    from gridspine.static import control_strategy as gcs
    from gridspine.static.strength_outages import FULL_N1
except ImportError:  # pragma: no cover - build-shape branch
    gcd = gcs = island_schema = campus_draft = FULL_N1 = None

#: The GFM controls of the island schema (``gridspine.schema.island.GFM_CONTROLS``).
GFM_MODES = ("gfm_droop", "gfm_vsm")
#: A GFL unit's Q(V) points when the proposal sets a droop: the preset's Q limit (pu of rating)
#: and, when the profile states none, the preset's deadband (0.97-1.03 pu).
Q_MAX_PU = 0.33
DEADBAND_PCT = 3.0
#: The starting values a new GFM unit takes before ``recommend_gfm_settings`` narrows them
#: (``gridspine.producers.campus.DEFAULT_ISLAND`` and the island schema's GFM preset).
GFM_START = {
    "droop_pct": 4.0,
    "tau_f_s": 0.1,
    "H_v_s": 4.0,
    "k_gfm_min": 1.0,
    "pf_rated": 0.95,
}

LINE_NO_RERUN = (
    "no short-circuit rerun ({why}): only a GFM unit on the GFL unit's own bus is credited; "
    "remote GFM units are not"
)
LINE_NO_SERVICES = (
    "the grid-code profile states no required frequency service in a form the rules read: "
    "R6 forces no GFM unit; check the profile's dynamic requirements by hand"
)
LINE_POC = (
    "the PoC bus {bus} carries no converter, so the strength study has no row there: its S_k'' is "
    "the campus file's grid S_k''min ({sk:g} MVA), its filters' Q_c not deducted"
)
LINE_CUT_OFF = (
    "bus {bus}: the outage of {outages} cuts it off from the grid; these settings are for the "
    "connected case"
)
LINE_INTACT = (
    "bus {bus}: no outage leaves it connected with a lower fault level to judge, so its fault level "
    "is taken with every connection in service ({sk:,.0f} MVA)"
)
LINE_INTACT_LOWER = ", and the lower {sk:,.0f} MVA of another investment period is used"
LINE_K_GFM = "unit {unit}: k_gfm_min assumed {k:g} pu (the campus file gives no guaranteed value)"
LINE_FW_Q = (
    "unit {unit}: gfl_fw carries no Q(V) points in the island data; its proposed Q(V) droop "
    "{droop:g} % goes to the EMT model and the vendor"
)
LINE_START = (
    "a unit made GFM starts from the preset droop, H or tau_f, clipped into its proposed range "
    "(assumed); recommend GFM settings to narrow them"
)

#: Why a finished run has no strength table (state ``not_evaluated``): per ``cause``, one sentence.
#: ``no_connection``, ``unmarked_connection`` and ``open_connection`` also stand on ``not_run``, where a run would not help.
#: The study's own failure text is an exception's, so it is not repeated here: the grid readiness
#: rows carry it. The page has the same sentences (``controlStrategyWords.ts``, parity-tested).
NO_STRENGTH = {
    "no_connection": "Does not apply: this project has no connection to the grid, so there is no "
    "grid strength to base this control on.",
    "unmarked_connection": "Not yet available: no bus is marked as the point of connection to the grid. "
    "Mark it, then run the campus study.",
    "open_connection": "Does not apply: the connection to the grid is normally open, so there is "
    "no grid strength to base this control on.",
    "no_converter": "Nothing to propose: the campus file has no converter.",
    "failed": "Not available: the grid-strength study failed in the last campus run. "
    "The reason is in the grid readiness list.",
    "no_results": "Not yet available: the last campus run has no grid-strength results. "
    "Run the campus study again.",
}


def _value(entry):
    return entry.get("value") if isinstance(entry, dict) else entry


def _sha(path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _run(project):
    return ce.campus_dir(project) / "run"


def _spec(project) -> dict:
    return ce.load_yaml((ce.campus_dir(project) / ce.CAMPUS_FILE).read_bytes())


def fingerprint(project) -> dict:
    """What the rows come from, as the edit card's binding: the campus file, the island sidecar,
    the strength table and the profile the run was held to (its fingerprint now)."""
    run = _run(project)
    used = ce._profile_used(run) or {}
    pid = used.get("profile")
    return {
        "campus": _sha(ce.campus_dir(project) / ce.CAMPUS_FILE),
        "sidecar": _sha(ce._island_paths(project)[0]),
        "strength": _sha(run / ce.cs.STRENGTH_CSV),
        "profile": pid,
        "profile_sha256": ce.profile_fingerprint(project, pid) if pid else None,
    }


def _no_strength(project, run) -> str:
    """The ``NO_STRENGTH`` cause of the finished run in ``run``, from the record it kept. The
    strength study refuses a campus without a converter: that is no failure."""
    record = ce._gc03_results(run, ce.STRENGTH_META, ce.STRENGTH_ERROR, {}) or {}
    verdict = record.get("verdict")
    if verdict == "error":
        units, _, _ = _units(_spec(project)["campus"])
        return "failed" if units else "no_converter"
    return "open_connection" if verdict == ce.STRENGTH_NOT_EVALUATED else "no_results"


#: A name or carrier that says grid; a site's own ("microgrid", "off-grid", "grid-forming") does not.
_GRID_WORD = re.compile(
    r"(?<!micro)(?<!micro[ _-])(?<!off)(?<!off[ _-])grid(?![ _-]?form)", re.I
)


def _points_to_a_grid(n) -> bool:
    """Whether anything in the network says it is a grid: a role, or a bus, generator or link by its name
    or carrier (``commercial.binding._grid_like`` reads buses so, for a hint about direction)."""
    tables = (n.buses, n.generators, n.links)
    return any(
        _GRID_WORD.search(str(word))
        for t in tables
        for word in (*t.index, *t["carrier"])
    ) or any(
        t["eh_role"].isin(["grid_supply", "grid_import"]).any()
        for t in tables
        if "eh_role" in t
    )


def _without_grid(project) -> str | None:
    """Why no campus run can give a grid strength, before one ran: ``no_connection`` (nothing in
    the network points to a grid), ``unmarked_connection`` (a grid, but no bus marked as the connection point) or
    ``open_connection`` (every link there is held open); None otherwise, and when the project's network cannot be read."""
    import pypsa
    from models.energy_hub import ImportOverlaySpec
    from services.adequacy.archetypes import select_import_links

    try:
        nc = ce._network(project)
        with ce._netcdf_lock():
            n = pypsa.Network(str(nc))
        marked = n.buses["eh_poc"] if "eh_poc" in n.buses.columns else ()
        poc = [b for b, v in zip(n.buses.index, marked) if campus_draft._marked(v)]
        if not poc:
            if _points_to_a_grid(n):
                return "unmarked_connection"
            # A plain AC or DC link may be an import too: the run then names what is missing.
            plain = select_import_links(n, ImportOverlaySpec())
            return None if plain else "no_connection"
        return (
            "open_connection"
            if len(poc) == 1 and campus_draft._open_tie_rating(n, poc[0])
            else None
        )
    except Exception:  # noqa: BLE001 - the page then asks for a run, whose own refusal names the fault
        logger.warning(
            "whether %s has a grid connection is not known", project.name, exc_info=True
        )
        return None


def _mva(cell) -> float:
    """A table cell as a number, NaN when it is none."""
    import pandas as pd

    return float(pd.to_numeric(cell, errors="coerce"))


def _strength(run, buses):
    """``({bus: BusStrength}, missing, no_row, lines, cut_off)``: per bus the smallest S_k'' over intact, every
    outage and the stages, and the largest Q_c; a NaN Q_c is None (ESCR not run). The intact S_k''
    stands alone only in a stage with an empty worst case whose row names the outages that cut the
    bus off, and only when every single outage was solved (above the study's cap one is, and the
    others could leave a lower value). ``cut_off`` ({bus, outages} per bus) and ``lines`` name each
    outage that cuts a bus off. A bus with no row, or with a non-finite or non-positive S_k'' in any stage, is missing; ``no_row`` are
    those with no row."""
    import pandas as pd

    table = pd.read_csv(run / ce.cs.STRENGTH_CSV)
    out, missing, no_row, lines, cut_off = {}, [], set(), [], []
    for bus in sorted(buses):
        rows = table[table["bus"].astype(str) == bus]
        if rows.empty:
            no_row.add(bus)
            missing.append(bus)
            continue
        judged, alone, outages = [], [], set()
        for r in rows.to_dict("records"):
            # an older table has neither the intact value nor the outages: the worst case alone
            worst, intact = r["sk_worst_mva"], r.get("sk_intact_mva")
            names = ce.islanding_outages(r.get("islanding_outages"))
            outages.update(map(str, names))
            solved_all = str(r.get("outage_method")).split("; ")[0] == FULL_N1
            if pd.isna(worst) and names and solved_all:
                alone.append(_mva(intact))
            else:
                judged.append(_mva(worst))
                if not pd.isna(intact):
                    judged.append(_mva(intact))
        sk = judged + alone
        if not all(math.isfinite(v) and v > 0 for v in sk):
            missing.append(bus)
            continue
        q = pd.to_numeric(rows["q_c_mvar"], errors="coerce")
        out[bus] = gcs.BusStrength(min(sk), None if q.isna().all() else float(q.max()))
        if outages:
            cut_off.append({"bus": bus, "outages": sorted(outages)})
            named = " or ".join(sorted(outages))
            lines.append(LINE_CUT_OFF.format(bus=bus, outages=named))
        if alone:
            line = LINE_INTACT.format(bus=bus, sk=min(alone))
            if min(sk) < min(alone):
                line += LINE_INTACT_LOWER.format(sk=min(sk))
            lines.append(line)
    return out, missing, no_row, lines, cut_off


def _not_judged(run):
    """Why the strength study judged no bus: two links that may be one connection
    (``strength_campus``); "" when it did, or the run does not say."""
    try:
        said = json.loads((run / ce.STRENGTH_META).read_text()).get(ce.cs.UNSTATED)
    except (OSError, ValueError, AttributeError):
        return ""
    return str(said.get("reason") or "") if isinstance(said, dict) else ""


def _profile(project, pid):
    """12a's ``Profile`` from the grid-code profile: its Q(V) slope as the droop when it states
    one. No Q mode: R8 keeps the Q control of a moderate or strong bus's units as it is."""
    code = ce.cs.load_grid_code(pid, extra_dirs=(ce.grid_codes_dir(project),))
    slope = code.get("q_v_slope_pct")
    if slope is None:
        return gcs.Profile(), code
    return gcs.Profile(
        q_droop_pct=float(_value(slope)),
        clauses={
            "q": slope.get("clause", "Q(V) slope clause")
            if isinstance(slope, dict)
            else "Q(V) slope clause"
        },
    ), code


def _units(spec):
    """12a's units (the converters: sources and UPS) and island units (those on a GFM control),
    and the units whose k_gfm_min is assumed."""
    units, island, assumed = [], {}, []
    for uid, u in sorted(spec["units"].items()):
        if u.get("kind") not in (*gcs.SOURCE_KINDS, "ups"):
            continue
        mva = _value(u.get("s_mva")) or _value(u.get("p_mw"))
        block = u.get("island") or {}
        k = block.get("k_gfm_min")
        # every unit propose() may credit as GFM: a BESS (R5/R6) or any island GFM unit (R7)
        gfm_able = u["kind"] == "bess" or block.get("control") in GFM_MODES
        if gfm_able and (
            k is None or (isinstance(k, dict) and is_assumed(k.get("source")))
        ):
            assumed.append((uid, 1.0 if k is None else float(_value(k))))
        units.append(
            gcs.Unit(
                id=uid,
                kind=u["kind"],
                bus=str(u["bus"]),
                mva=float(mva or 0.0),
                k_gfm_min=None if k is None else float(_value(k)),
            )
        )
        if block.get("control") in GFM_MODES:
            island[uid] = gcs.IslandUnit(
                mode=block["control"],
                droop_pct=float(_value(block["droop_pct"])),
                h_s=_value(block.get("H_v_s")),
                i_max_pu=_value(block.get("i_max_pu")),
            )
    return units, island, assumed


def _jsonable(value):
    if isinstance(value, tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if hasattr(value, "item"):  # numpy scalars
        return _jsonable(value.item())
    return value


#: ``{(network path, mtime_ns, size): {pypsa name: {component class, ...}}}``: the class index of
#: each network read, so a proposal re-reads the network only after it changed; bounded, oldest out.
_CLASSES: dict = {}
_CLASSES_MAX = 16
_CLASSES_LOCK = threading.Lock()


def _kind_classes() -> dict:
    """``{campus kind: {component class, ...}}``: the classes the campus draft makes each kind from
    (``gridspine.producers.campus._SERIES``)."""
    out: dict = {}
    for tbl, _, kinds in campus_draft._SERIES:
        for k in kinds:
            out.setdefault(k, set()).add(campus_draft._COMPONENT[tbl])
    return out


def _class_index(project) -> dict:
    """``{pypsa name: {component class, ...}}`` of the project's network, cached per file state."""
    import pypsa

    nc = ce._network(project)
    st = nc.stat()
    key = (str(nc), st.st_mtime_ns, st.st_size)
    with _CLASSES_LOCK:
        index = _CLASSES.get(key)
    if index is None:
        with ce._netcdf_lock():
            n = pypsa.Network(str(nc))
        index = {}
        for (
            tbl,
            c,
        ) in (
            campus_draft._COMPONENT.items()
        ):  # the tables a campus unit is drafted from
            for x in getattr(n, tbl).index:
                index.setdefault(x, set()).add(c)
        with _CLASSES_LOCK:
            while len(_CLASSES) >= _CLASSES_MAX:
                _CLASSES.pop(next(iter(_CLASSES)))
            _CLASSES[key] = index
    return index


def _component_classes(project, kinds) -> dict:
    """``{pypsa name: component class}`` for the frontend's unit opener, from ``kinds`` (``{pypsa
    name: campus kind}``). As ``gridspine.producers.campus._find`` drafts a unit, a name takes the
    one class it is found in that its kind is drafted from; a name in none such (a lone Store for
    a bess), or in two (a genset both Generator and Link), is left out. A missing or corrupt
    network leaves every name out: the links then show as plain text, and the proposal still
    answers."""
    try:
        index = _class_index(project)
    except (
        HTTPException,
        OSError,
        ValueError,
    ):  # no saved network, file gone, not a netCDF
        logger.warning(
            "control strategy: no component classes for %s", project.name, exc_info=True
        )
        return {}
    by_kind, out = _kind_classes(), {}
    for x, kind in kinds.items():
        found = index.get(x, set())
        fits = found & by_kind.get(kind, set())
        if len(fits) == 1:
            out[x] = next(iter(fits))
    return out


#: What reading the campus file, the run's manifest or the strength table raises when one is
#: unreadable (a 422, 12b-3).
UNREADABLE = (OSError, ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError)


def _unreadable(exc) -> HTTPException:
    logger.warning("control strategy: an input cannot be read", exc_info=exc)
    return HTTPException(
        status_code=422,
        detail={
            # its kind is in pypsa-gui/tool-error-kinds.d/claude-dc12b2-strength-rerun.json
            "error_kind": "control_strategy_input_unreadable",
            "message": "the campus file, the campus run or its strength results cannot be "
            f"read: {ce.clip(exc)}",
        },
    )


def _rerun_failed(exc) -> HTTPException:
    logger.warning("control strategy: the short-circuit rerun failed", exc_info=exc)
    return HTTPException(
        status_code=422,
        detail={
            "error_kind": "control_strategy_rerun_failed",
            "message": f"the short-circuit rerun failed: {ce.clip(exc)}",
        },
    )


#: The reruns of the last few campus runs, keyed by the run and the digests of the files the
#: rerun reads: a GET, its card and its apply each propose again, and a rerun is many IEC 60909
#: solves. Each entry: ``(rerun or None, lines, {frozen GFM set: S_k'' per bus})``.
_RERUNS: dict = {}
_RERUNS_KEEP = 8
_RERUNS_GUARD = threading.Lock()


def _rerun_key(run, units, buses):
    files = (ce.cs.CAMPUS_MANIFEST, gcd.CAMPUS_YAML, gcd.HOURLY_CSV)
    return (str(run), *(_sha(run / f) for f in files), tuple(units), tuple(buses))


def _rerun(run, units, pcc):
    """``(rerun, lines)``: R5's short-circuit rerun on the run the proposal reads, at the GFL
    buses and the PoC. When the campus cannot carry it (``RerunUnavailable``, nothing else),
    ``(None, [LINE_NO_RERUN])``: same-bus GFM credit only, the limitation named. Any other
    failure of the driver, an unreadable run file included, is a 422 (``control_strategy_rerun_failed``),
    logged; a ContractError stays one (a 422 by the caller)."""
    buses = sorted({u.bus for u in units if u.kind in gcs.SOURCE_KINDS} | {pcc})
    key = _rerun_key(run, units, buses)
    with _RERUNS_GUARD:
        hit = _RERUNS.get(key)
    # A hit skips the driver's _unchanged_project: proposal() has already held the network to this
    # run's manifest (ce._stale), and the key carries the manifest's digest.
    if hit is None:
        try:
            # No lock here: the driver takes it for its one read, not for the solves.
            one, lines = gcd.strength_rerun_campus(run, units, buses)
        except gcd.RerunUnavailable as exc:
            one, lines = None, [LINE_NO_RERUN.format(why=exc)]
        except ce.ContractError:
            raise
        except Exception as exc:
            raise _rerun_failed(exc) from exc
        hit = (one, lines, {})
        with _RERUNS_GUARD:
            _RERUNS[key] = hit
            while len(_RERUNS) > _RERUNS_KEEP:
                _RERUNS.pop(next(iter(_RERUNS)))
    one, lines, seen = hit
    if one is None:
        return None, list(lines)

    def rerun(gfm):
        k = frozenset(gfm.items())
        if k not in seen:
            try:
                seen[k] = dict(one(gfm))
            except ce.ContractError:
                raise
            except Exception as exc:
                raise _rerun_failed(exc) from exc
        return dict(seen[k])

    return rerun, list(lines)


def proposal(project) -> dict:
    """``{state, reason, cause, label, rows, poc, escr_eff, reachable, ledger, missing,
    k_gfm_assumed, cut_off, loss, applied, basis}``. ``state``, the first that holds: ``not_run`` (no campus run;
    ``cause`` says when the project has no grid connection to judge), ``unknown`` (the
    run has no manifest, so its freshness cannot be told), ``stale`` (the campus
    file, network, library or profile changed since that run), ``not_evaluated`` (the run has no
    strength table: ``cause`` is why, a key of ``NO_STRENGTH``, from the run's record), ``incomplete`` (a converter bus or
    the PoC has no finite worst-case S_k'': ``missing`` names them, and ``not_judged`` is there
    with the reason when two links may be one connection), or ``ready``."""
    ce.require_capacity_expansion(project)
    out = {
        "state": "not_run",
        "reason": "",
        "cause": None,
        "label": gcs.LABEL,
        "rows": [],
        "poc": None,
        "escr_eff": {},
        "reachable": None,
        "ledger": [],
        "missing": [],
        "k_gfm_assumed": [],
        "cut_off": [],
        "loss": None,
        "applied": None,
        "basis": None,
    }
    run, d = _run(project), ce.campus_dir(project)
    if closed := ce.closed_now(run):
        out["reason"] = closed["error"]
        return out
    manifest = run / ce.cs.CAMPUS_MANIFEST
    table = run / ce.cs.STRENGTH_CSV
    kept = (manifest, table, run / ce.STRENGTH_META, run / ce.STRENGTH_ERROR)
    if not any(f.is_file() for f in kept):
        cause = _without_grid(project)
        out.update(
            cause=cause,
            reason=NO_STRENGTH[cause]
            if cause
            else "Run the campus study first: the control strategy reads its grid-strength results",
        )
        return out
    if (
        not manifest.is_file()
    ):  # ce._stale reads a missing manifest as fresh; here it is unknown
        out.update(
            state="unknown",
            reason="The campus run has no manifest, so whether it is current cannot be told; "
            "run the campus study again",
        )
        return out
    try:
        m = json.loads(manifest.read_text())
    except UNREADABLE as exc:
        raise _unreadable(exc) from exc
    if not isinstance(m, dict):  # ce._stale would fail on it; fail closed as unknown
        out.update(
            state="unknown",
            reason="The campus run's manifest cannot be read, so whether it is current cannot "
            "be told; run the campus study again",
        )
        return out
    try:
        spec = _spec(project)  # an unreadable file is refused, not called stale
        used = ce._profile_used(run)
        stale = (
            used is None or ce._stale(project, d) or ce._grid_code_changed(project, d)
        )
    except UNREADABLE as exc:
        raise _unreadable(exc) from exc
    if stale:
        out.update(
            state="stale",
            reason="The campus file, the island settings, the network, the library or the grid-code profile "
            "changed since the campus run; run the campus study again",
        )
        return out
    if not table.is_file():
        try:
            cause = _no_strength(project, run)
        except UNREADABLE as exc:
            raise _unreadable(exc) from exc
        out.update(state="not_evaluated", cause=cause, reason=NO_STRENGTH[cause])
        return out
    try:
        basis = {
            "campus_sha256": m.get("campus_sha256"),
            "network_sha256": m.get("network_sha256"),
        }
        spec = spec["campus"]
        units, island, assumed = _units(spec)
        pcc = str(spec["pcc"]["bus"])
        strength, missing, no_row, islanded, cut_off = _strength(
            run, {u.bus for u in units} | {pcc}
        )
    except UNREADABLE as exc:
        raise _unreadable(exc) from exc
    lines = list(islanded)
    if pcc in no_row:  # a PoC row with a bad S_k'' stays missing (P2)
        sk = _value(spec["pcc"].get("sk_min_mva"))
        if isinstance(sk, (int, float)) and math.isfinite(sk) and sk > 0:
            strength[pcc] = gcs.BusStrength(float(sk), None)
            missing.remove(pcc)
            lines.append(LINE_POC.format(bus=pcc, sk=float(sk)))
    if missing:
        why = _not_judged(run)
        out.update(
            state="incomplete",
            missing=missing,
            reason=f"Grid strength not judged: {why}"
            if why
            else f"No finite worst-case fault level at {', '.join(missing)}: the strength study "
            "did not judge these buses, so their control cannot be proposed",
        )
        if why:
            out["not_judged"] = why
        return out
    profile, _ = _profile(project, used["profile"])
    lines.append(LINE_NO_SERVICES)
    try:
        rerun, rerun_lines = _rerun(run, units, pcc)
        basis["rerun"] = "iec60909" if rerun is not None else "same_bus_only"
        lines[:0] = rerun_lines
        prop = gcs.propose(
            units,
            strength,
            poc=pcc,
            services=(),
            island=island,
            profile=profile,
            rerun=rerun,
        )
    except ce.ContractError as exc:
        raise ce._unprocessable(exc)
    rows = [
        {k: _jsonable(v) for k, v in r.items()} for r in prop.rows.to_dict("records")
    ]
    names = {
        r["unit"]: spec["units"].get(r["unit"], {}).get("pypsa_name") for r in rows
    }
    classes = _component_classes(
        project, {x: spec["units"][uid].get("kind") for uid, x in names.items() if x}
    )
    for r in rows:
        r.update(pypsa_name=names[r["unit"]], component=classes.get(names[r["unit"]]))
    try:
        lost = csl.loss(run, cut_off, bool(cut_off) and _changes_control(project, rows))
        applied = csl.old_values(project, run, spec["units"], lost, _value)
        if applied:
            applied["rows"] = [_typed_row(c) for c in applied.pop("changes")]
    except UNREADABLE as exc:
        raise _unreadable(exc) from exc
    k_lines = [LINE_K_GFM.format(unit=uid, k=k) for uid, k in assumed]
    out.update(
        state="ready",
        rows=rows,
        poc={k: _jsonable(v) for k, v in prop.poc.items()},
        escr_eff={k: _jsonable(v) for k, v in prop.escr_eff.items()},
        reachable=bool(prop.reachable),
        ledger=[*prop.ledger, *lines, *k_lines],
        cut_off=cut_off,
        loss=lost,
        applied=applied,
        k_gfm_assumed=[uid for uid, _ in assumed],
        basis=basis,
    )
    return out


def _qu_points(droop_pct: float, deadband_pct: float) -> list:
    """Q(V) points (pu V, pu Q of the rating) for a droop: zero inside the deadband, the full
    ``Q_MAX_PU`` reached ``droop_pct`` beyond it (``voltage_control.droop_q``'s shape)."""
    d, s = deadband_pct / 100.0, droop_pct / 100.0
    return [
        [round(1 - d - s, 6), Q_MAX_PU],
        [round(1 - d, 6), 0.0],
        [round(1 + d, 6), 0.0],
        [round(1 + d + s, 6), -Q_MAX_PU],
    ]


def _a(v):
    return {"value": v, "source": "assumed"}


def _clip(v, rng):
    lo, hi = (float(x) for x in rng)
    return min(max(float(v), lo), hi)


def _new_block(uid, unit, block, row, deadband_pct, lines) -> dict | None:
    """The island block the row asks for, or None to leave the unit's block as it is: an island
    former (R7), a GFL unit whose Q control the proposal leaves (q_mode None, P6), a gfl_fw unit
    on a GFL row (12b passes no required service, so its frequency-watt control stays; a proposed
    Q(V) droop goes to the ledger), a load."""
    mode, old = row["mode"], block.get("control")
    if mode == "load" or (mode in GFM_MODES and old == mode):
        return None
    pf = block.get("pf_rated") or _a(GFM_START["pf_rated"])
    keep = {f: block[f] for f in ("neg_seq",) if f in block}
    if mode in GFM_MODES:
        k = block.get("k_gfm_min") or _a(GFM_START["k_gfm_min"])
        new = {
            "control": mode,
            "pf_rated": pf,
            "droop_pct": _a(_clip(GFM_START["droop_pct"], row["gfm_droop_pct_range"])),
            "q_droop_pct": _a(float(row["q_droop_pct"])),
            "i_max_pu": _a(float(row["i_max_pu"])),
            "k_gfm_min": k,
        }
        if mode == "gfm_vsm":
            new["H_v_s"] = _a(_clip(GFM_START["H_v_s"], row["h_s_range"]))
        else:
            new["tau_f_s"] = _a(GFM_START["tau_f_s"])
        return {**new, **keep}
    if mode == "gfl_fw":
        if old == "gfl_fw":
            return None
        rating = _value(unit.get("p_mw"))
        try:
            sized = island_schema.ffr_sizing(rating)
        except ce.ContractError as exc:
            raise HTTPException(status_code=422, detail=ce.clip(f"unit {uid}: {exc}"))
        plain = island_schema.PRESETS["fast_frequency_response"]["converter"]
        new = {
            "control": "gfl_fw",
            "pf_rated": pf,
            **{f: _a(v) for f, v in plain.items() if f not in ("control", "pf_rated")},
            **sized,
        }
        if row.get("q_mode") == "q_of_v":
            lines.append(LINE_FW_Q.format(unit=uid, droop=float(row["q_droop_pct"])))
        return {**new, **keep}
    if mode != "gfl_qu":
        raise HTTPException(
            status_code=422,
            detail=f"unit {uid}: mode {mode} is not one the island data holds",
        )
    q_mode = row.get("q_mode")
    if q_mode is None:
        return None
    if old == "gfl_fw":
        if q_mode == "q_of_v":
            lines.append(LINE_FW_Q.format(unit=uid, droop=float(row["q_droop_pct"])))
        return None
    if q_mode != "q_of_v":
        raise HTTPException(
            status_code=422,
            detail=f"unit {uid}: Q mode {q_mode} is not one the island data holds",
        )
    return {
        "control": "gfl_qu",
        "pf_rated": pf,
        "qu_points": _a(_qu_points(float(row["q_droop_pct"]), deadband_pct)),
        **keep,
    }


def _changes(uid, name, old: dict, new: dict) -> list:
    out = []
    for field in sorted(set(old) | set(new)):
        a, b = old.get(field), new.get(field)
        if a != b:
            out.append(
                {
                    "unit": uid,
                    "pypsa_name": name,
                    "field": field,
                    "from": _value(a),
                    "to": _value(b),
                    "source": "control_strategy",
                }
            )
    return out


def _pending(project, rows, spec, config) -> tuple[list, list]:
    """``(changes, lines)`` of the proposal's ``rows``, written into ``spec`` (the campus file) and
    ``config`` (the island sidecar). 422 when the two disagree on a unit's control."""
    units = spec["campus"]["units"]
    used = ce._profile_used(_run(project)) or {}
    _, code = _profile(project, used.get("profile"))
    band = code.get("voltage_deadband_pct")
    deadband = float(_value(band)) if band is not None else DEADBAND_PCT
    changes, lines = [], []
    for row in rows:
        uid = row["unit"]
        unit = units[uid]
        block = dict(unit.get("island") or {})
        side_old = (config.get("units") or {}).get(unit.get("pypsa_name"))
        if side_old is not None and side_old.get("control") != block.get("control"):
            raise HTTPException(
                status_code=422,
                detail=f"unit {uid} is {side_old.get('control')} in the island data and "
                f"{block.get('control')} in the campus file; draft the campus again",
            )
        new = _new_block(uid, unit, block, row, deadband, lines)
        if new is None:
            continue
        found = _changes(uid, unit.get("pypsa_name"), block, new)
        if not found:
            continue
        changes += found
        unit["island"] = new
        side = {"kind": unit["kind"], **new}
        if config.get("preset"):
            side["preset"] = None  # its own block, not the project preset's
        config.setdefault("units", {})[unit["pypsa_name"]] = side
    return changes, lines


def _changes_control(project, rows) -> bool:
    """Whether the apply of ``rows`` would change a unit's control; one it would refuse counts as a change."""
    sidecar = ce._island_paths(project)[0]
    config = json.loads(sidecar.read_text()) if sidecar.is_file() else {}
    try:
        return bool(_pending(project, rows, _spec(project), config)[0])
    except HTTPException:
        return True


def _plan(project) -> dict:
    """Everything ``apply`` decides before it writes: the proposal, the new texts (validated) and
    the changes. Refuses as ``apply`` does, except for a busy project."""
    from services.adequacy.island_config import validate

    prop = proposal(project)
    if prop["state"] in ("not_run", "stale", "unknown"):
        raise HTTPException(status_code=409, detail=prop["reason"])
    if prop["state"] != "ready":
        raise HTTPException(status_code=422, detail=prop["reason"])
    campus_path = ce.campus_dir(project) / ce.CAMPUS_FILE
    sidecar_path, study_path = ce._island_paths(project)
    old_sidecar = sidecar_path.read_text() if sidecar_path.is_file() else None
    if old_sidecar is None:
        raise HTTPException(
            status_code=422, detail="the project has no island sidecar to write into"
        )
    spec, config = _spec(project), json.loads(old_sidecar)
    changes, lines = _pending(project, prop["rows"], spec, config)
    if not changes:
        raise HTTPException(
            status_code=422,
            detail="the proposal changes no unit's control: nothing to apply",
        )
    if any(c["field"] == "control" and c["to"] in GFM_MODES for c in changes):
        lines.append(LINE_START)
    campus_text, sidecar_text = (
        yaml.safe_dump(spec, sort_keys=False),
        json.dumps(config, indent=2),
    )
    for text, cap, what in (
        (sidecar_text, ce.MAX_ISLAND_BYTES, "island config"),
        (campus_text, ce.MAX_CAMPUS_BYTES, "campus file"),
    ):
        if len(text.encode()) > cap:
            raise HTTPException(
                status_code=422, detail=f"the {what} would be larger than {cap} bytes"
            )
    try:
        validate(config)
        ce.cs.check_campus(spec)
    except ce.ContractError as exc:
        raise ce._unprocessable(exc)
    return {
        "proposal": prop,
        "units": _spec(project)["campus"]["units"],
        "changes": changes,
        "ledger": [*prop["ledger"], *lines],
        "campus_path": campus_path,
        "sidecar_path": sidecar_path,
        "study_path": study_path,
        "old_sidecar": old_sidecar,
        "campus_text": campus_text,
        "sidecar_text": sidecar_text,
    }


def apply_lock(project):
    """The island sidecar's lock (``ce._lock``, the one its PUT and PATCH take), held by the
    apply routes across ``edit_card.require_current`` and ``apply``: a second apply, or a sidecar
    edit, waits until this one has written, and its own check then sees the new card."""
    return ce._lock(ce._island_paths(project)[0])


def apply(project) -> dict:
    """Write the proposal's modes into the island sidecar and the campus file. Returns
    ``{changes, hub_resolve_needed, ledger}``; each change ``{unit, pypsa_name, field, from, to,
    source}``. Refused with nothing written: 409 while a job of the project runs or the proposal
    is not run or stale; 422 when it is incomplete, changes nothing, or a value is refused."""
    busy = cit._project_busy(project)
    if busy:
        raise HTTPException(
            status_code=409,
            detail=f"{busy}; wait for it before applying the control strategy",
        )
    plan = _plan(project)
    lost = plan["proposal"]["loss"]
    put_back = csl.keep_old(
        project,
        _run(project),
        plan["changes"],
        plan["units"],
        lost and lost["current"],
        _value,
    )
    try:
        cit.write_island_files(
            plan["sidecar_path"],
            plan["campus_path"],
            plan["study_path"],
            plan["old_sidecar"],
            plan["sidecar_text"],
            plan["campus_text"],
        )
    except BaseException:
        put_back()
        raise
    record = cit.record_applied(project, plan["changes"], ledger=plan["ledger"])
    return {
        "changes": plan["changes"],
        "hub_resolve_needed": record["hub_resolve_needed"],
        "ledger": record["ledger"],
    }


# ── the edit card: one card for the panel and the copilot ────────────────────

_MODE_WORDS = {
    "control": ("Control mode", ""),
    "droop_pct": ("Droop", "%"),
    "q_droop_pct": ("Q(V) droop", "%"),
    "tau_f_s": ("Frequency filter time τ_f", "s"),
    "H_v_s": ("Virtual inertia H_v", "s"),
    "i_max_pu": ("Current limit i_max", "pu"),
    "k_gfm_min": ("Guaranteed fault current k_gfm_min", "pu"),
    "qu_points": ("Q(V) points", ""),
    "pf_rated": ("Rated power factor", ""),
}


def _typed_row(change) -> dict:
    label, unit = _MODE_WORDS.get(change["field"], (change["field"], ""))
    return {
        "component_class": "Settings",
        "name": change["unit"],
        "field": change["field"],
        "label": label,
        "says_name": f"{change['unit']} {label}",
        "old": change["from"],
        "new": change["to"],
        "unit": unit,
        "role": "typed",
    }


def card_rows(project) -> list[dict]:
    """The edit card's rows: one typed row per field the apply changes, then the ledger as notes.
    Writes nothing; refuses as ``apply`` would (``campus_island_tuning._card_refusal``'s kinds)."""
    try:
        plan = _plan(project)
    except HTTPException as exc:
        raise cit._card_refusal(exc) from exc
    rows = [_typed_row(c) for c in plan["changes"]]
    notes = [
        "Control strategy: screening, confirm in EMT/RMS; values a preset fills are written tagged "
        "assumed to the island data and the campus file.",
        "The island study made with the current controls is discarded.",
    ]
    notes.append(
        "The hub must be re-solved: these controls change its island rows."
        if cit._island_rows_on(project)
        else "Island constraints are off, so the hub solve does not read these controls."
    )
    notes += plan["ledger"]
    rows += [
        {
            "component_class": "Settings",
            "name": "Control strategy",
            "field": f"note_{i}",
            "label": "Note",
            "old": None,
            "new": None,
            "unit": "",
            "role": "note",
            **note,
        }
        for i, note in enumerate(
            [
                *csl.card_notes(plan["proposal"]["loss"], plan["changes"]),
                *({"note": n} for n in notes),
            ]
        )
    ]
    return rows


def card_readback(project, rows: list[dict]) -> list:
    """Each typed row's value as both files now hold it (None for a note or a disagreement)."""
    try:
        units = _spec(project)["campus"]["units"]
        sidecar = json.loads(ce._island_paths(project)[0].read_text())["units"]
    except (OSError, ValueError, KeyError, TypeError):
        return [None] * len(rows)
    out = []
    for row in rows:
        if row["role"] != "typed":
            out.append(None)
            continue
        unit = units.get(row["name"]) or {}
        a = _value((unit.get("island") or {}).get(row["field"]))
        b = _value((sidecar.get(unit.get("pypsa_name")) or {}).get(row["field"]))
        out.append(a if a is not None and a == b else None)
    return out
