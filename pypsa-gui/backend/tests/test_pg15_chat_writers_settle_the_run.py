"""Provenance-graph 15: a chat writer that changes a dispatch input keeps the run marked, or clears it.

A chat tool calls the route handler directly, so `undo_snapshot_middleware` never settled the run: a chat write
left the last solve's dispatch in place, unmarked, and the stale run was served as fresh (GK B2's review). The chat
seam (`harness.loop._settle_kept_run`) now applies the middleware's rule: an in-place value edit of a value-edit
class keeps the run, marked by `note_edit_kept`, so it reads stale; every other network write clears it.
"""

import base64

import pytest

from harness import catalogue
from harness import loop
from tests.test_pg13_edit_keeps_run import _all_components_network
from tests.test_project_flow import _flow, _kinds, _wait_idle, site  # noqa: F401


@pytest.fixture
def solved(client, site, session_ctx):  # noqa: F811
    """A solved project open in the client's session, with the chat bound to that session's context."""
    from services.pypsa_service import PyPSAService

    tokens = []

    def _make(name):
        project = site(_all_components_network(), name=name)
        assert client.post("/api/simulation/run").status_code == 200
        assert _wait_idle(client)["status"] == "completed"
        assert _kinds(_flow(client, project))["optimisation"] == "fresh"
        tokens.append(PyPSAService.bind_request_context(session_ctx(client)))
        return project

    yield _make
    for token in reversed(tokens):
        PyPSAService.reset_request_context(token)


def _chat(name, args):
    """One chat call through the dispatch seam, approving its card when it asks."""
    from services import chat_service

    session = chat_service.ChatSession()
    result = None
    for event, data in loop._dispatch_real_tool_call(
        session, {"id": "tu-1", "name": name, "input": args}, []
    ):
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
        assert event != "tool_error", ("tool_error", data)
        if event == "tool_result":
            result = data["result"]
    return result


def _assert_not_served_as_fresh(client, kind):
    """A cleared run serves nothing; a stale one serves only its solve-time copy, labelled out of date (pg 14)."""
    r = client.get("/api/results/generators")
    if kind == "stale":
        assert r.status_code == 200, r.status_code
        assert r.headers.get("x-results-state") == "out_of_date"
    else:
        assert r.status_code == 204, r.status_code


def _b64(text):
    return base64.b64encode(text.encode()).decode()


_SERIES = "snapshot,l\n" + "".join(
    f"2025-01-01 0{h}:00:00,{31 + h}\n" for h in range(4)
)
_WEIGHTS = "snapshot,objective\n" + "".join(
    f"2025-01-01 0{h}:00:00,2\n" for h in range(4)
)

# (tool, args, expected optimisation kind): one row per chat writer of a dispatch input (the sweep is in the PR).
WRITERS = [
    (
        "set_snapshot_weightings",
        {"updates": {"2025-01-01T00:00:00": {"objective": 2}}},
        "not_run",
    ),
    ("upload_snapshot_weightings_csv", {"csv_content_b64": _b64(_WEIGHTS)}, "not_run"),
    (
        "set_snapshots",
        {"start": "2025-01-01 00:00", "end": "2025-01-01 05:00"},
        "not_run",
    ),
    (
        "update_component",
        {"component_class": "Generator", "name": "g", "new_name": "g2"},
        "not_run",
    ),
    (
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"name": "l2"}},
        "not_run",
    ),
    (
        "update_component",
        {"component_class": "Bus", "name": "a", "attrs": {"v_nom": 400.0}},
        "not_run",
    ),
    (
        "update_component",
        {"component_class": "Generator", "name": "g", "attrs": {"marginal_cost": 25.0}},
        "stale",
    ),
    (
        "bulk_update_components",
        {"component_class": "Load", "names": ["l"], "updates": {"p_set": 35.0}},
        "stale",
    ),
    (
        "bulk_update_components",
        {"component_class": "Bus", "names": ["a"], "updates": {"v_nom": 400.0}},
        "not_run",
    ),
    (
        "create_component",
        {"component_class": "Load", "name": "l3", "attrs": {"bus": "a", "p_set": 1.0}},
        "not_run",
    ),
    ("delete_component", {"component_class": "Load", "name": "lc"}, "not_run"),
    (
        "batch_create_components",
        {
            "component_class": "Load",
            "components": [{"name": "l4", "bus": "a", "p_set": 1.0}],
        },
        "not_run",
    ),
    (
        "batch_delete_components",
        {"component_class": "Load", "names": ["lc"]},
        "not_run",
    ),
    ("create_carrier", {"name": "wind", "co2_emissions": 0.0}, "not_run"),
    (
        "upload_timeseries",
        {
            "component": "loads",
            "name": "l",
            "attribute": "p_set",
            "csv_content": _SERIES,
        },
        "not_run",
    ),
    (
        "generate_exemplary_timeseries",
        {
            "component": "loads",
            "name": "l",
            "attribute": "p_set",
            "profile": "constant",
            "peak": 7,
        },
        "not_run",
    ),
    ("upload_load_profile", {"csv_content_b64": _b64(_SERIES)}, "not_run"),
    (
        "rescale_line_impedances",
        {"lines": [{"name": "ab", "r": 0.02, "x": 0.2, "b": 0.0}]},
        "not_run",
    ),
    ("update_meta", {"name": "Harbour grid"}, "not_run"),
]


