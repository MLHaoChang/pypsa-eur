"""Issued, expiring mounted-view acknowledgements bound to a turn and revision."""

import time
import uuid

from fastapi import HTTPException

from harness import displayed_adapters
from harness.durable import network_guard, transaction
from services import assurance_records as records, workflow_tools
from services.pypsa_service import PyPSAService

PANELS = frozenset(
    {
        "results",
        "overview",
        "issues",
        "simparams",
        "timeseries",
        "capacityBounds",
        "scenarios",
        "snapshots",
        "horizon",
        "solveQueue",
        "hubDesign",
        "workspace",
        "settings",
        "gridspine",
        "reports",
        "campusElectrical",
        "campusStudy",
        "campusResults",
    }
)


# SC-07 S5b: the one canvas-view target with an ACK (the Site 3D view).
SITE3D_TARGET = {"panel_id": "map", "canvas_view": "site"}

# Live-voice 07: optional Load flow arguments on a results/loadflow navigate.
# Source and window bind through the view's own binding; the highlight joins
# the ACK target.
LOADFLOW_KEYS = ("loadflow_source", "window_from", "window_to", "highlight")
# AA 33 PR 2: Energy flow's and Load shape's own period and week ride along.
VIEW_KEYS = (*LOADFLOW_KEYS, "results_period", "results_week")

# AA 33: the navigate arguments the Results tabs on the shared window take
# (the window is a snapshot position, as Load flow's; Dispatch follows the same
# LP / AC power flow source). They bind through the tab's own view at issue
# time, so the ACK names the view the browser opens, not the tab's default.
VIEW_PARAMS = {
    "curtailment": frozenset({"window_from", "window_to"}),
    "storage": frozenset({"window_from", "window_to"}),
    "lostload": frozenset({"window_from", "window_to"}),
    "prices": frozenset({"window_from", "window_to"}),
    "dispatch": frozenset({"loadflow_source", "window_from", "window_to"}),
    # Positions inside one investment period's snapshots, as those tabs' routes
    # take them (`check_period_view`).
    "flows": frozenset({"results_period", "window_from", "window_to"}),
    "loadshape": frozenset({"results_period", "window_from", "window_to", "results_week"}),
}
_PERIOD_TABS = frozenset({"flows", "loadshape"})


def spans_periods(network, params):
    """A window whose ends lie in two investment periods: the browser's Horizon
    filter cannot show it as one window and keeps the horizon as loaded (its
    note says so), so no ACK may bind it."""
    if "window_from" not in params:
        return False
    snapshots = network.snapshots
    if getattr(snapshots, "nlevels", 1) < 2:
        return False
    periods = snapshots.get_level_values(0)
    return periods[params["window_from"]] != periods[params["window_to"]]


def period_view_args(tab, params):
    """Energy flow's and Load shape's view arguments, as the browser sends them
    after this navigation: the named period (else none), window and week. Load
    shape always sends its week, 0 by default (LoadShapeTab's initial state),
    so its ACK binds week 0 rather than null. The tool already dropped a
    whole-period window."""
    args = {"period": params.get("results_period")}
    if "window_from" in params:
        args.update(window_from=params["window_from"], window_to=params["window_to"])
    if tab == "loadshape":
        args["week"] = params.get("results_week", 0)
    return args


_TAB_LABEL = {"flows": "Energy flow", "loadshape": "Load shape"}


