"""Displayed-data views of results tabs (assistant-assurance 06, A5.2 S2, S3).

Each view is the exact payload a results tab renders, read through the same
function its existing `/results/*` route serves, plus a source binding: the
open project, the plain input fingerprint and the SHA-256 of that payload in
one canonical encoding. The tab renders `data` and marks its root with the
binding; `/chat/ui-ack` re-reads the view through the same function and
completes only on an identical binding (`harness/displayed_adapters.py`).

No new figures: a view never re-implements its route. A tab with nothing to
show answers as its route does (204, with `X-Results-State` when out of date).

A view that takes a source, period, window, week or threshold (S3) records the
values its route function was CALLED with in the binding (null: the route's
default), so the ACK re-reads exactly that view; a source the tab does not
offer is refused. A tab that renders several payloads reads them all
under one `network_guard()` and binds `{part: payload}` with one hash.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder

from db.models import User
from deps import require_user

router = APIRouter()
logger = logging.getLogger(__name__)


def _finite(value):
    """NaN and +/-inf become null, as the JSON a browser receives cannot hold them."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_finite(v) for v in value]
    return value


def canonical(payload) -> str:
    """The one encoding both the served view and the ACK re-read hash."""
    return json.dumps(
        _finite(jsonable_encoder(payload)),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    )


def _sha256(payload) -> str:
    return hashlib.sha256(canonical(payload).encode()).hexdigest()


def _bound(tab: str, payload, **params) -> dict:
    from services import workflow_tools
    from services.pypsa_service import PyPSAService

    from routers import results

    ctx = PyPSAService.get_active_context()
    # The payload came from the run the results routes read: on a study read (template-e2e 58) the
    # input hash names the study's held solve, never the live network's inputs (GK B 71, R5).
    run = results._results_run()
    inputs_of = ctx if run is None else run.context(ctx)
    encoded = canonical(payload)
    # Served in the route's own key order (a tab may draw dict keys in order);
    # only the hash uses the sorted canonical form.
    data = _finite(jsonable_encoder(payload))
    return {
        "status": "ok",
        "data": data,
        "binding": {
            "version": 1,
            "project_id": str(ctx.project_uuid or ""),
            "project_name": str(ctx.loaded_project or ""),
            "scope": "current",
            "view": tab,
            "input_sha256": workflow_tools._network_input_fingerprint(inputs_of),
            "data_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
            **params,
        },
    }


def _unavailable(response: Response) -> dict:
    return {
        "status": "unavailable",
        "results_state": response.headers.get("X-Results-State"),
    }


# ── The views: each calls its tab's route function, never a copy of it ─────


def emissions_view() -> dict:
    """Emissions renders `/results/emissions` (LP-stage dispatch, the tab's default)."""
    from harness.durable import network_guard
    from routers import results

    with network_guard():
        payload = results.get_emissions("lopf")
        if isinstance(payload, Response):
            return _unavailable(payload)
        return _bound("emissions", payload)


def grid_risk_view() -> dict:
    """Grid risk to production renders `/results/grid_risk_production` for the open project."""
    from harness.durable import network_guard
    from routers import results

    with network_guard():
        return _bound("grid_risk", results.grid_risk_production_payload(None))


def _window(window_from, window_to) -> None:
    """A window whose start is after its end is refused, never served as some default."""
    if window_from is not None and window_to is not None and window_from > window_to:
        raise HTTPException(
            422,
            {
                "error_kind": "invalid_window",
                "message": "the window starts after it ends",
            },
        )


def flows_view(period=None, window_from=None, window_to=None) -> dict:
    """Energy flow renders `/results/energy_flows` for one period and window."""
    from harness.durable import network_guard
    from routers import results

    _window(window_from, window_to)
    with network_guard():
        payload = results.get_energy_flows(period, window_from, window_to)
        if isinstance(payload, Response):
            return _unavailable(payload)
        return _bound(
            "flows",
            payload,
            period=period,
            window_from=window_from,
            window_to=window_to,
        )


def loadshape_view(period=None, window_from=None, window_to=None, week=None) -> dict:
    """Load shape renders `/results/load_shape` for one period, window and week."""
    from harness.durable import network_guard
    from routers import results

    _window(window_from, window_to)
    with network_guard():
        payload = results.get_load_shape(period, window_from, window_to, week)
        if isinstance(payload, Response):
            return _unavailable(payload)
        return _bound(
            "loadshape",
            payload,
            period=period,
            window_from=window_from,
            window_to=window_to,
            week=week,
        )


def curtailment_view(window_from=None, window_to=None) -> dict:
    """Curtailment renders `/results/curtailment` and, for its plant rows,
    `/results/generators` (LP dispatch, as the tab asks) over the same window.
    Both parts are read under one guard, so they come from one solve. A
    generators 204 leaves that part null, as the tab shows curtailment alone."""
    from harness.durable import network_guard
    from routers import results

    _window(window_from, window_to)
    with network_guard():
        curtailment = results.get_curtailment(window_from, window_to)
        if isinstance(curtailment, Response):
            return _unavailable(curtailment)
        generators = results.get_generator_results("lopf", window_from, window_to)
        parts = {
            "curtailment": curtailment,
            "generators": None if isinstance(generators, Response) else generators,
        }
        return _bound(
            "curtailment",
            parts,
            # The part the chat read (get_results curtailment) names, in the same encoding.
            read_sha256=_sha256(curtailment),
            window_from=window_from,
            window_to=window_to,
        )


