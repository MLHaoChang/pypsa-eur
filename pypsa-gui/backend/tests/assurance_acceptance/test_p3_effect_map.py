"""Every released effectful operation has a guard and a postcondition
(assistant assurance issue 11, slice S1: A3.5, A6.6, A7.7; GK B (77) S1).

`harness.effect_map.EFFECTS` is total over the catalogue's effectful tools,
including the legacy read-tier exports and the execution tiers; the required
guard is keyed on it, runs before the courtesy validator, and checks the
schema the provider is sent.
"""

from __future__ import annotations

import types
import uuid

import pytest

from harness import catalogue, effect_map, guards, outcomes
from harness.session import ChatSession
from services import chat_tools

EFFECT_TIERS = {"write", "destructive", "execution", "execution_long_running"}


def _tier(name):
    return catalogue.safety_tier_for(name)


# ── Totality (A7.7 per-operation mapping) ────────────────────────────────────


def test_the_map_is_exactly_the_effect_tiers_plus_the_legacy_exports():
    effect_tier = {
        t["name"] for t in catalogue.TOOLS if _tier(t["name"]) in EFFECT_TIERS
    }
    assert set(effect_map.EFFECTS) == effect_tier | effect_map.READ_TIER_EFFECTS


def test_the_read_tier_overrides_are_exactly_the_four_legacy_exports():
    read_mapped = {n for n in effect_map.EFFECTS if _tier(n) == "read"}
    assert read_mapped == {
        "export_network_nc",
        "export_csv_bundle",
        "export_excel",
        "export_matpower",
    }
    assert read_mapped == effect_map.READ_TIER_EFFECTS


def test_every_operation_has_a_known_postcondition_with_its_adapter():
    for name, kind in effect_map.EFFECTS.items():
        assert kind in effect_map.POSTCONDITIONS, name
        if kind != "unverified":
            assert name in effect_map.ADAPTERS[kind], name


def test_the_stronger_postconditions_match_the_outcome_sets():
    by_kind = {
        k: {n for n, v in effect_map.EFFECTS.items() if v == k}
        for k in effect_map.POSTCONDITIONS
    }
    assert by_kind["read_back"] == set(
        outcomes.ROW_WRITE_TOOLS
        | outcomes.SERIES_TOOLS
        | outcomes.PENDING_TOOLS
        | outcomes.STORE_TOOLS
        | outcomes.CAMPUS_FILE_TOOLS
        | outcomes.UPLOAD_EXPORT_TOOLS
        | outcomes.DERIVED_EXPORT_TOOLS
        | outcomes.REPORTS_STORE_TOOLS
        | outcomes.REPORT_JOB_TOOLS
        | outcomes.SOLVE_QUEUE_TOOLS
        | outcomes.GRID_CODE_TOOLS
        | outcomes.GRIDSPINE_TOOLS
        | outcomes.CAMPUS_JOB_TOOLS
        | outcomes.PROJECT_LIFECYCLE_TOOLS
        | outcomes.NETWORK_EDIT_TOOLS
        | outcomes.LIBRARY_ITEM_TOOLS
        | outcomes.UPLOAD_STORE_TOOLS
        | outcomes.PLAN_STORE_TOOLS
        | outcomes.DECISION_STUDY_TOOLS
        | outcomes.GRID_COMPLIANCE_TOOLS
    )
    assert by_kind["snapshot"] == set(outcomes.SNAPSHOT_TOOLS)
    # wait_for_job reads a job; it has no effect of its own, so no row.
    assert by_kind["job"] == set(outcomes.JOB_TOOLS) - {"wait_for_job"}
    assert "wait_for_job" not in effect_map.EFFECTS


def test_every_mapped_operation_has_a_required_guard_and_nothing_else_does():
    assert set(guards.REQUIRED_GUARDS) == set(effect_map.EFFECTS)
    assert all(guards.REQUIRED_GUARDS[n] for n in effect_map.EFFECTS)


def test_the_report_lists_every_operation_once():
    rows = effect_map.report()
    assert [r[0] for r in rows] == sorted(effect_map.EFFECTS)
    assert all(kind == effect_map.EFFECTS[name] for name, _tier_, kind in rows)


# ── A fragment declares its own rows (RETRO-FRAG-1) ──────────────────────────


def _fragment(tools, effects=None, name="harness.catalogue_tools.fake"):
    mod = types.ModuleType(name)
    mod.TOOLS = [{"name": n, "input_schema": {"type": "object"}} for n in tools]
    if effects is not None:
        mod.EFFECTS = effects
    return mod


def _tiers(**tiers):
    return lambda n: tiers.get(n, "read")


def test_every_fragment_spliced_or_appended_declares_its_effect_tools():
    assert catalogue._FRAGMENTS.spliced  # the spliced families are included
    for mod in catalogue._FRAGMENTS.modules.values():
        effect = {t["name"] for t in mod.TOOLS if _tier(t["name"]) in EFFECT_TIERS}
        assert effect <= set(getattr(mod, "EFFECTS", {})), mod.__name__


