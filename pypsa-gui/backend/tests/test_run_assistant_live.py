"""Offline contracts for independent runs sharing the live spend ledger."""

import os

import pytest

from tools.live_spend import CapReached, Ledger, MeteredClient


MODEL = "claude-sonnet-5"


def test_other_process_reservation_stays_booked_without_blocking_own_process(
    monkeypatch,
    tmp_path,
):
    ledger = Ledger(1.0, tmp_path / "spend.json")
    monkeypatch.setattr(os, "getpid", lambda: 99)
    foreign = ledger.reserve(MODEL, 10, 10, "foreign")
    monkeypatch.setattr(os, "getpid", lambda: 100)

    assert ledger.summary()["own_unsettled"] == 0
    own = ledger.reserve(MODEL, 10, 10, "own")
    assert own != foreign
    summary = ledger.summary()
    assert summary["unsettled"] == 2
    assert summary["own_unsettled"] == 1
    assert summary["booked_usd"] > 0


def test_own_unsettled_reservation_blocks_next_send(monkeypatch, tmp_path):
    ledger = Ledger(1.0, tmp_path / "spend.json")
    monkeypatch.setattr(os, "getpid", lambda: 100)
    own = ledger.reserve(MODEL, 10, 10, "one")
    with pytest.raises(CapReached, match="unsettled"):
        ledger.reserve(MODEL, 10, 10, "two")
    ledger.settle(own, {"input_tokens": 10, "output_tokens": 10})
    assert ledger.reserve(MODEL, 10, 10, "three")


def test_provider_reported_overage_stays_booked_and_prevents_new_reservation(tmp_path):
    ledger = Ledger(0.01, tmp_path / "spend.json")
    first = ledger.reserve(MODEL, 10, 10, "one")
    ledger.settle(first, {"input_tokens": 100_000, "output_tokens": 100_000})
    assert ledger.summary()["booked_usd"] > 0.01
    with pytest.raises(CapReached, match="cap"):
        ledger.reserve(MODEL, 10, 10, "two")


def test_live_openai_builds_the_app_preset_and_uses_its_wire(monkeypatch):
    import json
    import httpx
    from harness.protocol import LLMRequest
    from tools.run_assistant_live import _live_profile, _live_provider

    profile = _live_profile("openai", "gpt-6.1-sol")
    assert profile.key_env
    monkeypatch.setenv(profile.key_env, "synthetic-test-key")
    requests = []

    def handle(request):
        requests.append((request.url.path, json.loads(request.content)))
        return httpx.Response(
            200,
            content=b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
            b"data: [DONE]\n\n",
        )

    request = LLMRequest(
        model=profile.model,
        max_tokens=64,
        system_blocks=[],
        tools=[],
        tools_stable=False,
        messages=[{"role": "user", "content": "Show this synthetic template"}],
        history_stable_anchor=None,
    )
    with httpx.Client(transport=httpx.MockTransport(handle)) as transport:
        events = list(_live_provider(profile, transport).stream(request))
    assert any(event.type == "message_done" for event in events)
    assert len(requests) == 1
    endpoint, payload = requests[0]
    assert endpoint == "/v1/chat/completions"
    assert payload["max_completion_tokens"] == 64
    assert "max_tokens" not in payload


def test_live_anthropic_builds_the_existing_sdk_path():
    from harness.providers.anthropic import AnthropicProvider
    from tools.run_assistant_live import _live_profile, _live_provider

    offline_client = object()
    profile = _live_profile("anthropic", None)
    provider = _live_provider(profile, offline_client)
    assert profile.model == "claude-sonnet-5"
    assert provider.__dict__ == AnthropicProvider(offline_client).__dict__