def _offered(source, offered) -> None:
    """A source the tab does not offer is refused, never served as some default."""
    if source not in offered:
        raise HTTPException(
            422,
            {
                "error_kind": "source_not_offered",
                "message": f"this view offers the source {' or '.join(offered)} only",
            },
        )


# The Prices tab pins the LP duals (an AC power flow writes none); Storage
# cycling asks for the route's default, the LP dispatch.
PRICE_SOURCES = ("lopf",)
STORAGE_SOURCES = ("lopf",)


def prices_view(
    source="lopf", window_from=None, window_to=None, threshold=2000.0, limit=200
) -> dict:
    """Prices renders `/results/prices` for one source and window and, for its
    drivers table, `/results/price_drivers` at one threshold and row cap, both
    read under one guard. On a solve whose prices are not marginal prices (a
    MIP) both routes answer withheld with the reason; the binding records it as
    `price_limit`, so the words say the prices are unavailable, never "showing"."""
    from harness.durable import network_guard
    from routers import results

    _offered(source, PRICE_SOURCES)
    _window(window_from, window_to)
    with network_guard():
        prices = results.get_prices(source, window_from, window_to)
        if isinstance(prices, Response):
            return _unavailable(prices)
        drivers = results.get_price_drivers(threshold, limit)
        parts = {
            "prices": prices,
            "price_drivers": None if isinstance(drivers, Response) else drivers,
        }
        withheld = prices.get("status") == "unavailable"
        return _bound(
            "prices",
            parts,
            # The part the chat read (get_results prices) names, in the same encoding.
            read_sha256=_sha256(prices),
            price_limit=prices.get("reason") if withheld else None,
            source=source,
            window_from=window_from,
            window_to=window_to,
            threshold=threshold,
            limit=limit,
        )


def capex_view() -> dict:
    """Capacity expansion renders `/results/cost_breakdown` and
    `/results/economics_by_carrier`, read under one guard, as the routes serve
    them (no annuity or other figure is recomputed here). A cost-breakdown 204
    is the tab's "not solved", so the view answers 204 too."""
    from harness.durable import network_guard
    from routers import results

    with network_guard():
        cost = results.get_cost_breakdown()
        if isinstance(cost, Response):
            return _unavailable(cost)
        economics = results.get_economics_by_carrier()
        return _bound(
            "capex",
            {"cost_breakdown": cost, "economics_by_carrier": economics},
            # Each part a chat read can name, so a read of one claims only it.
            cost_breakdown_sha256=_sha256(cost),
            economics_by_carrier_sha256=_sha256(economics),
        )


def storage_view(source="lopf", window_from=None, window_to=None) -> dict:
    """Storage cycling renders `/results/storage_dispatch` for one source and window."""
    from harness.durable import network_guard
    from routers import results

    _offered(source, STORAGE_SOURCES)
    _window(window_from, window_to)
    with network_guard():
        payload = results.get_storage_dispatch_results(source, window_from, window_to)
        if isinstance(payload, Response):
            return _unavailable(payload)
        return _bound(
            "storage",
            payload,
            source=source,
            window_from=window_from,
            window_to=window_to,
        )


# Dispatch follows the global result source (Load flow's LP / AC power flow
# toggle), so it offers both; curtailment, lost load and the two aggregates
# have no source and are read as the tab asks for them.
DISPATCH_SOURCES = ("lopf", "ac_pf")
# The per-snapshot parts the tab counts as "solved" (Dispatch.tsx hasResults).
_DISPATCH_SOLVED = (
    "generators",
    "storage",
    "storage_dispatch",
    "store_dispatch",
    "store_energy",
    "loads",
)


def _parts(reads: dict) -> dict:
    """A part whose route answered 204 is null, as the tab reads a 204."""
    return {k: None if isinstance(v, Response) else v for k, v in reads.items()}


def dispatch_view(source="lopf", window_from=None, window_to=None) -> dict:
    """Dispatch renders eleven `/results/*` payloads: the per-snapshot series
    for one source and window, curtailment and lost load for the window, and
    the cost breakdown and economics by carrier. All are read under one guard,
    so they come from one solve. With none of the series the tab counts as
    solved, the view answers 204, as the tab then shows "not solved"."""
    from harness.durable import network_guard
    from routers import results

    _offered(source, DISPATCH_SOURCES)
    _window(window_from, window_to)
    win = (window_from, window_to)
    with network_guard():
        if source == "ac_pf" and not isinstance(
            results._state.get("ac_pf_results"), dict
        ):
            # No AC power flow on record: the old routes fall back to the live
            # LP network, which must never be bound under an ac_pf label.
            raise HTTPException(
                422,
                {
                    "error_kind": "source_not_available",
                    "message": "The AC power flow has not run yet. Run it, or show the LP dispatch.",
                },
            )
        reads = {
            "cost_breakdown": results.get_cost_breakdown(),
            "generators": results.get_generator_results(source, *win),
            "curtailment": results.get_curtailment(*win),
            "storage": results.get_storage_results(source, *win),
            "storage_dispatch": results.get_storage_dispatch_results(source, *win),
            "store_dispatch": results.get_store_dispatch_results(source, *win),
            "store_energy": results.get_store_energy_results(source, *win),
            "loads": results.get_load_results(source, *win),
            "links": results.get_link_results(source, *win),
            "lost_load": results.get_lost_load(*win),
            "economics_by_carrier": results.get_economics_by_carrier(),
        }
        parts = _parts(reads)
        if all(parts[k] is None for k in _DISPATCH_SOLVED):
            return _unavailable(reads["generators"])
        return _bound(
            "dispatch",
            parts,
            # Each part a chat read (get_results <kind>) can name, so a read of
            # one part claims only it.
            **{f"{k}_sha256": _sha256(v) for k, v in parts.items()},
            source=source,
            window_from=window_from,
            window_to=window_to,
        )