@pytest.mark.parametrize(
    "tool,args,kind", WRITERS, ids=[f"{w[0]}-{i}" for i, w in enumerate(WRITERS)]
)
def test_a_chat_writer_marks_or_clears_the_run(client, solved, tool, args, kind):
    project = solved(f"pg15_{tool}")
    result = _chat(tool, args)
    assert not (isinstance(result, dict) and result.get("error")), result
    # The row-write gate keeps the write: the marker and the cleared outputs are no extra edit.
    assert (result.get("_outcome") or {}).get("outcome", "completed") == "completed", (
        result
    )
    assert _kinds(_flow(client, project))["optimisation"] == kind
    # Stale or cleared, the figures are not served against the edited inputs.
    _assert_not_served_as_fresh(client, kind)


def test_a_refused_chat_write_leaves_a_fresh_run_fresh(client, solved):
    """A write the handler refuses moved no input: the seam's fail-closed mark is dropped by the verdict."""
    project = solved("pg15_refused")
    for name, args in [
        (
            "update_component",
            {"component_class": "Load", "name": "l", "new_name": "lc"},
        ),  # 409: taken
        (
            "update_component",
            {"component_class": "Generator", "name": "nope", "attrs": {"p_nom": 1.0}},
        ),
    ]:
        with pytest.raises(AssertionError, match="tool_error"):
            _chat(name, args)
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"
    assert client.get("/api/results/generators").status_code == 200


def test_a_chat_write_after_a_kept_edit_still_clears_the_run(client, solved):
    """An earlier kept edit's marker must not pass a later rename off as the handler's own kept edit."""
    project = solved("pg15_after_kept")
    _chat(
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"p_set": 35.0}},
    )
    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    _chat(
        "update_component",
        {"component_class": "Generator", "name": "g", "new_name": "g2"},
    )
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"


# The network writers the seam leaves alone, each for the reason the HTTP middleware does.
UNSETTLED = {
    "undo_last": "restores a snapshot; the middleware exempts /api/network/undo",
    "import_network_nc": "an /api/io import replaces the network with the file's own run",
    "import_csv_bundle": "an /api/io import",
    "import_excel": "an /api/io import",
    "import_matpower": "an /api/io import",
    "import_uploaded_network": "an import through the /api/io handlers",
}


def test_every_chat_network_writer_is_settled_or_named():
    writers = {
        t["name"] for t in catalogue.TOOLS if catalogue.tool_edits_network(t["name"])
    }
    assert UNSETTLED.keys() <= writers
    for name in sorted(writers):
        assert loop._settles_dispatch(name) is (name not in UNSETTLED), name
    # Pinned over every tool, reads included: exactly the writers the seam settles, nothing more.
    settled = {t["name"] for t in catalogue.TOOLS if loop._settles_dispatch(t["name"])}
    assert settled == writers - UNSETTLED.keys()