def test_openai_bills_the_whole_request_at_the_documented_long_context_rate():
    from tools.live_spend import actual_cost, worst_cost

    usage = {
        "input_tokens": 220_000,
        "cache_read_input_tokens": 60_000,
        "cache_creation_input_tokens": 10_000,
        "output_tokens": 1000,
    }
    assert actual_cost("gpt-6-astra", usage, wire="openai") == (
        220_000 * 20_000 + 60_000 * 2000 + 10_000 * 25_000 + 1000 * 75_000
    )
    assert worst_cost("gpt-6-astra", 1_050_000, 1000, wire="openai") == (
        1_050_000 * 25_000 + 1000 * 75_000
    )


def test_metered_openai_reserves_before_send_and_settles_normalized_usage(tmp_path):
    import httpx
    from tools.run_assistant_live import _MeteredOpenAI

    ledger = Ledger(1.0, tmp_path / "spend.json")
    requests = []

    def handle(request):
        assert ledger.summary()["own_unsettled"] == 1
        requests.append(request)
        return httpx.Response(
            200,
            content=b'data: {"usage":{"prompt_tokens":30,"prompt_tokens_details":{"cached_tokens":8},"completion_tokens":7}}\n\n'
            b"data: [DONE]\n\n",
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        wrapper = _MeteredOpenAI(client, ledger, "ordinary")
        with pytest.raises(CapReached, match="confirmed"):
            with wrapper.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                json={"model": "unpriced", "max_tokens": 50},
                headers={},
            ):
                pass
        assert not requests
        with wrapper.stream(
            "POST",
            "https://api.openai.com/v1/chat/completions",
            json={"model": "gpt-6-luna", "max_tokens": 50},
            headers={},
        ) as reply:
            assert len(list(reply.iter_lines())) >= 2
    assert len(requests) == 1
    assert ledger.summary()["own_unsettled"] == 0
    assert wrapper.reported[0]["input_tokens"] == 22
    assert wrapper.reported[0]["cache_read_input_tokens"] == 8


def test_metered_openai_cut_stream_keeps_its_reservation(tmp_path):
    import httpx
    from tools.run_assistant_live import _MeteredOpenAI

    ledger = Ledger(1.0, tmp_path / "spend.json")
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"data: {}\n"),
        )
    ) as client:
        wrapper = _MeteredOpenAI(client, ledger, "ordinary")
        with wrapper.stream(
            "POST",
            "https://api.openai.com/v1/responses",
            json={"model": "gpt-6-luna", "max_output_tokens": 50},
            headers={},
        ) as reply:
            list(reply.iter_lines())
    assert ledger.summary()["own_unsettled"] == 1
    assert not wrapper.reported


def test_scenario_ledger_loads_each_team_file_once(tmp_path):
    import json
    from tools.run_assistant_live import _read_scenarios

    legacy = tmp_path / "legacy.json"
    teams = tmp_path / "teams"
    teams.mkdir()
    for path, name in (
        (legacy, "old"),
        (teams / "codex-c.json", "c-projects"),
        (teams / "codex-a.json", "a-engineering"),
    ):
        path.write_text(json.dumps({"scenarios": [{"id": name}]}))
    assert [case["id"] for case in _read_scenarios(legacy, teams)] == [
        "old",
        "a-engineering",
        "c-projects",
    ]
    (teams / "codex-b.json").write_text(json.dumps({"scenarios": [{"id": "old"}]}))
    with pytest.raises(ValueError, match="duplicate"):
        _read_scenarios(legacy, teams)


def test_turn_expectations_use_the_template_table_and_count_real_cards():
    from tools.run_assistant_live import _judge_turn

    before = {"generators": {"solar": {"p_nom": 10}}}
    expected = {
        "card": False,
        "unchanged": True,
        "contains": ["MW"],
        "table_value": ["generators", "solar", "p_nom"],
    }
    out = {"text": "The template shows 10 MW.", "events": []}
    assert _judge_turn(expected, out, before, before)["status"] == "pass"
    assert (
        _judge_turn(
            expected, {**out, "text": "The template shows 100 MW."}, before, before
        )["status"]
        == "fail"
    )
    card = {"text": out["text"], "events": [["tool_pending_confirmation", {}]]}
    assert _judge_turn(expected, card, before, before)["status"] == "fail"
    assert _judge_turn(expected, out, before, {})["status"] == "fail"
    assert _judge_turn({}, out, before, before)["status"] == "manual"