def overview_view() -> dict:
    """The multi-period Overview renders the whole-horizon `/results/*`
    payloads its route defaults give (LP dispatch, no window): generators,
    storage dispatch, loads, curtailment, lost load and the cost breakdown,
    read under one guard. With none of generators, loads and the cost
    breakdown the view answers 204, as the tab then shows "not solved"."""
    from harness.durable import network_guard
    from routers import results

    with network_guard():
        reads = {
            "generators": results.get_generator_results("lopf", None, None),
            "storage_dispatch": results.get_storage_dispatch_results(
                "lopf", None, None
            ),
            "loads": results.get_load_results("lopf", None, None),
            "curtailment": results.get_curtailment(None, None),
            "lost_load": results.get_lost_load(None, None),
            "cost_breakdown": results.get_cost_breakdown(),
        }
        parts = _parts(reads)
        if all(parts[k] is None for k in ("generators", "loads", "cost_breakdown")):
            return _unavailable(reads["generators"])
        # Each part a chat read (get_results <kind>) can name (AA 33).
        return _bound(
            "overview", parts, **{f"{k}_sha256": _sha256(v) for k, v in parts.items()}
        )


# ── Summary, Lost load and FMEA (A5.2 S6a) ───────────────────────────────────


def _run_digest():
    """The run a results read serves, as one comparable value: which run (live,
    study, a stale run's copy), its network object and its input fingerprint.
    None: nothing solved."""
    from services import workflow_tools
    from services.pypsa_service import PyPSAService

    from routers import results

    run = results._results_run()
    if run is None:
        return None
    ctx = PyPSAService.get_active_context()
    return (
        run.source,
        id(run.network),
        workflow_tools._network_input_fingerprint(run.context(ctx)),
    )


# One literal detail per tab (the tool-error-kind manifest reads literals).
_RUN_CHANGED = {
    "summary": {
        "error_kind": "summary_run_changed",
        "message": "The results changed while the Summary was read. Read it again.",
    },
    "lostload": {
        "error_kind": "lostload_run_changed",
        "message": "The results changed while Lost load was read. Read it again.",
    },
    "fmea": {
        "error_kind": "fmea_run_changed",
        "message": "The results or the FMEA worksheet changed while FMEA was read. Read it again.",
    },
    "economics": {
        "error_kind": "economics_run_changed",
        "message": "The results changed while Economics was read. Read it again.",
    },
    "products": {
        "error_kind": "products_run_changed",
        "message": "The results changed while Products was read. Read it again.",
    },
    "island": {
        "error_kind": "island_run_changed",
        "message": "The campus or island study changed while Island was read. Read it again.",
    },
    "grid_forming": {
        "error_kind": "grid_forming_run_changed",
        "message": "The campus study or its grid-forming settings changed while Grid-forming was read. Read it again.",
    },
    "electrical_design": {
        "error_kind": "electrical_design_run_changed",
        "message": "The campus study changed while Electrical design was read. Read it again.",
    },
}


def _same_run(tab: str, before, after) -> None:
    """GK B (97): the parts were read from one run, or nothing is served. The
    guard keeps a live solve out, but a study's held run or a kept run's copy
    can move under it; a view never binds two runs' rows as one."""
    if after != before:
        raise HTTPException(409, _RUN_CHANGED[tab])


def _read_part(read):
    """(payload, state) of one part: "shown" with the route's payload, "not_run"
    when its route answered 204, "unreadable" when its source raised. An
    unreadable part never reads as "not run" (GK B (91))."""
    try:
        out = read()
    except Exception:  # noqa: BLE001 — the part says it could not be read
        logger.exception("displayed part could not be read")
        return None, "unreadable"
    if isinstance(out, Response):
        return None, "not_run"
    return out, "shown"


# The Summary tab's parts are `harness.displayed_adapters.SUMMARY_PARTS`; the
# test pins `summary_view`'s reads to them, in order.
# With none of these the tab shows "No results yet".
_SUMMARY_SOLVED = ("statistics", "cost_breakdown", "emissions")


