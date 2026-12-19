"""The copilot's campus electrical tools (plan C6).

They follow the gridspine tools' rules:
* each is registered, routed as a service call, and declares its safety
  tier;
* each dispatcher resolves the project ROW under the acting user and calls
  ONE function in ``services/campus_electrical_service.py``, the same one
  the panel's routes call.
"""

import pytest
from unittest.mock import ANY

from db.models import Project, User
from services import campus_electrical_service as ce
from services import chat_tools, project_registry
from services.chat_tools_schema import TOOL_ROUTES, TOOLS, safety_tier_for

CAMPUS_TOOLS = ("campus_get_study", "campus_draft_campus", "campus_run_study")
LIBRARY_TOOLS = ("campus_get_library", "campus_set_library", "campus_get_investment")


@pytest.fixture
def hub(_auth_db, seeded_identity):
    _engine, session_local = _auth_db
    with session_local() as db:
        user = db.get(User, seeded_identity["user_id"])
        yield project_registry.create_root(db, user, "Chat Hub")


def test_every_campus_tool_is_registered_routed_and_tiered():
    names = {t["name"] for t in TOOLS}
    for name in CAMPUS_TOOLS:
        assert name in names, name
        assert TOOL_ROUTES[name] == ["_service_call_"], name
        assert callable(chat_tools.DISPATCHERS[name]), name
    assert safety_tier_for("campus_get_study") == "read"
    assert safety_tier_for("campus_draft_campus") == "write"
    # the run is a solve-queue job (E2E demo plan 2026-10-14, D1)
    assert safety_tier_for("campus_run_study") == "execution_long_running"
    for tool in TOOLS:
        if tool["name"] in CAMPUS_TOOLS:
            assert tool["input_schema"]["required"] == ["project_id"], tool["name"]


def test_the_descriptions_say_what_the_model_must_not_do():
    desc = {t["name"]: t["description"] for t in TOOLS if t["name"] in CAMPUS_TOOLS}
    assert (
        "stale" in desc["campus_get_study"]
        and "not a compliance certificate" in desc["campus_get_study"]
    )
    assert "ask before" in desc["campus_draft_campus"]


@pytest.mark.parametrize(
    "tool, args, function, expected",
    [
        ("campus_get_study", {"project_id": "Chat Hub"}, "get_state", ()),
        ("campus_draft_campus", {"project_id": "Chat Hub"}, "draft", (False,)),
        (
            "campus_draft_campus",
            {"project_id": "Chat Hub", "overwrite": True},
            "draft",
            (True,),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub", "k": 2, "pf": 0.95},
            "enqueue_run",
            ({"k": 2, "pf": 0.95}, ANY),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub"},
            "enqueue_run",
            ({"pf": None}, ANY),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub", "invest": False},
            "enqueue_run",
            ({"invest": False, "pf": None}, ANY),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub", "invest": True},
            "enqueue_run",
            ({"invest": True, "pf": None}, ANY),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub", "pcc_switchgear_by_operator": True},
            "enqueue_run",
            ({"pcc_switchgear_by_operator": True, "pf": None}, ANY),
        ),
        (
            "campus_run_study",
            {"project_id": "Chat Hub", "pcc_tap_control": "grid_operator"},
            "enqueue_run",
            ({"pcc_tap_control": "grid_operator", "pf": None}, ANY),
        ),
    ],
)
def test_each_dispatcher_resolves_the_project_and_calls_its_service_function(
    hub, monkeypatch, tool, args, function, expected
):
    calls = []
    monkeypatch.setattr(ce, function, lambda *a: calls.append(a) or {"ok": True})
    out = chat_tools.DISPATCHERS[tool](**args)
    # campus_get_study adds the campus file's digest (LV08 B-campus: campus_save_campus's base_sha256)
    assert {k: v for k, v in out.items() if k != "campus_sha256"} == {"ok": True}
    assert len(calls) == 1
    project, *rest = calls[0]
    assert isinstance(project, Project) and project.name == "Chat Hub"
    assert tuple(rest) == expected


# --------------------------------------------------------------------------
# grid codes (plan C10)
# --------------------------------------------------------------------------

GRID_CODE_TOOLS = ("campus_list_grid_codes", "campus_extract_grid_code")


def test_the_grid_code_tools_are_registered_routed_and_tiered():
    names = {t["name"] for t in TOOLS}
    for name in GRID_CODE_TOOLS:
        assert name in names, name
        assert TOOL_ROUTES[name] == ["_service_call_"], name
        assert callable(chat_tools.DISPATCHERS[name]), name
    assert safety_tier_for("campus_list_grid_codes") == "read"
    assert safety_tier_for("campus_extract_grid_code") == "write"
    schema = {t["name"]: t["input_schema"] for t in TOOLS}
    assert schema["campus_list_grid_codes"]["required"] == ["project_id"]
    assert schema["campus_extract_grid_code"]["required"] == [
        "project_id",
        "document_id",
    ]