@pytest.mark.parametrize("read", ["list_components", "get_meta", "list_snapshots"])
def test_a_network_read_is_never_settled(read):
    """A GET under /api/network/ reads; it neither keeps nor clears the run."""
    assert catalogue.TOOL_ROUTES[read] and all(
        r[0] == "GET" for r in catalogue.TOOL_ROUTES[read]
    )
    assert loop._settles_dispatch(read) is False


# Writers that clear, each started from a run an earlier value edit kept (marked): the clear drops the marker
# with the outputs, and neither reads as an extra edit (GK B 84 (1)).
FROM_MARKED = [
    ("batch_delete_components", {"component_class": "Load", "names": ["lc"]}),
    ("delete_component", {"component_class": "Load", "name": "lc"}),
    (
        "batch_create_components",
        {
            "component_class": "Load",
            "components": [{"name": "l4", "bus": "a", "p_set": 1.0}],
        },
    ),
    (
        "bulk_update_components",
        {"component_class": "Bus", "names": ["a"], "updates": {"v_nom": 400.0}},
    ),
    ("set_snapshot_weightings", {"updates": {"2025-01-01T00:00:00": {"objective": 2}}}),
    (
        "update_component",
        {"component_class": "Generator", "name": "g", "new_name": "g2"},
    ),
]


@pytest.mark.parametrize("tool,args", FROM_MARKED, ids=[w[0] for w in FROM_MARKED])
def test_a_clear_from_a_marked_run_is_no_extra_edit(client, solved, tool, args):
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved(f"pg15_marked_{tool}")
    _chat(
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"p_set": 35.0}},
    )
    assert edit_kept(PyPSAService.get_network())
    result = _chat(tool, args)
    assert (result.get("_outcome") or {}).get("outcome", "completed") == "completed", (
        result
    )
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"
    assert not edit_kept(PyPSAService.get_network())


def test_a_call_the_gate_rolled_back_settles_nothing(client, solved):
    """The gate restored the network: the run it started from stands, neither cleared nor marked."""
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved("pg15_rolled_back")
    note = {"gate": {}}

    def handler():
        note["gate"]["rolled_back"] = True
        return {"ok": True}

    assert loop._settle_kept_run(handler, False, gate_note=note)() == {"ok": True}
    assert not edit_kept(PyPSAService.get_network())
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"
    # The same call, not rolled back, clears: the note is what spared the run.
    assert loop._settle_kept_run(
        lambda: {"ok": True}, False, gate_note={"gate": {}}
    )() == {"ok": True}
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"


def test_an_earlier_marker_stands_while_a_chat_writer_runs(client, solved):
    """A reader during the call still sees the earlier kept edit's marker (no window serving the run as fresh)."""
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved("pg15_marker_stands")
    _chat(
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"p_set": 35.0}},
    )
    seen = []

    def handler():
        seen.append(edit_kept(PyPSAService.get_network()))
        return {"ok": True}

    assert loop._settle_kept_run(handler, False)() == {"ok": True}
    assert seen == [True]
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"


def test_a_project_switch_mid_call_settles_neither_project(client, solved):
    """The call ended in another project: the run it started on is not cleared, nor the other one's."""
    import pypsa

    from services.dispatch_status import dispatch_status
    from services.project_context import ProjectContext
    from services.pypsa_service import PyPSAService

    solved("pg15_switch")
    started = PyPSAService.get_active_context()
    other = ProjectContext(network=pypsa.Network())

    def handler():
        PyPSAService._set_scoped(other)
        return {"ok": True}

    loop._settle_kept_run(handler, False)()
    assert dispatch_status(started.network) == "fresh"