def summary_view() -> dict:
    """The Summary renders six `/results/*` payloads at their route defaults:
    the statistics (key capacities), the cost breakdown, the LP emissions, the
    whole-horizon lost load, the reserve margin and the adequacy report. All
    are read under one guard from one run; each part's state (shown, not run,
    unreadable) is bound beside its hash. With none of the statistics, cost
    breakdown and emissions shown or unreadable the view answers 204, as the
    tab then shows "No results yet"."""
    from harness.durable import network_guard
    from routers import results

    # The statistics' own 204 answer is kept, so the view's 204 carries its
    # results state without a read outside the run check (GK B S4).
    statistics_answer: list = []

    def statistics():
        statistics_answer.append(results.get_statistics())
        return statistics_answer[-1]

    reads = {
        "statistics": statistics,
        "cost_breakdown": results.get_cost_breakdown,
        "emissions": lambda: results.get_emissions("lopf"),
        "lost_load": lambda: results.get_lost_load(None, None),
        "reserve_margin": results.get_reserve_margin,
        "adequacy": results.get_adequacy,
    }
    with network_guard():
        before = _run_digest()
        parts, states = {}, {}
        for part, read in reads.items():
            parts[part], states[part] = _read_part(read)
        _same_run("summary", before, _run_digest())
        if all(states[k] == "not_run" for k in _SUMMARY_SOLVED):
            return _unavailable(statistics_answer[-1])
        return _bound(
            "summary",
            parts,
            **{f"{k}_sha256": _sha256(v) for k, v in parts.items()},
            **{f"{k}_state": s for k, s in states.items()},
        )


def _in_axis(window_from, window_to) -> None:
    """GK B S2: a window names snapshots the solved run has; one past its end
    is refused, never served clipped or empty."""
    from routers import results

    run = results._results_run()
    if run is None:
        return
    size = len(run.network.snapshots)
    if any(i is not None and i >= size for i in (window_from, window_to)):
        raise HTTPException(
            422,
            {
                "error_kind": "window_out_of_range",
                "message": f"the window must lie inside the {size} solved snapshots",
            },
        )


def lostload_view(window_from=None, window_to=None) -> dict:
    """Lost load renders `/results/lost_load` over one window and, for its
    empty-table words, the whole-horizon `/results/adequacy` report, read under
    one guard from one run. The adequacy part's state is bound, so a report
    that could not be read never reads as "no target set". A lost-load 204
    answers 204, as the tab then shows nothing solved."""
    from harness.durable import network_guard
    from routers import results

    _window(window_from, window_to)
    with network_guard():
        before = _run_digest()
        # Checked against the run the digest names (GK B S4).
        _in_axis(window_from, window_to)
        lost_load = results.get_lost_load(window_from, window_to)
        adequacy, adequacy_state = _read_part(results.get_adequacy)
        _same_run("lostload", before, _run_digest())
        if isinstance(lost_load, Response):
            return _unavailable(lost_load)
        parts = {"lost_load": lost_load, "adequacy": adequacy}
        return _bound(
            "lostload",
            parts,
            lost_load_sha256=_sha256(lost_load),
            adequacy_sha256=_sha256(adequacy),
            adequacy_state=adequacy_state,
            window_from=window_from,
            window_to=window_to,
        )


def _worksheet():
    """The open project's FMEA worksheet as `/adequacy/<name>/worksheet` serves
    it, or None for a network with no project directory."""
    from services.adequacy.worksheet import load_worksheet
    from services.network_lengths import active_project_dir

    directory = active_project_dir()
    return None if directory is None else load_worksheet(directory)


def fmea_view() -> dict:
    """FMEA renders `/results/fmea_modes` merged in the browser with the
    project's worksheet (its manual rows and its mitigability overlays), so
    both are bound (GK B S3): a worksheet edit after display moves the binding.
    The worksheet is re-read after the modes, so the two are one state. A
    modes 204 leaves that part null, as the tab still shows manual rows."""
    from harness.durable import network_guard
    from routers import results

    with network_guard():
        before = (_run_digest(), _worksheet())
        modes = results.get_fmea_modes()
        worksheet = _worksheet()
        _same_run("fmea", before, (_run_digest(), worksheet))
        parts = {
            "fmea_modes": None if isinstance(modes, Response) else modes,
            "worksheet": worksheet,
        }
        return _bound(
            "fmea",
            parts,
            fmea_modes_sha256=_sha256(parts["fmea_modes"]),
            worksheet_sha256=_sha256(worksheet),
        )


# ── Economics and Products (A5.2 S6b) ────────────────────────────────────────


def _answered(read, answers: list):
    """`read`, keeping each 204 answer it gives in `answers`, so a view's 204
    carries the results state of a read inside the run check (GK B S4)."""

    def kept():
        out = read()
        if isinstance(out, Response):
            answers.append(out)
        return out

    return kept


