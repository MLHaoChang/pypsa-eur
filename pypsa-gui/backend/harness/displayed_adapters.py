"""Displayed-data adapters (assistant-assurance 06, A5.2).

A results tab can prove the data it displayed only through an adapter here.
Each adapter names how the server reads the tab's default view at issue time,
how it reads the same view again from a browser's source binding at ACK time,
the exact keys that binding carries, and which chat read names the same facts
(so a turn says "showing" only when the shown data is the data it read).

A tab with no adapter ACKs as `browser_mounted_view`: the tab mounted, not
which numbers it rendered. `result_views.ResultView.verification` must say
`displayed_data` exactly for the tabs listed here; `check_registry` is the
guard.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any
from collections.abc import Callable, Mapping


@dataclass(frozen=True)
class DisplayedAdapter:
    """How one results tab proves the data it displayed."""

    # The view as the browser fetches it: {"status", "binding", ...}. With no
    # arguments the tab's default; a windowed view takes the navigation's own
    # view arguments (AA 33, `navigation.VIEW_PARAMS`).
    current: Callable[..., dict]
    # The same view again, read from the binding the browser echoed.
    reread: Callable[[dict], dict]
    # The exact keys of the v2 `source_binding` this tab renders.
    binding_keys: frozenset[str]
    # The chat read that names the same facts, and the facts compared.
    read_tool: str
    ref_keys: tuple[str, ...]
    read_ref: Callable[[Any], dict | None]
    # Binding keys holding the int index the view was called with, or null for
    # the route's default (S3). A window must not start after it ends.
    index_keys: frozenset[str] = frozenset()
    # S3b: binding keys holding a finite number (a price threshold), or a
    # string or null (the reason a solve's prices are withheld).
    number_keys: frozenset[str] = frozenset()
    nullable_keys: frozenset[str] = frozenset()
    # The sources the tab offers; a binding with any other is refused.
    sources: frozenset[str] | None = None
    # The get_results kinds whose read can name this tab's facts; a read of
    # another kind never replaces this tab's ref (when the call is known).
    read_kinds: frozenset[str] = frozenset()
    # The binding key naming why the shown figures are withheld: when set, the
    # words say "unavailable: <reason>", never "showing".
    withheld_key: str | None = None
    # S3b-2: a read whose ref depends on its get_results kind, called with
    # (result, kind) in place of `read_ref` (Dispatch: its series look alike).
    kind_read_ref: Callable[[Any, str | None], dict | None] | None = None
    # AA 33: when the read is a bounded summary of the payload shown, what a
    # match lets the words claim: the tab shows the payload the summary was cut
    # from, never that every number shown was read.
    read_scope: str | None = None


# ── Load flow (live-voice 07, LC-03) ────────────────────────────────────────


def _loadflow_current():
    from services.loadflow_summary import get_loadflow_view

    return get_loadflow_view()


def _loadflow_reread(binding):
    from services.loadflow_summary import get_loadflow_view

    return get_loadflow_view(
        binding["source"], binding["window_from"], binding["window_to"]
    )


_LOADFLOW_REF = ("source", "window_from", "window_to")


def _loadflow_read_ref(result):
    if isinstance(result, dict) and result.get("status") == "ok":
        ref = result.get("ui_reference") or {}
        return {k: ref.get(k) for k in _LOADFLOW_REF}
    return None


ADAPTERS: Mapping[str, DisplayedAdapter] = MappingProxyType(
    {
        "loadflow": DisplayedAdapter(
            current=_loadflow_current,
            reread=_loadflow_reread,
            binding_keys=frozenset(
                {
                    "version",
                    "project_id",
                    "project_name",
                    "scope",
                    "source",
                    "input_sha256",
                    "data_sha256",
                    "window_from",
                    "window_to",
                }
            ),
            read_tool="get_loadflow_summary",
            ref_keys=_LOADFLOW_REF,
            read_ref=_loadflow_read_ref,
        ),
    }
)


# ── Single-payload tabs (A5.2 S2): routers/results_displayed.py ─────────────

_VIEW_BINDING = frozenset(
    {
        "version",
        "project_id",
        "project_name",
        "scope",
        "view",
        "input_sha256",
        "data_sha256",
    }
)


def _view(tab):
    def read(_binding=None):
        from routers import results_displayed

        return results_displayed.VIEWS[tab]()

    return read


# What services.chat_tools._with_freshness adds to a results read.
_FRESHNESS_KEYS = frozenset(
    {"inputs_changed_since_solve", "results_current", "freshness_note"}
)


def _payload_ref(is_payload, key="data_sha256", drop=frozenset()):
    """A chat read of the same payload: its hash in the view's encoding, so the
    words say "showing" only when the tab shows exactly what the turn read.
    `drop` names keys the read adds to the route's payload (S6c: `job`)."""

    def ref(result):
        if not is_payload(result):
            return None
        import hashlib

        from routers.results_displayed import canonical

        # get_results adds the LC-12 freshness words to the route's payload.
        payload = {
            k: v
            for k, v in result.items()
            if k not in _FRESHNESS_KEYS and k not in drop
        }
        return {key: hashlib.sha256(canonical(payload).encode()).hexdigest()}

    return ref