def test_publish_and_confirm_are_destructive_carded_tools():
    # GRIDCODE-CHAT-1 (owner, 2026-10-27): publish and confirm are chat tools, destructive, behind a card.
    from harness import edit_card

    for name in ("campus_publish_grid_code", "campus_confirm_grid_code_limit"):
        assert (
            safety_tier_for(name) == "destructive" and name in edit_card.CARDED_ACTIONS
        ), name


def test_the_extract_description_says_the_document_is_data_and_a_person_confirms():
    desc = {t["name"]: t["description"] for t in TOOLS}["campus_extract_grid_code"]
    assert "untrusted data" in desc
    assert "draft" in desc and "a person must confirm" in desc
    assert "Never publish" in desc


@pytest.mark.parametrize(
    "tool, args, function, expected",
    [
        ("campus_list_grid_codes", {"project_id": "Chat Hub"}, "list_grid_codes", ()),
        (
            "campus_extract_grid_code",
            {"project_id": "Chat Hub", "document_id": "a" * 64},
            "extract",
            ("a" * 64, None, False),
        ),
    ],
)
def test_each_grid_code_dispatcher_calls_its_service_function(
    hub, monkeypatch, tool, args, function, expected
):
    from services import campus_grid_code_service as gc

    calls = []
    monkeypatch.setattr(gc, function, lambda *a: calls.append(a) or {"ok": True})
    assert chat_tools.DISPATCHERS[tool](**args) == {"ok": True}
    (call,) = calls
    project, *rest = call
    assert isinstance(project, Project) and project.name == "Chat Hub"
    assert tuple(rest) == expected


# --------------------------------------------------------------------------
# the asset library and the investment (plan C9)
# --------------------------------------------------------------------------


def test_the_library_tools_are_registered_routed_and_tiered():
    names = {t["name"] for t in TOOLS}
    for name in LIBRARY_TOOLS:
        assert name in names, name
        assert TOOL_ROUTES[name] == ["_service_call_"], name
        assert callable(chat_tools.DISPATCHERS[name]), name
    assert safety_tier_for("campus_get_library") == "read"
    assert safety_tier_for("campus_get_investment") == "read"
    assert safety_tier_for("campus_set_library") == "write"
    schema = {t["name"]: t["input_schema"] for t in TOOLS}
    assert schema["campus_get_library"]["required"] == ["project_id"]
    assert schema["campus_get_investment"]["required"] == ["project_id"]
    assert schema["campus_set_library"]["required"] == ["project_id", "yaml"]
    assert schema["campus_run_study"]["properties"]["invest"] == {"type": "boolean"}
    desc = {t["name"]: t["description"] for t in TOOLS}
    for name in ("campus_get_library", "campus_get_investment"):
        assert desc[name].rstrip().endswith("Safety: read."), name
    assert desc["campus_set_library"].rstrip().endswith("Safety: write.")


def test_the_library_descriptions_say_what_the_model_must_not_do():
    desc = {t["name"]: t["description"] for t in TOOLS}
    assert (
        "ask before" in desc["campus_set_library"]
        and "replac" in desc["campus_set_library"]
    )
    assert (
        "validated" in desc["campus_set_library"]
        and "422" in desc["campus_set_library"]
    )
    inv = desc["campus_get_investment"]
    assert "reference values" in inv and "literature" in inv and "assumed" in inv
    # plan C15: the on-load taps act inside the re-check; what is left unresolved is what they could not fix
    assert (
        "on-load taps" in inv
        and "not optimised" not in inv
        and "pcc_tap_control" in inv
    )
    assert "unresolved" in inv and "stale" in inv
    assert "invest" in desc["campus_run_study"]
    assert (
        "grid operator" in desc["campus_run_study"]
        and "ask the user who owns" in desc["campus_run_study"]
    )
    assert "campus|grid_operator" in inv
    schema = {t["name"]: t["input_schema"] for t in TOOLS}
    assert schema["campus_run_study"]["properties"]["pcc_switchgear_by_operator"] == {
        "type": "boolean"
    }
    assert schema["campus_run_study"]["properties"]["pcc_tap_control"] == {
        "type": "string",
        "enum": ["campus", "grid_operator"],
    }
    assert (
        "pcc_tap_control" in desc["campus_run_study"]
        and "grid_operator" in desc["campus_run_study"]
    )
    assert "tap_hours_moved" in desc["campus_get_study"]