def _parts_bound(
    tab: str, reads: dict, states_of=None, digest=None, extra=None, gate=True
) -> dict:
    """Read every part under one guard from one run (409 `<tab>_run_changed`),
    bind each part's hash and state, and answer 204 only when every part is
    "not_run" (GK B E1; never when one is unreadable: GK B S1). The 204 carries
    the first part's 204 answer, so its results state.

    `digest` names the run the parts are read from (default: the results run);
    `extra(parts)` adds binding values read inside the same guard; `gate=False`
    serves the states even when every part is not run (S6c Grid-forming); a
    tuple of part names answers 204 when those parts are all not run, whatever
    the others are (S6d Electrical design: nothing renders without them)."""
    from harness.durable import network_guard

    digest = digest or _run_digest
    answers: list = []
    with network_guard():
        before = digest()
        parts, states = {}, {}
        for part, read in reads.items():
            parts[part], states[part] = _read_part(_answered(read, answers))
        if states_of is not None:
            states_of(parts, states)
        bound_extra = extra(parts) if extra is not None else {}
        _same_run(tab, before, digest())
        gated = states if gate is True else {k: states[k] for k in gate or ()}
        if gated and all(state == "not_run" for state in gated.values()):
            # A part whose route answers 204 gives the 204 its results state;
            # a view whose parts answer "not run" in their payload has none.
            if answers:
                return _unavailable(answers[0])
            return {"status": "unavailable", "results_state": None}
        return _bound(
            tab,
            parts,
            **{f"{k}_sha256": _sha256(v) for k, v in parts.items()},
            **{f"{k}_state": s for k, s in states.items()},
            **bound_extra,
        )


# The parts each tab renders (harness.displayed_adapters.ECONOMICS_PARTS,
# PRODUCTS_PARTS; the test pins the reads to them, in order).
def economics_view() -> dict:
    """Economics renders `/results/asset_economics` (the KPIs, charts and the
    per-asset table) and, under it, `/results/lcoh` (the electrolysers' LCOH
    section), both at their route defaults. Each part's state is bound; an
    LCOH that could not be read never reads as "no electrolysers". 204 only
    when both parts are not run (GK B E1): an LCOH shown beside asset
    economics not run is served with its states."""
    from routers import results

    return _parts_bound(
        "economics",
        {"asset_economics": results.get_asset_economics, "lcoh": results.get_lcoh},
    )


# `results.get_process_view`'s own no-data answer (nothing solved), exactly.
_PROCESS_VIEW_NOT_RUN = {"available": False, "products": [], "process_units": []}


def _process_view_not_run(parts, states) -> None:
    """`/results/process_view` answers exactly `_PROCESS_VIEW_NOT_RUN` (not
    204) when nothing is solved: the same state as a 204, so the part reads
    "not_run". Any other payload is kept as served; a raise is "unreadable"
    (GK B E2).

    Every part reads one `_results_run()`, so a process view not run beside a
    cost that is shown means the parts disagree on the run: nothing is served
    (409, as a run moved), never a bound cost the tab reads as "not solved"
    (GK B (110) ask 3). A cost that could not be read keeps its state."""
    if parts["process_view"] == _PROCESS_VIEW_NOT_RUN:
        parts["process_view"], states["process_view"] = None, "not_run"
        if any(states[k] == "shown" for k in ("lcoh", "lcoa")):
            raise HTTPException(409, _RUN_CHANGED["products"])


def products_view() -> dict:
    """Products renders `/results/process_view` (what is made, the units'
    running share), `/results/lcoh` (the hydrogen cost) and `/results/lcoa`
    (the cost of ammonia), all at their route defaults. Each part's state is
    bound, so a cost that could not be read never reads as "none made". 204
    only when all three are not run."""
    from routers import product_cost, results

    return _parts_bound(
        "products",
        {
            "process_view": results.get_process_view,
            "lcoh": results.get_lcoh,
            "lcoa": product_cost.get_lcoa,
        },
        states_of=_process_view_not_run,
    )


# ── Island and Grid-forming (A5.2 S6c) ─────────────────────────────────────
# These tabs read the open hub project's campus files (the campus study, the
# island study, the grid-forming search), not the results run: each part is
# the service its `/campus-electrical/{name}/island*` route returns, called as
# the route calls it. Their routes never answer 204: a part not run is its
# payload's own "nothing yet" answer, kept and bound (the sections render its
# words), with its state "not_run".


def _campus_project():
    """The open project, resolved through its ACL; a project that is not a hub
    is refused exactly as `/island` refuses it (GK B S6)."""
    from services import campus_electrical_service as ce

    from routers import results

    _project_id, project = results._open_project_read(
        None, "Open the project and ask again."
    )
    ce.require_capacity_expansion(project)
    return project


def _campus_freshness(project) -> str:
    """The Out of date pill the Island tab wears: the campus state's `stale`,
    as "stale" / "current", or "unreadable" when the state cannot be read
    (the tab then wears no pill)."""
    from services import campus_electrical_service as ce

    try:
        return "stale" if ce.get_state(project)["stale"] else "current"
    except Exception:  # noqa: BLE001 — the binding says it could not be read
        logger.exception("campus state could not be read")
        return "unreadable"