def check_period_view(results_tab, given, period, week) -> dict:
    """AA 33: Energy flow and Load shape open on one investment period, a
    window inside it and (Load shape) one week. Each is checked against what the
    tab offers and refused in the tab's own words; a window over the whole
    period is no window, as the tab's slider sends none for it."""
    if period is None and week is None and results_tab not in _TAB_LABEL:
        return given
    tab = _TAB_LABEL.get(results_tab)

    def refuse(field: str, message: str) -> None:
        raise HTTPException(
            400,
            detail={"error_kind": "invalid_navigation", "field": field, "message": message},
        )

    if tab is None or (week is not None and results_tab != "loadshape"):
        refuse(
            "results_period" if period is not None and (tab is None) else "results_week",
            "A period opens only Energy flow or Load shape, and a week only Load shape.",
        )
    if not given and period is None and week is None:
        return given
    network = PyPSAService.get_active_context().network
    if network is None:
        return given  # the view read refuses with no_network
    from services.results.energy_flows import period_mask, periods_of
    from services.results.load_shape import _stamps, _weeks

    periods = periods_of(network)
    if period is not None:
        offered = ", ".join(str(p) for p in periods if p is not None)
        if type(period) is not int or period not in periods:
            refuse(
                "results_period",
                f"{tab} offers periods {offered}; pick one of them."
                if offered
                else f"{tab} shows one modelled year here; open it without a period.",
            )
    chosen = periods[0] if period is None else period
    mask = period_mask(network, chosen)
    length = int(mask.sum())
    label = "the modelled year" if chosen is None else f"period {chosen}"
    out = dict(given)
    if "window_from" in out:
        if out["window_to"] >= length:
            refuse(
                "window_from",
                f"{tab} shows {length} snapshots in {label}; use positions 0 to {length - 1}.",
            )
        if (out["window_from"], out["window_to"]) == (0, length - 1):
            del out["window_from"], out["window_to"]
    if week is not None:
        stamps = _stamps(network, mask)
        weeks = _weeks(stamps) if stamps is not None else []
        if type(week) is not int or not 0 <= week < len(weeks):
            refuse(
                "results_week",
                f"Load shape offers weeks {weeks[0]['key']} to {weeks[-1]['key']} in {label} "
                f"(week 0 to {len(weeks) - 1}); pick one of them."
                if weeks
                else "Load shape has no calendar weeks here; open it without a week.",
            )
        out["results_week"] = week
    if period is not None:
        out["results_period"] = period
    return out


def view_args(params, n_snapshots):
    """The view arguments a navigate's params name. A window over the whole
    horizon binds as no window: the tab then fetches with no bounds."""
    args = {}
    if "loadflow_source" in params:
        args["source"] = params["loadflow_source"]
    if "window_from" in params and (params["window_from"], params["window_to"]) != (0, n_snapshots - 1):
        args.update(window_from=params["window_from"], window_to=params["window_to"])
    return args


def loadflow_target(source, window_from, window_to, highlight):
    """Read the Load flow view once and place the requested branch in it.

    Returns ``(view, facts)``; ``facts`` is None without a highlight. Raises a
    typed refusal when the view is unavailable or the branch is unknown. The
    caller holds (or takes) the network guard, so the binding and the branch
    facts come from the same read.
    """
    from services.loadflow_summary import get_loadflow_view

    with network_guard():
        if PyPSAService.get_active_context().network is None:
            _refuse_no_network()
        try:
            view = get_loadflow_view(source or "lopf", window_from, window_to)
        except HTTPException as exc:
            # The axis can shrink after the tool's own check: refuse as it would.
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            if detail.get("error_kind") in ("invalid_loadflow_window", "invalid_loadflow_argument"):
                raise HTTPException(400, {
                    "error_kind": "invalid_navigation", "field": "window_from",
                    "message": detail.get("message") or "The snapshot window is not valid."}) from None
            raise
        if view.get("status") != "ok":
            raise HTTPException(409, {
                "error_kind": "loadflow_view_unavailable",
                "unavailable_kind": view.get("unavailable_kind"),
                "message": view.get("message") or "The load flow view is unavailable."})
        if highlight is None:
            return view, None
        cls, name = highlight["component"], highlight["name"]
        facts = {"component": cls, "name": name}
        rows = view.get("rows") or []
        for rank, row in enumerate(rows, start=1):
            if row.get("class") == cls and row.get("name") == name:
                return view, {**facts, "ranked": True, "rank": rank, "shown": True,
                              "basis": row.get("basis")}
        for skip in view.get("skipped") or []:
            if skip.get("class") == cls and skip.get("name") == name:
                return view, {**facts, "ranked": False, "shown": False,
                              "reason": skip.get("reason"),
                              "note": "Not ranked, so neither loaded nor unloaded can be said."}
        network = PyPSAService.get_network()
        table = network.lines if cls == "Line" else network.transformers
        if name not in table.index:
            raise HTTPException(404, {
                "error_kind": "unknown_branch", "component": cls, "name": name,
                "message": f"{cls} '{name}' is not in this project's network."})
        # Present but in neither shown list: only a truncated list can hide it.
        rows_cut, skipped_cut = bool(view.get("rows_truncated")), bool(view.get("skipped_truncated"))
        ranked = True if rows_cut and not skipped_cut else False if skipped_cut and not rows_cut else None
        reason = {True: "outside_shown_rows", False: "skipped_list_truncated",
                  None: "outside_shown_lists"}[ranked]
        return view, {**facts, "ranked": ranked, "shown": False, "reason": reason}