def _keys(result):
    """A read's own keys, without the freshness words get_results adds."""
    return set(result) - _FRESHNESS_KEYS


def _is_emissions(result):
    return isinstance(result, dict) and {"total_tCO2", "by_carrier"} <= set(result)


def _is_grid_risk(result):
    return (
        isinstance(result, dict)
        and result.get("available") is True
        and "omitted" in result
        and "project_id" in result
    )


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "emissions": DisplayedAdapter(
            current=_view("emissions"),
            reread=_view("emissions"),
            binding_keys=_VIEW_BINDING,
            read_tool="get_results",
            ref_keys=("data_sha256",),
            read_ref=_payload_ref(_is_emissions),
            read_kinds=frozenset({"emissions"}),
        ),
        "grid_risk": DisplayedAdapter(
            current=_view("grid_risk"),
            reread=_view("grid_risk"),
            binding_keys=_VIEW_BINDING,
            read_tool="get_grid_risk_production",
            ref_keys=("data_sha256",),
            read_ref=_payload_ref(_is_grid_risk),
        ),
    }
)


# ── Windowed and multi-payload tabs (A5.2 S3a) ──────────────────────────────


def _params_view(tab, keys):
    """Issue time reads the view the navigation names (`args`; none: the tab's
    default, every index null); the ACK re-reads with exactly the indexes the
    binding recorded."""

    def read(binding=None, **args):
        from routers import results_displayed

        if binding is not None:
            args = {k: binding[k] for k in keys}
        return results_displayed.VIEWS[tab](**args)

    return read


def _no_read_ref(_result):
    """No read of this tool names the displayed payload by itself (a tab whose
    read is told apart by its get_results kind uses `kind_read_ref`)."""
    return None


def _summary_ref(tab):
    """AA 33: the Energy flow and Load shape reads are bounded summaries, but
    each names (`ui_reference.data_sha256`) the hash of the whole route payload
    it was cut from, in the view's encoding. A match means the tab shows the
    payload the turn's summary came from."""

    def ref(result):
        if not isinstance(result, dict) or result.get("status") != "ok":
            return None
        reference = result.get("ui_reference")
        if not isinstance(reference, dict) or reference.get("results_tab") != tab:
            return None
        digest = reference.get("data_sha256")
        return {"data_sha256": digest} if isinstance(digest, str) else None

    return ref


_SERIES = frozenset({"index", "periods", "columns", "data", "range"})