def test_the_gate_lets_an_output_be_emptied_never_rewritten():
    from harness.outcomes import _output_emptied

    marker = "/meta/assistant_edit_kept_run"
    assert _output_emptied(marker, {marker: "t"}, {})  # dropped with the run
    out = "/Bus/a/marginal_price@series"
    assert not _output_emptied(
        marker, {marker: "t", out: "h"}, {out: "h"}
    )  # dropped, the run kept
    assert not _output_emptied(
        marker, {}, {marker: "t"}
    )  # set: only a cell write may (`_allowed`)

    before = {"/Bus/a/marginal_price@series": "h1", "/Load/l/p_set@series": "h2"}
    assert _output_emptied("/Bus/a/marginal_price@series", before, {})
    assert not _output_emptied(
        "/Bus/a/marginal_price@series", before, {"/Bus/a/marginal_price@series": "h3"}
    )
    assert not _output_emptied(
        "/Load/l/p_set@series", before, {}
    )  # an input, not a solver output


def test_a_writer_that_raises_after_writing_marks_the_run_stale(client, solved):
    """A handler that wrote part-way and then raised: the run is marked, never served as fresh."""
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved("pg15_raise")

    def handler():
        PyPSAService.get_network().loads.at["l", "p_set"] = 99.0
        raise RuntimeError("part-way")

    from services import dirty_state

    # Composed as the loop composes them: the input generation moves once the handler ends.
    wrapped = loop._bump_inputs_after(handler, dirty_state._active())
    with pytest.raises(RuntimeError, match="part-way"):
        loop._settle_kept_run(wrapped, False)()
    assert edit_kept(PyPSAService.get_network())
    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    _assert_not_served_as_fresh(client, "stale")


def test_a_raise_the_gate_rolled_back_leaves_the_run_unmarked(client, solved):
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved("pg15_raise_rolled_back")
    note = {"gate": {}}

    def handler():
        note["gate"]["rolled_back_on_raise"] = True
        raise RuntimeError("rolled back")

    with pytest.raises(RuntimeError):
        loop._settle_kept_run(handler, False, gate_note=note)()
    assert not edit_kept(PyPSAService.get_network())
    assert _kinds(_flow(client, project))["optimisation"] == "fresh"


def test_a_cleared_run_resets_the_simulation_status(client, solved):
    solved("pg15_status")
    assert client.get("/api/simulation/status").json()["status"] == "completed"
    _chat(
        "set_snapshot_weightings",
        {"updates": {"2025-01-01T00:00:00": {"objective": 2}}},
    )
    assert client.get("/api/simulation/status").json()["status"] == "idle"


def test_a_chat_call_the_gate_rolls_back_leaves_a_marked_run_as_it_was(
    client, solved, monkeypatch
):
    """Through the real dispatch path (GK B 85, B3): the loop hands the gate's note to the seam. A bulk Bus edit
    that also writes a cell it did not name is rolled back, so the kept, marked run stands; the same call without
    the extra edit clears it."""
    from services import chat_tools
    from services.dispatch_status import edit_kept
    from services.pypsa_service import PyPSAService

    project = solved("pg15_gate_rollback")
    _chat(
        "update_component",
        {"component_class": "Load", "name": "l", "attrs": {"p_set": 35.0}},
    )
    assert _kinds(_flow(client, project))["optimisation"] == "stale"
    name = "bulk_update_components"
    real = chat_tools.DISPATCHERS[name]

    def extra(*a, **k):
        out = real(*a, **k)
        PyPSAService.get_network().generators.at["g", "marginal_cost"] = (
            99.0  # not named: an extra edit
        )
        return out

    args = {"component_class": "Bus", "names": ["a"], "updates": {"v_nom": 400.0}}
    monkeypatch.setitem(chat_tools.DISPATCHERS, name, extra)
    result = _chat(name, args)
    assert result["_outcome"]["outcome"] == "denied", result
    assert PyPSAService.get_network().generators.at["g", "marginal_cost"] == 20.0
    assert edit_kept(PyPSAService.get_network())
    assert _kinds(_flow(client, project))["optimisation"] == "stale"

    monkeypatch.setitem(chat_tools.DISPATCHERS, name, real)
    assert (_chat(name, args).get("_outcome") or {}).get("outcome") == "completed"
    assert _kinds(_flow(client, project))["optimisation"] == "not_run"
