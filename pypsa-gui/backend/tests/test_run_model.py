# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""A background run uses the model of the chat that started it."""

# ruff: noqa: F811 -- imported pytest fixtures
from __future__ import annotations

import collections
import copy
import json
from types import SimpleNamespace

import pytest

from harness import budget as harness_budget
from harness import research, run_explore, run_loops, run_model, run_report
from harness import runner as harness_runner
from harness import session as harness_session
from harness.protocol import ProviderError
from harness.providers import wiring
from services import (
    assistant_tasks,
    chat_tools,
    llm_config,
    run_envelope,
    run_monitor,
)
from services.reports import revisions
from tests.test_assistant_tasks_study_brief import (  # noqa: F401
    baseline,
    helpers_state,
    session,
)
from tests.test_harness_envelope import BLOCK, granted, profile  # noqa: F401
from tests.test_harness_envelope_atomic import eh  # noqa: F401
from tests.test_harness_immutable_solve import held_queue  # noqa: F401
from tests.test_harness_l2_loop import cap, infeasible  # noqa: F401
from tests.test_harness_revision_drafts import (  # noqa: F401
    Provider,
    ask,
    comment_of,
    drive,
    made,
    para,
    reply,
    rows,
)
from tests.test_harness_run_loops import USAGE, Script, go, record_of, say
from tests.test_harness_run_skeleton import site  # noqa: F401
from tests.test_harness_runner import detached  # noqa: F401


def overloaded(request):
    raise ProviderError("rate_limited", "Too many requests.")


RATE = {
    "input_tokens": 1.0,
    "cache_read_tokens": 0.1,
    "cache_create_tokens": 1.25,
    "output_tokens": 5.0,
}


def _profile(pid, **overrides):
    return llm_config.LLMProfile(
        **{
            "id": pid,
            "label": f"Model {pid}",
            "preset": "custom",
            "wire": "openai",
            "base_url": f"http://{pid}.invalid/v1",
            "model": f"{pid}-model",
            "tools": True,
            "vision": False,
            "auth": "none",
            "fallback_model": None,
            "max_output_tokens": None,
            **overrides,
        }
    )