def _is_curtailment(result):
    """A plain per-snapshot series (curtailment's key set, nothing more: a
    prices payload carries more keys). Another plain series is told apart by
    its get_results kind (`read_kinds`); without the kind it hashes
    differently, so it can only make the words "opened"."""
    return (
        isinstance(result, dict)
        and {"index", "columns", "data"} <= _keys(result) <= _SERIES
    )


_WINDOW = ("window_from", "window_to")
_S3A = {
    "flows": (
        ("period", *_WINDOW),
        "get_energy_flows",
        ("data_sha256",),
        _summary_ref("flows"),
    ),
    "loadshape": (
        ("period", *_WINDOW, "week"),
        "get_load_shape",
        ("data_sha256",),
        _summary_ref("loadshape"),
    ),
    "curtailment": (
        _WINDOW,
        "get_results",
        ("read_sha256",),
        _payload_ref(_is_curtailment, "read_sha256"),
    ),
}

ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        **{
            tab: DisplayedAdapter(
                current=_params_view(tab, keys),
                reread=_params_view(tab, keys),
                binding_keys=_VIEW_BINDING
                | frozenset(keys)
                | frozenset(ref for ref in refs if ref != "data_sha256"),
                read_tool=read_tool,
                ref_keys=refs,
                read_ref=read_ref,
                index_keys=frozenset(keys),
            )
            for tab, (keys, read_tool, refs, read_ref) in _S3A.items()
        },
    }
)
SUMMARY_SCOPE = (
    "The tab shows the payload this turn's summary was cut from; the summary "
    "read only part of it, so not every number shown was read."
)

ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "curtailment": replace(
            ADAPTERS["curtailment"], read_kinds=frozenset({"curtailment"})
        ),
        "flows": replace(ADAPTERS["flows"], read_scope=SUMMARY_SCOPE),
        "loadshape": replace(ADAPTERS["loadshape"], read_scope=SUMMARY_SCOPE),
    }
)


# ── Prices, Capacity expansion and Storage cycling (A5.2 S3b-1) ─────────────


def _is_prices(result):
    """The prices payload, or its withheld answer on a MIP (`prices.withheld`)."""
    if not isinstance(result, dict):
        return False
    if _keys(result) == {"status", "reason"}:
        return result["status"] == "unavailable"
    return {"index", "columns", "data", "data_adjusted", "source"} <= _keys(result)


def _is_cost_breakdown(result):
    return isinstance(result, dict) and {"capex", "opex", "total"} <= _keys(result)


def _is_economics(result):
    return isinstance(result, dict) and {"available", "by_carrier"} <= _keys(
        result
    ) <= {"available", "by_carrier", "unavailable_reason"}


_CAPEX_PARTS = (
    (
        "cost_breakdown_sha256",
        _payload_ref(_is_cost_breakdown, "cost_breakdown_sha256"),
    ),
    (
        "economics_by_carrier_sha256",
        _payload_ref(_is_economics, "economics_by_carrier_sha256"),
    ),
)


def _capex_read_ref(result):
    """The hash of the one part a read names: it claims that part, not the other."""
    for _key, ref in _CAPEX_PARTS:
        out = ref(result)
        if out is not None:
            return out
    return None


def _kind_payload_ref(refs):
    """A get_results read's ref by its kind: `refs` maps each kind this tab
    renders to the binding key holding that payload's hash. A no-data answer,
    or a read whose kind is unknown or not rendered here, claims nothing."""

    def ref(result, kind):
        if kind not in refs or not isinstance(result, dict):
            return None
        if result.get("status") == "no_data":
            return None
        return _payload_ref(lambda _r: True, refs[kind])(result)

    return ref