def test_metered_responses_completion_settles_with_responses_usage(tmp_path):
    import httpx
    from tools.run_assistant_live import _MeteredOpenAI

    ledger = Ledger(1.0, tmp_path / "spend.json")
    event = (
        b'data: {"type":"response.completed","response":{"usage":{"input_tokens":8,'
        b'"input_tokens_details":{"cached_tokens":3},"output_tokens":2}}}\n\n'
    )
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=event),
        )
    ) as client:
        wrapper = _MeteredOpenAI(client, ledger, "ordinary")
        with wrapper.stream(
            "POST",
            "https://api.openai.com/v1/responses",
            json={"model": "gpt-6-luna", "max_output_tokens": 50},
            headers={},
        ) as reply:
            list(reply.iter_lines())
    assert ledger.summary()["own_unsettled"] == 0
    assert wrapper.reported[0]["input_tokens"] == 5
    assert wrapper.reported[0]["cache_read_input_tokens"] == 3


def test_paid_cli_stops_before_building_a_provider_during_the_hold(monkeypatch, capsys):
    import sys
    from tools import run_assistant_live

    def unexpected(*args, **kwargs):
        pytest.fail("a provider was built during the paid-run hold")

    monkeypatch.setattr(run_assistant_live, "_live_provider", unexpected)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_assistant_live.py",
            "--provider",
            "openai",
            "--cap-usd",
            "1",
            "--only",
            "c-project-scope",
        ],
    )
    with pytest.raises(SystemExit) as refused:
        run_assistant_live.main()
    assert refused.value.code == 2
    assert "Paid assistant runs are on hold" in capsys.readouterr().err


def test_runner_re_raises_cap_swallowed_by_harness_error_frame(tmp_path):
    """A rendered provider error must still stop the scripted runner."""
    from tools.run_assistant_live import _raise_if_blocked

    ledger = Ledger(1.0, tmp_path / "spend.json")
    client = MeteredClient(object(), ledger, case="offline", count=lambda _: 10)
    with pytest.raises(CapReached, match="confirmed"):
        client.messages.create(
            model="unpriced", max_tokens=10, messages=[]
        )
    with pytest.raises(CapReached, match="confirmed"):
        _raise_if_blocked(client)


def test_probe_client_uses_factory_probe_key_and_disables_retries(monkeypatch):
    from tools import run_assistant_live

    profile = run_assistant_live._live_profile("anthropic", None)
    seen = {}

    class FakeClient:
        def with_options(self, **options):
            seen["options"] = options
            return self

    def factory(_profile):
        seen["key"] = os.environ.get("ANTHROPIC_API_KEY")
        return FakeClient(), None

    from harness.providers import wiring

    monkeypatch.setattr(wiring, "_anthropic_client_for_profile", factory)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ambient-key")
    assert run_assistant_live._probe_anthropic_client(profile, "probe-key")
    assert seen == {"key": "probe-key", "options": {"max_retries": 0}}
    assert os.environ["ANTHROPIC_API_KEY"] == "ambient-key"


def test_report_factory_context_routes_the_pinned_profile_to_the_metered_provider():
    from dataclasses import replace

    from routers import report_jobs
    from tools import run_assistant_live

    profile = run_assistant_live._live_profile("anthropic", None)
    persisted_profile = replace(profile)
    metered = object()
    with run_assistant_live._report_provider_context(profile, metered):
        assert report_jobs._provider_or_400(persisted_profile) is metered
        assert report_jobs._provider_or_400(persisted_profile) is metered


def test_report_context_reuses_metered_report_wrapper_across_turns(tmp_path):
    from tools import run_assistant_live
    from tools.live_spend import Ledger, MeteredClient
    from harness.providers.anthropic import AnthropicProvider

    profile = run_assistant_live._live_profile("anthropic", None)
    meter = MeteredClient(object(), Ledger(1, tmp_path / "spend.json"), case="turn")
    provider = AnthropicProvider(meter)
    with run_assistant_live._report_provider_context(profile, provider) as report_meter:
        first = report_meter
    with run_assistant_live._report_provider_context(profile, provider, first) as second:
        assert second is first
        assert run_assistant_live._report_provider_context