@pytest.fixture
def models(monkeypatch, tmp_path):
    """The chat's model and another one, which is chosen in Settings. Each has
    its own address; `asked` lists the address of every provider built, and
    `scripts` what the stand-in at each address answers."""
    monkeypatch.setattr(
        llm_config, "profiles_path", lambda: tmp_path / "llm-profiles.json"
    )
    monkeypatch.setenv(
        "PYPSA_GUI_MODEL_RATES_EUR", json.dumps({"chat": RATE, "other": RATE})
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key")
    both = [_profile("chat"), _profile("other")]
    llm_config.save_profiles(both, "other", choosing=True)
    asked, scripts = [], collections.defaultdict(Script)

    def build(profile, client=None):
        asked.append(profile.base_url or "the built-in address")
        return scripts[profile.id], None

    monkeypatch.setattr(wiring, "_provider_for_profile", build)
    return SimpleNamespace(
        asked=asked,
        scripts=scripts,
        save=lambda *profiles: llm_config.save_profiles(
            list(profiles), "other", choosing=True
        ),
    )


CHAT = "http://chat.invalid/v1"


def test_a_run_asks_only_the_model_of_the_chat_that_started_it(
    session, granted, infeasible, models
):
    session.profile_id = "chat"
    task, path, _ = granted()
    session.profile_id = "other"  # the chat moved on; the run did not
    models.scripts["chat"] = Script(
        cap(55.0), say("Raised it."), say("No case is worth a fork here.")
    )
    record = go(harness_runner.Runner("a"), path, task)
    assert record["run"]["loop"]["rounds"] == 1, record["run"].get("model_problem")
    assert set(models.asked) == {CHAT}
    sent = models.scripts["chat"].requests
    assert len(sent) == 3 and {r.model for r in sent} == {"chat-model"}
    assert not models.scripts["other"].requests


def test_a_run_without_a_chat_model_uses_the_one_chosen_in_settings(models):
    assert run_model.record(None) == {"profile_id": "other", "label": "Model other"}
    old = {"run": {}}  # names no model
    assert run_model.resolve(old).id == "other"
    llm_config.profiles_path().write_text("{not json", encoding="utf-8")
    with pytest.raises(run_model.ModelUnusableError, match="can't be read"):
        run_model.resolve(old)
    assert run_model.record(None) == {}


@pytest.mark.parametrize(
    "stored",
    [
        "chat",
        ["chat"],
        {"label": "x"},
        {"profile_id": None},
        {"profile_id": ["chat"]},
        {"profile_id": {"id": "chat"}},
        {"profile_id": 7},
        {"profile_id": ""},
        {"profile_id": "\ud800"},
        {"profile_id": "x" * 100_000, "label": "y\ud800\n" * 1000},
    ],
)
def test_a_stored_model_that_is_none_of_ours_is_not_used(models, stored):
    task = {"run": {"model": stored}}
    with pytest.raises(run_model.ModelUnusableError) as refused:
        run_model.resolve(task)
    refused.value.cause.encode()  # it can be written and sent
    assert len(refused.value.cause) < 200
    own = harness_session.ChatSession(session_id="run:x")
    run_model.bind(own, task)
    with pytest.raises(llm_config.ProfileNotConfiguredError):
        wiring._resolve_turn_profile(own)


def test_no_run_offers_the_assistant_a_tool_that_asks_a_model_itself():
    from services import run_profiles

    asking = {
        "reconstruct_network_from_image",
        "campus_extract_grid_code",
        "generate_report",
        "regenerate_report_section",
    }
    for name, run_profile in run_profiles.PROFILES.items():
        for stage in run_profile["stages"].values():
            offered = set((stage.get("agent") or {}).get("tools") or ())
            assert not offered & asking, name


def test_a_tool_step_of_a_run_asks_the_runs_model(models):
    own = harness_session.ChatSession(session_id="run:x")
    run_model.bind(own, {"run": {"model": {"profile_id": "chat"}}})
    assert chat_tools.turn_profile().id == "chat"


def test_a_model_deleted_after_the_check_gets_no_request(granted, session, models):
    session.profile_id = "chat"
    task, path, _ = granted()
    runner = harness_runner.Runner("a")
    own = harness_session.ChatSession(session_id="run:x")
    run_model.bind(own, record_of(path))
    models.save(_profile("other"))
    for provider in (runner._round_provider, runner._revision_provider):
        with pytest.raises(llm_config.ProfileNotConfiguredError):
            provider(path, own)
    with pytest.raises(llm_config.ProfileNotConfiguredError):
        research.run_for(path, own, stage="inputs", boot="a", reserving=lambda p: p)
    assert models.asked == []


@pytest.mark.parametrize("gone", ["deleted", "no price", "no key"])
def test_a_run_whose_model_is_gone_stops_unsent_and_goes_on_with_the_chosen_one(
    session, granted, infeasible, models, monkeypatch, gone
):
    session.profile_id = "chat"
    task, path, _ = granted()
    if gone == "deleted":
        models.save(_profile("other"))
        words = "“Model chat”: It was deleted"
    elif gone == "no price":
        models.save(_profile("chat", model="unpriced"), _profile("other"))
        words = "The app has no price for “Model chat”"
    else:
        words = "“Model chat”: It has no key"
        build = wiring._provider_for_profile
        monkeypatch.setattr(
            wiring,
            "_provider_for_profile",
            lambda p, client=None: (
                (None, "missing_api_key") if p.id == "chat" else build(p)
            ),
        )
    record = go(harness_runner.Runner("a"), path, task)
    run = record["run"]
    reason = "model_no_price" if gone == "no price" else "model_unusable"
    assert (run["status"], run["reason"]) == ("needs_user", reason)
    assert run["model_problem"].startswith(words)
    assert run["budget"]["used"]["unmetered"] is False
    assert not any(s.requests for s in models.scripts.values())

    # Resumed without another choice, it stops again and asks nobody.
    def resume(profile_id=None):
        chat_tools.set_acting_user(task_owner(path))
        run_monitor.resume(task["task_id"], session, profile_id)
        return go(harness_runner.Runner("a"), path, task)["run"]

    assert resume()["reason"] == reason
    assert not any(s.requests for s in models.scripts.values())

    models.scripts["other"] = Script(
        cap(55.0), say("Raised it."), say("No case is worth a fork here.")
    )
    run = resume("other")
    assert run["loop"]["rounds"] == 1 and "model_problem" not in run
    assert run["model"]["profile_id"] == "other"
    assert not models.scripts["chat"].requests


def task_owner(path):
    return record_of(path)["owner_id"]


def test_an_edited_model_is_used_at_its_new_address(models):
    task = {"run": {"model": run_model.record("chat")}}
    own = harness_session.ChatSession(session_id="run:x")
    run_model.bind(own, task)
    assert (own.profile_id, own.model) == ("chat", "chat-model")
    models.save(_profile("chat", base_url="http://new.invalid/v1", model="chat-2"))
    run_model.bind(own, task)
    assert wiring._resolve_turn_profile(own).base_url == "http://new.invalid/v1"
    assert own.model == "chat-2"


def test_the_runs_history_fits_the_new_kind_of_connection(models):
    models.save(
        _profile("chat", wire="anthropic", base_url="http://chat.invalid"),
        _profile("other"),
    )
    own = harness_session.ChatSession(session_id="run:x")
    run_model.bind(own, {"run": {"model": {"profile_id": "chat"}}})
    thinking = {"type": "thinking", "thinking": "x", "signature": "y"}
    text = {"type": "text", "text": "kept"}
    own.append_history_message({"role": "assistant", "content": [thinking, text]})
    run_model.bind(own, {"run": {"model": {"profile_id": "chat"}}})
    assert own.messages[-1]["content"] == [thinking, text]
    run_model.bind(own, {"run": {"model": {"profile_id": "other"}}})
    assert own.messages[-1]["content"] == [text]


def test_a_run_without_a_usable_model_asks_nobody(models):
    from harness import loop

    for run in ({"model": {"profile_id": "gone"}}, {}):
        if not run:
            llm_config.profiles_path().write_text("{not json", encoding="utf-8")
        own = harness_session.ChatSession(session_id="run:x")
        run_model.bind(own, {"run": run})
        assert chat_tools.turn_profile() is None
        frames = [name for name, _ in loop.run_turn(own, "hello")]
        assert "error" in frames and models.asked == []


def test_research_uses_the_runs_model_and_names_what_is_missing(
    session, granted, profile, models
):
    block = {**BLOCK, "research": {"allowed": True, "cost_cap_eur": 2.0}}
    profile(block)
    session.profile_id = "chat"
    task, path, _ = granted(envelope=block)
    own = harness_session.ChatSession(session_id="run:" + task["task_id"])
    run_model.bind(own, record_of(path))

    def held(t):
        t["run"]["runner"] = {"lease_owner": "a", "lease_until": 9e12}

    harness_runner._update(path, held)
    out = research.run_for(path, own, stage="inputs", boot="a", reserving=lambda p: p)
    assert out["status"] == "not_available" and set(models.asked) == {CHAT}
    assert not models.scripts["chat"].requests
    [step] = record_of(path)["run"]["research"]["steps"]
    assert step["gaps"] == ["import_tariff"]


def test_a_draft_asks_the_runs_model_or_nobody(made, models):
    path, root, comment = made

    def own(t):
        t["run"]["model"] = {"profile_id": "chat", "label": "Model chat"}

    harness_runner._update(path, own)
    provider = models.scripts["chat"] = Provider(reply(para()))
    ask(path, root, comment)
    drive(harness_runner.Runner("a"), path)
    assert rows(path)[-1]["status"] == "drafted" and set(models.asked) == {CHAT}
    assert provider.requests[-1].model == "chat-model"

    models.asked.clear()
    models.save(_profile("other"))
    other = revisions.add_comment(
        root,
        rows(path)[-1]["report_id"],
        "again",
        revisions.Anchor(section_id="grid", block_index=0),
    )
    ask(path, root, other)
    drive(harness_runner.Runner("a"), path)
    row = rows(path)[-1]
    assert (row["status"], row["error"]) == ("refused", "model_unusable")
    assert comment_of(root, other.comment_id).reasons == [revisions.DRAFT_NO_MODEL]
    assert models.asked == [] and record_of(path)["run"]["status"] == "completed"


def test_the_report_is_written_by_the_runs_model(models, monkeypatch, tmp_path):
    from routers import report_jobs

    path = tmp_path / "t.json"
    step = {"id": "report.1", "native": "report", "status": "pending"}
    task = {
        "task_id": "t",
        "project_id": "p",
        "owner_id": "u",
        "status": "ready",
        "steps": [step],
        "run": {
            "profile": "eh_site@1",
            "status": "running",
            "stage": "report",
            "stages": {"report": {"status": "active"}},
            "model": {"profile_id": "chat", "label": "Model chat"},
        },
    }
    path.write_text(json.dumps(task))
    monkeypatch.setattr(
        chat_tools, "_report_project", lambda: SimpleNamespace(uuid="p")
    )
    monkeypatch.setattr(run_report, "ctx_read", lambda ctx, read: None)
    monkeypatch.setattr(report_jobs, "_evidence_for", lambda *a, **k: ({}, {}))
    used = []
    monkeypatch.setattr(
        report_jobs, "_provider_or_400", lambda p: used.append(p.id) or object()
    )
    monkeypatch.setattr(
        report_jobs, "_start", lambda *a, **k: used.append(k["profile"].id) or "r1"
    )
    ctx = SimpleNamespace(project_uuid="p", write_epoch=1)
    run_report.start(path, ctx, step, instance="a")
    assert used == ["chat", "chat"]

    path.write_text(json.dumps(copy.deepcopy(task)))
    models.save(_profile("other"))
    assert run_report.start(path, ctx, step, instance="a") == "model_unusable"
    assert used == ["chat", "chat"]
    # Stopped as before any other step: Resume can go on with another model.
    stopped = json.loads(path.read_text())
    run = stopped["run"]
    assert (run["status"], run["reason"]) == ("needs_user", "model_unusable")
    assert run["model_problem"] == "“Model chat”: It was deleted"
    assert stopped["steps"][0]["status"] == "pending"
    run_model.choose(run, "other")
    assert run["model"]["profile_id"] == "other" and "model_problem" not in run


@pytest.mark.parametrize("reason", ["envelope_expired", "budget", "user"])
def test_the_chosen_model_outlives_another_stop_at_the_click(
    session, granted, models, monkeypatch, reason
):
    session.profile_id = "chat"
    task, path, _ = granted()
    models.save(_profile("other"))
    run = go(harness_runner.Runner("a"), path, task)["run"]
    assert run["reason"] == "model_unusable"

    def click():
        chat_tools.set_acting_user(task_owner(path))
        run_monitor.resume(task["task_id"], session, "other")
        return record_of(path)["run"]

    if reason == "user":
        chat_tools.set_acting_user(task_owner(path))
        run_monitor.pause(task["task_id"])
    else:
        with monkeypatch.context() as stops:
            stops.setattr(harness_runner, "budget_spent", lambda t: reason == "budget")
            if reason == "envelope_expired":
                stops.setattr(run_envelope, "lapsed", lambda path: True)
                stops.setattr(run_envelope, "end", lambda *a: True)
            run = click()
        assert run["model"]["profile_id"] == "chat" and run["model_problem"]
    assert record_of(path)["run"]["reason"] == reason
    run = click()
    assert run["status"] == "running" and "model_problem" not in run
    assert run["model"]["profile_id"] == "other"


def test_a_resume_asked_for_in_the_chat_takes_the_chats_model(session, granted, models):
    session.profile_id = "chat"
    task, path, _ = granted()
    models.save(_profile("other"))
    go(harness_runner.Runner("a"), path, task)
    session.profile_id = "other"
    chat_tools.set_acting_user(task_owner(path))
    token = chat_tools._CHAT_SESSION.set(session)
    try:
        assistant_tasks.resume_task(task["task_id"])
    finally:
        chat_tools._CHAT_SESSION.reset(token)
    assert record_of(path)["run"]["model"]["profile_id"] == "other"


@pytest.mark.parametrize("stored", [7, ["x"], {"a": 1}, None, "", "\x00\n"])
def test_a_stored_problem_that_is_no_text_is_not_shown(stored):
    assert run_model.problem({"model_problem": stored}) == ""
    assert run_model.problem({"model_problem": "a\nb" + "c" * 900}) == "ab" + "c" * 478


def test_the_model_it_switches_to_needs_a_price_too(models):
    assert run_model.price_known(_profile("chat", fallback_model="other-model"))
    assert not run_model.price_known(_profile("chat", fallback_model="unpriced"))
    # The typed price is the model's own, not the other one's.
    typed = _profile(
        "chat", fallback_model="unpriced", input_price_eur=1, output_price_eur=1
    )
    assert not run_model.price_known(typed)
    models.save(_profile("chat", fallback_model="unpriced"))
    with pytest.raises(run_model.ModelUnusableError) as stop:
        run_model.usable({"run": {"model": run_model.record("chat")}}, None)
    assert stop.value.reason == "model_no_price"
    assert stop.value.cause == (
        "When “Model chat” is overloaded, the app switches to another model, and it "
        "has no price for that one, so it can't keep the run's cost limit"
    )


@pytest.mark.parametrize("reason", ["envelope_expired", "step_failed", None])
def test_a_run_stopped_for_another_reason_keeps_its_model(models, reason):
    own = run_model.record("chat")
    run = {"reason": reason, "model": dict(own)}
    run_model.choose(run, "other")
    assert run["model"] == own


@pytest.mark.parametrize("turn", ["research", "explore", "report"])
def test_a_turn_on_an_unusable_model_stops_the_run(
    session, granted, profile, models, monkeypatch, turn
):
    block = {**BLOCK, "research": {"allowed": True, "cost_cap_eur": 2.0}}
    profile(block)
    session.profile_id = "chat"
    task, path, _ = granted(envelope=block)
    models.save(_profile("other"))
    runner, turns = harness_runner.Runner("a"), []

    def taken(*args, **kwargs):
        turns.append(turn)
        return "waiting"

    monkeypatch.setattr(run_loops, "due", lambda task: False)
    monkeypatch.setattr(research, "due", lambda task: turn == "research")
    monkeypatch.setattr(run_explore, "due", lambda task: turn == "explore")
    monkeypatch.setattr(runner, "_research_turn", taken)
    monkeypatch.setattr(runner, "_explore_turn", taken)
    if turn == "report":
        step = {"id": "report.1", "native": "report", "status": "pending"}
        monkeypatch.setattr(assistant_tasks, "_next", lambda task: step)
        monkeypatch.setattr(run_report, "start", taken)
    run = go(runner, path, task)["run"]
    assert (run["status"], run["reason"]) == ("needs_user", "model_unusable")
    assert run["model_problem"] == "“Model chat”: It was deleted"
    assert not turns and not models.asked


def test_the_run_view_and_unattended_go_by_the_runs_model(
    session, granted, models, monkeypatch
):
    from routers import chat

    session.profile_id = "chat"
    task, path, _ = granted(detach=False)
    seen = []
    monkeypatch.setattr(
        chat, "_profile_chat_ready", lambda p: seen.append(p.id) or True
    )
    chat._run_view(task["task_id"])
    assert seen == ["chat"]
    models.save(_profile("other"))
    assert run_monitor.model_of(task["task_id"]) is None


FREE = {"input_price_eur": 0, "output_price_eur": 0}


def test_a_run_goes_on_with_a_model_whose_price_is_in_its_profile(
    session, granted, infeasible, models
):
    """The app's own table has no price for it. 1,000 tokens in at 20 and 100
    out at 60 EUR per million, as the stand-in reports them."""
    priced = {"input_price_eur": 20.0, "output_price_eur": 60}
    models.save(_profile("chat", model="unlisted", **priced), _profile("other"))
    session.profile_id = "chat"
    task, path, _ = granted()
    models.scripts["chat"] = Script(
        cap(55.0), say("Raised it."), say("No case is worth a fork here.")
    )
    run = go(harness_runner.Runner("a"), path, task)["run"]
    used = run["budget"]["used"]
    assert run.get("reason") is None and used["unmetered"] is False
    assert len(models.scripts["chat"].requests) == 3
    assert used["cost_eur"] == pytest.approx(
        (used["input_tokens"] * 20 + used["cache_read_tokens"] * 20
         + used["cache_create_tokens"] * 25 + used["output_tokens"] * 60) / 1e6
    )  # fmt: skip
    assert used["cost_eur"] > 0


@pytest.mark.parametrize(
    "answers_before, dear, counted",
    [(1, "unlisted", 2), (1, "backup", 3), (2, "unlisted", 3), (2, "backup", 1)],
)
def test_a_turn_that_switches_models_counts_at_the_dearer_price(
    session, granted, infeasible, models, monkeypatch, answers_before, dear, counted
):
    """A round of two answers and an explore turn of one. The model is
    overloaded after one answer (within the round) or after two (in the explore
    turn); the run then stays on `backup`. The other model costs nothing.
    `counted` answers are charged."""
    first, backup = (100 if dear == name else 0 for name in ("unlisted", "backup"))
    monkeypatch.setenv(
        "PYPSA_GUI_MODEL_RATES_EUR", json.dumps({"backup": dict.fromkeys(RATE, backup)})
    )
    monkeypatch.setattr(harness_budget, "MAX_STREAM_RETRIES", 0)
    priced = {"input_price_eur": first, "output_price_eur": first}
    models.save(
        _profile("chat", model="unlisted", fallback_model="backup", **priced),
        _profile("other"),
    )
    session.profile_id = "chat"
    task, path, _ = granted()
    turns = [cap(55.0), say("Raised it."), say("No case is worth a fork here.")]
    turns.insert(answers_before, overloaded)
    models.scripts["chat"] = Script(*turns)
    go(harness_runner.Runner("a"), path, task)
    asked = [r.model for r in models.scripts["chat"].requests]
    assert asked == ["unlisted"] * (answers_before + 1) + ["backup"] * (3 - answers_before)  # fmt: skip
    cost = record_of(path)["run"]["budget"]["used"]["cost_eur"]
    assert cost == pytest.approx(counted * sum(USAGE.values()) * 100 / 1e6)


@pytest.mark.parametrize("usage", [{}, None, {"output_tokens": 7}])
def test_a_free_model_that_counts_no_tokens_costs_nothing(granted, models, usage):
    models.save(_profile("other", model="local", **FREE))
    _task, path, _ = granted()
    used = harness_runner.charge(path, usage, "local")["used"]
    assert (used["cost_eur"], used["unmetered"]) == (0, False)
    # Another model, or one with a price, still has to count them.
    assert harness_runner.charge(path, usage, "elsewhere")["used"]["unmetered"] is True


def test_a_priced_model_that_counts_no_tokens_uses_the_budget_up(granted, models):
    models.save(_profile("other", model="paid", input_price_eur=1, output_price_eur=0))
    _task, path, _ = granted()
    assert harness_runner.charge(path, {}, "paid")["used"]["unmetered"] is True


def test_a_send_is_held_at_the_price_in_the_profile(granted, models):
    from harness import send_reservation as holds

    models.save(_profile("other", model="paid", input_price_eur=4, output_price_eur=8))
    task, path, _ = granted()
    shape = holds.Shape(inputs=1000, output=500, tools=())
    stored = record_of(path)
    # Input is held at its dearest: written to the provider's cache.
    assert holds.amount(shape, "eur", "paid", stored) == pytest.approx(0.009)
    with pytest.raises(holds.SendRefused):
        holds.amount(shape, "eur", "paid")