_PRICE_KEYS = ("source", *_WINDOW, "threshold", "limit")
_STORAGE_KEYS = ("source", *_WINDOW)

ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "prices": DisplayedAdapter(
            current=_params_view("prices", _PRICE_KEYS),
            reread=_params_view("prices", _PRICE_KEYS),
            binding_keys=_VIEW_BINDING
            | frozenset(_PRICE_KEYS)
            | {"read_sha256", "price_limit"},
            read_tool="get_results",
            ref_keys=("read_sha256",),
            read_ref=_payload_ref(_is_prices, "read_sha256"),
            index_keys=frozenset({*_WINDOW, "limit"}),
            number_keys=frozenset({"threshold"}),
            nullable_keys=frozenset({"price_limit"}),
            sources=frozenset({"lopf"}),
            read_kinds=frozenset({"prices"}),
            withheld_key="price_limit",
        ),
        "capex": DisplayedAdapter(
            current=_params_view("capex", ()),
            reread=_params_view("capex", ()),
            binding_keys=_VIEW_BINDING | {key for key, _ in _CAPEX_PARTS},
            read_tool="get_results",
            ref_keys=tuple(key for key, _ in _CAPEX_PARTS),
            read_ref=_capex_read_ref,
            read_kinds=frozenset({"cost_breakdown", "economics_by_carrier"}),
        ),
        # The tab renders /results/storage_dispatch: only a get_results read
        # of that kind names its payload (AA 33). A "storage" read is the state
        # of charge, another payload, so it claims nothing here.
        "storage": DisplayedAdapter(
            current=_params_view("storage", _STORAGE_KEYS),
            reread=_params_view("storage", _STORAGE_KEYS),
            binding_keys=_VIEW_BINDING | frozenset(_STORAGE_KEYS),
            read_tool="get_results",
            ref_keys=("data_sha256",),
            read_ref=_no_read_ref,
            kind_read_ref=_kind_payload_ref({"storage_dispatch": "data_sha256"}),
            index_keys=frozenset(_WINDOW),
            sources=frozenset({"lopf"}),
            read_kinds=frozenset({"storage_dispatch"}),
        ),
    }
)


# ── Dispatch and the multi-period Overview (A5.2 S3b-2) ────────────────────

# Dispatch's parts, each the payload of the get_results kind of the same name.
DISPATCH_PARTS = (
    "cost_breakdown",
    "generators",
    "curtailment",
    "storage",
    "storage_dispatch",
    "store_dispatch",
    "store_energy",
    "loads",
    "links",
    "lost_load",
    "economics_by_carrier",
)
_DISPATCH_REFS = tuple(f"{part}_sha256" for part in DISPATCH_PARTS)
_DISPATCH_KEYS = ("source", *_WINDOW)


# The hash of the one part a get_results read names (by its kind: the series
# share one shape), so it claims that part and no other.
_dispatch_read_ref = _kind_payload_ref(
    {part: f"{part}_sha256" for part in DISPATCH_PARTS}
)

# The multi-period Overview's parts (routers/results_displayed.overview_view),
# each the whole-horizon LP payload of the get_results kind of the same name.
OVERVIEW_PARTS = (
    "generators",
    "storage_dispatch",
    "loads",
    "curtailment",
    "lost_load",
    "cost_breakdown",
)
_OVERVIEW_REFS = tuple(f"{part}_sha256" for part in OVERVIEW_PARTS)


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "dispatch": DisplayedAdapter(
            current=_params_view("dispatch", _DISPATCH_KEYS),
            reread=_params_view("dispatch", _DISPATCH_KEYS),
            binding_keys=_VIEW_BINDING
            | frozenset(_DISPATCH_KEYS)
            | set(_DISPATCH_REFS),
            read_tool="get_results",
            ref_keys=_DISPATCH_REFS,
            read_ref=_no_read_ref,
            kind_read_ref=_dispatch_read_ref,
            index_keys=frozenset(_WINDOW),
            sources=frozenset({"lopf", "ac_pf"}),
            read_kinds=frozenset(DISPATCH_PARTS),
        ),
        # Overview renders six whole-horizon payloads. get_vintage_results
        # (the build per vintage) is none of them; a get_results read of one
        # part's kind (default source, no window) names that part (AA 33).
        "overview": DisplayedAdapter(
            current=_params_view("overview", ()),
            reread=_params_view("overview", ()),
            binding_keys=_VIEW_BINDING | set(_OVERVIEW_REFS),
            read_tool="get_results",
            ref_keys=_OVERVIEW_REFS,
            read_ref=_no_read_ref,
            kind_read_ref=_kind_payload_ref(
                {part: f"{part}_sha256" for part in OVERVIEW_PARTS}
            ),
            read_kinds=frozenset(OVERVIEW_PARTS),
        ),
    }
)