def test_a_fragment_effect_tool_without_a_row_refuses_the_import():
    mod = _fragment(["new_write"])
    with pytest.raises(
        effect_map.EffectMapError, match="fake.*new_write.*no EFFECTS row"
    ):
        effect_map.build(mod.TOOLS, [mod], _tiers(new_write="write"))


def test_a_fragment_execution_tool_without_a_row_refuses_the_import():
    mod = _fragment(["new_job"], {})
    with pytest.raises(effect_map.EffectMapError, match="new_job"):
        effect_map.build(mod.TOOLS, [mod], _tiers(new_job="execution_long_running"))


def test_a_row_for_another_tool_refuses_the_import():
    mod = _fragment(["a"], {"a": "unverified", "b": "unverified"})
    with pytest.raises(effect_map.EffectMapError, match=r"\['b'\]"):
        effect_map.build(mod.TOOLS, [mod], _tiers(a="write"))


@pytest.mark.parametrize("kind", ["verified", "read_back", "snapshot", "job"])
def test_an_unknown_or_unbacked_postcondition_refuses_the_import(kind):
    mod = _fragment(["a"], {"a": kind})
    with pytest.raises(effect_map.EffectMapError, match="'a'"):
        effect_map.build(mod.TOOLS, [mod], _tiers(a="write"))


def test_a_declared_row_is_used_and_a_read_tool_may_opt_in():
    mod = _fragment(["a", "r"], {"a": "unverified", "r": "unverified"})
    built = effect_map.build(mod.TOOLS, [mod], _tiers(a="write"))
    assert built == {"a": "unverified", "r": "unverified"}


def test_a_monolith_tool_gets_its_default_from_the_tier():
    tools = [{"name": n} for n in ("w", "x", "r", "bulk_update_components")]
    built = effect_map.build(
        tools,
        [],
        _tiers(w="destructive", x="execution", bulk_update_components="write"),
    )
    assert built == {
        "w": "unverified",
        "x": "unverified",
        "bulk_update_components": "read_back",
    }


# ── The guard runs on the map (A3.5) ─────────────────────────────────────────


def _call(monkeypatch, tool, args, *, session=None):
    from harness.loop import dispatch_tool_call

    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_MODE", "disabled")
    session = session or ChatSession()
    frames, collector = [], []
    for event, data in dispatch_tool_call(
        session,
        {"id": uuid.uuid4().hex, "name": tool, "input": args},
        collector,
        guided=True,
    ):
        frames.append((event, data))
        if event == "tool_pending_confirmation":
            session.record_decision(data["confirmation_token"], "approve")
    return frames, collector


def _kinds(frames):
    return [d["error_kind"] for e, d in frames if e == "tool_error"]


@pytest.fixture
def handler_calls(monkeypatch):
    calls: list[tuple[str, dict]] = []

    def stub(name):
        monkeypatch.setitem(
            chat_tools.DISPATCHERS, name, lambda **kw: calls.append((name, kw)) or {}
        )

    return calls, stub


def _boom(args):
    raise RuntimeError("guard broke")


@pytest.mark.parametrize("tool", sorted(effect_map.READ_TIER_EFFECTS))
def test_a_legacy_export_is_guarded(monkeypatch, tool):
    # Their offered schema takes no arguments, so the schema guard passes `{}`;
    # what changed is that the read tier no longer skips the required path.
    assert guards.REQUIRED_GUARDS[tool]
    assert guards.check(tool, {}, "read") is None
    monkeypatch.setitem(guards.REQUIRED_GUARDS, tool, (lambda a: "no",))
    assert guards.check(tool, {}, "read")[0] == guards.GUARD_FAILED
    monkeypatch.delitem(guards.REQUIRED_GUARDS, tool)
    assert guards.check(tool, {}, "read")[0] == guards.GUARD_FAILED


def test_a_legacy_export_whose_guard_raises_never_reaches_its_handler(
    monkeypatch, baseline, handler_calls
):
    calls, stub = handler_calls
    stub("export_csv_bundle")
    monkeypatch.setitem(guards.REQUIRED_GUARDS, "export_csv_bundle", (_boom,))
    frames, collector = _call(monkeypatch, "export_csv_bundle", {})
    assert calls == []
    assert _kinds(frames) == [guards.GUARD_FAILED]
    assert collector[-1]["is_error"] is True


@pytest.mark.parametrize(
    "tool, bad",
    [
        ("run_sensitivity_sweep", {"baseline_project_id": "p"}),  # cases missing
        ("generate_report", {"title": 3}),
        ("solve_queue_enqueue", {"project_id": "p", "rerun_current": "yes"}),
    ],
)
def test_an_execution_tool_with_bad_args_is_denied(tool, bad):
    assert guards.check(tool, bad, _tier(tool))[0] == guards.GUARD_FAILED