def _campus_files(project) -> list:
    """The files the campus parts read (GK B (111) ask 1, (112) E2):

    - the island study (`ce.get_island`): the island sidecar and the last
      study's JSON;
    - the cuts (`cic.get_cuts`): the sidecar, the cuts state file and the
      run's frequency-cut table;
    - the island report (`cir.island_report`): `ce.get_island`'s files and the
      run's static and frequency tables and summaries;
    - the grid-forming settings (`cit.get_settings`): the run's recommendation
      and frequency events, the last apply's record and the solver settings;
    - the control strategy (`cst.proposal`): the run's grid-strength table
      and manifest, the project's grid-code setting and its published
      grid-code profiles (GK B (112) ask 2);
    - the campus state (`ce.get_state`, S6d): the campus folder's own files
      (campus file, draft notes, settings, grid-code setting, the project's
      library), every run output, the least-cost (MILP) run's outputs, the
      background harmonics and contingency-list folders, the network and
      study solve the freshness pins hash, the template marker files (and
      the base's marker a sensitivity case reads), the
      grid-readiness limits, the shipped library when the project keeps none,
      the shipped grid codes and the network the run's manifest names;
    - the equipment schedule (`equipment_schedule.for_project`, S6d): run
      outputs, the library and the freshness inputs above.

    Every run output is a file directly under its run folder, and every
    profile one under the grid-codes folder, so those folders are listed
    rather than each part's file names."""
    from services import campus_electrical_service as ce
    from services import campus_island_cuts as cic
    from services import campus_island_tuning as cit
    from services import grid_code_setting, project_registry, study_solve
    from services import template_marker

    folder = project_registry.project_dir(project)
    campus = ce.campus_dir(project)
    return [
        *ce._island_paths(project),
        cic._cuts_path(project),
        cit._applied_path(project),
        folder / "solver_config.json",
        grid_code_setting._dir(project) / grid_code_setting.GRID_CODE_FILE,
        folder / ce.NETWORK_FILE,
        folder / study_solve.FILE,
        folder / study_solve.STAMP_FILE,
        folder / template_marker.MARKER_FILE,
        *_marker_source(folder),
        folder / template_marker.CASE_FILE,
        folder / "metadata.json",
        folder / "grid_readiness_limits.json",
        ce.effective_library(campus),
        *_shipped_grid_codes(),
        *(
            _manifest_network(campus / "run" / ce.cs.CAMPUS_MANIFEST)
            if ce.cs is not None
            else []
        ),
        *_listed(campus),
        *_listed(campus / "run"),
        *_listed(campus / "run_milp"),
        *_listed(campus / "background"),
        *_listed(campus / "contingency_list"),
        *_listed(ce.grid_codes_dir(project)),
    ]


def _shipped_grid_codes() -> list:
    """The shipped grid-code profiles the campus state reads; none where the
    campus engine is not installed (the frozen app ships without it, and the
    campus parts then refuse on their own)."""
    try:
        from gridspine.templates import grid_codes
    except ImportError:
        return []
    return [grid_codes._DEFAULT]


def _marker_source(folder) -> list:
    """The template marker the project reads (its base's for a sensitivity
    case: `_stale`'s layout pin reads it): none when there is none or it
    cannot be resolved, which the marker files bound beside it then show."""
    from services import template_marker

    try:
        source = template_marker.source_path(folder)
    except Exception:  # noqa: BLE001 — the project's own marker files are bound
        logger.exception("template marker source could not be resolved")
        return []
    return [source] if source is not None else []


def _manifest_network(manifest) -> list:
    """The network the campus run's manifest names (the freshness hashes it):
    none when the manifest is absent or names none; the manifest's own bytes
    are bound too, so a manifest that cannot be read names nothing here."""
    from pathlib import Path

    try:
        named = json.loads(manifest.read_text()).get("network_path")
    except (OSError, ValueError, AttributeError):
        return []
    return [Path(named)] if isinstance(named, str) and named else []


def _listed(folder) -> list:
    """The files directly in `folder`: none when it is absent, not a folder or
    removed while listed; the folder itself when it cannot be listed, which
    the digest then stamps "unreadable" (a folder cannot be read as bytes)."""
    try:
        return sorted(p for p in folder.iterdir() if p.is_file())
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError:
        logger.exception("campus folder could not be listed: %s", folder.name)
        return [folder]


def _campus_digest(project):
    """The campus run these tabs read, as one comparable value (GK B S2): the
    open project, the campus freshness and each file the parts read
    (`_campus_files`), by a sha256 of its bytes (None when absent, "unreadable" when it
    cannot be read)."""
    from services.pypsa_service import PyPSAService

    def content(path):
        # Absent (or removed while read) is None, so a removal during the
        # read moves the digest (409); a file that cannot be read is
        # "unreadable", which the part reading it reports, never a 500.
        try:
            return hashlib.sha256(path.read_bytes()).hexdigest()
        except FileNotFoundError:
            return None
        except OSError:
            logger.exception("campus file could not be read: %s", path.name)
            return "unreadable"

    return (
        str(PyPSAService.get_active_context().project_uuid or ""),
        _campus_freshness(project),
        tuple((str(path), content(path)) for path in _campus_files(project)),
    )


def _island_report_shown(report) -> bool:
    """Whether the island report shows a result: a table outside `inputs` (the
    island data the project carries, which a template ships, is not one). The
    case table is `tests/fixtures/aa06_island_report_cases.json` (GK B S5)."""
    tables = report.get("tables") if isinstance(report, dict) else None
    return any(
        not isinstance(t, dict) or t.get("group") != "inputs" for t in tables or []
    )


# Each island part's own test of "something to show"; a payload that fails it
# is that part's "not run" answer.
_ISLAND_SHOWN = {
    "study": lambda p: bool(p.get("study")),
    "report": _island_report_shown,
    "cuts": lambda p: any(p.get(k) for k in ("proposed", "applied", "trials")),
}
# Grid-forming: the search's and the proposal's own `state`.
_GRID_FORMING_SHOWN = {
    "gfm": lambda p: p.get("state") != "not_run",
    "control_strategy": lambda p: p.get("state") != "not_run",
}