# ── Summary, Lost load and FMEA (A5.2 S6a) ──────────────────────────────────

# The Summary's parts (routers/results_displayed.summary_view). Each binds its
# hash and its state (shown, not_run, unreadable: GK B S1).
SUMMARY_PARTS = (
    "statistics",
    "cost_breakdown",
    "emissions",
    "lost_load",
    "reserve_margin",
    "adequacy",
)
# The parts a get_results read of the same kind names; the reserve margin and
# the adequacy report have no get_results kind, so no read claims them.
SUMMARY_READ_PARTS = ("statistics", "cost_breakdown", "emissions", "lost_load")
_SUMMARY_REFS = tuple(f"{part}_sha256" for part in SUMMARY_READ_PARTS)
_SUMMARY_BINDING = (
    _VIEW_BINDING
    | {f"{part}_sha256" for part in SUMMARY_PARTS}
    | {f"{part}_state" for part in SUMMARY_PARTS}
)
# Lost load: the windowed series and the adequacy report its empty-table words read.
LOSTLOAD_PARTS = ("lost_load", "adequacy")
_LOSTLOAD_BINDING = (
    _VIEW_BINDING
    | frozenset(_WINDOW)
    | {"lost_load_sha256", "adequacy_sha256", "adequacy_state"}
)
# FMEA: the computed modes and the worksheet the browser merges them with.
FMEA_PARTS = ("fmea_modes", "worksheet")
_FMEA_BINDING = _VIEW_BINDING | {"fmea_modes_sha256", "worksheet_sha256"}
FMEA_SCOPE = (
    "The tab shows the computed failure modes this turn read, merged with the "
    "project's FMEA worksheet (manual rows and mitigability notes), which the "
    "read did not include."
)


def _is_fmea_modes(result):
    """The fmea_modes payload (get_adequacy_results kind fmea_modes): live or a study's rows."""
    return (
        isinstance(result, dict)
        and {"per_mode", "source"} <= _keys(result)
        and result.get("source") in ("live", "eh_study")
    )


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "summary": DisplayedAdapter(
            current=_params_view("summary", ()),
            reread=_params_view("summary", ()),
            binding_keys=_SUMMARY_BINDING,
            read_tool="get_results",
            ref_keys=_SUMMARY_REFS,
            read_ref=_no_read_ref,
            kind_read_ref=_kind_payload_ref(
                {part: f"{part}_sha256" for part in SUMMARY_READ_PARTS}
            ),
            read_kinds=frozenset(SUMMARY_READ_PARTS),
        ),
        "lostload": DisplayedAdapter(
            current=_params_view("lostload", _WINDOW),
            reread=_params_view("lostload", _WINDOW),
            binding_keys=_LOSTLOAD_BINDING,
            read_tool="get_results",
            ref_keys=("lost_load_sha256",),
            read_ref=_no_read_ref,
            kind_read_ref=_kind_payload_ref({"lost_load": "lost_load_sha256"}),
            index_keys=frozenset(_WINDOW),
            read_kinds=frozenset({"lost_load"}),
        ),
        # get_adequacy_results names its kind as `kind`, not `result_kind`, so
        # the read is told apart by its payload's shape (no read_kinds).
        "fmea": DisplayedAdapter(
            current=_params_view("fmea", ()),
            reread=_params_view("fmea", ()),
            binding_keys=_FMEA_BINDING,
            read_tool="get_adequacy_results",
            ref_keys=("fmea_modes_sha256",),
            read_ref=_payload_ref(_is_fmea_modes, "fmea_modes_sha256"),
            read_scope=FMEA_SCOPE,
        ),
    }
)