def _refuse_no_network():
    raise HTTPException(409, {
        "error_kind": "loadflow_view_unavailable", "unavailable_kind": "no_network",
        "message": "No project network is open, so there is no load flow to show."})


def cursor_id(owner, session_id):
    return str(uuid.uuid5(uuid.UUID(owner), "navigation/" + session_id))


def begin_turn(turn, generation):
    turn.binding_generation = generation
    oid = cursor_id(turn.owner, turn.session.session_id)
    if not records._path(turn.owner, oid).exists():
        return
    with transaction(records._path(turn.owner, oid).parent):
        if not records._path(turn.owner, oid).exists():
            return
        records.save(
            {
                "version": 1,
                "record_kind": "ui_action",
                "owner_id": turn.owner,
                "project_id": turn.project_id,
                "turn_id": turn.turn_id,
                "binding_generation": generation,
                "action_id": None,
                "expires_at": time.time() + records.RETENTION_SECONDS,
            },
            oid,
        )


def issue(turn, payload):
    """Issue an ACK for a mounted-view navigate, or None when none applies.

    With Load flow arguments the view is re-read here, under the guard that
    issues the record, and a refusal raises the same typed HTTPException as
    the tool; the returned ACK then carries ``loadflow`` facts for the model.
    """
    target = {k: v for k, v in payload.items() if k in {"panel_id", "results_tab"}}
    loadflow = {k: payload[k] for k in VIEW_KEYS if k in payload}
    if "canvas_view" in payload:
        # SC-07 S5b (GK B V1): Site 3D is the map panel's "site" canvas view,
        # admitted only exactly; no Site is named, so the ACK attests only that
        # Site 3D is mounted (V2), never a scene revision or content.
        if (
            payload.get("kind") != "navigate"
            or payload.get("panel_id") != "map"
            or payload["canvas_view"] != "site"
            or set(payload) - {"kind", "panel_id", "canvas_view", "tool_use_id"}
        ):
            return None
        target = dict(SITE3D_TARGET)
    elif (
        payload.get("kind") != "navigate"
        or target.get("panel_id") not in PANELS
        or set(payload) - {"kind", "panel_id", "results_tab", "tool_use_id", *VIEW_KEYS}
        or ("results_tab" in target and target["panel_id"] != "results")
        or (
            loadflow
            and target != {"panel_id": "results", "results_tab": "loadflow"}
            and not set(loadflow) <= VIEW_PARAMS.get(target.get("results_tab"), set())
        )
        or (("window_from" in loadflow) != ("window_to" in loadflow))
    ):
        return None
    if "highlight" in loadflow:
        target["highlight"] = dict(loadflow["highlight"])
    ctx = PyPSAService.get_active_context()
    if loadflow and ctx.network is None:
        _refuse_no_network()
    if ctx.network is None:
        # Networkless study navigation remains submitted until a study-specific
        # revision adapter exists. Do not invent a network fingerprint or abort
        # an otherwise valid navigation while trying to issue its ACK.
        return None
    oid = str(uuid.uuid4())
    cursor = cursor_id(turn.owner, turn.session.session_id)
    with network_guard(), transaction(records._path(turn.owner, oid).parent):
        records.authorize(turn.owner, turn.project_id)
        if ctx.project_uuid != turn.project_id:
            return None
        record = {
            "version": 1,
            "record_kind": "ui_action",
            "owner_id": turn.owner,
            "project_id": turn.project_id,
            "project_name": ctx.loaded_project,
            "action_id": oid,
            "turn_id": turn.turn_id,
            "session_id": turn.session.session_id,
            "binding_generation": turn.binding_generation,
            "target": target,
            "input_sha256": workflow_tools._network_input_fingerprint(ctx),
            "outcome": "submitted",
            "expires_at": time.time() + 30,
        }
        # Only a displayed-data adapter can attest the data shown. Other
        # version-1 actions retain their explicit mounted-view meaning.
        facts = None
        adapter = displayed_adapters.for_target(target) if "highlight" not in target else None
        if loadflow and target.get("results_tab") == "loadflow":
            view, facts = loadflow_target(loadflow.get("loadflow_source"),
                                          loadflow.get("window_from"),
                                          loadflow.get("window_to"),
                                          loadflow.get("highlight"))
            record.update(version=2, source_binding=view["binding"])
        elif adapter is not None and target.get("results_tab") in _PERIOD_TABS:
            view = adapter.current(**period_view_args(target["results_tab"], loadflow))
            if view.get("status") != "ok":
                return None
            record.update(version=2, source_binding=view["binding"])
        elif adapter is not None:
            if "window_from" in loadflow and not (
                0 <= loadflow["window_from"] <= loadflow["window_to"] < len(ctx.network.snapshots)
            ):
                # The axis can shrink between the tool's check and this read.
                return None
            # A whole-horizon window is no window (GK B (80) carry-forward):
            # normalise first, so it binds as no window does, never "spans".
            args = view_args(loadflow, len(ctx.network.snapshots))
            if spans_periods(ctx.network, args):
                return None
            view = adapter.current(**args)
            if view.get("status") != "ok":
                return None
            record.update(version=2, source_binding=view["binding"])
        records.save(record, oid)
        if not records._path(turn.owner, cursor).exists():
            records.save(
                {
                    "version": 1,
                    "record_kind": "ui_action",
                    "owner_id": turn.owner,
                    "project_id": turn.project_id,
                    "turn_id": turn.turn_id,
                    "binding_generation": turn.binding_generation,
                    "action_id": None,
                    "expires_at": time.time() + records.RETENTION_SECONDS,
                },
                cursor,
            )
        current = records.load(turn.owner, cursor, "ui_action")
        if current["turn_id"] != turn.turn_id:
            return None
        records.save({**current, "action_id": oid}, cursor)
        issued = {
            k: record[k]
            for k in (
                "version",
                "action_id",
                "turn_id",
                "binding_generation",
                "target",
                "project_id",
                "project_name",
                "input_sha256",
            )
        }
        if record["version"] == 2:
            issued["source_binding"] = record["source_binding"]
        if loadflow and target.get("results_tab") == "loadflow":
            issued["loadflow"] = {"source_binding": record["source_binding"],
                                  "highlight": facts}
        return issued