def test_an_execution_tool_with_bad_args_never_reaches_its_handler(
    monkeypatch, baseline, handler_calls
):
    calls, stub = handler_calls
    stub("generate_report")
    frames, _ = _call(monkeypatch, "generate_report", {"title": 3})
    assert calls == []
    assert _kinds(frames) == [guards.GUARD_FAILED]


def test_a_read_tool_without_effects_is_not_checked():
    assert guards.check("get_network_summary", {"anything": 1}, "read") is None


# ── The required guard comes before the courtesy validator (GK B S1.2) ───────


@pytest.mark.parametrize("courtesy", ["passes", "raises"])
def test_no_courtesy_validator_overrides_a_required_denial(
    monkeypatch, baseline, handler_calls, courtesy
):
    calls, stub = handler_calls
    stub("bulk_update_components")
    seen = []

    def validator(args):
        seen.append(args)
        if courtesy == "raises":
            raise RuntimeError("courtesy broke")
        return None

    monkeypatch.setitem(
        chat_tools.PRE_DISPATCH_VALIDATORS, "bulk_update_components", validator
    )
    frames, _ = _call(
        monkeypatch,
        "bulk_update_components",
        {"component_class": "Generator", "names": "G1", "updates": {}},
    )
    assert calls == []
    assert _kinds(frames) == [guards.GUARD_FAILED]
    # The required guard denied first: the courtesy check never ran.
    assert seen == []


def test_the_required_guard_runs_before_the_courtesy_validator(
    monkeypatch, baseline, handler_calls
):
    """A call both would refuse reads the required denial, not invalid_tool_args."""
    calls, stub = handler_calls
    stub("bulk_update_components")
    monkeypatch.setitem(
        chat_tools.PRE_DISPATCH_VALIDATORS,
        "bulk_update_components",
        lambda a: "courtesy no",
    )
    frames, _ = _call(
        monkeypatch,
        "bulk_update_components",
        {"component_class": "Generator", "names": "G1", "updates": {}},
    )
    assert calls == []
    assert _kinds(frames) == [guards.GUARD_FAILED]


# ── A6.6: the schema offered this turn, on every path ────────────────────────


def test_the_guard_checks_the_schema_each_provider_is_sent():
    from harness.providers import openai_compat

    by_name = {t["name"]: t for t in catalogue.TOOLS}
    sent = {
        f["function"]["name"]: f["function"]["parameters"]
        for f in openai_compat._to_openai_tools(list(by_name.values()))
    }
    for name in effect_map.EFFECTS:
        # Anthropic is sent `input_schema` itself; OpenAI-compatible endpoints
        # (the provider-switch path) are sent the same object as `parameters`.
        assert guards.schema_for(name) is by_name[name]["input_schema"]
        assert sent[name] is by_name[name]["input_schema"]


def test_a_turn_offers_the_very_schema_objects_the_guard_checks():
    """The offer is a filter over catalogue entries (loop._offer_for_role), so
    the schema sent this turn is the object the guard validates against."""
    from harness import loop

    offered = loop._offer_for_role(ChatSession(), list(catalogue.TOOLS), None)
    by_name = {t["name"]: t for t in offered}
    assert set(effect_map.EFFECTS) <= set(by_name)  # an owner is offered them all
    for name in effect_map.EFFECTS:
        if name in by_name:
            assert by_name[name]["input_schema"] is guards.schema_for(name), name


def test_the_guard_denies_before_task_admission(monkeypatch, baseline, handler_calls):
    """A call a task governs is still guarded: admission never sees it."""
    from services import assistant_tasks

    calls, stub = handler_calls
    stub("bulk_update_components")
    admitted = []
    monkeypatch.setattr(
        assistant_tasks, "governs", lambda *a, **k: admitted.append(a) or True
    )
    frames, _ = _call(
        monkeypatch,
        "bulk_update_components",
        {"component_class": "Generator", "names": "G1", "updates": {}},
    )
    assert calls == [] and admitted == []
    assert _kinds(frames) == [guards.GUARD_FAILED]


def test_a_backed_stronger_row_is_accepted():
    """A fragment may claim `read_back` for a tool its adapter really reads back."""
    mod = _fragment(["bulk_update_components"], {"bulk_update_components": "read_back"})
    built = effect_map.build(mod.TOOLS, [mod], _tiers(bulk_update_components="write"))
    assert built == {"bulk_update_components": "read_back"}


def test_an_unmapped_name_of_an_effect_tier_still_needs_the_guard():
    assert effect_map.is_effect("no_such_tool", "destructive") is True
    assert effect_map.is_effect("no_such_tool", "execution") is True
    assert effect_map.is_effect("no_such_tool", "read") is False
    assert effect_map.is_effect("export_excel", "read") is True


def test_the_report_script_prints_every_operation():
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parents[2]
    out = subprocess.run(
        [sys.executable, "-m", "harness.effect_map"],
        cwd=backend,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    ).stdout.splitlines()
    assert out[-1].startswith(f"# {len(effect_map.EFFECTS)} effectful operations")
    assert len(out) == len(effect_map.EFFECTS) + 1