# ── Economics and Products (A5.2 S6b) ───────────────────────────────────────

# Economics: the asset economics and the LCOH section under them
# (routers/results_displayed.economics_view). Each binds its hash and state.
ECONOMICS_PARTS = ("asset_economics", "lcoh")
_ECONOMICS_REFS = tuple(f"{part}_sha256" for part in ECONOMICS_PARTS)
# Products: the process view, the hydrogen cost and the cost of ammonia.
PRODUCTS_PARTS = ("process_view", "lcoh", "lcoa")


def _parts_binding(parts):
    return (
        _VIEW_BINDING
        | {f"{part}_sha256" for part in parts}
        | {f"{part}_state" for part in parts}
    )


def _is_process_view(result):
    """A solved get_process_view payload; `available: false` claims nothing."""
    return (
        isinstance(result, dict)
        and _keys(result) == {"available", "products", "process_units"}
        and result.get("available") is True
    )


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        "economics": DisplayedAdapter(
            current=_params_view("economics", ()),
            reread=_params_view("economics", ()),
            binding_keys=_parts_binding(ECONOMICS_PARTS),
            read_tool="get_results",
            ref_keys=_ECONOMICS_REFS,
            read_ref=_no_read_ref,
            kind_read_ref=_kind_payload_ref(
                {part: f"{part}_sha256" for part in ECONOMICS_PARTS}
            ),
            read_kinds=frozenset(ECONOMICS_PARTS),
        ),
        # The LCOH and LCOA tiles are no get_process_view read's: a read claims
        # the process view only, so the words name that part, never the tab.
        "products": DisplayedAdapter(
            current=_params_view("products", ()),
            reread=_params_view("products", ()),
            binding_keys=_parts_binding(PRODUCTS_PARTS),
            read_tool="get_process_view",
            ref_keys=tuple(f"{part}_sha256" for part in PRODUCTS_PARTS),
            read_ref=_payload_ref(_is_process_view, "process_view_sha256"),
        ),
    }
)


# ── Island and Grid-forming (A5.2 S6c) ──────────────────────────────────────

# Island: the island study, the island report and the cuts
# (routers/results_displayed.island_view), each with its hash and state, plus
# the study's date and the campus freshness (the Out of date pill).
ISLAND_PARTS = ("study", "report", "cuts")
# Grid-forming: the grid-forming settings and the control strategy.
GRID_FORMING_PARTS = ("gfm", "control_strategy")


def _is_island_study(result):
    """A campus_island_config read (`ce.get_island`, exactly the `/island`
    payload) that holds a study; one with no study claims nothing."""
    return (
        isinstance(result, dict)
        and {"config", "study"} <= set(result)
        and bool(result.get("study"))
    )


def _is_gfm_settings(result):
    """A campus_island_gfm_settings read with a recommendation; it adds `job`
    to the `/island/gfm-settings` payload, which the ref drops."""
    return (
        isinstance(result, dict)
        and {"state", "recommendation", "job"} <= set(result)
        and result.get("state") != "not_run"
        and result.get("recommendation") is not None
    )


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        # One read tool per tab: a campus_island_config read names the study
        # only; no read claims the report or the cuts (campus_island_cuts adds
        # its job to the payload and is not this tab's read).
        "island": DisplayedAdapter(
            current=_params_view("island", ()),
            reread=_params_view("island", ()),
            binding_keys=_parts_binding(ISLAND_PARTS) | {"study_at", "freshness"},
            read_tool="campus_island_config",
            ref_keys=tuple(f"{part}_sha256" for part in ISLAND_PARTS),
            read_ref=_payload_ref(_is_island_study, "study_sha256"),
            nullable_keys=frozenset({"study_at"}),
        ),
        # No read claims the control strategy: no chat tool reads it.
        "grid_forming": DisplayedAdapter(
            current=_params_view("grid_forming", ()),
            reread=_params_view("grid_forming", ()),
            binding_keys=_parts_binding(GRID_FORMING_PARTS),
            read_tool="campus_island_gfm_settings",
            ref_keys=tuple(f"{part}_sha256" for part in GRID_FORMING_PARTS),
            read_ref=_payload_ref(
                _is_gfm_settings, "gfm_sha256", drop=frozenset({"job"})
            ),
        ),
    }
)