def acknowledge(owner, body):
    required = {"version", "action_id", "turn_id", "binding_generation", "target"}
    if isinstance(body, dict) and body.get("version") == 2:
        required.add("source_binding")
    if (
        not isinstance(body, dict)
        or set(body) != required
        or type(body.get("version")) is not int
        or body["version"] not in (1, 2)
        or type(body.get("binding_generation")) is not int
        or not isinstance(body.get("target"), dict)
        or not all(
            isinstance(body.get(k), str) and 1 <= len(body[k]) <= 128
            for k in ("action_id", "turn_id")
        )
    ):
        raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    if body["version"] == 2:
        adapter = displayed_adapters.for_target(body["target"])
        if adapter is None or not displayed_adapters.valid_binding(adapter, body["source_binding"]):
            raise HTTPException(422, {"error_kind": "invalid_assurance_request"})
    try:
        with (
            network_guard(),
            transaction(records._path(owner, body["action_id"]).parent),
        ):
            record = records.load(owner, body["action_id"], "ui_action")
            current = records.load(
                owner, cursor_id(owner, record["session_id"]), "ui_action"
            )
            ctx = PyPSAService.get_active_context()
            if (
                any(record[k] != body[k] for k in required)
                or current["action_id"] != body["action_id"]
                or current["turn_id"] != body["turn_id"]
                or current["binding_generation"] != body["binding_generation"]
                or ctx.project_uuid != record["project_id"]
                # Matched under every vouching recipe (FP-OLD-1).
                or workflow_tools.matching_input_fingerprint(ctx, record["input_sha256"])
                != record["input_sha256"]
            ):
                raise ValueError("mismatch")
            if record["version"] == 2:
                from services import chat_tools

                binding = record["source_binding"]
                adapter = displayed_adapters.for_target(record["target"])
                # This request is a browser read-back, often outside a model
                # turn. Its authenticated actor is authoritative here.
                previous = chat_tools.acting_user_id()
                chat_tools.set_acting_user(owner)
                try:
                    fresh = adapter.reread(binding)
                finally:
                    chat_tools.set_acting_user(previous)
                if fresh.get("status") != "ok" or fresh.get("binding") != binding:
                    raise ValueError("result evidence changed")
            if record["outcome"] == "submitted":
                record.update(
                    outcome="completed",
                    acknowledged_at=time.time(),
                    verification=("browser_displayed_data" if record["version"] == 2
                                  else "browser_mounted_view"),
                )
                records.save(record, body["action_id"])
            return {
                "version": record["version"],
                "action_id": body["action_id"],
                "outcome": record["outcome"],
                "verification": record["verification"],
            }
    except (HTTPException, ValueError, KeyError, TypeError):
        raise HTTPException(409, {"error_kind": "ui_ack_mismatch"}) from None