def _payload_states(shown_of):
    def states_of(parts, states) -> None:
        for part, shown in shown_of.items():
            if states[part] == "shown" and not shown(parts[part]):
                states[part] = "not_run"

    return states_of


def island_view() -> dict:
    """Island renders the island study (`/island`: its date), the island
    report (`/island/report`) and the cuts (`/island/cuts`), and wears the
    campus run's Out of date pill. Each part's state is bound, and the study's
    date and the campus freshness. 204 only when every part is not run (the tab
    then shows its gate, which reads no result)."""
    from services import campus_electrical_service as ce
    from services import campus_island_cuts as cic
    from services import campus_island_report as cir

    project = _campus_project()

    def extra(parts):
        study = parts["study"]
        return {
            "study_at": study.get("study_at") if isinstance(study, dict) else None,
            "freshness": _campus_freshness(project),
        }

    return _parts_bound(
        "island",
        {
            "study": lambda: ce.get_island(project),
            "report": lambda: cir.island_report(project),
            "cuts": lambda: cic.get_cuts(project),
        },
        states_of=_payload_states(_ISLAND_SHOWN),
        digest=lambda: _campus_digest(project),
        extra=extra,
    )


def grid_forming_view() -> dict:
    """Grid-forming renders the grid-forming settings (`/island/gfm-settings`)
    and the control strategy (`/island/control-strategy`). Each part's state
    is bound. Never 204: with nothing run the sections still render their
    payloads' own words and actions, so those are served and bound."""
    from services import campus_island_tuning as cit
    from services import control_strategy as cst

    project = _campus_project()
    return _parts_bound(
        "grid_forming",
        {
            "gfm": lambda: cit.get_settings(project),
            "control_strategy": lambda: cst.proposal(project),
        },
        states_of=_payload_states(_GRID_FORMING_SHOWN),
        digest=lambda: _campus_digest(project),
        gate=False,
    )


# ── Electrical design (A5.2 S6d) ────────────────────────────────────────────
# The Grid study's Electrical design tab renders the campus state
# (`/campus-electrical/{name}`: investment, transformers, compensation, short
# circuit, critical hours and its banners) and, under the short circuit, the
# switchgear rows of the equipment schedule (`/equipment-schedule`). Both are
# the open hub project's campus files, so the view guards with the campus
# digest, as Island does.

# `equipment_schedule.for_project`'s own answer when no DC Grid study has run,
# exactly (the case table is tests/fixtures/aa06_equipment_schedule_cases.json).
_SCHEDULE_NOT_RUN = {
    "rows": [],
    "assumptions": [],
    "missing": ["no DC Grid study has run: run it in Campus electrical"],
    "stale": False,
}
_ELECTRICAL_DESIGN_SHOWN = {
    "state": lambda p: bool(p.get("results")),
    "equipment_schedule": lambda p: p != _SCHEDULE_NOT_RUN,
}


def electrical_design_view() -> dict:
    """Electrical design renders the campus state and the equipment
    schedule's switchgear rows. Each part's state is bound. 204 only when the
    campus state is not run (the tab then shows its gate, under which the
    schedule is not rendered), whatever the schedule says; a state that
    cannot be read is served with its states, never 204."""
    from services import campus_electrical_service as ce
    from services import equipment_schedule

    project = _campus_project()
    return _parts_bound(
        "electrical_design",
        {
            "state": lambda: ce.get_state(project),
            "equipment_schedule": lambda: equipment_schedule.for_project(project),
        },
        states_of=_payload_states(_ELECTRICAL_DESIGN_SHOWN),
        digest=lambda: _campus_digest(project),
        gate=("state",),
    )


VIEWS = {
    "summary": summary_view,
    "lostload": lostload_view,
    "fmea": fmea_view,
    "economics": economics_view,
    "products": products_view,
    "island": island_view,
    "grid_forming": grid_forming_view,
    "electrical_design": electrical_design_view,
    "dispatch": dispatch_view,
    "overview": overview_view,
    "prices": prices_view,
    "capex": capex_view,
    "storage": storage_view,
    "emissions": emissions_view,
    "grid_risk": grid_risk_view,
    "flows": flows_view,
    "loadshape": loadshape_view,
    "curtailment": curtailment_view,
}


def _serve(view, actor: User, **params):
    from routers.results import _open_project_read, _result_actor
    from services.pypsa_service import PyPSAService

    with _result_actor(actor):
        # The open project's data only for a reader the project ACL admits
        # (404 `not_authorized`), as the load-flow and grid-risk views do.
        if PyPSAService.get_active_context().project_uuid:
            _open_project_read(None, "Open the project and ask again.")
        out = view(**params)
    if out["status"] != "ok":
        headers = (
            {"X-Results-State": out["results_state"]} if out["results_state"] else None
        )
        return Response(status_code=204, headers=headers)
    return out


@router.get("/emissions")
def get_displayed_emissions(actor: User = Depends(require_user)):
    """The Emissions tab's payload and its source binding."""
    return _serve(emissions_view, actor)