# ── Electrical design (A5.2 S6d) ────────────────────────────────────────────

# Electrical design: the campus state and the equipment schedule
# (routers/results_displayed.electrical_design_view), each with its hash and
# state.
ELECTRICAL_DESIGN_PARTS = ("state", "equipment_schedule")


def _is_campus_state(result):
    """A campus_get_study read (`ce.get_state`, the `/campus-electrical/{name}`
    payload, plus `campus_sha256`, which the ref drops) that holds results; one
    with none claims nothing."""
    return (
        isinstance(result, dict)
        and {"campus_yaml", "results", "stale", "campus_sha256"} <= set(result)
        and bool(result.get("results"))
    )


ADAPTERS = MappingProxyType(
    {
        **ADAPTERS,
        # A campus_get_study read names the campus state only; no chat tool
        # reads the equipment schedule's view of the tab.
        "electrical_design": DisplayedAdapter(
            current=_params_view("electrical_design", ()),
            reread=_params_view("electrical_design", ()),
            binding_keys=_parts_binding(ELECTRICAL_DESIGN_PARTS),
            read_tool="campus_get_study",
            ref_keys=tuple(f"{part}_sha256" for part in ELECTRICAL_DESIGN_PARTS),
            read_ref=_payload_ref(
                _is_campus_state, "state_sha256", drop=frozenset({"campus_sha256"})
            ),
        ),
    }
)


def for_target(target) -> DisplayedAdapter | None:
    """The adapter for exactly a results-tab target, else None."""
    if (
        isinstance(target, dict)
        and target.get("panel_id") == "results"
        and set(target) <= {"panel_id", "results_tab", "highlight"}
        and isinstance(target.get("results_tab"), str)
    ):
        return ADAPTERS.get(target["results_tab"])
    return None


def valid_binding(adapter: DisplayedAdapter, binding) -> bool:
    """A browser-echoed binding has exactly the adapter's keys and plain types:
    version 1, window bounds non-negative ints, every other key a string."""
    if not isinstance(binding, dict) or set(binding) != adapter.binding_keys:
        return False
    if type(binding.get("version")) is not int or binding["version"] != 1:
        return False
    for key in adapter.binding_keys - {"version"}:
        value = binding[key]
        if key in adapter.index_keys:
            if value is not None and (type(value) is not int or value < 0):
                return False
        elif key in adapter.number_keys:
            if type(value) not in (int, float) or not math.isfinite(value):
                return False
        elif key in adapter.nullable_keys:
            if value is not None and not isinstance(value, str):
                return False
        elif key.startswith("window_"):
            if type(value) is not int or value < 0:
                return False
        elif not isinstance(value, str):
            return False
    if adapter.sources is not None and binding.get("source") not in adapter.sources:
        return False
    start, end = binding.get("window_from"), binding.get("window_to")
    if start is not None and end is not None and start > end:
        return False
    return True


def check_registry(views, adapters: Mapping[str, DisplayedAdapter] = ADAPTERS) -> None:
    """Raise when a view claims displayed data without an adapter, or the reverse."""
    claimed = {v.tab for v in views if v.verification == "displayed_data"}
    if claimed != set(adapters):
        raise AssertionError(
            f"displayed_data views {sorted(claimed)} != adapters {sorted(adapters)}"
        )