# ── Ordinary turns (LC-03, LC-09 item 3) ─────────────────────────────────────
# The same issued actions and ACK records as checked turns, with no new
# vocabulary. The words say "showing" only after a displayed-data ACK.

ACK_WAIT_SECONDS = 4.0
_ACK_POLL_SECONDS = 0.05


class OrdinaryTurn:
    """The identity `issue` binds an action to, for a turn that is not checked."""

    def __init__(self, session, ctx, generation):
        self.session = session
        self.turn_id = str(uuid.uuid4())
        self.owner = session.owner_user_id or records.actor_id()
        self.project_id = ctx.project_uuid
        self.binding_generation = generation
        # results tab -> the facts (its adapter's ref_keys) of this turn's last read
        self.reads = {}

    def note_read(self, tool_name, result, args=None):
        """Remember what this turn read, so "showing" means the data read. With
        the call's `args`, a get_results read of another kind is not this tab's."""
        kind = args.get("result_kind") if isinstance(args, dict) else None
        for tab, adapter in displayed_adapters.ADAPTERS.items():
            if args is not None and adapter.read_kinds and kind not in adapter.read_kinds:
                continue
            if tool_name == adapter.read_tool:
                if adapter.kind_read_ref is not None:
                    ref = adapter.kind_read_ref(result, kind)
                else:
                    ref = adapter.read_ref(result)
                if ref is not None:
                    self.reads[tab] = ref


def open_ordinary(session, generation):
    """Bind this turn's navigation for ACKs; None when nothing can be bound."""
    ctx = PyPSAService.get_active_context()
    if ctx.project_uuid is None:
        return None
    turn = OrdinaryTurn(session, ctx, generation)
    begin_turn(turn, generation)
    return turn


def rebind(turn):
    """Follow a server-issued in-turn project switch (activate_project and
    friends): later navigation binds to the new project, and nothing read
    in the old one can make it "showing"."""
    turn.project_id = PyPSAService.get_active_context().project_uuid
    turn.reads = {}


def display(turn, acknowledgement, wait=ACK_WAIT_SECONDS):
    """What the model may say about an issued navigation: `showing` only after
    the browser acknowledged the exact displayed data. Waits briefly for the
    ACK (the frame has already been sent); the model never polls."""
    if not acknowledgement:
        return {"verification": "submitted", "say": "opened"}
    deadline = time.monotonic() + wait
    while True:
        try:
            record = records.load(turn.owner, acknowledgement["action_id"], "ui_action")
        except (HTTPException, OSError, KeyError, ValueError):
            record = {}
        if record.get("outcome") == "completed" or time.monotonic() >= deadline:
            break
        time.sleep(_ACK_POLL_SECONDS)
    verification = record.get("verification") if record.get("outcome") == "completed" else "submitted"
    out = {"verification": verification or "submitted", "say": "opened"}
    if verification == "browser_displayed_data":
        binding = acknowledgement.get("source_binding") or {}
        tab = (acknowledgement.get("target") or {}).get("results_tab")
        adapter = displayed_adapters.ADAPTERS.get(tab)
        reason = binding.get(adapter.withheld_key) if adapter and adapter.withheld_key else None
        if reason:
            # The tab shows that its figures are withheld, and why (a MIP's prices).
            out["say"] = f"unavailable: {reason}"
            return out
        read = turn.reads.get(tab)
        keys = adapter.ref_keys if adapter else ()
        if read:
            # A read names the parts it read (Capacity expansion: one of two).
            keys = tuple(k for k in keys if k in read)
        shown = {k: binding.get(k) for k in keys}
        if read == shown and len(keys) < len(adapter.ref_keys):
            # A read of some parts of a multi-part view (Dispatch, Capacity
            # expansion): the words name those parts, never the whole tab.
            parts = [k.removesuffix("_sha256") for k in keys]
            out["say"] = "showing " + ", ".join(parts)
            out["parts"] = parts
        elif read == shown:
            out["say"] = "showing"
            if adapter.read_scope:
                out["read_scope"] = adapter.read_scope
        else:
            # The tab shows its own default view; the words describe the read.
            out["differs_from_read"] = {"read": read, "shown": shown}
    return out