@pytest.mark.parametrize(
    "tool, args, function, expected",
    [
        ("campus_get_library", {"project_id": "Chat Hub"}, "get_library", ()),
        (
            "campus_set_library",
            {"project_id": "Chat Hub", "yaml": "discount_rate: {}"},
            "save_library",
            ("discount_rate: {}",),
        ),
        ("campus_get_investment", {"project_id": "Chat Hub"}, "get_investment", ()),
    ],
)
def test_each_library_dispatcher_resolves_the_project_and_calls_its_service_function(
    hub, monkeypatch, tool, args, function, expected
):
    calls = []
    monkeypatch.setattr(ce, function, lambda *a: calls.append(a) or {"ok": True})
    assert chat_tools.DISPATCHERS[tool](**args) == {"ok": True}
    (call,) = calls
    project, *rest = call
    assert isinstance(project, Project) and project.name == "Chat Hub"
    assert tuple(rest) == expected


# --------------------------------------------------------------------------
# the joint optimisation (plan C12): a read tool, no start and no cancel
# --------------------------------------------------------------------------


def test_the_milp_read_tool_is_registered_routed_and_read_tiered_and_names_the_start_and_cancel_tools():
    names = {t["name"] for t in TOOLS}
    assert "campus_get_milp" in names
    assert TOOL_ROUTES["campus_get_milp"] == ["_service_call_"]
    assert callable(chat_tools.DISPATCHERS["campus_get_milp"])
    assert safety_tier_for("campus_get_milp") == "read"
    schema = {t["name"]: t["input_schema"] for t in TOOLS}
    assert schema["campus_get_milp"]["required"] == ["project_id"]
    # GRIDCODE-CHAT-1 (owner, 2026-10-27) supersedes plan C12: start and cancel are chat tools,
    # the start behind a confirmation card.
    assert {n for n in names if n.startswith("campus_") and "milp" in n} == {
        "campus_get_milp",
        "campus_milp_status",
        "campus_start_milp",
        "campus_cancel_milp",
    }
    desc = {t["name"]: t["description"] for t in TOOLS}["campus_get_milp"]
    assert desc.rstrip().endswith("Safety: read.")
    assert "campus_start_milp" in desc and "confirms a card" in desc
    assert (
        "inverter" in desc
        and "not quotes" in desc
        and "stale" in desc
        and "fallback" in desc
    )


def test_the_milp_read_dispatcher_resolves_the_project_and_calls_get_milp(
    hub, monkeypatch
):
    calls = []
    monkeypatch.setattr(ce, "get_milp", lambda *a: calls.append(a) or {"ok": True})
    assert chat_tools.DISPATCHERS["campus_get_milp"](project_id="Chat Hub") == {
        "ok": True
    }
    (call,) = calls
    assert (
        isinstance(call[0], Project) and call[0].name == "Chat Hub" and len(call) == 1
    )


def test_the_copilot_quotes_a_re_checked_value_with_its_own_hour_and_case():
    desc = {t["name"]: t["description"] for t in TOOLS}["campus_get_investment"]
    for field in (
        "worst_period_with_measures",
        "worst_hour_with_measures",
        "worst_case_with_measures",
    ):
        assert field in desc
    assert "not the as-is worst hour" in desc


def test_the_copilot_says_least_cost_choice_rather_than_the_plans_step_name():
    desc = {t["name"]: t["description"] for t in TOOLS}["campus_get_milp"]
    assert "call it the least-cost choice, not C8" in desc
    assert "after the warm start" in desc


def test_the_equipment_schedule_tool_is_a_read_and_serves_the_route_payload(
    hub, monkeypatch
):
    """DC review 09b: one source with GET .../equipment-schedule."""
    from services import equipment_schedule

    assert TOOL_ROUTES["campus_equipment_schedule"] == ["_service_call_"]
    assert safety_tier_for("campus_equipment_schedule") == "read"
    desc = {t["name"]: t["description"] for t in TOOLS}["campus_equipment_schedule"]
    assert (
        desc.rstrip().endswith("Safety: read.")
        and "missing" in desc
        and "assumptions" in desc
    )
    calls = []
    monkeypatch.setattr(
        equipment_schedule,
        "for_project",
        lambda p: (
            calls.append(p)
            or {"rows": [], "assumptions": [], "missing": ["m"], "stale": False}
        ),
    )
    out = chat_tools.DISPATCHERS["campus_equipment_schedule"](project_id="Chat Hub")
    assert out["missing"] == ["m"]
    (p,) = calls
    assert isinstance(p, Project) and p.name == "Chat Hub"