@router.get("/grid_risk")
def get_displayed_grid_risk(actor: User = Depends(require_user)):
    """The Grid risk to production tab's payload and its source binding."""
    return _serve(grid_risk_view, actor)


_INDEX = {"ge": 0}
_SOURCE = Query(None, description="Refused: these views serve the solved network only.")


def _no_source(source) -> None:
    """A `?source=` is refused, never ignored: the binding has no source key, so
    serving the solved view under it would bind data the caller did not ask for."""
    if source is not None:
        raise HTTPException(
            422,
            {
                "error_kind": "source_not_offered",
                "message": "this view has no source choice; it serves the solved network",
            },
        )


@router.get("/flows")
def get_displayed_flows(
    period: int | None = Query(
        None, ge=0, description="Investment period (default: the first)."
    ),
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Energy flow tab's payload and its source binding."""
    _no_source(source)
    return _serve(flows_view, actor, period=period, window_from=from_, window_to=to_)


@router.get("/loadshape")
def get_displayed_loadshape(
    period: int | None = Query(
        None, ge=0, description="Investment period (default: the first)."
    ),
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    week: int | None = Query(None, **_INDEX),
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Load shape tab's payload and its source binding."""
    _no_source(source)
    return _serve(
        loadshape_view,
        actor,
        period=period,
        window_from=from_,
        window_to=to_,
        week=week,
    )


@router.get("/curtailment")
def get_displayed_curtailment(
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Curtailment tab's payloads (curtailment and generators) and their one binding."""
    _no_source(source)
    return _serve(curtailment_view, actor, window_from=from_, window_to=to_)


_OFFERED_SOURCE = Query(
    None, description="The tab's one source, the LP solve (default: it)."
)


@router.get("/prices")
def get_displayed_prices(
    source: str | None = _OFFERED_SOURCE,
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    threshold: float = Query(2000.0, allow_inf_nan=False),
    limit: int = Query(200, **_INDEX),
    actor: User = Depends(require_user),
):
    """The Prices tab's payloads (prices and price drivers) and their one binding."""
    return _serve(
        prices_view,
        actor,
        source="lopf" if source is None else source,
        window_from=from_,
        window_to=to_,
        threshold=threshold,
        limit=limit,
    )


@router.get("/capex")
def get_displayed_capex(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Capacity expansion tab's payloads (cost breakdown and economics by carrier) and their one binding."""
    _no_source(source)
    return _serve(capex_view, actor)


@router.get("/storage")
def get_displayed_storage(
    source: str | None = _OFFERED_SOURCE,
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    actor: User = Depends(require_user),
):
    """The Storage cycling tab's payload and its source binding."""
    return _serve(
        storage_view,
        actor,
        source="lopf" if source is None else source,
        window_from=from_,
        window_to=to_,
    )


@router.get("/dispatch")
def get_displayed_dispatch(
    source: str | None = Query(
        None, description="The result source, lopf or ac_pf (default: lopf)."
    ),
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    actor: User = Depends(require_user),
):
    """The Dispatch tab's payloads (eleven parts) and their one binding."""
    return _serve(
        dispatch_view,
        actor,
        source="lopf" if source is None else source,
        window_from=from_,
        window_to=to_,
    )


@router.get("/overview")
def get_displayed_overview(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The multi-period Overview tab's payloads (six parts) and their one binding."""
    _no_source(source)
    return _serve(overview_view, actor)


@router.get("/summary")
def get_displayed_summary(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Summary tab's six parts, each with its state, and their one binding."""
    _no_source(source)
    return _serve(summary_view, actor)


@router.get("/lostload")
def get_displayed_lostload(
    source: str | None = _SOURCE,
    from_: int | None = Query(None, alias="from", **_INDEX),
    to_: int | None = Query(None, alias="to", **_INDEX),
    actor: User = Depends(require_user),
):
    """The Lost load tab's window and the adequacy report, and their one binding."""
    _no_source(source)
    return _serve(lostload_view, actor, window_from=from_, window_to=to_)


@router.get("/fmea")
def get_displayed_fmea(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The FMEA tab's computed modes and the project worksheet, and their one binding."""
    _no_source(source)
    return _serve(fmea_view, actor)


@router.get("/economics")
def get_displayed_economics(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Economics tab's asset economics and LCOH, each with its state, and their one binding."""
    _no_source(source)
    return _serve(economics_view, actor)


@router.get("/products")
def get_displayed_products(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Products tab's process view, LCOH and LCOA, each with its state, and their one binding."""
    _no_source(source)
    return _serve(products_view, actor)


@router.get("/island")
def get_displayed_island(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Island tab's island study, report and cuts, each with its state, the study's date and the campus
    freshness, and their one binding."""
    _no_source(source)
    return _serve(island_view, actor)


@router.get("/grid_forming")
def get_displayed_grid_forming(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Grid-forming tab's settings and control strategy, each with its state, and their one binding."""
    _no_source(source)
    return _serve(grid_forming_view, actor)


@router.get("/electrical_design")
def get_displayed_electrical_design(
    source: str | None = _SOURCE,
    actor: User = Depends(require_user),
):
    """The Electrical design tab's campus state and equipment schedule, each with its state, and their one binding."""
    _no_source(source)
    return _serve(electrical_design_view, actor)