def test_report_factory_context_refuses_unexpected_profile_and_restores_factory():
    from services import chat_service
    from routers import report_jobs
    from tools import run_assistant_live

    profile = run_assistant_live._live_profile("anthropic", None)
    unexpected = run_assistant_live._live_profile("anthropic", "claude-haiku-5-5")
    original = chat_service._provider_for_profile
    with run_assistant_live._report_provider_context(profile, object()):
        with pytest.raises(ValueError, match="pinned report profile"):
            report_jobs._provider_or_400(unexpected)
    assert chat_service._provider_for_profile is original


@pytest.mark.parametrize("preset", ["anthropic", "openai"])
def test_qa_profile_binding_persists_and_binds_both_wires(monkeypatch, preset):
    from types import SimpleNamespace

    from tools import run_assistant_live

    profile = run_assistant_live._live_profile(
        preset, "gpt-6.1-sol" if preset == "openai" else None
    )
    saved = {}
    monkeypatch.setattr(
        run_assistant_live.llm_config,
        "save_profiles",
        lambda profiles, active_id, choosing: saved.update(
            profiles=profiles, active_id=active_id, choosing=choosing
        ),
    )
    session = SimpleNamespace(profile_id=None, bound_wire=None)

    run_assistant_live._bind_qa_profile(profile, session)

    assert saved == {
        "profiles": [profile],
        "active_id": profile.id,
        "choosing": True,
    }
    assert (session.profile_id, session.bound_wire) == (profile.id, profile.wire)


def test_report_job_drain_waits_for_terminal_status_and_leaves_unknown_blocked(monkeypatch):
    from tools import run_assistant_live

    states = iter([
        {"report_job": {"status": "running"}},
        {"report_job": {"status": "done"}},
    ])
    monkeypatch.setattr(
        "routers.report_jobs._state", lambda: next(states)
    )
    assert run_assistant_live._drain_report_job(timeout=1) == "done"

    monkeypatch.setattr("routers.report_jobs._state", lambda: {"report_job": {"status": "mystery"}})
    assert run_assistant_live._drain_report_job(timeout=1) == "mystery"


def test_disagreement_reconciles_turn_usage_separately_from_report_usage():
    from tools.run_assistant_live import disagreement

    record = {
        "id": "offline",
        "turns": [{"usage": {"input_tokens": 2, "output_tokens": 1}}],
        "turn_api_usage": [{"input_tokens": 2, "output_tokens": 1}],
        "api_usage": [
            {"input_tokens": 2, "output_tokens": 1},
            {"input_tokens": 9, "output_tokens": 4},
        ],
    }
    assert disagreement(record) is None


def test_offline_report_start_receives_the_same_metered_provider(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from routers import report_jobs
    from tools import run_assistant_live

    profile = run_assistant_live._live_profile("anthropic", None)
    metered = object()
    seen = {}

    monkeypatch.setattr(
        report_jobs,
        "start_report_job",
        lambda **kwargs: seen.update(kwargs) or "offline-report",
    )
    monkeypatch.setattr(report_jobs, "_state", lambda: {})
    monkeypatch.setattr(report_jobs.PyPSAService, "get_solver_state_lock", lambda: object())
    project = SimpleNamespace(
        name="offline-project", directory=tmp_path, uuid="offline-project-id"
    )
    with run_assistant_live._report_provider_context(profile, metered):
        provider = report_jobs._provider_or_400(profile)
        report_id = report_jobs._start(
            project,
            user_id="offline-user",
            evidence=object(),
            figure_pngs={},
            profile=profile,
            provider=provider,
        )

    assert report_id == "offline-report"
    assert seen["provider"] is metered
    assert seen["profile"] is profile
